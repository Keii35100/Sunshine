# Helios Core

Helios Core is Sunshine with the parts Helios doesn't need switched off.
Everything Helios adds lives in this folder and in `.github/workflows/helios-core.yml`.
The one exception is a build option, `SUNSHINE_ENABLE_WEB_UI`, added in four of Sunshine's files:
`cmake/prep/options.cmake`, `cmake/targets/common.cmake`, `cmake/compile_definitions/common.cmake`
and `src/confighttp.cpp`. It is on by default, so a plain build is still plain Sunshine.

**Not ready for daily use yet.** With the web pages gone, a new client can only be paired through
Helios, and Helios can't do that yet. Keep using the normal Sunshine until it can.

| File | What it does |
| --- | --- |
| `options.cmake` | Build options: no web pages, no tray icon, no Qt, no manual pages, no test programs |
| `helios.conf` | Settings: API for this PC only, ViGEmBus controllers, no AV1, no HDR switching |
| `smoke-test.ps1` | Starts the built program and checks that the settings took effect |

**Build:** follow Sunshine's Windows build guide, but run CMake like this:

```bash
cmake -C helios/options.cmake -B build -G Ninja -S .
ninja -C build
```

**Run:** `sunshine.exe path\to\helios.conf`

**Undo:** leave out `-C helios/options.cmake` and use Sunshine's own settings file.

**Kept on purpose:** the web interface's API (Helios needs it for pairing), Intel and CPU encoding,
and keyboard and mouse input.
