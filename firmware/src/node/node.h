// Роль узла: BLE-ленты, приём команд/OTA, сканирование каналов, статус мастеру.
#pragma once

#if defined(ROLE_NODE) || defined(ROLE_ALLINONE)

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

#ifdef ROLE_ALLINONE
// Локальный узел в режиме all-in-one (ленты на той же плате, что и шлюз).
uint8_t nodeLocalId();
const uint8_t* nodeLocalMac();
void nodeLocalBegin();
void nodeLocalLoop();
bool nodeLocalApply(const CommandPayload& cmd);
bool nodeLocalSetMac(uint8_t strip, const uint8_t mac[6]);
bool nodeLocalSetId(uint8_t id);
void nodeLocalRequestScan();
void nodeLocalOnButtonShort();
void nodeLocalOnButtonLong();
size_t nodeLocalOnlineCount();
// Self-OTA локальной платы (поток чанков из gateway.cpp).
bool nodeLocalOtaBegin(const uint8_t sha256[32], uint32_t size);
uint8_t nodeLocalOtaData(uint16_t seq, const uint8_t* data, size_t len);
uint8_t nodeLocalOtaEnd(uint16_t seq, bool& accepted);
void nodeLocalOtaAbort();
bool nodeLocalOtaRebootPending();
#endif

}  // namespace ledhub

#endif  // ROLE_NODE
