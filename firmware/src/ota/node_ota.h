// Чистая логика OTA-приёмника узла (без Arduino/ESP-IDF/PSA).
#pragma once

#include <cstddef>
#include <cstdint>

#include "proto/frame.h"

namespace ledhub {

// Аппаратный/крипто-бэкенд приёма OTA (в прошивке — esp_ota_* + PSA SHA-256).
class NodeOtaBackend {
public:
    virtual ~NodeOtaBackend() = default;
    // Подготовка приёма: 0=ok; 3=нет раздела; 4=begin failed; 5=hash init failed.
    virtual uint8_t begin(uint32_t size) = 0;
    // Запись блока + обновление хеша: true=ok.
    virtual bool write(const uint8_t* data, size_t len) = 0;
    // Финализация: сверить SHA-256 с expectedHash, завершить OTA и выбрать раздел.
    // 0=ok; 5=esp_ota_end/set_boot failed; 6=size/hash mismatch.
    virtual uint8_t finish(const uint8_t expectedHash[32]) = 0;
    // Прервать приём и очистить состояние (идемпотентно).
    virtual void abort() = 0;
};

class NodeOtaReceiver {
public:
    struct EndResult {
        uint8_t status = 0;
        bool accepted = false;  // именно этот OtaEnd принял образ (для лога)
    };

    explicit NodeOtaReceiver(NodeOtaBackend& backend);

    // Возвращают статус для OtaAck (0=ok,1=not active,2=bad,3..6=ошибки).
    uint8_t handleBegin(const Frame& frame, uint32_t nowMs);
    uint8_t handleData(const Frame& frame);
    EndResult handleEnd(const Frame& frame, uint32_t nowMs);

    // true ровно один раз, когда наступило время перезагрузки (через 1500 мс).
    bool takeReboot(uint32_t nowMs);

    // Принудительно прервать приём и очистить состояние.
    void abort();

    bool active() const { return active_; }
    bool rebootPending() const { return rebootAtMs_ != 0; }
    bool endAcked() const { return endAcked_; }
    uint16_t endSeq() const { return endSeq_; }
    uint32_t written() const { return written_; }
    uint32_t expectedSize() const { return expectedSize_; }
    uint16_t nextSeq() const { return nextSeq_; }

private:
    void reset();

    NodeOtaBackend& backend_;
    bool active_ = false;
    uint16_t nextSeq_ = 0;
    uint32_t written_ = 0;
    uint32_t expectedSize_ = 0;
    bool endAcked_ = false;
    uint16_t endSeq_ = 0;
    uint32_t rebootAtMs_ = 0;
    uint8_t expectedHash_[32] = {};
};

}  // namespace ledhub
