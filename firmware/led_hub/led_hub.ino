/*
 * ESP32-S3 LED HUB — управление двумя лентами LEDnetWF по BLE.
 *
 * FW 1.3.0:
 *  - неблокирующее сканирование BLE (Serial остаётся отзывчивым);
 *  - неблокирующий построчный разбор команд;
 *  - ранний [READY] для автоопределения платы приложением;
 *  - команды info/ping/ver/baud/bri/scan/reboot;
 *  - смена скорости UART с сохранением в NVS (восстановление: кнопка при старте);
 *  - обработка обрыва BLE и ошибок записи;
 *  - сохранение питания/яркости/протокола в NVS;
 *  - короткое нажатие кнопки — ВКЛ/ВЫКЛ, долгое — переподключение лент.
 */

#include <Arduino.h>
#include <NimBLEDevice.h>
#include <Preferences.h>
#include <ctype.h>
#include <atomic>

#define FW_VERSION "1.3.0"

// Пины встроенного адресного RGB-светодиода на разных ревизиях ESP32-S3
#define RGB_PIN_1 48
#define RGB_PIN_2 38

// Пин тактовой кнопки: GPIO 4 -> GND (внутренняя подтяжка)
#define SWITCH_PIN 4

// Яркость индикатора статуса (1..255)
#define LED_BRIGHTNESS 2

// Максимальная скорость, которую разрешаем устанавливать командой baud
#define MAX_BAUD 2000000UL

// Точные MAC-адреса лент LEDnetWF
// MAC-адреса LEDnetWF (дефолты, можно переопределить через NVS командами mac)
const char* STRIP_MAC_DEFAULTS[2] = {
  "e4:98:bb:79:65:17", // Лента #1
  "e4:98:bb:3d:af:aa"  // Лента #2
};
char stripMacs[2][18] = {
  "e4:98:bb:79:65:17",
  "e4:98:bb:3d:af:aa"
};

static NimBLEUUID SERVICE_UUID("0000ffff-0000-1000-8000-00805f9b34fb");
static NimBLEUUID CHAR_WRITE_UUID("0000ff01-0000-1000-8000-00805f9b34fb");

struct StripState {
  bool power;
  uint8_t r;
  uint8_t g;
  uint8_t b;
  uint8_t bright;
};

StripState strips[2] = {
  {true, 255, 190, 110, 100},
  {true, 255, 190, 110, 100}
};

bool useAltProtocol = true;
bool ledPowerOn = true;

NimBLEClient* clients[2] = {nullptr, nullptr};
NimBLERemoteCharacteristic* writeChars[2] = {nullptr, nullptr};
NimBLEAdvertisedDevice* devs[2] = {nullptr, nullptr};
std::atomic<bool> online[2];
std::atomic<bool> connectPending[2];
std::atomic<bool> statusDirty;

SemaphoreHandle_t devsMux = nullptr;
NimBLEScan* pScan = nullptr;
Preferences prefs;

unsigned long lastCheckTime = 0;
unsigned long lastScanAt = 0;
const unsigned long CHECK_INTERVAL = 4000;
const unsigned long SCAN_RETRY_MS = 5000;
const uint32_t SCAN_DURATION_MS = 3000;

// Кнопка
bool buttonLastReading = HIGH;
bool buttonStableState = HIGH;
unsigned long lastDebounceTime = 0;
unsigned long buttonDownAt = 0;
bool buttonLongHandled = false;
const unsigned long DEBOUNCE_DELAY = 50;
const unsigned long LONG_PRESS_MS = 1500;

// ================= НИЗКОУРОВНЕВЫЕ ОПЕРАЦИИ =================

void setStatusLed(uint8_t r, uint8_t g, uint8_t b) {
  rgbLedWrite(RGB_PIN_1, r, g, b);
  rgbLedWrite(RGB_PIN_2, r, g, b);
}

uint8_t calcChecksum(uint8_t* data, size_t len) {
  uint16_t sum = 0;
  for (size_t i = 0; i < len; i++) sum += data[i];
  return (uint8_t)(sum & 0xFF);
}

