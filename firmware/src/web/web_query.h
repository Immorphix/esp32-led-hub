#pragma once

#include <cstddef>
#include <cstdint>

#include "config.h"
#include "proto/frame.h"

namespace ledhub {

struct WebCommand {
    uint8_t nodeId = 0;  // 0 = все online-узлы
    CommandPayload cmd{};
};

struct WebQueryResult {
    bool ok = false;
    const char* error = nullptr;  // nullptr при ok; иначе точная строка ошибки как в старом cmdGet
    WebCommand command{};
};

bool parse_long(const char* text, long* out);
WebQueryResult parse_cmd_query(const char* query);

}  // namespace ledhub
