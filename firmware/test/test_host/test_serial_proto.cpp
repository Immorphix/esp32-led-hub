// Host-тесты proto/serial_proto.cpp: разбор текстовых команд платы.
#include <unity.h>

#include <cstring>

#include "proto/serial_proto.h"

using namespace ledhub;

namespace {

bool parse(const char* line, SerialCommand& out) {
    return parse_serial_line(line, out);
}

}  // namespace

void test_serial_empty_and_unknown() {
    SerialCommand cmd;
    TEST_ASSERT_FALSE(parse(nullptr, cmd));
    TEST_ASSERT_FALSE(parse("", cmd));
    TEST_ASSERT_FALSE(parse("   ", cmd));
    TEST_ASSERT_FALSE(parse("garbage", cmd));
    TEST_ASSERT_FALSE(parse("5 on", cmd));      // полос всего 4
    TEST_ASSERT_FALSE(parse("node 0 on", cmd));
    TEST_ASSERT_FALSE(parse("node 9 on", cmd));
    TEST_ASSERT_FALSE(parse("rgb 1 2", cmd));
}

void test_serial_basic_commands() {
    SerialCommand cmd;
    TEST_ASSERT_TRUE(parse("on", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::On), static_cast<int>(cmd.kind));
    TEST_ASSERT_TRUE(parse("OFF", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::Off), static_cast<int>(cmd.kind));

    TEST_ASSERT_TRUE(parse("rgb 10 20 30", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::Rgb), static_cast<int>(cmd.kind));
    TEST_ASSERT_EQUAL_UINT8(10, cmd.rgb.r);
    TEST_ASSERT_EQUAL_UINT8(20, cmd.rgb.g);
    TEST_ASSERT_EQUAL_UINT8(30, cmd.rgb.b);

    // Каналы обрезаются в 0..255.
    TEST_ASSERT_TRUE(parse("rgb 300 -5 999", cmd));
    TEST_ASSERT_EQUAL_UINT8(255, cmd.rgb.r);
    TEST_ASSERT_EQUAL_UINT8(0, cmd.rgb.g);
    TEST_ASSERT_EQUAL_UINT8(255, cmd.rgb.b);

    TEST_ASSERT_TRUE(parse("red", cmd));
    TEST_ASSERT_EQUAL_UINT8(255, cmd.rgb.r);
    TEST_ASSERT_EQUAL_UINT8(0, cmd.rgb.g);
    TEST_ASSERT_EQUAL_UINT8(0, cmd.rgb.b);
    TEST_ASSERT_TRUE(parse("Green", cmd));
    TEST_ASSERT_EQUAL_UINT8(0, cmd.rgb.r);
    TEST_ASSERT_EQUAL_UINT8(255, cmd.rgb.g);
    TEST_ASSERT_TRUE(parse("blue", cmd));
    TEST_ASSERT_EQUAL_UINT8(255, cmd.rgb.b);
    TEST_ASSERT_TRUE(parse("white", cmd));
    TEST_ASSERT_EQUAL_UINT8(255, cmd.rgb.r);
    TEST_ASSERT_EQUAL_UINT8(255, cmd.rgb.g);
    TEST_ASSERT_EQUAL_UINT8(255, cmd.rgb.b);

    TEST_ASSERT_TRUE(parse("bri 40", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::Bright), static_cast<int>(cmd.kind));
    TEST_ASSERT_EQUAL_INT(40, cmd.value);
    TEST_ASSERT_TRUE(parse("bright 150", cmd));
    TEST_ASSERT_EQUAL_INT(100, cmd.value);
    TEST_ASSERT_TRUE(parse("bri -10", cmd));
    TEST_ASSERT_EQUAL_INT(0, cmd.value);

    TEST_ASSERT_TRUE(parse("status", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::Status), static_cast<int>(cmd.kind));
    TEST_ASSERT_TRUE(parse("status json", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::StatusJson), static_cast<int>(cmd.kind));
    TEST_ASSERT_TRUE(parse("ping", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::Ping), static_cast<int>(cmd.kind));
    TEST_ASSERT_TRUE(parse("ver", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::Ver), static_cast<int>(cmd.kind));
    TEST_ASSERT_TRUE(parse("version", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::Ver), static_cast<int>(cmd.kind));
    TEST_ASSERT_TRUE(parse("info", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::Info), static_cast<int>(cmd.kind));
    TEST_ASSERT_TRUE(parse("reboot", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::Reboot), static_cast<int>(cmd.kind));
    TEST_ASSERT_TRUE(parse("help", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::Help), static_cast<int>(cmd.kind));
    TEST_ASSERT_TRUE(parse("scan", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::Scan), static_cast<int>(cmd.kind));
}

