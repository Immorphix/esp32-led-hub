// Точка входа прошивки. Роль задаётся -DROLE_GATEWAY / -DROLE_NODE.
#include <Arduino.h>
#include <Preferences.h>
#include <WiFi.h>
#include <esp_wifi.h>
#include <esp_err.h>
#include <esp_random.h>
#include <esp_mac.h>
#include <psa/crypto.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>

#include <cstring>
#include <cstdio>

#include "common.h"
#include "config.h"
#include "net/espnow_link.h"
#include "net/registry.h"
#include "proto/frame.h"
#include "proto/serial_proto.h"
#include "proto/status_json.h"
#ifdef ROLE_NODE
#include <esp_ota_ops.h>
#include "led/lednetwf.h"
#endif
#ifdef ROLE_GATEWAY
#include <SPIFFS.h>
#include "web/web_server.h"
#endif

using namespace ledhub;

namespace {

EspNowLink g_link;
NodeRegistry g_registry;
Preferences g_prefs;
uint16_t g_seq = 0;
uint32_t g_baud = DEFAULT_BAUD;
char g_line[160];
size_t g_lineLen = 0;

char g_espNowKey[33] = {};

bool isValidEspNowKey(const char* key) {
    if (key == nullptr || std::strlen(key) != 32) return false;
    for (size_t i = 0; i < 32; ++i) {
        const char c = key[i];
        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return false;
    }
    return true;
}

void generateEspNowKey() {
    static const char hex[] = "0123456789abcdef";
    for (int i = 0; i < 16; ++i) {
        const uint8_t b = static_cast<uint8_t>(esp_random() & 0xFF);
        g_espNowKey[i * 2] = hex[b >> 4];
        g_espNowKey[i * 2 + 1] = hex[b & 0x0F];
    }
    g_espNowKey[32] = '\0';
}

// Кадры из ESP-NOW callback складываем в очередь: реестр и BLE трогаем
// только из loop(), иначе гонка с Wi-Fi задачей.
struct IncomingFrame {
    Frame frame;
    uint8_t mac[6];
    int8_t rssi;
};

QueueHandle_t g_inbox = nullptr;

#ifdef ROLE_GATEWAY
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

namespace {
constexpr size_t kWifiPassMax = 64;
constexpr size_t kWifiEncMax = 1 + 16 + kWifiPassMax + 16;

int hexVal(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

bool sha256Three(const uint8_t* a, size_t alen, const uint8_t* b, size_t blen,
                 const uint8_t* c, size_t clen, uint8_t out[32]) {
    psa_hash_operation_t op = PSA_HASH_OPERATION_INIT;
    if (psa_hash_setup(&op, PSA_ALG_SHA_256) != PSA_SUCCESS) {
        return false;
    }
    bool ok = (alen == 0 || psa_hash_update(&op, a, alen) == PSA_SUCCESS) &&
              (blen == 0 || psa_hash_update(&op, b, blen) == PSA_SUCCESS) &&
              (clen == 0 || psa_hash_update(&op, c, clen) == PSA_SUCCESS);
    size_t outLen = 0;
    if (ok) {
        ok = psa_hash_finish(&op, out, 32, &outLen) == PSA_SUCCESS && outLen == 32;
    } else {
        psa_hash_abort(&op);
    }
    return ok;
}

bool wifiPassKey(uint8_t key[32]) {
    uint8_t mac[6] = {};
    if (esp_read_mac(mac, ESP_MAC_WIFI_STA) != ESP_OK) {
        return false;
    }
    static const char salt[] = "ledhub-wifi-pass-v1";
    uint8_t input[sizeof(mac) + sizeof(salt) - 1];
    std::memcpy(input, mac, sizeof(mac));
    std::memcpy(input + sizeof(mac), salt, sizeof(salt) - 1);
    if (psa_crypto_init() != PSA_SUCCESS) {
        return false;
    }
    size_t outLen = 0;
    return psa_hash_compute(PSA_ALG_SHA_256, input, sizeof(input), key, 32,
                            &outLen) == PSA_SUCCESS &&
           outLen == 32;
}

bool wifiPassXor(const uint8_t key[32], const uint8_t nonce[16],
                 const uint8_t* in, size_t len, uint8_t* out) {
    size_t offset = 0;
    uint32_t counter = 0;
    while (offset < len) {
        uint8_t ctr[4] = {
            static_cast<uint8_t>(counter >> 24),
            static_cast<uint8_t>(counter >> 16),
            static_cast<uint8_t>(counter >> 8),
            static_cast<uint8_t>(counter),
        };
        uint8_t block[32] = {};
        if (!sha256Three(key, 32, nonce, 16, ctr, sizeof(ctr), block)) {
            return false;
        }
        const size_t chunk =
            (len - offset) < sizeof(block) ? (len - offset) : sizeof(block);
        for (size_t i = 0; i < chunk; ++i) {
            out[offset + i] = static_cast<uint8_t>(in[offset + i] ^ block[i]);
        }
        offset += chunk;
        ++counter;
    }
    return true;
}

String encryptWifiPass(const char* plain) {
    if (plain == nullptr || plain[0] == '\0') return String();
    const size_t len = std::strlen(plain);
    if (len > kWifiPassMax) return String();
    uint8_t key[32] = {};
    if (!wifiPassKey(key)) return String();
    uint8_t nonce[16] = {};
    esp_fill_random(nonce, sizeof(nonce));
    uint8_t cipher[kWifiPassMax] = {};
    if (!wifiPassXor(key, nonce, reinterpret_cast<const uint8_t*>(plain), len,
                     cipher)) {
        return String();
    }
    uint8_t tag[32] = {};
    if (!sha256Three(key, 32, nonce, 16, cipher, len, tag)) {
        return String();
    }
    uint8_t blob[kWifiEncMax] = {};
    blob[0] = 1;
    std::memcpy(blob + 1, nonce, sizeof(nonce));
    std::memcpy(blob + 1 + sizeof(nonce), cipher, len);
    std::memcpy(blob + 1 + sizeof(nonce) + len, tag, 16);
    const size_t total = 1 + sizeof(nonce) + len + 16;
    String result;
    result.reserve(total * 2);
    static const char hex[] = "0123456789abcdef";
    for (size_t i = 0; i < total; ++i) {
        result += hex[blob[i] >> 4];
        result += hex[blob[i] & 0x0F];
    }
    return result;
}

bool decryptWifiPass(const String& encoded, char* out, size_t cap) {
    if (out == nullptr || cap == 0 || encoded.length() % 2 != 0) return false;
    const size_t total = encoded.length() / 2;
    if (total < 1 + 16 + 16 || total > kWifiEncMax) return false;
    uint8_t blob[kWifiEncMax] = {};
    for (size_t i = 0; i < total; ++i) {
        const int hi = hexVal(encoded[i * 2]);
        const int lo = hexVal(encoded[i * 2 + 1]);
        if (hi < 0 || lo < 0) return false;
        blob[i] = static_cast<uint8_t>((hi << 4) | lo);
    }
    if (blob[0] != 1) return false;
    const size_t len = total - 1 - 16 - 16;
    if (len >= cap) return false;
    uint8_t key[32] = {};
    if (!wifiPassKey(key)) return false;
    const uint8_t* nonce = blob + 1;
    const uint8_t* cipher = blob + 1 + 16;
    const uint8_t* tag = cipher + len;
    uint8_t expected[32] = {};
    if (!sha256Three(key, 32, nonce, 16, cipher, len, expected)) return false;
    volatile unsigned char diff = 0;
    for (size_t i = 0; i < 16; ++i) {
        diff |= static_cast<unsigned char>(expected[i] ^ tag[i]);
    }
    if (diff != 0) return false;
    if (!wifiPassXor(key, nonce, cipher, len, reinterpret_cast<uint8_t*>(out))) {
        return false;
    }
    out[len] = '\0';
    return true;
}
}  // namespace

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
#endif

#ifdef ROLE_NODE
uint32_t g_lastMasterMs = 0;
uint32_t g_lastScanMs = 0;
uint8_t g_scanChannel = ESPNOW_CHANNEL;
// Default WiFi country "01" разрешает 1..11; 12/13 дают ESP_ERR_INVALID_ARG.
constexpr uint8_t SCAN_CHANNEL_MAX = 11;
#endif

#ifdef ROLE_NODE
LedNetWf g_strips;
uint8_t g_selfId = 1;
uint32_t g_lastStatusMs = 0;
const uint8_t* g_masterMac = nullptr;
uint8_t g_masterMacCopy[6] = {};
bool g_haveMaster = false;
bool g_otaActive = false;
esp_ota_handle_t g_otaHandle = 0;
const esp_partition_t* g_otaPartition = nullptr;
uint16_t g_otaNextSeq = 0;
uint32_t g_otaWritten = 0;
uint32_t g_otaRebootMs = 0;
bool g_otaEndAcked = false;
uint16_t g_otaEndSeq = 0;
uint32_t g_otaExpectedSize = 0;
uint8_t g_otaExpectedHash[32] = {};
psa_hash_operation_t g_otaHash = PSA_HASH_OPERATION_INIT;
bool g_otaHashReady = false;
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

void handleFrame(const Frame& frame, const uint8_t mac[6], int8_t rssi);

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

void pollIncoming() {
    if (g_inbox == nullptr) {
        return;
    }
    IncomingFrame item;
    while (xQueueReceive(g_inbox, &item, 0) == pdTRUE) {
        handleFrame(item.frame, item.mac, item.rssi);
    }
}

void printPortState() {
#ifdef ROLE_GATEWAY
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

bool setChannel(uint8_t channel) {
    const esp_err_t err = esp_wifi_set_channel(channel, WIFI_SECOND_CHAN_NONE);
    if (err == ESP_OK) {
        return true;
    }
    static uint8_t lastLogged = 0;
    static uint32_t lastLogMs = 0;
    if (channel != lastLogged || millis() - lastLogMs > 10000) {
        lastLogged = channel;
        lastLogMs = millis();
        Serial.printf("[WIFI] channel %u failed: %s\n",
                      static_cast<unsigned>(channel), esp_err_to_name(err));
    }
    return false;
}

void applyLocal(const CommandPayload& cmd) {
    if (cmd.kind == CmdKind::Scan) {
        g_strips.requestScan(BLE_SCAN_DURATION_MS);
        return;
    }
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
    g_lastStatusMs = millis();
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
        payload.strips[index - 1].ble = g_strips.isOnline(index) ? 1 : 0;
        g_strips.getMacBytes(index, payload.strips[index - 1].mac);
    }
    payload.uptimeSec = millis() / 1000u;
    memcpy(frame.payload, &payload, sizeof(payload));
    g_link.send(g_masterMacCopy, frame, false);
}

void sendBleDevice(const BleDeviceInfo& device) {
    if (!g_haveMaster) {
        return;
    }
    Frame frame;
    frame.type = MsgType::BleDevice;
    frame.node = g_selfId;
    frame.seq = ++g_seq;
    frame.len = sizeof(BleDevicePayload);
    BleDevicePayload payload{};
    memcpy(payload.mac, device.mac, 6);
    payload.rssi = device.rssi;
    strncpy(payload.name, device.name, sizeof(payload.name) - 1);
    memcpy(frame.payload, &payload, sizeof(payload));
    g_link.send(g_masterMacCopy, frame, false);
}

void sendOtaAck(const uint8_t mac[6], uint16_t seq, uint8_t status) {
    Frame ack;
    ack.type = MsgType::OtaAck;
    ack.node = g_selfId;
    ack.seq = seq;
    ack.len = 1;
    ack.payload[0] = status;
    g_link.send(mac, ack, false);
}

void abortNodeOta() {
    if (g_otaActive && g_otaHandle != 0) {
        esp_ota_abort(g_otaHandle);
    }
    if (g_otaHashReady) {
        psa_hash_abort(&g_otaHash);
        g_otaHashReady = false;
    }
    g_otaActive = false;
    g_otaHandle = 0;
    g_otaPartition = nullptr;
    g_otaNextSeq = 0;
    g_otaWritten = 0;
    g_otaRebootMs = 0;
    g_otaEndAcked = false;
    g_otaEndSeq = 0;
    g_otaExpectedSize = 0;
    std::memset(g_otaExpectedHash, 0, sizeof(g_otaExpectedHash));
}

void handleNodeOta(const Frame& frame, const uint8_t mac[6]) {
    if (!g_haveMaster || std::memcmp(mac, g_masterMacCopy, 6) != 0) {
        return;
    }
    switch (frame.type) {
        case MsgType::OtaBegin: {
            abortNodeOta();
            if (frame.len < sizeof(OtaBeginPayload)) {
                sendOtaAck(mac, frame.seq, 2);
                return;
            }
            OtaBeginPayload begin;
            std::memcpy(&begin, frame.payload, sizeof(begin));
            const uint32_t size = begin.size;
            if (size == 0) {
                sendOtaAck(mac, frame.seq, 2);
                return;
            }
            g_otaPartition = esp_ota_get_next_update_partition(nullptr);
            if (g_otaPartition == nullptr) {
                sendOtaAck(mac, frame.seq, 3);
                return;
            }
            if (esp_ota_begin(g_otaPartition, size, &g_otaHandle) != ESP_OK) {
                g_otaHandle = 0;
                g_otaPartition = nullptr;
                sendOtaAck(mac, frame.seq, 4);
                return;
            }
            if (psa_crypto_init() != PSA_SUCCESS ||
                psa_hash_setup(&g_otaHash, PSA_ALG_SHA_256) != PSA_SUCCESS) {
                esp_ota_abort(g_otaHandle);
                g_otaHandle = 0;
                g_otaPartition = nullptr;
                sendOtaAck(mac, frame.seq, 5);
                return;
            }
            g_otaExpectedSize = size;
            std::memcpy(g_otaExpectedHash, begin.sha256, sizeof(g_otaExpectedHash));
            g_otaHashReady = true;
            g_otaActive = true;
            g_otaNextSeq = static_cast<uint16_t>(frame.seq + 1);
            g_otaWritten = 0;
            g_otaRebootMs = 0;
            sendOtaAck(mac, frame.seq, 0);
            break;
        }
        case MsgType::OtaData: {
            if (!g_otaActive) {
                sendOtaAck(mac, frame.seq, 1);
                return;
            }
            if (frame.seq != g_otaNextSeq) {
                // Повтор кадра, ACK на который потерялся: не писать повторно.
                if (g_otaWritten > 0 &&
                    frame.seq == static_cast<uint16_t>(g_otaNextSeq - 1)) {
                    sendOtaAck(mac, frame.seq, 0);
                    return;
                }
                sendOtaAck(mac, frame.seq, 2);
                return;
            }
            if (frame.len == 0 || frame.len > FRAME_MAX_PAYLOAD) {
                sendOtaAck(mac, frame.seq, 2);
                return;
            }
            if (esp_ota_write(g_otaHandle, frame.payload, frame.len) != ESP_OK) {
                abortNodeOta();
                sendOtaAck(mac, frame.seq, 5);
                return;
            }
            if (g_otaHashReady &&
                psa_hash_update(&g_otaHash, frame.payload, frame.len) != PSA_SUCCESS) {
                abortNodeOta();
                sendOtaAck(mac, frame.seq, 5);
                return;
            }
            g_otaWritten += frame.len;
            ++g_otaNextSeq;
            sendOtaAck(mac, frame.seq, 0);
            break;
        }
        case MsgType::OtaEnd: {
            if (!g_otaActive) {
                // Повтор OtaEnd после принятого образа: подтвердить ещё раз.
                if (g_otaEndAcked && frame.seq == g_otaEndSeq) {
                    sendOtaAck(mac, frame.seq, 0);
                    return;
                }
                sendOtaAck(mac, frame.seq, 1);
                return;
            }
            if (!g_otaHashReady || g_otaWritten != g_otaExpectedSize) {
                abortNodeOta();
                sendOtaAck(mac, frame.seq, 6);
                return;
            }
            uint8_t digest[32] = {};
            size_t digestLen = 0;
            const psa_status_t hashStatus =
                psa_hash_finish(&g_otaHash, digest, sizeof(digest), &digestLen);
            g_otaHashReady = false;
            if (hashStatus != PSA_SUCCESS || digestLen != sizeof(digest) ||
                std::memcmp(digest, g_otaExpectedHash, sizeof(digest)) != 0) {
                abortNodeOta();
                sendOtaAck(mac, frame.seq, 6);
                return;
            }
            esp_err_t err = esp_ota_end(g_otaHandle);
            g_otaHandle = 0;
            if (err != ESP_OK) {
                g_otaActive = false;
                g_otaPartition = nullptr;
                sendOtaAck(mac, frame.seq, 5);
                return;
            }
            err = esp_ota_set_boot_partition(g_otaPartition);
            g_otaActive = false;
            g_otaPartition = nullptr;
            if (err != ESP_OK) {
                sendOtaAck(mac, frame.seq, 5);
                return;
            }
            g_otaEndAcked = true;
            g_otaEndSeq = frame.seq;
            sendOtaAck(mac, frame.seq, 0);
            Serial.printf("[OTA] image accepted (%lu bytes), rebooting\n",
                          static_cast<unsigned long>(g_otaWritten));
            g_otaRebootMs = millis() + 1500;
            break;
        }
        default:
            break;
    }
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
            Serial.println("[HELP] on/off, rgb R G B, bri 0..100, status, ping, ver, mac, scan, baud, nodeid N, reboot, espnow [key [gen|clear|32hex]]");
            break;
        case SerialKind::SetNodeId:
            if (cmd.value >= 1 && cmd.value <= ESPNOW_MAX_NODES) {
                g_selfId = static_cast<uint8_t>(cmd.value);
                g_registry.setSelfId(g_selfId);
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
        case SerialKind::MacClear: {
            if (g_strips.clearMac(cmd.strip)) {
                sendStatusToMaster();
                Serial.printf("[MAC] clear #%d\n", cmd.strip);
                Serial.println("[OK] mac clear");
            } else {
                Serial.println("[ERR] mac clear");
            }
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
        case SerialKind::WifiSsid:
        case SerialKind::WifiPass:
        case SerialKind::WifiOff:
        case SerialKind::WifiStatus:
            Serial.println("[ERR] wifi: только на шлюзе");
            break;
        case SerialKind::WebStatus:
        case SerialKind::WebPass:
        case SerialKind::WebToken:
            Serial.println("[ERR] web: только на шлюзе");
            break;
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

#else  // ROLE_GATEWAY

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

void handleGatewaySerial(const SerialCommand& cmd) {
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
            printPortState();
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
            const String encrypted = encryptWifiPass(g_wifiPass);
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
#ifdef ROLE_NODE
    if (g_haveMaster) {
        if (std::memcmp(mac, g_masterMacCopy, 6) != 0) {
            return;
        }
    } else if (frame.type != MsgType::Hello) {
        return;
    }
#endif
    if (g_registry.handle(frame, mac, rssi, millis())) {
#ifdef ROLE_NODE
        if (frame.type == MsgType::Hello) {
            memcpy(g_masterMacCopy, mac, 6);
            g_haveMaster = true;
            g_lastMasterMs = millis();
            sendStatusToMaster();
        }
#endif
        return;
    }

#ifdef ROLE_NODE
    if (frame.type == MsgType::OtaBegin || frame.type == MsgType::OtaData ||
        frame.type == MsgType::OtaEnd) {
        handleNodeOta(frame, mac);
        return;
    }
    if (frame.type == MsgType::SetStripMac && frame.len >= sizeof(SetMacPayload)) {
        memcpy(g_masterMacCopy, mac, 6);
        g_haveMaster = true;
        g_lastMasterMs = millis();
        SetMacPayload payload;
        memcpy(&payload, frame.payload, sizeof(payload));
        char text[18];
        snprintf(text, sizeof(text), "%02x:%02x:%02x:%02x:%02x:%02x",
                 payload.mac[0], payload.mac[1], payload.mac[2], payload.mac[3],
                 payload.mac[4], payload.mac[5]);
        const bool ok = g_strips.setMac(payload.strip, text);
        sendStatusToMaster();
        Serial.printf("[MAC] #%u=%s %s\n", static_cast<unsigned>(payload.strip), text,
                      ok ? "ok" : "err");
        return;
    }
    if (frame.type == MsgType::Command) {
        memcpy(g_masterMacCopy, mac, 6);
        g_haveMaster = true;
        g_lastMasterMs = millis();
        CommandPayload cmd;
        if (read_command_payload(frame, cmd)) {
            applyLocal(cmd);
            sendStatusToMaster();
        }
        sendAck(mac, frame.seq);
    }
#endif

#ifdef ROLE_GATEWAY
    if (frame.type == MsgType::OtaAck) {
        handleGatewayOtaAck(frame, mac);
        return;
    }
    if (frame.type == MsgType::BleDevice) {
        if (g_registry.byMac(mac) == nullptr) {
            return;
        }
        if (frame.len >= sizeof(BleDevicePayload)) {
            BleDevicePayload payload;
            memcpy(&payload, frame.payload, sizeof(payload));
            payload.name[sizeof(payload.name) - 1] = '\0';
            char text[18];
            formatMacText(payload.mac, text);
            Serial.printf("[FOUND] device %s %d %s\n", text, payload.rssi, payload.name);
        }
        return;
    }
#endif
}

bool lineIsWifi(const char* line) {
    const char* p = line;
    while (*p == ' ' || *p == '\t') ++p;
    return (p[0] == 'w' || p[0] == 'W') && (p[1] == 'i' || p[1] == 'I') &&
           (p[2] == 'f' || p[2] == 'F') && (p[3] == 'i' || p[3] == 'I');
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
    WiFi.mode(WIFI_AP_STA);
    ensureAp();
    Serial.printf("[AP] %s ip=%s ch=%u\n", WiFi.softAPSSID().c_str(),
                  WiFi.softAPIP().toString().c_str(), ESPNOW_CHANNEL);
    startSta();
#else
    // Узел никогда не подключается к роутеру. Стираем STA-креды, оставшиеся
    // от gateway-прошивки: иначе автоподключение уводит радио с канала ESP-NOW.
    // Пустая STA-конфигурация должна попасть в NVS, поэтому на время очистки
    // включаем FLASH-storage. begin(false) ждёт STA_START и не вызывает connect().
    WiFi.persistent(true);
    WiFi.setAutoReconnect(false);
    if (!WiFi.STA.begin(false)) {
        Serial.println("[WIFI] sta start failed");
    }
    if (!WiFi.disconnect(false, true)) {
        Serial.println("[WIFI] sta config erase failed");
    }
    WiFi.persistent(false);
    if (!setChannel(ESPNOW_CHANNEL)) {
        Serial.println("[WIFI] channel 11 failed, ESP-NOW might not work");
    }
#endif
    WiFi.setSleep(false);
}

}  // namespace

#ifdef ROLE_GATEWAY
bool gatewayOtaRequest(uint8_t nodeId) {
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
#endif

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
#ifdef ROLE_GATEWAY
    String savedSsid = g_prefs.getString("wifi_ssid", "");
    savedSsid.toCharArray(g_wifiSsid, sizeof(g_wifiSsid));
    String savedEnc = g_prefs.getString("wifi_pass_enc", "");
    if (savedEnc.length() > 0) {
        if (!decryptWifiPass(savedEnc, g_wifiPass, sizeof(g_wifiPass))) {
            g_wifiPass[0] = '\0';
            Serial.println("[WIFI] saved password decrypt failed");
        }
    } else {
        String savedPass = g_prefs.getString("wifi_pass", "");
        if (savedPass.length() > 0) {
            savedPass.toCharArray(g_wifiPass, sizeof(g_wifiPass));
            String encrypted = encryptWifiPass(g_wifiPass);
            if (encrypted.length() > 0) {
                g_prefs.putString("wifi_pass_enc", encrypted);
                g_prefs.remove("wifi_pass");
                Serial.println("[WIFI] password migrated to encrypted NVS");
            } else {
                Serial.println("[WIFI] password encryption failed");
            }
        }
    }
#endif
#ifdef ROLE_GATEWAY
    loadWebSecrets();
#endif
    Serial.printf("[ESPNOW] encrypt=%s\n", g_espNowKey[0] != '\0' ? "on" : "off");

    setupRadio();
    if (!g_link.begin(ESPNOW_CHANNEL, g_espNowKey[0] != '\0' ? g_espNowKey : nullptr)) {
        Serial.println("[ERR] esp_now_init failed");
    }
    g_inbox = xQueueCreate(8, sizeof(IncomingFrame));
    if (g_inbox == nullptr) {
        Serial.println("[ERR] inbox queue create failed");
    }
    g_link.setHandler(enqueueFrame);

#ifdef ROLE_NODE
    g_selfId = g_prefs.getUChar("node_id", 1);
    g_strips.begin();
    g_registry.begin(&g_link, false, g_selfId, FW_VERSION);
    Serial.printf("[READY] ESP32-S3 LED Hub node id=%u FW=%s baud=%lu\n", g_selfId, FW_VERSION,
                  baud);
#else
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
    Serial.printf("[READY] ESP32-S3 LED Hub gateway FW=%s baud=%lu\n", FW_VERSION, baud);
#endif
}

void loop() {
    pollSerial();
    pollIncoming();
#ifdef ROLE_NODE
    if (g_otaRebootMs != 0 && static_cast<int32_t>(millis() - g_otaRebootMs) >= 0) {
        g_otaRebootMs = 0;
        ESP.restart();
    }
    if (g_haveMaster && millis() - g_lastMasterMs > NODE_TIMEOUT_MS) {
        g_haveMaster = false;
        Serial.println("[WIFI] master lost, scanning channels");
    }
    if (!g_haveMaster && millis() - g_lastScanMs > 500) {
        g_lastScanMs = millis();
        const uint8_t next =
            (g_scanChannel >= SCAN_CHANNEL_MAX) ? 1
                                                : static_cast<uint8_t>(g_scanChannel + 1);
        setChannel(next);  // ошибку логирует helper, скан идёт дальше в любом случае
        g_scanChannel = next;
    }
#endif
    g_link.loop();
    g_registry.loop(millis());
    pollButton();
    updateStatusLed();

#ifdef ROLE_NODE
    g_strips.loop();
    BleDeviceInfo found;
    while (g_strips.popFound(found)) {
        sendBleDevice(found);
    }
    if (millis() - g_lastStatusMs > STATUS_REPORT_INTERVAL_MS) {
        sendStatusToMaster();
    }
#else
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
#endif
}
