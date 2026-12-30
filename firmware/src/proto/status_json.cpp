// Агрегированный JSON статуса шлюза (nodes[] + совместимый strips[]).
#include "proto/status_json.h"

#include <cstdio>

#include "config.h"
#include "net/registry.h"
#include "proto/frame.h"

namespace ledhub {
namespace {

// Сколько байт реально записано после snprintf (с учётом обрезки).
size_t written_len(int n, size_t cap) {
    if (n <= 0) return 0;
    const size_t len = static_cast<size_t>(n);
    return (len < cap) ? len : cap - 1;
}

}  // namespace

void format_gateway_status_json(char* out, size_t cap, const NodeRegistry& registry,
                                uint32_t baud, uint32_t nowMs, uint32_t heap,
                                const char* mode, const char* staIp) {
    if (out == nullptr || cap == 0) return;
    const char* modeStr = (mode != nullptr) ? mode : "ALT";

    int n = std::snprintf(out, cap,
                          "{\"type\":\"status\",\"role\":\"gateway\",\"fw\":\"%s\","
                          "\"mode\":\"%s\",\"baud\":%lu,\"uptime\":%lu,\"heap\":%lu,"
                          "\"sta_ip\":\"%s\",\"nodes\":[",
                          FW_VERSION, modeStr,
                          static_cast<unsigned long>(baud),
                          static_cast<unsigned long>(nowMs / 1000u),
                          static_cast<unsigned long>(heap),
                          (staIp != nullptr) ? staIp : "");
    size_t used = written_len(n, cap);

    bool firstNode = true;
    for (const NodeInfo& node : registry) {
        const uint32_t age = node.hasStatus ? (nowMs - node.lastStatusMs) : 0;
        n = std::snprintf(out + used, cap - used,
                          "%s{\"id\":%u,\"mac\":\"%02X:%02X:%02X:%02X:%02X:%02X\","
                          "\"rssi\":%d,\"fw\":\"%s\",\"online\":%s,\"uptime\":%lu,"
                          "\"hasStatus\":%s,\"lastStatusAge\":%lu,\"strips\":[",
                          firstNode ? "" : ",", node.id,
                          node.mac[0], node.mac[1], node.mac[2], node.mac[3], node.mac[4],
                          node.mac[5], node.rssi, node.fw,
                          node.online ? "true" : "false",
                          static_cast<unsigned long>(node.uptimeSec),
                          node.hasStatus ? "true" : "false",
                          static_cast<unsigned long>(age));
        used += written_len(n, cap - used);

        for (int i = 0; i < STRIP_COUNT; ++i) {
            WireStrip strip{};
            if (node.hasStatus) {
                strip = node.status.strips[i];
            } else {
                strip.power = 0;
                strip.bright = 0;
                strip.r = 0;
                strip.g = 0;
                strip.b = 0;
            }
            n = std::snprintf(out + used, cap - used,
                              "%s{\"id\":%d,\"power\":%s,\"ble\":%s,"
                              "\"bleMac\":\"%02X:%02X:%02X:%02X:%02X:%02X\","
                              "\"bright\":%u,\"r\":%u,\"g\":%u,\"b\":%u}",
                              (i == 0) ? "" : ",", i + 1,
                              strip.power ? "true" : "false",
                              strip.ble ? "true" : "false",
                              strip.mac[0], strip.mac[1], strip.mac[2],
                              strip.mac[3], strip.mac[4], strip.mac[5],
                              static_cast<unsigned>(strip.bright),
                              static_cast<unsigned>(strip.r),
                              static_cast<unsigned>(strip.g),
                              static_cast<unsigned>(strip.b));
            used += written_len(n, cap - used);
        }
        n = std::snprintf(out + used, cap - used, "]}");
        used += written_len(n, cap - used);
        firstNode = false;
    }

    // Совместимость со старым парсером: strips[0..1] = узлы 1 и 2.
    n = std::snprintf(out + used, cap - used, "],\"strips\":[");
    used += written_len(n, cap - used);
    for (int i = 0; i < STRIP_COUNT; ++i) {
        const NodeInfo* node = registry.byId(static_cast<uint8_t>(i + 1));
        WireStrip strip{};
        if (node != nullptr && node->hasStatus) {
            strip = node->status.strips[0];
        } else {
            strip.power = 0;
            strip.bright = 0;
            strip.r = 0;
            strip.g = 0;
            strip.b = 0;
        }
        n = std::snprintf(out + used, cap - used,
                          "%s{\"id\":%d,\"mac\":\"%02X:%02X:%02X:%02X:%02X:%02X\","
                          "\"online\":%s,\"rssi\":%d,\"power\":%s,\"ble\":%s,"
                          "\"bleMac\":\"%02X:%02X:%02X:%02X:%02X:%02X\","
                          "\"r\":%u,\"g\":%u,\"b\":%u,\"bright\":%u}",
                          (i == 0) ? "" : ",", i + 1,
                          node != nullptr ? node->mac[0] : 0,
                          node != nullptr ? node->mac[1] : 0,
                          node != nullptr ? node->mac[2] : 0,
                          node != nullptr ? node->mac[3] : 0,
                          node != nullptr ? node->mac[4] : 0,
                          node != nullptr ? node->mac[5] : 0,
                          (node != nullptr && node->online) ? "true" : "false",
                          node != nullptr ? node->rssi : 0,
                          strip.power ? "true" : "false",
                          strip.ble ? "true" : "false",
                          strip.mac[0], strip.mac[1], strip.mac[2],
                          strip.mac[3], strip.mac[4], strip.mac[5],
                          static_cast<unsigned>(strip.r),
                          static_cast<unsigned>(strip.g),
                          static_cast<unsigned>(strip.b),
                          static_cast<unsigned>(strip.bright));
        used += written_len(n, cap - used);
    }
    std::snprintf(out + used, cap - used, "]}");
}

}  // namespace ledhub
