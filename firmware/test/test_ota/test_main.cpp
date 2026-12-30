// Host-тесты чистой логики OTA: отправитель шлюза и приёмник узла.
#include <unity.h>

#include <cstring>
#include <vector>

#include "ota/gateway_ota.h"
#include "ota/node_ota.h"

using namespace ledhub;

namespace {

struct FakeSource : OtaBlockSource {
    std::vector<uint8_t> data;
    size_t pos = 0;
    size_t read(uint8_t* out, size_t cap) override {
        const size_t left = data.size() - pos;
        const size_t n = left < cap ? left : cap;
        if (n > 0) {
            std::memcpy(out, data.data() + pos, n);
        }
        pos += n;
        return n;
    }
};

struct FakeTransport : OtaTransport {
    struct Sent {
        uint8_t mac[6];
        Frame frame;
    };
    std::vector<Sent> sent;
    bool send(const uint8_t mac[6], const Frame& frame) override {
        Sent item;
        std::memcpy(item.mac, mac, 6);
        item.frame = frame;
        sent.push_back(item);
        return true;
    }
};

Frame makeAck(uint16_t seq, uint8_t status, uint8_t node = 0) {
    Frame ack;
    ack.type = MsgType::OtaAck;
    ack.node = node;
    ack.seq = seq;
    ack.len = 1;
    ack.payload[0] = status;
    return ack;
}

struct FakeBackend : NodeOtaBackend {
    uint8_t beginStatus = 0;
    bool writeOk = true;
    uint8_t finishStatus = 0;
    uint8_t lastExpectedHash[32] = {};
    std::vector<uint8_t> data;
    int beginCalls = 0;
    int writeCalls = 0;
    int finishCalls = 0;
    int abortCalls = 0;

