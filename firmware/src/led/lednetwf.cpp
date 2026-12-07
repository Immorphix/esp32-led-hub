// BLE-драйвер лент LEDnetWF (NimBLE-Arduino 2.x).
#include "led/lednetwf.h"

#include <Arduino.h>
#include <NimBLEDevice.h>
#include <Preferences.h>

#include <atomic>
#include <cstring>

#include "config.h"

namespace ledhub {
namespace {

const char* MAC_DEFAULTS[STRIP_COUNT] = {
    "e4:98:bb:79:65:17",
    "e4:98:bb:3d:af:aa",
};

NimBLEUUID SERVICE_UUID("0000ffff-0000-1000-8000-00805f9b34fb");
NimBLEUUID CHAR_WRITE_UUID("0000ff01-0000-1000-8000-00805f9b34fb");

struct Slot {
    NimBLEClient* client = nullptr;
    NimBLERemoteCharacteristic* chr = nullptr;
    NimBLEAdvertisedDevice* dev = nullptr;
    std::atomic<bool> online{false};
    std::atomic<bool> pending{false};
    char mac[18] = {};
    StripState state{};
    uint32_t lastCheckMs = 0;
    uint32_t lastScanMs = 0;
    int rssi = -127;
};

Slot g_slots[STRIP_COUNT];
Preferences g_prefs;
NimBLEScan* g_scan = nullptr;
bool g_alt = true;
bool g_inited = false;

struct FoundDevice {
    char mac[18];
    char name[32];
    int rssi;
};
FoundDevice g_found[12];
int g_foundCount = 0;

uint8_t checksum(const uint8_t* data, size_t len) {
    uint16_t sum = 0;
    for (size_t i = 0; i < len; ++i) {
        sum += data[i];
    }
    return static_cast<uint8_t>(sum & 0xFF);
}

bool validMac(const char* value) {
    if (value == nullptr || std::strlen(value) != 17) {
        return false;
    }
    for (int i = 0; i < 17; ++i) {
        if (i % 3 == 2) {
            if (value[i] != ':') {
                return false;
            }
        } else if (!isxdigit(static_cast<unsigned char>(value[i]))) {
            return false;
        }
    }
    return true;
}

void normalizeMac(const char* in, char out[18]) {
    size_t i = 0;
    for (; i < 17 && in[i] != '\0'; ++i) {
        const char c = in[i];
        out[i] = (c >= 'A' && c <= 'F') ? static_cast<char>(c - 'A' + 'a') : c;
    }
    out[i] = '\0';
}

void saveMacs() {
    g_prefs.putString("mac0", g_slots[0].mac);
    g_prefs.putString("mac1", g_slots[1].mac);
}

void saveState() {
    g_prefs.putBool("alt", g_alt);
    g_prefs.putBool("p0", g_slots[0].state.power);
    g_prefs.putBool("p1", g_slots[1].state.power);
    g_prefs.putUChar("b0", g_slots[0].state.bright);
    g_prefs.putUChar("b1", g_slots[1].state.bright);
    g_prefs.putUChar("r0", g_slots[0].state.rgb.r);
    g_prefs.putUChar("g0", g_slots[0].state.rgb.g);
    g_prefs.putUChar("b_r0", g_slots[0].state.rgb.b);
    g_prefs.putUChar("r1", g_slots[1].state.rgb.r);
    g_prefs.putUChar("g1", g_slots[1].state.rgb.g);
    g_prefs.putUChar("b_r1", g_slots[1].state.rgb.b);
}

void loadState() {
    for (int index = 0; index < STRIP_COUNT; ++index) {
        const char* pKey = index == 0 ? "p0" : "p1";
        const char* bKey = index == 0 ? "b0" : "b1";
        const char* rKey = index == 0 ? "r0" : "r1";
        const char* gKey = index == 0 ? "g0" : "g1";
        const char* brKey = index == 0 ? "b_r0" : "b_r1";
        StripState& state = g_slots[index].state;
        state.power = g_prefs.getBool(pKey, true);
        state.bright = g_prefs.getUChar(bKey, 100);
        state.rgb.r = g_prefs.getUChar(rKey, 255);
        state.rgb.g = g_prefs.getUChar(gKey, 190);
        state.rgb.b = g_prefs.getUChar(brKey, 110);
        if (state.bright > 100) {
            state.bright = 100;
        }
        String mac = g_prefs.getString(index == 0 ? "mac0" : "mac1", MAC_DEFAULTS[index]);
        if (mac.length() == 17 && validMac(mac.c_str())) {
            normalizeMac(mac.c_str(), g_slots[index].mac);
        } else {
            normalizeMac(MAC_DEFAULTS[index], g_slots[index].mac);
        }
    }
    g_alt = g_prefs.getBool("alt", true);
}

void ledColor(uint8_t r, uint8_t g, uint8_t b) {
    rgbLedWrite(STATUS_LED_PIN_1, r, g, b);
    rgbLedWrite(STATUS_LED_PIN_2, r, g, b);
}

void markOffline(int index, const char* why) {
    if (g_slots[index].online.exchange(false)) {
        Serial.printf("[BLE] Лента #%d OFFLINE (%s)\n", index + 1, why);
    }
}

bool writeCharacteristic(int index, const uint8_t* data, size_t len, const char* what) {
    if (!g_slots[index].online.load() || g_slots[index].chr == nullptr) {
        return false;
    }
    if (!g_slots[index].chr->writeValue(data, len, false)) {
        markOffline(index, what);
        return false;
    }
    return true;
}

bool sendPowerPacket(int index, bool on) {
    if (g_alt) {
        uint8_t cmd[12] = {0x00, 0x01, 0x80, 0x00, 0x00, 0x04,
                           0x05, 0x0B, 0x71, static_cast<uint8_t>(on ? 0x23 : 0x24),
                           0x0F, 0x00};
        cmd[11] = checksum(&cmd[8], 3);
        return writeCharacteristic(index, cmd, sizeof(cmd), "power write failed");
    }
    uint8_t cmd[4] = {0x71, static_cast<uint8_t>(on ? 0x23 : 0x24), 0x0F, 0x00};
    cmd[3] = checksum(cmd, 3);
    return writeCharacteristic(index, cmd, sizeof(cmd), "power write failed");
}

bool sendColorPacket(int index, uint8_t r, uint8_t g, uint8_t b) {
    if (g_alt) {
        uint8_t cmd[16] = {0x00, 0x01, 0x80, 0x00, 0x00, 0x08, 0x09, 0x0B,
                           0x31, r, g, b, 0x00, 0xF0, 0x0F, 0x00};
        cmd[15] = checksum(&cmd[8], 7);
        return writeCharacteristic(index, cmd, sizeof(cmd), "color write failed");
    }
    uint8_t cmd[8] = {0x31, r, g, b, 0x00, 0xF0, 0x0F, 0x00};
    cmd[7] = checksum(cmd, 7);
    return writeCharacteristic(index, cmd, sizeof(cmd), "color write failed");
}

uint8_t scaleChannel(uint8_t value, uint8_t percent) {
    return static_cast<uint8_t>(static_cast<uint16_t>(value) * percent / 100);
}

void applyColor(int index) {
    const StripState& state = g_slots[index].state;
    sendColorPacket(index, scaleChannel(state.rgb.r, state.bright),
                    scaleChannel(state.rgb.g, state.bright),
                    scaleChannel(state.rgb.b, state.bright));
}

void resetFound() {
    g_foundCount = 0;
    for (auto& device : g_found) {
        device.mac[0] = '\0';
        device.name[0] = '\0';
        device.rssi = -127;
    }
}

bool isFound(const char* mac) {
    for (int i = 0; i < g_foundCount; ++i) {
        if (std::strcmp(g_found[i].mac, mac) == 0) {
            return true;
        }
    }
    return false;
}

void rememberFound(const char* mac, const char* name, int rssi) {
    if (g_foundCount >= 12 || isFound(mac)) {
        return;
    }
    FoundDevice& device = g_found[g_foundCount++];
    std::strncpy(device.mac, mac, 17);
    device.mac[17] = '\0';
    std::strncpy(device.name, name != nullptr ? name : "", 31);
    device.name[31] = '\0';
    device.rssi = rssi;
}

class ClientCallbacks : public NimBLEClientCallbacks {
public:
    explicit ClientCallbacks(int index) : index_(index) {}
    void onDisconnect(NimBLEClient* client, int reason) override {
        (void)client;
        g_slots[index_].online.store(false);
        Serial.printf("[BLE] Лента #%d отключилась (reason=%d)\n", index_ + 1, reason);
    }

private:
    int index_;
};

void connectSlot(int index) {
    Slot& slot = g_slots[index];
    NimBLEAdvertisedDevice* dev = slot.dev;
    if (dev == nullptr) {
        return;
    }

    if (slot.client != nullptr) {
        if (slot.client->isConnected()) {
            slot.client->disconnect();
        }
        NimBLEDevice::deleteClient(slot.client);
        slot.client = nullptr;
    }
    slot.chr = nullptr;
    slot.online.store(false);

    slot.client = NimBLEDevice::createClient();
    slot.client->setConnectTimeout(3000);
    slot.client->setClientCallbacks(new ClientCallbacks(index), true);

    Serial.printf("[BLE] Подключаюсь к Ленте #%d (%s)... ", index + 1, slot.mac);
    if (!slot.client->connect(dev->getAddress(), true, false, true)) {
        Serial.println("СБОЙ (повторю позже)");
        return;
    }
    slot.client->discoverAttributes();
    NimBLERemoteService* service = slot.client->getService(SERVICE_UUID);
    if (service != nullptr) {
        slot.chr = service->getCharacteristic(CHAR_WRITE_UUID);
    }
    if (slot.chr == nullptr) {
        Serial.println("ОШИБКА (не найдена хар-ка FF01)");
        slot.client->disconnect();
        slot.online.store(false);
        return;
    }

    slot.online.store(true);
    slot.rssi = dev->getRSSI();
    Serial.println("ГОТОВО!");
    sendPowerPacket(index, slot.state.power);
    if (slot.state.power) {
        applyColor(index);
    }
}

class ScanCallbacks : public NimBLEScanCallbacks {
    void onResult(const NimBLEAdvertisedDevice* dev) override {
        if (dev == nullptr) {
            return;
        }
        const std::string macString = dev->getAddress().toString();
        const char* mac = macString.c_str();
        const std::string nameString = dev->haveName() ? dev->getName() : std::string();
        bool looksLikeLed = dev->isAdvertisingService(SERVICE_UUID);
        if (!looksLikeLed && nameString.rfind("LEDnet", 0) == 0) {
            looksLikeLed = true;
        }
        if (!looksLikeLed && nameString.rfind("IOTWF", 0) == 0) {
            looksLikeLed = true;
        }
        if (looksLikeLed && !isFound(mac)) {
            rememberFound(mac, nameString.c_str(), dev->getRSSI());
            Serial.printf("[FOUND] %d %s %d %s\n", g_foundCount, mac, dev->getRSSI(),
                          nameString.c_str());
        }

        for (int index = 0; index < STRIP_COUNT; ++index) {
            Slot& slot = g_slots[index];
            if (std::strcmp(mac, slot.mac) != 0 || slot.online.load() || slot.pending.load()) {
                continue;
            }
            slot.dev = new NimBLEAdvertisedDevice(*dev);
            slot.pending.store(true);
            Serial.printf("[SCAN] Найдена Лента #%d (%s), RSSI: %d\n", index + 1, mac,
                          dev->getRSSI());
        }

        const bool allFound = (g_slots[0].online.load() || g_slots[0].pending.load()) &&
                              (g_slots[1].online.load() || g_slots[1].pending.load());
        if (allFound && g_scan != nullptr && g_scan->isScanning()) {
            g_scan->stop();
        }
    }
};

void requestScanInternal(uint32_t durationMs, bool force) {
    if (g_scan == nullptr) {
        return;
    }
    const bool allOnline = g_slots[0].online.load() && g_slots[1].online.load();
    if (!force && allOnline) {
        return;
    }
    if (g_scan->isScanning()) {
        return;
    }
    const uint32_t now = millis();
    if (!force && now - g_slots[0].lastScanMs < BLE_SCAN_RETRY_MS) {
        return;
    }
    g_slots[0].lastScanMs = now;
    g_slots[1].lastScanMs = now;
    resetFound();
    if (g_scan->start(durationMs, false, true)) {
        Serial.println("[AUTO] Поиск лент...");
    }
}

}  // namespace

bool LedNetWf::begin() {
    if (g_inited) {
        return true;
    }
    g_prefs.begin("ledhub", false);
    loadState();

    NimBLEDevice::init("ESP32S3_LED_Hub");
    g_scan = NimBLEDevice::getScan();
    g_scan->setScanCallbacks(new ScanCallbacks(), false);
    g_scan->setActiveScan(true);
    g_scan->setInterval(100);
    g_scan->setWindow(99);
    g_inited = true;
    requestScanInternal(6000, true);
    return true;
}

void LedNetWf::loop() {
    for (int index = 0; index < STRIP_COUNT; ++index) {
        Slot& slot = g_slots[index];
        if (slot.pending.exchange(false)) {
            connectSlot(index);
        }
        const uint32_t now = millis();
        if (now - slot.lastCheckMs >= BLE_CHECK_INTERVAL_MS) {
            slot.lastCheckMs = now;
            if (slot.online.load() && slot.client != nullptr && !slot.client->isConnected()) {
                slot.online.store(false);
            }
        }
    }
    requestScanInternal(BLE_SCAN_DURATION_MS, false);
}

bool LedNetWf::setMac(int strip, const char* mac) {
    if (strip < 1 || strip > STRIP_COUNT || !validMac(mac)) {
        return false;
    }
    normalizeMac(mac, g_slots[strip - 1].mac);
    saveMacs();
    requestScanInternal(3000, true);
    return true;
}

void LedNetWf::getMac(int strip, char* out, size_t cap) const {
    if (strip < 1 || strip > STRIP_COUNT || out == nullptr || cap == 0) {
        return;
    }
    std::strncpy(out, g_slots[strip - 1].mac, cap - 1);
    out[cap - 1] = '\0';
}

void LedNetWf::setPower(int strip, bool on) {
    const int first = strip == 0 ? 1 : strip;
    const int last = strip == 0 ? STRIP_COUNT : strip;
    for (int index = first; index <= last; ++index) {
        g_slots[index - 1].state.power = on;
        sendPowerPacket(index - 1, on);
        if (on) {
            applyColor(index - 1);
        }
    }
    saveState();
}

void LedNetWf::setRgb(int strip, Rgb rgb) {
    const int first = strip == 0 ? 1 : strip;
    const int last = strip == 0 ? STRIP_COUNT : strip;
    for (int index = first; index <= last; ++index) {
        g_slots[index - 1].state.rgb = rgb;
        applyColor(index - 1);
    }
}

void LedNetWf::setBright(int strip, uint8_t bright) {
    if (bright > 100) {
        bright = 100;
    }
    const int first = strip == 0 ? 1 : strip;
    const int last = strip == 0 ? STRIP_COUNT : strip;
    for (int index = first; index <= last; ++index) {
        g_slots[index - 1].state.bright = bright;
        applyColor(index - 1);
    }
    saveState();
}

void LedNetWf::applyState(int strip) {
    const int index = strip - 1;
    if (index < 0 || index >= STRIP_COUNT) {
        return;
    }
    sendPowerPacket(index, g_slots[index].state.power);
    if (g_slots[index].state.power) {
        applyColor(index);
    }
}

bool LedNetWf::isOnline(int strip) const {
    if (strip < 1 || strip > STRIP_COUNT) {
        return false;
    }
    return g_slots[strip - 1].online.load();
}

int LedNetWf::rssi(int strip) const {
    if (strip < 1 || strip > STRIP_COUNT) {
        return -127;
    }
    return g_slots[strip - 1].rssi;
}

int LedNetWf::connectedCount() const {
    return (g_slots[0].online.load() ? 1 : 0) + (g_slots[1].online.load() ? 1 : 0);
}

void LedNetWf::requestScan(uint32_t durationMs) {
    requestScanInternal(durationMs, true);
}

StripState& LedNetWf::state(int strip) {
    const int index = (strip < 1 || strip > STRIP_COUNT) ? 0 : strip - 1;
    return g_slots[index].state;
}

const StripState& LedNetWf::state(int strip) const {
    const int index = (strip < 1 || strip > STRIP_COUNT) ? 0 : strip - 1;
    return g_slots[index].state;
}

}  // namespace ledhub
