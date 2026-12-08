// BLE-драйвер лент LEDnetWF.
//
// Порт логики из led_hub.ino на NimBLE-Arduino 2.x (Arduino core 4.x).
// Публичная нумерация лент: 1..2. Внутренние индексы 0..1 совпадают
// с массивами strips[]/clients[] из .ino (лента 1 -> индекс 0).

#include "lednetwf.h"

#include <Arduino.h>
#include <NimBLEDevice.h>
#include <Preferences.h>

#include <atomic>
#include <cstring>
#include <string>

namespace ledhub {
namespace {

// ==================== КОНСТАНТЫ ====================

constexpr int kStripCount = 2;

// Тайминги как в led_hub.ino.
constexpr unsigned long kCheckIntervalMs = 4000;
constexpr unsigned long kScanRetryMs = 5000;
constexpr uint32_t kScanDurationMs = 3000;
constexpr uint32_t kBootScanDurationMs = 6000;
constexpr uint32_t kConnectTimeoutMs = 3000;
constexpr int kFoundMax = 12;

// Дефолтные MAC лент (лента #1 и #2).
const char* const kMacDefaults[kStripCount] = {
    "e4:98:bb:79:65:17",
    "e4:98:bb:3d:af:aa",
};

// Сервис и характеристика записи LEDnetWF.
NimBLEUUID g_serviceUuid("0000ffff-0000-1000-8000-00805f9b34fb");
NimBLEUUID g_writeUuid("0000ff01-0000-1000-8000-00805f9b34fb");

// ==================== СОСТОЯНИЕ ====================

Preferences g_prefs;

// Начальные значения StripState дают power=true, bright=100, RGB(255,190,110).
StripState g_strips[kStripCount];

char g_macs[kStripCount][18] = {
    "e4:98:bb:79:65:17",
    "e4:98:bb:3d:af:aa",
};

// Те же MAC в порядке NimBLE: val[0] = младший байт (последний в строке).
uint8_t g_macLe[kStripCount][6] = {};

bool g_altProtocol = true;
bool g_started = false;

NimBLEClient* g_clients[kStripCount] = {nullptr, nullptr};
NimBLERemoteCharacteristic* g_writeChars[kStripCount] = {nullptr, nullptr};

std::atomic<bool> g_online[kStripCount]{};
std::atomic<bool> g_connectPending[kStripCount]{};

// Адрес устройства, найденного сканером, ждёт подключения в loop().
NimBLEAddress g_pendingAddr[kStripCount];
bool g_pendingValid[kStripCount] = {false, false};
SemaphoreHandle_t g_devsMux = nullptr;

NimBLEScan* g_scan = nullptr;
unsigned long g_lastCheckMs = 0;
unsigned long g_lastScanMs = 0;

// Список найденных LED-устройств (аналог foundDevices из .ino).
struct FoundDevice {
    uint8_t mac[6];
    int8_t rssi;
    char name[24];
};
FoundDevice g_found[kFoundMax];
int g_foundCount = 0;
SemaphoreHandle_t g_foundMux = nullptr;

// ==================== MAC-АДРЕСА ====================

uint8_t hexDigit(char c) {
    if (c >= '0' && c <= '9') return (uint8_t)(c - '0');
    if (c >= 'a' && c <= 'f') return (uint8_t)(c - 'a' + 10);
    if (c >= 'A' && c <= 'F') return (uint8_t)(c - 'A' + 10);
    return 0;
}

// Формат строго "AA:BB:CC:DD:EE:FF" (как isValidMac в .ino).
bool isValidMac(const char* s) {
    if (s == nullptr || strlen(s) != 17) return false;
    for (int i = 0; i < 17; i++) {
        if (i % 3 == 2) {
            if (s[i] != ':') return false;
        } else if (!std::isxdigit((unsigned char)s[i])) {
            return false;
        }
    }
    return true;
}

// Приведение к нижнему регистру (как normalizeMac в .ino).
void normalizeMac(const char* in, char out[18]) {
    for (int i = 0; i < 17 && in[i]; i++) {
        char c = in[i];
        out[i] = (c >= 'A' && c <= 'F') ? (char)(c - 'A' + 'a') : c;
    }
    out[17] = 0;
}

// Строка MAC -> байты в порядке NimBLE (val[0] = последний байт строки).
void macToLe(const char* mac, uint8_t out[6]) {
    for (int i = 0; i < 6; i++) {
        const char* p = mac + (5 - i) * 3;
        out[i] = (uint8_t)((hexDigit(p[0]) << 4) | hexDigit(p[1]));
    }
}

void resetFoundDevices() {
    if (g_foundMux == nullptr) {
        g_foundCount = 0;
        return;
    }
    if (xSemaphoreTake(g_foundMux, portMAX_DELAY) == pdTRUE) {
        g_foundCount = 0;
        xSemaphoreGive(g_foundMux);
    }
}

void rememberFoundDevice(const uint8_t mac[6], int8_t rssi, const char* name) {
    if (g_foundMux == nullptr) return;
    if (xSemaphoreTake(g_foundMux, pdMS_TO_TICKS(20)) != pdTRUE) return;

    int slot = -1;
    for (int i = 0; i < g_foundCount; ++i) {
        if (memcmp(g_found[i].mac, mac, 6) == 0) {
            slot = i;
            break;
        }
    }
    if (slot < 0) {
        if (g_foundCount >= kFoundMax) {
            xSemaphoreGive(g_foundMux);
            return;
        }
        slot = g_foundCount++;
        memcpy(g_found[slot].mac, mac, 6);
    }

    g_found[slot].rssi = rssi;
    size_t written = 0;
    const char* src = (name != nullptr) ? name : "";
    for (; src[written] != '\0' && written < sizeof(g_found[slot].name) - 1; ++written) {
        const char c = src[written];
        g_found[slot].name[written] = (c >= 32 && c <= 126) ? c : '?';
    }
    g_found[slot].name[written] = '\0';

    xSemaphoreGive(g_foundMux);
}

// ==================== СОСТОЯНИЕ И NVS ====================

void saveMacs() {
    g_prefs.putString("mac0", g_macs[0]);
    g_prefs.putString("mac1", g_macs[1]);
}

void loadMacs() {
    String m0 = g_prefs.getString("mac0", kMacDefaults[0]);
    String m1 = g_prefs.getString("mac1", kMacDefaults[1]);

    if (m0.length() == 17 && isValidMac(m0.c_str())) normalizeMac(m0.c_str(), g_macs[0]);
    else normalizeMac(kMacDefaults[0], g_macs[0]);

    if (m1.length() == 17 && isValidMac(m1.c_str())) normalizeMac(m1.c_str(), g_macs[1]);
    else normalizeMac(kMacDefaults[1], g_macs[1]);
}

void saveState() {
    g_prefs.putBool("alt", g_altProtocol);
    for (int i = 0; i < kStripCount; i++) {
        const char* pKey = (i == 0) ? "p0" : "p1";
        const char* brKey = (i == 0) ? "b0" : "b1";
        const char* rKey = (i == 0) ? "r0" : "r1";
        const char* gKey = (i == 0) ? "g0" : "g1";
        const char* bKey = (i == 0) ? "b_r0" : "b_r1";

        g_prefs.putBool(pKey, g_strips[i].power);
        g_prefs.putUChar(brKey, g_strips[i].bright);
        g_prefs.putUChar(rKey, g_strips[i].rgb.r);
        g_prefs.putUChar(gKey, g_strips[i].rgb.g);
        g_prefs.putUChar(bKey, g_strips[i].rgb.b);
    }
}

void loadState() {
    loadMacs();

    g_altProtocol = g_prefs.getBool("alt", true);

    for (int i = 0; i < kStripCount; i++) {
        const char* pKey = (i == 0) ? "p0" : "p1";
        const char* brKey = (i == 0) ? "b0" : "b1";
        const char* rKey = (i == 0) ? "r0" : "r1";
        const char* gKey = (i == 0) ? "g0" : "g1";
        const char* bKey = (i == 0) ? "b_r0" : "b_r1";

        g_strips[i].power = g_prefs.getBool(pKey, true);
        g_strips[i].bright = g_prefs.getUChar(brKey, 100);
        g_strips[i].rgb.r = g_prefs.getUChar(rKey, 255);
        g_strips[i].rgb.g = g_prefs.getUChar(gKey, 190);
        g_strips[i].rgb.b = g_prefs.getUChar(bKey, 110);

        if (g_strips[i].bright > 100) g_strips[i].bright = 100;
    }

    for (int i = 0; i < kStripCount; i++) macToLe(g_macs[i], g_macLe[i]);
}

// ==================== ПАКЕТЫ LEDnetWF ====================

uint8_t calcChecksum(const uint8_t* data, size_t len) {
    uint16_t sum = 0;
    for (size_t i = 0; i < len; i++) sum += data[i];
    return (uint8_t)(sum & 0xFF);
}

bool stripReady(int idx) {
    return g_online[idx].load() && g_writeChars[idx] != nullptr;
}

void markOffline(int idx) {
    g_online[idx].store(false);
}

bool sendPowerPacket(int idx, bool on) {
    if (!stripReady(idx)) return false;

    if (g_altProtocol) {
        uint8_t cmd[12] = {0x00, 0x01, 0x80, 0x00, 0x00, 0x04,
                           0x05, 0x0B, 0x71, (uint8_t)(on ? 0x23 : 0x24),
                           0x0F, 0x00};
        cmd[11] = calcChecksum(&cmd[8], 3);
        if (!g_writeChars[idx]->writeValue(cmd, sizeof(cmd), false)) {
            markOffline(idx);
            return false;
        }
    } else {
        // Legacy-формат: 4 байта. В .ino из-за размера буфера здесь
        // отправлялось 12 байт с неинициализированным хвостом; шлём длину формата.
        uint8_t cmd[4] = {0x71, (uint8_t)(on ? 0x23 : 0x24), 0x0F, 0x00};
        cmd[3] = calcChecksum(cmd, 3);
        if (!g_writeChars[idx]->writeValue(cmd, sizeof(cmd), false)) {
            markOffline(idx);
            return false;
        }
    }
    return true;
}

bool sendColorPacket(int idx, uint8_t r, uint8_t g, uint8_t b) {
    if (!stripReady(idx)) return false;

    if (g_altProtocol) {
        uint8_t cmd[16] = {0x00, 0x01, 0x80, 0x00, 0x00, 0x08, 0x09, 0x0B,
                           0x31, r, g, b, 0x00, 0xF0, 0x0F, 0x00};
        cmd[15] = calcChecksum(&cmd[8], 7);
        if (!g_writeChars[idx]->writeValue(cmd, sizeof(cmd), false)) {
            markOffline(idx);
            return false;
        }
    } else {
        uint8_t cmd[8] = {0x31, r, g, b, 0x00, 0xF0, 0x0F, 0x00};
        cmd[7] = calcChecksum(cmd, 7);
        if (!g_writeChars[idx]->writeValue(cmd, sizeof(cmd), false)) {
            markOffline(idx);
            return false;
        }
    }
    return true;
}

// Масштабирование канала яркостью в процентах (как scaleChannel в .ino).
uint8_t scaleChannel(uint8_t value, uint8_t percent) {
    return (uint8_t)((uint16_t)value * percent / 100);
}

void applyColor(int idx) {
    sendColorPacket(idx,
                    scaleChannel(g_strips[idx].rgb.r, g_strips[idx].bright),
                    scaleChannel(g_strips[idx].rgb.g, g_strips[idx].bright),
                    scaleChannel(g_strips[idx].rgb.b, g_strips[idx].bright));
}

// ==================== ПОДКЛЮЧЕНИЕ ====================

class ClientCallbacks : public NimBLEClientCallbacks {
public:
    explicit ClientCallbacks(int idx) : idx_(idx) {}

