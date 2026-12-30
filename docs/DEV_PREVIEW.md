# See and test plugins without a panel

| You want to | Use |
|---|---|
| Try settings and see one plugin at any panel size | [The preview server](#dev-preview-server) |
| Get a picture as a file | [`render_plugin.py`](#cli-render-script) |
| Run everything as on a Pi: rotation, schedules, web interface | [The emulator](#the-emulator) |
| Write tests that check pixels | [VisualTestDisplayManager](#visualtestdisplaymanager-for-test-suites) |
| Run a plugin's own tests | [The test runner](#plugin-test-runner) |
| Check a plugin at all sizes, as the plugins repository does | [plugin-safety-harness.md](plugin-safety-harness.md) |

For all of them, first [set up your computer](PLUGIN_DEVELOPMENT_GUIDE.md#set-up-your-computer).

## Dev Preview Server

Interactive web UI for tweaking plugin configs and seeing the rendered display in real time.

The size inputs have a preset dropdown with the harness's standard panel
sizes, and the **All Sizes** button renders the current config at every
harness size in a side-by-side gallery (`POST /api/render-matrix`) — the
quickest way to eyeball adaptive-layout behavior across panels
(see [ADAPTIVE_LAYOUT.md](ADAPTIVE_LAYOUT.md)).

### Quick Start

```bash
python scripts/dev_server.py
# Opens at http://localhost:5001
```

### Options

```bash
python scripts/dev_server.py --port 8080                          # Custom port
python scripts/dev_server.py --extra-dir /path/to/custom-plugin   # 3rd party plugins
python scripts/dev_server.py --debug                              # Flask debug mode
```

### Workflow

1. Select a plugin from the dropdown (auto-discovers from `plugins/` and `plugin-repos/`)
2. The config form auto-generates from the plugin's `config_schema.json`
3. Tweak any config value — the display preview updates automatically
4. Toggle "Auto" off for plugins with slow `update()` calls, then click "Render" manually
5. Use the zoom slider to scale the tiny display (128x32) up for detailed inspection
6. Toggle the grid overlay to see individual pixel boundaries

### Mock Data for API-dependent Plugins

Many plugins fetch data from APIs (sports scores, weather, stocks). To render these locally, expand "Mock Data" and paste a JSON object with cache keys the plugin expects.

To find the cache keys a plugin uses, search its `manager.py` for `self.cache_manager.set(` calls.

Example for a sports plugin:
```json
{
  "football_scores": {
    "games": [
      {"home": "Eagles", "away": "Chiefs", "home_score": 24, "away_score": 21, "status": "Final"}
    ]
  }
}
```

---

## CLI Render Script

Render any plugin to a PNG image from the command line. Useful for AI-assisted development and scripted workflows.

### Usage

```bash
# Basic — renders with default config
python scripts/render_plugin.py --plugin hello-world --output /tmp/hello.png

# Custom config
python scripts/render_plugin.py --plugin clock-simple \
  --config '{"timezone":"America/New_York","time_format":"12h"}' \
  --output /tmp/clock.png

# Different display dimensions
python scripts/render_plugin.py --plugin hello-world --width 64 --height 32 --output /tmp/small.png

# 3rd party plugin from a custom directory
python scripts/render_plugin.py --plugin my-plugin --plugin-dir /path/to/repo --output /tmp/my.png

# With mock API data
python scripts/render_plugin.py --plugin football-scoreboard \
  --mock-data /tmp/mock_scores.json \
  --output /tmp/football.png
```

An AI assistant that can look at pictures can use this to check its own work: render,
look at the PNG, change the code, render again.

---

## The emulator

The emulator runs the complete program and shows the panel in your browser. It works on
Windows, macOS and Linux with Python 3.11 or newer, and doesn't need the
`rpi-rgb-led-matrix-master` submodule.

```bash
pip install -r requirements.txt -r requirements-emulator.txt    # in your virtual environment
python3 run.py -e          # add -d for debug logging
```

Then open `http://localhost:8888`. For the web interface as well, run
`python3 web_interface/start.py` in a second terminal and open `http://localhost:5000`.
Press Ctrl+C to stop.

Setting `EMULATOR=true` in the environment does the same as `-e`. In PowerShell:
`$env:EMULATOR="true"; python run.py`.

The panel's size comes from `display.hardware` in `config/config.json`, as on a Pi. How it
looks is in `emulator_config.json`, which the emulator writes on its first run (git
ignores it):

| Key | Default | Meaning |
|---|---|---|
| `pixel_size` | `16` | Size of one LED on your screen. 8 for large displays |
| `pixel_style` | `"square"` | Or `"circle"` |
| `pixel_glow` | `6` | Glow around each LED; `0` is fastest |
| `display_adapter` | `"browser"` | Or `"pygame"` for a window on the desktop (`pip install pygame`) |
| `browser.port` | `8888` | Change it if something else uses the port |
| `browser.target_fps` | `60` | Pictures per second. Lower it on a slow computer |
| `browser.quality` | `70` | JPEG quality |

Scrolling in the emulator is less smooth than on a panel, so judge smoothness on a Pi.

---

## VisualTestDisplayManager (for test suites)

A display manager that renders real pixels for use in pytest, without requiring hardware.

### Basic Usage

```python
from src.plugin_system.testing import VisualTestDisplayManager, MockCacheManager, MockPluginManager

def test_my_plugin_renders_title():
    display = VisualTestDisplayManager(width=128, height=32)
    cache = MockCacheManager()
    pm = MockPluginManager()

    plugin = MyPlugin(
        plugin_id='my-plugin',
        config={'enabled': True, 'title': 'Hello'},
        display_manager=display,
        cache_manager=cache,
        plugin_manager=pm
    )

    plugin.update()
    plugin.display(force_clear=True)

    # Verify pixels were drawn (not just that methods were called)
    pixels = list(display.image.getdata())
    assert any(p != (0, 0, 0) for p in pixels), "Display should not be blank"

    # Save snapshot for manual inspection
    display.save_snapshot('/tmp/test_my_plugin.png')
```

### Pytest Fixture

A `visual_display_manager` fixture is available in plugin tests:

```python
def test_rendering(visual_display_manager):
    visual_display_manager.draw_text("Test", x=10, y=10, color=(255, 255, 255))
    assert visual_display_manager.width == 128
    pixels = list(visual_display_manager.image.getdata())
    assert any(p != (0, 0, 0) for p in pixels)
```

### Key Differences from MockDisplayManager

| Feature | MockDisplayManager | VisualTestDisplayManager |
|---------|-------------------|--------------------------|
| Renders pixels | No (logs calls only) | Yes (real PIL rendering) |
| Loads fonts | No | Yes (same fonts as production) |
| Save to PNG | No | Yes (`save_snapshot()`) |
| Call tracking | Yes | Yes (backwards compatible) |
| Use case | Unit tests (method call assertions) | Visual tests, dev preview |

---

## Plugin Test Runner

The test runner auto-detects `plugin-repos/` for monorepo development:

```bash
# Auto-detect (tries plugins/ then plugin-repos/)
python scripts/run_plugin_tests.py

# Test specific plugin
python scripts/run_plugin_tests.py --plugin clock-simple

# Explicit directory
python scripts/run_plugin_tests.py --plugins-dir plugin-repos/

# With coverage
python scripts/run_plugin_tests.py --coverage --verbose
```
