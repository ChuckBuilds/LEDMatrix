"""Asking for the WiFi status must not start a scan, which interrupts WiFi."""

from unittest.mock import MagicMock

import pytest

from src import wifi_manager
from src.wifi_manager import WiFiManager


@pytest.fixture
def commands(monkeypatch):
    """Every command run, answered as by a Pi connected to HomeNet."""
    ran = []

    def run(command, **_kwargs):
        ran.append(command)
        fields = command[3] if len(command) > 3 else ""
        answer = {
            "DEVICE,TYPE,STATE": "wlan0:wifi:connected\n",
            "active,ssid": "no:Other\nyes:HomeNet\n",
            "SSID,SIGNAL": "Other:30\nHomeNet:71\n",
            "IP4.ADDRESS": "IP4.ADDRESS[1]:192.168.1.20/24\n",
        }.get(fields)
        # NetworkManager refuses the query for both SSID and signal
        return MagicMock(returncode=0 if answer else 2, stdout=answer or "", stderr="")

    monkeypatch.setattr(wifi_manager.subprocess, "run", run)
    return ran


def test_the_status_comes_from_the_list_without_a_scan(commands):
    manager = WiFiManager.__new__(WiFiManager)
    manager._is_ap_mode_active = lambda: False
    status = manager._get_status_nmcli()
    assert (status.connected, status.ssid, status.signal) == (True, "HomeNet", 71)
    lists = [c for c in commands if c[-4:-2] == ["wifi", "list"] or c[-2:] == ["device", "wifi"]]
    assert len(lists) == 2
    assert all(c[-3:] == ["list", "--rescan", "no"] for c in lists)
