// Точка входа host-тестов прошивки (PlatformIO native / Unity).
#include <unity.h>

#include "test_suite.h"

void setUp(void) {}
void tearDown(void) {}

int main(int argc, char** argv) {
    (void)argc;
    (void)argv;
    UNITY_BEGIN();
    RUN_TEST(test_crc16_check_value);
    RUN_TEST(test_frame_roundtrip);
    RUN_TEST(test_frame_rejects_invalid);
    RUN_TEST(test_command_payload_roundtrip);
    RUN_TEST(test_protocol_static_sizes);
    RUN_TEST(test_serial_empty_and_unknown);
    RUN_TEST(test_serial_basic_commands);
    RUN_TEST(test_serial_prefixes);
    RUN_TEST(test_serial_mac_commands);
    RUN_TEST(test_serial_wifi_commands);
    RUN_TEST(test_serial_web_commands);
    RUN_TEST(test_serial_espnow_commands);
    RUN_TEST(test_serial_misc_commands);
    RUN_TEST(test_status_json_empty_registry);
    RUN_TEST(test_status_json_with_nodes);
    RUN_TEST(test_status_json_truncation_is_safe);
    RUN_TEST(test_registry_add_known_and_lookup);
    RUN_TEST(test_registry_hello_ack_and_sanitize);
    RUN_TEST(test_registry_status_seq_dedup_and_wrap);
    RUN_TEST(test_registry_loop_timeout_and_heartbeat);
    RUN_TEST(test_registry_node_hello_reply);
    RUN_TEST(test_registry_table_full);
    return UNITY_END();
}
