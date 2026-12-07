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
                state.bright = cmd.a > 100 ? 100 : cmd.a;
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
            wire.a = static_cast<uint8_t>(cmd.value);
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
            Serial.println("[HELP] on/off, rgb R G B, bri 0..100, status, ping, ver, reboot");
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
            wire.a = static_cast<uint8_t>(cmd.value);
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
                               static_cast<uint32_t>(ESP.getFreeHeap()));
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
            Serial.printf("[NODES] count=%u online=%u\n", static_cast<unsigned>(g_registry.count()),
                          static_cast<unsigned>(g_registry.onlineCount()));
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
    const uint32_t baud = g_prefs.getUInt("baud", DEFAULT_BAUD);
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
