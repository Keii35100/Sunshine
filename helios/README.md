# Helios Core

Helios Core is Sunshine with the parts Helios doesn't need switched off.
Everything Helios adds lives in this folder and in `.github/workflows/helios-core.yml`.
Sunshine's own files are unchanged.

| File | What it does |
| --- | --- |
| `options.cmake` | Build options: no tray icon, no Qt, no manual pages, no test programs |
| `helios.conf` | Settings: web pages for this PC only, ViGEmBus controllers, no AV1, no HDR switching |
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
