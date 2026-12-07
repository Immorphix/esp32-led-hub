// Кадр ESP-NOW: сборка, разбор, CRC16-CCITT.
#include "proto/frame.h"

#include <cstring>

namespace ledhub {

uint16_t crc16_ccitt(const uint8_t* data, size_t len) {
    uint16_t crc = 0xFFFF;
    for (size_t i = 0; i < len; ++i) {
        crc ^= static_cast<uint16_t>(data[i]) << 8;
        for (int bit = 0; bit < 8; ++bit) {
            crc = (crc & 0x8000) ? static_cast<uint16_t>((crc << 1) ^ 0x1021)
                                 : static_cast<uint16_t>(crc << 1);
        }
    }
    return crc;
}

size_t encode_frame(const Frame& frame, uint8_t* out, size_t cap) {
    if (frame.len > FRAME_MAX_PAYLOAD) {
        return 0;
    }
    const size_t total = FRAME_HEADER_SIZE + frame.len + FRAME_CRC_SIZE;
    if (cap < total) {
        return 0;
    }
    out[0] = frame.version;
    out[1] = static_cast<uint8_t>(frame.type);
    out[2] = frame.node;
    out[3] = static_cast<uint8_t>(frame.seq & 0xFF);
    out[4] = static_cast<uint8_t>(frame.seq >> 8);
    out[5] = frame.len;
    if (frame.len) {
        std::memcpy(out + FRAME_HEADER_SIZE, frame.payload, frame.len);
    }
    const uint16_t crc = crc16_ccitt(out, FRAME_HEADER_SIZE + frame.len);
    out[FRAME_HEADER_SIZE + frame.len] = static_cast<uint8_t>(crc & 0xFF);
    out[FRAME_HEADER_SIZE + frame.len + 1] = static_cast<uint8_t>(crc >> 8);
    return total;
}

bool decode_frame(const uint8_t* data, size_t len, Frame& out) {
    if (data == nullptr || len < FRAME_HEADER_SIZE + FRAME_CRC_SIZE) {
        return false;
    }
    const uint8_t payloadLen = data[5];
    if (payloadLen > FRAME_MAX_PAYLOAD) {
        return false;
    }
    const size_t total = FRAME_HEADER_SIZE + payloadLen + FRAME_CRC_SIZE;
    if (len < total) {
        return false;
    }
    const uint16_t expected = crc16_ccitt(data, FRAME_HEADER_SIZE + payloadLen);
    const uint16_t received = static_cast<uint16_t>(data[FRAME_HEADER_SIZE + payloadLen]) |
                              (static_cast<uint16_t>(data[FRAME_HEADER_SIZE + payloadLen + 1]) << 8);
    if (expected != received) {
        return false;
    }
    out.version = data[0];
    out.type = static_cast<MsgType>(data[1]);
    out.node = data[2];
    out.seq = static_cast<uint16_t>(data[3]) | (static_cast<uint16_t>(data[4]) << 8);
    out.len = payloadLen;
    std::memset(out.payload, 0, sizeof(out.payload));
    if (payloadLen) {
        std::memcpy(out.payload, data + FRAME_HEADER_SIZE, payloadLen);
    }
    return out.version == PROTO_VERSION;
}

bool read_command_payload(const Frame& frame, CommandPayload& out) {
    if (frame.type != MsgType::Command || frame.len < sizeof(CommandPayload)) {
        return false;
    }
    std::memcpy(&out, frame.payload, sizeof(CommandPayload));
    return true;
}

Frame make_command(uint8_t node, uint16_t seq, const CommandPayload& cmd) {
    Frame frame;
    frame.type = MsgType::Command;
    frame.node = node;
    frame.seq = seq;
    frame.len = sizeof(CommandPayload);
    std::memcpy(frame.payload, &cmd, sizeof(CommandPayload));
    return frame;
}

}  // namespace ledhub
