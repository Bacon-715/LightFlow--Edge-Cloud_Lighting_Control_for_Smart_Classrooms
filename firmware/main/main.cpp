// ==========================================
// ESP32-S3 智慧教室灯光控制系统
// WiFi AP + HTTP Server + TCP Server + GPIO LED
// ==========================================

#include <stdio.h>
#include <errno.h>
#include <string.h>
#include <stdlib.h>
#include <unistd.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/semphr.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "esp_random.h"
#include "protocol.hpp"
#include "spatial.hpp"
#include "esp_app_desc.h"
#include "esp_wifi.h"
#include "esp_event.h"
#include "esp_log.h"
#include "nvs_flash.h"
#include "esp_netif.h"
#include "esp_http_server.h"
#include "esp_mac.h"
#include <driver/gpio.h>

// Embedded display.html (from EMBED_TXTFILES)
extern const uint8_t display_html_start[] asm("_binary_display_html_start");
extern const uint8_t display_html_end[]   asm("_binary_display_html_end");

static const char *TAG = "SmartLight";
static lf3::Gate gate;
static lf4::Frame spatial;
static int active_protocol = 0;
static uint64_t uptime_ms() { return (uint64_t)esp_timer_get_time() / 1000; }

// ===================== GPIO / LED State =====================

// GPIO pin mapping: lamp 1-6 -> ESP32-S3 GPIO 1-6
static const int LED_GPIO_MAP[6] = {1, 2, 3, 4, 5, 6};

struct LedState {
    bool  lampStates[6];        // LED 1-6 on/off
    int   areaPeople[4];        // [1]=front, [2]=middle, [3]=back
    bool  manualMode;           // Keep lamp states while processing occupancy updates.
    int   occupiedArea;         // Most populated area (first on ties), or 0 when empty.
    int   lightLevel;           // ambient light (simulated, 0-2)
};
static LedState g_st = {
    {false, false, false, false, false, false},
    {0, 0, 0, 0},
    false, 0, 1
};
static SemaphoreHandle_t g_mutex = NULL;

static void gpio_write_safe(int gpio, bool on) {
    ESP_ERROR_CHECK(gpio_set_level((gpio_num_t)gpio, on ? 1 : 0));
}

void led_init_all() {
    for (int i = 0; i < 6; i++) {
        int gpio = LED_GPIO_MAP[i];
        gpio_config_t cfg = {
            .pin_bit_mask = (1ULL << gpio),
            .mode         = GPIO_MODE_INPUT_OUTPUT,
            .pull_up_en   = GPIO_PULLUP_DISABLE,
            .pull_down_en = GPIO_PULLDOWN_DISABLE,
            .intr_type    = GPIO_INTR_DISABLE,
        };
        ESP_ERROR_CHECK(gpio_config(&cfg));
        gpio_write_safe(gpio, false);
    }
}

void led_self_test() {
    // Sample the pad, not the requested state. This cannot verify an external load.
    for (int i = 0; i < 6; i++) {
        gpio_num_t pin = (gpio_num_t)LED_GPIO_MAP[i];
        gpio_write_safe(pin, true);
        vTaskDelay(pdMS_TO_TICKS(200));
        int high = gpio_get_level(pin);
        gpio_write_safe(pin, false);
        vTaskDelay(pdMS_TO_TICKS(100));
        int low = gpio_get_level(pin);
        ESP_LOGI(TAG, "GPIO %d readback HIGH=%d LOW=%d %s", (int)pin, high, low,
                 (high == 1 && low == 0) ? "PASS" : "FAIL");
    }
}

static void set_led(int lampNum, bool on) {
    if (lampNum < 1 || lampNum > 6) return;
    int idx = lampNum - 1;
    if (g_st.lampStates[idx] == on) return;  // debounce
    g_st.lampStates[idx] = on;
    gpio_write_safe(LED_GPIO_MAP[idx], on);
}

static void set_area_leds(int area, bool on) {
    if (area < 1 || area > 3) return;
    int base = (area - 1) * 2;
    set_led(base + 1, on);
    set_led(base + 2, on);
}

// ===================== WiFi AP =====================

