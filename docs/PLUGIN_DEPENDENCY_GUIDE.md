# Python packages of plugins

A plugin lists the Python packages it needs in `requirements.txt`. LEDMatrix installs
them when the plugin is installed, updated or loaded. This page is for when that goes
wrong, and for plugin authors.

**The rule to remember:** the display service, `ledmatrix.service`, runs as root, so root
must be able to import the packages. It can't see anything installed only for another
user, in `~/.local/`.

## A plugin can't find a package

The log says `ModuleNotFoundError`, or the plugin works when you start it by hand but not
in the service. Try these in order:

1. **Restart the display service.** It installs missing packages itself, as root:

   ```bash
   sudo systemctl restart ledmatrix
   sudo journalctl -u ledmatrix -f     # "Installing dependencies for plugin ..."
   ```

2. **Reinstall from the web interface:** **Reinstall Plugin Deps** on the **Tools** tab
   does it for every plugin.

3. **Install by hand**, for all plugins or for one:

   ```bash
   sudo ~/LEDMatrix/scripts/install_plugin_dependencies.sh

   cd ~/LEDMatrix/plugin-repos/PLUGIN-NAME     # or your configured plugins directory
   sudo python3 -m pip install --break-system-packages --no-cache-dir -r requirements.txt

   sudo systemctl restart ledmatrix
   ```

To see where a package is installed:

```bash
sudo python3 -c "import package_name; print(package_name.__file__)"   # as the service sees it
python3 -m pip show -f package_name    # a path under /home means: for that user only
```

### "Root install unavailable"

```
[Root install unavailable (...); installed for the current process's user only.
Packages may not be visible to ledmatrix.service if it runs as a different
user — run scripts/install/configure_web_sudo.sh to fix this.]
```

The web interface runs as the user who installed LEDMatrix and needs a `sudo` rule to
install packages for root. That rule is missing. Add it, then reinstall the plugin:

```bash
cd ~/LEDMatrix
./scripts/install/configure_web_sudo.sh   # as your own user, not with sudo
```

### "Permission denied: '/root/.local'" or "/root/.cache/pip"

Root's pip cache can't be written. `--no-cache-dir`, as in the commands above, avoids it.

## For plugin authors

- List only what you really need; every package makes installing slower on a small Pi.
  LEDMatrix does not resolve conflicts between the packages of different plugins, so pin
  a version only if you must.
- Test the installation the way the Pi does it, with the `pip` command above.
- If the plugin needs `apt` packages, say so in its README.

## How it works

| When | Who | How |
|---|---|---|
| Installing or updating in the web interface | The web interface, as the installing user | `sudo` runs [`safe_pip_install.sh`](../scripts/fix_perms/safe_pip_install.sh), which accepts only the project's own `requirements.txt` or one under `plugin-repos/` or `plugins/`. Without the `sudo` rule it installs for the web user only, and says so |
| Loading a plugin | The display service, as root | `PluginLoader.install_dependencies()` in [`plugin_loader.py`](../src/plugin_system/plugin_loader.py); nothing happens if all requirements are met |
| Running `python3 run.py` yourself | You | Missing packages go to your own `~/.local/`. Use `sudo python3 run.py` to test what the service sees |

`--break-system-packages` is needed because Debian 12 and later otherwise refuse to let
pip install packages for the whole system.

The store's part is in [`store_install.py`](../src/plugin_system/store_install.py)
(`_install_dependencies`) and [`permission_utils.py`](../src/common/permission_utils.py)
(`install_requirements_file`), and the `sudo` rules are in
[`lib_sudoers.sh`](../scripts/install/lib_sudoers.sh).
