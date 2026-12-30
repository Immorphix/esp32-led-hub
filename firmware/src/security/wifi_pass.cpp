// Шифрование Wi-Fi пароля в NVS: SHA-256-CTR + тег, ключ из MAC платы.
#include "security/wifi_pass.h"

#include <esp_mac.h>
#include <esp_random.h>
#include <psa/crypto.h>

#include <cstring>

namespace ledhub {
namespace wifi_pass {
namespace {

constexpr size_t kWifiPassMax = 64;
constexpr size_t kWifiEncMax = 1 + 16 + kWifiPassMax + 16;

int hexVal(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

bool sha256Three(const uint8_t* a, size_t alen, const uint8_t* b, size_t blen,
                 const uint8_t* c, size_t clen, uint8_t out[32]) {
    psa_hash_operation_t op = PSA_HASH_OPERATION_INIT;
    if (psa_hash_setup(&op, PSA_ALG_SHA_256) != PSA_SUCCESS) {
        return false;
    }
    bool ok = (alen == 0 || psa_hash_update(&op, a, alen) == PSA_SUCCESS) &&
              (blen == 0 || psa_hash_update(&op, b, blen) == PSA_SUCCESS) &&
              (clen == 0 || psa_hash_update(&op, c, clen) == PSA_SUCCESS);
    size_t outLen = 0;
    if (ok) {
        ok = psa_hash_finish(&op, out, 32, &outLen) == PSA_SUCCESS && outLen == 32;
    } else {
        psa_hash_abort(&op);
    }
    return ok;
}

bool wifiPassKey(uint8_t key[32]) {
    uint8_t mac[6] = {};
    if (esp_read_mac(mac, ESP_MAC_WIFI_STA) != ESP_OK) {
        return false;
    }
    static const char salt[] = "ledhub-wifi-pass-v1";
    uint8_t input[sizeof(mac) + sizeof(salt) - 1];
    std::memcpy(input, mac, sizeof(mac));
    std::memcpy(input + sizeof(mac), salt, sizeof(salt) - 1);
    if (psa_crypto_init() != PSA_SUCCESS) {
        return false;
    }
    size_t outLen = 0;
    return psa_hash_compute(PSA_ALG_SHA_256, input, sizeof(input), key, 32,
                            &outLen) == PSA_SUCCESS &&
           outLen == 32;
}

bool wifiPassXor(const uint8_t key[32], const uint8_t nonce[16],
                 const uint8_t* in, size_t len, uint8_t* out) {
    size_t offset = 0;
    uint32_t counter = 0;
    while (offset < len) {
        uint8_t ctr[4] = {
            static_cast<uint8_t>(counter >> 24),
            static_cast<uint8_t>(counter >> 16),
            static_cast<uint8_t>(counter >> 8),
            static_cast<uint8_t>(counter),
        };
        uint8_t block[32] = {};
        if (!sha256Three(key, 32, nonce, 16, ctr, sizeof(ctr), block)) {
            return false;
        }
        const size_t chunk =
            (len - offset) < sizeof(block) ? (len - offset) : sizeof(block);
        for (size_t i = 0; i < chunk; ++i) {
            out[offset + i] = static_cast<uint8_t>(in[offset + i] ^ block[i]);
        }
        offset += chunk;
        ++counter;
    }
    return true;
}

}  // namespace

String encrypt(const char* plain) {
    if (plain == nullptr || plain[0] == '\0') return String();
    const size_t len = std::strlen(plain);
    if (len > kWifiPassMax) return String();
    uint8_t key[32] = {};
    if (!wifiPassKey(key)) return String();
    uint8_t nonce[16] = {};
    esp_fill_random(nonce, sizeof(nonce));
    uint8_t cipher[kWifiPassMax] = {};
    if (!wifiPassXor(key, nonce, reinterpret_cast<const uint8_t*>(plain), len,
                     cipher)) {
        return String();
    }
    uint8_t tag[32] = {};
    if (!sha256Three(key, 32, nonce, 16, cipher, len, tag)) {
        return String();
    }
    uint8_t blob[kWifiEncMax] = {};
    blob[0] = 1;
    std::memcpy(blob + 1, nonce, sizeof(nonce));
    std::memcpy(blob + 1 + sizeof(nonce), cipher, len);
    std::memcpy(blob + 1 + sizeof(nonce) + len, tag, 16);
    const size_t total = 1 + sizeof(nonce) + len + 16;
    String result;
    result.reserve(total * 2);
    static const char hex[] = "0123456789abcdef";
    for (size_t i = 0; i < total; ++i) {
        result += hex[blob[i] >> 4];
        result += hex[blob[i] & 0x0F];
    }
    return result;
}

bool decrypt(const String& encoded, char* out, size_t cap) {
    if (out == nullptr || cap == 0 || encoded.length() % 2 != 0) return false;
    const size_t total = encoded.length() / 2;
    if (total < 1 + 16 + 16 || total > kWifiEncMax) return false;
    uint8_t blob[kWifiEncMax] = {};
    for (size_t i = 0; i < total; ++i) {
        const int hi = hexVal(encoded[i * 2]);
        const int lo = hexVal(encoded[i * 2 + 1]);
        if (hi < 0 || lo < 0) return false;
        blob[i] = static_cast<uint8_t>((hi << 4) | lo);
    }
    if (blob[0] != 1) return false;
    const size_t len = total - 1 - 16 - 16;
    if (len >= cap) return false;
    uint8_t key[32] = {};
    if (!wifiPassKey(key)) return false;
    const uint8_t* nonce = blob + 1;
    const uint8_t* cipher = blob + 1 + 16;
    const uint8_t* tag = cipher + len;
    uint8_t expected[32] = {};
    if (!sha256Three(key, 32, nonce, 16, cipher, len, expected)) return false;
    volatile unsigned char diff = 0;
    for (size_t i = 0; i < 16; ++i) {
        diff |= static_cast<unsigned char>(expected[i] ^ tag[i]);
    }
    if (diff != 0) return false;
    if (!wifiPassXor(key, nonce, cipher, len, reinterpret_cast<uint8_t*>(out))) {
        return false;
    }
    out[len] = '\0';
    return true;
}

}  // namespace wifi_pass
}  // namespace ledhub
