"""One ticker across displays of different heights (src/vegas_mode/joined.py)."""
import contextlib
import json
import socket
import time
from types import SimpleNamespace

import pytest
from PIL import Image

from src import display_layout
from src.copies import follower, leader
from src.copies.identity import COPY_ENV
from src.display_geometry import physical_size
from src.display_layout import Row
from src.display_manager import DisplayManager
from src.frame_stream import network_matrix, status
from src.frame_stream.ddp import FrameAssembler, status_query
from src.frame_stream.settings import (
    is_joined, joined_rows, joined_size, network_fps, network_output, other_sizes)
from src.vegas_mode import joined
from src.vegas_mode.config import VegasModeConfig
from src.vegas_mode.joined import JoinedTicker, stack
from src.vegas_mode.render_pipeline import RenderPipeline

RED, GREEN, BLUE = (255, 0, 0), (0, 255, 0), (0, 0, 255)
BANDS = [Row("64x32", 32, 1), Row("64x48", 48, 1)]


@pytest.fixture(autouse=True)
def no_emulator(monkeypatch):
    monkeypatch.delenv("EMULATOR", raising=False)
    monkeypatch.delenv(COPY_ENV, raising=False)


def config(*displays, arrangement="chain"):
    """``displays`` as (width, height, fps, port)."""
    found = {"display": {"output": {"type": "network"}}}
    display_layout.save_form(found, [
        {"name": f"d{n}", "address": "127.0.0.1", "width": w, "height": h, "fps": fps, "port": port}
        for n, (w, h, fps, port) in enumerate(displays, 1)], arrangement)
    return found


MIXED = ((64, 32, 40, 5001), (64, 32, 50, 5002), (96, 48, 50, 5003), (128, 32, 100, 5004))


# -- who draws and sends what ---------------------------------------------------

def test_neighbours_of_the_same_height_share_a_picture(monkeypatch):
    cfg = config(*MIXED)
    # The two first ones together are as large as the last, so one process draws for both.
    assert physical_size(cfg) == (128, 32) and other_sizes(cfg) == ["96x48"]
    ours = network_output(cfg)
    assert [(d.port, d.wide) for d in ours.displays] == [
        (5001, (0, 0)), (5002, (64, 0)), (5004, (224, 0))]
    assert ours.parts(128) == [(0, 64), (64, 64), (0, 128)]
    assert [(d.port, d.wide, d.height) for d in ours.others] == [(5003, (128, 32), 48)]
    assert joined_size(cfg) == (352, 80) and is_joined(cfg)
    assert network_fps(cfg) == ours.pace == 40  # all get every frame
    monkeypatch.setenv(COPY_ENV, "96x48")
    theirs = network_output(cfg)
    assert [d.port for d in theirs.displays] == [5003] and not theirs.others
    assert theirs.wide is None and joined_size(cfg) is None and is_joined(cfg)
    assert network_fps(cfg) == theirs.pace == 40


def test_a_double_sided_setting_that_is_no_object_counts_as_off():
    cfg = config(*MIXED)
    cfg["display"]["double_sided"] = "disabled"
    assert network_output(cfg).others
    cfg["display"]["double_sided"] = {"enabled": True}
    with pytest.raises(display_layout.LayoutError, match="double-sided"):
        network_output(cfg)


def test_nothing_is_joined_without_different_heights():
    assert not is_joined(config(*MIXED[:2])) and joined_size(config(*MIXED[:2])) is None
    assert not is_joined(config(*MIXED, arrangement="mirror")) and not is_joined({})
    assert network_output(config(*MIXED[:2])).others == ()


# -- the strip --------------------------------------------------------------------

def image(width, height, colour=RED):
    return Image.new("RGB", (width, height), colour)


def test_each_item_starts_at_the_same_place_at_every_height():
    found = stack([[image(10, 32), image(30, 32)], [image(25, 48, GREEN), image(20, 48, GREEN)]],
                  BANDS, VegasModeConfig())
    assert [one.size for one in found] == [(25, 80), (30, 80)]
    first = found[0]
    assert first.getpixel((9, 31)) == RED and first.getpixel((10, 31)) == (0, 0, 0)
    assert first.getpixel((0, 32)) == first.getpixel((24, 79)) == GREEN