bool stripReady(int idx) {
  return online[idx].load() && writeChars[idx] != nullptr;
}

void updateStatusLed() {
  int connectedCount = (online[0].load() ? 1 : 0) + (online[1].load() ? 1 : 0);

  if (connectedCount == 2) {
    setStatusLed(0, LED_BRIGHTNESS, 0);              // зелёный
  } else if (connectedCount == 1) {
    setStatusLed(LED_BRIGHTNESS, LED_BRIGHTNESS, 0); // жёлтый
  } else {
    setStatusLed(LED_BRIGHTNESS, 0, 0);              // красный
  }
  statusDirty.store(false);
}

void markOffline(int idx, const char* why) {
  if (online[idx].exchange(false)) {
    Serial.printf("[BLE] Лента #%d OFFLINE (%s)\n", idx + 1, why);
  }
  statusDirty.store(true);
}

// ================= ПАКЕТЫ LEDnetWF =================

bool sendPowerPacket(int idx, bool on) {
  if (!stripReady(idx)) return false;

  uint8_t cmd[12];
  if (useAltProtocol) {
    uint8_t p[12] = {0x00, 0x01, 0x80, 0x00, 0x00, 0x04, 0x05, 0x0B, 0x71, (uint8_t)(on ? 0x23 : 0x24), 0x0F, 0x00};
    memcpy(cmd, p, sizeof(p));
    cmd[11] = calcChecksum(&cmd[8], 3);
    if (!writeChars[idx]->writeValue(cmd, sizeof(cmd), false)) {
      markOffline(idx, "power write failed");
      return false;
    }
  } else {
    uint8_t p[4] = {0x71, (uint8_t)(on ? 0x23 : 0x24), 0x0F, 0x00};
    memcpy(cmd, p, sizeof(p));
    cmd[3] = calcChecksum(cmd, 3);
    if (!writeChars[idx]->writeValue(cmd, sizeof(cmd), false)) {
      markOffline(idx, "power write failed");
      return false;
    }
  }
  return true;
}

bool sendColorPacket(int idx, uint8_t r, uint8_t g, uint8_t b) {
  if (!stripReady(idx)) return false;

  if (useAltProtocol) {
    uint8_t cmd[16] = {0x00, 0x01, 0x80, 0x00, 0x00, 0x08, 0x09, 0x0B, 0x31, r, g, b, 0x00, 0xF0, 0x0F, 0x00};
    cmd[15] = calcChecksum(&cmd[8], 7);
    if (!writeChars[idx]->writeValue(cmd, sizeof(cmd), false)) {
      markOffline(idx, "color write failed");
      return false;
    }
  } else {
    uint8_t cmd[8] = {0x31, r, g, b, 0x00, 0xF0, 0x0F, 0x00};
    cmd[7] = calcChecksum(cmd, 7);
    if (!writeChars[idx]->writeValue(cmd, sizeof(cmd), false)) {
      markOffline(idx, "color write failed");
      return false;
    }
  }
  return true;
}

uint8_t scaleChannel(uint8_t value, uint8_t percent) {
  return (uint8_t)((uint16_t)value * percent / 100);
}

void applyColor(int idx) {
  sendColorPacket(idx,
                  scaleChannel(strips[idx].r, strips[idx].bright),
                  scaleChannel(strips[idx].g, strips[idx].bright),
                  scaleChannel(strips[idx].b, strips[idx].bright));
}

// ================= СОСТОЯНИЕ И NVS =================

bool isValidMac(const char* s) {
  if (!s) return false;
  if (strlen(s) != 17) return false;
  for (int i = 0; i < 17; i++) {
    if (i % 3 == 2) { if (s[i] != ':') return false; }
    else if (!isxdigit((unsigned char)s[i])) return false;
  }
  return true;
}

void normalizeMac(const char* in, char out[18]) {
  for (int i = 0; i < 17 && in[i]; i++) {
    char c = in[i];
    out[i] = (c >= 'A' && c <= 'F') ? (char)(c - 'A' + 'a') : c;
  }
  out[17] = 0;
}

