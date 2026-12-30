"""display.output: the display service sending to a network display."""

import json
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
from src.frame_stream.ddp import FrameAssembler, Packetizer, parse_status, status_packet
from src.frame_stream.network_matrix import NetworkMatrix
from src.frame_stream import status
from src.display_geometry import logical_size
from src.frame_stream.settings import (
    BOTH, NetworkOutput, ReceiverSettings, added_width, is_network, network_fps, network_output,
    parse_displays, receiver_settings, wants_panels)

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


@pytest.fixture(autouse=True)
def status_file(tmp_path, monkeypatch):
    """Never the real one: a display service may be running on this machine."""
    path = tmp_path / "status.json"
    monkeypatch.setattr(status.write_status, "__defaults__", (str(path),))
    return path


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
    assert network_output(config(type="network", address=" pi.local "))[:3] == (
        "pi.local", 4048, 100)
    assert network_output(config(type="network", address="a", port="5000", fps=60.0))[:3] == (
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


def test_more_displays():
    more = [{"address": "b", "fps": 30}, {"address": "a", "port": 4049}]
    output = network_output(config(type="network", address="a", fps=60, more_displays=more))
    assert [d[:3] for d in output.displays] == [("a", 4048, 60), ("b", 4048, 30), ("a", 4049, 100)]
    assert output.pace == 100 == network_fps(config(type="network", fps=60, more_displays=more))
    assert output.parts(64) == [(0, 64)] * 3


def test_displays_side_by_side_share_the_width():
    def parts(*more, **first):
        return network_output(config(type="network", address="a", arrangement="side_by_side",
                                     more_displays=list(more), **first)).parts(64)
    assert parts() == [(0, 64)]
    assert parts({"address": "b"}) == [(0, 32), (32, 32)]
    assert parts({"address": "b"}, width=48) == [(0, 48), (48, 16)]
    for refused in ([{"address": "b"}, {"address": "c"}], [{"address": "b", "width": 64}],
                    [{"address": "b", "width": 0}]):
        with pytest.raises(ValueError, match="wide|width"):
            parts(*refused)
    with pytest.raises(ValueError, match="wide"):
        parts({"address": "b", "width": 8}, width=8)


@pytest.mark.parametrize("bad,named", [
    ({"more_displays": "b"}, "more_displays"), ({"more_displays": ["b"]}, "more_displays"),
    ({"more_displays": [{"address": str(n)} for n in range(16)]}, "more_displays"),
    ({"more_displays": [{"address": ""}]}, r"more_displays\[0\].address"),
    ({"more_displays": [{"address": "b", "fps": 0}]}, r"more_displays\[0\].fps"),
    ({"more_displays": [{"address": "a"}]}, "listed twice"),
    ({"arrangement": "above"}, "arrangement"),
])
def test_unusable_displays_are_named(bad, named):
    with pytest.raises(ValueError, match=named):
        network_output(config(type="network", address="a", **bad))


def test_the_forms_list_of_displays():
    stored = [{"address": "b", "port": 4048, "width": 32}, "odd"]
    assert parse_displays(" b 30\n\nc:4049, 50\r\nd", stored) == [
        {"address": "b", "port": 4048, "fps": 30, "width": 32},
        {"address": "c", "port": 4049, "fps": 50}, {"address": "d", "port": 4048, "fps": 100}]
    assert parse_displays("b", [{"address": " b ", "port": "4048", "width": 32}])[0]["width"] == 32
    assert parse_displays("b 30 128x32")[0] == {
        "address": "b", "port": 4048, "fps": 30, "size": "128x32"}
    assert parse_displays("b 64X32")[0]["size"] == "64X32"
    assert parse_displays("") == []
    for bad in ("b x", "b 0", "b 30 4", "b:x", ":4048", ","):
        with pytest.raises(ValueError, match="Can't read"):
            parse_displays(bad)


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


@pytest.fixture
def second():
    display = Display(32, 32)
    yield display
    display.sock.close()


def test_side_by_side_each_gets_its_part(second):
    first = Display(32, 32)
    output = NetworkOutput("127.0.0.1", first.port, 60, side_by_side=True,
                           more=(NetworkOutput("127.0.0.1", second.port, 60),))
    matrix = NetworkMatrix(64, 32, output)
    try:
        ready(first)
        ready(second)
        image = picture(RED)
        image.paste((0, 0, 255), (32, 0, 64, 32))
        canvas = matrix.CreateFrameCanvas()
        canvas.SetImage(image)
        matrix.SwapOnVSync(canvas)
        assert first.frame() == RED and second.frame() == (0, 0, 255)
    finally:
        matrix.close()
        first.sock.close()


def test_a_display_of_another_size_gets_the_picture_scaled(second):
    """Whole, in the middle, with its shape kept."""
    output = NetworkOutput("127.0.0.1", second.port, 60, size=(32, 32))
    matrix = NetworkMatrix(64, 32, output)
    try:
        ready(second)
        shown = matrix._displays[0].part_of(picture(RED))
        assert shown.size == (32, 32)
        assert shown.getbbox() == (0, 8, 32, 24)
        assert shown.getpixel((16, 16)) == RED
        canvas = matrix.CreateFrameCanvas()
        canvas.SetImage(picture(RED))
        matrix.SwapOnVSync(canvas)
        assert second.frame() == (0, 0, 0)  # its corner is above the picture
    finally:
        matrix.close()


def test_sizes():
    assert network_output(config(type="network", address="a", size="128x32")).size == (128, 32)
    assert network_output(config(type="network", address="a", size="")).size is None
    for bad in ("128", "0x32", "wide", 128):
        with pytest.raises(ValueError, match="size"):
            network_output(config(type="network", address="a", size=bad))


def test_a_slower_display_gets_fewer_frames_and_always_the_last(monkeypatch):
    """And one that can't be reached holds up neither."""
    monkeypatch.setattr(network_matrix, "RESEND_SECONDS", 60)
    fast, slow = Display(), Display()
    output = NetworkOutput("127.0.0.1", fast.port, 100, more=(
        NetworkOutput("127.0.0.1", slow.port, 30), NetworkOutput("no.invalid", 4048, 100)))
    matrix = NetworkMatrix(64, 32, output)
    try:
        ready(fast)
        ready(slow)
        seen = {}
        readers = [threading.Thread(target=lambda n=n, d=d: seen.update({n: drain(d)}))
                   for n, d in (("fast", fast), ("slow", slow))]
        for reader in readers:
            reader.start()
        canvas = matrix.CreateFrameCanvas()
        for number in range(1, 102):
            canvas.SetImage(picture((number, 0, 0)))
            canvas = matrix.SwapOnVSync(canvas)
        for reader in readers:
            reader.join(10)
        assert len(seen["fast"]) >= 95
        assert 20 <= len(seen["slow"]) <= 36
        assert seen["fast"][-1] == seen["slow"][-1] == (101, 0, 0)
    finally:
        matrix.close()
        fast.sock.close()
        slow.sock.close()


def drain(display):
    """Every picture until none has come for a while."""
    frames = []
    while (frame := display.frame(1.0)) is not None:
        frames.append(frame)
    return frames


def wait_for(condition, seconds=3.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.02)
    return False


def answer(display, matrix_address, **status):
    display.sock.sendto(status_packet({"width": 64, "height": 32, "refresh_hz": 100.0,
                                       **status}), matrix_address)


@pytest.mark.parametrize("width,logged", [(64, "answered: 64x32"), (128, "is 128x32 but")])
def test_the_displays_answer_is_logged_and_saved(display, make_matrix, monkeypatch,
                                                 caplog, status_file, width, logged):
    caplog.set_level("INFO")
    monkeypatch.setattr(network_matrix, "RESEND_SECONDS", 0.05)
    monkeypatch.setattr(network_matrix, "STATUS_WRITE_SECONDS", 0.05)
    make_matrix()
    _, server = display.sock.recvfrom(2048)
    for _ in range(3):
        answer(display, server, width=width)
    assert wait_for(lambda: status_file.exists()
                    and json.loads(status_file.read_text())["displays"][0]["display"])
    saved = json.loads(status_file.read_text())["displays"][0]
    assert saved["display"]["width"] == width
    assert (saved["width"], saved["height"], saved["problem"]) == (64, 32, None)
    assert caplog.text.count(logged) == 1


def test_what_the_web_interface_says():
    def one(**changes):
        return {"address": "pi", "width": 64, "height": 32, "answered_at": 100, "problem": None,
                "display": {"width": 64, "height": 32, "refresh_hz": 100.0, "shown": 5}, **changes}

    def says(role="network", written_at=100, others=(), **changes):
        return status.describe(role, {"role": role, "server": "srv", "written_at": written_at,
                                      "displays": [one(**changes), *others]}, now=105)
    assert says()["state"] == "ok"
    assert says(written_at=10)["state"] == "waiting"
    assert says(role="receiver")["message"] == "No picture from srv at the moment."
    assert "WLED" in says(display=None)["message"]
    assert says(answered_at=10)["state"] == "waiting"
    assert says(problem="no route")["message"] == "Can't send to pi: no route"
    assert "not shown a picture" in says(
        display={"width": 64, "height": 32, "shown": 0})["message"]
    wrong = says(display={"width": 128, "height": 32})
    assert wrong["state"] == "problem" and "is 128x32 but the picture is 64x32" in wrong["message"]
    panels = {"rows": 32, "cols": 64, "chain_length": 2, "parallel": 1, "orientation": "normal"}
    offer = {"width": 128, "height": 32, "panels": panels}
    assert says(display=offer)["panels"] == panels
    assert "panels" not in wrong and "panels" not in says()
    for odd in ({"rows": "<b>"}, {"rows": True}, {"rows": 10**9}, {"cols": 32},
                {"rows": 16, "parallel": 2, "orientation": 0}, {"rows": 8, "parallel": 4},
                {"orientation": "90"}, {"orientation": ["x"]}, {"parallel": 0}):
        assert "panels" not in says(display={**offer, "panels": {**panels, **odd}})
    odd_rows = {**panels, "rows": 9}
    assert "panels" not in says(display={"width": 128, "height": 9, "panels": odd_rows})
    several = says(display=offer, others=[one(address="two")])
    assert several["state"] == "problem" and "panels" not in several
    assert [line.split(" is ")[0] for line in several["message"].splitlines()] == [
        "The display at pi", "The display at two"]
    part = says(display=offer, whole=False)
    assert "its part of the picture is 64x32" in part["message"] and "panels" not in part
    assert status.describe("network", {})["state"] == "waiting"
    assert status.describe("network", {"role": "receiver", "written_at": 100}, 100)["state"] == "waiting"


def test_status_packets_are_not_pictures_and_the_reverse():
    raw = status_packet({"width": 1})
    assert parse_status(raw) == {"width": 1}
    assembler = FrameAssembler(64, 32)
    assert assembler.add(raw, 0.0) is None and assembler.malformed == 1
    for bad in (b"", raw[:-1], raw + b" ", raw[:10] + b"x" * (len(raw) - 10),
                Packetizer(64, 32).packets(bytes(6144))[0],
                raw[:9] + b"\x02" + b"[]"):
        assert parse_status(bad) is None


# --- the display service --------------------------------------------------

def run_display_manager(body, port):
    """Run code against a real DisplayManager where rgbmatrix isn't installed."""
    code = f"""
import os, sys, time
os.environ.pop('EMULATOR', None)
sys.modules['rgbmatrix'] = None
from PIL import Image
from src.display_manager import DisplayManager
from src.frame_stream import network_matrix
network_matrix.write_status = lambda status: None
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


# --- panels here and network displays together ----------------------------

def both(arrangement="same", hardware=None, **display):
    return {"display": {"output": {
        "type": BOTH, "address": "a", "fps": 50, "arrangement": arrangement, **display.pop("output", {})},
        "hardware": hardware or {"rows": 32, "cols": 64, "chain_length": 2}, **display}}


def test_panels_here_and_network_displays():
    cfg = both()
    assert wants_panels(cfg) and not is_network(cfg) and network_fps(cfg) is None
    assert network_output(cfg).parts(128) == [(0, 128)]
    assert added_width(cfg) == 0 and logical_size(cfg) == (128, 32)
    wide = both("side_by_side", output={"more_displays": [{"address": "b", "width": 64}]})
    assert added_width(wide) == 192 and logical_size(wide) == (320, 32)
    assert network_output(wide).parts(192) == [(0, 128), (128, 64)]


def test_one_wide_picture_cannot_be_double_sided():
    cfg = both("side_by_side", double_sided={"enabled": True, "copies": 2})
    with pytest.raises(ValueError, match="double-sided"):
        network_output(cfg)
    assert added_width(cfg) == 0


class HerePanel:
    """The panel library's matrix, as far as DisplayManager needs it."""

    def __init__(self, options=None):
        self.width, self.height, self.brightness, self.swapped = 64, 32, 100, []

    def CreateFrameCanvas(self):
        return network_matrix.NetworkCanvas(self.width, self.height)

    def SwapOnVSync(self, canvas, hold=1):
        self.swapped.append(canvas.image.copy())
        return canvas

    def Clear(self):
        pass


@pytest.fixture
def manager(monkeypatch, status_file):
    from src import display_manager
    made = []

    def make(display, arrangement, **output):
        monkeypatch.setattr(display_manager.DisplayManager, "_open_panel_matrix",
                            lambda self: HerePanel())
        monkeypatch.setattr(display_manager, "_RGBMATRIX_ERROR", None)
        monkeypatch.setattr(display_manager.DisplayManager, "_instance", None)
        monkeypatch.setenv("EMULATOR", "false")
        made.append(display_manager.DisplayManager(both(
            arrangement, {"rows": 32, "cols": 64, "chain_length": 1, "brightness": 100},
            output={"address": "127.0.0.1", "port": display.port, "fps": 100, **output})))
        return made[-1]
    yield make
    for one in made:
        one.cleanup()


def until(display, color):
    return any(display.frame() == color for _ in range(20))


def test_the_same_picture_here_and_on_the_network(display, manager):
    dm = manager(display, "same")
    assert dm.width == 64
    dm.image.paste(RED, (0, 0, 64, 32))
    dm.update_display()
    assert until(display, RED)
    assert dm.matrix.swapped[-1].getpixel((0, 0)) == RED


def test_the_picture_goes_on_across_the_network_display(display, manager):
    dm = manager(display, "side_by_side")
    assert (dm.width, dm.image.size) == (128, (128, 32))
    dm.image.paste((0, 0, 255), (0, 0, 64, 32))
    dm.image.paste(RED, (64, 0, 128, 32))
    dm.update_display()
    assert until(display, RED)
    here = dm.matrix.swapped[-1]
    assert here.size == (64, 32) and here.getpixel((63, 0)) == (0, 0, 255)


def test_unusable_network_settings_leave_the_panels_here_working(display, manager):
    dm = manager(display, "same", port=0)
    dm.image.paste(RED, (0, 0, 64, 32))
    dm.update_display()
    assert dm.matrix.swapped[-1].getpixel((0, 0)) == RED


def test_dimming_reaches_the_network_display(display, manager):
    dm = manager(display, "same")
    dm.set_brightness(50)
    dm.image.paste(RED, (0, 0, 64, 32))
    dm.update_display()
    assert until(display, (128, 0, 0))


# --- a device that shows the picture --------------------------------------

@pytest.mark.parametrize("receiver", [
    None, "yes", {}, {"enabled": False, "server": "a"}, {"enabled": "true", "server": "a"}])
def test_devices_run_plugins_by_default(receiver):
    assert receiver_settings({"display": {"receiver": receiver}}) is None


def test_receiver_settings():
    def read(**receiver):
        return receiver_settings({"display": {"receiver": {"enabled": True, **receiver}}})
    assert read(server=" srv ") == ReceiverSettings("srv", 4048)
    for bad, named in (({}, "server"), ({"server": "a", "port": 0}, "port"),
                       ({"server": "a\0b"}, "server")):
        with pytest.raises(ValueError, match=f"display.receiver.{named}"):
            read(**bad)


class FakePanel:
    """Panels refreshing at 100 Hz that remember what they showed."""

    def __init__(self, width, height):
        self.width, self.height, self.shown = width, height, []

    def CreateFrameCanvas(self):
        return self

    def SetImage(self, image):
        self.image = image

    def SwapOnVSync(self, canvas):
        time.sleep(0.01 - time.monotonic() % 0.01)
        self.shown.append(self.image.getpixel((0, 0)))
        return canvas


class FakeDisplay:
    ip = None
    config = {"display": {"hardware": {"rows": 32}}}

    def __init__(self, width=64, height=32):
        self.matrix = FakePanel(width, height)
        self.mirrored = []

    def local_ip(self, server=""):
        self.asked_about = server
        return self.ip

    def message_image(self, lines):
        self.said = lines
        return picture((9, 9, 9), (self.matrix.width, self.matrix.height))

    def mirror(self, image, moving):
        self.mirrored.append((image.getpixel((0, 0)), moving))


def test_server_and_receiver_together(monkeypatch, status_file):
    """The whole way: drawn on the server, shown on the panel, status back."""
    from src.frame_stream import receiver as receiver_module

    monkeypatch.setattr(receiver_module, "NO_SIGNAL_SECONDS", 0.3)
    monkeypatch.setattr(receiver_module, "STATUS_SECONDS", 0.05)
    of_receiver = []
    monkeypatch.setattr(receiver_module, "write_status", of_receiver.append)
    monkeypatch.setattr(network_matrix, "RESEND_SECONDS", 0.05)
    monkeypatch.setattr(network_matrix, "STATUS_WRITE_SECONDS", 0.05)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    sock.setblocking(False)
    port = sock.getsockname()[1]
    display, said = FakeDisplay(), []
    panels = receiver_module.PanelReceiver(
        display, sock, ReceiverSettings("127.0.0.1", port), 100.0, said.append)
    thread = threading.Thread(target=panels.run)
    thread.start()
    matrix = NetworkMatrix(64, 32, NetworkOutput("127.0.0.1", port, 100))
    try:
        canvas = matrix.CreateFrameCanvas()
        for number in range(60):
            canvas.SetImage(picture((number + 20, 0, 0)))
            canvas = matrix.SwapOnVSync(canvas)
        assert wait_for(lambda: (79, 0, 0) in display.matrix.shown)
        assert wait_for(lambda: status_file.exists()
                        and json.loads(status_file.read_text())["displays"][0]["display"])
        reds = [r for r, g, _ in display.matrix.shown if g == 0 and r >= 20]
        assert reds == sorted(reds) and len(set(reds)) >= 50
        assert any(moving for _, moving in display.mirrored)
        assert of_receiver[0]["received_at"] is None
        assert status.describe("receiver", {**of_receiver[-1], "written_at": time.time()}) == {
            "state": "ok", "message": "Showing the picture from 127.0.0.1."}
        assert status.describe("network", status.read_status(str(status_file)))["state"] == "ok"

        matrix.close()
        assert wait_for(lambda: any("no signal" in text for text in said))
        assert wait_for(lambda: of_receiver[-1]["received_at"] is None)
        assert wait_for(lambda: display.matrix.shown[-1] == (9, 9, 9))
        # The preview keeps being offered it, or it would count as stale.
        offered = len(display.mirrored)
        assert wait_for(lambda: len(display.mirrored) >= offered + 2)
        assert display.mirrored[-1] == ((9, 9, 9), False)

        matrix = NetworkMatrix(64, 32, NetworkOutput("127.0.0.1", port, 100))
        canvas = matrix.CreateFrameCanvas()
        canvas.SetImage(picture(RED))
        matrix.SwapOnVSync(canvas)
        assert wait_for(lambda: display.matrix.shown[-1] == RED)
    finally:
        matrix.close()
        matrix._thread.join(5)  # or it writes to the real status file
        panels.stop()
        thread.join(5)
        sock.close()
    assert not thread.is_alive()


def test_no_signal_shows_the_address(monkeypatch):
    from src.frame_stream import receiver as receiver_module
    monkeypatch.setattr(receiver_module, "LOOKUP_SECONDS", 0.0)
    monkeypatch.setattr(receiver_module.socket, "gethostbyname", lambda _name: "127.0.0.1")
    display = FakeDisplay()
    panels = receiver_module.PanelReceiver(
        display, None, ReceiverSettings("srv", 4048), 100.0, lambda _text: None)
    panels._show_no_signal()
    assert display.said == ["No signal"]
    display.ip = "10.0.0.7"  # Wi-Fi is up now
    panels._look_up_server()
    panels.receiver.last_packet = 1.0  # packets of the wrong size: no lookups now
    panels._refresh_address()
    assert display.said == ["No signal", "10.0.0.7"]
    assert display.asked_about == "127.0.0.1"
    shown = len(display.matrix.shown)
    panels._refresh_address()
    assert len(display.matrix.shown) == shown


def test_the_panel_settings_a_display_sends():
    from src.frame_stream.receiver import panel_layout
    assert panel_layout({}) == {"rows": 32, "cols": 64, "chain_length": 2, "parallel": 1,
                                "orientation": "normal"}
    own = {"rows": 48, "cols": 96, "chain_length": 2, "orientation": "180"}
    assert panel_layout({"hardware": own}) == {**own, "parallel": 1}
    assert panel_layout({"hardware": {**own, "pixel_mapper_config": "U-mapper"}}) is None


def test_a_status_that_cannot_be_written_is_no_error(tmp_path):
    nested = []
    for _ in range(100_000):
        nested = [nested]
    target = tmp_path / "status.json"
    network_matrix.write_status({"display": nested}, str(target))
    assert list(tmp_path.iterdir()) == []


def test_without_panels_the_script_stops_and_the_service_waits():
    body = """
from src.frame_stream.receiver import run_receiver
from src.frame_stream.settings import ReceiverSettings
import src.display_manager, signal
src.display_manager.DisplayManager._open_panel_matrix = lambda self: 1 / 0
src.display_manager._RGBMATRIX_ERROR = None
signal.setitimer(signal.ITIMER_REAL, 2)
signal.signal(signal.SIGALRM, lambda *_: os.kill(os.getpid(), signal.SIGTERM))
print("returned", run_receiver(config(), ReceiverSettings("127.0.0.1", 0), fail_without_panel=FAIL))
"""
    script = run_display_manager(body.replace("FAIL", "True"), 4048)
    assert script.returncode == 1 and "could not open the panels" in script.stderr
    service = run_display_manager(body.replace("FAIL", "False"), 4048)
    assert service.returncode == 0 and "returned None" in service.stdout, service.stderr


def test_the_receiver_drives_all_its_panels():
    from src.frame_stream.receiver import panel_config
    config = {"timezone": "UTC", "display": {
        "output": {"type": "network"}, "double_sided": {"enabled": True},
        "hardware": {"rows": 32}}}
    changed = panel_config(config, refresh_hz=120, software_timing=True)
    assert changed == {"timezone": "UTC", "display": {"hardware": {
        "rows": 32, "limit_refresh_rate_hz": 120, "disable_hardware_pulsing": True}}}
    assert config["display"]["hardware"] == {"rows": 32}


@pytest.mark.parametrize("receiver,expected", [
    ({"enabled": True, "server": "a"}, "receiver"),
    ({"enabled": True, "server": ""}, "controller"),
    ({"enabled": False}, "controller")])
def test_run_py_starts_the_right_one(receiver, expected):
    code = f"""
import runpy, sys, types
sys.argv = ['run.py']
import src.config_manager as cm
cm.ConfigManager.load_config = lambda self: {{'display': {{'receiver': {receiver!r}}}}}
for name, label in (('src.frame_stream.receiver', 'receiver'),
                    ('src.display_controller', 'controller')):
    module = types.ModuleType(name)
    module.main = lambda *a, label=label: print('started', label)
    sys.modules[name] = module
runpy.run_path('run.py', run_name='__main__')
"""
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, text=True,
                          capture_output=True, timeout=60)
    assert f"started {expected}" in done.stdout, done.stderr


def test_the_address_is_found_without_a_way_to_the_internet(monkeypatch):
    from src.display_manager import DisplayManager
    routes = {"10.0.0.1": "10.0.0.7"}
    monkeypatch.setattr(DisplayManager, "_local_ip",
                        staticmethod(lambda towards="8.8.8.8": routes.get(towards)))
    display = DisplayManager.__new__(DisplayManager)
    assert display.local_ip("10.0.0.1") == "10.0.0.7"
    assert display.local_ip() is None
