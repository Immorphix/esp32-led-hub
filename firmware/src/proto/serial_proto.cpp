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

// Сколько байт реально записано после snprintf (с учётом обрезки).
size_t written_len(int n, size_t cap) {
    if (n <= 0) return 0;
    const size_t len = static_cast<size_t>(n);
    return (len < cap) ? len : cap - 1;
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

    // Маршрутизация только явная: "node <id> " (1..8).

    take_node_prefix(&p, &out.node);

    // Полоса после маршрута: "1 " или "2 ".
    const int strip = take_number_prefix(&p, 2);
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
    } else if (equals(p, "mac reset")) {
        out.kind = SerialKind::MacReset;
    } else if (starts_with(p, "mac ")) {
        const char* arg = p + 4;
        int idx = 0;
        if (arg[0] == '1' && arg[1] == ' ') {
            idx = 1;
            arg += 2;
        } else if (arg[0] == '2' && arg[1] == ' ') {
            idx = 2;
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

void format_status(char* out, size_t cap,
                   const StripState* strips, const bool* online,
                   const char* mode, int rssi1, int rssi2) {
    if (out == nullptr || cap == 0) return;
    const char* proto = (mode != nullptr) ? mode : "STD";
    const int bright1 = (strips != nullptr) ? strips[0].bright : 0;
    const int bright2 = (strips != nullptr) ? strips[1].bright : 0;
    std::snprintf(out, cap,
                  "[STATUS] Лента #1: %s | Лента #2: %s | Протокол: %s | "
                  "RSSI: %d/%d | Яркость: %d%%/%d%%",
                  (online != nullptr && online[0]) ? "ONLINE" : "OFFLINE",
                  (online != nullptr && online[1]) ? "ONLINE" : "OFFLINE",
                  proto, rssi1, rssi2, bright1, bright2);
}

void format_status_json(char* out, size_t cap,
                        const StripState* strips, const bool* online,
                        uint32_t baud, uint32_t uptimeMs, uint32_t heap,
                        const char* mode) {
    if (out == nullptr || cap == 0) return;
    const char* mode_str = (mode != nullptr) ? mode : "ALT";

    // В сигнатуре нет MAC и RSSI: подставляем нейтральные значения,
    // чтобы сохранить прежнюю форму JSON для веб-интерфейса.
    int n = std::snprintf(out, cap,
                          "{\"type\":\"status\",\"fw\":\"%s\",\"mode\":\"%s\","
                          "\"baud\":%lu,\"uptime\":%lu,\"heap\":%lu,\"strips\":[",
                          FW_VERSION, mode_str,
                          static_cast<unsigned long>(baud),
                          static_cast<unsigned long>(uptimeMs / 1000u),
                          static_cast<unsigned long>(heap));
    size_t used = written_len(n, cap);

    const StripState empty{};
    for (int i = 0; i < 2; ++i) {
        const StripState& s = (strips != nullptr) ? strips[i] : empty;
        const bool is_online = (online != nullptr && online[i]);
        n = std::snprintf(out + used, cap - used,
                          "%s{\"id\":%d,\"mac\":\"\",\"online\":%s,\"rssi\":0,"
                          "\"power\":%s,\"r\":%u,\"g\":%u,\"b\":%u,\"bright\":%u}",
                          (i == 0) ? "" : ",",
                          i + 1,
                          is_online ? "true" : "false",
                          s.power ? "true" : "false",
                          static_cast<unsigned>(s.rgb.r),
                          static_cast<unsigned>(s.rgb.g),
                          static_cast<unsigned>(s.rgb.b),
                          static_cast<unsigned>(s.bright));
        used += written_len(n, cap - used);
    }

    std::snprintf(out + used, cap - used, "]}");
}

}  // namespace ledhub
