// Роль шлюза: Wi-Fi/AP/STA, веб-мастер, маршрутизация команд, OTA узлов.
#include "gateway/gateway.h"

#ifdef ROLE_GATEWAY

#include <Arduino.h>
#include <SPIFFS.h>
#include <WiFi.h>
#include <esp_err.h>
#include <esp_random.h>
#include <esp_wifi.h>
#include <psa/crypto.h>

#include <cstdio>
#include <cstring>

#include "app/common.h"
#include "config.h"
#include "net/espnow_link.h"
#include "net/registry.h"
#include "proto/frame.h"
#include "proto/serial_proto.h"
#include "proto/status_json.h"
#include "security/wifi_pass.h"
#include "web/web_server.h"

namespace ledhub {
namespace {

char g_wifiSsid[33] = {};
char g_wifiPass[65] = {};
char g_apPass[65] = {};
char g_webToken[65] = {};
uint8_t g_savedNodeMac[ESPNOW_MAX_NODES][6] = {};
bool g_savedNodeValid[ESPNOW_MAX_NODES] = {};

bool g_otaActive = false;
bool g_otaWaitAck = false;
uint8_t g_otaNodeId = 0;
uint8_t g_otaMac[6] = {};
File g_otaFile;
Frame g_otaFrame;
uint16_t g_otaSeq = 0;
uint32_t g_otaSize = 0;
uint32_t g_otaSent = 0;
uint32_t g_otaLastMs = 0;
uint32_t g_otaLogAt = 0;
uint8_t g_otaRetries = 0;
uint8_t g_otaRequestNode = 0;

void generateApPassword() {
    static const char alphabet[] =
        "abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789";
    for (int i = 0; i < 12; ++i) {
        g_apPass[i] = alphabet[esp_random() % (sizeof(alphabet) - 1)];
    }
    g_apPass[12] = '\0';
}

void generateWebToken() {
    static const char hex[] = "0123456789abcdef";
    for (int i = 0; i < 16; ++i) {
        g_webToken[i] = hex[esp_random() & 0x0F];
    }
    g_webToken[16] = '\0';
}

void loadWebSecrets() {
    String savedAp = g_prefs.getString("ap_pass", "");
    savedAp.toCharArray(g_apPass, sizeof(g_apPass));
    if (strlen(g_apPass) < 8) {
        generateApPassword();
        g_prefs.putString("ap_pass", g_apPass);
    }
    String savedToken = g_prefs.getString("web_token", "");
    savedToken.toCharArray(g_webToken, sizeof(g_webToken));
    if (strlen(g_webToken) < 8) {
        generateWebToken();
        g_prefs.putString("web_token", g_webToken);
    }
    Serial.printf("[WEB] token=%s\n", g_webToken);
    Serial.printf("[AP] password=%s\n", g_apPass);
}

bool routeCommand(uint8_t nodeId, const CommandPayload& cmd) {
    NodeInfo* node = g_registry.byId(nodeId);
    if (node == nullptr || !node->online) {
        Serial.printf("[ERR] узел %u offline\n", nodeId);
        return false;
    }
    return g_link.send(node->mac, make_command(nodeId, ++g_seq, cmd), true);
}

// Числовой префикс на шлюзе адресует узел: команда идёт на обе его ленты.
bool routeByStrip(int strip, CommandPayload cmd) {
    cmd.strip = 0;
    if (strip == 0) {
        bool anySent = false;
        for (const NodeInfo& node : g_registry) {
            if (!node.online) continue;
            if (routeCommand(node.id, cmd)) anySent = true;
        }
        return anySent;
    }
    return routeCommand(static_cast<uint8_t>(strip), cmd);
}

// AP уже поднят — не трогаем его канал: при AP_STA канал AP следует за STA,
// и повторный softAP(ch=11) может рассинхронизировать каналы.
void ensureAp() {
    if (WiFi.softAPIP() != IPAddress(0, 0, 0, 0) &&
        WiFi.softAPSSID() == WEB_AP_SSID) {
        return;
    }
    if (!WiFi.softAP(WEB_AP_SSID, g_apPass, ESPNOW_CHANNEL)) {
        Serial.println("[AP] softAP failed");
    }
}

void startSta() {
    if (g_wifiSsid[0] == '\0' || g_wifiPass[0] == '\0') {
        return;
    }
    if (!WiFi.mode(WIFI_AP_STA)) {
        Serial.println("[WIFI] AP_STA mode failed");
        return;
    }
    ensureAp();
    WiFi.setAutoReconnect(true);
    WiFi.disconnect();
    const wl_status_t status = WiFi.begin(g_wifiSsid, g_wifiPass);
    if (status == WL_CONNECT_FAILED) {
        Serial.println("[WIFI] begin failed");
        return;
    }
    Serial.printf("[WIFI] connecting to %s (status=%d)\n", g_wifiSsid,
                  static_cast<int>(status));
}

void stopSta() {
    WiFi.setAutoReconnect(false);
    if (!WiFi.disconnect(true, true)) {  // выключить STA и стереть сохранённую сеть
        Serial.println("[WIFI] disconnect failed");
    }
    WiFi.mode(WIFI_AP);
    ensureAp();
    const esp_err_t err = esp_wifi_set_channel(ESPNOW_CHANNEL, WIFI_SECOND_CHAN_NONE);
    if (err != ESP_OK) {
        Serial.printf("[WIFI] channel %u failed: %s\n", ESPNOW_CHANNEL,
                      esp_err_to_name(err));
    }
}

int hexValue(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

bool parseMacBytes(const char* text, uint8_t out[6]) {
    if (text == nullptr || strlen(text) != 17) return false;
    for (int i = 0; i < 6; ++i) {
        const int hi = hexValue(text[i * 3]);
        const int lo = hexValue(text[i * 3 + 1]);
        if (hi < 0 || lo < 0) return false;
        out[i] = static_cast<uint8_t>((hi << 4) | lo);
        if (i < 5 && text[i * 3 + 2] != ':') return false;
    }
    return true;
}

void formatMacText(const uint8_t mac[6], char out[18]) {
    snprintf(out, 18, "%02X:%02X:%02X:%02X:%02X:%02X",
             mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
}

void persistKnownNodeMacs() {
    for (const NodeInfo& node : g_registry) {
        if (!node.online || node.id < 1 || node.id > ESPNOW_MAX_NODES) {
            continue;
        }
        const uint8_t idx = static_cast<uint8_t>(node.id - 1);
        if (g_savedNodeValid[idx] &&
            std::memcmp(g_savedNodeMac[idx], node.mac, 6) == 0) {
            continue;
        }
        char text[18];
        formatMacText(node.mac, text);
        char key[16];
        std::snprintf(key, sizeof(key), "node_mac_%u", node.id);
        g_prefs.putString(key, text);
        std::memcpy(g_savedNodeMac[idx], node.mac, 6);
        g_savedNodeValid[idx] = true;
        Serial.printf("[NODES] saved static %u %s\n", node.id, text);
    }
}

void sendOtaFrameToNode(const Frame& frame) {
    g_otaFrame = frame;
    g_otaWaitAck = true;
    g_otaLastMs = millis();
    g_otaRetries = 0;
    g_link.send(g_otaMac, frame, false);
}

void abortGatewayOta(const char* why) {
    if (g_otaFile) {
        g_otaFile.close();
    }
    g_otaActive = false;
    g_otaWaitAck = false;
    g_otaRequestNode = 0;
    Serial.printf("[OTA] abort: %s\n", why != nullptr ? why : "error");
}

bool startGatewayOta(uint8_t nodeId) {
    if (g_otaActive) {
        return false;
    }
    NodeInfo* node = g_registry.byId(nodeId);
    if (node == nullptr || !node->online) {
        Serial.printf("[OTA] node %u offline\n", static_cast<unsigned>(nodeId));
        return false;
    }
    if (!SPIFFS.begin(false) || !SPIFFS.exists("/node.ota")) {
        Serial.println("[OTA] /node.ota missing");
        return false;
    }
    g_otaFile = SPIFFS.open("/node.ota", "r");
    if (!g_otaFile) {
        Serial.println("[OTA] open failed");
        return false;
    }
    const uint32_t size = static_cast<uint32_t>(g_otaFile.size());
    if (size == 0 || size > 3500000) {
        g_otaFile.close();
        Serial.println("[OTA] bad file size");
        return false;
    }
    g_otaNodeId = nodeId;
    std::memcpy(g_otaMac, node->mac, 6);
    g_otaSize = size;
    g_otaSent = 0;
    g_otaSeq = 0;
    g_otaRetries = 0;
    g_otaLogAt = 131072;
    uint8_t digest[32] = {};
    if (psa_crypto_init() != PSA_SUCCESS) {
        g_otaFile.close();
        Serial.println("[OTA] hash init failed");
        return false;
    }
    psa_hash_operation_t hash = PSA_HASH_OPERATION_INIT;
    if (psa_hash_setup(&hash, PSA_ALG_SHA_256) != PSA_SUCCESS) {
        g_otaFile.close();
        Serial.println("[OTA] hash setup failed");
        return false;
    }
    uint8_t hashBuf[256];
    while (g_otaFile.available() > 0) {
        const size_t n = g_otaFile.read(hashBuf, sizeof(hashBuf));
        if (n == 0) {
            break;
        }
        if (psa_hash_update(&hash, hashBuf, n) != PSA_SUCCESS) {
            psa_hash_abort(&hash);
            g_otaFile.close();
            Serial.println("[OTA] hash update failed");
            return false;
        }
    }
    size_t digestLen = 0;
    if (psa_hash_finish(&hash, digest, sizeof(digest), &digestLen) != PSA_SUCCESS ||
        digestLen != sizeof(digest) ||
        !g_otaFile.seek(0)) {
        g_otaFile.close();
        Serial.println("[OTA] hash finish failed");
        return false;
    }
    g_otaActive = true;
    g_otaWaitAck = false;
    Frame begin;
    begin.type = MsgType::OtaBegin;
    begin.node = nodeId;
    begin.seq = 0;
    begin.len = sizeof(OtaBeginPayload);
    OtaBeginPayload payload;
    payload.size = size;
    std::memcpy(payload.sha256, digest, sizeof(payload.sha256));
    std::memcpy(begin.payload, &payload, sizeof(payload));
    sendOtaFrameToNode(begin);
    Serial.printf("[OTA] start node %u size %lu\n", static_cast<unsigned>(nodeId),
                  static_cast<unsigned long>(size));
    Serial.print("[OTA] sha256=");
    for (size_t i = 0; i < sizeof(digest); ++i) {
        Serial.printf("%02x", digest[i]);
    }
    Serial.println();
    return true;
}

void sendNextOtaData() {
    uint8_t buf[FRAME_MAX_PAYLOAD] = {};
    const size_t n = g_otaFile.read(buf, FRAME_MAX_PAYLOAD);
    Frame frame;
    frame.node = g_otaNodeId;
    frame.seq = ++g_otaSeq;
    if (n > 0) {
        frame.type = MsgType::OtaData;
        frame.len = static_cast<uint8_t>(n);
        std::memcpy(frame.payload, buf, n);
    } else {
        frame.type = MsgType::OtaEnd;
        frame.len = 0;
    }
    sendOtaFrameToNode(frame);
}

void handleGatewayOtaAck(const Frame& frame, const uint8_t mac[6]) {
    if (!g_otaActive || !g_otaWaitAck) {
        return;
    }
    if (std::memcmp(mac, g_otaMac, 6) != 0 || frame.seq != g_otaFrame.seq || frame.len < 1) {
        return;
    }
    if (frame.payload[0] != 0) {
        char why[32];
        std::snprintf(why, sizeof(why), "node status %u", frame.payload[0]);
        abortGatewayOta(why);
        return;
    }
    g_otaWaitAck = false;
    if (g_otaFrame.type == MsgType::OtaBegin) {
        sendNextOtaData();
        return;
    }
    if (g_otaFrame.type == MsgType::OtaData) {
        g_otaSent += g_otaFrame.len;
        if (g_otaSent >= g_otaLogAt) {
            Serial.printf("[OTA] %lu/%lu\n", static_cast<unsigned long>(g_otaSent),
                          static_cast<unsigned long>(g_otaSize));
            g_otaLogAt += 131072;
        }
        sendNextOtaData();
        return;
    }
    if (g_otaFrame.type == MsgType::OtaEnd) {
        if (g_otaFile) {
            g_otaFile.close();
        }
        g_otaActive = false;
        g_otaWaitAck = false;
        Serial.printf("[OTA] complete node %u (%lu bytes)\n", static_cast<unsigned>(g_otaNodeId),
                      static_cast<unsigned long>(g_otaSize));
    }
}

void pollGatewayOta(uint32_t now) {
    if (!g_otaActive) {
        if (g_otaRequestNode >= 1 && g_otaRequestNode <= ESPNOW_MAX_NODES) {
            const uint8_t node = g_otaRequestNode;
            g_otaRequestNode = 0;
            startGatewayOta(node);
        }
        return;
    }
    if (g_otaWaitAck && now - g_otaLastMs >= 500) {
        if (++g_otaRetries > 5) {
            abortGatewayOta("ack timeout");
            return;
        }
        g_otaLastMs = now;
        g_link.send(g_otaMac, g_otaFrame, false);
    }
}

int startBleScan(uint8_t onlyNode) {
    CommandPayload cmd;
    cmd.kind = CmdKind::Scan;
    int sent = 0;
    for (const NodeInfo& node : g_registry) {
        if (!node.online) continue;
        if (onlyNode != 0 && node.id != onlyNode) continue;
        if (g_link.send(node.mac, make_command(node.id, ++g_seq, cmd), false)) {
            ++sent;
        }
    }
    Serial.printf("[SCAN] nodes=%d\n", sent);
    return sent;
}

bool sendStripMac(uint8_t nodeId, uint8_t strip, const uint8_t mac[6]) {
    NodeInfo* node = g_registry.byId(nodeId);
    if (node == nullptr || !node->online) {
        Serial.printf("[ERR] mac: узел %u offline\n", static_cast<unsigned>(nodeId));
        return false;
    }
    Frame frame;
    frame.type = MsgType::SetStripMac;
    frame.node = nodeId;
    frame.seq = ++g_seq;
    frame.len = sizeof(SetMacPayload);
    SetMacPayload payload{};
    payload.strip = strip;
    memcpy(payload.mac, mac, 6);
    memcpy(frame.payload, &payload, sizeof(payload));
    return g_link.send(node->mac, frame, false);
}

}  // namespace

void gatewayPrintPortState() {
    // Шлюз печатает узлы (не ленты): у каждого своё число BLE-лент.
    Serial.print("[STATUS]");
    bool any = false;
    for (const NodeInfo& node : g_registry) {
        any = true;
        int ble = 0;
        if (node.hasStatus) {
            for (int i = 0; i < STRIP_COUNT; ++i) {
                if (node.status.strips[i].ble) {
                    ++ble;
                }
            }
        }
        Serial.printf(" node %u: %s (BLE %d/%d, rssi %d)", node.id,
                      node.online ? "ONLINE" : "OFFLINE", ble, STRIP_COUNT,
                      static_cast<int>(node.rssi));
    }
    if (!any) {
        Serial.print(" no nodes");
    }
    Serial.println();
}

void gatewayHandleSerial(const SerialCommand& cmd) {
    CommandPayload wire;
    wire.strip = static_cast<uint8_t>(cmd.strip);
    bool sent = false;
    switch (cmd.kind) {
        case SerialKind::On:
        case SerialKind::Off:
            wire.kind = CmdKind::Power;
            wire.arg = cmd.kind == SerialKind::On ? 1 : 0;
            sent = cmd.node > 0
                ? routeCommand(static_cast<uint8_t>(cmd.node), wire)
                : routeByStrip(cmd.strip, wire);
            Serial.println(sent ? "[OK] power" : "[ERR] power");
            break;
        case SerialKind::Rgb:
            wire.kind = CmdKind::Rgb;
            wire.a = cmd.rgb.r;
            wire.b = cmd.rgb.g;
            wire.c = cmd.rgb.b;
            sent = cmd.node > 0
                ? routeCommand(static_cast<uint8_t>(cmd.node), wire)
                : routeByStrip(cmd.strip, wire);
            Serial.println(sent ? "[OK] rgb" : "[ERR] rgb");
            break;
        case SerialKind::Bright:
            wire.kind = CmdKind::Bright;
            wire.a = clampBright(cmd.value);
            sent = cmd.node > 0
                ? routeCommand(static_cast<uint8_t>(cmd.node), wire)
                : routeByStrip(cmd.strip, wire);
            Serial.println(sent ? "[OK] bri" : "[ERR] bri");
            break;
        case SerialKind::Scan:
            startBleScan(static_cast<uint8_t>(cmd.node));
            break;
        case SerialKind::MacSet: {
            if (cmd.node == 0) {
                Serial.println("[ERR] mac: node N mac S <mac>");
                break;
            }
            uint8_t mac[6];
            if (!parseMacBytes(cmd.mac, mac)) {
                Serial.println("[ERR] mac");
                break;
            }
            if (sendStripMac(static_cast<uint8_t>(cmd.node),
                             static_cast<uint8_t>(cmd.strip), mac)) {
                Serial.printf("[MAC] node %d strip %d -> %s\n", cmd.node, cmd.strip,
                              cmd.mac);
                Serial.println("[OK] mac");
            }
            break;
        }
        case SerialKind::MacClear: {
            if (cmd.node == 0) {
                Serial.println("[ERR] mac clear: node N mac clear S");
                break;
            }
            const uint8_t zero[6] = {};
            if (sendStripMac(static_cast<uint8_t>(cmd.node),
                             static_cast<uint8_t>(cmd.strip), zero)) {
                Serial.printf("[MAC] node %d strip %d cleared\n", cmd.node, cmd.strip);
                Serial.println("[OK] mac clear");
            }
            break;
        }
        case SerialKind::MacShow: {
            for (const NodeInfo& node : g_registry) {
                Serial.printf("[MAC] node %u", node.id);
                for (int i = 0; i < STRIP_COUNT; ++i) {
                    char text[18] = "?";
                    if (node.hasStatus) {
                        formatMacText(node.status.strips[i].mac, text);
                    }
                    Serial.printf(" #%d=%s", i + 1, text);
                }
                Serial.println();
            }
            break;
        }
        case SerialKind::Status:
            gatewayPrintPortState();
            break;
        case SerialKind::StatusJson: {
            static char buf[WEB_STATUS_JSON_MAX];
            format_gateway_status_json(buf, sizeof(buf), g_registry, g_baud, millis(),
                                       static_cast<uint32_t>(ESP.getFreeHeap()), "ALT",
                                       WiFi.localIP().toString().c_str());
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
            Serial.printf("[INFO] FW=%s Chip=%s Mode=ALT Uptime=%lu Heap=%u AP=%s IP=%s stations=%u http=%s sta=%d sta_ip=%s ch=%u rssi=%d\n",
                          FW_VERSION, ESP.getChipModel(), millis(), ESP.getFreeHeap(),
                          WiFi.softAPSSID().c_str(), WiFi.softAPIP().toString().c_str(),
                          static_cast<unsigned>(WiFi.softAPgetStationNum()),
                          webReady() ? "up" : "down",
                          static_cast<int>(WiFi.status()),
                          WiFi.localIP().toString().c_str(), static_cast<unsigned>(WiFi.channel()), WiFi.RSSI());
            break;
        case SerialKind::WifiSsid:
            std::strncpy(g_wifiSsid, cmd.ssid, sizeof(g_wifiSsid) - 1);
            g_wifiSsid[sizeof(g_wifiSsid) - 1] = '\0';
            g_prefs.putString("wifi_ssid", g_wifiSsid);
            Serial.printf("[WIFI] ssid saved: %s\n", g_wifiSsid);
            startSta();
            break;
        case SerialKind::WifiPass: {
            std::strncpy(g_wifiPass, cmd.pass, sizeof(g_wifiPass) - 1);
            g_wifiPass[sizeof(g_wifiPass) - 1] = '\0';
            const String encrypted = wifi_pass::encrypt(g_wifiPass);
            if (encrypted.length() > 0) {
                g_prefs.putString("wifi_pass_enc", encrypted);
                g_prefs.remove("wifi_pass");
                Serial.println("[WIFI] pass saved");
            } else {
                Serial.println("[WIFI] pass encryption failed");
            }
            startSta();
            break;
        }
        case SerialKind::WifiOff:
            stopSta();
            g_wifiSsid[0] = '\0';
            g_wifiPass[0] = '\0';
            g_prefs.remove("wifi_ssid");
            g_prefs.remove("wifi_pass");
            g_prefs.remove("wifi_pass_enc");
            Serial.printf("[WIFI] off ap=%s ch=%u\n",
                          WiFi.softAPIP().toString().c_str(),
                          static_cast<unsigned>(WiFi.channel()));
            break;
        case SerialKind::WifiStatus:
            Serial.printf("[WIFI] status=%d ssid=%s ip=%s ch=%u rssi=%d\n",
                          static_cast<int>(WiFi.status()), g_wifiSsid,
                          WiFi.localIP().toString().c_str(), static_cast<unsigned>(WiFi.channel()),
                          WiFi.RSSI());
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
            Serial.println("[HELP] on/off, rgb R G B, bri 0..100, status [json], nodes, node <id> <cmd>, info, ping, ver, reboot, web [pass X|token [X]], espnow [key [gen|clear|32hex]]");
            break;
        case SerialKind::WebStatus:
            Serial.printf("[WEB] token=%s ap_pass=%s\n", g_webToken, g_apPass);
            break;
        case SerialKind::WebPass: {
            const size_t len = strlen(cmd.pass);
            bool ok = len >= 8 && len <= 63;
            for (size_t i = 0; ok && i < len; ++i) {
                if (cmd.pass[i] < 0x21 || cmd.pass[i] > 0x7E) {
                    ok = false;
                }
            }
            if (!ok) {
                Serial.println("[ERR] web pass: 8..63 printable");
                break;
            }
            std::strncpy(g_apPass, cmd.pass, sizeof(g_apPass) - 1);
            g_apPass[sizeof(g_apPass) - 1] = '\0';
            g_prefs.putString("ap_pass", g_apPass);
            Serial.println("[WEB] pass saved; reboot to apply");
            break;
        }
        case SerialKind::WebToken: {
            const size_t len = strlen(cmd.pass);
            bool ok = len >= 8 && len <= 32;
            for (size_t i = 0; ok && i < len; ++i) {
                const char c = cmd.pass[i];
                if (!((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
                      (c >= '0' && c <= '9') || c == '_' || c == '-')) {
                    ok = false;
                }
            }
            if (!ok) {
                Serial.println("[ERR] web token: 8..32 A-Za-z0-9_-");
                break;
            }
            std::strncpy(g_webToken, cmd.pass, sizeof(g_webToken) - 1);
            g_webToken[sizeof(g_webToken) - 1] = '\0';
            g_prefs.putString("web_token", g_webToken);
            Serial.println("[WEB] token saved; reboot to apply");
            break;
        }
        case SerialKind::EspNowStatus: {
            const bool on = g_espNowKey[0] != '\0';
            Serial.printf("[ESPNOW] encrypt=%s key=%s\n", on ? "on" : "off", on ? g_espNowKey : "-");
            break;
        }
        case SerialKind::EspNowKeySet: {
            std::strncpy(g_espNowKey, cmd.key, sizeof(g_espNowKey) - 1);
            g_espNowKey[sizeof(g_espNowKey) - 1] = '\0';
            g_prefs.putString("espnow_key", g_espNowKey);
            Serial.printf("[ESPNOW] key saved: %s; reboot to apply\n", g_espNowKey);
            break;
        }
        case SerialKind::EspNowKeyGen: {
            generateEspNowKey();
            g_prefs.putString("espnow_key", g_espNowKey);
            Serial.printf("[ESPNOW] key generated: %s; reboot to apply\n", g_espNowKey);
            break;
        }
        case SerialKind::EspNowKeyClear:
            g_espNowKey[0] = '\0';
            g_prefs.remove("espnow_key");
            Serial.println("[ESPNOW] key cleared; reboot to apply");
            break;
        default:
            break;
    }
}

bool gatewayHandleFrame(const Frame& frame, const uint8_t mac[6], int8_t rssi) {
    if (g_registry.handle(frame, mac, rssi, millis())) {
        return true;
    }
    if (frame.type == MsgType::OtaAck) {
        handleGatewayOtaAck(frame, mac);
        return true;
    }
    if (frame.type == MsgType::BleDevice) {
        if (g_registry.byMac(mac) == nullptr) {
            return false;
        }
        if (frame.len >= sizeof(BleDevicePayload)) {
            BleDevicePayload payload;
            memcpy(&payload, frame.payload, sizeof(payload));
            payload.name[sizeof(payload.name) - 1] = '\0';
            char text[18];
            formatMacText(payload.mac, text);
            Serial.printf("[FOUND] device %s %d %s\n", text, payload.rssi, payload.name);
        }
        return true;
    }
    return false;
}

void gatewayOnButtonShort() {
    Serial.println("-> [BUTTON] Нажатие на шлюзе игнорируется");
}

void gatewayOnButtonLong() {
    Serial.println("-> [BUTTON] Долгое нажатие на шлюзе игнорируется");
}

size_t gatewayOnlineCount() {
    return g_registry.onlineCount();
}

bool gatewayOtaRequestInternal(uint8_t nodeId) {
    if (nodeId < 1 || nodeId > ESPNOW_MAX_NODES) {
        return false;
    }
    if (g_otaActive || g_otaRequestNode != 0) {
        return false;
    }
    if (!SPIFFS.begin(false) || !SPIFFS.exists("/node.ota")) {
        return false;
    }
    NodeInfo* node = g_registry.byId(nodeId);
    if (node == nullptr || !node->online) {
        return false;
    }
    g_otaRequestNode = nodeId;
    return true;
}

void gatewaySetup() {
    String savedSsid = g_prefs.getString("wifi_ssid", "");
    savedSsid.toCharArray(g_wifiSsid, sizeof(g_wifiSsid));
    String savedEnc = g_prefs.getString("wifi_pass_enc", "");
    if (savedEnc.length() > 0) {
        if (!wifi_pass::decrypt(savedEnc, g_wifiPass, sizeof(g_wifiPass))) {
            g_wifiPass[0] = '\0';
            Serial.println("[WIFI] saved password decrypt failed");
        }
    } else {
        String savedPass = g_prefs.getString("wifi_pass", "");
        if (savedPass.length() > 0) {
            savedPass.toCharArray(g_wifiPass, sizeof(g_wifiPass));
            String encrypted = wifi_pass::encrypt(g_wifiPass);
            if (encrypted.length() > 0) {
                g_prefs.putString("wifi_pass_enc", encrypted);
                g_prefs.remove("wifi_pass");
                Serial.println("[WIFI] password migrated to encrypted NVS");
            } else {
                Serial.println("[WIFI] password encryption failed");
            }
        }
    }
    loadWebSecrets();
    Serial.printf("[ESPNOW] encrypt=%s\n", g_espNowKey[0] != '\0' ? "on" : "off");

    WiFi.mode(WIFI_AP_STA);
    ensureAp();
    Serial.printf("[AP] %s ip=%s ch=%u\n", WiFi.softAPSSID().c_str(),
                  WiFi.softAPIP().toString().c_str(), ESPNOW_CHANNEL);
    startSta();
    WiFi.setSleep(false);

    if (!g_link.begin(ESPNOW_CHANNEL, g_espNowKey[0] != '\0' ? g_espNowKey : nullptr)) {
        Serial.println("[ERR] esp_now_init failed");
    }
    g_registry.begin(&g_link, true, 0, FW_VERSION);
    for (uint8_t id = 1; id <= ESPNOW_MAX_NODES; ++id) {
        char key[16];
        std::snprintf(key, sizeof(key), "node_mac_%u", id);
        if (!g_prefs.isKey(key)) {
            continue;
        }
        String saved = g_prefs.getString(key, "");
        uint8_t mac[6] = {};
        if (saved.length() == 17 && parseMacBytes(saved.c_str(), mac)) {
            if (g_registry.addKnown(id, mac) != nullptr) {
                std::memcpy(g_savedNodeMac[id - 1], mac, 6);
                g_savedNodeValid[id - 1] = true;
            }
        }
    }
    if (!webBegin(&g_registry, routeCommand, g_webToken)) {
        Serial.println("[ERR] http server start failed");
    }
    Serial.printf("[READY] ESP32-S3 LED Hub gateway FW=%s baud=%lu\n", FW_VERSION, g_baud);
}

void gatewayLoop() {
    static wl_status_t lastWifi = WL_IDLE_STATUS;
    const wl_status_t wifiStatus = WiFi.status();
    if (wifiStatus != lastWifi) {
        lastWifi = wifiStatus;
        if (wifiStatus == WL_CONNECTED) {
            Serial.printf("[WIFI] connected ssid=%s ip=%s ch=%u rssi=%d\n", g_wifiSsid,
                          WiFi.localIP().toString().c_str(), static_cast<unsigned>(WiFi.channel()),
                          WiFi.RSSI());
        } else if (g_wifiSsid[0] != '\0') {
            Serial.printf("[WIFI] status=%d\n", static_cast<int>(wifiStatus));
        }
    }
    static uint32_t lastSnapshotMs = 0;
    if (millis() - lastSnapshotMs >= WEB_STATUS_REFRESH_MS) {
        lastSnapshotMs = millis();
        persistKnownNodeMacs();
        static char webJson[WEB_STATUS_JSON_MAX];
        format_gateway_status_json(webJson, sizeof(webJson), g_registry, g_baud, millis(),
                                   static_cast<uint32_t>(ESP.getFreeHeap()), "ALT",
                                   WiFi.localIP().toString().c_str());
        webSetStatusJson(webJson);
    }
    webPoll();
    pollGatewayOta(millis());
}

}  // namespace ledhub

bool gatewayOtaRequest(uint8_t nodeId) {
    return ledhub::gatewayOtaRequestInternal(nodeId);
}

#endif  // ROLE_GATEWAY
