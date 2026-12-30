// D"D,�,�?D_D�D�D�D,D� Wi-Fi D�D��?D_D��? D� NVS: SHA-256-CTR + �,D�D3, D�D��Z�� D,D� MAC D�D�D��,�<.
#include "security/wifi_pass.h"

#include "security/wifi_pass_core.h"

#include <esp_mac.h>
#include <esp_random.h>
#include <psa/crypto.h>

#include <cstring>

namespace ledhub {
namespace wifi_pass {
namespace {

bool platform_read_mac(uint8_t out[6]) {
    return esp_read_mac(out, ESP_MAC_WIFI_STA) == ESP_OK;
}

void platform_fill_random(uint8_t out[16]) {
    esp_fill_random(out, 16);
}

bool platform_sha256_parts(const uint8_t* const* parts, const size_t* lens,
                           size_t count, uint8_t out[32]) {
    if (psa_crypto_init() != PSA_SUCCESS) {
        return false;
    }
    psa_hash_operation_t op = PSA_HASH_OPERATION_INIT;
    if (psa_hash_setup(&op, PSA_ALG_SHA_256) != PSA_SUCCESS) {
        return false;
    }
    bool ok = true;
    for (size_t i = 0; i < count; ++i) {
        if (lens[i] == 0) continue;
        if (parts[i] == nullptr) {
            ok = false;
            break;
        }
        if (psa_hash_update(&op, parts[i], lens[i]) != PSA_SUCCESS) {
            ok = false;
            break;
        }
    }
    size_t out_len = 0;
    if (ok) {
        ok = psa_hash_finish(&op, out, 32, &out_len) == PSA_SUCCESS && out_len == 32;
    } else {
        psa_hash_abort(&op);
    }
    return ok;
}

const wifi_pass_core::Platform& platform() {
    static const wifi_pass_core::Platform kPlatform = {
        &platform_read_mac,
        &platform_fill_random,
        &platform_sha256_parts,
    };
    return kPlatform;
}

}  // namespace

String encrypt(const char* plain) {
    if (plain == nullptr || plain[0] == '\0') return String();
    const size_t len = std::strlen(plain);
    if (len > wifi_pass_core::kMaxPass) return String();

    uint8_t blob[wifi_pass_core::kMaxBlob] = {};
    const size_t blob_len =
        wifi_pass_core::encrypt_blob(platform(), plain, len, blob, sizeof(blob));
    if (blob_len == 0) return String();

    char hex[wifi_pass_core::kMaxBlob * 2 + 1] = {};
    if (wifi_pass_core::hex_encode(blob, blob_len, hex, sizeof(hex)) == 0) {
        return String();
    }
    return String(hex);
}

bool decrypt(const String& encoded, char* out, size_t cap) {
    if (out == nullptr || cap == 0 || (encoded.length() % 2) != 0) return false;
    const size_t total = encoded.length() / 2;
    if (total < 1 + 16 + 16 || total > wifi_pass_core::kMaxBlob) return false;

    uint8_t blob[wifi_pass_core::kMaxBlob] = {};
    if (!wifi_pass_core::hex_decode(encoded.c_str(), encoded.length(), blob,
                                    sizeof(blob))) {
        return false;
    }
    return wifi_pass_core::decrypt_blob(platform(), blob, total, out, cap);
}

}  // namespace wifi_pass
}  // namespace ledhub