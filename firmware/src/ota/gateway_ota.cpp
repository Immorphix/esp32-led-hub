// Чистая логика OTA-отправителя шлюза (без Arduino/SPIFFS/ESP-NOW).
#include "ota/gateway_ota.h"

#include <cstring>

namespace ledhub {

GatewayOtaSender::GatewayOtaSender(OtaBlockSource& source, OtaTransport& transport)
    : source_(source), transport_(transport) {}

bool GatewayOtaSender::begin(uint8_t nodeId, const uint8_t mac[6], uint32_t size,
                             const uint8_t sha256[32], uint32_t nowMs) {
    if (active_) {
        return false;
    }
    nodeId_ = nodeId;
    std::memcpy(mac_, mac, 6);
    size_ = size;
    seq_ = 0;
    sent_ = 0;
    retries_ = 0;
    logAt_ = 131072;
    pendingProgress_ = 0;
    lastAckStatus_ = 0;
    active_ = true;
    waitAck_ = false;

    Frame begin;
    begin.type = MsgType::OtaBegin;
    begin.node = nodeId;
    begin.seq = 0;
    begin.len = sizeof(OtaBeginPayload);
    OtaBeginPayload payload;
    payload.size = size;
    std::memcpy(payload.sha256, sha256, sizeof(payload.sha256));
    std::memcpy(begin.payload, &payload, sizeof(payload));
    sendFrame(begin, nowMs);
    return true;
}

void GatewayOtaSender::sendFrame(const Frame& frame, uint32_t nowMs) {
    frame_ = frame;
    waitAck_ = true;
    lastMs_ = nowMs;
    retries_ = 0;
    transport_.send(mac_, frame_);
}

void GatewayOtaSender::sendNext(uint32_t nowMs) {
    uint8_t buf[FRAME_MAX_PAYLOAD] = {};
    const size_t n = source_.read(buf, sizeof(buf));
    Frame frame;
    frame.node = nodeId_;
    frame.seq = ++seq_;
    if (n > 0) {
        const size_t len = n > FRAME_MAX_PAYLOAD ? FRAME_MAX_PAYLOAD : n;
        frame.type = MsgType::OtaData;
        frame.len = static_cast<uint8_t>(len);
        std::memcpy(frame.payload, buf, len);
    } else {
        frame.type = MsgType::OtaEnd;
        frame.len = 0;
    }
    sendFrame(frame, nowMs);
}

GatewayOtaSender::AckResult GatewayOtaSender::onAck(const Frame& frame,
                                                    const uint8_t mac[6],
                                                    uint32_t nowMs) {
    if (!active_ || !waitAck_) {
        return AckResult::Ignored;
    }
    if (std::memcmp(mac, mac_, 6) != 0 || frame.seq != frame_.seq || frame.len < 1) {
        return AckResult::Ignored;
    }
    if (frame.payload[0] != 0) {
        lastAckStatus_ = frame.payload[0];
        active_ = false;
        waitAck_ = false;
        return AckResult::Aborted;
    }
    waitAck_ = false;
    if (frame_.type == MsgType::OtaBegin) {
        sendNext(nowMs);
        return AckResult::Advanced;
    }
    if (frame_.type == MsgType::OtaData) {
        sent_ += frame_.len;
        if (sent_ >= logAt_) {
            pendingProgress_ = sent_;
            logAt_ += 131072;
        }
        sendNext(nowMs);
        return AckResult::Advanced;
    }
    if (frame_.type == MsgType::OtaEnd) {
        active_ = false;
        waitAck_ = false;
        return AckResult::Completed;
    }
    return AckResult::Ignored;
}

GatewayOtaSender::PollResult GatewayOtaSender::poll(uint32_t nowMs) {
    if (!active_) {
        return PollResult::Idle;
    }
    if (waitAck_ && nowMs - lastMs_ >= 500) {
        if (++retries_ > 5) {
            active_ = false;
            waitAck_ = false;
            return PollResult::Aborted;
        }
        lastMs_ = nowMs;
        transport_.send(mac_, frame_);
        return PollResult::Retried;
    }
    return waitAck_ ? PollResult::Waiting : PollResult::Idle;
}

void GatewayOtaSender::abort() {
    active_ = false;
    waitAck_ = false;
    pendingProgress_ = 0;
}

uint32_t GatewayOtaSender::takeProgress() {
    const uint32_t value = pendingProgress_;
    pendingProgress_ = 0;
    return value;
}

}  // namespace ledhub