void saveMacs() {
  prefs.putString("mac0", stripMacs[0]);
  prefs.putString("mac1", stripMacs[1]);
}

void loadMacs() {
  String m0 = prefs.getString("mac0", STRIP_MAC_DEFAULTS[0]);
  String m1 = prefs.getString("mac1", STRIP_MAC_DEFAULTS[1]);
  if (m0.length() == 17 && isValidMac(m0.c_str())) normalizeMac(m0.c_str(), stripMacs[0]);
  else normalizeMac(STRIP_MAC_DEFAULTS[0], stripMacs[0]);
  if (m1.length() == 17 && isValidMac(m1.c_str())) normalizeMac(m1.c_str(), stripMacs[1]);
  else normalizeMac(STRIP_MAC_DEFAULTS[1], stripMacs[1]);
}

void saveState() {
  prefs.putBool("alt", useAltProtocol);
  prefs.putBool("p0", strips[0].power);
  prefs.putBool("p1", strips[1].power);
  prefs.putUChar("b0", strips[0].bright);
  prefs.putUChar("b1", strips[1].bright);
  prefs.putUChar("r0", strips[0].r);
  prefs.putUChar("g0", strips[0].g);
  prefs.putUChar("b_r0", strips[0].b);
  prefs.putUChar("r1", strips[1].r);
  prefs.putUChar("g1", strips[1].g);
  prefs.putUChar("b_r1", strips[1].b);
}

void loadState() {
  loadMacs();
  useAltProtocol = prefs.getBool("alt", true);
  for (int i = 0; i < 2; i++) {
    const char* pKey = (i == 0) ? "p0" : "p1";
    const char* brKey = (i == 0) ? "b0" : "b1";
    const char* rKey = (i == 0) ? "r0" : "r1";
    const char* gKey = (i == 0) ? "g0" : "g1";
    const char* bKey = (i == 0) ? "b_r0" : "b_r1";
    strips[i].power = prefs.getBool(pKey, true);
    strips[i].bright = prefs.getUChar(brKey, 100);
    strips[i].r = prefs.getUChar(rKey, 255);
    strips[i].g = prefs.getUChar(gKey, 190);
    strips[i].b = prefs.getUChar(bKey, 110);
    if (strips[i].bright > 100) strips[i].bright = 100;
  }
  ledPowerOn = strips[0].power && strips[1].power;
}

// ================= ПОДКЛЮЧЕНИЕ =================

class ClientCallbacks : public NimBLEClientCallbacks {
  int idx;
public:
  ClientCallbacks(int i) : idx(i) {}

  void onDisconnect(NimBLEClient* pClient, int reason) override {
    (void)pClient;
    online[idx].store(false);
    statusDirty.store(true);
    Serial.printf("[BLE] Лента #%d отключилась (reason=%d)\n", idx + 1, reason);
  }
};

struct FoundDevice {
  char mac[18];
  char name[32];
  int rssi;
};

static FoundDevice foundDevices[12];
static int foundCount = 0;

static void resetFoundDevices() {
  foundCount = 0;
  for (int i = 0; i < 12; i++) { foundDevices[i].mac[0] = 0; foundDevices[i].name[0] = 0; foundDevices[i].rssi = -127; }
}

static bool isFoundDevice(const char* mac) {
  for (int i = 0; i < foundCount; i++) {
    if (strcmp(foundDevices[i].mac, mac) == 0) return true;
  }
  return false;
}

static void rememberFoundDevice(const char* mac, const char* name, int rssi) {
  if (foundCount >= 12 || isFoundDevice(mac)) return;
  strncpy(foundDevices[foundCount].mac, mac, 17); foundDevices[foundCount].mac[17] = 0;
  strncpy(foundDevices[foundCount].name, name ? name : "", 31); foundDevices[foundCount].name[31] = 0;
  foundDevices[foundCount].rssi = rssi;
  foundCount++;
}

