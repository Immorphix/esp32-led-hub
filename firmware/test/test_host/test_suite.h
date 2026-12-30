// Объявления host-тестов прошивки (Unity).
#pragma once

// frame.cpp
void test_crc16_check_value();
void test_frame_roundtrip();
void test_frame_rejects_invalid();
void test_command_payload_roundtrip();
void test_protocol_static_sizes();

// serial_proto.cpp
void test_serial_empty_and_unknown();
void test_serial_basic_commands();
void test_serial_prefixes();
void test_serial_mac_commands();
void test_serial_wifi_commands();
void test_serial_web_commands();
void test_serial_espnow_commands();
void test_serial_misc_commands();

// status_json.cpp
void test_status_json_empty_registry();
void test_status_json_with_nodes();
void test_status_json_truncation_is_safe();

// registry.cpp
void test_registry_add_known_and_lookup();
void test_registry_hello_ack_and_sanitize();
void test_registry_status_seq_dedup_and_wrap();
void test_registry_loop_timeout_and_heartbeat();
void test_registry_node_hello_reply();
void test_registry_table_full();