void test_serial_prefixes() {
    SerialCommand cmd;
    // Числовой префикс на шлюзе — полоса/узел (легаси), node N — узел, node N S — узел+полоса.
    TEST_ASSERT_TRUE(parse("1 on", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::On), static_cast<int>(cmd.kind));
    TEST_ASSERT_EQUAL_INT(0, cmd.node);
    TEST_ASSERT_EQUAL_INT(1, cmd.strip);

    TEST_ASSERT_TRUE(parse("4 rgb 1 2 3", cmd));
    TEST_ASSERT_EQUAL_INT(4, cmd.strip);
    TEST_ASSERT_EQUAL_UINT8(1, cmd.rgb.r);

    TEST_ASSERT_TRUE(parse("node 1 on", cmd));
    TEST_ASSERT_EQUAL_INT(1, cmd.node);
    TEST_ASSERT_EQUAL_INT(0, cmd.strip);
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::On), static_cast<int>(cmd.kind));

    TEST_ASSERT_TRUE(parse("Node 8 4 RGB 1 2 3", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::Rgb), static_cast<int>(cmd.kind));
    TEST_ASSERT_EQUAL_INT(8, cmd.node);
    TEST_ASSERT_EQUAL_INT(4, cmd.strip);
    TEST_ASSERT_EQUAL_UINT8(1, cmd.rgb.r);
    TEST_ASSERT_EQUAL_UINT8(2, cmd.rgb.g);
    TEST_ASSERT_EQUAL_UINT8(3, cmd.rgb.b);

    TEST_ASSERT_TRUE(parse("node 2 1 bri 55", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::Bright), static_cast<int>(cmd.kind));
    TEST_ASSERT_EQUAL_INT(2, cmd.node);
    TEST_ASSERT_EQUAL_INT(1, cmd.strip);
    TEST_ASSERT_EQUAL_INT(55, cmd.value);

    TEST_ASSERT_TRUE(parse("node 2 status", cmd));
    TEST_ASSERT_EQUAL_INT(2, cmd.node);
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::Status), static_cast<int>(cmd.kind));
}

void test_serial_mac_commands() {
    SerialCommand cmd;
    TEST_ASSERT_TRUE(parse("mac", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::MacShow), static_cast<int>(cmd.kind));
    TEST_ASSERT_TRUE(parse("mac show", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::MacShow), static_cast<int>(cmd.kind));

    TEST_ASSERT_TRUE(parse("mac 2 AA:BB:CC:DD:EE:FF", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::MacSet), static_cast<int>(cmd.kind));
    TEST_ASSERT_EQUAL_INT(0, cmd.node);
    TEST_ASSERT_EQUAL_INT(2, cmd.strip);
    TEST_ASSERT_EQUAL_STRING("aa:bb:cc:dd:ee:ff", cmd.mac);

    TEST_ASSERT_TRUE(parse("node 1 mac 3 aa:bb:cc:dd:ee:01", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::MacSet), static_cast<int>(cmd.kind));
    TEST_ASSERT_EQUAL_INT(1, cmd.node);
    TEST_ASSERT_EQUAL_INT(3, cmd.strip);
    TEST_ASSERT_EQUAL_STRING("aa:bb:cc:dd:ee:01", cmd.mac);

    TEST_ASSERT_TRUE(parse("mac clear 4", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::MacClear), static_cast<int>(cmd.kind));
    TEST_ASSERT_EQUAL_INT(4, cmd.strip);
    TEST_ASSERT_TRUE(parse("node 1 mac clear 2", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::MacClear), static_cast<int>(cmd.kind));
    TEST_ASSERT_EQUAL_INT(1, cmd.node);
    TEST_ASSERT_EQUAL_INT(2, cmd.strip);

    TEST_ASSERT_FALSE(parse("mac clear 5", cmd));
    TEST_ASSERT_FALSE(parse("mac clear 12", cmd));
    TEST_ASSERT_FALSE(parse("mac 5 aa:bb:cc:dd:ee:ff", cmd));
    TEST_ASSERT_FALSE(parse("mac 2 aa:bb:cc:dd:ee", cmd));
    TEST_ASSERT_FALSE(parse("mac 2 zz:bb:cc:dd:ee:ff", cmd));
}

