# LED Matrix Studio

Draw pixel art and scroll text on the Arduino UNO Q's built-in 8×13 LED matrix,
from a browser.

The UNO Q is a dual-core board: an **STM32U585 MCU** running Zephyr owns the LED
matrix, and a **Linux SoC (MPU)** running Debian serves the web UI. They talk
over the Router Bridge. This app puts a pixel editor, six presets, a
non-blocking text scroller and a save/load store on top of that.

## Wiring

**None.** Nothing is connected to the board except USB (for flashing) and
network (for the UI). The LED matrix is on the board, and no external sensors or
components are used.

## Features

- **Live pixel editor** — 13×8 grid, click or drag to paint, pushes to the
  physical matrix as you draw
- **Clear** and **Invert**
- **6 presets** — heart, smiley, arrow, check, X, star
- **Scrolling text** — any message up to 64 chars, adjustable speed in ms per
  column step, loops forever, runs non-blocking on the MCU
- **Save / load** named drawings, persisted to disk, survives restarts
- **Live mirror** — the page polls the MCU and shows whatever the panel is
  actually displaying, including scrolling text

## Project layout

```
led-matrix-studio/
├── app.yaml              App Lab manifest (name, icon, ports)
├── sketch/
│   ├── sketch.ino        MCU firmware: matrix + Bridge + scroll engine
│   ├── fonts.h           5×7 column-major bitmap font (space, 0-9, A-Z, punctuation)
│   └── sketch.yaml       arduino-cli build profile
├── python/
│   └── main.py           stdlib-only HTTP server, Bridge client
├── Assets/
│   └── index.html        the entire UI, self-contained
└── scripts/              arduino-cli dev workflow (see below)
```

---

## Path A — arduino-cli workflow (recommended for development)

This is the path to use day to day. It is faster than App Lab and, more
importantly, errors are visible: library resolution problems show up as
compiler output, and Python tracebacks land in your terminal.

### 1. One-time setup

```bash
./scripts/setup.sh
```

Refreshes the core and library indexes, installs the `arduino:zephyr` core, and
installs `Arduino_LED_Matrix` and `Arduino_RouterBridge`. The Zephyr core is a
large download — the first run takes a while.

### 2. Tell the scripts where your board is

```bash
echo 'BOARD_IP=192.168.1.42' > scripts/config.env
```

`scripts/config.env` is git-ignored. You can also just `export BOARD_IP=...`.
Other overridable variables: `BOARD_USER` (default `arduino`), `BOARD_DIR`,
`APP_PORT` (default `7000`), `FQBN`.

### 3. Build and flash the MCU

```bash
./scripts/build.sh
```

```bash
./scripts/upload.sh
```

`upload.sh` auto-detects the serial port; pass one explicitly if that fails
(`./scripts/upload.sh /dev/ttyACM0`, or `COM7` on Windows).

The sketch logs through `Monitor.println()` (see the troubleshooting note on
`Serial` below). That output surfaces in App Lab's monitor panel; over a USB
connection you can also try attaching a serial monitor:

```bash
arduino-cli monitor -p /dev/ttyACM0
```

If nothing appears there, fall back to the App Lab monitor panel for MCU logs —
the Linux side's own logging (`run_python.sh`) is unaffected either way, and the
UI's status badge already tells you whether the MCU is answering Bridge calls.

### 4. Run the Linux side

```bash
./scripts/run_python.sh
```

This syncs `python/`, `Assets/` and `app.yaml` to `~/led-matrix-studio/` on the
board, then runs `main.py` over SSH with a TTY attached, so stdout and
tracebacks stream to your terminal and Ctrl-C stops it cleanly. No Docker, no
App Lab.

Then open **http://&lt;board-ip&gt;:7000**.

Iterating on just the UI or the server? `./scripts/sync.sh` copies files without
running, and `./scripts/run_python.sh --no-sync` runs without copying.

### Script reference

| Script | What it does |
| --- | --- |
| `setup.sh` | Update indexes, install `arduino:zephyr` core + both libraries |
| `build.sh` | `arduino-cli compile --profile default sketch/` |
| `upload.sh` | `arduino-cli upload --profile default -p <PORT> sketch/` |
| `sync.sh` | rsync/scp `python/`, `Assets/`, `app.yaml` to the board |
| `run_python.sh` | Sync, then run `main.py` on the board over SSH |
| `common.sh` | Shared config and helpers (sourced, not run) |

---

## Path B — Arduino App Lab

**Only do this once everything already works over the CLI.**

App Lab's build and migration errors are opaque: when it fails to resolve a
library or fails to publish a port, what you get is a generic failure in a
container log rather than the compiler or Python error that actually explains
it. Debugging *through* that layer is slow. If you have already proved the
firmware compiles, the sketch runs, and the server serves — via Path A — then
App Lab is only being asked to do packaging, and that is the one job it does
reliably.

Copy the finished project onto the board and run it from the App Lab UI:

```bash
rsync -az --exclude build --exclude __pycache__ ./ arduino@<board-ip>:~/ArduinoApps/led-matrix-studio/
```

Then open App Lab, find **LED Matrix Studio**, and press **Run**.

---

## Troubleshooting

