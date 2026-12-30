#include <unity.h>

#include "web/web_query.h"

void setUp(void) {}
void tearDown(void) {}

static void assert_ok(const ledhub::WebQueryResult& r) {
    TEST_ASSERT_TRUE(r.ok);
    TEST_ASSERT_NULL(r.error);
}

static void assert_err(const ledhub::WebQueryResult& r, const char* expected_error) {
    TEST_ASSERT_FALSE(r.ok);
    TEST_ASSERT_NOT_NULL(r.error);
    TEST_ASSERT_EQUAL_STRING(expected_error, r.error);
}

static void test_on_all_default_strip() {
    const ledhub::WebQueryResult r = ledhub::parse_cmd_query("node=all&action=on");
    assert_ok(r);
    TEST_ASSERT_EQUAL_UINT8(0, r.command.nodeId);
    TEST_ASSERT_EQUAL_UINT8(0, r.command.cmd.strip);
    TEST_ASSERT_EQUAL_UINT8(static_cast<uint8_t>(ledhub::CmdKind::Power), static_cast<uint8_t>(r.command.cmd.kind));
    TEST_ASSERT_EQUAL_UINT16(1, r.command.cmd.arg);
    TEST_ASSERT_EQUAL_UINT8(0, r.command.cmd.a);
    TEST_ASSERT_EQUAL_UINT8(0, r.command.cmd.b);
    TEST_ASSERT_EQUAL_UINT8(0, r.command.cmd.c);
}

static void test_off_node1_strip4() {
    const ledhub::WebQueryResult r = ledhub::parse_cmd_query("node=1&strip=4&action=off");
    assert_ok(r);
    TEST_ASSERT_EQUAL_UINT8(1, r.command.nodeId);
    TEST_ASSERT_EQUAL_UINT8(4, r.command.cmd.strip);
    TEST_ASSERT_EQUAL_UINT8(static_cast<uint8_t>(ledhub::CmdKind::Power), static_cast<uint8_t>(r.command.cmd.kind));
    TEST_ASSERT_EQUAL_UINT16(0, r.command.cmd.arg);
}

static void test_bri_node8_strip0() {
    const ledhub::WebQueryResult r = ledhub::parse_cmd_query("node=8&strip=0&action=bri&value=55");
    assert_ok(r);
    TEST_ASSERT_EQUAL_UINT8(8, r.command.nodeId);
    TEST_ASSERT_EQUAL_UINT8(0, r.command.cmd.strip);
    TEST_ASSERT_EQUAL_UINT8(static_cast<uint8_t>(ledhub::CmdKind::Bright), static_cast<uint8_t>(r.command.cmd.kind));
    TEST_ASSERT_EQUAL_UINT8(55, r.command.cmd.a);
}

static void test_bri_clamp_negative_and_over() {
    const ledhub::WebQueryResult low = ledhub::parse_cmd_query("node=1&action=bri&value=-5");
    assert_ok(low);
    TEST_ASSERT_EQUAL_UINT8(static_cast<uint8_t>(ledhub::CmdKind::Bright), static_cast<uint8_t>(low.command.cmd.kind));
    TEST_ASSERT_EQUAL_UINT8(0, low.command.cmd.a);

    const ledhub::WebQueryResult high = ledhub::parse_cmd_query("node=1&action=bri&value=150");
    assert_ok(high);
    TEST_ASSERT_EQUAL_UINT8(100, high.command.cmd.a);
}

static void test_rgb_full() {
    const ledhub::WebQueryResult r = ledhub::parse_cmd_query("node=2&strip=3&action=rgb&r=10&g=20&b=30");
    assert_ok(r);
    TEST_ASSERT_EQUAL_UINT8(2, r.command.nodeId);
    TEST_ASSERT_EQUAL_UINT8(3, r.command.cmd.strip);
    TEST_ASSERT_EQUAL_UINT8(static_cast<uint8_t>(ledhub::CmdKind::Rgb), static_cast<uint8_t>(r.command.cmd.kind));
    TEST_ASSERT_EQUAL_UINT8(10, r.command.cmd.a);
    TEST_ASSERT_EQUAL_UINT8(20, r.command.cmd.b);
    TEST_ASSERT_EQUAL_UINT8(30, r.command.cmd.c);
}

