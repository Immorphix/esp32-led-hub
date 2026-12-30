// Host-тесты net/registry.cpp: HELLO/HELLO_ACK, Status, дедуп seq, таймауты.
#include <unity.h>

#include <cstring>

#include "net/espnow_link.h"
#include "net/registry.h"

using namespace ledhub;

// Минимальные заглушки транспорта: registry.cpp вызывает только send/broadcast.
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

namespace {

void resetCounters() {
    g_testSendCount = 0;
    g_testBroadcastCount = 0;
    g_testLastSent = Frame{};
    g_testLastBroadcast = Frame{};
    std::memset(g_testLastMac, 0, sizeof(g_testLastMac));
}

Frame makeHelloAck(uint8_t node, uint16_t seq, const uint8_t* fw, size_t fwLen) {
    Frame frame;
    frame.type = MsgType::HelloAck;
    frame.node = node;
    frame.seq = seq;
    frame.len = static_cast<uint8_t>(1 + fwLen);
    frame.payload[0] = static_cast<uint8_t>(STRIP_COUNT);
    if (fwLen > 0) {
        std::memcpy(frame.payload + 1, fw, fwLen);
    }
    return frame;
}

Frame makeStatus(uint16_t seq, uint8_t power, uint8_t bright, uint32_t uptime) {
    Frame frame;
    frame.type = MsgType::Status;
    frame.node = 1;
    frame.seq = seq;
    frame.len = sizeof(StatusPayload);
    StatusPayload payload{};
    payload.strips[0].power = power;
    payload.strips[0].bright = bright;
    payload.strips[0].r = 11;
    payload.strips[0].g = 22;
    payload.strips[0].b = 33;
    payload.strips[0].ble = 1;
    payload.strips[0].mac[0] = 0xAA;
    payload.strips[0].mac[5] = 0x01;
    payload.strips[1].power = 1;
    payload.strips[1].bright = 77;
    payload.uptimeSec = uptime;
    std::memcpy(frame.payload, &payload, sizeof(payload));
    return frame;
}

}  // namespace

void test_registry_add_known_and_lookup() {
    NodeRegistry reg;
    const uint8_t mac1[6] = {1, 2, 3, 4, 5, 6};
    const uint8_t mac2[6] = {1, 2, 3, 4, 5, 7};

    NodeInfo* node = reg.addKnown(2, mac1);
    TEST_ASSERT_NOT_NULL(node);
    TEST_ASSERT_EQUAL_UINT8(2, node->id);
    TEST_ASSERT_TRUE(node->used);
    TEST_ASSERT_FALSE(node->online);
    TEST_ASSERT_EQUAL_UINT(1, reg.count());
    TEST_ASSERT_EQUAL_UINT(0, reg.onlineCount());

    // Повторный MAC возвращает ту же запись, занятый id — отказ.
    TEST_ASSERT_EQUAL_PTR(node, reg.addKnown(5, mac1));
    TEST_ASSERT_NULL(reg.addKnown(2, mac2));
    TEST_ASSERT_NULL(reg.addKnown(0, mac2));
    TEST_ASSERT_NULL(reg.addKnown(9, mac2));

    TEST_ASSERT_EQUAL_PTR(node, reg.byId(2));
    TEST_ASSERT_EQUAL_PTR(node, reg.byMac(mac1));
    TEST_ASSERT_NULL(reg.byMac(mac2));
    TEST_ASSERT_NULL(reg.byId(1));
    TEST_ASSERT_EQUAL_UINT8(2, reg.at(0).id);
    TEST_ASSERT_FALSE(reg.at(1).used);
    TEST_ASSERT_EQUAL_UINT(0, reg.at(99).id);
}

