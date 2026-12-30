#include <unity.h>

#include <string.h>

#include "security/wifi_pass_core.h"

namespace {

uint8_t g_nonce_seed = 1;
uint8_t g_mac[6] = {0xAA, 0xBB, 0xCC, 0x11, 0x22, 0x33};

bool fake_read_mac(uint8_t out[6]) {
    memcpy(out, g_mac, 6);
    return true;
}

void fake_fill_random(uint8_t out[16]) {
    for (size_t i = 0; i < 16; ++i) {
        out[i] = static_cast<uint8_t>(g_nonce_seed + i * 7);
    }
    ++g_nonce_seed;
}

// Deterministic pseudo-SHA-256 (NOT cryptographic): mixes all parts/lengths into 32 bytes.
bool fake_sha256_parts(const uint8_t* const* parts, const size_t* lens,
                       size_t count, uint8_t out[32]) {
    uint64_t h = 1469598103934665603ULL ^ (static_cast<uint64_t>(count) * 1099511628211ULL);
    auto feed = [&](uint8_t b) {
        h ^= b;
        h *= 1099511628211ULL;
        h ^= (h >> 33);
    };
    for (size_t i = 0; i < count; ++i) {
        const size_t l = lens[i];
        for (int s = 0; s < 8; ++s) {
            feed(static_cast<uint8_t>((static_cast<uint64_t>(l) >> (s * 8)) & 0xFF));
        }
        const uint8_t* p = parts[i];
        for (size_t j = 0; j < l; ++j) {
            feed(p ? p[j] : static_cast<uint8_t>(0));
        }
        feed(0xA5);
        feed(static_cast<uint8_t>(i));
    }
    uint64_t x = h ^ 0xD6E8FEB86659FD93ULL;
    for (size_t i = 0; i < 32; ++i) {
        x ^= x >> 12;
        x ^= x << 25;
        x ^= x >> 27;
        uint64_t v = x * 2685821657736338717ULL;
        out[i] = static_cast<uint8_t>((v >> 32) ^ v ^ (i * 0x9Eu));
        x = v + i + h;
    }
    return true;
}

ledhub::wifi_pass_core::Platform make_platform() {
    ledhub::wifi_pass_core::Platform p = {};
    p.read_mac = &fake_read_mac;
    p.fill_random = &fake_fill_random;
    p.sha256_parts = &fake_sha256_parts;
    return p;
}

void reset_state() {
    g_nonce_seed = 1;
    g_mac[0] = 0xAA;
    g_mac[1] = 0xBB;
    g_mac[2] = 0xCC;
    g_mac[3] = 0x11;
    g_mac[4] = 0x22;
    g_mac[5] = 0x33;
}

}  // namespace

void setUp(void) { reset_state(); }
void tearDown(void) {}

static void test_roundtrip_short(void) {
    const char* plain = "hello";
    uint8_t blob[ledhub::wifi_pass_core::kMaxBlob] = {};
    const size_t n = ledhub::wifi_pass_core::encrypt_blob(make_platform(), plain, 5, blob, sizeof(blob));
    TEST_ASSERT_EQUAL_UINT32(1 + 16 + 5 + 16, n);
    char out[64] = {};
    TEST_ASSERT_TRUE(ledhub::wifi_pass_core::decrypt_blob(make_platform(), blob, n, out, sizeof(out)));
    TEST_ASSERT_EQUAL_STRING("hello", out);
}

static void test_roundtrip_64_bytes(void) {
    char plain[65];
    for (int i = 0; i < 64; ++i) plain[i] = static_cast<char>('A' + (i % 26));
    plain[64] = '\0';
    uint8_t blob[ledhub::wifi_pass_core::kMaxBlob] = {};
    const size_t n = ledhub::wifi_pass_core::encrypt_blob(make_platform(), plain, 64, blob, sizeof(blob));
    TEST_ASSERT_EQUAL_UINT32(ledhub::wifi_pass_core::kMaxBlob, n);
    char out[65] = {};
    TEST_ASSERT_TRUE(ledhub::wifi_pass_core::decrypt_blob(make_platform(), blob, n, out, sizeof(out)));
    TEST_ASSERT_EQUAL_UINT8_ARRAY(reinterpret_cast<const uint8_t*>(plain),
                                  reinterpret_cast<const uint8_t*>(out), 64);
    TEST_ASSERT_EQUAL_CHAR('\0', out[64]);
}