    uint8_t begin(uint32_t) override {
        ++beginCalls;
        if (beginStatus == 0) {
            data.clear();
        }
        return beginStatus;
    }
    bool write(const uint8_t* chunk, size_t len) override {
        ++writeCalls;
        if (!writeOk) {
            return false;
        }
        data.insert(data.end(), chunk, chunk + len);
        return true;
    }
    uint8_t finish(const uint8_t expectedHash[32]) override {
        ++finishCalls;
        std::memcpy(lastExpectedHash, expectedHash, 32);
        return finishStatus;
    }
    void abort() override {
        ++abortCalls;
        data.clear();
    }
};

Frame makeOtaBegin(uint16_t seq, uint32_t size, uint8_t shaByte = 0xAB) {
    Frame frame;
    frame.type = MsgType::OtaBegin;
    frame.seq = seq;
    frame.len = sizeof(OtaBeginPayload);
    OtaBeginPayload payload{};
    payload.size = size;
    std::memset(payload.sha256, shaByte, sizeof(payload.sha256));
    std::memcpy(frame.payload, &payload, sizeof(payload));
    return frame;
}

Frame makeOtaData(uint16_t seq, const uint8_t* data, uint8_t len) {
    Frame frame;
    frame.type = MsgType::OtaData;
    frame.seq = seq;
    frame.len = len;
    if (len > 0 && data != nullptr && len <= FRAME_MAX_PAYLOAD) {
        std::memcpy(frame.payload, data, len);
    }
    return frame;
}

Frame makeOtaEnd(uint16_t seq) {
    Frame frame;
    frame.type = MsgType::OtaEnd;
    frame.seq = seq;
    frame.len = 0;
    return frame;
}

// ---------- GatewayOtaSender ----------

void test_gateway_ota_full_transfer() {
    FakeSource source;
    source.data.resize(100);
    for (size_t i = 0; i < source.data.size(); ++i) {
        source.data[i] = static_cast<uint8_t>(i + 1);
    }
    FakeTransport transport;
    GatewayOtaSender sender(source, transport);
    const uint8_t mac[6] = {1, 2, 3, 4, 5, 6};
    uint8_t sha[32];
    for (int i = 0; i < 32; ++i) sha[i] = static_cast<uint8_t>(0x80 + i);

    TEST_ASSERT_TRUE(sender.begin(7, mac, 100, sha, 1000));
    TEST_ASSERT_TRUE(sender.active());
    TEST_ASSERT_TRUE(sender.waitAck());
    TEST_ASSERT_EQUAL_size_t(1, transport.sent.size());
    const Frame& begin = transport.sent.back().frame;
    TEST_ASSERT_EQUAL_INT(static_cast<int>(MsgType::OtaBegin), static_cast<int>(begin.type));
    TEST_ASSERT_EQUAL_UINT8(7, begin.node);
    TEST_ASSERT_EQUAL_HEX16(0, begin.seq);
    TEST_ASSERT_EQUAL_UINT8(sizeof(OtaBeginPayload), begin.len);
    TEST_ASSERT_EQUAL_MEMORY(mac, transport.sent.back().mac, 6);
    OtaBeginPayload beginPayload;
    std::memcpy(&beginPayload, begin.payload, sizeof(beginPayload));
    TEST_ASSERT_EQUAL_UINT32(100, beginPayload.size);
    TEST_ASSERT_EQUAL_MEMORY(sha, beginPayload.sha256, 32);

    // ACK на OtaBegin -> первый блок 64 байта.
    TEST_ASSERT_EQUAL_INT(static_cast<int>(GatewayOtaSender::AckResult::Advanced),
                          static_cast<int>(sender.onAck(makeAck(0, 0), mac, 1100)));
    TEST_ASSERT_EQUAL_size_t(2, transport.sent.size());
    const Frame& data1 = transport.sent.back().frame;
    TEST_ASSERT_EQUAL_INT(static_cast<int>(MsgType::OtaData), static_cast<int>(data1.type));
    TEST_ASSERT_EQUAL_HEX16(1, data1.seq);
    TEST_ASSERT_EQUAL_UINT8(64, data1.len);
    TEST_ASSERT_EQUAL_MEMORY(source.data.data(), data1.payload, 64);
    TEST_ASSERT_EQUAL_UINT32(0, sender.sent());
    TEST_ASSERT_EQUAL_UINT32(0, sender.takeProgress());

    // ACK на первый блок -> второй блок 36 байт.
    TEST_ASSERT_EQUAL_INT(static_cast<int>(GatewayOtaSender::AckResult::Advanced),
                          static_cast<int>(sender.onAck(makeAck(1, 0), mac, 1200)));
    TEST_ASSERT_EQUAL_size_t(3, transport.sent.size());
    const Frame& data2 = transport.sent.back().frame;
    TEST_ASSERT_EQUAL_INT(static_cast<int>(MsgType::OtaData), static_cast<int>(data2.type));
    TEST_ASSERT_EQUAL_HEX16(2, data2.seq);
    TEST_ASSERT_EQUAL_UINT8(36, data2.len);
    TEST_ASSERT_EQUAL_MEMORY(source.data.data() + 64, data2.payload, 36);
    TEST_ASSERT_EQUAL_UINT32(64, sender.sent());

    // ACK на второй блок -> OtaEnd.
    TEST_ASSERT_EQUAL_INT(static_cast<int>(GatewayOtaSender::AckResult::Advanced),
                          static_cast<int>(sender.onAck(makeAck(2, 0), mac, 1300)));
    TEST_ASSERT_EQUAL_size_t(4, transport.sent.size());
    const Frame& end = transport.sent.back().frame;
    TEST_ASSERT_EQUAL_INT(static_cast<int>(MsgType::OtaEnd), static_cast<int>(end.type));
    TEST_ASSERT_EQUAL_HEX16(3, end.seq);
    TEST_ASSERT_EQUAL_UINT8(0, end.len);
    TEST_ASSERT_EQUAL_UINT32(100, sender.sent());

    // ACK на OtaEnd -> Completed.
    TEST_ASSERT_EQUAL_INT(static_cast<int>(GatewayOtaSender::AckResult::Completed),
                          static_cast<int>(sender.onAck(makeAck(3, 0), mac, 1400)));
    TEST_ASSERT_FALSE(sender.active());
    TEST_ASSERT_FALSE(sender.waitAck());
    TEST_ASSERT_EQUAL_size_t(4, transport.sent.size());
}

void test_gateway_ota_exact_multiple_of_64() {
    FakeSource source;
    source.data.assign(64, 0x5A);
    FakeTransport transport;
    GatewayOtaSender sender(source, transport);
    const uint8_t mac[6] = {9, 9, 9, 9, 9, 9};
    uint8_t sha[32] = {};
    TEST_ASSERT_TRUE(sender.begin(1, mac, 64, sha, 0));
    sender.onAck(makeAck(0, 0), mac, 10);  // -> Data(64)
    TEST_ASSERT_EQUAL_INT(static_cast<int>(MsgType::OtaData),
                          static_cast<int>(transport.sent.back().frame.type));
    TEST_ASSERT_EQUAL_UINT8(64, transport.sent.back().frame.len);
    sender.onAck(makeAck(1, 0), mac, 20);  // -> End
    TEST_ASSERT_EQUAL_INT(static_cast<int>(MsgType::OtaEnd),
                          static_cast<int>(transport.sent.back().frame.type));
    TEST_ASSERT_EQUAL_HEX16(2, transport.sent.back().frame.seq);
    TEST_ASSERT_EQUAL_INT(static_cast<int>(GatewayOtaSender::AckResult::Completed),
                          static_cast<int>(sender.onAck(makeAck(2, 0), mac, 30)));
}

void test_gateway_ota_begin_rejected_when_active() {
    FakeSource source;
    FakeTransport transport;
    GatewayOtaSender sender(source, transport);
    const uint8_t mac[6] = {1, 1, 1, 1, 1, 1};
    uint8_t sha[32] = {};
    TEST_ASSERT_TRUE(sender.begin(1, mac, 10, sha, 0));
    TEST_ASSERT_FALSE(sender.begin(2, mac, 20, sha, 10));
    TEST_ASSERT_EQUAL_size_t(1, transport.sent.size());
    TEST_ASSERT_EQUAL_UINT8(1, sender.nodeId());
}

void test_gateway_ota_ignores_wrong_ack_and_aborts_on_error_status() {
    FakeSource source;
    source.data.assign(10, 1);
    FakeTransport transport;
    GatewayOtaSender sender(source, transport);
    const uint8_t mac[6] = {1, 2, 3, 4, 5, 6};
    const uint8_t otherMac[6] = {6, 5, 4, 3, 2, 1};
    uint8_t sha[32] = {};
    TEST_ASSERT_TRUE(sender.begin(3, mac, 10, sha, 100));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(GatewayOtaSender::AckResult::Ignored),
                          static_cast<int>(sender.onAck(makeAck(0, 0), otherMac, 110)));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(GatewayOtaSender::AckResult::Ignored),
                          static_cast<int>(sender.onAck(makeAck(1, 0), mac, 120)));
    Frame noPayload = makeAck(0, 0);
    noPayload.len = 0;
    TEST_ASSERT_EQUAL_INT(static_cast<int>(GatewayOtaSender::AckResult::Ignored),
                          static_cast<int>(sender.onAck(noPayload, mac, 130)));
    TEST_ASSERT_EQUAL_size_t(1, transport.sent.size());
    TEST_ASSERT_TRUE(sender.waitAck());

    TEST_ASSERT_EQUAL_INT(static_cast<int>(GatewayOtaSender::AckResult::Aborted),
                          static_cast<int>(sender.onAck(makeAck(0, 5), mac, 140)));
    TEST_ASSERT_EQUAL_UINT8(5, sender.lastAckStatus());
    TEST_ASSERT_FALSE(sender.active());
    TEST_ASSERT_FALSE(sender.waitAck());
    TEST_ASSERT_EQUAL_INT(static_cast<int>(GatewayOtaSender::PollResult::Idle),
                          static_cast<int>(sender.poll(1000)));
    // ACK после abort игнорируются.
    TEST_ASSERT_EQUAL_INT(static_cast<int>(GatewayOtaSender::AckResult::Ignored),
                          static_cast<int>(sender.onAck(makeAck(0, 0), mac, 1000)));
}