class ScanCallbacks : public NimBLEScanCallbacks {
  void onResult(const NimBLEAdvertisedDevice* dev) override {
    std::string mac = dev->getAddress().toString();

    bool looksLikeLed = dev->isAdvertisingService(SERVICE_UUID);
    std::string name = dev->haveName() ? dev->getName() : std::string("");
    if (!looksLikeLed && name.rfind("LEDnet", 0) == 0) looksLikeLed = true;
    if (!looksLikeLed && name.rfind("IOTWF", 0) == 0) looksLikeLed = true;

    if (looksLikeLed && !isFoundDevice(mac.c_str())) {
      rememberFoundDevice(mac.c_str(), name.c_str(), dev->getRSSI());
      Serial.printf("[FOUND] %d %s %d %s\n", foundCount, mac.c_str(), dev->getRSSI(), name.c_str());
    }

    for (int i = 0; i < 2; i++) {
      if (mac != stripMacs[i]) continue;
      if (online[i].load() || connectPending[i].load()) continue;
      if (xSemaphoreTake(devsMux, pdMS_TO_TICKS(20)) != pdTRUE) return;

      bool accepted = (devs[i] == nullptr && !online[i].load() && !connectPending[i].load());
      if (accepted) {
        devs[i] = new NimBLEAdvertisedDevice(*dev);
        connectPending[i].store(true);
      }
      xSemaphoreGive(devsMux);

      if (accepted) {
        Serial.printf("[SCAN] Найдена Лента #%d (%s), RSSI: %d\n",
                      i + 1, mac.c_str(), dev->getRSSI());
      }
    }

    bool allFound = (online[0].load() || connectPending[0].load()) &&
                    (online[1].load() || connectPending[1].load());
    if (allFound && pScan != nullptr && pScan->isScanning()) {
      pScan->stop();
    }
  }
};

void connectSingle(int idx, NimBLEAdvertisedDevice* dev) {
  if (dev == nullptr) return;

  if (clients[idx] != nullptr) {
    if (clients[idx]->isConnected()) clients[idx]->disconnect();
    NimBLEDevice::deleteClient(clients[idx]);
    clients[idx] = nullptr;
  }
  writeChars[idx] = nullptr;
  online[idx].store(false);

  clients[idx] = NimBLEDevice::createClient();
  clients[idx]->setConnectTimeout(3000);
  clients[idx]->setClientCallbacks(new ClientCallbacks(idx), true);

  Serial.printf("[BLE] Подключаюсь к Ленте #%d (%s)... ", idx + 1, stripMacs[idx]);
  if (clients[idx]->connect(dev)) {
    NimBLERemoteService* srv = clients[idx]->getService(SERVICE_UUID);
    if (srv != nullptr) {
      writeChars[idx] = srv->getCharacteristic(CHAR_WRITE_UUID);
    }

    if (writeChars[idx] != nullptr) {
      online[idx].store(true);
      statusDirty.store(true);
      Serial.println("ГОТОВО!");
      sendPowerPacket(idx, strips[idx].power);
      if (strips[idx].power) applyColor(idx);
    } else {
      Serial.println("ОШИБКА (не найдена хар-ка FF01)");
      clients[idx]->disconnect();
    }
  } else {
    Serial.println("СБОЙ (повторю позже)");
  }
}

void resetBleLinks() {
  if (pScan != nullptr && pScan->isScanning()) pScan->stop();

  for (int i = 0; i < 2; i++) {
    if (clients[i] != nullptr) {
      if (clients[i]->isConnected()) clients[i]->disconnect();
      NimBLEDevice::deleteClient(clients[i]);
      clients[i] = nullptr;
    }
    writeChars[i] = nullptr;
    online[i].store(false);
  }

  if (xSemaphoreTake(devsMux, portMAX_DELAY) == pdTRUE) {
    for (int i = 0; i < 2; i++) {
      if (devs[i] != nullptr) {
        delete devs[i];
        devs[i] = nullptr;
      }
      connectPending[i].store(false);
    }
    xSemaphoreGive(devsMux);
  }

  statusDirty.store(true);
  lastScanAt = 0;
  Serial.println("[BLE] Связи сброшены, запускаю поиск заново");
}

