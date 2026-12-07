// Таблица узлов и автопоиск: мастер шлёт HELLO, узлы отвечают HELLO_ACK.
#include "net/registry.h"

#include <Arduino.h>

#include <cstring>

namespace ledhub {

void NodeRegistry::begin(EspNowLink* link, bool isMaster, uint8_t selfId, const char* fw) {
    link_ = link;
    isMaster_ = isMaster;
    selfId_ = selfId;
    std::memset(fw_, 0, sizeof(fw_));
    if (fw != nullptr) {
        std::strncpy(fw_, fw, sizeof(fw_) - 1);
    }
}

NodeInfo* NodeRegistry::byId(uint8_t id) {
    for (auto& node : nodes_) {
        if (node.used && node.id == id) {
            return &node;
        }
    }
    return nullptr;
}

NodeInfo* NodeRegistry::byMac(const uint8_t mac[6]) {
    if (mac == nullptr) {
        return nullptr;
    }
    for (auto& node : nodes_) {
        if (node.used && std::memcmp(node.mac, mac, 6) == 0) {
            return &node;
        }
    }
    return nullptr;
}

NodeInfo* NodeRegistry::upsert(const uint8_t mac[6]) {
    if (NodeInfo* existing = byMac(mac)) {
        return existing;
    }
    for (auto& node : nodes_) {
        if (node.used) {
            continue;
        }
        node.used = true;
        std::memcpy(node.mac, mac, 6);
        // Свободный id: первый не занятый, начиная с 1.
        for (uint8_t candidate = 1; candidate <= ESPNOW_MAX_NODES; ++candidate) {
            if (byId(candidate) == nullptr) {
                node.id = candidate;
                break;
            }
        }
        node.online = true;
        node.lastSeenMs = millis();
        return &node;
    }
    return nullptr;
}

bool NodeRegistry::handle(const Frame& frame, const uint8_t mac[6], int8_t rssi) {
    if (link_ == nullptr) {
        return false;
    }
    switch (frame.type) {
        case MsgType::Hello: {
            if (isMaster_) {
                return true;
            }
            // Узел отвечает мастеру: число лент + версия прошивки.
            Frame reply;
            reply.type = MsgType::HelloAck;
            reply.node = selfId_;
            reply.seq = frame.seq;
            reply.len = 1 + static_cast<uint8_t>(std::strlen(fw_));
            reply.payload[0] = static_cast<uint8_t>(STRIP_COUNT);
            std::memcpy(reply.payload + 1, fw_, std::strlen(fw_));
            link_->send(mac, reply, false);
            return true;
        }
        case MsgType::HelloAck: {
            if (!isMaster_) {
                return true;
            }
            NodeInfo* node = upsert(mac);
            if (node == nullptr) {
                return true;
            }
            if (frame.node != 0) {
                node->id = frame.node;
            }
            node->lastSeenMs = millis();
            node->online = true;
            node->rssi = rssi;
            node->stripCount = frame.len > 0 ? frame.payload[0] : 0;
            std::memset(node->fw, 0, sizeof(node->fw));
            if (frame.len > 1) {
                const size_t chars = frame.len - 1;
                std::memcpy(node->fw, frame.payload + 1, chars < sizeof(node->fw) - 1 ? chars : sizeof(node->fw) - 1);
            }
            return true;
        }
        case MsgType::Status: {
            NodeInfo* node = upsert(mac);
            if (node != nullptr) {
                node->lastSeenMs = millis();
                node->online = true;
                node->rssi = rssi;
            }
            return true;
        }
        default:
            return false;
    }
}

void NodeRegistry::loop(uint32_t nowMs) {
    if (!isMaster_ || link_ == nullptr) {
        return;
    }
    if (nowMs - lastHelloMs_ >= HEARTBEAT_INTERVAL_MS) {
        lastHelloMs_ = nowMs;
        Frame hello;
        hello.type = MsgType::Hello;
        hello.node = 0;
        hello.seq = ++seq_;
        hello.len = 1;
        hello.payload[0] = PROTO_VERSION;
        link_->broadcast(hello);
    }
    for (auto& node : nodes_) {
        if (node.used && node.online && nowMs - node.lastSeenMs > NODE_TIMEOUT_MS) {
            node.online = false;
        }
    }
}

size_t NodeRegistry::onlineCount() const {
    size_t count = 0;
    for (const auto& node : nodes_) {
        if (node.used && node.online) {
            ++count;
        }
    }
    return count;
}

size_t NodeRegistry::count() const {
    size_t count = 0;
    for (const auto& node : nodes_) {
        if (node.used) {
            ++count;
        }
    }
    return count;
}

const NodeInfo& NodeRegistry::at(size_t index) const {
    static const NodeInfo empty;
    return index < ESPNOW_MAX_NODES ? nodes_[index] : empty;
}

}  // namespace ledhub