def test_different_numbers_of_items_count_as_one():
    found = stack([[image(10, 32)] * 3, [image(25, 48, GREEN)]], BANDS, VegasModeConfig())
    assert len(found) == 1 and found[0].width > 30
    assert found[0].getpixel((found[0].width - 1, 0)) == RED


def test_a_height_without_an_answer_stays_black():
    found = stack([[image(10, 32)], None], BANDS, VegasModeConfig())
    assert [one.size for one in found] == [(10, 80)]
    assert found[0].crop((0, 32, 10, 80)).getbbox() is None


def test_the_others_are_asked_before_this_process_draws():
    order, wides = [], []
    manager = SimpleNamespace(show_wide=wides.append, end_wide=lambda: wides.append(None))

    def ask(plugin_id):
        order.append(f"ask {plugin_id}")
        return lambda wanted=True: order.append("wait" if wanted else "forget") or {
            "64x48": [image(20, 48, GREEN)]}
    ticker = JoinedTicker(BANDS, (128, 80), manager, ask, set, lambda: order.append("started"))
    found = ticker.content("news", VegasModeConfig(), lambda: order.append("draw") or [image(9, 32)])
    assert order == ["ask news", "draw", "wait"] and found[0].size == (20, 80)
    del order[:]
    assert ticker.content("news", VegasModeConfig(), lambda: []) == []
    with pytest.raises(ZeroDivisionError):
        ticker.content("news", VegasModeConfig(), lambda: 1 / 0)
    assert order == ["ask news", "forget"] * 2
    del order[:]
    ticker.show(image(1, 1))
    ticker.show(image(1, 1))
    ticker.stop()
    ticker.stop()
    ticker.show(image(1, 1))
    assert order == ["started", "started"] and wides.count(None) == 1


def test_the_strip_begins_again_when_another_size_comes_up(monkeypatch):
    up, clock = set(), [0.0]
    monkeypatch.setattr(joined.time, "monotonic", lambda: clock[0])
    ticker = JoinedTicker(BANDS, (128, 80), None, None, lambda: set(up), None)

    def lacks():
        clock[0] += 1
        return ticker.lacks_a_size()
    ticker.begin()
    assert not lacks()
    up.add("64x48")
    assert lacks()
    ticker.begin()
    assert not lacks()
    up.clear()
    assert not lacks()  # it ended
    up.add("64x48")
    assert lacks()  # and was started again


# -- LEDs further apart ------------------------------------------------------------

def spaced(*displays):
    """``displays`` as (width, height, LED spacing)."""
    cfg = config(*((w, h, 50, 5001 + n) for n, (w, h, _) in enumerate(displays)))
    for entry, (_, _, pitch) in zip(cfg["displays"].values(), displays):
        if pitch:
            entry["pitch_mm"] = pitch
    return cfg


@pytest.mark.parametrize("pitches, steps", [
    ((4, 2.5, 2.5), (8, 5, 5)), ((2, 4, 6), (1, 2, 3)), ((2.5, 2.5, 2.5), (1, 1, 1)),
    ((4, None, 2.5), (1, 1, 1)), ((1.86, 2.5, 1.86), (3, 4, 3)), ((1, 20, 10), (1, 20, 10))])
def test_a_pixel_is_as_many_columns_as_its_leds_are_apart(pitches, steps):
    cfg = spaced(*((64, 32, pitch) for pitch in pitches))
    places = [place for picture in display_layout.pictures(display_layout.read_screen(cfg))
              for place in picture.places]
    assert tuple(place.step for place in sorted(places, key=lambda p: p.display.port)) == steps
    assert is_joined(cfg) == (len(set(steps)) > 1)