void test_gateway_ota_retries_and_timeout() {
    FakeSource source;
    source.data.assign(10, 7);
    FakeTransport transport;
    GatewayOtaSender sender(source, transport);
    const uint8_t mac[6] = {1, 2, 3, 4, 5, 6};
    uint8_t sha[32] = {};
    TEST_ASSERT_TRUE(sender.begin(2, mac, 10, sha, 1000));
    TEST_ASSERT_EQUAL_size_t(1, transport.sent.size());
    TEST_ASSERT_EQUAL_INT(static_cast<int>(GatewayOtaSender::PollResult::Waiting),
                          static_cast<int>(sender.poll(1499)));
    TEST_ASSERT_EQUAL_size_t(1, transport.sent.size());

    // 5 ретраев: +500 мс каждый, тот же кадр.
    uint32_t now = 1000;
    for (uint8_t retry = 1; retry <= 5; ++retry) {
        now += 500;
        TEST_ASSERT_EQUAL_INT(static_cast<int>(GatewayOtaSender::PollResult::Retried),
                              static_cast<int>(sender.poll(now)));
        TEST_ASSERT_EQUAL_UINT8(retry, sender.retries());
        TEST_ASSERT_EQUAL_size_t(1 + retry, transport.sent.size());
        TEST_ASSERT_EQUAL_INT(static_cast<int>(MsgType::OtaBegin),
                              static_cast<int>(transport.sent.back().frame.type));
        TEST_ASSERT_EQUAL_HEX16(0, transport.sent.back().frame.seq);
        TEST_ASSERT_EQUAL_INT(static_cast<int>(GatewayOtaSender::PollResult::Waiting),
                              static_cast<int>(sender.poll(now + 499)));
    }
    // 6-й таймаут -> Aborted.
    now += 500;
    TEST_ASSERT_EQUAL_INT(static_cast<int>(GatewayOtaSender::PollResult::Aborted),
                          static_cast<int>(sender.poll(now)));
    TEST_ASSERT_FALSE(sender.active());
    TEST_ASSERT_FALSE(sender.waitAck());
    TEST_ASSERT_EQUAL_size_t(6, transport.sent.size());
    TEST_ASSERT_EQUAL_INT(static_cast<int>(GatewayOtaSender::PollResult::Idle),
                          static_cast<int>(sender.poll(now + 5000)));
}

