"""Displays of several sizes: which process draws what (src/copies)."""
import json
import logging
import os
import signal
import socket
import textwrap
import time
from collections import deque

import pytest

from src import display_layout, display_watchdog
from src.cache_manager import CacheManager
from src.copies import follower, leader
from src.copies.identity import COPY_ENV, own_key, own_path
from src.display_geometry import physical_size
from src.frame_stream import status
from src.frame_stream.settings import network_fps, network_output, other_sizes
from src.logging_config import ContextualFormatter
from test._run_loop_harness import FakePlugin, FakePluginManager, RunLoopHarness


@pytest.fixture(autouse=True)
def no_emulator(monkeypatch):
    monkeypatch.delenv("EMULATOR", raising=False)
    monkeypatch.delenv(COPY_ENV, raising=False)


def config(arrangement="mirror", kind="network"):
    found = {"display": {"output": {"type": kind}, "hardware": {"rows": 32, "cols": 64}}}
    display_layout.save_form(found, [
        {"name": "Shelf", "address": "a", "width": 128, "height": 32, "fps": 21},
        {"name": "Desk", "address": "b", "width": 192, "height": 48},
        {"name": "Shelf 2", "address": "c", "width": 128, "height": 32, "fps": 30}], arrangement)
    return found


# -- which displays -----------------------------------------------------------

def test_each_size_is_drawn_by_a_process_of_its_own(monkeypatch):
    cfg = config()
    assert other_sizes(cfg) == ["192x48"]
    assert [d.address for d in network_output(cfg).displays] == ["a", "c"]
    assert physical_size(cfg) == (128, 32) and network_fps(cfg) == 30
    monkeypatch.setenv(COPY_ENV, "192x48")
    assert [d.address for d in network_output(cfg).displays] == ["b"]
    assert physical_size(cfg) == (192, 48) and network_fps(cfg) == 100
    monkeypatch.setenv(COPY_ENV, "64x64")
    with pytest.raises(ValueError, match="Nothing is 64x64 any more"):
        network_output(cfg)


def test_no_copies_where_one_process_is_enough():
    assert other_sizes(config(kind="panels_and_network")) == []
    assert other_sizes({}) == other_sizes({"display": {"output": {"type": "network"}}}) == []
    same = config()
    same["displays"]["desk"].update(width=128, height=32)
    assert other_sizes(same) == []
    same["screens"][0]["arrangement"] = "chain"
    assert other_sizes(same) == [] and physical_size(same) == (384, 32)


def test_what_a_process_says_of_itself_is_its_own(monkeypatch, tmp_path):
    assert own_path("/x/a.png") == "/x/a.png" and own_key("display_current_state") == "display_current_state"
    monkeypatch.setattr(CacheManager, "_get_writable_cache_dir", lambda self: str(tmp_path))
    ours = CacheManager()
    ours.set("display_on_demand_config", {"mode": "x"})
    ours.set("scores", {"home": 1})
    monkeypatch.setenv(COPY_ENV, "192x48")
    assert own_path("/x/a.png") == "/x/a-192x48.png" and own_path("/x/a") == "/x/a-192x48"
    copy = CacheManager()
    assert copy.get("display_on_demand_config") is None and copy.get("scores") == {"home": 1}
    copy.set("plugin_health:clock", {"failures": 3})
    assert copy.get("plugin_health:clock") == {"failures": 3}
    copy.delete("plugin_health:clock")
    assert copy.get("plugin_health:clock") is None
    line = ContextualFormatter().format(logging.LogRecord("n", 20, "", 1, "hello", (), None))
    assert line.endswith("[192x48] hello")
    monkeypatch.delenv(COPY_ENV)
    assert ours.get("display_on_demand_config") == {"mode": "x"}