static void test_rgb_partial_defaults() {
    const ledhub::WebQueryResult only_g = ledhub::parse_cmd_query("node=1&action=rgb&g=99");
    assert_ok(only_g);
    TEST_ASSERT_EQUAL_UINT8(0, only_g.command.cmd.a);
    TEST_ASSERT_EQUAL_UINT8(99, only_g.command.cmd.b);
    TEST_ASSERT_EQUAL_UINT8(0, only_g.command.cmd.c);

    const ledhub::WebQueryResult none = ledhub::parse_cmd_query("node=1&action=rgb");
    assert_ok(none);
    TEST_ASSERT_EQUAL_UINT8(0, none.command.cmd.a);
    TEST_ASSERT_EQUAL_UINT8(0, none.command.cmd.b);
    TEST_ASSERT_EQUAL_UINT8(0, none.command.cmd.c);
}

static void test_rgb_clamp() {
    const ledhub::WebQueryResult r = ledhub::parse_cmd_query("node=1&action=rgb&r=-1&g=300&b=255");
    assert_ok(r);
    TEST_ASSERT_EQUAL_UINT8(0, r.command.cmd.a);
    TEST_ASSERT_EQUAL_UINT8(255, r.command.cmd.b);
    TEST_ASSERT_EQUAL_UINT8(255, r.command.cmd.c);
}

static void test_any_key_order_and_extra_keys_ignored() {
    const ledhub::WebQueryResult r = ledhub::parse_cmd_query("foo=bar&action=bri&value=42&strip=2&node=3&extra=zzz");
    assert_ok(r);
    TEST_ASSERT_EQUAL_UINT8(3, r.command.nodeId);
    TEST_ASSERT_EQUAL_UINT8(2, r.command.cmd.strip);
    TEST_ASSERT_EQUAL_UINT8(static_cast<uint8_t>(ledhub::CmdKind::Bright), static_cast<uint8_t>(r.command.cmd.kind));
    TEST_ASSERT_EQUAL_UINT8(42, r.command.cmd.a);
}

static void test_error_node_required() {
    assert_err(ledhub::parse_cmd_query("action=on"), "node required");
    assert_err(ledhub::parse_cmd_query(""), "node required");
    assert_err(ledhub::parse_cmd_query(nullptr), "node required");
}

static void test_error_node_range() {
    assert_err(ledhub::parse_cmd_query("node=0&action=on"), "node 1..8|all");
    assert_err(ledhub::parse_cmd_query("node=9&action=on"), "node 1..8|all");
    assert_err(ledhub::parse_cmd_query("node=foo&action=on"), "node 1..8|all");
    assert_err(ledhub::parse_cmd_query("node=&action=on"), "node 1..8|all");
}

static void test_error_strip_range() {
    assert_err(ledhub::parse_cmd_query("node=1&strip=-1&action=on"), "strip 0..4");
    assert_err(ledhub::parse_cmd_query("node=1&strip=5&action=on"), "strip 0..4");
    assert_err(ledhub::parse_cmd_query("node=1&strip=abc&action=on"), "strip 0..4");
}

static void test_error_action_required() {
    assert_err(ledhub::parse_cmd_query("node=1"), "action required");
    assert_err(ledhub::parse_cmd_query("node=1&strip=2"), "action required");
}

static void test_error_action_unknown() {
    assert_err(ledhub::parse_cmd_query("node=1&action=blink"), "action on|off|bri|rgb");
}

static void test_error_bri_value() {
    assert_err(ledhub::parse_cmd_query("node=1&action=bri"), "value required");
    assert_err(ledhub::parse_cmd_query("node=1&action=bri&value=abc"), "value 0..100");
    assert_err(ledhub::parse_cmd_query("node=1&action=bri&value="), "value 0..100");
}

static void test_error_rgb_channel() {
    assert_err(ledhub::parse_cmd_query("node=1&action=rgb&r=abc"), "r/g/b 0..255");
    assert_err(ledhub::parse_cmd_query("node=1&action=rgb&g="), "r/g/b 0..255");
    assert_err(ledhub::parse_cmd_query("node=1&action=rgb&b=1x"), "r/g/b 0..255");
}