static void wifi_event_handler(void *arg, esp_event_base_t base,
                               int32_t id, void *data) {
    if (base == WIFI_EVENT && id == WIFI_EVENT_AP_STACONNECTED) {
        wifi_event_ap_staconnected_t *e = (wifi_event_ap_staconnected_t *)data;
        ESP_LOGI(TAG, "Station " MACSTR " joined, AID=%d", MAC2STR(e->mac), e->aid);
    } else if (base == WIFI_EVENT && id == WIFI_EVENT_AP_STADISCONNECTED) {
        wifi_event_ap_stadisconnected_t *e = (wifi_event_ap_stadisconnected_t *)data;
        ESP_LOGI(TAG, "Station " MACSTR " left, AID=%d", MAC2STR(e->mac), e->aid);
    }
}

void wifi_init_ap() {
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    esp_netif_create_default_wifi_ap();

    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&cfg));
    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));

    esp_event_handler_instance_register(WIFI_EVENT, ESP_EVENT_ANY_ID,
                                        &wifi_event_handler, NULL, NULL);

    wifi_config_t ap_cfg = {};
    strcpy((char *)ap_cfg.ap.ssid, "SmartLight");
    ap_cfg.ap.ssid_len = strlen("SmartLight");
    ap_cfg.ap.channel = 1;
    ap_cfg.ap.authmode = WIFI_AUTH_OPEN;
    ap_cfg.ap.max_connection = 4;

    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_AP));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_AP, &ap_cfg));
    ESP_ERROR_CHECK(esp_wifi_start());
    uint8_t ap_mac[6];
    ESP_ERROR_CHECK(esp_wifi_get_mac(WIFI_IF_AP, ap_mac));
    ESP_LOGI(TAG, "AP BSSID " MACSTR, MAC2STR(ap_mac));

    ESP_LOGI(TAG, "WiFi AP started: SSID=SmartLight, IP=192.168.4.1");
}

// ===================== HTTP Helpers =====================

static void add_cors(httpd_req_t *req) {
    httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
}

static esp_err_t send_json(httpd_req_t *req, const char *json) {
    add_cors(req);
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    httpd_resp_set_type(req, "application/json");
    httpd_resp_send(req, json, strlen(json));
    return ESP_OK;
}

// ===================== HTTP Handlers =====================

static esp_err_t h_root(httpd_req_t *req) {
    add_cors(req);
    httpd_resp_set_status(req, "302 Found");
    httpd_resp_set_hdr(req, "Location", "/display.html");
    httpd_resp_send(req, NULL, 0);
    return ESP_OK;
}

static esp_err_t h_display(httpd_req_t *req) {
    add_cors(req);
    httpd_resp_set_type(req, "text/html");
    size_t len = display_html_end - display_html_start - 1; // EMBED_TXTFILES includes NUL
    httpd_resp_send(req, (const char *)display_html_start, len);
    return ESP_OK;
}

static esp_err_t h_status(httpd_req_t *req) {
    char json[640];
    xSemaphoreTake(g_mutex, portMAX_DELAY);
    const uint64_t now = uptime_ms();
    int levels[6];
    for (int i = 0; i < 6; ++i) levels[i] = gpio_get_level((gpio_num_t)LED_GPIO_MAP[i]);
    char counts[40]={},map[24]={};
    if(active_protocol==4){
        for(int k=0;k<spatial.n;k++){
            size_t n=strlen(counts);
            snprintf(counts+n,sizeof(counts)-n,"%s%d",k?",":"",spatial.counts[k]);
        }
        for(int k=0;k<spatial.c;k++){
            size_t n=strlen(map);
            snprintf(map+n,sizeof(map)-n,"%s%d",k?",":"",spatial.mapping[k]);
        }
    }else{
        snprintf(counts,sizeof(counts),"%d,%d,%d",g_st.areaPeople[1],g_st.areaPeople[2],g_st.areaPeople[3]);
    }
    snprintf(json, sizeof(json),
        "{\"1\":%s,\"2\":%s,\"3\":%s,\"4\":%s,\"5\":%s,\"6\":%s,"
        "\"occupiedArea\":%d,\"peopleCount\":[%s],\"channelZone\":[%s],\"capacity\":6,\"protocol\":%d,"
        "\"lightLevel\":%d,\"manualMode\":%s,\"firmware\":\"%s\","
        "\"gpioLevels\":[%d,%d,%d,%d,%d,%d],"
        "\"epoch\":%u,\"seq\":%u,\"uptimeMs\":%llu,\"link\":\"%s\"}",
        g_st.lampStates[0] ? "true" : "false",
        g_st.lampStates[1] ? "true" : "false",
        g_st.lampStates[2] ? "true" : "false",
        g_st.lampStates[3] ? "true" : "false",
        g_st.lampStates[4] ? "true" : "false",
        g_st.lampStates[5] ? "true" : "false",
        g_st.occupiedArea,
        counts, map, active_protocol,
        g_st.lightLevel,
        g_st.manualMode ? "true" : "false", esp_app_get_description()->version,
        levels[0], levels[1], levels[2], levels[3], levels[4], levels[5],
        (unsigned)gate.epoch, (unsigned)gate.seq, (unsigned long long)now, gate.link(now));
    xSemaphoreGive(g_mutex);
    return send_json(req, json);
}