def test_the_status_lists_the_displays_of_every_size(monkeypatch, tmp_path):
    monkeypatch.setattr(status, "STATUS_PATH", str(tmp_path / "s.json"))
    ours = {"role": "network", "written_at": time.time(), "displays": [{"address": "a"}]}
    found = status.describe("network", status.with_copies(ours, config()))
    assert "Starting for Desk (b) (192x48)" in found["message"] and found["state"] == "waiting"
    monkeypatch.setenv(COPY_ENV, "192x48")
    status.write_status({"role": "network", "displays": [
        {"address": "b", "port": 4048, "problem": "no route"}]})
    monkeypatch.delenv(COPY_ENV)
    found = status.describe("network", status.with_copies(ours, config()))
    assert "Can't send to b: no route" in found["message"] and found["state"] == "problem"
    assert status.with_copies({}, config()) == {}
    moved = config()
    moved["displays"]["desk"]["address"] = "new"  # what the last copy wrote is about "b"
    found = status.describe("network", status.with_copies(ours, moved))
    assert "Starting for Desk (new)" in found["message"] and "to b" not in found["message"]


def test_pip_keeps_the_others_out_even_if_its_process_ends():
    import fcntl
    import subprocess

    from src.plugin_system import plugin_loader
    with plugin_loader._one_pip() as locked:
        pip = subprocess.Popen(["sleep", "30"], pass_fds=locked)
    folder = os.open(os.path.dirname(plugin_loader.__file__), os.O_RDONLY)
    try:
        with pytest.raises(BlockingIOError):
            fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        pip.kill()
        pip.wait()
        fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
    finally:
        pip.kill()
        pip.wait()
        os.close(folder)


# -- the leader's side: real processes, with a stand-in for run.py --------------

STAND_IN = """
    import json, os, socket, sys
    leader = socket.socket(fileno=int(os.environ['LEDMATRIX_COPY_FD'])).makefile('rwb', buffering=0)
    def tell(**message):
        leader.write(json.dumps(message).encode() + b'\\n')
    tell(ready=True)
    for line in leader:
        with open(os.path.join(os.path.dirname(__file__), os.environ['LEDMATRIX_COPY']), 'a') as f:
            f.write(json.dumps({**json.loads(line), 'pid': os.getpid(), 'args': sys.argv[1:],
                                'watchdog': 'WATCHDOG_USEC' in os.environ}) + '\\n')
        shown = json.loads(line).get('show') or {}
        if shown.get('mode') == 'short':
            tell(done=shown['number'])
"""


def wait_for(condition, seconds=10):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture
def copies(tmp_path, monkeypatch):
    (tmp_path / "run.py").write_text(textwrap.dedent(STAND_IN))
    monkeypatch.setattr(leader, "ROOT", tmp_path)
    monkeypatch.setattr(leader, "RESTART_SECONDS", 0.05)
    monkeypatch.setenv("WATCHDOG_USEC", "1")
    made = leader.Copies(["192x48", "512x64"], ["-d"])
    made.heard = lambda size: [json.loads(line) for line in (tmp_path / size).read_text().splitlines()] \
        if (tmp_path / size).exists() else []
    yield made
    made.stop()


def test_copies_hear_what_is_shown_and_say_when_they_are_done(copies):
    copies.show(new_screen=True, mode="clock", on=True)
    copies.start()
    assert wait_for(lambda: copies.heard("192x48") and copies.heard("512x64"))  # what was on before
    first = copies.heard("512x64")[0]
    assert first["show"] == {"number": 1, "mode": "clock", "on": True}
    assert first["args"] == ["-d"] and first["watchdog"] is False
    assert wait_for(copies.waiting)
    copies.show(on=True)  # nothing new
    assert copies.show(new_screen=True, mode="short") == 2
    assert wait_for(lambda: not copies.waiting())
    copies.reload("clock")
    assert wait_for(lambda: copies.heard("192x48")[-1].get("reload") == "clock")
    assert [m["show"]["number"] for m in copies.heard("192x48") if "show" in m] == [1, 2]


@pytest.mark.parametrize("hangs", [False, True])
def test_a_copy_that_ends_or_hangs_is_started_again(copies, monkeypatch, hangs):
    copies.show(new_screen=True, mode="clock")
    copies.start()
    assert wait_for(lambda: copies.heard("192x48") and copies.heard("512x64"))
    before = copies.heard("192x48")[0]["pid"]
    if hangs:
        monkeypatch.setattr(leader, "STOP_SECONDS", 0.1)
        os.kill(before, signal.SIGSTOP)
        monkeypatch.setattr(leader, "SILENT_SECONDS", 0.6)
    else:
        os.kill(before, signal.SIGKILL)
    assert wait_for(lambda: copies.heard("192x48")[-1]["pid"] != before)
    monkeypatch.setattr(leader, "SILENT_SECONDS", 90)
    assert copies.heard("192x48")[-1]["show"]["mode"] == "clock"