void requestScan(uint32_t durationMs, bool force = false) {
  if (pScan == nullptr) return;
  if (!force && online[0].load() && online[1].load()) return;
  if (pScan->isScanning()) return;

  unsigned long now = millis();
  if (!force && (now - lastScanAt) < SCAN_RETRY_MS) return;

  lastScanAt = now;
  resetFoundDevices();
  if (pScan->start(durationMs, false, true)) {
    Serial.printf("[AUTO] Поиск лент (%s%s)...\n",
                  !online[0].load() ? "#1 " : "",
                  !online[1].load() ? "#2" : "");
  }
}

// ================= КОМАНДЫ ПИТАНИЯ/ЦВЕТА =================

void setPower(int target, bool on) {
  if (target == -1) ledPowerOn = on;

  for (int i = 0; i < 2; i++) {
    if (target != -1 && target != i) continue;
    strips[i].power = on;
    sendPowerPacket(i, on);
    if (on) applyColor(i);
  }

  Serial.printf("-> Питание %s (цель: %s)\n", on ? "ВКЛ" : "ВЫКЛ",
                target == -1 ? "ОБЕ" : (target == 0 ? "#1" : "#2"));
  saveState();
  Serial.println("[OK] power");
}

void setColor(int target, uint8_t r, uint8_t g, uint8_t b) {
  for (int i = 0; i < 2; i++) {
    if (target != -1 && target != i) continue;
    strips[i].r = r;
    strips[i].g = g;
    strips[i].b = b;
    applyColor(i);
  }

  Serial.printf("-> Цвет RGB(%d, %d, %d) (цель: %s)\n", r, g, b,
                target == -1 ? "ОБЕ" : (target == 0 ? "#1" : "#2"));
  Serial.println("[OK] rgb");
}

void setBrightness(int target, uint8_t percent) {
  if (percent > 100) percent = 100;

  for (int i = 0; i < 2; i++) {
    if (target != -1 && target != i) continue;
    strips[i].bright = percent;
    applyColor(i);
  }

  Serial.printf("-> Яркость %d%% (цель: %s)\n", percent,
                target == -1 ? "ОБЕ" : (target == 0 ? "#1" : "#2"));
  saveState();
  Serial.println("[OK] bri");
}

// ================= SERIAL =================

char lineBuf[96];
size_t lineLen = 0;
bool lineOverflow = false;

void printStatus() {
  int rssi[2] = {-127, -127};
  for (int i = 0; i < 2; i++) {
    if (clients[i] != nullptr && clients[i]->isConnected()) {
      rssi[i] = clients[i]->getRssi();
    }
  }
  Serial.printf("[STATUS] Лента #1: %s | Лента #2: %s | Протокол: %s | RSSI: %d/%d | Яркость: %d%%/%d%%\n",
                online[0].load() ? "ONLINE" : "OFFLINE",
                online[1].load() ? "ONLINE" : "OFFLINE",
                useAltProtocol ? "ALT" : "STD",
                rssi[0], rssi[1],
                strips[0].bright, strips[1].bright);
}

void printStatusJson() {
  int rssi[2] = {-127, -127};
  for (int i = 0; i < 2; i++) {
    if (clients[i] != nullptr && clients[i]->isConnected()) {
      rssi[i] = clients[i]->getRssi();
    }
  }
  uint32_t configuredBaud = prefs.getUInt("baud", 115200);
  Serial.printf("{\"type\":\"status\",\"fw\":\"%s\",\"mode\":\"%s\",\"baud\":%lu,\"uptime\":%lu,\"heap\":%u,\"strips\":[",
                FW_VERSION,
                useAltProtocol ? "ALT" : "STD",
                (unsigned long)configuredBaud,
                (unsigned long)(millis() / 1000),
                (unsigned)ESP.getFreeHeap());
  for (int i = 0; i < 2; i++) {
    Serial.printf("%s{\"id\":%d,\"mac\":\"%s\",\"online\":%s,\"rssi\":%d,\"power\":%s,\"r\":%u,\"g\":%u,\"b\":%u,\"bright\":%u}",
                  (i == 0 ? "" : ","),
                  i + 1,
                  stripMacs[i],
                  online[i].load() ? "true" : "false",
                  rssi[i],
                  strips[i].power ? "true" : "false",
                  (unsigned)strips[i].r,
                  (unsigned)strips[i].g,
                  (unsigned)strips[i].b,
                  (unsigned)strips[i].bright);
  }
  Serial.println("]}");
}