static void test_roundtrip_spaces_utf8(void) {
    const char plain[] = "p ass \xD0\xBF\xD0\xB0\xD1\x80\xD0\xBE\xD0\xBB\xD1\x8C"; // "p ass пароль"
    const size_t len = strlen(plain);
    uint8_t blob[ledhub::wifi_pass_core::kMaxBlob] = {};
    const size_t n = ledhub::wifi_pass_core::encrypt_blob(make_platform(), plain, len, blob, sizeof(blob));
    TEST_ASSERT_TRUE(n > 0);
    char out[128] = {};
    TEST_ASSERT_TRUE(ledhub::wifi_pass_core::decrypt_blob(make_platform(), blob, n, out, sizeof(out)));
    TEST_ASSERT_EQUAL_STRING(plain, out);
}

static void test_wrong_mac_fails_decrypt(void) {
    const char* plain = "secret";
    uint8_t blob[ledhub::wifi_pass_core::kMaxBlob] = {};
    const size_t n = ledhub::wifi_pass_core::encrypt_blob(make_platform(), plain, 6, blob, sizeof(blob));
    TEST_ASSERT_TRUE(n > 0);

    g_mac[0] ^= 0xFF; // different device key
    char out[64] = {};
    TEST_ASSERT_FALSE(ledhub::wifi_pass_core::decrypt_blob(make_platform(), blob, n, out, sizeof(out)));
}

static void test_tampered_cipher_fails(void) {
    const char* plain = "secret";
    uint8_t blob[ledhub::wifi_pass_core::kMaxBlob] = {};
    const size_t n = ledhub::wifi_pass_core::encrypt_blob(make_platform(), plain, 6, blob, sizeof(blob));
    TEST_ASSERT_TRUE(n > 0);
    uint8_t tampered[ledhub::wifi_pass_core::kMaxBlob];
    memcpy(tampered, blob, n);
    tampered[1 + 16] ^= 0x01; // flip first cipher byte
    char out[64] = {};
    TEST_ASSERT_FALSE(ledhub::wifi_pass_core::decrypt_blob(make_platform(), tampered, n, out, sizeof(out)));
}

static void test_tampered_tag_fails(void) {
    const char* plain = "secret";
    uint8_t blob[ledhub::wifi_pass_core::kMaxBlob] = {};
    const size_t n = ledhub::wifi_pass_core::encrypt_blob(make_platform(), plain, 6, blob, sizeof(blob));
    TEST_ASSERT_TRUE(n > 0);
    uint8_t tampered[ledhub::wifi_pass_core::kMaxBlob];
    memcpy(tampered, blob, n);
    tampered[n - 1] ^= 0x80; // flip last tag byte
    char out[64] = {};
    TEST_ASSERT_FALSE(ledhub::wifi_pass_core::decrypt_blob(make_platform(), tampered, n, out, sizeof(out)));
}

static void test_truncated_blob_fails(void) {
    const char* plain = "secret";
    uint8_t blob[ledhub::wifi_pass_core::kMaxBlob] = {};
    const size_t n = ledhub::wifi_pass_core::encrypt_blob(make_platform(), plain, 6, blob, sizeof(blob));
    char out[64] = {};
    TEST_ASSERT_FALSE(ledhub::wifi_pass_core::decrypt_blob(make_platform(), blob, n - 1, out, sizeof(out)));
}

