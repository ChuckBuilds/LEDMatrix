"""display.output: the display service sending to a network display."""

import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from PIL import Image

from src.common import scroll_config
from src.frame_stream import network_matrix
from src.frame_stream.ddp import FrameAssembler
from src.frame_stream.network_matrix import NetworkMatrix
from src.frame_stream.settings import (
    NetworkOutput, is_network, network_fps, network_output)

ROOT = Path(__file__).resolve().parent.parent
RED = (255, 0, 0)


class Display:
    """A network display on this machine."""

    def __init__(self, width=64, height=32):
        self.size = (width, height)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.assembler = FrameAssembler(width, height)

    def frame(self, timeout=2.0):
        """The next picture's colour at the top left, or None."""
        self.sock.settimeout(timeout)
        try:
            while True:
                rgb = self.assembler.add(self.sock.recv(2048), time.monotonic())
                if rgb is not None:
                    return tuple(rgb[:3])
        except TimeoutError:
            return None


@pytest.fixture
def display():
    display = Display()
    yield display
    display.sock.close()


@pytest.fixture
def make_matrix(display):
    made = []

    def make(fps=60, address="127.0.0.1", **kwargs):
        made.append(NetworkMatrix(*display.size, NetworkOutput(address, display.port, fps),
                                  **kwargs))
        return made[-1]
    yield make
    for matrix in made:
        matrix.close()


def ready(display):
    """Skip the black picture sent once the address is known."""
    assert display.frame() == (0, 0, 0)


def picture(color, size=(64, 32)):
    return Image.new("RGB", size, color)


# --- settings -------------------------------------------------------------

def config(**output):
    return {"display": {"output": output, "hardware": {"rows": 32, "cols": 64,
                                                       "chain_length": 1}}}


@pytest.mark.parametrize("cfg", [
    None, {}, {"display": None}, {"display": {"output": None}},
    {"display": {"output": "network"}}, config(), config(type="panels", address="x")])
def test_panels_are_the_default(cfg):
    assert not is_network(cfg)
    assert network_output(cfg) is None and network_fps(cfg) is None


def test_network_settings():
    assert network_output(config(type="network", address=" pi.local ")) == (
        "pi.local", 4048, 100)
    assert network_output(config(type="network", address="a", port="5000", fps=60.0)) == (
        "a", 5000, 60)


@pytest.mark.parametrize("bad,named", [
    ({"address": ""}, "address"), ({"address": None}, "address"),
    ({"address": "pi\0.local"}, "address"), ({"port": 10**400}, "port"),
    ({"fps": 10**400}, "fps"),
    ({"port": 0}, "port"), ({"port": 70000}, "port"), ({"port": "x"}, "port"),
    ({"fps": 0}, "fps"), ({"fps": 500}, "fps"), ({"fps": 29.97}, "fps"),
    ({"fps": float("nan")}, "fps"), ({"fps": True}, "fps"), ({"type": "wifi"}, "type"),
])
def test_unusable_settings_are_named(bad, named):
    with pytest.raises(ValueError, match=f"display.output.{named}"):
        network_output(config(**{"type": "network", "address": "a", **bad}))


def test_scroll_speeds_follow_the_frame_rate():
    assert scroll_config.refresh_hz_from_config(config(type="network", fps=60)) == 60
    assert scroll_config.refresh_hz_from_config(config(type="network", fps="?")) == 100
    assert scroll_config.refresh_hz_from_config(config(type="network", fps=10**400)) == 100
    assert scroll_config.refresh_hz_from_config(config()) == 100
    # Panels opened here directly (scripts/scroll_speeds.py) keep their own rate.
    assert scroll_config.panel_refresh_hz_from_config(config(type="network", fps=60)) == 100


# --- sending --------------------------------------------------------------

def test_a_swapped_frame_arrives(display, make_matrix):
    matrix = make_matrix()
    ready(display)
    first = matrix.CreateFrameCanvas()
    first.SetImage(picture(RED))
    free = matrix.SwapOnVSync(first)
    assert display.frame() == RED
    assert free is not first  # drawing on it can't change what is showing