void test_gateway_ota_duplicate_and_out_of_order_ack_ignored() {
    FakeSource source;
    source.data.assign(20, 0x11);
    FakeTransport transport;
    GatewayOtaSender sender(source, transport);
    const uint8_t mac[6] = {1, 2, 3, 4, 5, 6};
    uint8_t sha[32] = {};
    TEST_ASSERT_TRUE(sender.begin(4, mac, 20, sha, 0));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(GatewayOtaSender::AckResult::Advanced),
                          static_cast<int>(sender.onAck(makeAck(0, 0), mac, 10)));
    TEST_ASSERT_EQUAL_size_t(2, transport.sent.size());
    TEST_ASSERT_EQUAL_HEX16(1, transport.sent.back().frame.seq);

    // Повтор ACK на Begin (seq=0) и ACK на ещё не отправленный Data(seq=2) игнорируются.
    TEST_ASSERT_EQUAL_INT(static_cast<int>(GatewayOtaSender::AckResult::Ignored),
                          static_cast<int>(sender.onAck(makeAck(0, 0), mac, 11)));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(GatewayOtaSender::AckResult::Ignored),
                          static_cast<int>(sender.onAck(makeAck(2, 0), mac, 12)));
    TEST_ASSERT_EQUAL_size_t(2, transport.sent.size());
    TEST_ASSERT_TRUE(sender.waitAck());
    TEST_ASSERT_EQUAL_HEX16(1, sender.frame().seq);

    // Успешный ACK на Data(1) переводит на Data(2).
    TEST_ASSERT_EQUAL_INT(static_cast<int>(GatewayOtaSender::AckResult::Advanced),
                          static_cast<int>(sender.onAck(makeAck(1, 0), mac, 13)));
    TEST_ASSERT_EQUAL_size_t(3, transport.sent.size());
    TEST_ASSERT_EQUAL_HEX16(2, transport.sent.back().frame.seq);
    TEST_ASSERT_EQUAL_UINT32(20, sender.sent());
    // Повтор ACK на Data(1) снова игнорируется.
    TEST_ASSERT_EQUAL_INT(static_cast<int>(GatewayOtaSender::AckResult::Ignored),
                          static_cast<int>(sender.onAck(makeAck(1, 0), mac, 14)));
    TEST_ASSERT_EQUAL_size_t(3, transport.sent.size());
}

