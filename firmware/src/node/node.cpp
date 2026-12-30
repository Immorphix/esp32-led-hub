// Роль узла: BLE-ленты, приём команд/OTA, сканирование каналов, статус мастеру.
#include "node/node.h"

#if defined(ROLE_NODE) || defined(ROLE_ALLINONE)

#include <Arduino.h>
#include <WiFi.h>
#include <esp_err.h>
#include <esp_ota_ops.h>
#include <esp_wifi.h>
#include <psa/crypto.h>

#include <cstdio>
#include <cstring>

#include "app/common.h"
#include "config.h"
#include "led/lednetwf.h"
#include "net/espnow_link.h"
#include "net/registry.h"
#include "ota/node_ota.h"
#include "proto/frame.h"
#include "proto/serial_proto.h"

namespace ledhub {
namespace {

uint32_t g_lastMasterMs = 0;
uint32_t g_lastScanMs = 0;
uint8_t g_scanChannel = ESPNOW_CHANNEL;
// Default WiFi country "01" разрешает 1..11; 12/13 дают ESP_ERR_INVALID_ARG.
constexpr uint8_t SCAN_CHANNEL_MAX = 11;

LedNetWf g_strips;
#ifdef ROLE_ALLINONE
// Синтетический MAC локального узла в таблице шлюза (не используется для ESP-NOW).
const uint8_t kLocalNodeMac[6] = {0x02, 0x4C, 0x45, 0x44, 0x48, 0x55};
#endif
uint8_t g_selfId = 1;
uint32_t g_lastStatusMs = 0;
uint8_t g_masterMacCopy[6] = {};
bool g_haveMaster = false;
class EspOtaBackend : public NodeOtaBackend {
public:
    uint8_t begin(uint32_t size) override {
        partition_ = esp_ota_get_next_update_partition(nullptr);
        if (partition_ == nullptr) {
            return 3;
        }
        if (esp_ota_begin(partition_, size, &handle_) != ESP_OK) {
            handle_ = 0;
            partition_ = nullptr;
            return 4;
        }
        if (psa_crypto_init() != PSA_SUCCESS ||
            psa_hash_setup(&hash_, PSA_ALG_SHA_256) != PSA_SUCCESS) {
            esp_ota_abort(handle_);
            handle_ = 0;
            partition_ = nullptr;
            return 5;
        }
        hashReady_ = true;
        return 0;
    }

    bool write(const uint8_t* data, size_t len) override {
        if (esp_ota_write(handle_, data, len) != ESP_OK) {
            return false;
        }
        if (!hashReady_ || psa_hash_update(&hash_, data, len) != PSA_SUCCESS) {
            return false;
        }
        return true;
    }

    uint8_t finish(const uint8_t expectedHash[32]) override {
        uint8_t digest[32] = {};
        size_t digestLen = 0;
        const psa_status_t hashStatus =
            psa_hash_finish(&hash_, digest, sizeof(digest), &digestLen);
        hashReady_ = false;
        if (hashStatus != PSA_SUCCESS || digestLen != sizeof(digest) ||
            std::memcmp(digest, expectedHash, sizeof(digest)) != 0) {
            return 6;
        }
        esp_err_t err = esp_ota_end(handle_);
        handle_ = 0;
        if (err != ESP_OK) {
            partition_ = nullptr;
            return 5;
        }
        err = esp_ota_set_boot_partition(partition_);
        partition_ = nullptr;
        if (err != ESP_OK) {
            return 5;
        }
        return 0;
    }

