// Host-тесты proto/status_json.cpp: агрегированный JSON статуса шлюза.
#include <unity.h>

#include <cstring>
#include <string>

#include "config.h"
#include "net/registry.h"
#include "proto/frame.h"
#include "proto/status_json.h"

using namespace ledhub;

namespace {

std::string zeroLegacyStrip(int id) {
    return "{\"id\":" + std::to_string(id) +
           ",\"mac\":\"00:00:00:00:00:00\",\"online\":false,\"rssi\":0,"
           "\"power\":false,\"ble\":false,\"bleMac\":\"00:00:00:00:00:00\","
           "\"r\":0,\"g\":0,\"b\":0,\"bright\":0}";
}

std::string zeroNodeStrip(int id) {
    return "{\"id\":" + std::to_string(id) +
           ",\"power\":false,\"ble\":false,\"bleMac\":\"00:00:00:00:00:00\","
           "\"bright\":0,\"r\":0,\"g\":0,\"b\":0}";
}

}  // namespace

void test_status_json_empty_registry() {
    NodeRegistry reg;
    char buf[1024] = {};
    format_gateway_status_json(buf, sizeof(buf), reg, 921600, 5000, 12345, "ALT",
                               "192.168.1.5");
    std::string expected =
        std::string("{\"type\":\"status\",\"role\":\"gateway\",\"fw\":\"") + FW_VERSION +
        "\",\"mode\":\"ALT\",\"baud\":921600,\"uptime\":5,\"heap\":12345,"
        "\"sta_ip\":\"192.168.1.5\",\"nodes\":[],\"strips\":[" +
        zeroLegacyStrip(1) + "," + zeroLegacyStrip(2) + "," + zeroLegacyStrip(3) + "," +
        zeroLegacyStrip(4) + "]}";
    TEST_ASSERT_EQUAL_STRING(expected.c_str(), buf);

    // nullptr mode/staIp подставляют "ALT" и пустую строку.
    format_gateway_status_json(buf, sizeof(buf), reg, 115200, 0, 0, nullptr, nullptr);
    TEST_ASSERT_NOT_NULL(std::strstr(buf, "\"mode\":\"ALT\""));
    TEST_ASSERT_NOT_NULL(std::strstr(buf, "\"sta_ip\":\"\""));
    TEST_ASSERT_NOT_NULL(std::strstr(buf, "\"uptime\":0"));
}