void test_serial_wifi_commands() {
    SerialCommand cmd;
    TEST_ASSERT_TRUE(parse("wifi", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::WifiStatus), static_cast<int>(cmd.kind));
    TEST_ASSERT_TRUE(parse("wifi status", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::WifiStatus), static_cast<int>(cmd.kind));
    TEST_ASSERT_TRUE(parse("wifi off", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::WifiOff), static_cast<int>(cmd.kind));

    // Пробелы в SSID/пароле значимы: ровно один пробел после ключевого слова — разделитель.
    TEST_ASSERT_TRUE(parse("wifi ssid My Net ", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::WifiSsid), static_cast<int>(cmd.kind));
    TEST_ASSERT_EQUAL_STRING("My Net ", cmd.ssid);
    TEST_ASSERT_TRUE(parse("WIFI SSID MyNet", cmd));
    TEST_ASSERT_EQUAL_STRING("MyNet", cmd.ssid);
    TEST_ASSERT_TRUE(parse("wifi ssid  Leading", cmd));
    TEST_ASSERT_EQUAL_STRING(" Leading", cmd.ssid);
    TEST_ASSERT_TRUE(parse("wifi pass  pass word ", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::WifiPass), static_cast<int>(cmd.kind));
    TEST_ASSERT_EQUAL_STRING(" pass word ", cmd.pass);

    TEST_ASSERT_FALSE(parse("wifi ssid", cmd));
    TEST_ASSERT_FALSE(parse("wifi ssid ", cmd));
    TEST_ASSERT_FALSE(parse("wifi pass", cmd));
    TEST_ASSERT_FALSE(parse("wifi pass ", cmd));
    TEST_ASSERT_FALSE(parse("wifi bogus", cmd));

    // 32 байта помещаются, 33 — уже нет.
    TEST_ASSERT_TRUE(parse("wifi ssid 12345678901234567890123456789012", cmd));
    TEST_ASSERT_EQUAL_UINT(32, std::strlen(cmd.ssid));
    TEST_ASSERT_FALSE(parse("wifi ssid 123456789012345678901234567890123", cmd));
    TEST_ASSERT_FALSE(parse("wifi pass 12345678901234567890123456789012345678901234567890123456789012345", cmd));
    TEST_ASSERT_TRUE(parse("wifi pass 1234567890123456789012345678901234567890123456789012345678901234", cmd));
    TEST_ASSERT_EQUAL_UINT(64, std::strlen(cmd.pass));
}

