#pragma once

#include <stddef.h>
#include <stdint.h>

namespace ledhub {
namespace wifi_pass_core {

struct Platform {
    bool (*read_mac)(uint8_t out[6]);
    void (*fill_random)(uint8_t out[16]);
    // SHA-256 от конкатенации частей: parts[0..count-1]
    bool (*sha256_parts)(const uint8_t* const* parts, const size_t* lens, size_t count, uint8_t out[32]);
};

constexpr size_t kMaxPass = 64;
constexpr size_t kMaxBlob = 1 + 16 + kMaxPass + 16;

// Шифрует plain[0..len) в blob: [0]=1, nonce[16], cipher[len], tag[16]; возвращает длину blob или 0.
size_t encrypt_blob(const Platform& platform, const char* plain, size_t len, uint8_t* blob, size_t cap);
// Расшифровывает blob в out (cap включает '\0'); false при ошибке/неверном теге.
bool decrypt_blob(const Platform& platform, const uint8_t* blob, size_t blob_len, char* out, size_t cap);
// hex-кодирование/декодирование (нижний регистр; hex_decode принимает 0-9a-fA-F).
size_t hex_encode(const uint8_t* data, size_t len, char* out, size_t cap);
bool hex_decode(const char* hex, size_t hex_len, uint8_t* out, size_t cap);

}  // namespace wifi_pass_core
}  // namespace ledhub