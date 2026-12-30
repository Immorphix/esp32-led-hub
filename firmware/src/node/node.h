// Роль узла: BLE-ленты, приём команд/OTA, сканирование каналов, статус мастеру.
#pragma once

#ifdef ROLE_NODE

#include <cstddef>
#include <cstdint>

#include "proto/frame.h"
#include "proto/serial_proto.h"

namespace ledhub {

void nodeSetup();
void nodeLoopStart();
void nodeLoopEnd();
void nodeHandleSerial(const SerialCommand& cmd);
bool nodeHandleFrame(const Frame& frame, const uint8_t mac[6], int8_t rssi);
void nodePrintPortState();
void nodeOnButtonShort();
void nodeOnButtonLong();
size_t nodeOnlineCount();

}  // namespace ledhub

#endif  // ROLE_NODE