def test_displays_with_other_spacing_in_the_strip():
    cfg = spaced((128, 32, 4), (96, 48, 2.5), (128, 32, 2.5))
    assert joined_rows(cfg) == (Row("128x32", 32, 8), Row("128x32", 32, 5), Row("96x48", 48, 5))
    assert joined_size(cfg) == (128 * 8 + 96 * 5 + 128 * 5, 112)
    ours = network_output(cfg)
    # One process draws the two of the same size, and both are its own.
    assert [(d.port, d.wide, d.wide_step) for d in ours.displays] == [(5001, (0, 0), 8), (5003, (1504, 32), 5)]
    assert [(d.port, d.wide, d.wide_step) for d in ours.others] == [(5002, (1024, 64), 5)]
    assert other_sizes(cfg) == ["96x48"]


def test_every_display_shows_its_own_pixels_wherever_the_ticker_is():
    import random
    noise = [Image.frombytes("RGB", (200, h), random.Random(h).randbytes(200 * h * 3)) for h in (32, 48)]
    bands = [Row("64x32", 32, 8), Row("64x48", 48, 5)]
    strip, = stack([[one] for one in noise], bands, VegasModeConfig())
    assert strip.size == (1600, 80)
    for at in range(0, 300, 7):
        for original, band, top in zip(noise, bands, (0, 32)):
            box = (at, top, at + 64 * band.step, top + band.height)
            seen = network_matrix.part_of(strip, box, (64, band.height))
            first = (at + band.step // 2) // band.step  # never more than half a pixel off
            assert seen.tobytes() == original.crop((first, 0, first + 64, band.height)).tobytes(), at


def test_speed_and_gaps_are_those_of_the_closest_leds():
    made = {}
    for step in (1, 5):
        ticker = JoinedTicker([Row("64x32", 32, 8), Row("64x48", 48, step)], (640, 80), None, None, set, None)
        manager = SimpleNamespace(width=64, height=32, refresh_hz=50, max_scroll_step=None)
        made[step] = RenderPipeline(VegasModeConfig(scroll_speed=50), manager, None, joined=ticker)
    one, five = made[1], made[5]
    assert five.scroll_helper.fixed_pixels_per_frame == 5 * one.scroll_helper.fixed_pixels_per_frame == 5
    assert five.scroll_helper.scroll_speed == 5 * one.scroll_helper.scroll_speed
    assert five.config.separator_width == 5 * one.config.separator_width
    five.update_config(VegasModeConfig(scroll_speed=100, separator_width=10))
    assert five.config.separator_width == 50 and five.scroll_helper.fixed_pixels_per_frame == 10


# -- sending ------------------------------------------------------------------------

class Screen:
    """A stand-in display that keeps the last picture."""

    def __init__(self, width, height):
        self.size = (width, height)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(0.3)
        self.port = self.sock.getsockname()[1]
        self.assembler = FrameAssembler(width, height)

    def latest(self):
        """The top left pixel of the last picture to arrive in the next 0.3 seconds."""
        found, end = None, time.monotonic() + 0.3
        try:
            while time.monotonic() < end:
                found = self.assembler.add(self.sock.recvfrom(2048)[0], time.monotonic()) or found
        except TimeoutError:
            pass
        return found and Image.frombytes("RGB", self.size, found).getpixel((0, 0))


@pytest.fixture
def pair():
    made = Screen(64, 32), Screen(96, 48)
    yield made
    for one in made:
        one.sock.close()


def matrix_for(screens):
    cfg = config(*((*one.size, 50, one.port) for one in screens))
    return network_matrix.NetworkMatrix(*physical_size(cfg), network_output(cfg))


def swap(matrix, colour):
    canvas = matrix.CreateFrameCanvas()
    canvas.Fill(*colour)
    matrix.SwapOnVSync(canvas)


def test_one_process_sends_the_ticker_and_each_its_own_pictures(pair, monkeypatch):
    monkeypatch.setattr(network_matrix, "RESEND_SECONDS", 0.05)
    monkeypatch.setattr(network_matrix, "write_status", lambda s: None)
    ours, guest = pair
    matrix = matrix_for(pair)
    try:
        time.sleep(0.2)  # looked up
        swap(matrix, RED)
        assert ours.latest() == RED and guest.latest() is None
        wide = Image.new("RGB", (160, 80))
        wide.paste(GREEN, (0, 0, 64, 32))
        wide.paste(BLUE, (64, 32, 160, 80))
        matrix.show_wide(wide)
        swap(matrix, RED)
        assert ours.latest() == GREEN and guest.latest() == BLUE
        swap(matrix, RED)  # a notice here: the other keeps what it has
        assert ours.latest() == RED and guest.latest() == BLUE
        matrix.end_wide()
        guest.latest()
        assert guest.latest() is None and ours.latest() == RED
    finally:
        matrix.close()


def test_a_display_that_cannot_wait_is_sent_its_part_later(pair, monkeypatch):
    monkeypatch.setattr(network_matrix, "write_status", lambda s: None)
    monkeypatch.setattr(network_matrix.NetworkMatrix, "_common_delay", lambda self, now: 200)
    ours, guest = pair
    matrix = matrix_for(pair)
    try:
        time.sleep(0.4)  # looked up, and sent the first picture
        found = {}
        first, second = matrix._displays
        second.answer = {"version": "3.11.0"}  # holds pictures back for 0.08 s itself
        for one in pair:
            one.sock.setblocking(False)
            with contextlib.suppress(BlockingIOError):
                while one.sock.recv(2048):
                    pass
        matrix.show_wide(Image.new("RGB", (160, 80), BLUE))
        began = time.monotonic()
        swap(matrix, RED)
        while len(found) < 2 and time.monotonic() < began + 2:
            for one in pair:
                try:
                    if one.sock.recv(2048) != status_query():
                        found.setdefault(one, time.monotonic() - began)
                except BlockingIOError:
                    time.sleep(0.001)
        assert found[ours] == pytest.approx(0.2, abs=0.06)
        assert found[guest] == pytest.approx(0.12, abs=0.06)
    finally:
        matrix.close()


def test_muted_it_sends_nothing_and_begins_with_the_next_picture(pair, monkeypatch):
    monkeypatch.setattr(network_matrix, "RESEND_SECONDS", 0.05)
    monkeypatch.setattr(network_matrix, "write_status", lambda s: None)
    ours = pair[0]
    matrix = matrix_for(pair[:1])
    try:
        time.sleep(0.2)
        swap(matrix, RED)
        assert ours.latest() == RED
        matrix.mute(True)
        ours.latest()
        swap(matrix, GREEN)
        assert ours.latest() is None
        matrix.mute(False)
        assert ours.latest() is None  # not the picture from before
        swap(matrix, BLUE)
        assert ours.latest() == BLUE
    finally:
        matrix.close()


def test_an_unchanged_picture_is_sent_again_after_the_ticker():
    manager = DisplayManager.__new__(DisplayManager)
    muted = []
    manager._network_matrix = SimpleNamespace(mute=muted.append)
    manager._last_pushed_digest = (1, 90)
    manager.mute_network(False)
    assert muted == [False] and manager._last_pushed_digest is None


def test_the_status_says_it_once(monkeypatch, tmp_path):
    monkeypatch.setattr(status, "STATUS_PATH", str(tmp_path / "s.json"))
    cfg = config(*MIXED)
    ours = {"role": "network", "written_at": time.time(), "displays": [
        {"address": "127.0.0.1", "port": port} for port in (5001, 5002, 5004)]}
    assert [d["port"] for d in status.with_copies(ours, cfg)["displays"]] == [5001, 5002, 5004, 5003]
    ours["displays"].append({"address": "127.0.0.1", "port": 5003, "problem": "x"})
    assert [d.get("problem") for d in status.with_copies(ours, cfg)["displays"]] == [None] * 3 + ["x"]


# -- between the processes ------------------------------------------------------------

def test_images_arrive_as_they_were():
    import random
    noise = Image.frombytes("RGB", (200, 48), random.Random(1).randbytes(200 * 48 * 3))
    there = json.loads(json.dumps(leader.pack_images([noise, image(3, 48)])))
    back = leader.unpack_images(there)
    assert [one.size for one in back] == [(200, 48), (3, 48)]
    assert back[0].tobytes() == noise.tobytes()


STAND_IN = """
    import json, os, socket, sys, time
    sys.path.insert(0, {root!r})
    from PIL import Image
    from src.copies.leader import pack_images
    connection = socket.socket(fileno=int(os.environ['LEDMATRIX_COPY_FD']))
    leader = connection.makefile('rwb', buffering=0)
    def tell(**message):
        leader.write(json.dumps(message).encode() + b'\\n')
    tell(ready=True)
    for line in leader:
        message = json.loads(line)
        if 'content' in message:
            if message['plugin'] == 'slow':
                time.sleep(0.5)
            images = [] if message['plugin'] == 'empty' else [Image.new('RGB', (5000, 48), (1, 2, 3))]
            tell(content=message['content'], images=pack_images(images))
"""


def test_asking_the_copies(tmp_path, monkeypatch):
    import textwrap
    (tmp_path / "run.py").write_text(textwrap.dedent(STAND_IN).format(root=str(leader.ROOT)))
    monkeypatch.setattr(leader, "ROOT", tmp_path)
    copies = leader.Copies(["192x48"])
    try:
        assert copies.content("news")() == {}  # not up yet
        copies.start()
        end = time.monotonic() + 10
        while not any(c.ready.is_set() for c in copies._running.values()) and time.monotonic() < end:
            time.sleep(0.02)
        assert copies.content("news")()["192x48"][0].size == (5000, 48)
        assert copies.content("empty")() == {}
        # Two at once, collected the other way round, and one that isn't needed.
        first, unneeded, last = (copies.content(name) for name in ("news", "news", "empty"))
        unneeded(False)
        assert last() == {} and first()["192x48"][0].size == (5000, 48)
        assert not copies._running["192x48"]._answers
        monkeypatch.setattr(leader, "CONTENT_SECONDS", 0.05)
        assert copies.content("slow")() == {}  # too late
        monkeypatch.setattr(leader, "CONTENT_SECONDS", 10)
        monkeypatch.setattr(leader, "OWING_SECONDS", 5)
        assert copies.content("news")()["192x48"][0].size == (5000, 48)  # its own, not the late one
    finally:
        copies.stop()


def test_the_displays_are_left_to_the_copies_unless_the_ticker_runs():
    copies = leader.Copies(["192x48"])
    copies.show(vegas=True, on=True)
    copies.show(joined=True)
    assert copies._state["joined"] is True
    copies.show(on=False)
    assert copies._state["joined"] is False
    copies.show(on=True)
    assert copies._state["joined"] is False  # until the ticker's next frame
    copies.show(joined=True)
    copies.show(vegas=False, mode="clock")
    assert copies._state["joined"] is False


def test_a_copy_draws_for_the_ticker_on_request():
    told, calls = [], []
    adapter = SimpleNamespace(
        invalidate_cache=calls.append, invalidate_plugin_scroll_cache=lambda p, i: calls.append(p),
        get_own_content=lambda plugin, plugin_id, offscreen_only: [image(7, 48)])
    copy = follower.CopyController.__new__(follower.CopyController)
    wanted = [(4, "news"), (5, "gone")]
    copy._leader = SimpleNamespace(take=lambda: (None, []), tell=lambda **m: told.append(m),
                                   wanted=lambda: wanted.pop(0) if wanted else None)
    copy.plugin_manager = SimpleNamespace(plugins={"news": "plugin"})
    copy.vegas_coordinator = SimpleNamespace(plugin_adapter=adapter)
    copy._drain_control_commands()
    assert [m["content"] for m in told] == [4, 5] and told[1]["images"] == []
    assert leader.unpack_images(told[0]["images"])[0].size == (7, 48)
    assert calls == ["news", "plugin"]  # drawn anew
