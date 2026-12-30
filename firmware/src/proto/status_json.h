// Агрегированный JSON статуса шлюза: nodes[] + совместимый strips[].
#pragma once

#include <cstddef>
#include <cstdint>

namespace ledhub {

class NodeRegistry;

// Агрегированный JSON шлюза: nodes[] + совместимый strips[] для узлов 1/2.
void format_gateway_status_json(char* out, size_t cap, const NodeRegistry& registry,
                                uint32_t baud, uint32_t nowMs, uint32_t heap, const char* mode,
                                const char* staIp = nullptr);

}  // namespace ledhub
