// Текстовый протокол платы: разбор команд и формирование ответов.
//
// Синтаксис повторяет старую прошивку led_hub.ino: одна строка без перевода
// строки, регистр не важен, необязательные префиксы маршрута и полосы.

#include "serial_proto.h"

#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "config.h"

namespace ledhub {
namespace {

constexpr size_t kLineBufSize = 160;

// Нижний регистр только для ASCII: UTF-8-байты не трогаем.
char ascii_lower(char c) {
    if (c >= 'A' && c <= 'Z') return static_cast<char>(c - 'A' + 'a');
    return c;
}

// Пропускает обычные пробелы.
const char* skip_spaces(const char* p) {
    while (*p == ' ') ++p;
    return p;
}

// Начинается ли строка с префикса.
bool starts_with(const char* s, const char* prefix) {
    return std::strncmp(s, prefix, std::strlen(prefix)) == 0;
}

// Полное совпадение строк.
bool equals(const char* s, const char* word) {
    return std::strcmp(s, word) == 0;
}

// Ограничение целого значения диапазоном.
int clamp_int(int value, int lo, int hi) {
    if (value < lo) return lo;
    if (value > hi) return hi;
    return value;
}

// Цвет из трёх каналов с ограничением 0..255.
Rgb make_rgb(int r, int g, int b) {
    Rgb color;
    color.r = static_cast<uint8_t>(clamp_int(r, 0, 255));
    color.g = static_cast<uint8_t>(clamp_int(g, 0, 255));
    color.b = static_cast<uint8_t>(clamp_int(b, 0, 255));
    return color;
}

// Если в начале "<n> " (1..maxn), возвращает n и сдвигает указатель.
int take_number_prefix(const char** p, int maxn) {
    const char* s = *p;
    if (s[0] < '1' || s[0] > '9' || s[1] != ' ') return 0;
    const int n = s[0] - '0';
    if (n > maxn) return 0;
    *p = s + 2;
    return n;
}

// Разбирает "node <id> " (id 1..8) и сдвигает указатель.
bool take_node_prefix(const char** p, int* node) {
    if (!starts_with(*p, "node ")) return false;
    const char* s = *p + 5;
    char* end = nullptr;
    const long id = std::strtol(s, &end, 10);
    if (end == s || *end != ' ' || id < 1 || id > 8) return false;
    *node = static_cast<int>(id);
    *p = skip_spaces(end);
    return true;
}

// Проверка MAC вида xx:xx:xx:xx:xx:xx.
bool valid_mac(const char* s) {
    for (int i = 0; i < 17; ++i) {
        if (i % 3 == 2) {
            if (s[i] != ':') return false;
        } else if (!std::isxdigit(static_cast<unsigned char>(s[i]))) {
            return false;
        }
    }
    return s[17] == '\0';
}

// Приводит MAC к нижнему регистру: AA:BB:... -> aa:bb:...
void normalize_mac(const char* src, char* dst) {
    for (int i = 0; i < 17; ++i) {
        const char c = src[i];
        dst[i] = (c == ':') ? ':' : ascii_lower(c);
    }
    dst[17] = '\0';
}

bool starts_with_ci(const char* s, const char* prefix) {
    while (*prefix != '\0') {
        if (ascii_lower(*s) != ascii_lower(*prefix)) return false;
        ++s;
        ++prefix;
    }
    return true;
}

bool equals_ci(const char* s, const char* word) {
    while (*s != '\0' && *word != '\0') {
        if (ascii_lower(*s) != ascii_lower(*word)) return false;
        ++s;
        ++word;
    }
    return *s == '\0' && *word == '\0';
}

// Копирует значение как есть: регистр и пробелы (в т.ч. хвостовые) значимы.
bool copy_raw_value(const char* src, char* dst, size_t cap) {
    const size_t len = std::strlen(src);
    if (len == 0 || len >= cap) return false;
    std::memcpy(dst, src, len);
    dst[len] = '\0';
    return true;
}

// Копирует значение без хвостовых пробелов (веб-пароль и токен).
bool copy_trimmed_value(const char* src, char* dst, size_t cap) {
    size_t len = std::strlen(src);
    while (len > 0 && (src[len - 1] == ' ' || src[len - 1] == '\t')) {
        --len;
    }
    if (len == 0 || len >= cap) return false;
    std::memcpy(dst, src, len);
    dst[len] = '\0';
    return true;
}

}  // namespace

bool parse_serial_line(const char* line, SerialCommand& out) {
    out = SerialCommand{};
    if (line == nullptr) return false;
    out.raw = line;

    // Копия строки: нужна для приведения регистра и безопасного разбора.
    char buf[kLineBufSize];
    size_t len = 0;
    while (line[len] != '\0' && line[len] != '\r' && line[len] != '\n' &&
           len + 1 < sizeof(buf)) {
        buf[len] = ascii_lower(line[len]);
        ++len;
    }
    while (len > 0 && (buf[len - 1] == ' ' || buf[len - 1] == '\t')) --len;
    buf[len] = '\0';

    const char* p = skip_spaces(buf);
    if (*p == '\0') return false;

    // Wi-Fi: значение сохраняет регистр, поэтому разбираем исходную строку.
    if (starts_with(p, "wifi")) {
        const char* raw = line;
        while (*raw == ' ' || *raw == '\t') ++raw;
        if (!starts_with_ci(raw, "wifi")) return false;
        const char* arg = raw + 4;
        while (*arg == ' ') ++arg;

        if (equals_ci(arg, "off")) {
            out.kind = SerialKind::WifiOff;
            return true;
        }
        if (*arg == '\0') {
            out.kind = SerialKind::WifiStatus;
            return true;
        }
        if (starts_with_ci(arg, "ssid") && (arg[4] == ' ' || arg[4] == '\0')) {
            arg += 4;
            // Ровно один пробел — разделитель; остальные пробелы часть SSID.
            if (*arg == ' ') ++arg;
            if (!copy_raw_value(arg, out.ssid, sizeof(out.ssid))) return false;
            out.kind = SerialKind::WifiSsid;
            return true;
        }
        if (starts_with_ci(arg, "pass") && (arg[4] == ' ' || arg[4] == '\0')) {
            arg += 4;
            // Ровно один пробел — разделитель; остальные пробелы часть пароля.
            if (*arg == ' ') ++arg;
            if (!copy_raw_value(arg, out.pass, sizeof(out.pass))) return false;
            out.kind = SerialKind::WifiPass;
            return true;
        }
        if (equals_ci(arg, "status")) {
            out.kind = SerialKind::WifiStatus;
            return true;
        }
        return false;
    }

    // Веб-секреты: значение сохраняет регистр, поэтому разбираем исходную строку.
    if (starts_with_ci(p, "web") &&
        (p[3] == ' ' || p[3] == '\t' || p[3] == '\0')) {
        const char* raw = line;
        while (*raw == ' ' || *raw == '\t') ++raw;
        if (!starts_with_ci(raw, "web")) return false;
        const char* arg = raw + 3;
        while (*arg == ' ' || *arg == '\t') ++arg;

        if (*arg == '\0' || equals_ci(arg, "status")) {
            out.kind = SerialKind::WebStatus;
            return true;
        }
        if (starts_with_ci(arg, "pass") &&
            (arg[4] == ' ' || arg[4] == '\t' || arg[4] == '\0')) {
            arg += 4;
            while (*arg == ' ' || *arg == '\t') ++arg;
            if (!copy_trimmed_value(arg, out.pass, sizeof(out.pass))) return false;
            out.kind = SerialKind::WebPass;
            return true;
        }
        if (starts_with_ci(arg, "token") &&
            (arg[5] == ' ' || arg[5] == '\t' || arg[5] == '\0')) {
            arg += 5;
            while (*arg == ' ' || *arg == '\t') ++arg;
            if (*arg == '\0') {
                out.kind = SerialKind::WebStatus;
                return true;
            }
            if (!copy_trimmed_value(arg, out.pass, sizeof(out.pass))) return false;
            out.kind = SerialKind::WebToken;
            return true;
        }
        return false;
    }

    // ESP-NOW: статус и управление ключом (строка уже в нижнем регистре).
    if (starts_with(p, "espnow") &&
        (p[6] == ' ' || p[6] == '\t' || p[6] == '\0')) {
        const char* arg = p + 6;
        while (*arg == ' ' || *arg == '\t') ++arg;

        if (*arg == '\0' || equals(arg, "status") || equals(arg, "key")) {
            out.kind = SerialKind::EspNowStatus;
            return true;
        }
        if (starts_with(arg, "key") &&
            (arg[3] == ' ' || arg[3] == '\t' || arg[3] == '\0')) {
            arg += 3;
            while (*arg == ' ' || *arg == '\t') ++arg;
            if (*arg == '\0') {
                out.kind = SerialKind::EspNowStatus;
                return true;
            }
            if (equals(arg, "gen")) {
                out.kind = SerialKind::EspNowKeyGen;
                return true;
            }
            if (equals(arg, "clear")) {
                out.kind = SerialKind::EspNowKeyClear;
                return true;
            }
            if (std::strlen(arg) == 32) {
                bool hex = true;
                for (int i = 0; i < 32; ++i) {
                    const char c = arg[i];
                    if ((c < '0' || c > '9') && (c < 'a' || c > 'f')) {
                        hex = false;
                        break;
                    }
                }
                if (!hex) return false;
                std::memcpy(out.key, arg, 32);
                out.key[32] = '\0';
                out.kind = SerialKind::EspNowKeySet;
                return true;
            }
            return false;
        }
        return false;
    }

    // Маршрутизация только явная: "node <id> " (1..8).

    take_node_prefix(&p, &out.node);

    // Полоса после маршрута: "1 ".."STRIP_COUNT ".
    const int strip = take_number_prefix(&p, STRIP_COUNT);
    if (strip != 0) out.strip = strip;

    if (equals(p, "on")) {
        out.kind = SerialKind::On;
    } else if (equals(p, "off")) {
        out.kind = SerialKind::Off;
    } else if (equals(p, "red")) {
        out.kind = SerialKind::Rgb;
        out.rgb = make_rgb(255, 0, 0);
    } else if (equals(p, "green")) {
        out.kind = SerialKind::Rgb;
        out.rgb = make_rgb(0, 255, 0);
    } else if (equals(p, "blue")) {
        out.kind = SerialKind::Rgb;
        out.rgb = make_rgb(0, 0, 255);
    } else if (equals(p, "white")) {
        out.kind = SerialKind::Rgb;
        out.rgb = make_rgb(255, 255, 255);
    } else if (starts_with(p, "rgb ")) {
        int r = 0, g = 0, b = 0;
        if (std::sscanf(p + 4, "%d %d %d", &r, &g, &b) != 3) return false;
        out.kind = SerialKind::Rgb;
        out.rgb = make_rgb(r, g, b);
    } else if (starts_with(p, "bri ") || starts_with(p, "bright ")) {
        const char* value = starts_with(p, "bri ") ? p + 4 : p + 7;
        out.kind = SerialKind::Bright;
        out.value = clamp_int(std::atoi(value), 0, 100);
    } else if (equals(p, "status json")) {
        out.kind = SerialKind::StatusJson;
    } else if (equals(p, "status")) {
        out.kind = SerialKind::Status;
    } else if (equals(p, "info")) {
        out.kind = SerialKind::Info;
    } else if (equals(p, "ping")) {
        out.kind = SerialKind::Ping;
    } else if (equals(p, "ver") || equals(p, "version")) {
        out.kind = SerialKind::Ver;
    } else if (equals(p, "mode")) {
        out.kind = SerialKind::ModeToggle;
    } else if (equals(p, "mode alt")) {
        out.kind = SerialKind::ModeAlt;
    } else if (equals(p, "mode std")) {
        out.kind = SerialKind::ModeStd;
    } else if (starts_with(p, "baud ")) {
        const long rate = std::strtol(p + 5, nullptr, 10);
        if (rate < 9600 || rate > static_cast<long>(MAX_BAUD)) return false;
        out.kind = SerialKind::Baud;
        out.value = static_cast<int>(rate);
    } else if (equals(p, "scan")) {
        out.kind = SerialKind::Scan;
    } else if (equals(p, "mac") || equals(p, "mac show")) {
        out.kind = SerialKind::MacShow;
    } else if (starts_with(p, "mac clear ")) {
        const char* arg = p + 10;
        const int slot = std::atoi(arg);
        if (slot >= 1 && slot <= STRIP_COUNT && arg[1] == '\0') {
            out.kind = SerialKind::MacClear;
            out.strip = slot;
        } else {
            return false;
        }
    } else if (starts_with(p, "mac ")) {
        const char* arg = p + 4;
        int idx = 0;
        if (arg[0] >= '1' && arg[0] <= static_cast<char>('0' + STRIP_COUNT) &&
            arg[1] == ' ') {
            idx = arg[0] - '0';
            arg += 2;
        }
        if (idx == 0 || !valid_mac(arg)) return false;
        out.kind = SerialKind::MacSet;
        out.strip = idx;
        normalize_mac(arg, out.mac);
    } else if (equals(p, "reboot")) {
        out.kind = SerialKind::Reboot;
    } else if (equals(p, "help")) {
        out.kind = SerialKind::Help;
    } else if (starts_with(p, "nodeid ")) {
        const int id = std::atoi(p + 7);
        if (id >= 1 && id <= 8) {
            out.kind = SerialKind::SetNodeId;
            out.value = id;
        } else {
            out.kind = SerialKind::Unknown;
            return false;
        }
    } else if (equals(p, "nodes")) {
        out.kind = SerialKind::NodeList;
    } else {
        out.kind = SerialKind::Unknown;
        return false;
    }
    return true;
}

}  // namespace ledhub
