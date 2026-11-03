cmake_minimum_required(VERSION 3.16)

include($ENV{PICO_SDK_PATH}/external/pico_sdk_import.cmake)

project(wake_on_lan_gateway LANGUAGES C CXX ASM)

set(CMAKE_C_STANDARD 17)
set(CMAKE_CXX_STANDARD 23)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

pico_sdk_init()

add_executable(firmware
    src/main.cpp
    src/tls_time.cpp
)

if (EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/include/config.hpp")
    message(FATAL_ERROR "include/config.hpp must not exist in the source tree; run scripts/generate_config.py to produce build/generated/config.hpp")
endif()
set(FIRMWARE_CA_FILE "${CMAKE_CURRENT_SOURCE_DIR}/secrets/ca.crt" CACHE FILEPATH "Local CA certificate")
file(READ "${FIRMWARE_CA_FILE}" FIRMWARE_CA_PEM)
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${FIRMWARE_CA_FILE}")
configure_file(cmake/ca_cert.hpp.in generated/ca_cert.hpp @ONLY)

target_include_directories(firmware PRIVATE include ${CMAKE_CURRENT_BINARY_DIR}/generated)

target_link_libraries(firmware
    pico_stdlib
    pico_cyw43_arch_lwip_poll
    pico_lwip_mqtt
    pico_lwip_sntp
    pico_mbedtls
    pico_lwip_mbedtls
)

pico_enable_stdio_usb(firmware 1)
pico_enable_stdio_uart(firmware 1)

pico_add_extra_outputs(firmware)
