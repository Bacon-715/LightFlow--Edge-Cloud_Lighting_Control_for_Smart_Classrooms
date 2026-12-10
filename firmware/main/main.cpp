// ==========================================
// ESP32-S3 智慧教室灯光控制系统
// WiFi AP + HTTP Server + TCP Server + GPIO LED
// ==========================================

#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/semphr.h"
#include "esp_system.h"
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

// ===================== GPIO / LED State =====================

// GPIO pin mapping: lamp 1-6 -> ESP32-S3 GPIO 1-6
static const int LED_GPIO_MAP[6] = {1, 2, 3, 4, 5, 6};

struct LedState {
    bool  lampStates[6];        // LED 1-6 on/off
    int   areaPeople[4];        // people count: [1]=left, [2]=mid, [3]=right
    bool  manualMode;           // Keep lamp states while processing occupancy updates.
    int   occupiedArea;         // 1-3 = which area has people
    int   lightLevel;           // ambient light (simulated, 0-2)
};
static LedState g_st = {
    {false, false, false, false, false, false},
    {0, 0, 0, 0},
    false, 0, 1
};
static SemaphoreHandle_t g_mutex = NULL;

static void gpio_write_safe(int gpio, bool on) {
    gpio_set_level((gpio_num_t)gpio, on ? 1 : 0);
}

void led_init_all() {
    for (int i = 0; i < 6; i++) {
        int gpio = LED_GPIO_MAP[i];
        gpio_config_t cfg = {
            .pin_bit_mask = (1ULL << gpio),
            .mode         = GPIO_MODE_OUTPUT,
            .pull_up_en   = GPIO_PULLUP_DISABLE,
            .pull_down_en = GPIO_PULLDOWN_DISABLE,
            .intr_type    = GPIO_INTR_DISABLE,
        };
        gpio_config(&cfg);
        gpio_write_safe(gpio, false);
    }
}