void test_gateway_ota_progress_threshold() {
    constexpr size_t kSize = 131072 + 64;
    FakeSource source;
    source.data.assign(kSize, 0x33);
    FakeTransport transport;
    GatewayOtaSender sender(source, transport);
    const uint8_t mac[6] = {1, 2, 3, 4, 5, 6};
    uint8_t sha[32] = {};
    TEST_ASSERT_TRUE(sender.begin(1, mac, static_cast<uint32_t>(kSize), sha, 0));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(GatewayOtaSender::AckResult::Advanced),
                          static_cast<int>(sender.onAck(makeAck(0, 0), mac, 1)));
    uint16_t expectedSeq = 1;
    bool sawFirstProgress = false;
    // Подтверждаем все Data-кадры, пока не завершится OtaEnd.
    while (sender.active()) {
        const Frame current = sender.frame();
        if (current.type == MsgType::OtaEnd) {
            TEST_ASSERT_EQUAL_INT(static_cast<int>(GatewayOtaSender::AckResult::Completed),
                                  static_cast<int>(sender.onAck(makeAck(current.seq, 0), mac, 2)));
            break;
        }
        TEST_ASSERT_EQUAL_HEX16(expectedSeq, current.seq);
        TEST_ASSERT_EQUAL_INT(static_cast<int>(GatewayOtaSender::AckResult::Advanced),
                              static_cast<int>(sender.onAck(makeAck(current.seq, 0), mac, 2)));
        const uint32_t progress = sender.takeProgress();
        if (progress != 0) {
            TEST_ASSERT_FALSE(sawFirstProgress);
            TEST_ASSERT_EQUAL_UINT32(131072, progress);
            sawFirstProgress = true;
        }
        ++expectedSeq;
        // Защита от зависания теста.
        TEST_ASSERT_LESS_THAN(3000, static_cast<int>(expectedSeq));
    }
    TEST_ASSERT_TRUE(sawFirstProgress);
    TEST_ASSERT_EQUAL_UINT32(static_cast<uint32_t>(kSize), sender.sent());
}

void test_gateway_ota_abort() {
    FakeSource source;
    source.data.assign(10, 1);
    FakeTransport transport;
    GatewayOtaSender sender(source, transport);
    const uint8_t mac[6] = {1, 2, 3, 4, 5, 6};
    uint8_t sha[32] = {};
    TEST_ASSERT_TRUE(sender.begin(1, mac, 10, sha, 100));
    sender.abort();
    TEST_ASSERT_FALSE(sender.active());
    TEST_ASSERT_FALSE(sender.waitAck());
    TEST_ASSERT_EQUAL_INT(static_cast<int>(GatewayOtaSender::AckResult::Ignored),
                          static_cast<int>(sender.onAck(makeAck(0, 0), mac, 200)));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(GatewayOtaSender::PollResult::Idle),
                          static_cast<int>(sender.poll(5000)));
}

// ---------- NodeOtaReceiver ----------

void test_node_ota_full_receive_and_reboot_window() {
    FakeBackend backend;
    NodeOtaReceiver receiver(backend);
    const uint8_t chunk1[4] = {1, 2, 3, 4};
    const uint8_t chunk2[2] = {5, 6};

    TEST_ASSERT_EQUAL_UINT8(0, receiver.handleBegin(makeOtaBegin(10, 6, 0xAB), 100));
    TEST_ASSERT_TRUE(receiver.active());
    TEST_ASSERT_EQUAL_HEX16(11, receiver.nextSeq());
    TEST_ASSERT_EQUAL_UINT32(6, receiver.expectedSize());
    TEST_ASSERT_EQUAL_INT(1, backend.beginCalls);

    TEST_ASSERT_EQUAL_UINT8(0, receiver.handleData(makeOtaData(11, chunk1, 4)));
    TEST_ASSERT_EQUAL_UINT8(0, receiver.handleData(makeOtaData(12, chunk2, 2)));
    TEST_ASSERT_EQUAL_UINT32(6, receiver.written());
    TEST_ASSERT_EQUAL_HEX16(13, receiver.nextSeq());

    const NodeOtaReceiver::EndResult res = receiver.handleEnd(makeOtaEnd(13), 1000);
    TEST_ASSERT_EQUAL_UINT8(0, res.status);
    TEST_ASSERT_TRUE(res.accepted);
    TEST_ASSERT_FALSE(receiver.active());
    TEST_ASSERT_TRUE(receiver.endAcked());
    TEST_ASSERT_TRUE(receiver.rebootPending());
    TEST_ASSERT_EQUAL_HEX16(13, receiver.endSeq());
    TEST_ASSERT_EQUAL_INT(1, backend.finishCalls);
    uint8_t expected[32];
    std::memset(expected, 0xAB, sizeof(expected));
    TEST_ASSERT_EQUAL_MEMORY(expected, backend.lastExpectedHash, 32);
    const std::vector<uint8_t> want = {1, 2, 3, 4, 5, 6};
    TEST_ASSERT_TRUE(backend.data == want);

    // Перезагрузка ровно через 1500 мс, один раз.
    TEST_ASSERT_FALSE(receiver.takeReboot(2499));
    TEST_ASSERT_TRUE(receiver.rebootPending());
    TEST_ASSERT_TRUE(receiver.takeReboot(2500));
    TEST_ASSERT_FALSE(receiver.rebootPending());
    TEST_ASSERT_FALSE(receiver.takeReboot(2501));
    TEST_ASSERT_FALSE(receiver.takeReboot(9999));

    // Повтор OtaEnd с тем же seq подтверждается без повторного finish/reboot.
    const NodeOtaReceiver::EndResult dup = receiver.handleEnd(makeOtaEnd(13), 3000);
    TEST_ASSERT_EQUAL_UINT8(0, dup.status);
    TEST_ASSERT_FALSE(dup.accepted);
    TEST_ASSERT_EQUAL_INT(1, backend.finishCalls);
    TEST_ASSERT_FALSE(receiver.takeReboot(99999));
    // Другой seq при неактивной OTA -> 1.
    const NodeOtaReceiver::EndResult other = receiver.handleEnd(makeOtaEnd(14), 3000);
    TEST_ASSERT_EQUAL_UINT8(1, other.status);
    TEST_ASSERT_FALSE(other.accepted);
}