void test_status_json_with_nodes() {
    NodeRegistry reg;
    const uint8_t mac1[6] = {0xAA, 0xBB, 0xCC, 0xDD, 0xEE, 0x01};
    const uint8_t mac2[6] = {0xAA, 0xBB, 0xCC, 0xDD, 0xEE, 0x02};
    NodeInfo* n1 = reg.addKnown(1, mac1);
    NodeInfo* n2 = reg.addKnown(2, mac2);
    TEST_ASSERT_NOT_NULL(n1);
    TEST_ASSERT_NOT_NULL(n2);
    n1->online = true;
    n1->rssi = -42;
    std::strncpy(n1->fw, "2.7.2", sizeof(n1->fw) - 1);
    n1->hasStatus = true;
    n1->lastStatusMs = 4000;
    n1->uptimeSec = 77;
    std::memset(static_cast<void*>(&n1->status), 0, sizeof(n1->status));
    WireStrip& s0 = n1->status.strips[0];
    s0.power = 1;
    s0.bright = 80;
    s0.r = 10;
    s0.g = 20;
    s0.b = 30;
    s0.ble = 1;
    const uint8_t bleMac[6] = {0x11, 0x22, 0x33, 0x44, 0x55, 0x66};
    std::memcpy(s0.mac, bleMac, 6);

    n2->online = false;
    n2->rssi = -55;

    char buf[4096] = {};
    format_gateway_status_json(buf, sizeof(buf), reg, 921600, 5000, 12345, "ALT",
                               "192.168.1.5");

    std::string node1Strips;
    node1Strips +=
        "{\"id\":1,\"power\":true,\"ble\":true,\"bleMac\":\"11:22:33:44:55:66\","
        "\"bright\":80,\"r\":10,\"g\":20,\"b\":30}";
    for (int id = 2; id <= 4; ++id) {
        node1Strips += "," + zeroNodeStrip(id);
    }
    std::string node2Strips;
    for (int id = 1; id <= 4; ++id) {
        node2Strips += (id == 1 ? "" : ",") + zeroNodeStrip(id);
    }
    std::string expected =
        std::string("{\"type\":\"status\",\"role\":\"gateway\",\"fw\":\"") + FW_VERSION +
        "\",\"mode\":\"ALT\",\"baud\":921600,\"uptime\":5,\"heap\":12345,"
        "\"sta_ip\":\"192.168.1.5\",\"nodes\":["
        "{\"id\":1,\"mac\":\"AA:BB:CC:DD:EE:01\",\"rssi\":-42,\"fw\":\"2.7.2\","
        "\"online\":true,\"uptime\":77,\"hasStatus\":true,\"lastStatusAge\":1000,"
        "\"strips\":[" + node1Strips + "]},"
        "{\"id\":2,\"mac\":\"AA:BB:CC:DD:EE:02\",\"rssi\":-55,\"fw\":\"\","
        "\"online\":false,\"uptime\":0,\"hasStatus\":false,\"lastStatusAge\":0,"
        "\"strips\":[" + node2Strips + "]}],\"strips\":["
        "{\"id\":1,\"mac\":\"AA:BB:CC:DD:EE:01\",\"online\":true,\"rssi\":-42,"
        "\"power\":true,\"ble\":true,\"bleMac\":\"11:22:33:44:55:66\","
        "\"r\":10,\"g\":20,\"b\":30,\"bright\":80},"
        "{\"id\":2,\"mac\":\"AA:BB:CC:DD:EE:02\",\"online\":false,\"rssi\":-55,"
        "\"power\":false,\"ble\":false,\"bleMac\":\"00:00:00:00:00:00\","
        "\"r\":0,\"g\":0,\"b\":0,\"bright\":0}," +
        zeroLegacyStrip(3) + "," + zeroLegacyStrip(4) + "]}";
    TEST_ASSERT_EQUAL_STRING(expected.c_str(), buf);
}

void test_status_json_truncation_is_safe() {
    NodeRegistry reg;
    const uint8_t mac[6] = {1, 2, 3, 4, 5, 6};
    reg.addKnown(1, mac);
    NodeInfo* node = reg.byId(1);
    node->online = true;
    std::strncpy(node->fw, "2.7.2", sizeof(node->fw) - 1);
    node->hasStatus = true;
    node->lastStatusMs = 100;
    std::memset(static_cast<void*>(&node->status), 0, sizeof(node->status));

    constexpr size_t kCap = 64;
    uint8_t storage[kCap + 16];
    std::memset(storage, 0xAA, sizeof(storage));
    format_gateway_status_json(reinterpret_cast<char*>(storage), kCap, reg, 921600, 500,
                               5000, "ALT", "10.0.0.2");
    // Строка завершилась внутри буфера, за пределами cap ничего не тронуто.
    TEST_ASSERT_TRUE(std::memchr(storage, '\0', kCap) != nullptr);
    TEST_ASSERT_TRUE(std::strlen(reinterpret_cast<char*>(storage)) < kCap);
    for (size_t i = kCap; i < sizeof(storage); ++i) {
        TEST_ASSERT_EQUAL_HEX8(0xAA, storage[i]);
    }

    // cap=1 — только нулевой байт; null/0 не падают.
    char one[2] = {'x', 'x'};
    format_gateway_status_json(one, 1, reg, 921600, 500, 5000, "ALT", "10.0.0.2");
    TEST_ASSERT_EQUAL_CHAR('\0', one[0]);
    TEST_ASSERT_EQUAL_CHAR('x', one[1]);
    format_gateway_status_json(nullptr, 100, reg, 921600, 500, 5000, "ALT", "10.0.0.2");
    char tiny[4] = {'x', 'x', 'x', 'x'};
    format_gateway_status_json(tiny, 0, reg, 921600, 500, 5000, "ALT", "10.0.0.2");
    TEST_ASSERT_EQUAL_CHAR('x', tiny[0]);
}
