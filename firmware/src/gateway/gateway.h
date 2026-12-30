// Роль шлюза: Wi-Fi/AP/STA, веб-мастер, маршрутизация команд, OTA узлов.
#pragma once

#if defined(ROLE_GATEWAY) || defined(ROLE_ALLINONE)

#include <cstddef>
#include <cstdint>

#include "proto/frame.h"
#include "proto/serial_proto.h"

namespace ledhub {

void gatewaySetup();
void gatewayLoop();
void gatewayHandleSerial(const SerialCommand& cmd);
bool gatewayHandleFrame(const Frame& frame, const uint8_t mac[6], int8_t rssi);
void gatewayPrintPortState();
void gatewayOnButtonShort();
void gatewayOnButtonLong();
size_t gatewayOnlineCount();
bool gatewayOtaRequestInternal(uint8_t nodeId);
bool gatewayOtaBusyInternal();

}  // namespace ledhub

// Вызываются из web_server.cpp (глобальные объявления в web_server.cpp).
bool gatewayOtaRequest(uint8_t nodeId);
bool gatewayOtaBusy();

#endif  // ROLE_GATEWAY