void test_registry_hello_ack_and_sanitize() {
    resetCounters();
    NodeRegistry reg;
    EspNowLink link;
    reg.begin(&link, true, 0, "2.7.2");
    const uint8_t mac[6] = {0x10, 0x20, 0x30, 0x40, 0x50, 0x60};

    // На мастере Hello просто поглощается, узел не появляется.
    Frame hello;
    hello.type = MsgType::Hello;
    TEST_ASSERT_TRUE(reg.handle(hello, mac, -10, 100));
    TEST_ASSERT_EQUAL_UINT(0, reg.count());

    // HelloAck: id из кадра, fw санитизируется (без кавычек/слешей/непечатаемых).
    const uint8_t fw[] = {'v', '1', '"', '\\', 0x01, 'z'};
    Frame ack = makeHelloAck(5, 7, fw, sizeof(fw));
    TEST_ASSERT_TRUE(reg.handle(ack, mac, -50, 777));
    NodeInfo* node = reg.byId(5);
    TEST_ASSERT_NOT_NULL(node);
    TEST_ASSERT_TRUE(node->online);
    TEST_ASSERT_EQUAL_UINT32(777, node->lastSeenMs);
    TEST_ASSERT_EQUAL_INT(-50, node->rssi);
    TEST_ASSERT_EQUAL_UINT8(STRIP_COUNT, node->stripCount);
    TEST_ASSERT_EQUAL_STRING("v1z", node->fw);
    TEST_ASSERT_EQUAL_UINT(1, reg.onlineCount());

    // Повторный HelloAck с node=0 id не сбрасывает (вне 1..8) и не дублирует запись.
    Frame ackAgain = makeHelloAck(0, 8, reinterpret_cast<const uint8_t*>("2.7.2"), 5);
    TEST_ASSERT_TRUE(reg.handle(ackAgain, mac, -40, 900));
    TEST_ASSERT_EQUAL_UINT(1, reg.count());
    TEST_ASSERT_NOT_NULL(reg.byId(5));
    TEST_ASSERT_EQUAL_UINT32(900, reg.byId(5)->lastSeenMs);
    TEST_ASSERT_EQUAL_STRING("2.7.2", reg.byId(5)->fw);
}

void test_registry_status_seq_dedup_and_wrap() {
    resetCounters();
    NodeRegistry reg;
    EspNowLink link;
    reg.begin(&link, true, 0, "2.7.2");
    const uint8_t mac[6] = {1, 1, 1, 1, 1, 1};
    Frame ack = makeHelloAck(1, 1, reinterpret_cast<const uint8_t*>("2.7.2"), 5);
    reg.handle(ack, mac, -30, 1000);
    const uint8_t otherMac[6] = {2, 2, 2, 2, 2, 2};

    // Status от неизвестного MAC игнорируется.
    Frame unknown = makeStatus(10, 1, 50, 111);
    TEST_ASSERT_TRUE(reg.handle(unknown, otherMac, -30, 1100));
    TEST_ASSERT_EQUAL_UINT(1, reg.count());

    // Первый Status принят.
    Frame status = makeStatus(100, 1, 66, 1234);
    TEST_ASSERT_TRUE(reg.handle(status, mac, -25, 2000));
    NodeInfo* node = reg.byId(1);
    TEST_ASSERT_NOT_NULL(node);
    TEST_ASSERT_TRUE(node->hasStatus);
    TEST_ASSERT_EQUAL_HEX16(100, node->lastStatusSeq);
    TEST_ASSERT_EQUAL_UINT32(2000, node->lastStatusMs);
    TEST_ASSERT_EQUAL_UINT32(1234, node->uptimeSec);
    TEST_ASSERT_EQUAL_UINT8(1, node->status.strips[0].power);
    TEST_ASSERT_EQUAL_UINT8(66, node->status.strips[0].bright);
    TEST_ASSERT_EQUAL_UINT8(11, node->status.strips[0].r);
    TEST_ASSERT_EQUAL_UINT8(22, node->status.strips[0].g);
    TEST_ASSERT_EQUAL_UINT8(33, node->status.strips[0].b);
    TEST_ASSERT_EQUAL_UINT8(1, node->status.strips[0].ble);
    TEST_ASSERT_EQUAL_HEX8(0xAA, node->status.strips[0].mac[0]);
    TEST_ASSERT_EQUAL_HEX8(0x01, node->status.strips[0].mac[5]);
    TEST_ASSERT_EQUAL_UINT8(77, node->status.strips[1].bright);

    // Дубликат и старый seq не обновляют статус.
    Frame dup = makeStatus(100, 0, 10, 1);
    TEST_ASSERT_TRUE(reg.handle(dup, mac, -25, 2100));
    TEST_ASSERT_EQUAL_UINT32(2000, node->lastStatusMs);
    TEST_ASSERT_EQUAL_UINT8(1, node->status.strips[0].power);
    Frame older = makeStatus(99, 0, 10, 2);
    TEST_ASSERT_TRUE(reg.handle(older, mac, -25, 2200));
    TEST_ASSERT_EQUAL_UINT32(2000, node->lastStatusMs);

    // seq=1 — исключение после ребута узла: принимается даже при старом seq.
    Frame rebooted = makeStatus(1, 0, 10, 3);
    TEST_ASSERT_TRUE(reg.handle(rebooted, mac, -25, 2300));
    TEST_ASSERT_EQUAL_HEX16(1, node->lastStatusSeq);
    TEST_ASSERT_EQUAL_UINT32(2300, node->lastStatusMs);
    TEST_ASSERT_EQUAL_UINT8(0, node->status.strips[0].power);

    // Узел (не мастер) Status не разбирает и наружу не отдаёт.
    NodeRegistry slave;
    slave.begin(&link, false, 3, "2.7.2");
    Frame statusForSlave = makeStatus(5, 1, 50, 8);
    TEST_ASSERT_TRUE(slave.handle(statusForSlave, mac, -30, 100));
    TEST_ASSERT_EQUAL_UINT(0, slave.count());

    // Переполнение 16-битного seq: 65534 -> 65535 -> 0 принимаются, старые — нет.
    NodeRegistry wrapReg;
    wrapReg.begin(&link, true, 0, "2.7.2");
    Frame ackWrap = makeHelloAck(1, 1, reinterpret_cast<const uint8_t*>("2.7.2"), 5);
    wrapReg.handle(ackWrap, mac, -30, 1000);
    NodeInfo* wrapNode = wrapReg.byId(1);
    TEST_ASSERT_TRUE(wrapReg.handle(makeStatus(65534, 1, 20, 4), mac, -25, 2400));
    TEST_ASSERT_TRUE(wrapReg.handle(makeStatus(65535, 1, 21, 5), mac, -25, 2500));
    TEST_ASSERT_TRUE(wrapReg.handle(makeStatus(0, 1, 22, 6), mac, -25, 2600));
    TEST_ASSERT_EQUAL_HEX16(0, wrapNode->lastStatusSeq);
    TEST_ASSERT_EQUAL_UINT32(2600, wrapNode->lastStatusMs);
    TEST_ASSERT_TRUE(wrapReg.handle(makeStatus(65535, 0, 99, 7), mac, -25, 2700));
    TEST_ASSERT_EQUAL_UINT32(2600, wrapNode->lastStatusMs);
    TEST_ASSERT_TRUE(wrapReg.handle(makeStatus(65533, 0, 99, 7), mac, -25, 2700));
    TEST_ASSERT_EQUAL_UINT32(2600, wrapNode->lastStatusMs);
    TEST_ASSERT_TRUE(wrapReg.handle(makeStatus(1, 0, 33, 8), mac, -25, 2800));
    TEST_ASSERT_EQUAL_HEX16(1, wrapNode->lastStatusSeq);
    TEST_ASSERT_EQUAL_UINT32(2800, wrapNode->lastStatusMs);
}

