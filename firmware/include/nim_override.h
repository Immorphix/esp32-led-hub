// Поднимает лимит BLE-соединений NimBLE до числа лент узла.
//
// sdkconfig.h из framework задаёт CONFIG_BT_NIMBLE_MAX_CONNECTIONS = 3,
// а `-D...=4` в build_flags перетирается этим заголовком. Здесь sdkconfig.h
// включается первым (#pragma once), после чего значение переопределяется —
// и NimBLE-Arduino, и его host компилируются с новым лимитом.
#pragma once

#include <sdkconfig.h>

#undef CONFIG_BT_NIMBLE_MAX_CONNECTIONS
#define CONFIG_BT_NIMBLE_MAX_CONNECTIONS 4

// Контроллер ESP32-S3 допускает 6 одновременных активностей
// (CONFIG_BT_CTRL_BLE_MAX_ACT), так что 4 ленты укладываются.
