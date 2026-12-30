#include "web/web_query.h"

#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <cstring>

namespace ledhub {
namespace {

constexpr size_t kValueBufSize = 64;

bool hex_digit(char c, int* out) {
    if (c >= '0' && c <= '9') {
        *out = c - '0';
        return true;
    }
    if (c >= 'a' && c <= 'f') {
        *out = 10 + (c - 'a');
        return true;
    }
    if (c >= 'A' && c <= 'F') {
        *out = 10 + (c - 'A');
        return true;
    }
    return false;
}

// URL-decode src[0..src_len) into dst (NUL-terminated).
// Returns false if decoded value does not fit into dst.
bool url_decode(const char* src, size_t src_len, char* dst, size_t dst_size) {
    if (dst == nullptr || dst_size == 0) {
        return false;
    }
    size_t di = 0;
    for (size_t i = 0; i < src_len; ++i) {
        char c = src[i];
        if (c == '+') {
            c = ' ';
        } else if (c == '%' && (i + 2) < src_len) {
            int hi = 0;
            int lo = 0;
            if (hex_digit(src[i + 1], &hi) && hex_digit(src[i + 2], &lo)) {
                c = static_cast<char>((hi << 4) | lo);
                i += 2;
            }
            // Invalid percent sequence: keep '%' as-is (defensive).
        }
        if (c == '\0') {
            // Embedded NUL would truncate C-string semantics; reject.
            dst[0] = '\0';
            return false;
        }
        if (di + 1 >= dst_size) {
            dst[0] = '\0';
            return false;
        }
        dst[di++] = c;
    }
    dst[di] = '\0';
    return true;
}

enum class QueryGetResult {
    Ok,
    NotFound,
    TooLong,
};

// Extracts and URL-decodes the value for `key` from a raw query string.
// Semantics mirror httpd_query_key_value: returns NotFound when key is absent,
// TooLong when decoded value does not fit into buf, Ok on success.
QueryGetResult query_get_value(const char* query, const char* key, char* buf, size_t buf_size) {
    if (query == nullptr || key == nullptr || buf == nullptr || buf_size == 0) {
        return QueryGetResult::NotFound;
    }
    const size_t key_len = std::strlen(key);
    if (key_len == 0) {
        return QueryGetResult::NotFound;
    }

    const char* p = query;
    while (*p != '\0') {
        // Skip leading '&'
        while (*p == '&') {
            ++p;
        }
        if (*p == '\0') {
            break;
        }

        // Find end of this segment.
        const char* seg = p;
        const char* amp = std::strchr(seg, '&');
        const char* end = (amp != nullptr) ? amp : (seg + std::strlen(seg));

        // Find '=' within segment.
        const char* eq = nullptr;
        for (const char* s = seg; s < end; ++s) {
            if (*s == '=') {
                eq = s;
                break;
            }
        }

        const char* name_end = (eq != nullptr) ? eq : end;
        const size_t name_len = static_cast<size_t>(name_end - seg);
        if (name_len == key_len && std::memcmp(seg, key, key_len) == 0) {
            // Key matches.
            if (eq == nullptr) {
                // Key present with no '=' => treat as empty value.
                if (buf_size < 1) {
                    return QueryGetResult::TooLong;
                }
                buf[0] = '\0';
                return QueryGetResult::Ok;
            }
            const char* val = eq + 1;
            const size_t val_len = static_cast<size_t>(end - val);
            if (!url_decode(val, val_len, buf, buf_size)) {
                return QueryGetResult::TooLong;
            }
            return QueryGetResult::Ok;
        }

        p = (*end == '&') ? (end + 1) : end;
    }

    return QueryGetResult::NotFound;
}

WebQueryResult make_error(const char* error) {
    WebQueryResult result;
    result.ok = false;
    result.error = error;
    return result;
}

}  // namespace

bool parse_long(const char* text, long* out) {
    if (text == nullptr || out == nullptr) {
        return false;
    }
    char* end = nullptr;
    errno = 0;
    const long value = std::strtol(text, &end, 10);
    if (end == text || *end != '\0' || errno == ERANGE) {
        return false;
    }
    *out = value;
    return true;
}

WebQueryResult parse_cmd_query(const char* query) {
    char value[kValueBufSize];

    WebQueryResult result;
    result.ok = false;
    result.error = nullptr;
    result.command = WebCommand{};

    // node
    uint8_t nodeId = 0;
    const QueryGetResult node_res = query_get_value(query, "node", value, sizeof(value));
    if (node_res != QueryGetResult::Ok) {
        return make_error("node required");
    }
    if (std::strcmp(value, "all") != 0) {
        long id = 0;
        if (!parse_long(value, &id) || id < 1 || id > ESPNOW_MAX_NODES) {
            return make_error("node 1..8|all");
        }
        nodeId = static_cast<uint8_t>(id);
    }

    // strip (optional)
    uint8_t strip = 0;
    const QueryGetResult strip_res = query_get_value(query, "strip", value, sizeof(value));
    if (strip_res == QueryGetResult::Ok) {
        long parsed = 0;
        if (!parse_long(value, &parsed) || parsed < 0 || parsed > STRIP_COUNT) {
            static char err[24];
            std::snprintf(err, sizeof(err), "strip 0..%d", STRIP_COUNT);
            return make_error(err);
        }
        strip = static_cast<uint8_t>(parsed);
    } else if (strip_res == QueryGetResult::TooLong) {
        static char err[24];
        std::snprintf(err, sizeof(err), "strip 0..%d", STRIP_COUNT);
        return make_error(err);
    }
    // NotFound => default 0

    // action
    const QueryGetResult action_res = query_get_value(query, "action", value, sizeof(value));
    if (action_res != QueryGetResult::Ok) {
        return make_error("action required");
    }

    CommandPayload cmd;
    cmd.strip = strip;
    if (std::strcmp(value, "on") == 0) {
        cmd.kind = CmdKind::Power;
        cmd.arg = 1;
    } else if (std::strcmp(value, "off") == 0) {
        cmd.kind = CmdKind::Power;
        cmd.arg = 0;
    } else if (std::strcmp(value, "bri") == 0) {
        const QueryGetResult val_res = query_get_value(query, "value", value, sizeof(value));
        if (val_res == QueryGetResult::NotFound) {
            return make_error("value required");
        }
        if (val_res == QueryGetResult::TooLong) {
            return make_error("value 0..100");
        }
        long level = 0;
        if (!parse_long(value, &level)) {
            return make_error("value 0..100");
        }
        if (level < 0) level = 0;
        if (level > 100) level = 100;
        cmd.kind = CmdKind::Bright;
        cmd.a = static_cast<uint8_t>(level);
    } else if (std::strcmp(value, "rgb") == 0) {
        cmd.kind = CmdKind::Rgb;
        int channels[3] = {0, 0, 0};
        const char* keys[3] = {"r", "g", "b"};
        for (int i = 0; i < 3; ++i) {
            const QueryGetResult ch_res = query_get_value(query, keys[i], value, sizeof(value));
            if (ch_res == QueryGetResult::Ok) {
                long channel = 0;
                if (!parse_long(value, &channel)) {
                    return make_error("r/g/b 0..255");
                }
                if (channel < 0) channel = 0;
                if (channel > 255) channel = 255;
                channels[i] = static_cast<int>(channel);
            } else if (ch_res == QueryGetResult::TooLong) {
                return make_error("r/g/b 0..255");
            }
            // NotFound => keep default 0
        }
        cmd.a = static_cast<uint8_t>(channels[0]);
        cmd.b = static_cast<uint8_t>(channels[1]);
        cmd.c = static_cast<uint8_t>(channels[2]);
    } else {
        return make_error("action on|off|bri|rgb");
    }

    result.ok = true;
    result.error = nullptr;
    result.command.nodeId = nodeId;
    result.command.cmd = cmd;
    return result;
}

}  // namespace ledhub