    void onDisconnect(NimBLEClient* client, int reason) override {
        (void)client;
        (void)reason;
        g_online[idx_].store(false);
    }

private:
    int idx_;
};

void connectSingle(int idx, const NimBLEAddress& addr) {
    // Пересоздаём клиента, как в .ino.
    if (g_clients[idx] != nullptr) {
        if (g_clients[idx]->isConnected()) g_clients[idx]->disconnect();
        NimBLEDevice::deleteClient(g_clients[idx]);
        g_clients[idx] = nullptr;
    }
    g_writeChars[idx] = nullptr;
    g_online[idx].store(false);

    NimBLEClient* client = NimBLEDevice::createClient();
    if (client == nullptr) return;
    g_clients[idx] = client;

    client->setConnectTimeout(kConnectTimeoutMs);
    client->setClientCallbacks(new ClientCallbacks(idx), true);

    if (!client->connect(addr, true, false, true)) {
        return;  // повтор будет позже
    }

    client->discoverAttributes();

    NimBLERemoteService* service = client->getService(g_serviceUuid);
    if (service != nullptr) {
        g_writeChars[idx] = service->getCharacteristic(g_writeUuid);
    }

    if (g_writeChars[idx] == nullptr) {
        client->disconnect();
        return;
    }

    g_online[idx].store(true);
    sendPowerPacket(idx, g_strips[idx].power);
    if (g_strips[idx].power) applyColor(idx);
}

class ScanCallbacks : public NimBLEScanCallbacks {
public:
    void onResult(const NimBLEAdvertisedDevice* dev) override {
        if (dev == nullptr) return;

        const NimBLEAddress& addr = dev->getAddress();
        const uint8_t* mac = addr.getVal();
        uint8_t displayMac[6];
        for (int i = 0; i < 6; ++i) {
            displayMac[i] = mac[5 - i];
        }

        // Фильтр как в .ino: сервис FFFF либо имя с префиксом LEDnet/IOTWF.
        bool looksLikeLed = dev->isAdvertisingService(g_serviceUuid);
        if (!looksLikeLed && dev->haveName()) {
            std::string name = dev->getName();
            if (name.rfind("LEDnet", 0) == 0 || name.rfind("IOTWF", 0) == 0) {
                looksLikeLed = true;
            }
        }
        if (looksLikeLed) {
            rememberFoundDevice(displayMac, static_cast<int8_t>(dev->getRSSI()),
                                dev->haveName() ? dev->getName().c_str() : "");
        }

        for (int i = 0; i < kStripCount; i++) {
            if (memcmp(mac, g_macLe[i], 6) != 0) continue;
            if (g_online[i].load() || g_connectPending[i].load()) continue;

            if (g_devsMux == nullptr ||
                xSemaphoreTake(g_devsMux, pdMS_TO_TICKS(20)) != pdTRUE) {
                return;
            }

            bool accepted = !g_pendingValid[i] && !g_online[i].load() &&
                            !g_connectPending[i].load();
            if (accepted) {
                g_pendingAddr[i] = addr;
                g_pendingValid[i] = true;
                g_connectPending[i].store(true);
            }
            xSemaphoreGive(g_devsMux);
        }

        bool allFound = (g_online[0].load() || g_connectPending[0].load()) &&
                        (g_online[1].load() || g_connectPending[1].load());
        if (allFound && g_scan != nullptr && g_scan->isScanning()) {
            g_scan->stop();
        }
    }
};

void resetBleLinks() {
    if (g_scan != nullptr && g_scan->isScanning()) g_scan->stop();

    for (int i = 0; i < kStripCount; i++) {
        if (g_clients[i] != nullptr) {
            if (g_clients[i]->isConnected()) g_clients[i]->disconnect();
            NimBLEDevice::deleteClient(g_clients[i]);
            g_clients[i] = nullptr;
        }
        g_writeChars[i] = nullptr;
        g_online[i].store(false);
    }

    if (g_devsMux != nullptr && xSemaphoreTake(g_devsMux, portMAX_DELAY) == pdTRUE) {
        for (int i = 0; i < kStripCount; i++) {
            g_pendingValid[i] = false;
            g_connectPending[i].store(false);
        }
        xSemaphoreGive(g_devsMux);
    }

    g_lastScanMs = 0;
}

// Автопоиск: не чаще раза в SCAN_RETRY_MS, только если кто-то offline.
void startScan(uint32_t durationMs, bool force) {
    if (g_scan == nullptr) return;
    if (!force && g_online[0].load() && g_online[1].load()) return;
    if (g_scan->isScanning()) return;

    unsigned long now = millis();
    if (!force && (now - g_lastScanMs) < kScanRetryMs) return;

    g_lastScanMs = now;
    resetFoundDevices();
    g_scan->start(durationMs, false, true);
}

// Публичный strip 1..2 -> внутренний индекс 0..1; иначе -1.
int stripIndex(int strip) {
    return (strip >= 1 && strip <= kStripCount) ? strip - 1 : -1;
}

// Команды с target 0 применяются к обеим лентам.
bool targetMatches(int target, int idx) {
    return target == 0 || target == idx + 1;
}

int clampIndex(int strip) {
    return (strip <= 1) ? 0 : (kStripCount - 1);
}

}  // namespace

// ==================== ПУБЛИЧНЫЙ ИНТЕРФЕЙС ====================

bool LedNetWf::begin() {
    if (g_started) return true;
    g_started = true;

    for (int i = 0; i < kStripCount; i++) {
        g_online[i].store(false);
        g_connectPending[i].store(false);
    }

    if (g_prefs.begin("ledhub", false)) {
        loadState();
    } else {
        for (int i = 0; i < kStripCount; i++) macToLe(g_macs[i], g_macLe[i]);
    }

    g_devsMux = xSemaphoreCreateMutex();
    g_foundMux = xSemaphoreCreateMutex();

    if (!NimBLEDevice::init("ESP32S3_LED_Hub")) {
        g_started = false;
        return false;
    }
    // +9 дБм: в 2.x это setPower(dBm), а не setPower(ESP_PWR_LVL_P9).
    NimBLEDevice::setPower(9);

    g_scan = NimBLEDevice::getScan();
    if (g_scan == nullptr) {
        g_started = false;
        return false;
    }
    g_scan->setScanCallbacks(new ScanCallbacks(), false);
    g_scan->setActiveScan(true);
    g_scan->setInterval(100);
    g_scan->setWindow(99);

    requestScan(kBootScanDurationMs);
    return true;
}

void LedNetWf::loop() {
    if (!g_started) return;

    // 1. Подключаем устройства, найденные в scan-callback.
    for (int i = 0; i < kStripCount; i++) {
        if (!g_connectPending[i].exchange(false)) continue;

        NimBLEAddress addr;
        bool valid = false;
        if (g_devsMux != nullptr && xSemaphoreTake(g_devsMux, portMAX_DELAY) == pdTRUE) {
            addr = g_pendingAddr[i];
            valid = g_pendingValid[i];
            g_pendingValid[i] = false;
            xSemaphoreGive(g_devsMux);
        }
        if (valid) connectSingle(i, addr);
    }

    // 2. Периодическая проверка связи и планирование сканирования.
    if (millis() - g_lastCheckMs >= kCheckIntervalMs) {
        g_lastCheckMs = millis();

        for (int i = 0; i < kStripCount; i++) {
            if (g_online[i].load() && g_clients[i] != nullptr &&
                !g_clients[i]->isConnected()) {
                g_online[i].store(false);
            }
        }

        if (!g_online[0].load() || !g_online[1].load()) {
            startScan(kScanDurationMs, false);
        }
    }
}

bool LedNetWf::setMac(int strip, const char* mac) {
    int idx = stripIndex(strip);
    if (idx < 0 || !isValidMac(mac)) return false;

    normalizeMac(mac, g_macs[idx]);
    macToLe(g_macs[idx], g_macLe[idx]);
    saveMacs();

    resetBleLinks();
    requestScan(kScanDurationMs);
    return true;
}

void LedNetWf::getMac(int strip, char* out, size_t cap) const {
    if (out == nullptr || cap == 0) return;

    int idx = stripIndex(strip);
    if (idx < 0) {
        out[0] = '\0';
        return;
    }

    strncpy(out, g_macs[idx], cap - 1);
    out[cap - 1] = '\0';
}

bool LedNetWf::popFound(BleDeviceInfo& out) {
    if (g_foundMux == nullptr) return false;
    if (xSemaphoreTake(g_foundMux, pdMS_TO_TICKS(10)) != pdTRUE) return false;

    const bool has = g_foundCount > 0;
    if (has) {
        memcpy(out.mac, g_found[0].mac, 6);
        out.rssi = g_found[0].rssi;
        strncpy(out.name, g_found[0].name, sizeof(out.name) - 1);
        out.name[sizeof(out.name) - 1] = '\0';
        --g_foundCount;
        if (g_foundCount > 0) {
            memmove(&g_found[0], &g_found[1], sizeof(FoundDevice) * g_foundCount);
        }
    }

    xSemaphoreGive(g_foundMux);
    return has;
}

void LedNetWf::getMacBytes(int strip, uint8_t out[6]) const {
    if (out == nullptr) return;
    const int idx = stripIndex(strip);
    if (idx < 0) {
        memset(out, 0, 6);
        return;
    }
    for (int i = 0; i < 6; ++i) {
        out[i] = static_cast<uint8_t>((hexDigit(g_macs[idx][i * 3]) << 4) |
                                      hexDigit(g_macs[idx][i * 3 + 1]));
    }
}

bool LedNetWf::clearMac(int strip) {
    return setMac(strip, "00:00:00:00:00:00");
}

void LedNetWf::setPower(int strip, bool on) {
    for (int i = 0; i < kStripCount; i++) {
        if (!targetMatches(strip, i)) continue;
        g_strips[i].power = on;
        sendPowerPacket(i, on);
        if (on) applyColor(i);
    }
    saveState();
}

void LedNetWf::setRgb(int strip, Rgb rgb) {
    for (int i = 0; i < kStripCount; i++) {
        if (!targetMatches(strip, i)) continue;
        g_strips[i].rgb = rgb;
        applyColor(i);
    }
}

void LedNetWf::setBright(int strip, uint8_t bright) {
    if (bright > 100) bright = 100;

    for (int i = 0; i < kStripCount; i++) {
        if (!targetMatches(strip, i)) continue;
        g_strips[i].bright = bright;
        applyColor(i);
    }
    saveState();
}

void LedNetWf::applyState(int strip) {
    for (int i = 0; i < kStripCount; i++) {
        if (!targetMatches(strip, i)) continue;
        sendPowerPacket(i, g_strips[i].power);
        if (g_strips[i].power) applyColor(i);
    }
}

bool LedNetWf::isOnline(int strip) const {
    int idx = stripIndex(strip);
    return idx >= 0 && g_online[idx].load();
}

int LedNetWf::rssi(int strip) const {
    int idx = stripIndex(strip);
    if (idx < 0) return -127;

    NimBLEClient* client = g_clients[idx];
    return (client != nullptr && client->isConnected()) ? client->getRssi() : -127;
}

int LedNetWf::connectedCount() const {
    int count = 0;
    for (int i = 0; i < kStripCount; i++) {
        if (g_online[i].load()) count++;
    }
    return count;
}

void LedNetWf::requestScan(uint32_t durationMs) {
    if (g_scan == nullptr) return;

    // Принудительный рескан: перезапускаем даже идущее сканирование.
    if (g_scan->isScanning()) g_scan->stop();

    g_lastScanMs = millis();
    resetFoundDevices();
    g_scan->start(durationMs, false, true);
}

StripState& LedNetWf::state(int strip) {
    return g_strips[clampIndex(strip)];
}

const StripState& LedNetWf::state(int strip) const {
    return g_strips[clampIndex(strip)];
}

}  // namespace ledhub