void test_node_ota_begin_validation_and_backend_errors() {
    FakeBackend backend;
    NodeOtaReceiver receiver(backend);

    // Короткий кадр и size=0 -> статус 2.
    Frame shortBegin = makeOtaBegin(1, 10);
    shortBegin.len = sizeof(OtaBeginPayload) - 1;
    TEST_ASSERT_EQUAL_UINT8(2, receiver.handleBegin(shortBegin, 0));
    TEST_ASSERT_FALSE(receiver.active());
    TEST_ASSERT_EQUAL_UINT8(2, receiver.handleBegin(makeOtaBegin(1, 0), 0));
    TEST_ASSERT_FALSE(receiver.active());

    // Ошибки бэкенда: 3 (нет раздела), 4 (begin failed), 5 (hash init failed).
    for (uint8_t code : {uint8_t(3), uint8_t(4), uint8_t(5)}) {
        backend.beginStatus = code;
        TEST_ASSERT_EQUAL_UINT8(code, receiver.handleBegin(makeOtaBegin(2, 10), 0));
        TEST_ASSERT_FALSE(receiver.active());
    }
    backend.beginStatus = 0;
    TEST_ASSERT_EQUAL_UINT8(0, receiver.handleBegin(makeOtaBegin(5, 10), 0));
    TEST_ASSERT_TRUE(receiver.active());
    TEST_ASSERT_EQUAL_HEX16(6, receiver.nextSeq());
    TEST_ASSERT_EQUAL_UINT32(10, receiver.expectedSize());

    // Новый Begin во время активной OTA сбрасывает старую сессию.
    const int abortBefore = backend.abortCalls;
    TEST_ASSERT_EQUAL_UINT8(0, receiver.handleBegin(makeOtaBegin(20, 4, 0x11), 0));
    TEST_ASSERT_TRUE(receiver.active());
    TEST_ASSERT_EQUAL_HEX16(21, receiver.nextSeq());
    TEST_ASSERT_EQUAL_UINT32(4, receiver.expectedSize());
    TEST_ASSERT_EQUAL_UINT32(0, receiver.written());
    TEST_ASSERT_GREATER_THAN(abortBefore, backend.abortCalls);

    // Невалидный Begin во время активной OTA тоже сбрасывает сессию (как abortNodeOta).
    TEST_ASSERT_EQUAL_UINT8(2, receiver.handleBegin(makeOtaBegin(30, 0), 0));
    TEST_ASSERT_FALSE(receiver.active());
}

