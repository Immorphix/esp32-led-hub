// Роль узла: BLE-ленты, приём команд/OTA, сканирование каналов, статус мастеру.
#include "node/node.h"

#ifdef ROLE_NODE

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
uint8_t g_selfId = 1;
uint32_t g_lastStatusMs = 0;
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
    if (frame.type == MsgType::OtaBegin || frame.type == MsgType::OtaData ||
        frame.type == MsgType::OtaEnd) {
        handleNodeOta(frame, mac);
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

}  // namespace ledhub

#endif  // ROLE_NODE
