// Точка входа прошивки: общий рантайм, роль — в gateway/gateway.cpp или node/node.cpp.
#include <Arduino.h>
#include <Preferences.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>

#include <cstdio>
#include <cstring>

#include "app/common.h"
#include "config.h"
#include "net/espnow_link.h"
#include "net/registry.h"
#include "proto/frame.h"
#include "proto/serial_proto.h"
#if defined(ROLE_GATEWAY) || defined(ROLE_ALLINONE)
#include "gateway/gateway.h"
#endif
#if defined(ROLE_NODE) || defined(ROLE_ALLINONE)
#include "node/node.h"
#endif

using namespace ledhub;

namespace {

// Кадры из ESP-NOW callback складываем в очередь: реестр и BLE трогаем
// только из loop(), иначе гонка с Wi-Fi задачей.
struct IncomingFrame {
    Frame frame;
    uint8_t mac[6];
    int8_t rssi;
};

QueueHandle_t g_inbox = nullptr;
char g_line[160];
size_t g_lineLen = 0;

void onButtonShort();
void onButtonLong();

bool lineIsWifi(const char* line) {
    const char* p = line;
    while (*p == ' ' || *p == '\t') ++p;
    return (p[0] == 'w' || p[0] == 'W') && (p[1] == 'i' || p[1] == 'I') &&
           (p[2] == 'f' || p[2] == 'F') && (p[3] == 'i' || p[3] == 'I');
}

void pollIncoming() {
    if (g_inbox == nullptr) {
        return;
    }
    IncomingFrame item;
    while (xQueueReceive(g_inbox, &item, 0) == pdTRUE) {
#if defined(ROLE_GATEWAY) || defined(ROLE_ALLINONE)
        gatewayHandleFrame(item.frame, item.mac, item.rssi);
#else
        nodeHandleFrame(item.frame, item.mac, item.rssi);
#endif
    }
}

void pollSerial() {
    while (Serial.available() > 0) {
        const char ch = static_cast<char>(Serial.read());
        if (ch == '\n' || ch == '\r') {
            if (g_lineLen == 0) {
                continue;
            }
            g_line[g_lineLen] = '\0';
            g_lineLen = 0;
            SerialCommand cmd;
            if (parse_serial_line(g_line, cmd)) {
#if defined(ROLE_GATEWAY) || defined(ROLE_ALLINONE)
                gatewayHandleSerial(cmd);
#else
                nodeHandleSerial(cmd);
#endif
            } else if (g_line[0] != '\0') {
                if (lineIsWifi(g_line)) {
                    Serial.println("[ERR] wifi: неверные параметры");
                } else {
                    Serial.printf("[ERR] неизвестная команда: %s\n", g_line);
                }
            }
        } else if (g_lineLen < sizeof(g_line) - 1) {
            g_line[g_lineLen++] = ch;
        }
    }
}

// ---------- кнопка и индикатор ----------

constexpr uint32_t DEBOUNCE_MS = 50;
constexpr uint32_t LONG_PRESS_MS = 1500;
constexpr uint32_t LED_REFRESH_MS = 500;

int g_buttonLast = HIGH;
int g_buttonStable = HIGH;
uint32_t g_buttonChangedMs = 0;
uint32_t g_buttonDownMs = 0;
bool g_longHandled = false;
uint32_t g_lastLedMs = 0;

void pollButton() {
    const int level = digitalRead(BUTTON_PIN);
    const uint32_t now = millis();
    if (level != g_buttonLast) {
        g_buttonLast = level;
        g_buttonChangedMs = now;
    }

    if (level != g_buttonStable && now - g_buttonChangedMs > DEBOUNCE_MS) {
        g_buttonStable = level;
        if (level == LOW) {
            g_buttonDownMs = now;
            g_longHandled = false;
        } else {
            if (!g_longHandled && g_buttonDownMs != 0) {
                onButtonShort();
            }
            g_buttonDownMs = 0;
        }
    }

    if (g_buttonStable == LOW && !g_longHandled && g_buttonDownMs != 0 &&
        now - g_buttonDownMs > LONG_PRESS_MS) {
        g_longHandled = true;
        onButtonLong();
    }
}

void onButtonShort() {
#ifdef ROLE_GATEWAY
    gatewayOnButtonShort();
#elif defined(ROLE_NODE)
    nodeOnButtonShort();
#else
    nodeLocalOnButtonShort();
#endif
}

void onButtonLong() {
#ifdef ROLE_GATEWAY
    gatewayOnButtonLong();
#elif defined(ROLE_NODE)
    nodeOnButtonLong();
#else
    nodeLocalOnButtonLong();
#endif
}

void updateStatusLed() {
    const uint32_t now = millis();
    if (now - g_lastLedMs < LED_REFRESH_MS) {
        return;
    }
    g_lastLedMs = now;
#ifdef ROLE_GATEWAY
    const size_t online = gatewayOnlineCount();
#elif defined(ROLE_NODE)
    const size_t online = nodeOnlineCount();
#else
    const size_t online = nodeLocalOnlineCount();
#endif
    uint8_t r = 255, g = 0, b = 0;
    if (online >= static_cast<size_t>(STRIP_COUNT)) {
        r = 0;
        g = 255;
        b = 0;
    } else if (online > 0) {
        r = 255;
        g = 170;
        b = 0;
    }
    rgbLedWrite(STATUS_LED_PIN_1, r, g, b);
    rgbLedWrite(STATUS_LED_PIN_2, r, g, b);
}

}  // namespace

namespace ledhub {

void enqueueFrame(const Frame& frame, const uint8_t mac[6], int8_t rssi) {
    if (g_inbox == nullptr) {
        return;
    }
    IncomingFrame item;
    item.frame = frame;
    std::memcpy(item.mac, mac, 6);
    item.rssi = rssi;
    xQueueSend(g_inbox, &item, 0);
}

}  // namespace ledhub

void setup() {
    g_prefs.begin("ledhub", false);
    String savedEspNowKey = g_prefs.getString("espnow_key", "");
    savedEspNowKey.toCharArray(g_espNowKey, sizeof(g_espNowKey));
    if (!isValidEspNowKey(g_espNowKey)) {
        g_espNowKey[0] = '\0';
    }
    pinMode(BUTTON_PIN, INPUT_PULLUP);
    uint32_t baud = g_prefs.getUInt("baud", DEFAULT_BAUD);
    if (digitalRead(BUTTON_PIN) == LOW) {
        // Кнопка зажата при старте — аварийный возврат к 115200.
        baud = DEFAULT_BAUD;
        g_prefs.putUInt("baud", baud);
    }
    Serial.begin(baud);
    g_baud = baud;
    delay(50);

    g_inbox = xQueueCreate(8, sizeof(IncomingFrame));
    if (g_inbox == nullptr) {
        Serial.println("[ERR] inbox queue create failed");
    }
    g_link.setHandler(enqueueFrame);

#if defined(ROLE_GATEWAY) || defined(ROLE_ALLINONE)
    gatewaySetup();
#else
    nodeSetup();
#endif
}

void loop() {
    pollSerial();
    pollIncoming();
#ifdef ROLE_NODE
    nodeLoopStart();
#endif
    g_link.loop();
    g_registry.loop(millis());
    pollButton();
    updateStatusLed();
#ifdef ROLE_GATEWAY
    gatewayLoop();
#elif defined(ROLE_ALLINONE)
    nodeLocalLoop();
    gatewayLoop();
#else
    nodeLoopEnd();
#endif
}
