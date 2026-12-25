# Helios Core

Helios Core is Sunshine with the parts Helios doesn't need switched off.
Everything Helios adds lives in this folder and in `.github/workflows/helios-core.yml`.
The exceptions are two build options. A plain build leaves them alone and is still plain Sunshine:

- `SUNSHINE_ENABLE_WEB_UI` leaves out the web pages. It touches `cmake/prep/options.cmake`,
  `cmake/targets/common.cmake`, `cmake/compile_definitions/common.cmake` and `src/confighttp.cpp`.
- `SUNSHINE_HELIOS_CORE` changes the names Windows sees. The names are in the new file
  `src/product_names.h`. It touches `cmake/prep/options.cmake`, `cmake/targets/windows.cmake`,
  `cmake/compile_definitions/windows.cmake`, `tools/sunshinesvc.cpp`, `src/entry_handler.cpp` and
  two files in `src/platform/windows/nvprefs`.
  It also makes Helios Core serve one device at a time (`src/nvhttp.cpp`, `src/rtsp.cpp`, `src/rtsp.h`).
  While a device is connected, a second paired device can't join, start or stop anything and gets a
  message that says why. The same device can always reconnect.
  It also refuses to start on ports that another program uses (`src/confighttp.cpp` too).
  It also adds recording for troubleshooting (`src/helios_recorder.cpp`, with small hooks in `src/main.cpp`,
  `src/stream.cpp`, `src/nvhttp.cpp`, `src/confighttp.cpp`). It is off until `POST /api/recording` turns it on.
  Each session then becomes a file in `config\recordings` with one line per second. The device gets the file's name
  in the answer to its launch request and hands in its own file afterwards. The newest ten sessions are kept.
  Recordings use a fixed list of measurements and messages, never Sunshine's own log: that one can hold
  stream keys, certificates and typed keys.

There is no installer here. Helios carries the finished folder, sets it up and runs it.
Helios Core and Sunshine can be installed on the same PC, but they use the same network ports,
so only one can run at a time.

| File | What it does |
| --- | --- |
| `options.cmake` | Build options: Helios Core names, no web pages, no tray icon, no Qt, no manual pages, no test programs |
| `helios.ico` | The Helios icon, copied from the Helios app |
| `helios.conf` | Settings: API for this PC only, ViGEmBus controllers, no AV1, no HDR switching |
| `package.ps1` | Collects the files Helios carries |
| `ABOUT.txt` | Credit to Sunshine and a link to the source, shipped with every build |
| `smoke-test.ps1` | Starts the built program and checks that the settings took effect |
| `one-device-test.py` | Checks the one-device rule with two pretend devices. Test machines only |
| `recording-test.py` | Records a session with a pretend device and checks that nothing private is in it. Test machines only |
| `service-test.ps1` | Runs it as a service next to an installed Sunshine. Test machines only |

**Build:** follow Sunshine's Windows build guide, but run CMake like this:

```bash
cmake -C helios/options.cmake -B build -G Ninja -S .
ninja -C build
```

**Run:** `HeliosCore.exe path\to\helios.conf`

**Undo:** leave out `-C helios/options.cmake` and use Sunshine's own settings file.

**Kept on purpose:** the web interface's API (Helios needs it for pairing), Intel and CPU encoding,
and keyboard and mouse input.