**`sketch.yaml` — libraries not found / profile ignored.**
The file must use the `profiles:` structure, with `platforms:` and `libraries:`
*nested under a named profile*. A bare top-level `libraries:` list is silently
not applied, and the build then fails on the `#include`s. Compile with
`--profile default` (as `build.sh` does); do not also pass `--fqbn` or
`--libraries`, they conflict with the profile.

**The web UI is unreachable on port 7000 under App Lab.**
`ports:` in `app.yaml` must be non-empty — it is, set to `[7000]`. But App Lab
only applies the port mapping **when the container is freshly created**, not on
a plain re-run. If you changed `ports:` or the port was never published, delete
the app's container in App Lab and let it recreate, rather than pressing Run
again. Over Path A this does not apply at all: `main.py` binds `0.0.0.0:7000`
directly on the host.

**Do not add pip dependencies to `python/main.py`.**
It is standard library only (`http.server`, `json`, `threading`) by design.
App Lab's dependency install step has been unreliable, so anything requiring
`pip install` is a new failure mode at deploy time. If you need a new capability,
prefer writing it against the stdlib.

**Scrolling text stutters, or Bridge calls hang while scrolling.**
The scroll engine must never block. `loop()` in `sketch.ino` rasterises the
whole message into a column buffer once, up front, in `scrollText()`, then
advances a sliding 13-column window using `millis()` comparisons. There is no
`delay()` anywhere in the sketch — keep it that way. If you add animation, add
another `millis()`-gated branch in `loop()`, never a busy wait.

**`Serial.println()` output never appears.**
Use `Monitor.println()` instead. `Serial` does not surface over wireless App Lab
connections. The sketch uses `Monitor` throughout. If your core revision
requires `Monitor.begin()` before use, add it in `setup()` right after
`Bridge.begin()`.

**The UI shows "MCU offline".**
The Linux side is up but `Bridge.call()` is failing. Check the sketch is
actually flashed and running (`arduino-cli monitor -p <port>` should show
`LED Matrix Studio: MCU ready` at boot). `main.py` deliberately survives Bridge
failures rather than exiting, so the server staying up does not mean the MCU is.

**Saved drawings disappear after a redeploy.**
They live in `~/.led-matrix-studio/drawings.json` on the board, outside the
project tree, so a resync will not touch them. Under App Lab, though, only
mounted paths survive a container rebuild — point `LMS_DATA_DIR` at a persisted
location if you hit this.

**Running the UI without hardware.**
`python/main.py` falls back to an in-memory stub Bridge when
`arduino.app_utils` is not importable, so you can run it on a laptop
(`python3 python/main.py`, then open `http://localhost:7000`) to work on the
UI. It logs a warning when the stub is active.

---

## How it works

### Frame format

A frame is a flat `uint8_t[104]`, row-major, 8 rows × 13 columns, `1` = LED on.
Index `i` is `row * 13 + col`. Over the Bridge it is carried as a 104-character
string of `'0'`/`'1'` — every Bridge function takes and returns a `String`.

### Bridge API (MCU functions callable from Python)

| Function | Argument | Returns |
| --- | --- | --- |
| `setFrame` | 104 chars of `0`/`1` | `OK` / `ERR:len` |
| `getFrame` | *(unused)* | 104 chars of `0`/`1` |
| `clearMatrix` | *(unused)* | the new frame |
| `invertMatrix` | *(unused)* | the new frame |
| `scrollText` | `"<ms>\|<message>"` | `OK` / `ERR:...` |
| `setSpeed` | `"<ms>"` | `OK` |
| `stopScroll` | *(unused)* | `OK` |
| `getStatus` | *(unused)* | `"<MODE>\|<ms>\|<message>"` |

`setSpeed` exists so the speed slider can be moved mid-message without
re-rasterising the column buffer.

### HTTP API

| Method | Path | Body |
| --- | --- | --- |
| `GET` | `/` | the UI |
| `GET` | `/api/state` | → `{ok, bits, mode, speed, message}` |
| `POST` | `/api/frame` | `{"bits": "<104 chars>"}` |
| `POST` | `/api/clear` | `{}` |
| `POST` | `/api/invert` | `{}` |
| `POST` | `/api/scroll` | `{"text": "...", "speed": 80}` |
| `POST` | `/api/speed` | `{"speed": 80}` |
| `POST` | `/api/stop` | `{}` |
| `GET` | `/api/drawings` | → `{ok, drawings}` |
| `POST` | `/api/drawings/save` | `{"name": "...", "bits": "<104 chars>"}` |
| `POST` | `/api/drawings/delete` | `{"name": "..."}` |

### The font

`sketch/fonts.h` stores glyphs **column-major** — 5 bytes per character, one per
column, bit 0 = top row. That is deliberate: the scroll buffer is a list of
columns, so glyphs copy straight in with no bit transposition. Glyphs occupy
rows 0–6; row 7 is left blank as a baseline gap. Coverage is ASCII `0x20`–`0x5A`
(space, punctuation, `0-9`, `A-Z`); lowercase is folded to uppercase and
anything else renders as a space.

### Not fighting the user

The page polls `/api/state` about three times a second and mirrors the result
into the grid. While a paint stroke is in progress — or within 700 ms of a local
edit — it leaves the grid alone, because local state is newer than anything the
server can report. Scrolling mode is exempt: there the MCU is the only source of
truth, so the page always follows it.