void test_registry_loop_timeout_and_heartbeat() {
    resetCounters();
    NodeRegistry reg;
    EspNowLink link;
    reg.begin(&link, true, 0, "2.7.2");
    const uint8_t mac[6] = {9, 8, 7, 6, 5, 4};
    Frame ack = makeHelloAck(1, 1, reinterpret_cast<const uint8_t*>("2.7.2"), 5);
    reg.handle(ack, mac, -20, 1000);
    reg.handle(makeStatus(1, 1, 50, 10), mac, -20, 1000);

    reg.loop(1000);
    TEST_ASSERT_EQUAL_INT(0, g_testBroadcastCount);
    reg.loop(HEARTBEAT_INTERVAL_MS);
    TEST_ASSERT_EQUAL_INT(1, g_testBroadcastCount);
    TEST_ASSERT_EQUAL_INT(static_cast<int>(MsgType::Hello), static_cast<int>(g_testLastBroadcast.type));
    TEST_ASSERT_EQUAL_UINT8(0, g_testLastBroadcast.node);
    TEST_ASSERT_EQUAL_UINT8(1, g_testLastBroadcast.len);
    TEST_ASSERT_EQUAL_UINT8(PROTO_VERSION, g_testLastBroadcast.payload[0]);
    TEST_ASSERT_EQUAL_HEX16(1, g_testLastBroadcast.seq);

    reg.loop(HEARTBEAT_INTERVAL_MS + 100);
    TEST_ASSERT_EQUAL_INT(1, g_testBroadcastCount);
    reg.loop(HEARTBEAT_INTERVAL_MS * 2);
    TEST_ASSERT_EQUAL_INT(2, g_testBroadcastCount);
    TEST_ASSERT_EQUAL_HEX16(2, g_testLastBroadcast.seq);

    // Ровно на границе таймаута узел ещё online, чуть позже — offline + сброс seq.
    reg.loop(1000 + NODE_TIMEOUT_MS);
    TEST_ASSERT_NOT_NULL(reg.byId(1));
    TEST_ASSERT_TRUE(reg.byId(1)->online);
    reg.loop(1000 + NODE_TIMEOUT_MS + 1);
    TEST_ASSERT_FALSE(reg.byId(1)->online);
    TEST_ASSERT_FALSE(reg.byId(1)->hasStatus);
    TEST_ASSERT_EQUAL_HEX16(0, reg.byId(1)->lastStatusSeq);
    TEST_ASSERT_EQUAL_UINT(0, reg.onlineCount());

    // Узел (не мастер) HELLO не рассылает.
    resetCounters();
    NodeRegistry slave;
    slave.begin(&link, false, 2, "2.7.2");
    slave.loop(10000);
    TEST_ASSERT_EQUAL_INT(0, g_testBroadcastCount);
}

