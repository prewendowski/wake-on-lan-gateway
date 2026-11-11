cmake_minimum_required(VERSION 3.16)

set(PICO_BOARD pico2_w CACHE STRING "Pico SDK target board")

if (NOT DEFINED ENV{PICO_SDK_PATH} OR NOT EXISTS "$ENV{PICO_SDK_PATH}/external/pico_sdk_import.cmake")
    message(FATAL_ERROR "PICO_SDK_PATH must point to an initialized Pico SDK checkout (version 2.3.1 or newer).")
endif()
include($ENV{PICO_SDK_PATH}/external/pico_sdk_import.cmake)

if (PICO_SDK_VERSION_STRING VERSION_LESS "2.3.1")
    message(FATAL_ERROR "This project requires Pico SDK 2.3.1 or newer; found ${PICO_SDK_VERSION_STRING}")
endif()

project(wake_on_lan_gateway LANGUAGES C CXX ASM)

set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

set(CMAKE_C_STANDARD 17)
set(CMAKE_CXX_STANDARD 23)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

pico_sdk_init()

add_executable(firmware
    src/main.cpp
    src/tls_time.cpp
)

if (EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/include/config.hpp")
    message(FATAL_ERROR "include/config.hpp must not exist in the source tree")
endif()
find_package(Python3 REQUIRED COMPONENTS Interpreter)
set(FIRMWARE_CONFIG_FILE "${CMAKE_CURRENT_SOURCE_DIR}/config.conf" CACHE FILEPATH "Local firmware configuration")
set(CONFIG_HEADER "${CMAKE_CURRENT_BINARY_DIR}/generated/config.hpp")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
    "${FIRMWARE_CONFIG_FILE}"
    "${CMAKE_CURRENT_SOURCE_DIR}/cmake/config.hpp.in"
    "${CMAKE_CURRENT_SOURCE_DIR}/scripts/generate_config.py"
    "${CONFIG_HEADER}"
)
execute_process(
    COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/scripts/generate_config.py"
        --config "${FIRMWARE_CONFIG_FILE}" --output "${CONFIG_HEADER}"
    RESULT_VARIABLE CONFIG_RESULT
)
if (NOT CONFIG_RESULT STREQUAL "0")
    message(FATAL_ERROR "Firmware configuration generation failed")
endif()
set(FIRMWARE_CA_FILE "${CMAKE_CURRENT_SOURCE_DIR}/secrets/ca.crt" CACHE FILEPATH "Local CA certificate")
file(READ "${FIRMWARE_CA_FILE}" FIRMWARE_CA_PEM)
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${FIRMWARE_CA_FILE}")
configure_file(cmake/ca_cert.hpp.in generated/ca_cert.hpp @ONLY)

target_include_directories(firmware PRIVATE include ${CMAKE_CURRENT_BINARY_DIR}/generated)

# MQTT callbacks run beneath lwIP and mbedTLS stack frames.
target_compile_definitions(firmware PRIVATE PICO_STACK_SIZE=0x1000)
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