static void test_elongated_blob_fails(void) {
    uint8_t blob[ledhub::wifi_pass_core::kMaxBlob + 8] = {};
    memset(blob, 0, sizeof(blob));
    blob[0] = 1; // version ok but length is over max
    char out[128] = {};
    TEST_ASSERT_FALSE(ledhub::wifi_pass_core::decrypt_blob(make_platform(), blob,
                                                            ledhub::wifi_pass_core::kMaxBlob + 1,
                                                            out, sizeof(out)));
}

static void test_bad_version_fails(void) {
    const char* plain = "secret";
    uint8_t blob[ledhub::wifi_pass_core::kMaxBlob] = {};
    const size_t n = ledhub::wifi_pass_core::encrypt_blob(make_platform(), plain, 6, blob, sizeof(blob));
    blob[0] = 2;
    char out[64] = {};
    TEST_ASSERT_FALSE(ledhub::wifi_pass_core::decrypt_blob(make_platform(), blob, n, out, sizeof(out)));
}

static void test_small_out_cap_fails(void) {
    const char* plain = "secret";
    uint8_t blob[ledhub::wifi_pass_core::kMaxBlob] = {};
    const size_t n = ledhub::wifi_pass_core::encrypt_blob(make_platform(), plain, 6, blob, sizeof(blob));
    char out[6] = {}; // needs 7 for "secret" + '\0'
    TEST_ASSERT_FALSE(ledhub::wifi_pass_core::decrypt_blob(make_platform(), blob, n, out, sizeof(out)));
}

static void test_hex_decode_odd_length_fails(void) {
    uint8_t out[8] = {};
    TEST_ASSERT_FALSE(ledhub::wifi_pass_core::hex_decode("abc", 3, out, sizeof(out)));
}

static void test_hex_decode_invalid_char_fails(void) {
    uint8_t out[8] = {};
    TEST_ASSERT_FALSE(ledhub::wifi_pass_core::hex_decode("zz00", 4, out, sizeof(out)));
    TEST_ASSERT_FALSE(ledhub::wifi_pass_core::hex_decode("0g00", 4, out, sizeof(out)));
}

static void test_empty_plain_rejected(void) {
    uint8_t blob[ledhub::wifi_pass_core::kMaxBlob] = {};
    TEST_ASSERT_EQUAL_UINT32(0, ledhub::wifi_pass_core::encrypt_blob(make_platform(), "", 0, blob, sizeof(blob)));
    TEST_ASSERT_EQUAL_UINT32(0, ledhub::wifi_pass_core::encrypt_blob(make_platform(), nullptr, 0, blob, sizeof(blob)));
}

static void test_too_long_plain_rejected(void) {
    char plain[66];
    memset(plain, 'x', 65);
    plain[65] = '\0';
    uint8_t blob[ledhub::wifi_pass_core::kMaxBlob + 16] = {};
    TEST_ASSERT_EQUAL_UINT32(0, ledhub::wifi_pass_core::encrypt_blob(make_platform(), plain, 65, blob, sizeof(blob)));
}

static void test_small_blob_cap_fails(void) {
    const char* plain = "secret";
    uint8_t blob[ledhub::wifi_pass_core::kMaxBlob] = {};
    const size_t need = 1 + 16 + 6 + 16;
    TEST_ASSERT_EQUAL_UINT32(0, ledhub::wifi_pass_core::encrypt_blob(make_platform(), plain, 6, blob, need - 1));
}

static void test_hex_roundtrip_lowercase(void) {
    const uint8_t data[] = {0x00, 0x01, 0x0A, 0xAF, 0xFF, 0x10};
    char hex[32] = {};
    const size_t n = ledhub::wifi_pass_core::hex_encode(data, sizeof(data), hex, sizeof(hex));
    TEST_ASSERT_EQUAL_UINT32(12, n);
    TEST_ASSERT_EQUAL_STRING("00010aafff10", hex);
    uint8_t out[6] = {};
    TEST_ASSERT_TRUE(ledhub::wifi_pass_core::hex_decode(hex, n, out, sizeof(out)));
    TEST_ASSERT_EQUAL_UINT8_ARRAY(data, out, sizeof(data));
}

