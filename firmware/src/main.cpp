// Точка входа прошивки. Роль задаётся -DROLE_GATEWAY / -DROLE_NODE.
#include <Arduino.h>
#include <Preferences.h>
#include <WiFi.h>
#include <esp_wifi.h>

#include <cstring>

#include "common.h"
#include "config.h"
#include "net/espnow_link.h"
#include "net/registry.h"
#include "proto/frame.h"
#include "proto/serial_proto.h"
#ifdef ROLE_NODE
#include "led/lednetwf.h"
#endif

using namespace ledhub;

namespace {

EspNowLink g_link;
NodeRegistry g_registry;
Preferences g_prefs;
uint16_t g_seq = 0;
char g_line[96];
size_t g_lineLen = 0;
bool g_stripOnline[STRIP_COUNT] = {false, false};

#ifdef ROLE_NODE
LedNetWf g_strips;
uint8_t g_selfId = 1;
uint32_t g_lastStatusMs = 0;
const uint8_t* g_masterMac = nullptr;
uint8_t g_masterMacCopy[6] = {};
bool g_haveMaster = false;
#endif

// ---------- общие помощники ----------

uint8_t clampBright(int value) {
    if (value < 0) {
        return 0;
    }
    return value > 100 ? 100 : static_cast<uint8_t>(value);
}

void sendAck(const uint8_t mac[6], uint16_t seq) {
    Frame ack;
    ack.type = MsgType::Ack;
    ack.seq = seq;
    ack.node = 0;
#ifdef ROLE_NODE
    ack.node = g_selfId;
#endif
    g_link.send(mac, ack, false);
}

void printPortState() {
#ifdef ROLE_GATEWAY
    Serial.printf("[STATUS] Лента #1: %s | Лента #2: %s | Протокол: ALT | RSSI: 0/0 | Яркость: 100%%/100%%\n",
                  g_stripOnline[0] ? "ONLINE" : "OFFLINE",
                  g_stripOnline[1] ? "ONLINE" : "OFFLINE");
#else
    for (int index = 1; index <= STRIP_COUNT; ++index) {
        const StripState& state = g_strips.state(index);
        Serial.printf("Лента #%d: %s r=%u g=%u b=%u bri=%u\n", index,
                      state.power ? "ONLINE" : "OFFLINE", state.rgb.r, state.rgb.g,
                      state.rgb.b, state.bright);
    }
#endif
}

#ifdef ROLE_NODE

StripState& localState(int stripIndex) {
    return g_strips.state(stripIndex);
}

void applyLocal(const CommandPayload& cmd) {
    const int first = cmd.strip == 0 ? 1 : cmd.strip;
    const int last = cmd.strip == 0 ? STRIP_COUNT : cmd.strip;
    for (int index = first; index <= last; ++index) {
        StripState& state = localState(index);
        switch (cmd.kind) {
            case CmdKind::Power:
                state.power = cmd.arg != 0;
                g_strips.setPower(index, state.power);
                if (state.power) {
                    g_strips.applyState(index);
                }
                break;
            case CmdKind::Rgb:
                state.rgb = Rgb{cmd.a, cmd.b, cmd.c};
                g_strips.setRgb(index, state.rgb);
                break;
            case CmdKind::Bright:
                state.bright = clampBright(cmd.a);
                g_strips.setBright(index, state.bright);
                break;
            case CmdKind::Cct:
                break;
            default:
                break;
        }
    }
}

void sendStatusToMaster() {
    if (!g_haveMaster) {
        return;
    }
    Frame frame;
    frame.type = MsgType::Status;
    frame.node = g_selfId;
    frame.seq = ++g_seq;
    frame.len = sizeof(StatusPayload);
    StatusPayload payload{};
    for (int index = 1; index <= STRIP_COUNT; ++index) {
        const StripState& state = g_strips.state(index);
        payload.strips[index - 1].power = state.power ? 1 : 0;
        payload.strips[index - 1].bright = state.bright;
        payload.strips[index - 1].r = state.rgb.r;
        payload.strips[index - 1].g = state.rgb.g;
        payload.strips[index - 1].b = state.rgb.b;
    }
    memcpy(frame.payload, &payload, sizeof(payload));
    g_link.send(g_masterMacCopy, frame, false);
    g_lastStatusMs = millis();
}

void handleLocalSerial(const SerialCommand& cmd) {
    CommandPayload wire;
    wire.strip = static_cast<uint8_t>(cmd.strip);
    switch (cmd.kind) {
        case SerialKind::On:
        case SerialKind::Off:
            wire.kind = CmdKind::Power;
            wire.arg = cmd.kind == SerialKind::On ? 1 : 0;
            applyLocal(wire);
            Serial.println("[OK] power");
            break;
        case SerialKind::Rgb:
            wire.kind = CmdKind::Rgb;
            wire.a = cmd.rgb.r;
            wire.b = cmd.rgb.g;
            wire.c = cmd.rgb.b;
            applyLocal(wire);
            Serial.println("[OK] rgb");
            break;
        case SerialKind::Bright:
            wire.kind = CmdKind::Bright;
            wire.a = clampBright(cmd.value);
            applyLocal(wire);
            Serial.println("[OK] bri");
            break;
        case SerialKind::Status:
        case SerialKind::StatusJson:
            sendStatusToMaster();
            printPortState();
            break;
        case SerialKind::Ping:
            Serial.println("[PONG]");
            break;
        case SerialKind::Ver:
            Serial.printf("[VERSION] %s\n", FW_VERSION);
            break;
        case SerialKind::Reboot:
            Serial.println("[REBOOT] Перезагрузка...");
            Serial.flush();
            delay(100);
            ESP.restart();
            break;
        case SerialKind::Help:
            Serial.println("[HELP] on/off, rgb R G B, bri 0..100, status, ping, ver, mac, scan, baud, nodeid N, reboot");
            break;
        case SerialKind::SetNodeId:
            if (cmd.value >= 1 && cmd.value <= ESPNOW_MAX_NODES) {
                g_selfId = static_cast<uint8_t>(cmd.value);
                g_prefs.putUChar("node_id", g_selfId);
                Serial.printf("[OK] nodeid %u\n", g_selfId);
            } else {
                Serial.println("[ERR] nodeid 1..8");
            }
            break;
        case SerialKind::Baud:
            if (cmd.value >= 9600 && cmd.value <= static_cast<int>(MAX_BAUD)) {
                g_prefs.putUInt("baud", static_cast<uint32_t>(cmd.value));
                Serial.flush();
                delay(20);
                Serial.updateBaudRate(static_cast<uint32_t>(cmd.value));
                Serial.printf("[BAUD] OK %d\n", cmd.value);
            } else {
                Serial.printf("[ERR] baud должен быть 9600..%lu\n", MAX_BAUD);
            }
            break;
        case SerialKind::Scan:
            g_strips.requestScan(BLE_SCAN_DURATION_MS);
            Serial.println("[SCAN] Принудительный поиск запущен");
            Serial.println("[OK] scan");
            break;
        case SerialKind::MacShow: {
            char mac[18];
            Serial.print("[MAC]");
            for (int index = 1; index <= STRIP_COUNT; ++index) {
                g_strips.getMac(index, mac, sizeof(mac));
                Serial.printf(" #%d=%s", index, mac);
            }
            Serial.println();
            break;
        }
        case SerialKind::MacSet: {
            const int slot = cmd.strip >= 1 && cmd.strip <= STRIP_COUNT ? cmd.strip : 1;
            if (g_strips.setMac(slot, cmd.mac)) {
                Serial.printf("[MAC] #%d=%s\n", slot, cmd.mac);
                Serial.println("[OK] mac");
            } else {
                Serial.println("[ERR] mac: неверный адрес");
            }
            break;
        }
        case SerialKind::MacReset: {
            char mac[18];
            g_strips.getMac(1, mac, sizeof(mac));
            Serial.printf("[MAC] reset #1=%s #2=%s\n", mac, mac);
            Serial.println("[OK] mac reset");
            break;
        }
        case SerialKind::ModeToggle:
        case SerialKind::ModeAlt:
        case SerialKind::ModeStd:
            Serial.println("[ERR] mode: не поддерживается в этой прошивке");
            break;
        case SerialKind::NodeList:
            Serial.printf("[NODES] локальный узел id=%u\n", g_selfId);
            break;
        default:
            break;
    }
}

#else  // ROLE_GATEWAY

void routeCommand(uint8_t nodeId, const CommandPayload& cmd) {
    NodeInfo* node = g_registry.byId(nodeId);
    if (node == nullptr || !node->online) {
        Serial.printf("[ERR] узел %u offline\n", nodeId);
        g_stripOnline[nodeId - 1] = false;
        return;
    }
    g_link.send(node->mac, make_command(nodeId, ++g_seq, cmd), true);
}

void routeByStrip(int strip, const CommandPayload& cmd) {
    if (strip == 0) {
        routeCommand(1, cmd);
        routeCommand(2, cmd);
    } else {
        routeCommand(static_cast<uint8_t>(strip), cmd);
    }
}

void handleGatewaySerial(const SerialCommand& cmd) {
    CommandPayload wire;
    wire.strip = static_cast<uint8_t>(cmd.strip);
    switch (cmd.kind) {
        case SerialKind::On:
        case SerialKind::Off:
            wire.kind = CmdKind::Power;
            wire.arg = cmd.kind == SerialKind::On ? 1 : 0;
            if (cmd.node > 0) {
                routeCommand(static_cast<uint8_t>(cmd.node), wire);
            } else {
                routeByStrip(cmd.strip, wire);
            }
            Serial.println("[OK] power");
            break;
        case SerialKind::Rgb:
            wire.kind = CmdKind::Rgb;
            wire.a = cmd.rgb.r;
            wire.b = cmd.rgb.g;
            wire.c = cmd.rgb.b;
            if (cmd.node > 0) {
                routeCommand(static_cast<uint8_t>(cmd.node), wire);
            } else {
                routeByStrip(cmd.strip, wire);
            }
            Serial.println("[OK] rgb");
            break;
        case SerialKind::Bright:
            wire.kind = CmdKind::Bright;
            wire.a = clampBright(cmd.value);
            if (cmd.node > 0) {
                routeCommand(static_cast<uint8_t>(cmd.node), wire);
            } else {
                routeByStrip(cmd.strip, wire);
            }
            Serial.println("[OK] bri");
            break;
        case SerialKind::Status:
            printPortState();
            break;
        case SerialKind::StatusJson: {
            StripState strips[STRIP_COUNT];
            for (int index = 1; index <= STRIP_COUNT; ++index) {
                NodeInfo* node = g_registry.byId(static_cast<uint8_t>(index));
                strips[index - 1].power = node != nullptr && node->online;
            }
            char buf[512];
            format_status_json(buf, sizeof(buf), strips, g_stripOnline, NEGOTIATED_BAUD, millis(),
                               static_cast<uint32_t>(ESP.getFreeHeap()), "ALT");
            Serial.println(buf);
            break;
        }
        case SerialKind::Ping:
            Serial.println("[PONG]");
            break;
        case SerialKind::Ver:
            Serial.printf("[VERSION] %s\n", FW_VERSION);
            break;
        case SerialKind::Info:
            Serial.printf("[INFO] FW=%s Chip=%s Mode=ALT Uptime=%lu Heap=%u\n", FW_VERSION,
                          ESP.getChipModel(), millis(), ESP.getFreeHeap());
            break;
        case SerialKind::NodeList: {
            Serial.printf("[NODES] count=%u online=%u\n", static_cast<unsigned>(g_registry.count()),                          static_cast<unsigned>(g_registry.onlineCount()));
            for (size_t index = 0; index < ESPNOW_MAX_NODES; ++index) {
                const NodeInfo& node = g_registry.at(index);
                if (!node.used) {
                    continue;
                }
                Serial.printf("  #%u mac=%02X:%02X:%02X:%02X:%02X:%02X rssi=%d fw=%s %s\n", node.id,
                              node.mac[0], node.mac[1], node.mac[2], node.mac[3], node.mac[4],
                              node.mac[5], node.rssi, node.fw, node.online ? "ONLINE" : "OFFLINE");
            }
            break;
        }
        case SerialKind::Reboot:
            Serial.println("[REBOOT] Перезагрузка...");
            Serial.flush();
            delay(100);
            ESP.restart();
            break;
        case SerialKind::Help:
            Serial.println("[HELP] on/off, rgb R G B, bri 0..100, status [json], nodes, node <id> <cmd>, info, ping, ver, reboot");
            break;
        default:
            break;
    }
}

#endif

void onButtonShort() {
#ifdef ROLE_NODE
    const bool newPower = !g_strips.state(1).power;
    for (int index = 1; index <= STRIP_COUNT; ++index) {
        g_strips.state(index).power = newPower;
        g_strips.setPower(index, newPower);
        if (newPower) {
            g_strips.applyState(index);
        }
    }
    sendStatusToMaster();
    Serial.printf("-> [BUTTON] Нажатие: подсветка %s\n", newPower ? "ВКЛ" : "ВЫКЛ");
#else
    Serial.println("-> [BUTTON] Нажатие на шлюзе игнорируется");
#endif
}

void onButtonLong() {
#ifdef ROLE_NODE
    g_strips.requestScan(BLE_SCAN_DURATION_MS);
    Serial.println("-> [BUTTON] Долгое нажатие: переподключение лент");
#else
    Serial.println("-> [BUTTON] Долгое нажатие на шлюзе игнорируется");
#endif
}

void handleFrame(const Frame& frame, const uint8_t mac[6], int8_t rssi) {
    if (g_registry.handle(frame, mac, rssi)) {
#ifdef ROLE_NODE
        if (frame.type == MsgType::Hello) {
            memcpy(g_masterMacCopy, mac, 6);
            g_haveMaster = true;
            sendStatusToMaster();
        }
#endif
        return;
    }

#ifdef ROLE_NODE
    if (frame.type == MsgType::Command) {
        memcpy(g_masterMacCopy, mac, 6);
        g_haveMaster = true;
        CommandPayload cmd;
        if (read_command_payload(frame, cmd)) {
            applyLocal(cmd);
            sendStatusToMaster();
        }
        sendAck(mac, frame.seq);
    }
#else
    if (frame.type == MsgType::Status) {
        NodeInfo* node = g_registry.byMac(mac);
        if (node != nullptr && node->id >= 1 && node->id <= STRIP_COUNT) {
            g_stripOnline[node->id - 1] = true;
        }
    }
#endif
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
#ifdef ROLE_NODE
                handleLocalSerial(cmd);
#else
                handleGatewaySerial(cmd);
#endif
            } else if (g_line[0] != '\0') {
                Serial.printf("[ERR] неизвестная команда: %s\n", g_line);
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

void onButtonShort();
void onButtonLong();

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

void updateStatusLed() {
    const uint32_t now = millis();
    if (now - g_lastLedMs < LED_REFRESH_MS) {
        return;
    }
    g_lastLedMs = now;
    size_t online = 0;
#ifdef ROLE_NODE
    for (int index = 1; index <= STRIP_COUNT; ++index) {
        if (g_strips.isOnline(index)) {
            ++online;
        }
    }
#else
    online = g_registry.onlineCount();
#endif
    uint8_t r = 255, g = 0, b = 0;
    if (online >= STRIP_COUNT) {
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

void setupRadio() {
#ifdef ROLE_GATEWAY
    WiFi.mode(WIFI_AP);
    WiFi.softAP(WEB_AP_SSID, WEB_AP_PASSWORD, ESPNOW_CHANNEL);
#else
    WiFi.mode(WIFI_STA);
    WiFi.disconnect();
    esp_wifi_set_channel(ESPNOW_CHANNEL, WIFI_SECOND_CHAN_NONE);
#endif
    WiFi.setSleep(false);
}

}  // namespace

void setup() {
    g_prefs.begin("ledhub", false);
    pinMode(BUTTON_PIN, INPUT_PULLUP);
    uint32_t baud = g_prefs.getUInt("baud", DEFAULT_BAUD);
    if (digitalRead(BUTTON_PIN) == LOW) {
        // Кнопка зажата при старте — аварийный возврат к 115200.
        baud = DEFAULT_BAUD;
        g_prefs.putUInt("baud", baud);
    }
    Serial.begin(baud);
    delay(50);

    setupRadio();
    if (!g_link.begin(ESPNOW_CHANNEL)) {
        Serial.println("[ERR] esp_now_init failed");
    }
    g_link.setHandler(handleFrame);

#ifdef ROLE_NODE
    g_selfId = g_prefs.getUChar("node_id", 1);
    g_strips.begin();
    g_registry.begin(&g_link, false, g_selfId, FW_VERSION);
    Serial.printf("[READY] ESP32-S3 LED Hub node id=%u FW=%s baud=%lu\n", g_selfId, FW_VERSION,
                  baud);
#else
    g_registry.begin(&g_link, true, 0, FW_VERSION);
    Serial.printf("[READY] ESP32-S3 LED Hub gateway FW=%s baud=%lu\n", FW_VERSION, baud);
#endif
}

void loop() {
    pollSerial();
    g_link.loop();
    g_registry.loop(millis());
    pollButton();
    updateStatusLed();

#ifdef ROLE_NODE
    g_strips.loop();
    for (int index = 1; index <= STRIP_COUNT; ++index) {
        g_stripOnline[index - 1] = g_strips.isOnline(index);
    }
    if (millis() - g_lastStatusMs > STATUS_REPORT_INTERVAL_MS) {
        sendStatusToMaster();
    }
#else
    for (int index = 1; index <= STRIP_COUNT; ++index) {
        NodeInfo* node = g_registry.byId(static_cast<uint8_t>(index));
        g_stripOnline[index - 1] = node != nullptr && node->online;
    }
#endif
}