def test_swaps_are_paced(display, make_matrix):
    matrix = make_matrix(fps=50)
    canvas = matrix.SwapOnVSync(matrix.CreateFrameCanvas())
    start = time.monotonic()
    for _ in range(10):
        canvas = matrix.SwapOnVSync(canvas)
    assert time.monotonic() - start == pytest.approx(0.2, abs=0.05)
    start = time.monotonic()
    for _ in range(3):
        canvas = matrix.SwapOnVSync(canvas, 3)
    assert time.monotonic() - start == pytest.approx(0.18, abs=0.05)


def test_brightness_scales_the_picture(display, make_matrix):
    matrix = make_matrix(brightness=50)
    ready(display)
    canvas = matrix.CreateFrameCanvas()
    canvas.SetImage(picture((255, 100, 0)))
    matrix.SwapOnVSync(canvas)
    assert display.frame() == (128, 50, 0)
    assert matrix.brightness == 50
    matrix.brightness = 100
    canvas = matrix.CreateFrameCanvas()
    canvas.SetImage(picture((255, 100, 0)))
    matrix.SwapOnVSync(canvas)
    assert display.frame() == (255, 100, 0)


def test_a_still_picture_is_resent(display, make_matrix, monkeypatch):
    monkeypatch.setattr(network_matrix, "RESEND_SECONDS", 0.1)
    matrix = make_matrix()
    ready(display)
    canvas = matrix.CreateFrameCanvas()
    canvas.SetImage(picture(RED))
    matrix.SwapOnVSync(canvas)
    assert [display.frame() for _ in range(4)] == [RED] * 4


def test_clear_does_not_flash_black(display, make_matrix):
    matrix = make_matrix()
    ready(display)
    canvas = matrix.CreateFrameCanvas()
    canvas.SetImage(picture(RED))
    free = matrix.SwapOnVSync(canvas)
    assert display.frame() == RED
    matrix.Clear()
    free.SetImage(picture((0, 255, 0)))
    matrix.SwapOnVSync(free)
    assert display.frame() == (0, 255, 0)


def test_close_sends_the_last_picture_and_stops(display, make_matrix):
    matrix = make_matrix()
    ready(display)
    matrix.close()
    matrix.close()
    assert display.frame() == (0, 0, 0)
    assert display.frame(0.2) is None
    matrix._thread.join(2)
    assert not matrix._thread.is_alive()


def test_an_unknown_address_is_logged_once_and_retried(display, make_matrix,
                                                       monkeypatch, caplog):
    answers = [OSError("no such host"), OSError("no such host"), "127.0.0.1"]

    def look_up(_name):
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        if isinstance(answer, OSError):
            raise answer
        return answer
    monkeypatch.setattr(network_matrix.socket, "gethostbyname", look_up)
    monkeypatch.setattr(network_matrix, "LOOKUP_RETRY_SECONDS", 0.05)
    monkeypatch.setattr(network_matrix, "RESEND_SECONDS", 0.05)
    matrix = make_matrix(address="pi.local")
    matrix.SwapOnVSync(matrix.CreateFrameCanvas())  # doesn't raise
    assert display.frame() == (0, 0, 0)
    assert caplog.text.count("could not look up") == 1


def test_a_slow_lookup_does_not_stop_the_resends(display, make_matrix, monkeypatch):
    calls, release = [], threading.Event()

    def look_up(_name):
        calls.append(1)
        if len(calls) > 1:
            release.wait(10)
        return "127.0.0.1"
    monkeypatch.setattr(network_matrix.socket, "gethostbyname", look_up)
    monkeypatch.setattr(network_matrix, "LOOKUP_SECONDS", 0.05)
    monkeypatch.setattr(network_matrix, "RESEND_SECONDS", 0.05)
    make_matrix(address="pi.local")
    try:
        ready(display)
        deadline = time.monotonic() + 5
        while len(calls) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert len(calls) == 2
        while display.frame(0.01) is not None and time.monotonic() < deadline:
            pass  # sent before the lookup got stuck
        assert [display.frame(1) for _ in range(3)] == [(0, 0, 0)] * 3
    finally:
        release.set()


