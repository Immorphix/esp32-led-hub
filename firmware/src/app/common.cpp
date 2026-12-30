// Общий рантайм обеих ролей: определения общих объектов и помощники.
#include "app/common.h"

#include <esp_random.h>

#include <cstring>

#include "config.h"

namespace ledhub {

EspNowLink g_link;
NodeRegistry g_registry;
Preferences g_prefs;
uint16_t g_seq = 0;
uint32_t g_baud = DEFAULT_BAUD;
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

uint8_t clampBright(int value) {
    if (value < 0) {
        return 0;
    }
    return value > 100 ? 100 : static_cast<uint8_t>(value);
}

}  // namespace ledhub
