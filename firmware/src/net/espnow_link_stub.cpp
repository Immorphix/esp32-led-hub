// Заглушка EspNowLink для host-тестов (env:native, UNIT_TEST): линкуется
// вместо espnow_link.cpp, чтобы registry.cpp можно было тестировать без ESP-IDF.
#include "net/espnow_link.h"

#ifdef UNIT_TEST

#include <cstring>

namespace ledhub {

int g_testSendCount = 0;
int g_testBroadcastCount = 0;
Frame g_testLastSent;
Frame g_testLastBroadcast;
uint8_t g_testLastMac[6] = {};

bool EspNowLink::send(const uint8_t mac[6], const Frame& frame, bool wantAck) {
    (void)wantAck;
    ++g_testSendCount;
    g_testLastSent = frame;
    if (mac != nullptr) {
        std::memcpy(g_testLastMac, mac, 6);
    }
    return true;
}

bool EspNowLink::broadcast(const Frame& frame) {
    ++g_testBroadcastCount;
    g_testLastBroadcast = frame;
    return true;
}

}  // namespace ledhub

#endif  // UNIT_TEST
