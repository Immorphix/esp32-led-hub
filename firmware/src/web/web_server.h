// HTTP-сервер шлюза: страница управления и JSON API.
#pragma once

#if defined(ROLE_GATEWAY) || defined(ROLE_ALLINONE)

#include <cstdint>

#include "proto/frame.h"

namespace ledhub {

class NodeRegistry;

using CommandHandler = bool (*)(uint8_t nodeId, const CommandPayload& cmd);

bool webBegin(NodeRegistry* registry, CommandHandler handler, const char* token);
bool webReady();
void webPoll();
void webSetStatusJson(const char* json);

}  // namespace ledhub

#endif  // ROLE_GATEWAY