void printInfo() {
  uint32_t configuredBaud = prefs.getUInt("baud", 115200);
  Serial.printf("[INFO] FW=%s Chip=%s Mode=%s Baud=%lu Uptime=%lu Heap=%u\n",
                FW_VERSION,
                ESP.getChipModel(),
                useAltProtocol ? "ALT" : "STD",
                (unsigned long)configuredBaud,
                (unsigned long)(millis() / 1000),
                (unsigned)ESP.getFreeHeap());
}

void handleCommand(char* cmd) {
  while (*cmd == ' ') cmd++;
  int len = strlen(cmd);
  while (len > 0 && (cmd[len - 1] == ' ' || cmd[len - 1] == '\r')) cmd[--len] = 0;
  if (len == 0) return;

  for (int i = 0; i < len; i++) cmd[i] = (char)tolower((unsigned char)cmd[i]);

  int target = -1;
  if (cmd[0] == '1' && cmd[1] == ' ') {
    target = 0;
    cmd += 2;
  } else if (cmd[0] == '2' && cmd[1] == ' ') {
    target = 1;
    cmd += 2;
  }

  if (strcmp(cmd, "on") == 0) {
    setPower(target, true);
  } else if (strcmp(cmd, "off") == 0) {
    setPower(target, false);
  } else if (strcmp(cmd, "red") == 0) {
    setColor(target, 255, 0, 0);
  } else if (strcmp(cmd, "green") == 0) {
    setColor(target, 0, 255, 0);
  } else if (strcmp(cmd, "blue") == 0) {
    setColor(target, 0, 0, 255);
  } else if (strcmp(cmd, "white") == 0) {
    setColor(target, 255, 255, 255);
  } else if (strncmp(cmd, "rgb ", 4) == 0) {
    int r = 0, g = 0, b = 0;
    if (sscanf(cmd + 4, "%d %d %d", &r, &g, &b) == 3) {
      setColor(target, constrain(r, 0, 255), constrain(g, 0, 255), constrain(b, 0, 255));
    } else {
      Serial.println("[ERR] rgb требует 3 числа: rgb R G B");
    }
  } else if (strncmp(cmd, "bri ", 4) == 0 || strncmp(cmd, "bright ", 7) == 0) {
    const char* value = (strncmp(cmd, "bri ", 4) == 0) ? cmd + 4 : cmd + 7;
    int pct = atoi(value);
    if (pct < 0) pct = 0;
    if (pct > 100) pct = 100;
    setBrightness(target, (uint8_t)pct);
  } else if (strcmp(cmd, "status json") == 0) {
    printStatusJson();
  } else if (strcmp(cmd, "status") == 0) {
    printStatus();
  } else if (strcmp(cmd, "info") == 0) {
    printInfo();
  } else if (strcmp(cmd, "ping") == 0) {
    Serial.println("[PONG]");
  } else if (strcmp(cmd, "ver") == 0 || strcmp(cmd, "version") == 0) {
    Serial.printf("[VERSION] %s\n", FW_VERSION);
  } else if (strcmp(cmd, "mode") == 0) {
    useAltProtocol = !useAltProtocol;
    prefs.putBool("alt", useAltProtocol);
    Serial.printf("[MODE] Протокол: %s\n", useAltProtocol ? "ALT" : "STD");
    Serial.println("[OK] mode");
  } else if (strncmp(cmd, "mode ", 5) == 0) {
    const char* mode = cmd + 5;
    if (strcmp(mode, "alt") == 0 || strcmp(mode, "std") == 0) {
      useAltProtocol = (strcmp(mode, "alt") == 0);
      prefs.putBool("alt", useAltProtocol);
      Serial.printf("[MODE] Протокол: %s\n", useAltProtocol ? "ALT" : "STD");
      Serial.println("[OK] mode");
    } else {
      Serial.println("[ERR] mode alt|std");
    }
  } else if (strncmp(cmd, "baud ", 5) == 0) {
    long rate = atol(cmd + 5);
    if (rate < 9600 || rate > (long)MAX_BAUD) {
      Serial.printf("[ERR] baud должен быть 9600..%lu\n", (unsigned long)MAX_BAUD);
    } else {
      prefs.putUInt("baud", (uint32_t)rate);
      Serial.printf("[BAUD] OK %ld\n", rate);
      Serial.flush();
      delay(20);
      Serial.updateBaudRate((unsigned long)rate);
      Serial.println("[OK] baud");
    }
  } else if (strcmp(cmd, "scan") == 0) {
    Serial.println("[SCAN] Принудительный поиск запущен");
    lastScanAt = 0;
    resetBleLinks();
    requestScan(SCAN_DURATION_MS, true);
    Serial.println("[OK] scan");
  } else if (strcmp(cmd, "mac") == 0 || strcmp(cmd, "mac show") == 0) {
    Serial.printf("[MAC] #1=%s #2=%s\n", stripMacs[0], stripMacs[1]);
    Serial.println("[OK] mac");
  } else if (strcmp(cmd, "mac reset") == 0) {
    normalizeMac(STRIP_MAC_DEFAULTS[0], stripMacs[0]);
    normalizeMac(STRIP_MAC_DEFAULTS[1], stripMacs[1]);
    saveMacs();
    Serial.printf("[MAC] reset #1=%s #2=%s\n", stripMacs[0], stripMacs[1]);
    Serial.println("[OK] mac reset");
    lastScanAt = 0;
    resetBleLinks();
    requestScan(SCAN_DURATION_MS, true);
  } else if (strncmp(cmd, "mac ", 4) == 0) {
    int idx = -1;
    const char* arg = cmd + 4;
    if (arg[0] == '1' && arg[1] == ' ') { idx = 0; arg += 2; }
    else if (arg[0] == '2' && arg[1] == ' ') { idx = 1; arg += 2; }
    if (idx < 0 || !isValidMac(arg)) {
      Serial.println("[ERR] mac: use 'mac show' | 'mac 1 AA:BB:CC:DD:EE:FF' | 'mac 2 ...' | 'mac reset'");
    } else {
      normalizeMac(arg, stripMacs[idx]);
      saveMacs();
      Serial.printf("[MAC] #%d=%s\n", idx + 1, stripMacs[idx]);
      Serial.println("[OK] mac");
      lastScanAt = 0;
      resetBleLinks();
      requestScan(SCAN_DURATION_MS, true);
    }
  } else if (strcmp(cmd, "reboot") == 0) {
    Serial.println("[REBOOT] Перезагрузка...");
    Serial.flush();
    delay(100);
    Serial.println("[OK] reboot");
    ESP.restart();
  } else if (strcmp(cmd, "help") == 0) {
    Serial.println("[HELP] on/off, rgb R G B, red/green/blue/white, bri 0..100, status [json], info, ping, ver, mode [alt|std], baud <rate>, mac [show|1 <mac>|2 <mac>|reset], scan, reboot, help");
  } else {
    Serial.printf("[ERR] неизвестная команда: %s\n", cmd);
  }
}