void test_node_ota_data_before_begin_duplicates_and_bad_data() {
    FakeBackend backend;
    NodeOtaReceiver receiver(backend);
    const uint8_t bytes[8] = {1, 2, 3, 4, 5, 6, 7, 8};

    TEST_ASSERT_EQUAL_UINT8(1, receiver.handleData(makeOtaData(1, bytes, 2)));

    TEST_ASSERT_EQUAL_UINT8(0, receiver.handleBegin(makeOtaBegin(5, 6), 0));
    TEST_ASSERT_EQUAL_UINT8(0, receiver.handleData(makeOtaData(6, bytes, 4)));
    const int writesAfterFirst = backend.writeCalls;
    // Дубликат предыдущего seq (ACK потерялся) — ACK 0 без повторной записи.
    TEST_ASSERT_EQUAL_UINT8(0, receiver.handleData(makeOtaData(6, bytes, 4)));
    TEST_ASSERT_EQUAL_INT(writesAfterFirst, backend.writeCalls);
    TEST_ASSERT_EQUAL_UINT32(4, receiver.written());
    // Пропуск seq, нулевая длина, слишком длинный блок -> 2.
    TEST_ASSERT_EQUAL_UINT8(2, receiver.handleData(makeOtaData(8, bytes, 2)));
    TEST_ASSERT_EQUAL_UINT8(2, receiver.handleData(makeOtaData(7, bytes, 0)));
    TEST_ASSERT_EQUAL_UINT8(2, receiver.handleData(makeOtaData(7, bytes, FRAME_MAX_PAYLOAD + 1)));
    TEST_ASSERT_EQUAL_INT(writesAfterFirst, backend.writeCalls);
    // Валидный следующий блок.
    TEST_ASSERT_EQUAL_UINT8(0, receiver.handleData(makeOtaData(7, bytes + 4, 2)));
    TEST_ASSERT_EQUAL_UINT32(6, receiver.written());
    TEST_ASSERT_EQUAL_INT(writesAfterFirst + 1, backend.writeCalls);
    // Дубликат предыдущего (7) при nextSeq=8 -> ACK 0 без записи.
    TEST_ASSERT_EQUAL_UINT8(0, receiver.handleData(makeOtaData(7, bytes, 2)));
    TEST_ASSERT_EQUAL_INT(writesAfterFirst + 1, backend.writeCalls);
}

void test_node_ota_write_failure_aborts() {
    FakeBackend backend;
    NodeOtaReceiver receiver(backend);
    const uint8_t bytes[4] = {1, 2, 3, 4};
    TEST_ASSERT_EQUAL_UINT8(0, receiver.handleBegin(makeOtaBegin(1, 8), 0));
    backend.writeOk = false;
    TEST_ASSERT_EQUAL_UINT8(5, receiver.handleData(makeOtaData(2, bytes, 4)));
    TEST_ASSERT_FALSE(receiver.active());
    TEST_ASSERT_EQUAL_UINT32(0, receiver.written());
    TEST_ASSERT_EQUAL_HEX16(0, receiver.nextSeq());
    // После сброса data снова даёт статус 1.
    TEST_ASSERT_EQUAL_UINT8(1, receiver.handleData(makeOtaData(2, bytes, 4)));
}

void test_node_ota_end_size_mismatch_and_finish_failures() {
    FakeBackend backend;
    NodeOtaReceiver receiver(backend);
    const uint8_t bytes[8] = {1, 2, 3, 4, 5, 6, 7, 8};

    // Размер не совпал: begin 10, записали 4, End -> 6 + сброс.
    TEST_ASSERT_EQUAL_UINT8(0, receiver.handleBegin(makeOtaBegin(1, 10), 0));
    TEST_ASSERT_EQUAL_UINT8(0, receiver.handleData(makeOtaData(2, bytes, 4)));
    NodeOtaReceiver::EndResult res = receiver.handleEnd(makeOtaEnd(3), 100);
    TEST_ASSERT_EQUAL_UINT8(6, res.status);
    TEST_ASSERT_FALSE(res.accepted);
    TEST_ASSERT_FALSE(receiver.active());
    TEST_ASSERT_FALSE(receiver.endAcked());
    TEST_ASSERT_EQUAL_INT(0, backend.finishCalls);

    // Неверный SHA-256 (backend.finish -> 6): сброс и статус 6.
    TEST_ASSERT_EQUAL_UINT8(0, receiver.handleBegin(makeOtaBegin(10, 4), 0));
    TEST_ASSERT_EQUAL_UINT8(0, receiver.handleData(makeOtaData(11, bytes, 4)));
    backend.finishStatus = 6;
    res = receiver.handleEnd(makeOtaEnd(12), 200);
    TEST_ASSERT_EQUAL_UINT8(6, res.status);
    TEST_ASSERT_FALSE(res.accepted);
    TEST_ASSERT_FALSE(receiver.active());
    TEST_ASSERT_FALSE(receiver.endAcked());
    TEST_ASSERT_EQUAL_INT(1, backend.finishCalls);

    // Ошибка esp_ota_end/set_boot (backend.finish -> 5): не accepted, без reboot.
    TEST_ASSERT_EQUAL_UINT8(0, receiver.handleBegin(makeOtaBegin(20, 4), 0));
    TEST_ASSERT_EQUAL_UINT8(0, receiver.handleData(makeOtaData(21, bytes, 4)));
    backend.finishStatus = 5;
    res = receiver.handleEnd(makeOtaEnd(22), 300);
    TEST_ASSERT_EQUAL_UINT8(5, res.status);
    TEST_ASSERT_FALSE(res.accepted);
    TEST_ASSERT_FALSE(receiver.active());
    TEST_ASSERT_FALSE(receiver.endAcked());
    TEST_ASSERT_FALSE(receiver.takeReboot(99999));
    // Повторный End после ошибки -> 1 (образ не принят).
    TEST_ASSERT_EQUAL_UINT8(1, receiver.handleEnd(makeOtaEnd(22), 400).status);
}

