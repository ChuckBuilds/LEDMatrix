"""The web address on the panel is one that works: IPv4, or the device's name."""

import importlib.util
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from src.plugin_system.testing import MockCacheManager, MockPluginManager, VisualTestDisplayManager

SOURCE = Path(__file__).resolve().parent.parent / "plugin-repos" / "web-ui-info" / "manager.py"


@pytest.fixture
def module():
    spec = importlib.util.spec_from_file_location("web_ui_info_manager", SOURCE)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


@pytest.fixture
def addresses(module, monkeypatch):
    """No route yet, so the plugin asks `hostname -I`; the list is what it says."""
    listed = []

    def run(command, **_):
        if command[0] == "hostname":
            return SimpleNamespace(returncode=0, stdout=" ".join(listed) + " \n")
        return SimpleNamespace(returncode=1, stdout="")

    # The module's own names only: the real subprocess and socket stay as they are.
    monkeypatch.setattr(module, "subprocess", SimpleNamespace(
        run=run, TimeoutExpired=subprocess.TimeoutExpired))
    monkeypatch.setattr(module, "socket", MagicMock(
        socket=MagicMock(side_effect=OSError), gethostname=lambda: "ledpi",
        gethostbyname=lambda _: "127.0.1.1"))
    return listed


def make(module):
    return module.WebUIInfoPlugin("web-ui-info", {"enabled": True}, VisualTestDisplayManager(128, 32),
                                  MockCacheManager(), MockPluginManager())


def test_ipv4_is_chosen_whatever_comes_first(module, addresses):
    addresses[:] = ["fd12::5", "2001:db8::7", "192.168.1.20"]
    assert make(module).device_ip == "192.168.1.20"


def test_only_ipv6_yet_shows_the_name_and_looks_again_soon(module, addresses):
    addresses[:] = ["2001:db8::7"]
    plugin = make(module)
    plugin.display()
    name = plugin.display_manager.image.tobytes()
    plugin.current_display_mode, plugin._display_dirty = "ip", True
    plugin.display()
    assert plugin.display_manager.image.tobytes() == name
    assert plugin.get_update_interval() == 10

    addresses.append("192.168.1.20")
    plugin.last_ip_refresh = time.time() - 11
    plugin.update()
    assert plugin.device_ip == "192.168.1.20"
    assert plugin.get_update_interval() == 300


def test_it_draws_before_a_display_is_set_up(module, addresses, caplog):
    """Without panels or a network display there is an image, but no matrix."""
    plugin = make(module)
    plugin.display_manager = SimpleNamespace(
        matrix=None, width=128, height=32, image=None, clear=lambda: None, update_display=lambda: None)
    plugin.display()
    assert plugin.display_manager.image.getbbox()
    assert "Error" not in caplog.text