void pollSerial() {
  while (Serial.available()) {
    int c = Serial.read();
    if (c < 0) break;

    if (c == '\n' || c == '\r') {
      if (!lineOverflow && lineLen > 0) {
        lineBuf[lineLen] = 0;
        handleCommand(lineBuf);
      }
      lineLen = 0;
      lineOverflow = false;
    } else if (lineLen < sizeof(lineBuf) - 1) {
      lineBuf[lineLen++] = (char)c;
    } else {
      lineOverflow = true;
    }
  }
}

// ================= КНОПКА =================

void pollButton() {
  bool reading = digitalRead(SWITCH_PIN);

  if (reading != buttonLastReading) {
    lastDebounceTime = millis();
    buttonLastReading = reading;
  }

  if ((millis() - lastDebounceTime) <= DEBOUNCE_DELAY) return;

  if (reading != buttonStableState) {
    buttonStableState = reading;

    if (buttonStableState == LOW) {
      buttonDownAt = millis();
      buttonLongHandled = false;
    } else {
      if (!buttonLongHandled && buttonDownAt > 0) {
        setPower(-1, !ledPowerOn);
        Serial.printf("-> [BUTTON] Нажатие: подсветка %s\n",
                      ledPowerOn ? "ВКЛ" : "ВЫКЛ");
      }
      buttonDownAt = 0;
    }
  }

  if (buttonStableState == LOW && buttonDownAt > 0 &&
      !buttonLongHandled && (millis() - buttonDownAt) > LONG_PRESS_MS) {
    buttonLongHandled = true;
    Serial.println("-> [BUTTON] Долгое нажатие: переподключение лент");
    resetBleLinks();
    requestScan(SCAN_DURATION_MS, true);
  }
}