static esp_err_t h_stats(httpd_req_t *req) {
    xSemaphoreTake(g_mutex, portMAX_DELAY);
    int onCount = 0;
    for (int i = 0; i < 6; i++) if (g_st.lampStates[i]) onCount++;
    float saved = (6 - onCount) / 6.0f * 100.0f;
    xSemaphoreGive(g_mutex);

    char json[128];
    snprintf(json, sizeof(json),
        "{\"savedPercent\":%.1f,\"totalOnSeconds\":0,\"actualWh\":0.00}", saved);
    return send_json(req, json);
}

static esp_err_t h_control(httpd_req_t *req) {
    char qbuf[64] = {};
    char lamp_str[8] = {}, cmd[8] = {};
    if (httpd_req_get_url_query_str(req, qbuf, sizeof(qbuf)) != ESP_OK ||
        httpd_query_key_value(qbuf, "lamp", lamp_str, sizeof(lamp_str)) != ESP_OK ||
        httpd_query_key_value(qbuf, "cmd", cmd, sizeof(cmd)) != ESP_OK) {
        return send_json(req, "{\"error\":\"missing lamp/cmd params\"}");
    }
    if (strlen(lamp_str) != 1 || lamp_str[0] < '1' || lamp_str[0] > '6')
        return send_json(req, "{\"error\":\"lamp must be 1-6\"}");
    int lamp = lamp_str[0] - '0';
    if (strcmp(cmd, "on") != 0 && strcmp(cmd, "off") != 0) {
        return send_json(req, "{\"error\":\"cmd must be on or off\"}");
    }

    xSemaphoreTake(g_mutex, portMAX_DELAY);
    if (!g_st.manualMode) {
        xSemaphoreGive(g_mutex);
        return send_json(req, "{\"error\":\"switch to manual mode first\"}");
    }
    bool on = (strcmp(cmd, "on") == 0);
    gate.rotate();
    set_led(lamp, on);
    xSemaphoreGive(g_mutex);

    return send_json(req, "{\"success\":true}");
}

static esp_err_t h_setall(httpd_req_t *req) {
    char qbuf[64] = {}, cmd[8] = {};
    if (httpd_req_get_url_query_str(req, qbuf, sizeof(qbuf)) != ESP_OK ||
        httpd_query_key_value(qbuf, "cmd", cmd, sizeof(cmd)) != ESP_OK) {
        return send_json(req, "{\"error\":\"missing cmd param\"}");
    }
    if (strcmp(cmd, "on") != 0 && strcmp(cmd, "off") != 0) {
        return send_json(req, "{\"error\":\"cmd must be on or off\"}");
    }
    xSemaphoreTake(g_mutex, portMAX_DELAY);
    if (!g_st.manualMode) {
        xSemaphoreGive(g_mutex);
        return send_json(req, "{\"error\":\"switch to manual mode first\"}");
    }
    bool on = (strcmp(cmd, "on") == 0);
    gate.rotate();
    for (int i = 1; i <= 6; i++) set_led(i, on);
    xSemaphoreGive(g_mutex);
    return send_json(req, "{\"success\":true}");
}

static esp_err_t h_mode(httpd_req_t *req) {
    const char *uri = req->uri;
    xSemaphoreTake(g_mutex, portMAX_DELAY);
    if (strstr(uri, "/manual")) {
        if (!g_st.manualMode) gate.rotate();
        g_st.manualMode = true;
        xSemaphoreGive(g_mutex);
        return send_json(req, "{\"mode\":\"manual\"}");
    } else {
        if (g_st.manualMode) gate.rotate();
        g_st.manualMode = false;
        xSemaphoreGive(g_mutex);
        return send_json(req, "{\"mode\":\"auto\"}");
    }
}

// ===================== HTTP Server =====================

static httpd_handle_t g_httpd = NULL;