static void test_hex_decode_uppercase_accepted(void) {
    uint8_t out[2] = {};
    TEST_ASSERT_TRUE(ledhub::wifi_pass_core::hex_decode("0AaF", 4, out, sizeof(out)));
    TEST_ASSERT_EQUAL_UINT8(0x0A, out[0]);
    TEST_ASSERT_EQUAL_UINT8(0xAF, out[1]);
}

static void test_hex_encode_small_buffer(void) {
    const uint8_t data[] = {0xAA, 0xBB};
    char hex[4] = {}; // needs 5 (4 chars + null)
    TEST_ASSERT_EQUAL_UINT32(0, ledhub::wifi_pass_core::hex_encode(data, sizeof(data), hex, sizeof(hex)));
}

static void test_hex_decode_small_buffer(void) {
    uint8_t out[1] = {};
    TEST_ASSERT_FALSE(ledhub::wifi_pass_core::hex_decode("aabb", 4, out, sizeof(out)));
}

static void test_two_encrypts_different_nonces_both_decrypt(void) {
    const char* plain = "same-password";
    const size_t len = strlen(plain);
    uint8_t blob1[ledhub::wifi_pass_core::kMaxBlob] = {};
    uint8_t blob2[ledhub::wifi_pass_core::kMaxBlob] = {};

    const size_t n1 = ledhub::wifi_pass_core::encrypt_blob(make_platform(), plain, len, blob1, sizeof(blob1));
    const size_t n2 = ledhub::wifi_pass_core::encrypt_blob(make_platform(), plain, len, blob2, sizeof(blob2));
    TEST_ASSERT_TRUE(n1 > 0);
    TEST_ASSERT_EQUAL_UINT32(n1, n2);

    bool differ = false;
    for (size_t i = 0; i < n1; ++i) {
        if (blob1[i] != blob2[i]) {
            differ = true;
            break;
        }
    }
    TEST_ASSERT_TRUE_MESSAGE(differ, "encryptions with different nonces must differ");

    char out1[64] = {};
    char out2[64] = {};
    TEST_ASSERT_TRUE(ledhub::wifi_pass_core::decrypt_blob(make_platform(), blob1, n1, out1, sizeof(out1)));
    TEST_ASSERT_TRUE(ledhub::wifi_pass_core::decrypt_blob(make_platform(), blob2, n2, out2, sizeof(out2)));
    TEST_ASSERT_EQUAL_STRING(plain, out1);
    TEST_ASSERT_EQUAL_STRING(plain, out2);
}

int main(int, char**) {
    UNITY_BEGIN();
    RUN_TEST(test_roundtrip_short);
    RUN_TEST(test_roundtrip_64_bytes);
    RUN_TEST(test_roundtrip_spaces_utf8);
    RUN_TEST(test_wrong_mac_fails_decrypt);
    RUN_TEST(test_tampered_cipher_fails);
    RUN_TEST(test_tampered_tag_fails);
    RUN_TEST(test_truncated_blob_fails);
    RUN_TEST(test_elongated_blob_fails);
    RUN_TEST(test_bad_version_fails);
    RUN_TEST(test_small_out_cap_fails);
    RUN_TEST(test_hex_decode_odd_length_fails);
    RUN_TEST(test_hex_decode_invalid_char_fails);
    RUN_TEST(test_empty_plain_rejected);
    RUN_TEST(test_too_long_plain_rejected);
    RUN_TEST(test_small_blob_cap_fails);
    RUN_TEST(test_hex_roundtrip_lowercase);
    RUN_TEST(test_hex_decode_uppercase_accepted);
    RUN_TEST(test_hex_encode_small_buffer);
    RUN_TEST(test_hex_decode_small_buffer);
    RUN_TEST(test_two_encrypts_different_nonces_both_decrypt);
    return UNITY_END();
}