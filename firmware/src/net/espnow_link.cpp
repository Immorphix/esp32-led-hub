// ESP-NOW транспорт: отправка, приём, прикладные ack и ретраи.
#include "net/espnow_link.h"

#include <Arduino.h>
#include <WiFi.h>
#include <esp_now.h>

#include <cstring>

#include "config.h"

namespace ledhub {
namespace {

const uint8_t BROADCAST_MAC[6] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};

int hexDigit(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

bool parseKey16(const char* hex, uint8_t out[16]) {
    if (hex == nullptr) {
        return false;
    }
    for (int i = 0; i < 16; ++i) {
        const int hi = hexDigit(hex[i * 2]);
        const int lo = hexDigit(hex[i * 2 + 1]);
        if (hi < 0 || lo < 0) {
            return false;
        }
        out[i] = static_cast<uint8_t>((hi << 4) | lo);
    }
    // Ровно 32 символа: следующий должен быть терминатором строки.
    if (hex[32] != '\0') {
        return false;
    }
    return true;
}

struct Pending {
    bool used = false;
    uint8_t mac[6] = {};
    uint8_t data[FRAME_MAX_SIZE] = {};
    size_t len = 0;
    uint8_t tries = 0;
    uint32_t nextTryMs = 0;
    uint16_t seq = 0;
};

EspNowLink* g_link = nullptr;
Pending g_pending[8];

void onSent(const wifi_tx_info_t* /*info*/, esp_now_send_status_t /*status*/) {
    // Неудачу отлавливаем таймером ретраев: так проще и надёжнее при всплесках.
}

void onRecv(const esp_now_recv_info_t* info, const uint8_t* data, int len) {
    if (g_link == nullptr || info == nullptr || data == nullptr || len <= 0) {
        return;
    }
    if (std::memcmp(info->src_addr, BROADCAST_MAC, 6) == 0) {
        return;
    }
    Frame frame;
    if (!decode_frame(data, static_cast<size_t>(len), frame)) {
        return;
    }
    g_link->handleIncoming(frame, info->src_addr, static_cast<const int8_t>(info->rx_ctrl ? info->rx_ctrl->rssi : 0));
}

}  // namespace

bool EspNowLink::begin(uint8_t channel, const char* keyHex) {
    g_link = this;
    hasKey_ = false;
    std::memset(key_, 0, sizeof(key_));
    if (esp_now_init() != ESP_OK) {
        return false;
    }
    bool hasKey = false;
    if (keyHex != nullptr && parseKey16(keyHex, key_)) {
        const esp_err_t err = esp_now_set_pmk(key_);
        if (err == ESP_OK) {
            hasKey = true;
        } else {
            std::memset(key_, 0, sizeof(key_));
            Serial.printf("[ESPNOW] pmk set failed: %s; encryption disabled\n",
                          esp_err_to_name(err));
        }
    }
    hasKey_ = hasKey;
    if (!hasKey_) {
        Serial.println("[ESPNOW] WARNING: encryption disabled (no valid key)");
    }
    esp_now_register_send_cb(onSent);
    esp_now_register_recv_cb(onRecv);
    ready_ = true;
    (void)channel;
    return true;
}

void EspNowLink::stop() {
    if (ready_) {
        esp_now_unregister_recv_cb();
        esp_now_unregister_send_cb();
        esp_now_deinit();
        ready_ = false;
    }
    if (g_link == this) {
        g_link = nullptr;
    }
}

bool EspNowLink::send(const uint8_t mac[6], const Frame& frame, bool wantAck) {
    if (!ready_ || mac == nullptr) {
        return false;
    }
    if (!esp_now_is_peer_exist(mac)) {
        esp_now_peer_info_t peer = {};
        std::memcpy(peer.peer_addr, mac, 6);
        peer.channel = 0;
#if defined(ROLE_GATEWAY) || defined(ROLE_ALLINONE)
        peer.ifidx = WIFI_IF_AP;
#else
        peer.ifidx = WIFI_IF_STA;
#endif
        const bool isBroadcast = (std::memcmp(mac, BROADCAST_MAC, 6) == 0);
        const bool encrypt = hasKey_ && !isBroadcast;
        peer.encrypt = encrypt;
        if (encrypt) {
            std::memcpy(peer.lmk, key_, 16);
        }
        if (esp_now_add_peer(&peer) != ESP_OK) {
            return false;
        }
    }

    uint8_t buffer[FRAME_MAX_SIZE];
    const size_t len = encode_frame(frame, buffer, sizeof(buffer));
    if (len == 0) {
        return false;
    }

    Pending* slot = nullptr;
    if (wantAck) {
        for (auto& p : g_pending) {
            if (!p.used) {
                slot = &p;
                break;
            }
        }
        if (slot == nullptr) {
            return false;  // Все слоты заняты: не отправляем без ACK/ретраев.
        }
        slot->used = true;
        std::memcpy(slot->mac, mac, 6);
        std::memcpy(slot->data, buffer, len);
        slot->len = len;
        slot->tries = 1;
        slot->nextTryMs = millis() + 60;
        slot->seq = frame.seq;
    }

    const esp_err_t err = esp_now_send(mac, buffer, len);
    if (err != ESP_OK) {
        if (slot != nullptr) {
            slot->used = false;
        }
        return false;
    }
    return true;
}

bool EspNowLink::broadcast(const Frame& frame) {
    return send(BROADCAST_MAC, frame, false);
}

void EspNowLink::setHandler(FrameHandler handler) {
    handler_ = handler;
}

void EspNowLink::handleIncoming(const Frame& frame, const uint8_t mac[6], int8_t rssi) {
    if (frame.type == MsgType::Ack) {
        for (auto& slot : g_pending) {
            if (slot.used && slot.seq == frame.seq && std::memcmp(slot.mac, mac, 6) == 0) {
                slot.used = false;
                break;
            }
        }
        return;
    }
    if (handler_ != nullptr) {
        handler_(frame, mac, rssi);
    }
}

void EspNowLink::loop() {
    const uint32_t now = millis();
    for (auto& slot : g_pending) {
        if (!slot.used || now < slot.nextTryMs) {
            continue;
        }
        if (slot.tries >= ESPNOW_RETRIES) {
            slot.used = false;
            continue;
        }
        esp_now_send(slot.mac, slot.data, slot.len);
        ++slot.tries;
        slot.nextTryMs = now + 80;
    }
}

bool EspNowLink::ready() const {
    return ready_;
}

}  // namespace ledhub