def test_the_ticker_taking_over_is_a_new_screen(copies):
    assert copies.show(new_screen=True, mode="clock", vegas=False) == 1
    assert copies.show(vegas=True) == copies.show(vegas=True) == 2


def test_a_copy_that_missed_something_is_started_again(copies):
    copies.show(new_screen=True, mode="clock")
    copies.start()
    assert wait_for(lambda: copies.heard("192x48"))
    before = copies.heard("192x48")[0]["pid"]
    os.kill(before, signal.SIGSTOP)
    for level in range(5000):  # more than the connection holds
        copies.show(brightness=level)
    os.kill(before, signal.SIGCONT)
    assert wait_for(lambda: copies.heard("192x48")[-1]["pid"] != before)
    assert copies.heard("192x48")[-1]["show"]["brightness"] == 4999


def test_nothing_is_left_after_a_stop(copies):
    copies.start()
    assert wait_for(lambda: len(copies._running) == 2)
    processes = [copy.process for copy in copies._running.values()]
    copies.stop()
    assert all(process.poll() is not None for process in processes) and not copies._running


# -- the leader's screens -------------------------------------------------------

class FakeCopies:
    def __init__(self, clock, done_after):
        self.clock, self.done_after, self.shown, self.since = clock, done_after, [], 0

    def show(self, new_screen=False, **state):
        self.shown.append((new_screen, state))
        self.since = self.clock.now if new_screen else self.since

    def waiting(self):
        return self.clock.now - self.since < self.done_after

    def stop(self):
        pass


@pytest.mark.parametrize("done_after,lasts", [(0, 10), (25, 25), (500, 60)])
def test_a_scroll_ends_when_it_has_on_every_display(tmp_path, done_after, lasts):
    h = RunLoopHarness(tmp_path, horizon=70)
    h.add_plugin(FakePlugin("news", ["news"], duration=5, needs_high_fps=True,
                            dynamic={"cap": 60, "cycle": 12, "complete_after": 10}))
    h.add_plugin(FakePlugin("clock", ["clock"], duration=100))
    h.controller._copies = copies = FakeCopies(h.clock, done_after)
    h.run()
    start = next(t for t, kind, mode, _ in h.events if mode == "clock" and kind == "first")
    assert start == pytest.approx(lasts, abs=1)
    screens = [state for new, state in copies.shown if new]
    assert [s["mode"] for s in screens] == ["news", "clock"]
    assert screens[0]["plugin"] == "news" and screens[0]["on"] and screens[0]["brightness"] == 90


def test_the_others_are_told_when_nothing_has_anything_to_show(tmp_path):
    h = RunLoopHarness(tmp_path, horizon=30)
    h.add_plugin(FakePlugin("clock", ["clock"], duration=5, content=lambda t, _: t < 12))
    h.controller._copies = copies = FakeCopies(h.clock, 0)
    h.run()
    screens = [state["mode"] for new, state in copies.shown if new]
    assert screens[0] == "clock" and screens[-1] is None


# -- a copy's side ----------------------------------------------------------------

class FakeLeader:
    """Says what the test scripted, on the harness's clock."""

    def __init__(self):
        self.states, self.reloads, self.told, self.wants = deque(), [], [], deque()
        self.clock = None

    @property
    def has_pending(self):
        return bool(self.states or self.reloads or self.wants)

    def at(self, t, **state):
        self.clock.at(t, lambda: self.states.append(state))

    def take(self):
        state = self.states.pop() if self.states else None
        self.states.clear()
        reloads, self.reloads = self.reloads, []
        return state, reloads

    def wanted(self):
        return self.wants.popleft() if self.wants else None

    def wait_for_command(self, timeout):
        end = self.clock.now + timeout
        while not self.has_pending and self.clock.now < end:
            self.clock.sleep(min(0.01, end - self.clock.now + 1e-6))
        return self.has_pending

    def tell(self, **message):
        self.told.append((round(self.clock.rel()) if self.clock else 0, message))

    def wake(self):
        pass

    def close(self):
        pass