void led_self_test() {
    // Blink each LED once to confirm wiring
    for (int i = 0; i < 6; i++) {
        gpio_write_safe(LED_GPIO_MAP[i], true);
        vTaskDelay(pdMS_TO_TICKS(200));
        gpio_write_safe(LED_GPIO_MAP[i], false);
        vTaskDelay(pdMS_TO_TICKS(100));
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

static void all_leds_off() {
    for (int i = 1; i <= 6; i++) set_led(i, false);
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
    esp_netif_init();
    esp_event_loop_create_default();
    esp_netif_create_default_wifi_ap();

    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    esp_wifi_init(&cfg);

    esp_event_handler_instance_register(WIFI_EVENT, ESP_EVENT_ANY_ID,
                                        &wifi_event_handler, NULL, NULL);

    wifi_config_t ap_cfg = {};
    strcpy((char *)ap_cfg.ap.ssid, "SmartLight");
    ap_cfg.ap.ssid_len = strlen("SmartLight");
    ap_cfg.ap.channel = 1;
    ap_cfg.ap.authmode = WIFI_AUTH_OPEN;
    ap_cfg.ap.max_connection = 4;

    esp_wifi_set_mode(WIFI_MODE_AP);
    esp_wifi_set_config(WIFI_IF_AP, &ap_cfg);
    esp_wifi_start();

    ESP_LOGI(TAG, "WiFi AP started: SSID=SmartLight, IP=192.168.4.1");
}

// ===================== HTTP Helpers =====================

static void add_cors(httpd_req_t *req) {
    httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
}

static esp_err_t send_json(httpd_req_t *req, const char *json) {
    add_cors(req);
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
    size_t len = display_html_end - display_html_start;
    httpd_resp_send(req, (const char *)display_html_start, len);
    return ESP_OK;
}

static esp_err_t h_status(httpd_req_t *req) {
    char json[512];
    xSemaphoreTake(g_mutex, portMAX_DELAY);
    snprintf(json, sizeof(json),
        "{\"1\":%s,\"2\":%s,\"3\":%s,\"4\":%s,\"5\":%s,\"6\":%s,"
        "\"occupiedArea\":%d,\"peopleCount\":[%d,%d,%d],"
        "\"lightLevel\":%d,\"manualMode\":%s}",
        g_st.lampStates[0] ? "true" : "false",
        g_st.lampStates[1] ? "true" : "false",
        g_st.lampStates[2] ? "true" : "false",
        g_st.lampStates[3] ? "true" : "false",
        g_st.lampStates[4] ? "true" : "false",
        g_st.lampStates[5] ? "true" : "false",
        g_st.occupiedArea,
        g_st.areaPeople[1], g_st.areaPeople[2], g_st.areaPeople[3],
        g_st.lightLevel,
        g_st.manualMode ? "true" : "false");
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
    int lamp = atoi(lamp_str);
    if (lamp < 1 || lamp > 6) return send_json(req, "{\"error\":\"lamp must be 1-6\"}");
    if (strcmp(cmd, "on") != 0 && strcmp(cmd, "off") != 0) {
        return send_json(req, "{\"error\":\"cmd must be on or off\"}");
    }

    xSemaphoreTake(g_mutex, portMAX_DELAY);
    if (!g_st.manualMode) {
        xSemaphoreGive(g_mutex);
        return send_json(req, "{\"error\":\"switch to manual mode first\"}");
    }
    bool on = (strcmp(cmd, "on") == 0);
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
    for (int i = 1; i <= 6; i++) set_led(i, on);
    xSemaphoreGive(g_mutex);
    return send_json(req, "{\"success\":true}");
}

static esp_err_t h_mode(httpd_req_t *req) {
    const char *uri = req->uri;
    xSemaphoreTake(g_mutex, portMAX_DELAY);
    if (strstr(uri, "/manual")) {
        g_st.manualMode = true;
        xSemaphoreGive(g_mutex);
        return send_json(req, "{\"mode\":\"manual\"}");
    } else {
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
    httpd_start(&g_httpd, &cfg);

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
        httpd_register_uri_handler(g_httpd, &uris[i]);
    }
    ESP_LOGI(TAG, "HTTP server started on port 80");
}

// ===================== TCP Server (port 8888) =====================

void handle_people_count(int left, int mid, int right) {
    xSemaphoreTake(g_mutex, portMAX_DELAY);

    g_st.areaPeople[1] = left;
    g_st.areaPeople[2] = mid;
    g_st.areaPeople[3] = right;

    // Keep occupancy visible when manual mode owns the lamp state.
    if (!g_st.manualMode) {
        for (int a = 1; a <= 3; a++) {
            set_area_leds(a, g_st.areaPeople[a] > 0);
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

    xSemaphoreGive(g_mutex);
    ESP_LOGI(TAG, "People: L=%d M=%d R=%d → occupiedArea=%d", left, mid, right, maxArea);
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
    listen(sock, 3);
    ESP_LOGI(TAG, "TCP server listening on port 8888");

    while (1) {
        struct sockaddr_in cli = {};
        socklen_t cliLen = sizeof(cli);
        int client = accept(sock, (struct sockaddr *)&cli, &cliLen);
        if (client < 0) { vTaskDelay(pdMS_TO_TICKS(100)); continue; }

        char buf[128] = {};
        int n = recv(client, buf, sizeof(buf) - 1, 0);
        close(client);
        if (n <= 0) continue;

        buf[n] = '\0';
        // Parse "people L M R"
        char cmd[16] = {};
        int l = 0, m = 0, r = 0;
        if (sscanf(buf, "%15s %d %d %d", cmd, &l, &m, &r) >= 4) {
            if (strcmp(cmd, "people") == 0) {
                handle_people_count(l, m, r);
            }
        } else if (strncmp(buf, "area 0", 6) == 0) {
            // Legacy "area 0 count 0" → turn all off
            xSemaphoreTake(g_mutex, portMAX_DELAY);
            if (!g_st.manualMode) all_leds_off();
            xSemaphoreGive(g_mutex);
        }
    }
}

// ===================== Main =====================

extern "C" void app_main() {
    // Init NVS
    esp_err_t ret = nvs_flash_init();
    if (ret == ESP_ERR_NVS_NO_FREE_PAGES || ret == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        nvs_flash_erase();
        nvs_flash_init();
    }

    // Init mutex
    g_mutex = xSemaphoreCreateMutex();

    // Init GPIO LEDs
    led_init_all();
    led_self_test();   // quick blink test
    ESP_LOGI(TAG, "GPIO LEDs initialized (GPIO 1-6)");

    // Start WiFi AP
    wifi_init_ap();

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
