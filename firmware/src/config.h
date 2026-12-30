// Общие настройки прошивки LED Hub.
#pragma once

#include <cstdint>

#define FW_VERSION "2.8.0"
#define PROTO_VERSION 4

// Роли: ровно одна на сборку.
// ROLE_ALLINONE = gateway + локальный node (BLE-ленты) на одной плате.
#if (defined(ROLE_GATEWAY) + defined(ROLE_NODE) + defined(ROLE_ALLINONE)) > 1
#error "Выберите ровно одну роль: ROLE_GATEWAY, ROLE_NODE или ROLE_ALLINONE"
#endif
#if !defined(ROLE_GATEWAY) && !defined(ROLE_NODE) && !defined(ROLE_ALLINONE) && !defined(UNIT_TEST)
#error "Не задана роль: ROLE_GATEWAY, ROLE_NODE или ROLE_ALLINONE"
#endif

// Удобные макросы: какие подсистемы компилировать в этой роли.
#if defined(ROLE_GATEWAY) || defined(ROLE_ALLINONE)
#define LEDHUB_GATEWAY 1
#endif
#if defined(ROLE_NODE) || defined(ROLE_ALLINONE)
#define LEDHUB_NODE 1
#endif

// Пины
constexpr int STATUS_LED_PIN_1 = 48;  // бортовая WS2812
constexpr int STATUS_LED_PIN_2 = 38;
constexpr int BUTTON_PIN = 4;         // INPUT_PULLUP, LOW = нажата

// UART
constexpr uint32_t DEFAULT_BAUD = 115200;
constexpr uint32_t MAX_BAUD = 2000000;

// Параметры BLE-лент
constexpr int STRIP_COUNT = 4;
constexpr uint32_t BLE_CHECK_INTERVAL_MS = 4000;
constexpr uint32_t BLE_SCAN_RETRY_MS = 5000;
constexpr uint32_t BLE_SCAN_DURATION_MS = 3000;

// ESP-NOW
constexpr uint8_t ESPNOW_CHANNEL = 11;
constexpr uint32_t HEARTBEAT_INTERVAL_MS = 1500;
constexpr uint32_t NODE_TIMEOUT_MS = 6000;
constexpr uint8_t ESPNOW_MAX_NODES = 8;
constexpr uint8_t ESPNOW_RETRIES = 3;
constexpr uint32_t STATUS_REPORT_INTERVAL_MS = 5000;

// Веб-мастер
#define WEB_AP_SSID "LED-Hub"
// Пароль SoftAP и токен веб-API хранятся в NVS (см. main.cpp)
constexpr uint16_t WEB_PORT = 80;
constexpr uint32_t WEB_STATUS_REFRESH_MS = 1000;
constexpr uint16_t WEB_STATUS_JSON_MAX = 8192;
constexpr uint8_t WEB_COMMAND_QUEUE_LEN = 8;
