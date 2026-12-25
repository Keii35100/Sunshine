# The stream test's client. It uses the same connection library as Moonlight, from this source tree.
# cmake -B build-client -S helios/stream-test -DMOONLIGHT_COMMON_C=<path to moonlight-common-c>
cmake_minimum_required(VERSION 3.20)
project(helios-stream-client C)

set(MOONLIGHT_COMMON_C "${CMAKE_CURRENT_LIST_DIR}/../../third-party/moonlight-common-c" CACHE PATH "")
set(CLIENT_VERSION "unknown" CACHE STRING "Shown in the results")
set(BUILD_SHARED_LIBS OFF)
add_subdirectory("${MOONLIGHT_COMMON_C}" moonlight-common-c)

find_package(PkgConfig REQUIRED)
pkg_check_modules(CODECS REQUIRED IMPORTED_TARGET libavcodec libavutil opus)

add_executable(stream-client client.c)
set_target_properties(stream-client PROPERTIES C_STANDARD 11)
target_compile_options(stream-client PRIVATE -Wall -Wextra -Wno-unused-parameter)
target_compile_definitions(stream-client PRIVATE CLIENT_VERSION="${CLIENT_VERSION}")
target_link_libraries(stream-client PRIVATE moonlight-common-c PkgConfig::CODECS)
