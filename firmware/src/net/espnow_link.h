// ESP-NOW транспорт: отправка кадров, приём, ack/retry.
#pragma once

#include <cstddef>
#include <cstdint>

#include "proto/frame.h"

namespace ledhub {

class EspNowLink {
public:
    using FrameHandler = void (*)(const Frame& frame, const uint8_t mac[6], int8_t rssi);

    bool begin(uint8_t channel, const char* keyHex = nullptr);
    void stop();

    // Отправка. wantAck = ждать прикладной Ack (для команд).
    bool send(const uint8_t mac[6], const Frame& frame, bool wantAck);

    // Короткая широковещательная рассылка (HELLO).
    bool broadcast(const Frame& frame);

    void setHandler(FrameHandler handler);

    // Вызывать из loop(): ретраи и таймауты.
    void loop();

    // Вход из C-колбэка приёма.
    void handleIncoming(const Frame& frame, const uint8_t mac[6], int8_t rssi);

    bool ready() const;

private:
    FrameHandler handler_ = nullptr;
    bool ready_ = false;
    bool hasKey_ = false;
    uint8_t key_[16] = {};
};

}  // namespace ledhub
