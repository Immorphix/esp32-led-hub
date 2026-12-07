// Общие типы прошивки.
#pragma once

#include <cstdint>

namespace ledhub {

struct Rgb {
    uint8_t r = 255;
    uint8_t g = 190;
    uint8_t b = 110;
};

struct StripState {
    bool power = true;
    uint8_t bright = 100;
    Rgb rgb{};
};

}  // namespace ledhub
