#include "lednetwf_proto.h"

#include <ctype.h>
#include <string.h>

namespace ledhub {
namespace lednetwf_proto {

uint8_t hex_digit(char c) {
    if (c >= '0' && c <= '9') return (uint8_t)(c - '0');
    if (c >= 'a' && c <= 'f') return (uint8_t)(c - 'a' + 10);
    if (c >= 'A' && c <= 'F') return (uint8_t)(c - 'A' + 10);
    return 0;
}

uint8_t checksum(const uint8_t* data, size_t len) {
    uint16_t sum = 0;
    for (size_t i = 0; i < len; i++) {
        sum += data[i];
    }
    return (uint8_t)(sum & 0xFF);
}

size_t build_power_packet(bool on, bool alt, uint8_t* out, size_t cap) {
    if (out == nullptr) return 0;
    if (alt) {
        if (cap < 12) return 0;
        static const uint8_t kTemplate[12] = {
            0x00, 0x01, 0x80, 0x00, 0x00, 0x04,
            0x05, 0x0B, 0x71, 0x00, 0x0F, 0x00,
        };
        memcpy(out, kTemplate, sizeof(kTemplate));
        out[9] = on ? 0x23 : 0x24;
        out[11] = checksum(&out[8], 3);
        return 12;
    }

    if (cap < 4) return 0;
    out[0] = 0x71;
    out[1] = on ? 0x23 : 0x24;
    out[2] = 0x0F;
    out[3] = checksum(out, 3);
    return 4;
}

size_t build_color_packet(uint8_t r, uint8_t g, uint8_t b, bool alt, uint8_t* out, size_t cap) {
    if (out == nullptr) return 0;
    if (alt) {
        if (cap < 16) return 0;
        static const uint8_t kTemplate[16] = {
            0x00, 0x01, 0x80, 0x00, 0x00, 0x08, 0x09, 0x0B,
            0x31, 0x00, 0x00, 0x00, 0x00, 0xF0, 0x0F, 0x00,
        };
        memcpy(out, kTemplate, sizeof(kTemplate));
        out[9] = r;
        out[10] = g;
        out[11] = b;
        out[15] = checksum(&out[8], 7);
        return 16;
    }

    if (cap < 8) return 0;
    out[0] = 0x31;
    out[1] = r;
    out[2] = g;
    out[3] = b;
    out[4] = 0x00;
    out[5] = 0xF0;
    out[6] = 0x0F;
    out[7] = checksum(out, 7);
    return 8;
}

uint8_t scale_channel(uint8_t value, uint8_t percent) {
    return (uint8_t)((uint16_t)value * percent / 100);
}

bool is_valid_mac(const char* text) {
    if (text == nullptr || strlen(text) != 17) return false;
    for (int i = 0; i < 17; i++) {
        if (i % 3 == 2) {
            if (text[i] != ':') return false;
        } else if (!isxdigit((unsigned char)text[i])) {
            return false;
        }
    }
    return true;
}

void normalize_mac(const char* in, char out[18]) {
    for (int i = 0; i < 17 && in[i]; i++) {
        char c = in[i];
        out[i] = (c >= 'A' && c <= 'F') ? (char)(c - 'A' + 'a') : c;
    }
    out[17] = 0;
}

bool mac_to_le(const char* mac, uint8_t out[6]) {
    if (!is_valid_mac(mac) || out == nullptr) {
        if (out != nullptr) {
            memset(out, 0, 6);
        }
        return false;
    }
    for (int i = 0; i < 6; i++) {
        const char* p = mac + (5 - i) * 3;
        out[i] = (uint8_t)((hex_digit(p[0]) << 4) | hex_digit(p[1]));
    }
    return true;
}

}  // namespace lednetwf_proto
}  // namespace ledhub