void http_server_start() {
    httpd_config_t cfg = HTTPD_DEFAULT_CONFIG();
    cfg.server_port = 80;
    cfg.ctrl_port   = 32768; // avoid conflict
    cfg.lru_purge_enable = true;
    ESP_ERROR_CHECK(httpd_start(&g_httpd, &cfg));

    httpd_uri_t uris[] = {
        {.uri = "/",             .method = HTTP_GET, .handler = h_root,    .user_ctx = NULL},
        {.uri = "/display.html", .method = HTTP_GET, .handler = h_display, .user_ctx = NULL},
        {.uri = "/status",       .method = HTTP_GET, .handler = h_status,  .user_ctx = NULL},
        {.uri = "/stats",        .method = HTTP_GET, .handler = h_stats,   .user_ctx = NULL},
        {.uri = "/control",      .method = HTTP_GET, .handler = h_control, .user_ctx = NULL},
        {.uri = "/setAll",       .method = HTTP_GET, .handler = h_setall,  .user_ctx = NULL},
        {.uri = "/mode/manual",  .method = HTTP_GET, .handler = h_mode,    .user_ctx = NULL},
        {.uri = "/mode/auto",    .method = HTTP_GET, .handler = h_mode,    .user_ctx = NULL},
    };
    for (int i = 0; i < sizeof(uris)/sizeof(uris[0]); i++) {
        ESP_ERROR_CHECK(httpd_register_uri_handler(g_httpd, &uris[i]));
    }
    ESP_LOGI(TAG, "HTTP server started on port 80");
}

// ===================== TCP Server (port 8888) =====================

// Caller holds g_mutex for validation and execution together.
static void handle_people_count(int front, int middle, int back, const bool *lamps) {
    g_st.areaPeople[1] = front;
    g_st.areaPeople[2] = middle;
    g_st.areaPeople[3] = back;

    // Keep occupancy visible when manual mode owns the lamp state.
    if (!g_st.manualMode) {
        if (lamps) {
            for (int i=0; i<6; ++i) set_led(i+1, lamps[i]);
        } else {
            for (int a = 1; a <= 3; a++) set_area_leds(a, g_st.areaPeople[a] > 0);
        }
    }

    // Update occupied area (area with max people)
    int maxArea = 0, maxVal = 0;
    for (int a = 1; a <= 3; a++) {
        if (g_st.areaPeople[a] > maxVal) {
            maxVal = g_st.areaPeople[a];
            maxArea = a;
        }
    }
    g_st.occupiedArea = maxArea;
}

// One ASCII record per connection. FIN terminates the record; a timeout never does.
static bool receive_counts(int client, lf3::Frame &frame, bool &v3, lf4::Frame &v4, bool &is4) {
    int *counts=frame.people;
    struct timeval timeout = {1, 0};
    if (setsockopt(client, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout)) < 0)
        return false;
    char msg[128] = {};
    size_t used = 0;
    while (used < sizeof(msg)) {
        int n = recv(client, msg + used, sizeof(msg) - used, 0);
        if (n < 0) return false;
        if (n == 0) break;
        used += n;
    }
    if (used == 0 || used == sizeof(msg) || memchr(msg, '\0', used)) return false;
    is4 = !strncmp(msg, "V4 ", 3);
    if (!is4 && used>=64) return false;
    if (msg[used - 1] == '\n') msg[--used] = '\0';
    if (used && msg[used - 1] == '\r') msg[--used] = '\0';
    if(is4) return lf4::parse(msg,v4);
    v3 = !strncmp(msg, "V3 ", 3) || !strncmp(msg, "P3 ", 3);
    if (v3) return lf3::parse(msg, frame);
    if (!strcmp(msg, "area 0") || !strcmp(msg, "area 0 count 0")) return true;
    if (strncmp(msg, "people ", 7)) return false;
    const char *p = msg + 7;
    for (int i = 0; i < 3; ++i) {
        if (*p < '0' || *p > '9') return false;
        do {
            counts[i] = 10 * counts[i] + (*p++ - '0');
            if (counts[i] > 100) return false; // max_det in pc/detect.py
        } while (*p >= '0' && *p <= '9');
        if (i < 2 && *p++ != ' ') return false;
    }
    return *p == '\0' && counts[0] + counts[1] + counts[2] <= 100;
}