void test_node_ota_abort_clears_state() {
    FakeBackend backend;
    NodeOtaReceiver receiver(backend);
    const uint8_t bytes[2] = {1, 2};
    TEST_ASSERT_EQUAL_UINT8(0, receiver.handleBegin(makeOtaBegin(1, 4), 0));
    TEST_ASSERT_EQUAL_UINT8(0, receiver.handleData(makeOtaData(2, bytes, 2)));
    TEST_ASSERT_TRUE(receiver.active());
    receiver.abort();
    TEST_ASSERT_FALSE(receiver.active());
    TEST_ASSERT_FALSE(receiver.endAcked());
    TEST_ASSERT_EQUAL_UINT32(0, receiver.written());
    TEST_ASSERT_EQUAL_HEX16(0, receiver.nextSeq());
    TEST_ASSERT_EQUAL_UINT8(1, receiver.handleData(makeOtaData(3, bytes, 2)));
    TEST_ASSERT_EQUAL_UINT8(1, receiver.handleEnd(makeOtaEnd(4), 100).status);
}

void test_node_ota_seq_wrap() {
    FakeBackend backend;
    NodeOtaReceiver receiver(backend);
    const uint8_t bytes[2] = {0xAA, 0xBB};
    TEST_ASSERT_EQUAL_UINT8(0, receiver.handleBegin(makeOtaBegin(65535, 2), 0));
    TEST_ASSERT_EQUAL_HEX16(0, receiver.nextSeq());
    TEST_ASSERT_EQUAL_UINT8(0, receiver.handleData(makeOtaData(0, bytes, 2)));
    TEST_ASSERT_EQUAL_HEX16(1, receiver.nextSeq());
    TEST_ASSERT_EQUAL_UINT32(2, receiver.written());
    const NodeOtaReceiver::EndResult res = receiver.handleEnd(makeOtaEnd(1), 500);
    TEST_ASSERT_EQUAL_UINT8(0, res.status);
    TEST_ASSERT_TRUE(res.accepted);
}

}  // namespace

void setUp(void) {}
void tearDown(void) {}

int main(int argc, char** argv) {
    (void)argc;
    (void)argv;
    UNITY_BEGIN();
    RUN_TEST(test_gateway_ota_full_transfer);
    RUN_TEST(test_gateway_ota_exact_multiple_of_64);
    RUN_TEST(test_gateway_ota_begin_rejected_when_active);
    RUN_TEST(test_gateway_ota_ignores_wrong_ack_and_aborts_on_error_status);
    RUN_TEST(test_gateway_ota_retries_and_timeout);
    RUN_TEST(test_gateway_ota_duplicate_and_out_of_order_ack_ignored);
    RUN_TEST(test_gateway_ota_progress_threshold);
    RUN_TEST(test_gateway_ota_abort);
    RUN_TEST(test_node_ota_full_receive_and_reboot_window);
    RUN_TEST(test_node_ota_begin_validation_and_backend_errors);
    RUN_TEST(test_node_ota_data_before_begin_duplicates_and_bad_data);
    RUN_TEST(test_node_ota_write_failure_aborts);
    RUN_TEST(test_node_ota_end_size_mismatch_and_finish_failures);
    RUN_TEST(test_node_ota_abort_clears_state);
    RUN_TEST(test_node_ota_seq_wrap);
    return UNITY_END();
}
