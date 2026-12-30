// Таблица узлов и автопоиск (HELLO / HELLO_ACK).
#pragma once

#include <cstddef>
#include <cstdint>

#include "config.h"
#include "proto/frame.h"

namespace ledhub {

class EspNowLink;

struct NodeInfo {
    uint8_t id = 0;
    uint8_t mac[6] = {};
    uint32_t lastSeenMs = 0;
    int8_t rssi = 0;
    char fw[16] = {};
    uint8_t stripCount = 0;
    bool online = false;
    bool used = false;

    // Кэш последнего Status (заполняет только мастер).
    StatusPayload status{};
    bool hasStatus = false;
    uint32_t lastStatusMs = 0;
    uint32_t uptimeSec = 0;
    uint16_t lastStatusSeq = 0;
};

class NodeRegistry {
public:
    // isMaster: true — шлём HELLO и ведём таблицу; false — отвечаем HelloAck.
    void begin(EspNowLink* link, bool isMaster, uint8_t selfId, const char* fw);

    // Обработка входящего кадра. Возвращает true, если кадр был служебным
    // (Hello/HelloAck/Status) и его не нужно отдавать дальше.
    bool handle(const Frame& frame, const uint8_t mac[6], int8_t rssi, uint32_t nowMs);

    // Вызывать из loop(): broadcast HELLO и отметка offline.
    void loop(uint32_t nowMs);

    void setSelfId(uint8_t id);
    bool isMaster() const { return isMaster_; }
    uint8_t selfId() const { return selfId_; }
    static constexpr size_t capacity() { return ESPNOW_MAX_NODES; }

    NodeInfo* byId(uint8_t id);
    NodeInfo* byMac(const uint8_t mac[6]);
    const NodeInfo* byId(uint8_t id) const;
    const NodeInfo* byMac(const uint8_t mac[6]) const;
    NodeInfo* upsert(const uint8_t mac[6], uint32_t nowMs);
    // Статическая запись известного узла (MAC из NVS), изначально offline.
    NodeInfo* addKnown(uint8_t id, const uint8_t mac[6]);
    size_t onlineCount() const;
    size_t count() const;
    const NodeInfo& at(size_t index) const;

    // Итератор только по занятым слотам.
    class iterator {
    public:
        iterator(const NodeInfo* nodes, size_t pos) : nodes_(nodes), pos_(pos) { skip(); }
        const NodeInfo& operator*() const { return nodes_[pos_]; }
        const NodeInfo* operator->() const { return &nodes_[pos_]; }
        iterator& operator++() {
            ++pos_;
            skip();
            return *this;
        }
        bool operator!=(const iterator& other) const { return pos_ != other.pos_; }

    private:
        void skip() {
            while (pos_ < ESPNOW_MAX_NODES && !nodes_[pos_].used) {
                ++pos_;
            }
        }
        const NodeInfo* nodes_;
        size_t pos_;
    };

    iterator begin() const { return iterator(nodes_, 0); }
    iterator end() const { return iterator(nodes_, ESPNOW_MAX_NODES); }

private:
    EspNowLink* link_ = nullptr;
    bool isMaster_ = false;
    uint8_t selfId_ = 0;
    char fw_[16] = {};
    uint32_t lastHelloMs_ = 0;
    uint16_t seq_ = 0;
    NodeInfo nodes_[ESPNOW_MAX_NODES] = {};
};

}  // namespace ledhub