static void tcp_server_task(void *pv) {
    int sock = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (sock < 0) { ESP_LOGE(TAG, "TCP socket failed"); vTaskDelete(NULL); return; }

    int opt = 1;
    setsockopt(sock, SOL_SOCKET, SO_REUSEADDR, &opt, sizeof(opt));

    struct sockaddr_in addr = {};
    addr.sin_family = AF_INET;
    addr.sin_port   = htons(8888);
    addr.sin_addr.s_addr = htonl(INADDR_ANY);

    if (bind(sock, (struct sockaddr *)&addr, sizeof(addr)) < 0) {
        ESP_LOGE(TAG, "TCP bind failed"); close(sock); vTaskDelete(NULL); return;
    }
    if (listen(sock, 3) < 0) {
        ESP_LOGE(TAG, "TCP listen failed: %d", errno);
        close(sock);
        vTaskDelete(NULL);
        return;
    }
    ESP_LOGI(TAG, "TCP server listening on port 8888");

    int last_accept_error = 0;
    while (1) {
        struct sockaddr_in cli = {};
        socklen_t cliLen = sizeof(cli);
        int client = accept(sock, (struct sockaddr *)&cli, &cliLen);
        if (client < 0) {
            const int code = errno;
            if (code != last_accept_error) ESP_LOGW(TAG, "TCP accept failed: %d", code);
            last_accept_error = code;
            vTaskDelay(pdMS_TO_TICKS(100));
            continue;
        }
        last_accept_error = 0;

        lf3::Frame frame = {};
        bool v3 = false, is4=false;
        lf4::Frame v4{};
        char reply[40] = "ERR\n";
        if (receive_counts(client, frame, v3, v4, is4)) {
            xSemaphoreTake(g_mutex, portMAX_DELAY);
            const uint64_t now = uptime_ms();
            if(is4){
                if((!gate.seq || active_protocol==4) &&
                    lf4::accept(gate,spatial,v4,now,g_st.manualMode,g_st.lampStates)){
                    spatial=v4;
                    active_protocol=4;
                    int max_count=0;
                    g_st.occupiedArea=0;
                    for(int i=0;i<v4.n;++i){
                        if(v4.counts[i]>max_count){
                            max_count=v4.counts[i];
                            g_st.occupiedArea=i+1;
                        }
                    }
                    if(!g_st.manualMode){
                        for(int i=0;i<v4.c;++i) set_led(i+1,v4.mask[i]);
                    }
                    snprintf(reply,sizeof(reply),"OK %u %u\n",(unsigned)gate.epoch,(unsigned)gate.seq);
                }
            } else if (v3 && (!gate.seq || active_protocol==3) && gate.accept(frame, now, g_st.manualMode, g_st.lampStates)) {
                active_protocol=3;
                if (!frame.ping) handle_people_count(frame.people[0],frame.people[1],
                                                      frame.people[2],frame.lamps);
                snprintf(reply,sizeof(reply),"OK %u %u\n",(unsigned)frame.epoch,(unsigned)frame.seq);
            } else if (!v3 && gate.seq == 0) {
                // Once LF3 is active, a timeout alone must not enable legacy immediate-off.
                gate.rotate();
                active_protocol=1;
                handle_people_count(frame.people[0],frame.people[1],frame.people[2],nullptr);
                strcpy(reply, "OK\n");
            }
            xSemaphoreGive(g_mutex);
        }
        send(client, reply, strlen(reply), 0);
        close(client);
    }
}

// ===================== Main =====================

extern "C" void app_main() {
    // Init NVS
    ESP_ERROR_CHECK(nvs_flash_init());

    // Init mutex
    g_mutex = xSemaphoreCreateMutex();
    configASSERT(g_mutex);

    // Init GPIO LEDs
    led_init_all();
    led_self_test();   // quick blink test
    ESP_LOGI(TAG, "GPIO LEDs initialized (GPIO 1-6)");

    // Start WiFi AP
    wifi_init_ap();
    gate.epoch = esp_random() % lf3::max_seq + 1;

    // Start HTTP server
    http_server_start();

    // Start TCP server task
    xTaskCreate(tcp_server_task, "tcp_srv", 4096, NULL, 5, NULL);

    ESP_LOGI(TAG, "=== System Ready ===");
    ESP_LOGI(TAG, "  WiFi: SmartLight (open)");
    ESP_LOGI(TAG, "  HTTP: http://192.168.4.1");
    ESP_LOGI(TAG, "  TCP:  port 8888");

    // Idle loop
    while (1) {
        vTaskDelay(pdMS_TO_TICKS(1000));
    }
}
