// Чистая логика OTA-приёмника узла (без Arduino/ESP-IDF/PSA).
#include "ota/node_ota.h"

#include <cstring>

namespace ledhub {

NodeOtaReceiver::NodeOtaReceiver(NodeOtaBackend& backend) : backend_(backend) {}

void NodeOtaReceiver::reset() {
    backend_.abort();
    active_ = false;
    nextSeq_ = 0;
    written_ = 0;
    expectedSize_ = 0;
    endAcked_ = false;
    endSeq_ = 0;
    rebootAtMs_ = 0;
    std::memset(expectedHash_, 0, sizeof(expectedHash_));
}

uint8_t NodeOtaReceiver::handleBegin(const Frame& frame, uint32_t nowMs) {
    (void)nowMs;
    reset();
    if (frame.len < sizeof(OtaBeginPayload)) {
        return 2;
    }
    OtaBeginPayload begin;
    std::memcpy(&begin, frame.payload, sizeof(begin));
    const uint32_t size = begin.size;
    if (size == 0) {
        return 2;
    }
    const uint8_t err = backend_.begin(size);
    if (err != 0) {
        return err;
    }
    expectedSize_ = size;
    std::memcpy(expectedHash_, begin.sha256, sizeof(expectedHash_));
    active_ = true;
    nextSeq_ = static_cast<uint16_t>(frame.seq + 1);
    written_ = 0;
    rebootAtMs_ = 0;
    return 0;
}

uint8_t NodeOtaReceiver::handleData(const Frame& frame) {
    if (!active_) {
        return 1;
    }
    if (frame.seq != nextSeq_) {
        // Повтор кадра, ACK на который потерялся: не писать повторно.
        if (written_ > 0 && frame.seq == static_cast<uint16_t>(nextSeq_ - 1)) {
            return 0;
        }
        return 2;
    }
    if (frame.len == 0 || frame.len > FRAME_MAX_PAYLOAD) {
        return 2;
    }
    if (!backend_.write(frame.payload, frame.len)) {
        reset();
        return 5;
    }
    written_ += frame.len;
    ++nextSeq_;
    return 0;
}

NodeOtaReceiver::EndResult NodeOtaReceiver::handleEnd(const Frame& frame, uint32_t nowMs) {
    EndResult result;
    if (!active_) {
        // Повтор OtaEnd после принятого образа: подтвердить ещё раз.
        if (endAcked_ && frame.seq == endSeq_) {
            result.status = 0;
            return result;
        }
        result.status = 1;
        return result;
    }
    if (written_ != expectedSize_) {
        reset();
        result.status = 6;
        return result;
    }
    const uint8_t err = backend_.finish(expectedHash_);
    if (err != 0) {
        if (err == 6) {
            reset();
        } else {
            // При ошибке esp_ota_end/set_boot прошивка просто выключает OTA
            // (handle/раздел уже очищены бэкендом).
            active_ = false;
        }
        result.status = err;
        return result;
    }
    active_ = false;
    endAcked_ = true;
    endSeq_ = frame.seq;
    rebootAtMs_ = nowMs + 1500;
    result.status = 0;
    result.accepted = true;
    return result;
}

void NodeOtaReceiver::abort() {
    reset();
}

bool NodeOtaReceiver::takeReboot(uint32_t nowMs) {
    if (rebootAtMs_ == 0) {
        return false;
    }
    if (static_cast<int32_t>(nowMs - rebootAtMs_) >= 0) {
        rebootAtMs_ = 0;
        return true;
    }
    return false;
}

}  // namespace ledhub
