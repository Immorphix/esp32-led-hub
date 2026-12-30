// Кадр ESP-NOW: заголовок, полезная нагрузка, CRC16.
#pragma once

#include <cstddef>
#include <cstdint>

#include "config.h"

namespace ledhub {

enum class MsgType : uint8_t {
    Hello = 1,     // broadcast поиска от мастера
    HelloAck = 2,  // ответ узла
    Command = 3,   // команда узлу
    Ack = 4,       // подтверждение прикладного уровня
    Status = 5,    // состояние узла
    Event = 6,     // событие (кнопка и т.п.)
    BleDevice = 7, // найденная BLE-лента (узел -> шлюз)
    SetStripMac = 8, // назначить MAC ленты (шлюз -> узел)
    OtaBegin = 9,   // начало OTA: payload uint32_t size
    OtaData = 10,   // блок OTA: payload 1..64 байта
    OtaEnd = 11,    // конец OTA: проверка и переключение раздела
    OtaAck = 12,    // ответ узла: payload[0] status (0=ok)
};

enum class CmdKind : uint8_t {
    Power = 1,
    Rgb = 2,
    Bright = 3,
    Cct = 4,
    Scan = 5,       // принудительный BLE-скан
    Ping = 9,
};

constexpr size_t FRAME_HEADER_SIZE = 6;
constexpr size_t FRAME_MAX_PAYLOAD = 64;
constexpr size_t FRAME_CRC_SIZE = 2;
constexpr size_t FRAME_MAX_SIZE = FRAME_HEADER_SIZE + FRAME_MAX_PAYLOAD + FRAME_CRC_SIZE;

struct Frame {
    uint8_t version = PROTO_VERSION;
    MsgType type = MsgType::Hello;
    uint8_t node = 0;
    uint16_t seq = 0;
    uint8_t len = 0;
    uint8_t payload[FRAME_MAX_PAYLOAD] = {};
};

struct CommandPayload {
    uint8_t strip = 0;  // 0 = обе, 1..2 = конкретная
    CmdKind kind = CmdKind::Ping;
    uint8_t a = 0;
    uint8_t b = 0;
    uint8_t c = 0;
    uint16_t arg = 0;   // яркость или CCT
} __attribute__((packed));

struct WireStrip {
    uint8_t power = 0;
    uint8_t bright = 100;
    uint8_t r = 255;
    uint8_t g = 190;
    uint8_t b = 110;
    uint8_t ble = 0;      // 1 = BLE-лента реально подключена
    uint8_t mac[6] = {};  // MAC BLE-ленты в порядке записи
} __attribute__((packed));

struct StatusPayload {
    WireStrip strips[STRIP_COUNT];
    uint32_t uptimeSec = 0;  // старые узлы могли не присылать хвост
} __attribute__((packed));

struct BleDevicePayload {
    uint8_t mac[6];
    int8_t rssi;
    char name[24];
} __attribute__((packed));

struct SetMacPayload {
    uint8_t strip;
    uint8_t mac[6];
} __attribute__((packed));

struct OtaBeginPayload {
    uint32_t size = 0;
    uint8_t sha256[32] = {};
} __attribute__((packed));

// 48 байт только ленты; полный payload — 52 байта.
constexpr size_t STATUS_STRIPS_SIZE = sizeof(WireStrip) * STRIP_COUNT;
constexpr size_t STATUS_PAYLOAD_SIZE = sizeof(StatusPayload);
static_assert(sizeof(CommandPayload) == 7, "CommandPayload layout changed: bump PROTO_VERSION");
static_assert(sizeof(WireStrip) == 12, "WireStrip layout changed: bump PROTO_VERSION");
static_assert(sizeof(StatusPayload) == 52, "StatusPayload layout changed: bump PROTO_VERSION");
static_assert(sizeof(BleDevicePayload) == 31, "BleDevicePayload layout changed");
static_assert(sizeof(SetMacPayload) == 7, "SetMacPayload layout changed");
static_assert(sizeof(OtaBeginPayload) == 36, "OtaBeginPayload layout changed: bump PROTO_VERSION");

uint16_t crc16_ccitt(const uint8_t* data, size_t len);

// Возвращает число записанных байт или 0, если не влезло.
size_t encode_frame(const Frame& frame, uint8_t* out, size_t cap);

// false — битый кадр, неверная версия или обрезанные данные.
bool decode_frame(const uint8_t* data, size_t len, Frame& out);

bool read_command_payload(const Frame& frame, CommandPayload& out);

Frame make_command(uint8_t node, uint16_t seq, const CommandPayload& cmd);

}  // namespace ledhub
