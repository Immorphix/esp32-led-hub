#include "security/wifi_pass_core.h"

#include <string.h>

namespace ledhub {
namespace wifi_pass_core {
namespace {

static const char kSalt[] = "ledhub-wifi-pass-v1";
constexpr size_t kSaltLen = sizeof(kSalt) - 1;

static int hex_val(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

static bool derive_key(const Platform& platform, uint8_t key[32]) {
    if (platform.read_mac == nullptr || platform.sha256_parts == nullptr) return false;
    uint8_t mac[6] = {};
    if (!platform.read_mac(mac)) return false;
    const uint8_t* parts[2] = {mac, reinterpret_cast<const uint8_t*>(kSalt)};
    const size_t lens[2] = {sizeof(mac), kSaltLen};
    return platform.sha256_parts(parts, lens, 2, key);
}

static bool xor_with_keystream(const Platform& platform, const uint8_t key[32],
                               const uint8_t nonce[16], const uint8_t* in,
                               size_t len, uint8_t* out) {
    if (platform.sha256_parts == nullptr) return false;
    size_t offset = 0;
    uint32_t counter = 0;
    while (offset < len) {
        const uint8_t ctr[4] = {
            static_cast<uint8_t>((counter >> 24) & 0xFF),
            static_cast<uint8_t>((counter >> 16) & 0xFF),
            static_cast<uint8_t>((counter >> 8) & 0xFF),
            static_cast<uint8_t>(counter & 0xFF),
        };
        uint8_t block[32] = {};
        const uint8_t* parts[3] = {key, nonce, ctr};
        const size_t lens[3] = {32, 16, sizeof(ctr)};
        if (!platform.sha256_parts(parts, lens, 3, block)) {
            return false;
        }
        const size_t remaining = len - offset;
        const size_t chunk = remaining < sizeof(block) ? remaining : sizeof(block);
        for (size_t i = 0; i < chunk; ++i) {
            out[offset + i] = static_cast<uint8_t>(in[offset + i] ^ block[i]);
        }
        offset += chunk;
        ++counter;
    }
    return true;
}

}  // namespace

size_t hex_encode(const uint8_t* data, size_t len, char* out, size_t cap) {
    if (data == nullptr && len != 0) return 0;
    if (out == nullptr) return 0;
    const size_t needed = len * 2;
    if (cap < needed + 1) return 0;
    static const char hex[] = "0123456789abcdef";
    for (size_t i = 0; i < len; ++i) {
        const uint8_t b = data[i];
        out[i * 2] = hex[(b >> 4) & 0x0F];
        out[i * 2 + 1] = hex[b & 0x0F];
    }
    out[needed] = '\0';
    return needed;
}

bool hex_decode(const char* hex, size_t hex_len, uint8_t* out, size_t cap) {
    if (hex == nullptr || (out == nullptr && hex_len != 0)) return false;
    if ((hex_len % 2) != 0) return false;
    const size_t total = hex_len / 2;
    if (total > cap) return false;
    for (size_t i = 0; i < total; ++i) {
        const int hi = hex_val(hex[i * 2]);
        const int lo = hex_val(hex[i * 2 + 1]);
        if (hi < 0 || lo < 0) return false;
        out[i] = static_cast<uint8_t>((hi << 4) | lo);
    }
    return true;
}

size_t encrypt_blob(const Platform& platform, const char* plain, size_t len,
                    uint8_t* blob, size_t cap) {
    if (plain == nullptr || len == 0 || len > kMaxPass) return 0;
    const size_t total = 1 + 16 + len + 16;
    if (blob == nullptr || cap < total) return 0;
    if (platform.fill_random == nullptr) return 0;

    uint8_t key[32] = {};
    if (!derive_key(platform, key)) return 0;

    uint8_t nonce[16] = {};
    platform.fill_random(nonce);

    uint8_t cipher[kMaxPass] = {};
    if (!xor_with_keystream(platform, key, nonce,
                            reinterpret_cast<const uint8_t*>(plain), len, cipher)) {
        return 0;
    }

    uint8_t tag_full[32] = {};
    const uint8_t* tag_parts[3] = {key, nonce, cipher};
    const size_t tag_lens[3] = {32, 16, len};
    if (platform.sha256_parts == nullptr ||
        !platform.sha256_parts(tag_parts, tag_lens, 3, tag_full)) {
        return 0;
    }

    blob[0] = 1;
    memcpy(blob + 1, nonce, 16);
    memcpy(blob + 1 + 16, cipher, len);
    memcpy(blob + 1 + 16 + len, tag_full, 16);
    return total;
}

bool decrypt_blob(const Platform& platform, const uint8_t* blob, size_t blob_len,
                  char* out, size_t cap) {
    if (blob == nullptr || out == nullptr || cap == 0) return false;
    if (blob_len < 1 + 16 + 16 || blob_len > kMaxBlob) return false;
    if (blob[0] != 1) return false;

    const size_t len = blob_len - 1 - 16 - 16;
    if (len >= cap) return false;
    if (len > kMaxPass) return false;

    uint8_t key[32] = {};
    if (!derive_key(platform, key)) return false;

    const uint8_t* nonce = blob + 1;
    const uint8_t* cipher = blob + 1 + 16;
    const uint8_t* tag = cipher + len;

    uint8_t expected[32] = {};
    const uint8_t* tag_parts[3] = {key, nonce, cipher};
    const size_t tag_lens[3] = {32, 16, len};
    if (platform.sha256_parts == nullptr ||
        !platform.sha256_parts(tag_parts, tag_lens, 3, expected)) {
        return false;
    }

    volatile unsigned char diff = 0;
    for (size_t i = 0; i < 16; ++i) {
        diff |= static_cast<unsigned char>(expected[i] ^ tag[i]);
    }
    if (diff != 0) return false;

    if (!xor_with_keystream(platform, key, nonce, cipher, len,
                            reinterpret_cast<uint8_t*>(out))) {
        return false;
    }
    out[len] = '\0';
    return true;
}

}  // namespace wifi_pass_core
}  // namespace ledhub