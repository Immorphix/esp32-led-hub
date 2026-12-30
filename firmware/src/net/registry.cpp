// Таблица узлов и автопоиск: мастер шлёт HELLO, узлы отвечают HELLO_ACK.
#include "net/registry.h"

#include <cstring>

#include "net/espnow_link.h"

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

const NodeInfo* NodeRegistry::byId(uint8_t id) const {
    for (const auto& node : nodes_) {
        if (node.used && node.id == id) {
            return &node;
        }
    }
    return nullptr;
}

const NodeInfo* NodeRegistry::byMac(const uint8_t mac[6]) const {
    if (mac == nullptr) {
        return nullptr;
    }
    for (const auto& node : nodes_) {
        if (node.used && std::memcmp(node.mac, mac, 6) == 0) {
            return &node;
        }
    }
    return nullptr;
}

void NodeRegistry::setSelfId(uint8_t id) {
    selfId_ = id;
}

NodeInfo* NodeRegistry::upsert(const uint8_t mac[6], uint32_t nowMs) {
    if (NodeInfo* existing = byMac(mac)) {
        return existing;
    }
    for (auto& node : nodes_) {
        if (node.used) {
            continue;
        }
        // Свободный id: первый не занятый, начиная с 1.
        uint8_t assigned = 0;
        for (uint8_t candidate = 1; candidate <= ESPNOW_MAX_NODES; ++candidate) {
            if (byId(candidate) == nullptr) {
                assigned = candidate;
                break;
            }
        }
        if (assigned == 0) {
            return nullptr;  // таблица заполнена, слот не занимаем
        }
        node.used = true;
        node.id = assigned;
        std::memcpy(node.mac, mac, 6);
        node.online = true;
        node.lastSeenMs = nowMs;
        return &node;
    }
    return nullptr;
}

NodeInfo* NodeRegistry::addKnown(uint8_t id, const uint8_t mac[6]) {
    if (id < 1 || id > ESPNOW_MAX_NODES || mac == nullptr) {
        return nullptr;
    }
    if (NodeInfo* existing = byMac(mac)) {
        return existing;
    }
    if (byId(id) != nullptr) {
        return nullptr;
    }
    for (auto& node : nodes_) {
        if (node.used) {
            continue;
        }
        node = NodeInfo{};
        node.used = true;
        node.id = id;
        std::memcpy(node.mac, mac, 6);
        node.online = false;
        return &node;
    }
    return nullptr;
}

bool NodeRegistry::handle(const Frame& frame, const uint8_t mac[6], int8_t rssi,
                          uint32_t nowMs) {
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
            NodeInfo* node = upsert(mac, nowMs);
            if (node == nullptr) {
                return true;
            }
            if (frame.node >= 1 && frame.node <= ESPNOW_MAX_NODES) {
                NodeInfo* same = byId(frame.node);
                if (same == nullptr || same == node) {
                    node->id = frame.node;
                }
            }
            node->lastSeenMs = nowMs;
            node->online = true;
            node->rssi = rssi;
            node->stripCount = frame.len > 0 ? frame.payload[0] : 0;
            std::memset(node->fw, 0, sizeof(node->fw));
            size_t writtenFw = 0;
            for (size_t i = 1; i < frame.len && writtenFw < sizeof(node->fw) - 1; ++i) {
                const char ch = static_cast<char>(frame.payload[i]);
                if (ch >= 32 && ch <= 126 && ch != '"' && ch != '\\') {
                    node->fw[writtenFw++] = ch;
                }
            }
            node->fw[writtenFw] = '\0';
            return true;
        }
        case MsgType::Status: {
            if (!isMaster_) {
                return true;  // Status адресован мастеру
            }
            NodeInfo* node = byMac(mac);
            if (node == nullptr) {
                return true;  // статус только от уже известного узла (после HelloAck)
            }
            // id из кадра, но не перетираем уже занятый чужим узлом id.
            if (frame.node >= 1 && frame.node <= ESPNOW_MAX_NODES) {
                NodeInfo* same = byId(frame.node);
                if (same == nullptr || same == node) {
                    node->id = frame.node;
                }
            }
            node->lastSeenMs = nowMs;
            node->online = true;
            node->rssi = rssi;

            // Дедуп/порядок с учётом переполнения 16-битного seq.
            const int16_t delta = static_cast<int16_t>(frame.seq - node->lastStatusSeq);
            if (node->hasStatus && delta <= 0 && frame.seq != 1) {
                return true;
            }
            node->hasStatus = true;
            node->lastStatusSeq = frame.seq;
            node->lastStatusMs = nowMs;

            std::memset(static_cast<void*>(&node->status), 0, sizeof(node->status));
            const size_t stripBytes =
                frame.len < STATUS_STRIPS_SIZE ? frame.len : STATUS_STRIPS_SIZE;
            std::memcpy(&node->status, frame.payload, stripBytes);
            node->uptimeSec = 0;
            if (frame.len >= STATUS_STRIPS_SIZE + sizeof(uint32_t)) {
                std::memcpy(&node->uptimeSec, frame.payload + STATUS_STRIPS_SIZE,
                            sizeof(uint32_t));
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
            // После ребута узел начнёт seq с 1: старый seq не должен блокировать.
            node.hasStatus = false;
            node.lastStatusSeq = 0;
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
