# Developing plugins

How to set up your computer for writing plugins, and how a finished plugin reaches other
people. You don't need a Raspberry Pi or a panel.

| You want to | Read |
|---|---|
| Make a plugin without writing code | [Plugin Composer](PLUGIN_COMPOSER.md), or [let an AI assistant write it](https://github.com/ChuckBuilds/ledmatrix-plugins#let-an-ai-assistant-write-it) |
| Learn to write one, step by step | The [tutorial](https://github.com/ChuckBuilds/ledmatrix-plugins/tree/main/docs/plugin-development) in the plugins repository, with a template and `new_plugin.py`, which fills it in |
| Look up a method or a manifest field | [PLUGIN_API_REFERENCE.md](PLUGIN_API_REFERENCE.md) |
| Give it settings | [PLUGIN_CONFIGURATION_GUIDE.md](PLUGIN_CONFIGURATION_GUIDE.md) |
| Make it look good on every panel size | [ADAPTIVE_LAYOUT.md](ADAPTIVE_LAYOUT.md) |
| See and test it | [DEV_PREVIEW.md](DEV_PREVIEW.md) |
| Scroll, handle live events, test with mocks | [ADVANCED_PLUGIN_DEVELOPMENT.md](ADVANCED_PLUGIN_DEVELOPMENT.md) |

## Set up your computer

Clone LEDMatrix and the plugins next to each other:

```bash
git clone https://github.com/ChuckBuilds/LEDMatrix.git
git clone https://github.com/ChuckBuilds/ledmatrix-plugins.git
cd LEDMatrix
```

Then, on Linux or macOS:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-emulator.txt
```

On Windows, in PowerShell:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt -r requirements-emulator.txt
```

```text
LEDMatrix/                  the program
  plugins/                  links to the plugins you work on (ignored by git)
  plugin-repos/             plugins installed from the store
ledmatrix-plugins/
  plugins/<id>/             one directory per official plugin
  plugins.json              the store's list, written by update_registry.py
```

In VS Code or Cursor, open `LEDMatrix.code-workspace` to see both at once.

### Link the plugin you work on

```bash
./scripts/dev/dev_plugin_setup.sh link clock-simple ../ledmatrix-plugins/plugins/clock-simple
```

This makes `plugins/clock-simple` a link to the real directory, so you edit the plugin in
its own repository and LEDMatrix runs it from there. Use the `id` from the plugin's
`manifest.json` as the name; the script warns if they differ.

**Then tell LEDMatrix to look there.** It loads plugins from one directory only,
normally `plugin-repos`. Set **Plugins Directory** on the **General** tab to `plugins`,
or in `config/config.json`:

```json
{
  "plugin_system": {"plugins_directory": "plugins"}
}
```

Set it back to `plugin-repos` to return to the plugins from the store.

### Try it

```bash
python3 scripts/dev_server.py                      # one plugin, in the browser
python3 scripts/check_plugin.py --plugin clock-simple    # the checks, at all panel sizes
python3 run.py -e                                  # everything, in the emulator
```

See [DEV_PREVIEW.md](DEV_PREVIEW.md) for each of them.

## The link script

`./scripts/dev/dev_plugin_setup.sh` followed by:

| Command | Does |
|---|---|
| `link <id> <path>` | Links a plugin directory you already have |
| `link-github <name>` | Downloads the plugins repository to `~/.ledmatrix-dev-plugins/` and links that plugin. Instead of cloning it yourself |
| `link-github <name> <url>` | The same for a plugin with a repository of its own |
| `list` | Shows the plugins in `plugins/`, and which are links |
| `status` | Shows each link's target, branch, and whether it has changes or is behind |
| `update [id]` | Runs `git pull` for one linked plugin or all |
| `unlink <id>` | Removes the link. The plugin's own directory stays |

If `plugins/<id>` already is a real directory, `link` offers to rename it to
`<id>.backup.<timestamp>`.

To use your own fork or another folder, copy `dev_plugins.json.example` to
`dev_plugins.json`; every key is optional:

| Key | Default | Meaning |
|---|---|---|
| `dev_plugins_dir` | `~/.ledmatrix-dev-plugins` | Where `link-github` downloads to |
| `github_user` | `ChuckBuilds` | Whose copy of the plugins repository |
| `plugins_repo` | `ledmatrix-plugins` | The repository's name |
| `plugins_branch` | the repository's default | Used when it is first downloaded |

### When it doesn't work

| Problem | Check |
|---|---|
| The plugin doesn't appear | **Plugins Directory** is `plugins`; `plugins/<id>/manifest.json` exists; then restart the display |
| `status` says the link is broken | The directory was moved. `unlink` it and link it again |
| Changes don't show | You edit the linked copy, not one in `plugin-repos/`. Restart the display |
| "Class … not found in module" | `class_name` in the manifest is exactly the class's name |
| A package is missing | [PLUGIN_DEPENDENCY_GUIDE.md](PLUGIN_DEPENDENCY_GUIDE.md) |

## The files of a plugin

| File | |
|---|---|
| `manifest.json` | Required. Name, version, class and screens; the [required fields](PLUGIN_API_REFERENCE.md#manifest-required-fields) |
| `manager.py` | Required. A class that inherits from `BasePlugin`, with `update()` to fetch and `display()` to draw |
| `config_schema.json` | The settings form. Nearly every plugin wants one |
| `requirements.txt` | Python packages, if it needs any |
| `README.md` | What it shows and how to set it up |

Read the panel's size from `self.display_manager.width` and `.height`, never from
`display_manager.matrix`, which is `None` when no panel is connected.

## Publishing

### In the plugins repository

This is the usual way. Fork
[ledmatrix-plugins](https://github.com/ChuckBuilds/ledmatrix-plugins), add
`plugins/<your-plugin-id>/` and open a pull request.
[SUBMISSION.md](https://github.com/ChuckBuilds/ledmatrix-plugins/blob/main/SUBMISSION.md)
has the steps and what reviewers look for.

**Every change to a plugin needs a higher `version`** in its `manifest.json`, followed by
`python update_registry.py`. Otherwise nobody is offered the update.

### In a repository of your own

Anyone can install it with **Plugin Manager → Install from GitHub**, with no approval.
To have it listed in the store as well, see "own repository" in SUBMISSION.md. Raise
`version` with each change here too.

### How the store works

The store reads
[`plugins.json`](https://raw.githubusercontent.com/ChuckBuilds/ledmatrix-plugins/main/plugins.json)
and keeps it for 15 minutes. An entry looks like this:

```json
{
  "id": "clock-simple",
  "name": "Simple Clock",
  "description": "A clean, simple clock display with date and time",
  "author": "ChuckBuilds",
  "category": "time",
  "tags": ["clock", "time", "date"],
  "repo": "https://github.com/ChuckBuilds/ledmatrix-plugins",
  "branch": "main",
  "plugin_path": "plugins/clock-simple",
  "verified": true,
  "latest_version": "1.0.0"
}
```

- `plugin_path` is empty for a plugin with its own repository. That one is installed with
  `git clone`; from the plugins repository, only the plugin's directory is downloaded.
- An update is offered when the installed manifest's `version` is lower than
  `latest_version`. Git tags and GitHub releases are not looked at.
- `update_registry.py` writes `latest_version` and `last_updated`. Don't edit them.

### Good to know

- Plugins run inside the display program, without a sandbox. A slow `display()` holds up
  everything, and users trust your code with their whole device.
- After 3 failures in a row, a plugin is paused for 5 minutes. See
  [PLUGIN_ERROR_HANDLING.md](PLUGIN_ERROR_HANDLING.md).
