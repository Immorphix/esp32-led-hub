// Чистая логика OTA-отправителя шлюза (без Arduino/SPIFFS/ESP-NOW).
#pragma once

#include <cstddef>
#include <cstdint>

#include "proto/frame.h"

namespace ledhub {

// Источник блоков образа (в прошивке — файл SPIFFS /node.ota).
class OtaBlockSource {
public:
    virtual ~OtaBlockSource() = default;
    virtual size_t read(uint8_t* out, size_t cap) = 0;
};

// Транспорт отправки OTA-кадров (в прошивке — EspNowLink::send).
class OtaTransport {
public:
    virtual ~OtaTransport() = default;
    virtual bool send(const uint8_t mac[6], const Frame& frame) = 0;
};

class GatewayOtaSender {
public:
    enum class AckResult { Ignored, Advanced, Completed, Aborted };
    enum class PollResult { Idle, Waiting, Retried, Aborted };

    GatewayOtaSender(OtaBlockSource& source, OtaTransport& transport);
    GatewayOtaSender(const GatewayOtaSender&) = delete;
    GatewayOtaSender& operator=(const GatewayOtaSender&) = delete;

    // Начинает сессию и шлёт OtaBegin; false, если сессия уже активна.
    bool begin(uint8_t nodeId, const uint8_t mac[6], uint32_t size,
               const uint8_t sha256[32], uint32_t nowMs);

    // Обработка OtaAck от узла.
    AckResult onAck(const Frame& frame, const uint8_t mac[6], uint32_t nowMs);

    // Таймаут/ретраи (500 мс, до 5 ретраев, затем Aborted).
    PollResult poll(uint32_t nowMs);

    // Принудительный сброс (файл/лог закрывает вызывающий код).
    void abort();

    bool active() const { return active_; }
    bool waitAck() const { return waitAck_; }
    uint8_t nodeId() const { return nodeId_; }
    const uint8_t* mac() const { return mac_; }
    uint32_t size() const { return size_; }
    uint32_t sent() const { return sent_; }
    uint16_t seq() const { return seq_; }
    const Frame& frame() const { return frame_; }
    uint8_t retries() const { return retries_; }
    uint8_t lastAckStatus() const { return lastAckStatus_; }

    // Если после последнего ACK пересечён порог 128 КиБ — вернуть sent для лога.
    uint32_t takeProgress();

private:
    void sendFrame(const Frame& frame, uint32_t nowMs);
    void sendNext(uint32_t nowMs);

    OtaBlockSource& source_;
    OtaTransport& transport_;
    bool active_ = false;
    bool waitAck_ = false;
    uint8_t nodeId_ = 0;
    uint8_t mac_[6] = {};
    Frame frame_{};
    uint16_t seq_ = 0;
    uint32_t size_ = 0;
    uint32_t sent_ = 0;
    uint32_t lastMs_ = 0;
    uint32_t logAt_ = 131072;
    uint32_t pendingProgress_ = 0;
    uint8_t retries_ = 0;
    uint8_t lastAckStatus_ = 0;
};

}  // namespace ledhub
