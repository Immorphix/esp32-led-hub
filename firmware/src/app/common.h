// Общий рантайм обеих ролей: объекты связи, NVS, буферы и мелкие помощники.
#pragma once

#include <Arduino.h>
#include <Preferences.h>

#include <cstddef>
#include <cstdint>

#include "net/espnow_link.h"
#include "net/registry.h"
#include "proto/frame.h"
#include "proto/serial_proto.h"

namespace ledhub {

extern EspNowLink g_link;
extern NodeRegistry g_registry;
extern Preferences g_prefs;
extern uint16_t g_seq;
extern uint32_t g_baud;
extern char g_espNowKey[33];

bool isValidEspNowKey(const char* key);
void generateEspNowKey();
uint8_t clampBright(int value);

// Кладёт входящий кадр в очередь loop() (реализация в main.cpp).
void enqueueFrame(const Frame& frame, const uint8_t mac[6], int8_t rssi);

}  // namespace ledhub