def test_a_network_failure_never_reaches_the_render_loop(make_matrix, caplog):
    matrix = make_matrix(address="255.255.255.255")  # broadcasting is refused
    time.sleep(0.1)
    canvas = matrix.CreateFrameCanvas()
    for _ in range(5):
        canvas = matrix.SwapOnVSync(canvas)
    assert caplog.text.count("could not send") == 1


# --- the display service --------------------------------------------------

def run_display_manager(body, port):
    """Run code against a real DisplayManager where rgbmatrix isn't installed."""
    code = f"""
import os, sys, time
os.environ.pop('EMULATOR', None)
sys.modules['rgbmatrix'] = None
from PIL import Image
from src.display_manager import DisplayManager
def config(**output):
    return {{'display': {{'hardware': {{'rows': 32, 'cols': 64, 'chain_length': 1,
                                     'brightness': 100}},
            'output': {{'type': 'network', 'address': '127.0.0.1', 'port': {port},
                       **output}}}}}}
{body}
"""
    return subprocess.run([sys.executable, "-c", code], cwd=ROOT, text=True,
                          capture_output=True, timeout=60)


def test_display_manager_sends_what_plugins_draw(display):
    done = run_display_manager("""
dm = DisplayManager(config(fps=60), suppress_test_pattern=True)
assert (dm.width, dm.height, dm.refresh_hz) == (64, 32, 60.0)
time.sleep(0.2)
dm.image.paste((255, 0, 0), (0, 0, 64, 32))
dm.update_display()
assert dm.set_brightness(50) and dm.get_brightness() == 50
dm.update_display()
dm.cleanup()
""", display.port)
    assert done.returncode == 0, done.stderr
    seen = []
    while (color := display.frame(0.2)) is not None:
        seen.append(color)
    assert seen == [(0, 0, 0), RED, (128, 0, 0), (0, 0, 0)]


def test_double_sided_sends_the_whole_chain():
    display = Display(128, 32)
    done = run_display_manager("""
cfg = config()
cfg['display']['hardware']['chain_length'] = 2
cfg['display']['double_sided'] = {'enabled': True, 'copies': 2}
dm = DisplayManager(cfg, suppress_test_pattern=True)
assert (dm.width, dm.height) == (64, 32)
time.sleep(0.2)
dm.image.paste((255, 0, 0), (0, 0, 64, 32))
dm.update_display()
""", display.port)
    assert done.returncode == 0, done.stderr
    assert [display.frame(), display.frame()] == [(0, 0, 0), RED]
    display.sock.close()


def test_bad_settings_fall_back_and_say_why():
    done = run_display_manager("""
dm = DisplayManager(config(address='', fps=60), suppress_test_pattern=True)
assert dm.matrix is None and (dm.width, dm.height) == (64, 32)
assert dm.refresh_hz == 100  # nothing is sent, so not the network rate
""", 4048)
    assert done.returncode == 0, done.stderr
    assert "display.output.address is empty" in done.stdout + done.stderr


def test_a_misspelled_type_is_refused_not_taken_for_panels():
    done = run_display_manager("""
dm = DisplayManager(config(type='netwrok'), suppress_test_pattern=True)
assert dm.matrix is None
""", 4048)
    assert done.returncode == 0, done.stderr
    assert "display.output.type 'netwrok' is not" in done.stdout + done.stderr


def test_panels_still_need_the_panel_library():
    done = run_display_manager("""
for name in ('RGBMatrix', 'RGBMatrixOptions'):
    try:
        exec(f'from src.display_manager import {name}')
    except ImportError:
        pass
    else:
        sys.exit(3)
DisplayManager(config(type='panels'))
""", 4048)
    assert done.returncode == 1 and "ModuleNotFoundError" in done.stderr