    void abort() override {
        if (handle_ != 0) {
            esp_ota_abort(handle_);
            handle_ = 0;
        }
        if (hashReady_) {
            psa_hash_abort(&hash_);
            hashReady_ = false;
        }
        partition_ = nullptr;
    }

private:
    esp_ota_handle_t handle_ = 0;
    const esp_partition_t* partition_ = nullptr;
    psa_hash_operation_t hash_ = PSA_HASH_OPERATION_INIT;
    bool hashReady_ = false;
};

EspOtaBackend g_otaBackend;
NodeOtaReceiver g_otaReceiver(g_otaBackend);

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

void sendAck(const uint8_t mac[6], uint16_t seq) {
    Frame ack;
    ack.type = MsgType::Ack;
    ack.seq = seq;
    ack.node = g_selfId;
    g_link.send(mac, ack, false);
}

}  // namespace

void nodePrintPortState() {
    for (int index = 1; index <= STRIP_COUNT; ++index) {
        const StripState& state = g_strips.state(index);
        Serial.printf("Лента #%d: %s r=%u g=%u b=%u bri=%u\n", index,
                      state.power ? "ONLINE" : "OFFLINE", state.rgb.r, state.rgb.g,
                      state.rgb.b, state.bright);
    }
}

void nodeHandleSerial(const SerialCommand& cmd) {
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
            nodePrintPortState();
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

bool nodeHandleFrame(const Frame& frame, const uint8_t mac[6], int8_t rssi) {
    if (g_haveMaster) {
        if (std::memcmp(mac, g_masterMacCopy, 6) != 0) {
            return false;
        }
    } else if (frame.type != MsgType::Hello) {
        return false;
    }
    if (g_registry.handle(frame, mac, rssi, millis())) {
        if (frame.type == MsgType::Hello) {
            memcpy(g_masterMacCopy, mac, 6);
            g_haveMaster = true;
            g_lastMasterMs = millis();
            sendStatusToMaster();
        }
        return true;
    }
    if (frame.type == MsgType::OtaBegin) {
        sendOtaAck(mac, frame.seq, g_otaReceiver.handleBegin(frame, millis()));
        return true;
    }
    if (frame.type == MsgType::OtaData) {
        sendOtaAck(mac, frame.seq, g_otaReceiver.handleData(frame));
        return true;
    }
    if (frame.type == MsgType::OtaEnd) {
        const NodeOtaReceiver::EndResult res = g_otaReceiver.handleEnd(frame, millis());
        sendOtaAck(mac, frame.seq, res.status);
        if (res.accepted) {
            Serial.printf("[OTA] image accepted (%lu bytes), rebooting\n",
                          static_cast<unsigned long>(g_otaReceiver.written()));
        }
        return true;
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
        return true;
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
        return true;
    }
    return false;
}

void nodeOnButtonShort() {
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
}

void nodeOnButtonLong() {
    g_strips.requestScan(BLE_SCAN_DURATION_MS);
    Serial.println("-> [BUTTON] Долгое нажатие: переподключение лент");
}

size_t nodeOnlineCount() {
    size_t online = 0;
    for (int index = 1; index <= STRIP_COUNT; ++index) {
        if (g_strips.isOnline(index)) {
            ++online;
        }
    }
    return online;
}

void nodeSetup() {
    Serial.printf("[ESPNOW] encrypt=%s\n", g_espNowKey[0] != '\0' ? "on" : "off");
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
    WiFi.setSleep(false);

    if (!g_link.begin(ESPNOW_CHANNEL, g_espNowKey[0] != '\0' ? g_espNowKey : nullptr)) {
        Serial.println("[ERR] esp_now_init failed");
    }
    g_selfId = g_prefs.getUChar("node_id", 1);
    g_strips.begin();
    g_registry.begin(&g_link, false, g_selfId, FW_VERSION);
    Serial.printf("[READY] ESP32-S3 LED Hub node id=%u FW=%s baud=%lu\n", g_selfId, FW_VERSION,
                  g_baud);
}

void nodeLoopStart() {
    if (g_otaReceiver.takeReboot(millis())) {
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
}

void nodeLoopEnd() {
    g_strips.loop();
    BleDeviceInfo found;
    while (g_strips.popFound(found)) {
        sendBleDevice(found);
    }
    if (millis() - g_lastStatusMs > STATUS_REPORT_INTERVAL_MS) {
        sendStatusToMaster();
    }
}

#ifdef ROLE_ALLINONE
void nodeLocalSyncRegistry() {
    NodeInfo* node = g_registry.byMac(kLocalNodeMac);
    if (node == nullptr) {
        return;
    }
    node->online = true;
    node->lastSeenMs = millis();
    node->rssi = 0;
    node->id = g_selfId;
    node->stripCount = static_cast<uint8_t>(STRIP_COUNT);
    node->hasStatus = true;
    node->lastStatusMs = millis();
    if (node->fw[0] == '\0') {
        std::memset(node->fw, 0, sizeof(node->fw));
        std::strncpy(node->fw, FW_VERSION, sizeof(node->fw) - 1);
    }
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
    node->status = payload;
    node->uptimeSec = payload.uptimeSec;
}

uint8_t nodeLocalId() {
    return g_selfId;
}

const uint8_t* nodeLocalMac() {
    return kLocalNodeMac;
}

void nodeLocalBegin() {
    g_selfId = g_prefs.getUChar("node_id", 1);
    if (g_selfId < 1 || g_selfId > ESPNOW_MAX_NODES) {
        g_selfId = 1;
    }
    g_strips.begin();
    g_registry.addKnown(g_selfId, kLocalNodeMac);
    g_registry.setSelfId(g_selfId);
    nodeLocalSyncRegistry();
}

void nodeLocalLoop() {
    if (g_otaReceiver.takeReboot(millis())) {
        ESP.restart();
    }
    g_strips.loop();
    BleDeviceInfo found;
    while (g_strips.popFound(found)) {
        char text[18];
        std::snprintf(text, sizeof(text), "%02X:%02X:%02X:%02X:%02X:%02X",
                      found.mac[0], found.mac[1], found.mac[2], found.mac[3],
                      found.mac[4], found.mac[5]);
        Serial.printf("[FOUND] device %s %d %s\n", text, static_cast<int>(found.rssi),
                      found.name);
    }
    nodeLocalSyncRegistry();
}

bool nodeLocalApply(const CommandPayload& cmd) {
    applyLocal(cmd);
    nodeLocalSyncRegistry();
    return true;
}

bool nodeLocalSetMac(uint8_t strip, const uint8_t mac[6]) {
    if (strip < 1 || strip > STRIP_COUNT || mac == nullptr) {
        return false;
    }
    bool zero = true;
    for (int i = 0; i < 6; ++i) {
        if (mac[i] != 0) {
            zero = false;
            break;
        }
    }
    bool ok = false;
    if (zero) {
        ok = g_strips.clearMac(strip);
    } else {
        char text[18];
        std::snprintf(text, sizeof(text), "%02x:%02x:%02x:%02x:%02x:%02x",
                      mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
        ok = g_strips.setMac(strip, text);
    }
    if (ok) {
        nodeLocalSyncRegistry();
    }
    return ok;
}

bool nodeLocalSetId(uint8_t id) {
    if (id < 1 || id > ESPNOW_MAX_NODES) {
        return false;
    }
    NodeInfo* local = g_registry.byMac(kLocalNodeMac);
    if (local == nullptr) {
        return false;
    }
    if (id != local->id && g_registry.byId(id) != nullptr) {
        return false;
    }
    local->id = id;
    g_selfId = id;
    g_registry.setSelfId(id);
    g_prefs.putUChar("node_id", id);
    nodeLocalSyncRegistry();
    return true;
}

void nodeLocalRequestScan() {
    g_strips.requestScan(BLE_SCAN_DURATION_MS);
}

void nodeLocalOnButtonShort() {
    const bool newPower = !g_strips.state(1).power;
    for (int index = 1; index <= STRIP_COUNT; ++index) {
        g_strips.state(index).power = newPower;
        g_strips.setPower(index, newPower);
        if (newPower) {
            g_strips.applyState(index);
        }
    }
    nodeLocalSyncRegistry();
    Serial.printf("-> [BUTTON] Нажатие: подсветка %s\n", newPower ? "ВКЛ" : "ВЫКЛ");
}

void nodeLocalOnButtonLong() {
    g_strips.requestScan(BLE_SCAN_DURATION_MS);
    Serial.println("-> [BUTTON] Долгое нажатие: переподключение лент");
}

size_t nodeLocalOnlineCount() {
    size_t online = 0;
    for (int index = 1; index <= STRIP_COUNT; ++index) {
        if (g_strips.isOnline(index)) {
            ++online;
        }
    }
    return online;
}

bool nodeLocalOtaBegin(const uint8_t sha256[32], uint32_t size) {
    Frame frame;
    frame.type = MsgType::OtaBegin;
    frame.seq = 0;
    frame.len = sizeof(OtaBeginPayload);
    OtaBeginPayload payload{};
    payload.size = size;
    std::memcpy(payload.sha256, sha256, sizeof(payload.sha256));
    std::memcpy(frame.payload, &payload, sizeof(payload));
    return g_otaReceiver.handleBegin(frame, millis()) == 0;
}

uint8_t nodeLocalOtaData(uint16_t seq, const uint8_t* data, size_t len) {
    if (data == nullptr || len == 0 || len > FRAME_MAX_PAYLOAD) {
        return 2;
    }
    Frame frame;
    frame.type = MsgType::OtaData;
    frame.seq = seq;
    frame.len = static_cast<uint8_t>(len);
    std::memcpy(frame.payload, data, len);
    return g_otaReceiver.handleData(frame);
}

uint8_t nodeLocalOtaEnd(uint16_t seq, bool& accepted) {
    Frame frame;
    frame.type = MsgType::OtaEnd;
    frame.seq = seq;
    frame.len = 0;
    const NodeOtaReceiver::EndResult res = g_otaReceiver.handleEnd(frame, millis());
    accepted = res.accepted;
    if (res.accepted) {
        Serial.printf("[OTA] image accepted (%lu bytes), rebooting\n",
                      static_cast<unsigned long>(g_otaReceiver.written()));
    }
    return res.status;
}

void nodeLocalOtaAbort() {
    g_otaReceiver.abort();
}

bool nodeLocalOtaRebootPending() {
    return g_otaReceiver.rebootPending();
}
#endif  // ROLE_ALLINONE

}  // namespace ledhub

#endif  // ROLE_NODE