@pytest.fixture
def copy(tmp_path, monkeypatch):
    says = FakeLeader()
    h = RunLoopHarness(tmp_path, horizon=60, make=lambda: follower.CopyController(says))
    says.clock = h.clock
    monkeypatch.setattr(follower, "time", h.clock.time_module())
    h.says = says
    h.add_plugin(FakePlugin("clock", ["clock"], duration=5))
    h.add_plugin(FakePlugin("news", ["news"], duration=5, needs_high_fps=True, live=(0, 60),
                            live_priority=True,
                            dynamic={"cap": 60, "cycle": 40, "complete_after": 8}))
    h.firsts = lambda: [(round(t), mode) for t, kind, mode, _ in h.events if kind == "first"]
    return h


def test_a_copy_shows_what_the_leader_shows_for_as_long(copy):
    copy.says.at(0, number=1, mode="clock", plugin="clock", on=True, brightness=90)
    copy.says.at(20, number=2, mode="news", plugin="news", on=True, brightness=40)
    copy.says.at(40, number=3, mode="news", plugin="news", on=True, brightness=40)  # once more
    copy.clock.sleep(0.001)
    copy.run()
    # Its own durations, live games and rotation change nothing.
    assert copy.firsts() == [(0, "clock"), (20, "news"), (40, "news")]
    assert [(round(t), v) for t, kind, v, _ in copy.events if kind == "brightness"] == [(20, 40)]
    assert [m for m in copy.says.told if "done" in m[1]] == [
        # The third goes on with the cycle, as the leader does with the same mode.
        (0, {"done": 1}), (28, {"done": 2}), (46, {"done": 3})]


def test_a_copy_is_dark_when_the_leader_is(copy):
    clock = {"mode": "clock", "plugin": "clock", "number": 1}
    copy.config["schedule"] = {"enabled": True, "start_time": "01:00", "end_time": "02:00"}  # off now
    copy.says.at(0, **clock, on=True)
    copy.says.at(10, **clock, on=False)
    copy.says.at(30, **clock, on=True)
    copy.clock.sleep(0.001)
    copy.run()
    frames = {round(t) for t, kind, _, _ in copy.events if kind in ("first", "frame")}
    assert {5, 35} <= frames and not frames & set(range(12, 29))
    assert any(kind == "blank" and round(t) == 10 for t, kind, _, _ in copy.events)


def test_a_copy_loads_a_disabled_plugin_shown_by_request(copy, monkeypatch):
    def load(self, plugin_id, force_enabled=False):
        assert plugin_id == "quiz" and force_enabled
        return True
    monkeypatch.setattr(FakePluginManager, "load_plugin", load)
    monkeypatch.setattr(FakePluginManager, "discovered_plugin_ids", lambda self: {"quiz"})
    quiz = FakePlugin("quiz", ["quiz"])
    monkeypatch.setattr(copy.controller, "_register_loaded_plugin",
                        lambda _: copy.add_plugin(quiz) and ["quiz"])
    copy.says.at(0, number=1, mode="clock", plugin="clock")
    copy.says.at(10, number=2, mode="quiz", plugin="quiz", on_demand=True)
    copy.says.at(20, number=3, mode="clock", plugin="clock", on_demand=False)
    copy.clock.sleep(0.001)
    copy.run()
    assert copy.firsts() == [(0, "clock"), (10, "quiz"), (20, "clock")]
    assert "quiz" not in copy.controller.plugin_display_modes  # unloaded again


def test_nothing_to_show_at_this_size_is_dark_and_does_not_hold_up_the_others(copy):
    copy.add_plugin(FakePlugin("late", ["late"], content=lambda t, _: t > 15))
    copy.says.at(0, number=1, mode="late", plugin="late", on=True)
    copy.clock.sleep(0.001)
    copy.run()
    assert (0, {"done": 1}) in copy.says.told and copy.dm.clear.called
    shown = [round(t) for t, _, mode, data in copy.events if mode == "late" and data.get("result")]
    assert 15 <= shown[0] <= 17 and shown[-1] >= 58


def test_the_ticker_runs_while_the_leader_runs_it(copy):
    copy.enable_vegas()
    copy.says.at(0, number=0, vegas=True, on=True)
    copy.says.at(20, number=1, vegas=False, mode="clock", plugin="clock", on=True)
    copy.says.at(40, number=2, vegas=True, mode="clock", plugin="clock", on=True)
    copy.clock.sleep(0.001)
    copy.run()
    assert copy.firsts() == [(20, "clock")]
    frames = [t for t, kind, _, _ in copy.events if kind in ("first", "frame")]
    assert 38 < max(frames) < 42  # then the ticker again


