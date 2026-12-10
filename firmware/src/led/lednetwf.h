// BLE-драйвер лент LEDnetWF.
#pragma once

#include <cstddef>
#include <cstdint>

#include "common.h"

namespace ledhub {

struct BleDeviceInfo {
    uint8_t mac[6] = {};
    int8_t rssi = 0;
    char name[24] = {};
};

class LedNetWf {
public:
    // Инициализация NimBLE. Вызывать один раз в setup().
    bool begin();

    // Регулярная работа: сканирование, переподключение, проверка связи.
    void loop();

    // MAC ленты: "AA:BB:CC:DD:EE:FF". strip 1..STRIP_COUNT.
    bool setMac(int strip, const char* mac);
    void getMac(int strip, char* out, size_t cap) const;

    // Команды. strip 1..STRIP_COUNT; 0 = применить к обеим.
    void setPower(int strip, bool on);
    void setRgb(int strip, Rgb rgb);
    void setBright(int strip, uint8_t bright);

    // Применить текущее состояние ленты к железу.
    void applyState(int strip);

    bool isOnline(int strip) const;
    int rssi(int strip) const;
    int connectedCount() const;

    // Принудительный рескан.
    void requestScan(uint32_t durationMs = 3000);

    // Результаты BLE-скана для UI: false — очередь пуста.
    bool popFound(BleDeviceInfo& out);

    // MAC ленты в порядке записи ("AA:BB:..." -> out[0]=AA).
    void getMacBytes(int strip, uint8_t out[6]) const;

    // Забыть MAC ленты (00:00:...): лента отключается.
    bool clearMac(int strip);

    StripState& state(int strip);              // 1..4
    const StripState& state(int strip) const;  // 1..4
};

}  // namespace ledhub
