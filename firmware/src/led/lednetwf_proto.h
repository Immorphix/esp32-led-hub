#pragma once

#include <stddef.h>
#include <stdint.h>

namespace ledhub {
namespace lednetwf_proto {

uint8_t checksum(const uint8_t* data, size_t len);
size_t build_power_packet(bool on, bool alt, uint8_t* out, size_t cap);
size_t build_color_packet(uint8_t r, uint8_t g, uint8_t b, bool alt, uint8_t* out, size_t cap);
uint8_t scale_channel(uint8_t value, uint8_t percent);
bool is_valid_mac(const char* text);
void normalize_mac(const char* in, char out[18]);
bool mac_to_le(const char* mac, uint8_t out[6]);
uint8_t hex_digit(char c);

}  // namespace lednetwf_proto
}  // namespace ledhub