void test_serial_web_commands() {
    SerialCommand cmd;
    TEST_ASSERT_TRUE(parse("web", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::WebStatus), static_cast<int>(cmd.kind));
    TEST_ASSERT_TRUE(parse("web status", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::WebStatus), static_cast<int>(cmd.kind));
    TEST_ASSERT_TRUE(parse("web token", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::WebStatus), static_cast<int>(cmd.kind));
    TEST_ASSERT_TRUE(parse("web token   ", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::WebStatus), static_cast<int>(cmd.kind));

    // Веб-пароль и токен по-прежнему без хвостовых пробелов.
    TEST_ASSERT_TRUE(parse("web pass  secret  ", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::WebPass), static_cast<int>(cmd.kind));
    TEST_ASSERT_EQUAL_STRING("secret", cmd.pass);
    TEST_ASSERT_TRUE(parse("web token abc123 ", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::WebToken), static_cast<int>(cmd.kind));
    TEST_ASSERT_EQUAL_STRING("abc123", cmd.pass);
    TEST_ASSERT_FALSE(parse("web pass ", cmd));
    TEST_ASSERT_FALSE(parse("web bogus", cmd));
}

void test_serial_espnow_commands() {
    SerialCommand cmd;
    TEST_ASSERT_TRUE(parse("espnow", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::EspNowStatus), static_cast<int>(cmd.kind));
    TEST_ASSERT_TRUE(parse("espnow status", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::EspNowStatus), static_cast<int>(cmd.kind));
    TEST_ASSERT_TRUE(parse("espnow key", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::EspNowStatus), static_cast<int>(cmd.kind));
    TEST_ASSERT_TRUE(parse("espnow key gen", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::EspNowKeyGen), static_cast<int>(cmd.kind));
    TEST_ASSERT_TRUE(parse("espnow key clear", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::EspNowKeyClear), static_cast<int>(cmd.kind));

    TEST_ASSERT_TRUE(parse("espnow key 0123456789ABCDEF0123456789abcdef", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::EspNowKeySet), static_cast<int>(cmd.kind));
    TEST_ASSERT_EQUAL_STRING("0123456789abcdef0123456789abcdef", cmd.key);

    TEST_ASSERT_FALSE(parse("espnow key 0123456789abcdef0123456789abcde", cmd));
    TEST_ASSERT_FALSE(parse("espnow key 0123456789abcdef0123456789abcdef0", cmd));
    TEST_ASSERT_FALSE(parse("espnow key 0123456789abcdef0123456789abcdeg", cmd));
    TEST_ASSERT_FALSE(parse("espnow bogus", cmd));
}

void test_serial_misc_commands() {
    SerialCommand cmd;
    TEST_ASSERT_TRUE(parse("baud 921600", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::Baud), static_cast<int>(cmd.kind));
    TEST_ASSERT_EQUAL_INT(921600, cmd.value);
    TEST_ASSERT_TRUE(parse("baud 9600", cmd));
    TEST_ASSERT_EQUAL_INT(9600, cmd.value);
    TEST_ASSERT_FALSE(parse("baud 9599", cmd));
    TEST_ASSERT_FALSE(parse("baud 2000001", cmd));

    TEST_ASSERT_TRUE(parse("nodeid 1", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::SetNodeId), static_cast<int>(cmd.kind));
    TEST_ASSERT_EQUAL_INT(1, cmd.value);
    TEST_ASSERT_TRUE(parse("nodeid 8", cmd));
    TEST_ASSERT_EQUAL_INT(8, cmd.value);
    TEST_ASSERT_FALSE(parse("nodeid 0", cmd));
    TEST_ASSERT_FALSE(parse("nodeid 9", cmd));

    TEST_ASSERT_TRUE(parse("nodes", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::NodeList), static_cast<int>(cmd.kind));
    TEST_ASSERT_TRUE(parse("mode", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::ModeToggle), static_cast<int>(cmd.kind));
    TEST_ASSERT_TRUE(parse("mode alt", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::ModeAlt), static_cast<int>(cmd.kind));
    TEST_ASSERT_TRUE(parse("mode std", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::ModeStd), static_cast<int>(cmd.kind));

    // Хвостовые пробелы/переводы строк не мешают обычным командам.
    TEST_ASSERT_TRUE(parse("ping  \r", cmd));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(SerialKind::Ping), static_cast<int>(cmd.kind));
}
