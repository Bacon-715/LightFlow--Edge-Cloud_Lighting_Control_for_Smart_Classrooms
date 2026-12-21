// Dedicated ESP-IDF target. No radio, network service, image or cloud dependency.
#include "offline.hpp"
#include "sdkconfig.h"
#include "driver/gpio.h"
#include "driver/uart.h"
#include "esp_log.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

namespace {
constexpr uart_port_t port=UART_NUM_1;
constexpr int tx=CONFIG_LF_UART_TX, rx=CONFIG_LF_UART_RX;
static_assert(tx!=rx && GPIO_IS_VALID_OUTPUT_GPIO(tx) && GPIO_IS_VALID_GPIO(rx));
constexpr gpio_num_t lamps[]={GPIO_NUM_1,GPIO_NUM_2,GPIO_NUM_3,GPIO_NUM_4,GPIO_NUM_5,GPIO_NUM_6};
constexpr char tag[]="LightFlow";
static uint64_t millis(){return (uint64_t)esp_timer_get_time()/1000;}
void init_io(){
    gpio_config_t pins{};
    for(auto pin:lamps) pins.pin_bit_mask|=1ULL<<pin;
    pins.mode=GPIO_MODE_INPUT_OUTPUT;
    ESP_ERROR_CHECK(gpio_config(&pins));
    for(auto pin:lamps) ESP_ERROR_CHECK(gpio_set_level(pin,0));
#if CONFIG_LF_LOCAL_BUTTON
    constexpr int key=CONFIG_LF_BUTTON_GPIO;
    static_assert(GPIO_IS_VALID_GPIO(key) && key!=rx && key!=tx);
    gpio_config_t btn{};
    btn.pin_bit_mask=1ULL<<key;
    btn.mode=GPIO_MODE_INPUT;
    btn.pull_up_en=GPIO_PULLUP_ENABLE;
    ESP_ERROR_CHECK(gpio_config(&btn));
#endif
    uart_config_t cfg{};
    cfg.baud_rate=115200;
    cfg.data_bits=UART_DATA_8_BITS;
    cfg.parity=UART_PARITY_DISABLE;
    cfg.stop_bits=UART_STOP_BITS_1;
    cfg.flow_ctrl=UART_HW_FLOWCTRL_DISABLE;
    cfg.source_clk=UART_SCLK_DEFAULT;
    ESP_ERROR_CHECK(uart_param_config(port,&cfg));
    ESP_ERROR_CHECK(uart_set_pin(port,tx,rx,UART_PIN_NO_CHANGE,UART_PIN_NO_CHANGE));
    ESP_ERROR_CHECK(uart_driver_install(port,2048,0,0,nullptr,0));
}
bool apply(const lf5::Control &ctrl){
    for(int i=0;i<6;i++)
        if(gpio_set_level(lamps[i],ctrl.mask()[i]=='1')!=ESP_OK) return false;
    for(int i=0;i<6;i++)
        if(gpio_get_level(lamps[i])!=(ctrl.mask()[i]=='1')) return false;
    return true;
}
void button(lf5::Control &ctrl,uint64_t now){
#if CONFIG_LF_LOCAL_BUTTON
    static bool raw=false,stable=false;
    static uint64_t changed=0;
    bool level=!gpio_get_level((gpio_num_t)CONFIG_LF_BUTTON_GPIO);
    if(level!=raw){raw=level;changed=now;}
    if(raw!=stable && now-changed>=40){
        stable=raw;
        if(stable){
            // Toggle between forced lighting and automatic control. No forced darkness.
            ctrl.override_all(!ctrl.is_manual(),true);
            if(!apply(ctrl)) ESP_LOGE(tag,"Local GPIO mismatch");
            ESP_LOGI(tag,"manual=%d",ctrl.is_manual());
        }
    }
#else
    (void)ctrl; (void)now;
#endif
}
void reply(const char *body){
    char out[LF5_MAX];
    int n=lf5_pack(out,sizeof(out),body);
    if(n<=0 || uart_write_bytes(port,out,n)!=n) ESP_LOGW(tag,"UART write failed");
}
} // namespace

extern "C" void app_main(){
    init_io();
    lf5::Control ctrl(esp_random(),CONFIG_LF_VACANT_SECONDS*1000u);
    ESP_LOGI(tag,"Offline UART1 115200 8N1 TX=%d RX=%d, delay=%ds",tx,rx,CONFIG_LF_VACANT_SECONDS);
    char line[LF5_MAX],response[LF5_MAX];
    size_t used=0;
    bool discard=false,fresh=false;
    uint64_t last_byte=0;
    for(;;){
        uint8_t block[64];
        int count=uart_read_bytes(port,block,sizeof(block),pdMS_TO_TICKS(20));
        uint64_t now=millis();
        button(ctrl,now);
        if(count<0 || ((used || discard) && now-last_byte>250)){
            ctrl.hold(); used=0; discard=false;
        }
        for(int i=0;i<count;i++){
            last_byte=now;
            if(used>=sizeof(line)-1) discard=true;
            if(!discard) line[used++]=(char)block[i];
            if(block[i]!='\n') continue;
            if(discard || !lf5_unpack(line,used) || !ctrl.process(line,now,response)){
                ctrl.hold();
                reply("N5 INVALID");
            }else if(!apply(ctrl)){
                ctrl.hold();
                reply("N5 GPIO");
            }else reply(response);
            used=0;
            discard=false;
        }
        if(fresh!=ctrl.fresh(now)){
            fresh=!fresh;
            ESP_LOGI(tag,"observation=%s outputs=%s",fresh?"valid":"hold",ctrl.mask());
        }
    }
}