void test_registry_node_hello_reply() {
    resetCounters();
    NodeRegistry reg;
    EspNowLink link;
    reg.begin(&link, false, 3, "2.7.2");
    const uint8_t masterMac[6] = {0xAA, 0xBB, 0xCC, 0xDD, 0xEE, 0xFF};
    Frame hello;
    hello.type = MsgType::Hello;
    hello.seq = 9;
    TEST_ASSERT_TRUE(reg.handle(hello, masterMac, -35, 500));
    TEST_ASSERT_EQUAL_INT(1, g_testSendCount);
    TEST_ASSERT_EQUAL_INT(static_cast<int>(MsgType::HelloAck), static_cast<int>(g_testLastSent.type));
    TEST_ASSERT_EQUAL_UINT8(3, g_testLastSent.node);
    TEST_ASSERT_EQUAL_HEX16(9, g_testLastSent.seq);
    TEST_ASSERT_EQUAL_UINT8(1 + 5, g_testLastSent.len);
    TEST_ASSERT_EQUAL_UINT8(STRIP_COUNT, g_testLastSent.payload[0]);
    TEST_ASSERT_EQUAL_MEMORY("2.7.2", g_testLastSent.payload + 1, 5);
    TEST_ASSERT_EQUAL_MEMORY(masterMac, g_testLastMac, 6);

    // На узле HelloAck поглощается без ответа.
    Frame ack = makeHelloAck(1, 1, reinterpret_cast<const uint8_t*>("2.7.2"), 5);
    TEST_ASSERT_TRUE(reg.handle(ack, masterMac, -35, 600));
    TEST_ASSERT_EQUAL_INT(1, g_testSendCount);
    TEST_ASSERT_EQUAL_UINT(0, reg.count());
}

void test_registry_table_full() {
    NodeRegistry reg;
    for (uint8_t id = 1; id <= ESPNOW_MAX_NODES; ++id) {
        uint8_t mac[6] = {0x20, 0, 0, 0, 0, id};
        NodeInfo* node = reg.addKnown(id, mac);
        TEST_ASSERT_NOT_NULL(node);
        TEST_ASSERT_EQUAL_UINT8(id, node->id);
    }
    TEST_ASSERT_EQUAL_UINT(ESPNOW_MAX_NODES, reg.count());
    uint8_t extraMac[6] = {0x20, 0, 0, 0, 0, 0x99};
    TEST_ASSERT_NULL(reg.addKnown(1, extraMac));
    TEST_ASSERT_NULL(reg.upsert(extraMac, 100));
    TEST_ASSERT_EQUAL_UINT(ESPNOW_MAX_NODES, reg.count());

    // upsert на пустом реестре назначает первый свободный id.
    NodeRegistry fresh;
    const uint8_t mac[6] = {1, 1, 1, 1, 1, 1};
    NodeInfo* node = fresh.upsert(mac, 123);
    TEST_ASSERT_NOT_NULL(node);
    TEST_ASSERT_EQUAL_UINT8(1, node->id);
    TEST_ASSERT_TRUE(node->online);
    TEST_ASSERT_EQUAL_UINT32(123, node->lastSeenMs);
    // upsert по уже известному MAC возвращает ту же запись (время обновляет вызывающий).
    TEST_ASSERT_EQUAL_PTR(node, fresh.upsert(mac, 999));
    TEST_ASSERT_EQUAL_UINT32(123, fresh.byId(1)->lastSeenMs);
}
