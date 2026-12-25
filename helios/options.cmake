# Build options for Helios Core.
#
# Helios Core is Sunshine with the parts Helios doesn't need switched off.
# Nothing in Sunshine's own source is changed, so its updates still merge cleanly.
#
# Use it as:  cmake -C helios/options.cmake -B build -G Ninja -S .

# Helios has its own tray icon. This also drops the Qt library.
set(SUNSHINE_ENABLE_TRAY OFF CACHE BOOL "")

# Not needed to run Helios Core.
set(BUILD_DOCS OFF CACHE BOOL "")
set(BUILD_TESTS OFF CACHE BOOL "")

# Sunshine asks modified versions to name their own publisher and support page.
set(SUNSHINE_PUBLISHER_NAME "Helios & Selene" CACHE STRING "")
set(SUNSHINE_PUBLISHER_WEBSITE "https://github.com/Keii35100/helios-selene" CACHE STRING "")
set(SUNSHINE_PUBLISHER_ISSUE_URL "https://github.com/Keii35100/helios-selene/issues" CACHE STRING "")
