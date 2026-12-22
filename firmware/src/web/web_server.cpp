// Реализация веб-мастера на esp_http_server.
#ifdef ROLE_GATEWAY

#include "web/web_server.h"

#include <Arduino.h>
#include <esp_http_server.h>
#include <mbedtls/constant_time.h>
#include <SPIFFS.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <freertos/semphr.h>

#include <cstdio>
#include <cerrno>
#include <cstdlib>
#include <cstring>

#include "config.h"
#include "net/registry.h"
#include "web/web_page.h"

bool gatewayOtaRequest(uint8_t nodeId);

namespace ledhub {
namespace {

struct WebCommand {
    uint8_t nodeId = 0;  // 0 = все online-узлы
    CommandPayload cmd{};
};

NodeRegistry* g_registry = nullptr;
CommandHandler g_handler = nullptr;
httpd_handle_t g_server = nullptr;
QueueHandle_t g_queue = nullptr;
SemaphoreHandle_t g_mux = nullptr;
char g_statusJson[WEB_STATUS_JSON_MAX] = "{}";
char g_readBuf[WEB_STATUS_JSON_MAX];
char g_token[64] = {};
const char TOKEN_PLACEHOLDER[] = "__LEDHUB_TOKEN__";

bool parseLong(const char* text, long* out) {
    if (text == nullptr || out == nullptr) {
        return false;
    }
    char* end = nullptr;
    errno = 0;
    const long value = std::strtol(text, &end, 10);
    if (end == text || *end != '\0' || errno == ERANGE) {
        return false;
    }
    *out = value;
    return true;
}

esp_err_t sendJsonError(httpd_req_t* req, const char* status, const char* error) {
    httpd_resp_set_status(req, status);
    httpd_resp_set_type(req, "application/json");
    char buf[96];
    std::snprintf(buf, sizeof(buf), "{\"ok\":false,\"error\":\"%s\"}", error);
    return httpd_resp_sendstr(req, buf);
}

bool tokenMatches(const char* value) {
    if (value == nullptr || g_token[0] == '\0') {
        return false;
    }
    char candidate[sizeof(g_token)] = {};
    const size_t len = std::strlen(value);
    if (len >= sizeof(candidate)) {
        return false;
    }
    std::memcpy(candidate, value, len);
    volatile unsigned char diff = 0;
    for (size_t i = 0; i < sizeof(g_token); ++i) {
        diff |= static_cast<unsigned char>(candidate[i] ^ g_token[i]);
    }
    return diff == 0;
}

bool headerTokenOk(httpd_req_t* req) {
    char value[sizeof(g_token)] = {};
    if (httpd_req_get_hdr_value_str(req, "X-LEDHub-Token", value, sizeof(value)) != ESP_OK) {
        return false;
    }
    return tokenMatches(value);
}

esp_err_t rootGet(httpd_req_t* req) {
    httpd_resp_set_type(req, "text/html; charset=utf-8");
    const char* pos = std::strstr(WEB_PAGE_HTML, TOKEN_PLACEHOLDER);
    if (pos == nullptr) {
        return httpd_resp_send(req, WEB_PAGE_HTML, HTTPD_RESP_USE_STRLEN);
    }
    esp_err_t err = httpd_resp_send_chunk(req, WEB_PAGE_HTML, pos - WEB_PAGE_HTML);
    if (err != ESP_OK) {
        return err;
    }
    err = httpd_resp_sendstr_chunk(req, g_token);
    if (err != ESP_OK) {
        return err;
    }
    err = httpd_resp_sendstr_chunk(req, pos + std::strlen(TOKEN_PLACEHOLDER));
    if (err != ESP_OK) {
        return err;
    }
    return httpd_resp_send_chunk(req, nullptr, 0);
}

esp_err_t stateGet(httpd_req_t* req) {
    if (!headerTokenOk(req)) {
        return sendJsonError(req, "403 Forbidden", "bad token");
    }
    size_t len = 2;
    if (g_mux != nullptr) {
        xSemaphoreTake(g_mux, portMAX_DELAY);
        len = std::strlen(g_statusJson);
        if (len >= sizeof(g_readBuf)) {
            len = sizeof(g_readBuf) - 1;
        }
        std::memcpy(g_readBuf, g_statusJson, len);
        g_readBuf[len] = '\0';
    } else {
        std::memcpy(g_readBuf, "{}", 3);
        len = 2;
    }
    httpd_resp_set_type(req, "application/json");
    const esp_err_t err = httpd_resp_send(req, g_readBuf, len);
    if (g_mux != nullptr) {
        xSemaphoreGive(g_mux);
    }
    return err;
}

esp_err_t cmdGet(httpd_req_t* req) {
    if (!headerTokenOk(req)) {
        return sendJsonError(req, "403 Forbidden", "bad token");
    }
    char query[160];
    if (httpd_req_get_url_query_str(req, query, sizeof(query)) != ESP_OK) {
        return sendJsonError(req, "400 Bad Request", "query required");
    }

    char value[64];

    uint8_t nodeId = 0;
    if (httpd_query_key_value(query, "node", value, sizeof(value)) != ESP_OK) {
        return sendJsonError(req, "400 Bad Request", "node required");
    }
    if (std::strcmp(value, "all") != 0) {
        long id = 0;
        if (!parseLong(value, &id) || id < 1 || id > ESPNOW_MAX_NODES) {
            return sendJsonError(req, "400 Bad Request", "node 1..8|all");
        }
        nodeId = static_cast<uint8_t>(id);
    }

    uint8_t strip = 0;
    if (httpd_query_key_value(query, "strip", value, sizeof(value)) == ESP_OK) {
        long parsed = 0;
        if (!parseLong(value, &parsed) || parsed < 0 || parsed > STRIP_COUNT) {
            char err[24];
            std::snprintf(err, sizeof(err), "strip 0..%d", STRIP_COUNT);
            return sendJsonError(req, "400 Bad Request", err);
        }
        strip = static_cast<uint8_t>(parsed);
    }

    if (httpd_query_key_value(query, "action", value, sizeof(value)) != ESP_OK) {
        return sendJsonError(req, "400 Bad Request", "action required");
    }

    CommandPayload cmd;
    cmd.strip = strip;
    if (std::strcmp(value, "on") == 0) {
        cmd.kind = CmdKind::Power;
        cmd.arg = 1;
    } else if (std::strcmp(value, "off") == 0) {
        cmd.kind = CmdKind::Power;
        cmd.arg = 0;
    } else if (std::strcmp(value, "bri") == 0) {
        if (httpd_query_key_value(query, "value", value, sizeof(value)) != ESP_OK) {
            return sendJsonError(req, "400 Bad Request", "value required");
        }
        long level = 0;
        if (!parseLong(value, &level)) {
            return sendJsonError(req, "400 Bad Request", "value 0..100");
        }
        if (level < 0) level = 0;
        if (level > 100) level = 100;
        cmd.kind = CmdKind::Bright;
        cmd.a = static_cast<uint8_t>(level);
    } else if (std::strcmp(value, "rgb") == 0) {
        cmd.kind = CmdKind::Rgb;
        int channels[3] = {0, 0, 0};
        const char* keys[3] = {"r", "g", "b"};
        for (int i = 0; i < 3; ++i) {
            if (httpd_query_key_value(query, keys[i], value, sizeof(value)) == ESP_OK) {
                long channel = 0;
                if (!parseLong(value, &channel)) {
                    return sendJsonError(req, "400 Bad Request", "r/g/b 0..255");
                }
                if (channel < 0) channel = 0;
                if (channel > 255) channel = 255;
                channels[i] = static_cast<int>(channel);
            }
        }
        cmd.a = static_cast<uint8_t>(channels[0]);
        cmd.b = static_cast<uint8_t>(channels[1]);
        cmd.c = static_cast<uint8_t>(channels[2]);
    } else {
        return sendJsonError(req, "400 Bad Request", "action on|off|bri|rgb");
    }

    const WebCommand item{nodeId, cmd};
    if (g_queue == nullptr || xQueueSend(g_queue, &item, 0) != pdTRUE) {
        return sendJsonError(req, "503 Service Unavailable", "busy");
    }
    httpd_resp_set_type(req, "application/json");
    return httpd_resp_sendstr(req, "{\"ok\":true}");
}

constexpr int WEB_WS_MAX_FD = 16;  // CONFIG_LWIP_MAX_SOCKETS

esp_err_t wsHandler(httpd_req_t* req) {
    httpd_ws_frame_t frame = {};
    if (httpd_ws_recv_frame(req, &frame, 0) != ESP_OK) {
        return ESP_OK;
    }
    if (frame.len > 0 && frame.len <= 128) {
        uint8_t buf[128] = {};
        frame.payload = buf;
        if (httpd_ws_recv_frame(req, &frame, frame.len) != ESP_OK) {
            return ESP_OK;
        }
    }
    return ESP_OK;
}

esp_err_t otaUploadPost(httpd_req_t* req) {
    if (!headerTokenOk(req)) {
        return sendJsonError(req, "403 Forbidden", "bad token");
    }
    constexpr int OTA_MAX_SIZE = 3500000;
    if (req->content_len <= 0) {
        return sendJsonError(req, "400 Bad Request", "empty body");
    }
    if (req->content_len > OTA_MAX_SIZE) {
        return sendJsonError(req, "413 Payload Too Large", "max 3.5MB");
    }
    if (SPIFFS.exists("/node.ota")) {
        SPIFFS.remove("/node.ota");
    }
    const size_t totalBytes = SPIFFS.totalBytes();
    const size_t usedBytes = SPIFFS.usedBytes();
    const size_t freeBytes = totalBytes > usedBytes ? totalBytes - usedBytes : 0;
    if (static_cast<size_t>(req->content_len) > freeBytes) {
        return sendJsonError(req, "507 Insufficient Storage", "not enough spiffs space");
    }
    File file = SPIFFS.open("/node.ota", "w");
    if (!file) {
        return sendJsonError(req, "500 Internal Server Error", "spiffs open");
    }
    uint8_t buf[1024];
    int remaining = req->content_len;
    size_t total = 0;
    size_t lastLog = 0;
    while (remaining > 0) {
        const int want = remaining > static_cast<int>(sizeof(buf)) ? static_cast<int>(sizeof(buf)) : remaining;
        const int got = httpd_req_recv(req, reinterpret_cast<char*>(buf), want);
        if (got == HTTPD_SOCK_ERR_TIMEOUT) {
            continue;
        }
        if (got <= 0) {
            file.close();
            SPIFFS.remove("/node.ota");
            return sendJsonError(req, "400 Bad Request", "recv failed");
        }
        if (file.write(buf, static_cast<size_t>(got)) != static_cast<size_t>(got)) {
            file.close();
            SPIFFS.remove("/node.ota");
            return sendJsonError(req, "500 Internal Server Error", "write failed");
        }
        total += static_cast<size_t>(got);
        remaining -= got;
        if (total - lastLog >= 131072) {
            lastLog = total;
            Serial.printf("[OTA] upload %u/%d\n", static_cast<unsigned>(total), req->content_len);
        }
    }
    file.close();
    Serial.printf("[OTA] uploaded %u bytes\n", static_cast<unsigned>(total));
    char resp[64];
    std::snprintf(resp, sizeof(resp), "{\"ok\":true,\"size\":%u}", static_cast<unsigned>(total));
    httpd_resp_set_type(req, "application/json");
    return httpd_resp_sendstr(req, resp);
}

esp_err_t otaStartPost(httpd_req_t* req) {
    if (!headerTokenOk(req)) {
        return sendJsonError(req, "403 Forbidden", "bad token");
    }
    char query[160];
    if (httpd_req_get_url_query_str(req, query, sizeof(query)) != ESP_OK) {
        return sendJsonError(req, "400 Bad Request", "query required");
    }
    char value[24];
    if (httpd_query_key_value(query, "node", value, sizeof(value)) != ESP_OK) {
        return sendJsonError(req, "400 Bad Request", "node required");
    }
    long id = 0;
    if (!parseLong(value, &id) || id < 1 || id > ESPNOW_MAX_NODES) {
        return sendJsonError(req, "400 Bad Request", "node 1..8");
    }
    if (!gatewayOtaRequest(static_cast<uint8_t>(id))) {
        return sendJsonError(req, "409 Conflict", "ota busy, node offline or no file");
    }
    httpd_resp_set_type(req, "application/json");
    return httpd_resp_sendstr(req, "{\"ok\":true}");
}

}  // namespace

bool webBegin(NodeRegistry* registry, CommandHandler handler, const char* token) {
    std::strncpy(g_token, token != nullptr ? token : "", sizeof(g_token) - 1);
    g_token[sizeof(g_token) - 1] = '\0';
    if (!SPIFFS.begin(true)) {
        Serial.println("[OTA] SPIFFS mount failed");
    }
    g_registry = registry;
    g_handler = handler;
    g_queue = xQueueCreate(WEB_COMMAND_QUEUE_LEN, sizeof(WebCommand));
    g_mux = xSemaphoreCreateMutex();
    if (g_queue == nullptr || g_mux == nullptr) {
        if (g_queue != nullptr) {
            vQueueDelete(g_queue);
            g_queue = nullptr;
        }
        if (g_mux != nullptr) {
            vSemaphoreDelete(g_mux);
            g_mux = nullptr;
        }
        return false;
    }

    httpd_config_t config = HTTPD_DEFAULT_CONFIG();
    config.server_port = WEB_PORT;
    config.max_uri_handlers = 6;
    config.stack_size = 8192;
    config.lru_purge_enable = true;
    if (httpd_start(&g_server, &config) != ESP_OK) {
        g_server = nullptr;
        vQueueDelete(g_queue);
        g_queue = nullptr;
        vSemaphoreDelete(g_mux);
        g_mux = nullptr;
        return false;
    }

    httpd_uri_t root = {};
    root.uri = "/";
    root.method = HTTP_GET;
    root.handler = rootGet;
    httpd_register_uri_handler(g_server, &root);

    httpd_uri_t state = {};
    state.uri = "/api/state";
    state.method = HTTP_GET;
    state.handler = stateGet;
    httpd_register_uri_handler(g_server, &state);

    httpd_uri_t command = {};
    command.uri = "/api/cmd";
    command.method = HTTP_GET;
    command.handler = cmdGet;
    httpd_register_uri_handler(g_server, &command);

    httpd_uri_t ws = {};
    ws.uri = "/ws";
    ws.method = HTTP_GET;
    ws.handler = wsHandler;
    ws.is_websocket = true;
    ws.handle_ws_control_frames = false;
    httpd_register_uri_handler(g_server, &ws);

    httpd_uri_t otaUpload = {};
    otaUpload.uri = "/api/ota";
    otaUpload.method = HTTP_POST;
    otaUpload.handler = otaUploadPost;
    httpd_register_uri_handler(g_server, &otaUpload);

    httpd_uri_t otaStart = {};
    otaStart.uri = "/api/ota/start";
    otaStart.method = HTTP_POST;
    otaStart.handler = otaStartPost;
    httpd_register_uri_handler(g_server, &otaStart);

    return true;
}

bool webReady() {
    return g_server != nullptr;
}

void webPoll() {
    if (g_queue == nullptr) {
        return;
    }
    WebCommand item;
    while (xQueueReceive(g_queue, &item, 0) == pdTRUE) {
        if (g_handler == nullptr) {
            continue;
        }
        if (item.nodeId == 0) {
            if (g_registry == nullptr) {
                continue;
            }
            for (const NodeInfo& node : *g_registry) {
                if (node.online) {
                    g_handler(node.id, item.cmd);
                }
            }
        } else {
            g_handler(item.nodeId, item.cmd);
        }
    }
}

void webSetStatusJson(const char* json) {
    if (json == nullptr || g_mux == nullptr) {
        return;
    }
    xSemaphoreTake(g_mux, portMAX_DELAY);
    std::strncpy(g_statusJson, json, sizeof(g_statusJson) - 1);
    g_statusJson[sizeof(g_statusJson) - 1] = '\0';
    const size_t len = std::strlen(g_statusJson);
    xSemaphoreGive(g_mux);

    if (g_server == nullptr) {
        return;
    }
    httpd_ws_frame_t frame = {};
    frame.type = HTTPD_WS_TYPE_TEXT;
    frame.payload = reinterpret_cast<uint8_t*>(g_statusJson);
    frame.len = len;
    frame.final = true;
    int client_fds[WEB_WS_MAX_FD] = {};
    size_t client_count = WEB_WS_MAX_FD;
    if (httpd_get_client_list(g_server, &client_count, client_fds) != ESP_OK) {
        return;
    }
    for (size_t i = 0; i < client_count; ++i) {
        const int fd = client_fds[i];
        if (httpd_ws_get_fd_info(g_server, fd) == HTTPD_WS_CLIENT_WEBSOCKET) {
            httpd_ws_send_frame_async(g_server, fd, &frame);
        }
    }
}

}  // namespace ledhub

#endif  // ROLE_GATEWAY
