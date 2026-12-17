// Текстовый протокол платы: разбор команд и формирование ответов.
#pragma once

#include <cstddef>
#include <cstdint>

#include "common.h"
#include "net/registry.h"

namespace ledhub {

enum class SerialKind {
    On,
    Off,
    Rgb,
    Bright,
    Cct,
    Status,
    StatusJson,
    Info,
    Ping,
    Ver,
    ModeToggle,
    ModeAlt,
    ModeStd,
    Baud,
    Scan,
    MacShow,
    MacSet,
    MacClear,
    Reboot,
    Help,
    NodeList,
    SetNodeId,
    WifiSsid,
    WifiPass,
    WifiOff,
    WifiStatus,
    WebStatus,
    WebPass,
    WebToken,
    EspNowStatus,
    EspNowKeySet,
    EspNowKeyGen,
    EspNowKeyClear,
    Unknown,
};

struct SerialCommand {
    SerialKind kind = SerialKind::Unknown;
    int node = 0;    // 0 = мастер/локально, >0 = конкретный узел
    int strip = 0;   // 0 = обе, 1..2 = конкретная
    Rgb rgb{};
    int value = 0;   // яркость, baud, номер узла
    char mac[18] = {};
    char ssid[33] = {};
    char pass[65] = {};
    char key[33] = {};  // 32 hex ESP-NOW ключ
    const char* raw = nullptr;
};

// Разбирает строку без перевода строки. false — пустая/неизвестная.
bool parse_serial_line(const char* line, SerialCommand& out);

// Агрегированный JSON шлюза: nodes[] + совместимый strips[] для узлов 1/2.
void format_gateway_status_json(char* out, size_t cap, const NodeRegistry& registry,
                                uint32_t baud, uint32_t nowMs, uint32_t heap, const char* mode,
                                const char* staIp = nullptr);

}  // namespace ledhub
