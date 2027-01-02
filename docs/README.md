# LEDMatrix documentation

New here? Start with the [README](../README.md): what LEDMatrix does, what to buy, and how
to install it. Not sure which setup you want? It [compares them](../README.md#choose-your-setup).

## Setting up

| Read | When you |
|---|---|
| [Hardware](HARDWARE.md) | go shopping, need extra wiring for a panel, or want a stand |
| [Prepare the SD card](PREPARE_SD_CARD.md) | put Raspberry Pi OS on a card for the first time (with pictures) |
| [Build your first display](GETTING_STARTED.md) | start from nothing: wiring, installing, first plugins |
| [WiFi](WIFI_NETWORK_SETUP.md) | connect the Pi to WiFi, or see a network called LEDMatrix-Setup |
| [Low-memory boards](LOW_MEMORY_BOARDS.md) | use a Pi Zero 2 W, a Pi 3 or a Pi 4 with 1 GB |
| [Docker](DOCKER.md) | run it on a PC, NAS or home server (beta) |
| [Network display](NETWORK_DISPLAY.md) | show the picture on another Pi, or on several displays (beta) |
| [WLED](WLED.md) | show the picture on an ESP32 board (beta) |

## Using it

| Read | When you |
|---|---|
| [Web interface](WEB_INTERFACE_GUIDE.md) | wonder what a page or button does |
| [Plugin Store](PLUGIN_STORE_GUIDE.md) | install, update or remove plugins |
| [Plugin Composer](PLUGIN_COMPOSER.md) | want a display of your own without writing code |
| [Starlark apps](STARLARK_APPS_GUIDE.md) | want to run Tidbyt apps |
| [Vegas mode and on-demand](ADVANCED_FEATURES.md) | want one long ticker, or one plugin right now |
| [Display settings](DISPLAY_SETTINGS.md) | tune the panel: size, wiring, brightness, colour, timing |
| [Command line](OPERATIONS.md) | prefer a terminal, or install by hand |
| [Home Assistant and MQTT](../integrations/mqtt_bridge/README.md) | control the display from home automation |
| [Gallery](GALLERY.md) | want to see it on real panels |

## Fixing a problem

| Read | When |
|---|---|
| [Troubleshooting](TROUBLESHOOTING.md) | something doesn't work: panel, web page, WiFi, SSH, settings, plugins |
| [Permissions](PERMISSIONS.md) | you see "Permission denied" |
| [Python packages of plugins](PLUGIN_DEPENDENCY_GUIDE.md) | a plugin fails with `ModuleNotFoundError` |
| [Upgrading](MIGRATION_GUIDE.md) | a script or file is no longer where it was |

## Making plugins

**Without writing code:** build it in the browser with the
[Plugin Composer](PLUGIN_COMPOSER.md), or have an AI assistant write it. Paste the
[plugin guide for AI assistants](https://github.com/ChuckBuilds/ledmatrix-plugins/blob/main/docs/LLM_PLUGIN_GUIDE.md)
into ChatGPT, Claude or Gemini and say what you want to see.
[More ways](https://github.com/ChuckBuilds/ledmatrix-plugins#let-an-ai-assistant-write-it), including Claude Code, Codex
and Cursor.

**Writing it yourself:** follow the
[tutorial](https://github.com/ChuckBuilds/ledmatrix-plugins/tree/main/docs/plugin-development)
in the plugins repository. These pages go with it:

| Read | For |
|---|---|
| [Developing plugins](PLUGIN_DEVELOPMENT_GUIDE.md) | Setting up your computer, and publishing |
| [Plugin API](PLUGIN_API_REFERENCE.md) | Every method and manifest field |
| [Plugin settings](PLUGIN_CONFIGURATION_GUIDE.md) | The settings form, icons, what happens on save |
| [See and test plugins](DEV_PREVIEW.md) | The preview server, the emulator, pictures, tests |
| [Safety check](plugin-safety-harness.md) | Testing at every panel size |
| [Layout for any panel size](ADAPTIVE_LAYOUT.md) | Text and pictures that scale |
| [Elements users can restyle](PLUGIN_ELEMENT_STYLING.md) | Support for the Layout Editor |
| [Fonts](FONT_MANAGER.md) | Using and adding fonts |
| [Smooth scrolling](SCROLL_PERFORMANCE.md) | How scrolling is paced, and why it may stutter |
| [Advanced patterns](ADVANCED_PLUGIN_DEVELOPMENT.md) | Live events, background data, mocks |
| [When a plugin fails](PLUGIN_ERROR_HANDLING.md) | What LEDMatrix does with errors |
| [Python packages](PLUGIN_DEPENDENCY_GUIDE.md) | `requirements.txt` |
| [Buttons in the web interface](PLUGIN_WEB_UI_ACTIONS.md) | Running a script of the plugin |
| [Widgets](../web_interface/static/v3/js/widgets/README.md) | Colour pickers, tables and other inputs, or your own |
| [Shared helpers](../src/common/README.md) | Ready-made code for sports, text, logos and more |

## Looking things up

| Reference | |
|---|---|
| [Settings](CONFIG_REFERENCE.md) | Every key in `config.json` and `config_secrets.json` |
| [REST API](REST_API_REFERENCE.md) | Every address of the web interface |
| [Plugin API](PLUGIN_API_REFERENCE.md) | Everything a plugin can call |

## Working on LEDMatrix itself

Start with [CONTRIBUTING.md](../CONTRIBUTING.md) and [Architecture](ARCHITECTURE.md).

| Read | For |
|---|---|
| [Architecture](ARCHITECTURE.md) | The parts, with diagrams, and where to start reading |
| [Running the tests](HOW_TO_RUN_TESTS.md) | Tests, on your computer and in CI |
| [The matrix library](DEVELOPMENT.md) | Building the driver for the panels yourself |
| [Web interface code](WEB_FRONTEND_ARCHITECTURE.md) | JavaScript modules, page lifecycle, forms |
| [Advanced features](ADVANCED_FEATURES_INTERNALS.md) | Vegas mode, on-demand, background downloads, file permissions |
| [Control socket](IPC_CONTROL_SOCKET.md) | How the web interface talks to the display |
| [Run loop](RUN_LOOP_REDESIGN.md) | Design of the display's main loop |
| [Offscreen rendering](OFFSCREEN_RENDERING.md) | Drawing plugins off the render thread |
| [Display layouts](DISPLAY_LAYOUTS.md) | Design: displays of different sizes from one server, and what is built |
| [Shared sports code](SPORTS_UNIFICATION.md) | How the scoreboards share code |
| [Deprecations](DEPRECATIONS_3.8.md) | Who still used old functions in 3.8; they go away in 3.13.0 |

## Writing documentation

- One page, one reader, one topic. Say at the top who it is for.
- Add to an existing page before making a new one. Link a new page from this index.
- Delete a page that is out of date; git keeps it.
- The [wiki](https://github.com/ChuckBuilds/LEDMatrix/wiki) is made from these pages after each change on
  `main`. Its pages and sidebar are listed in `scripts/build_wiki.py`, and its front page is
  [wiki/HOME.md](wiki/HOME.md). Don't edit the wiki itself.
- Commands, paths and settings must match the code. Tests check that links and their
  sections exist, and that every API address and setting is documented.