def test_a_session_that_ends_in_off_hours_ends_here_too(copy):
    session = {"number": 1, "mode": "clock", "plugin": "clock", "on_demand": True}
    copy.says.at(0, **session, on=True)
    copy.says.at(20, **session, on=False)
    copy.clock.sleep(0.001)
    copy.run()
    assert not [t for t, kind, _, _ in copy.events if kind in ("first", "frame") and t > 21]


def test_a_copy_goes_dark_when_the_leader_has_nothing_to_show(copy):
    copy.says.at(0, number=1, mode="clock", plugin="clock", on=True)
    copy.says.at(20, number=2, mode=None, plugin=None, on=True)
    copy.says.at(40, number=3, mode="clock", plugin="clock", on=True)
    copy.clock.sleep(0.001)
    copy.run()
    assert copy.firsts() == [(0, "clock"), (40, "clock")] and copy.dm.clear.called
    assert not [t for t, kind, _, _ in copy.events if kind == "frame" and 21 < t < 39]


def test_a_copy_goes_dark_again_when_a_plugin_runs_out_of_content(copy):
    copy.add_plugin(FakePlugin("game", ["game"], duration=5, content=lambda t, _: 2 <= t < 7))
    copy.says.at(0, number=1, mode="game", plugin="game", on=True)
    cleared = []
    copy.dm.clear.side_effect = lambda: cleared.append(copy.clock.rel())
    copy.clock.sleep(0.001)
    copy.run()
    late = [t for t in cleared if t >= 7]
    assert len(late) == 1 and late[0] < 10


@pytest.mark.parametrize("on_demand", [False, True])
def test_a_copy_returns_to_a_plugin_that_was_reloaded(copy, monkeypatch, on_demand):
    loaded = []
    monkeypatch.setattr(follower.CopyController, "_load_plugin_for_on_demand",
                        lambda self, plugin_id: loaded.append(plugin_id))
    copy.reload_seconds = 3
    news = copy.pm.plugins["news"]
    monkeypatch.setattr(copy.pm, "reload_plugin",
                        lambda plugin_id: copy.pm.plugins.update({plugin_id: news}) or True)
    copy.says.at(0, number=1, mode="clock", plugin="clock", on=True)
    copy.clock.at(10, lambda: copy.says.reloads.append("news"))
    copy.says.at(10, number=2, mode="news", plugin="news", on=True, on_demand=on_demand)
    copy.clock.sleep(0.001)
    copy.run()
    assert copy.firsts()[0] == (0, "clock") and copy.firsts()[-1][1] == "news"
    assert {mode for t, mode in copy.firsts() if t >= 10} == {"news"}
    assert not loaded  # the reload does that


def test_a_copy_that_loads_a_plugin_for_long_is_alive(monkeypatch):
    now = [0.0]
    dog = display_watchdog.RenderWatchdog(environ={COPY_ENV: "192x48"}, send=lambda _: True,
                                          clock=lambda: now[0])
    dog.bind_render_thread()
    dog.note_frame()
    with dog.extended(900):
        now[0] = 400
        assert dog.busy and dog.liveness()["heartbeat_age_seconds"] == 400
        now[0] = 901
        assert not dog.busy
    assert not dog.busy and dog.liveness()["heartbeat_age_seconds"] == 0


def test_a_copy_that_hangs_while_it_starts_is_not_called_alive(monkeypatch):
    monkeypatch.setattr(follower, "ALIVE_SECONDS", 0.01)
    monkeypatch.setattr(display_watchdog, "STARTUP_ALLOWANCE_SECONDS", 0.2)
    monkeypatch.setattr(display_watchdog.watchdog, "liveness",
                        lambda: {"heartbeat_age_seconds": None})
    here, there = socket.socketpair()
    says = follower.Leader(there)
    here.settimeout(1)
    assert b"alive" in here.recv(100)
    time.sleep(0.4)
    here.recv(65536)
    here.settimeout(0.2)
    with pytest.raises(TimeoutError):
        here.recv(100)
    says.close()
