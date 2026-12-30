#include <unity.h>

#include <stdint.h>
#include <string.h>

#include "../../src/led/lednetwf_proto.h"

using namespace ledhub::lednetwf_proto;

void setUp(void) {}
void tearDown(void) {}

static void test_checksum_empty(void) {
    const uint8_t data[1] = {0xFF};
    TEST_ASSERT_EQUAL_UINT8(0, checksum(data, 0));
}

static void test_checksum_simple_bytes(void) {
    const uint8_t data[] = {0x01, 0x02, 0x03, 0x04};
    TEST_ASSERT_EQUAL_UINT8(0x0A, checksum(data, sizeof(data)));
}

static void test_checksum_overflow_wraps_to_byte(void) {
    const uint8_t data[] = {0xFF, 0x02};
    TEST_ASSERT_EQUAL_UINT8(0x01, checksum(data, sizeof(data)));

    const uint8_t ones[] = {0xFF, 0xFF, 0xFF};
    TEST_ASSERT_EQUAL_UINT8(0xFD, checksum(ones, sizeof(ones)));
}

static void test_build_power_packet_alt_on_exact_bytes(void) {
    uint8_t out[12] = {};
    const size_t n = build_power_packet(true, true, out, sizeof(out));
    const uint8_t expected[12] = {0x00, 0x01, 0x80, 0x00, 0x00, 0x04,
                                  0x05, 0x0B, 0x71, 0x23, 0x0F, 0xA3};
    TEST_ASSERT_EQUAL_UINT32(12, (uint32_t)n);
    TEST_ASSERT_EQUAL_UINT8_ARRAY(expected, out, sizeof(expected));
}

static void test_build_power_packet_alt_off_exact_bytes(void) {
    uint8_t out[12] = {};
    const size_t n = build_power_packet(false, true, out, sizeof(out));
    const uint8_t expected[12] = {0x00, 0x01, 0x80, 0x00, 0x00, 0x04,
                                  0x05, 0x0B, 0x71, 0x24, 0x0F, 0xA4};
    TEST_ASSERT_EQUAL_UINT32(12, (uint32_t)n);
    TEST_ASSERT_EQUAL_UINT8_ARRAY(expected, out, sizeof(expected));
}

static void test_build_power_packet_legacy_on_off_exact_bytes(void) {
    uint8_t out[4] = {};
    const uint8_t expected_on[4] = {0x71, 0x23, 0x0F, 0xA3};
    const uint8_t expected_off[4] = {0x71, 0x24, 0x0F, 0xA4};

    TEST_ASSERT_EQUAL_UINT32(4, (uint32_t)build_power_packet(true, false, out, sizeof(out)));
    TEST_ASSERT_EQUAL_UINT8_ARRAY(expected_on, out, sizeof(expected_on));

    memset(out, 0, sizeof(out));
    TEST_ASSERT_EQUAL_UINT32(4, (uint32_t)build_power_packet(false, false, out, sizeof(out)));
    TEST_ASSERT_EQUAL_UINT8_ARRAY(expected_off, out, sizeof(expected_off));
}

static void test_build_color_packet_alt_exact_bytes(void) {
    uint8_t out[16] = {};
    const uint8_t expected[16] = {0x00, 0x01, 0x80, 0x00, 0x00, 0x08, 0x09, 0x0B,
                                  0x31, 0xFF, 0x80, 0x40, 0x00, 0xF0, 0x0F, 0xEF};
    TEST_ASSERT_EQUAL_UINT32(16, (uint32_t)build_color_packet(0xFF, 0x80, 0x40, true, out, sizeof(out)));
    TEST_ASSERT_EQUAL_UINT8_ARRAY(expected, out, sizeof(expected));

    const uint8_t expected_zero[16] = {0x00, 0x01, 0x80, 0x00, 0x00, 0x08, 0x09, 0x0B,
                                       0x31, 0x00, 0x00, 0x00, 0x00, 0xF0, 0x0F, 0x30};
    TEST_ASSERT_EQUAL_UINT32(16, (uint32_t)build_color_packet(0x00, 0x00, 0x00, true, out, sizeof(out)));
    TEST_ASSERT_EQUAL_UINT8_ARRAY(expected_zero, out, sizeof(expected_zero));
}

static void test_build_color_packet_legacy_exact_bytes(void) {
    uint8_t out[8] = {};
    const uint8_t expected[8] = {0x31, 0x0A, 0x14, 0x1E, 0x00, 0xF0, 0x0F, 0x6C};
    TEST_ASSERT_EQUAL_UINT32(8, (uint32_t)build_color_packet(10, 20, 30, false, out, sizeof(out)));
    TEST_ASSERT_EQUAL_UINT8_ARRAY(expected, out, sizeof(expected));

    const uint8_t expected2[8] = {0x31, 0xFF, 0x00, 0x00, 0x00, 0xF0, 0x0F, 0x2F};
    TEST_ASSERT_EQUAL_UINT32(8, (uint32_t)build_color_packet(255, 0, 0, false, out, sizeof(out)));
    TEST_ASSERT_EQUAL_UINT8_ARRAY(expected2, out, sizeof(expected2));
}

static void test_build_packet_small_cap_returns_zero(void) {
    uint8_t p4[4] = {};
    uint8_t p8[8] = {};
    uint8_t p11[11] = {};
    uint8_t p15[15] = {};

    TEST_ASSERT_EQUAL_UINT32(0, (uint32_t)build_power_packet(true, true, p11, sizeof(p11)));
    TEST_ASSERT_EQUAL_UINT32(0, (uint32_t)build_power_packet(true, false, p4, 3));
    TEST_ASSERT_EQUAL_UINT32(0, (uint32_t)build_color_packet(1, 2, 3, true, p15, sizeof(p15)));
    TEST_ASSERT_EQUAL_UINT32(0, (uint32_t)build_color_packet(1, 2, 3, false, p8, 7));
}

