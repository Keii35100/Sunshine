# Build options for Helios Core.
#
# Helios Core is Sunshine with the parts Helios doesn't need switched off.
# Sunshine's code is still there. These options only leave it out of the build.
#
# Use it as:  cmake -C helios/options.cmake -B build -G Ninja -S .

# Helios has its own tray icon. This also drops the Qt library.
set(SUNSHINE_ENABLE_TRAY OFF CACHE BOOL "")

# Helios has its own window, so Sunshine's web pages are left out.
# The API behind them stays: Helios uses it for settings and pairing.
set(SUNSHINE_ENABLE_WEB_UI OFF CACHE BOOL "")

# Not needed to run Helios Core.
set(BUILD_DOCS OFF CACHE BOOL "")
set(BUILD_TESTS OFF CACHE BOOL "")

# Sunshine asks modified versions to name their own publisher and support page.
set(SUNSHINE_PUBLISHER_NAME "Helios & Selene" CACHE STRING "")
set(SUNSHINE_PUBLISHER_WEBSITE "https://github.com/Keii35100/helios-selene" CACHE STRING "")
set(SUNSHINE_PUBLISHER_ISSUE_URL "https://github.com/Keii35100/helios-selene/issues" CACHE STRING "")