static void test_priority_node_before_strip_before_action() {
    // Invalid node wins even if strip/action are also bad/missing.
    assert_err(ledhub::parse_cmd_query("node=9&strip=9&action=wat"), "node 1..8|all");
    // Valid node, invalid strip wins before missing/invalid action.
    assert_err(ledhub::parse_cmd_query("node=1&strip=9"), "strip 0..4");
    assert_err(ledhub::parse_cmd_query("node=1&strip=9&action=wat"), "strip 0..4");
    // Valid node+strip, missing action.
    assert_err(ledhub::parse_cmd_query("node=1&strip=2"), "action required");
}

static void test_priority_action_value_before_rgb() {
    // bri: action is known, then value validation.
    assert_err(ledhub::parse_cmd_query("node=1&action=bri&value=nope"), "value 0..100");
    // rgb: per-channel parse/clamp happens in r,g,b order; bad r fails first.
    assert_err(ledhub::parse_cmd_query("node=1&action=rgb&r=bad&g=bad"), "r/g/b 0..255");
}

static void test_malformed_query_strings() {
    assert_err(ledhub::parse_cmd_query("&&&"), "node required");
    assert_err(ledhub::parse_cmd_query("???"), "node required");
    assert_err(ledhub::parse_cmd_query("node=1&&&"), "action required");
    // A broken token without '=' for a required key should not be accepted as that key.
    assert_err(ledhub::parse_cmd_query("node1actionon"), "node required");
}

static void test_value_not_number_node_strip_rgb() {
    assert_err(ledhub::parse_cmd_query("node=1a&action=on"), "node 1..8|all");
    assert_err(ledhub::parse_cmd_query("node=1&strip=2x&action=on"), "strip 0..4");
    assert_err(ledhub::parse_cmd_query("node=1&action=rgb&r=1.5"), "r/g/b 0..255");
}

static void test_percent_decoding() {
    // Percent-encoded values should decode like httpd_query_key_value.
    const ledhub::WebQueryResult r = ledhub::parse_cmd_query("node=%61ll&action=%6F%6E");
    assert_ok(r);
    TEST_ASSERT_EQUAL_UINT8(0, r.command.nodeId);
    TEST_ASSERT_EQUAL_UINT8(static_cast<uint8_t>(ledhub::CmdKind::Power), static_cast<uint8_t>(r.command.cmd.kind));
    TEST_ASSERT_EQUAL_UINT16(1, r.command.cmd.arg);

    const ledhub::WebQueryResult bri = ledhub::parse_cmd_query("node=1&action=bri&value=%35%35");
    assert_ok(bri);
    TEST_ASSERT_EQUAL_UINT8(55, bri.command.cmd.a);
}

int main(int argc, char** argv) {
    (void)argc;
    (void)argv;
    UNITY_BEGIN();
    RUN_TEST(test_on_all_default_strip);
    RUN_TEST(test_off_node1_strip4);
    RUN_TEST(test_bri_node8_strip0);
    RUN_TEST(test_bri_clamp_negative_and_over);
    RUN_TEST(test_rgb_full);
    RUN_TEST(test_rgb_partial_defaults);
    RUN_TEST(test_rgb_clamp);
    RUN_TEST(test_any_key_order_and_extra_keys_ignored);
    RUN_TEST(test_error_node_required);
    RUN_TEST(test_error_node_range);
    RUN_TEST(test_error_strip_range);
    RUN_TEST(test_error_action_required);
    RUN_TEST(test_error_action_unknown);
    RUN_TEST(test_error_bri_value);
    RUN_TEST(test_error_rgb_channel);
    RUN_TEST(test_priority_node_before_strip_before_action);
    RUN_TEST(test_priority_action_value_before_rgb);
    RUN_TEST(test_malformed_query_strings);
    RUN_TEST(test_value_not_number_node_strip_rgb);
    RUN_TEST(test_percent_decoding);
    return UNITY_END();
}