static void test_scale_channel(void) {
    TEST_ASSERT_EQUAL_UINT8(0, scale_channel(200, 0));
    TEST_ASSERT_EQUAL_UINT8(200, scale_channel(200, 100));
    TEST_ASSERT_EQUAL_UINT8(100, scale_channel(200, 50));
    TEST_ASSERT_EQUAL_UINT8(99, scale_channel(199, 50));   /* floor */
    TEST_ASSERT_EQUAL_UINT8(255, scale_channel(255, 100));
    TEST_ASSERT_EQUAL_UINT8(127, scale_channel(255, 50));  /* (255*50)/100 = 127 */
    TEST_ASSERT_EQUAL_UINT8(2, scale_channel(255, 1));     /* (255*1)/100 = 2 */
}

static void test_is_valid_mac(void) {
    TEST_ASSERT_TRUE(is_valid_mac("AA:BB:CC:DD:EE:FF"));
    TEST_ASSERT_TRUE(is_valid_mac("00:00:00:00:00:00"));
    TEST_ASSERT_TRUE(is_valid_mac("aa:bb:cc:dd:ee:ff"));

    TEST_ASSERT_FALSE(is_valid_mac(nullptr));
    TEST_ASSERT_FALSE(is_valid_mac(""));
    TEST_ASSERT_FALSE(is_valid_mac("AA:BB:CC:DD:EE:F"));    /* short */
    TEST_ASSERT_FALSE(is_valid_mac("AA:BB:CC:DD:EE:FFF"));  /* long */
    TEST_ASSERT_FALSE(is_valid_mac("AA-BB-CC-DD-EE-FF"));    /* wrong separator */
    TEST_ASSERT_FALSE(is_valid_mac("GG:BB:CC:DD:EE:FF"));    /* non-hex */
    TEST_ASSERT_FALSE(is_valid_mac("AA:BB:CC:DD:EE:FG"));
}

static void test_normalize_mac(void) {
    char out[18] = {};
    normalize_mac("AA:BB:CC:DD:EE:FF", out);
    TEST_ASSERT_EQUAL_STRING("aa:bb:cc:dd:ee:ff", out);

    char out2[18] = {};
    normalize_mac("aB:cD:Ef:01:23:45", out2);
    TEST_ASSERT_EQUAL_STRING("ab:cd:ef:01:23:45", out2);

    char out3[18] = "xxxxxxxxxxxxxxxxx";
    normalize_mac("00:11:22:33:44:55", out3);
    TEST_ASSERT_EQUAL_STRING("00:11:22:33:44:55", out3);
    TEST_ASSERT_EQUAL_UINT8(0, (uint8_t)out3[17]);
}

static void test_mac_to_le_valid(void) {
    uint8_t out[6] = {};
    TEST_ASSERT_TRUE(mac_to_le("AA:BB:CC:DD:EE:FF", out));
    const uint8_t expected[6] = {0xFF, 0xEE, 0xDD, 0xCC, 0xBB, 0xAA};
    TEST_ASSERT_EQUAL_UINT8_ARRAY(expected, out, sizeof(expected));

    uint8_t out2[6] = {};
    TEST_ASSERT_TRUE(mac_to_le("01:02:03:04:05:06", out2));
    const uint8_t expected2[6] = {0x06, 0x05, 0x04, 0x03, 0x02, 0x01};
    TEST_ASSERT_EQUAL_UINT8_ARRAY(expected2, out2, sizeof(expected2));
}

static void test_mac_to_le_invalid(void) {
    uint8_t out[6] = {1, 2, 3, 4, 5, 6};
    TEST_ASSERT_FALSE(mac_to_le("not-a-mac", out));
    const uint8_t zeros[6] = {0, 0, 0, 0, 0, 0};
    TEST_ASSERT_EQUAL_UINT8_ARRAY(zeros, out, sizeof(zeros));

    uint8_t out2[6] = {9, 9, 9, 9, 9, 9};
    TEST_ASSERT_FALSE(mac_to_le(nullptr, out2));
    TEST_ASSERT_EQUAL_UINT8_ARRAY(zeros, out2, sizeof(zeros));
}

int main(int argc, char** argv) {
    (void)argc;
    (void)argv;
    UNITY_BEGIN();

    RUN_TEST(test_checksum_empty);
    RUN_TEST(test_checksum_simple_bytes);
    RUN_TEST(test_checksum_overflow_wraps_to_byte);

    RUN_TEST(test_build_power_packet_alt_on_exact_bytes);
    RUN_TEST(test_build_power_packet_alt_off_exact_bytes);
    RUN_TEST(test_build_power_packet_legacy_on_off_exact_bytes);
    RUN_TEST(test_build_color_packet_alt_exact_bytes);
    RUN_TEST(test_build_color_packet_legacy_exact_bytes);
    RUN_TEST(test_build_packet_small_cap_returns_zero);

    RUN_TEST(test_scale_channel);

    RUN_TEST(test_is_valid_mac);
    RUN_TEST(test_normalize_mac);
    RUN_TEST(test_mac_to_le_valid);
    RUN_TEST(test_mac_to_le_invalid);

    return UNITY_END();
}
