idf_component_register(SRCS "offline_main.cpp"
                       INCLUDE_DIRS "../../main"
                       PRIV_REQUIRES esp_timer esp_driver_gpio esp_driver_uart esp_hw_support)
