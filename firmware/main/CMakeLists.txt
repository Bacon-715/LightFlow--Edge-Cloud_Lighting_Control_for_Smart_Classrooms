idf_component_register(SRCS "main.cpp"
                    INCLUDE_DIRS "."
                    EMBED_TXTFILES "display.html"
                    PRIV_REQUIRES nvs_flash esp_netif esp_wifi esp_http_server esp_driver_gpio esp_app_format lwip esp_timer esp_hw_support)