// ================= SETUP / LOOP =================

void setup() {
  pinMode(SWITCH_PIN, INPUT_PULLUP);

  prefs.begin("ledhub", false);
  loadState();

  uint32_t baud = prefs.getUInt("baud", 115200);

  // Аварийное восстановление: удерживайте кнопку при включении —
  // скорость сбрасывается на 115200.
  if (digitalRead(SWITCH_PIN) == LOW) {
    baud = 115200;
    prefs.putUInt("baud", baud);
  }
  if (baud < 9600 || baud > MAX_BAUD) baud = 115200;

  Serial.begin(baud);
  delay(50);
  Serial.printf("\n[READY] ESP32-S3 LED Hub FW=%s baud=%lu\n",
                FW_VERSION, (unsigned long)baud);

  setStatusLed(LED_BRIGHTNESS, 0, 0);

  buttonLastReading = digitalRead(SWITCH_PIN);
  buttonStableState = buttonLastReading;
  ledPowerOn = strips[0].power && strips[1].power;

  devsMux = xSemaphoreCreateMutex();
  online[0].store(false);
  online[1].store(false);
  connectPending[0].store(false);
  connectPending[1].store(false);
  statusDirty.store(true);

  NimBLEDevice::init("ESP32S3_LED_Hub");
  NimBLEDevice::setPower(ESP_PWR_LVL_P9);

  pScan = NimBLEDevice::getScan();
  pScan->setScanCallbacks(new ScanCallbacks(), false);
  pScan->setActiveScan(true);
  pScan->setInterval(100);
  pScan->setWindow(99);

  updateStatusLed();
  requestScan(6000, true);
}

void loop() {
  // 1. Сначала обслуживаем Serial, чтобы команды не ждали BLE.
  pollSerial();

  // 2. Забираем найденные устройства и подключаемся.
  for (int i = 0; i < 2; i++) {
    if (!connectPending[i].exchange(false)) continue;

    NimBLEAdvertisedDevice* dev = nullptr;
    if (xSemaphoreTake(devsMux, portMAX_DELAY) == pdTRUE) {
      dev = devs[i];
      devs[i] = nullptr;
      xSemaphoreGive(devsMux);
    }
    if (dev != nullptr) {
      connectSingle(i, dev);
      delete dev;
    }
  }

  // 3. Периодическая проверка связи и планирование сканирования.
  if (millis() - lastCheckTime >= CHECK_INTERVAL) {
    lastCheckTime = millis();

    for (int i = 0; i < 2; i++) {
      if (online[i].load() && clients[i] != nullptr && !clients[i]->isConnected()) {
        online[i].store(false);
        statusDirty.store(true);
      }
    }

    if (!online[0].load() || !online[1].load()) {
      requestScan(SCAN_DURATION_MS);
    }
  }

  if (statusDirty.exchange(false)) {
    updateStatusLed();
  }

  // 4. Кнопка.
  pollButton();
}
