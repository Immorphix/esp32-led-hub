// Host-тесты proto/frame.cpp: CRC, сборка/разбор кадров, размеры структур.
#include <unity.h>

#include <cstring>

#include "config.h"
#include "proto/frame.h"

using namespace ledhub;

void test_crc16_check_value() {
    const uint8_t data[] = "123456789";
    TEST_ASSERT_EQUAL_HEX16(0x29B1, crc16_ccitt(data, 9));
    TEST_ASSERT_EQUAL_HEX16(0xFFFF, crc16_ccitt(nullptr, 0));
}

void test_frame_roundtrip() {
    Frame in;
    in.type = MsgType::Command;
    in.node = 2;
    in.seq = 0x1234;
    in.len = 3;
    in.payload[0] = 0x11;
    in.payload[1] = 0x22;
    in.payload[2] = 0x33;

    uint8_t buf[FRAME_MAX_SIZE] = {};
    const size_t n = encode_frame(in, buf, sizeof(buf));
    TEST_ASSERT_EQUAL_UINT(FRAME_HEADER_SIZE + 3 + FRAME_CRC_SIZE, n);
    TEST_ASSERT_EQUAL_UINT8(PROTO_VERSION, buf[0]);
    TEST_ASSERT_EQUAL_UINT8(static_cast<uint8_t>(MsgType::Command), buf[1]);
    TEST_ASSERT_EQUAL_UINT8(2, buf[2]);
    TEST_ASSERT_EQUAL_UINT8(0x34, buf[3]);
    TEST_ASSERT_EQUAL_UINT8(0x12, buf[4]);
    TEST_ASSERT_EQUAL_UINT8(3, buf[5]);
    TEST_ASSERT_EQUAL_HEX8(0x11, buf[6]);
    TEST_ASSERT_EQUAL_HEX8(0x22, buf[7]);
    TEST_ASSERT_EQUAL_HEX8(0x33, buf[8]);

    Frame out;
    TEST_ASSERT_TRUE(decode_frame(buf, n, out));
    TEST_ASSERT_EQUAL_UINT8(PROTO_VERSION, out.version);
    TEST_ASSERT_EQUAL_INT(static_cast<int>(MsgType::Command), static_cast<int>(out.type));
    TEST_ASSERT_EQUAL_UINT8(2, out.node);
    TEST_ASSERT_EQUAL_HEX16(0x1234, out.seq);
    TEST_ASSERT_EQUAL_UINT8(3, out.len);
    TEST_ASSERT_EQUAL_HEX8(0x11, out.payload[0]);
    TEST_ASSERT_EQUAL_HEX8(0x22, out.payload[1]);
    TEST_ASSERT_EQUAL_HEX8(0x33, out.payload[2]);
    TEST_ASSERT_EQUAL_HEX8(0, out.payload[3]);  // хвост обнуляется
}

void test_frame_rejects_invalid() {
    Frame frame;
    frame.type = MsgType::Status;
    frame.len = 2;
    frame.payload[0] = 0xAA;
    frame.payload[1] = 0xBB;
    uint8_t buf[FRAME_MAX_SIZE] = {};
    const size_t n = encode_frame(frame, buf, sizeof(buf));
    TEST_ASSERT_GREATER_THAN(0, n);

    // Мало места в выходном буфере / слишком длинный payload.
    uint8_t tiny[4] = {};
    TEST_ASSERT_EQUAL_UINT(0, encode_frame(frame, tiny, sizeof(tiny)));
    Frame tooLong;
    tooLong.len = FRAME_MAX_PAYLOAD + 1;
    TEST_ASSERT_EQUAL_UINT(0, encode_frame(tooLong, buf, sizeof(buf)));

    // Битый CRC.
    uint8_t bad[FRAME_MAX_SIZE];
    std::memcpy(bad, buf, n);
    bad[n - 1] ^= 0x01;
    Frame out;
    TEST_ASSERT_FALSE(decode_frame(bad, n, out));

    // Обрезанный кадр, null, короткий заголовок.
    TEST_ASSERT_FALSE(decode_frame(buf, n - 1, out));
    TEST_ASSERT_FALSE(decode_frame(nullptr, n, out));
    TEST_ASSERT_FALSE(decode_frame(buf, FRAME_HEADER_SIZE + FRAME_CRC_SIZE - 1, out));

    // Неподдерживаемая версия протокола.
    Frame otherVersion;
    otherVersion.version = static_cast<uint8_t>(PROTO_VERSION + 1);
    otherVersion.len = 0;
    const size_t m = encode_frame(otherVersion, buf, sizeof(buf));
    TEST_ASSERT_GREATER_THAN(0, m);
    TEST_ASSERT_FALSE(decode_frame(buf, m, out));

    // len в заголовке больше FRAME_MAX_PAYLOAD.
    std::memcpy(bad, buf, m);
    bad[5] = FRAME_MAX_PAYLOAD + 1;
    TEST_ASSERT_FALSE(decode_frame(bad, sizeof(bad), out));
}

void test_command_payload_roundtrip() {
    CommandPayload cmd;
    cmd.strip = 2;
    cmd.kind = CmdKind::Rgb;
    cmd.a = 10;
    cmd.b = 20;
    cmd.c = 30;
    cmd.arg = 0;
    Frame frame = make_command(3, 7, cmd);
    TEST_ASSERT_EQUAL_UINT8(static_cast<uint8_t>(MsgType::Command), static_cast<uint8_t>(frame.type));
    TEST_ASSERT_EQUAL_UINT8(3, frame.node);
    TEST_ASSERT_EQUAL_HEX16(7, frame.seq);
    TEST_ASSERT_EQUAL_UINT8(sizeof(CommandPayload), frame.len);

    CommandPayload out;
    TEST_ASSERT_TRUE(read_command_payload(frame, out));
    TEST_ASSERT_EQUAL_UINT8(2, out.strip);
    TEST_ASSERT_EQUAL_INT(static_cast<int>(CmdKind::Rgb), static_cast<int>(out.kind));
    TEST_ASSERT_EQUAL_UINT8(10, out.a);
    TEST_ASSERT_EQUAL_UINT8(20, out.b);
    TEST_ASSERT_EQUAL_UINT8(30, out.c);

    Frame wrongType = frame;
    wrongType.type = MsgType::Ack;
    TEST_ASSERT_FALSE(read_command_payload(wrongType, out));
    Frame tooShort = frame;
    tooShort.len = sizeof(CommandPayload) - 1;
    TEST_ASSERT_FALSE(read_command_payload(tooShort, out));
}

void test_protocol_static_sizes() {
    TEST_ASSERT_EQUAL_INT(4, PROTO_VERSION);
    TEST_ASSERT_EQUAL_INT(4, STRIP_COUNT);
    TEST_ASSERT_EQUAL_UINT(12, sizeof(WireStrip));
    TEST_ASSERT_EQUAL_UINT(52, sizeof(StatusPayload));
    TEST_ASSERT_EQUAL_UINT(31, sizeof(BleDevicePayload));
    TEST_ASSERT_EQUAL_UINT(7, sizeof(SetMacPayload));
    TEST_ASSERT_EQUAL_UINT(36, sizeof(OtaBeginPayload));
    TEST_ASSERT_EQUAL_UINT(7, sizeof(CommandPayload));
}
