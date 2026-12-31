"""``display.step``: the next or previous screen, on the real run() loop.

Each test runs run() on the fake clock of test/_run_loop_harness.py and posts
the command as the control socket would.
"""

import os

import pytest

os.environ.setdefault("EMULATOR", "true")

from src.display_arbiter import ArbiterState  # noqa: E402
from src.ipc import contract as c  # noqa: E402
from src.ipc.contract import Command, ErrorCode  # noqa: E402
from test._run_loop_harness import FakePlugin, RunLoopHarness  # noqa: E402

AT = 10.3


def _harness(tmp_path, *plugins, horizon=100):
    h = RunLoopHarness(tmp_path, horizon=horizon)
    for plugin in plugins:
        h.add_plugin(plugin)
    return h


def _abcd(**fields):
    return [FakePlugin(name, [name], **fields.get(name, {})) for name in "abcd"]


def _post(h, t, cmd, args):
    if getattr(h, "step_socket", None) is None:
        h.step_socket = h.control_socket()   # a second call would replace the first
    return h.step_socket.post(t, cmd, args)


def _step(h, t, direction):
    return _post(h, t, Command.DISPLAY_STEP, {"direction": direction})


def _shown(trace):
    """(time, mode) of every screen that showed something."""
    return [(r[0], r[1]) for r in trace["screens"] if r[3] not in ("empty", "raised")]


class TestRotation:
    def test_next_shows_at_once_for_its_full_time(self, tmp_path):
        h = _harness(tmp_path, *_abcd())
        command = _step(h, AT, "next")
        trace = h.run()
        assert _shown(trace)[:3] == [(0, "a"), (AT, "b"), (AT + 30, "c")]
        assert command.outcome.result == {"direction": "next", "mode": "b", "plugin_id": "b"}

    def test_previous_wraps_round(self, tmp_path):
        h = _harness(tmp_path, *_abcd())
        _step(h, AT, "previous")
        assert _shown(h.run())[:3] == [(0, "a"), (AT, "d"), (AT + 30, "a")]

    @pytest.mark.parametrize("fields", [{"first_frame_only": True}, {"needs_high_fps": True}],
                             ids=["dwell", "scrolling"])
    def test_every_kind_of_screen_is_cut_short(self, tmp_path, fields):
        h = _harness(tmp_path, *_abcd(a=fields), horizon=30)
        _step(h, AT, "next")
        t, mode = _shown(h.run())[1]
        assert mode == "b" and t == pytest.approx(AT, abs=0.02)   # two 8 ms frames

    def test_two_presses_move_two_screens(self, tmp_path):
        h = _harness(tmp_path, *_abcd())
        _step(h, AT, "next")
        _step(h, AT, "next")
        assert _shown(h.run())[1][1] == "c"

    def test_previous_goes_back_past_empty_screens(self, tmp_path):
        empty = {"content": lambda t, mode: False}
        # From c, back over b, to a. Forwards from the empty b it would
        # have been c again.
        h = _harness(tmp_path, *_abcd(b=empty))
        _step(h, 40, "previous")
        shown = _shown(h.run())
        assert [m for _, m in shown[:4]] == ["a", "c", "a", "c"]
        assert shown[2][0] == 40

    def test_previous_goes_back_past_a_broken_plugin(self, tmp_path):
        h = _harness(tmp_path, *_abcd(b={"raises": True}))
        _step(h, 40, "previous")
        assert [m for _, m in _shown(h.run())[:3]] == ["a", "c", "a"]


class TestLiveGame:
    def _live(self, tmp_path, horizon=100, **fields):
        return _harness(
            tmp_path, *_abcd()[:2],
            FakePlugin("nfl", ["nfl_live", "nfl_recent"], live=(5, 500), live_priority=True,
                       **fields),
            horizon=horizon)

    def test_next_leaves_the_game_for_one_screen(self, tmp_path):
        h = self._live(tmp_path)
        _step(h, 20, "next")
        shown = _shown(h.run())
        assert [m for _, m in shown[:4]] == ["a", "nfl_live", "a", "nfl_live"]
        # The whole screen, not until the next live check a second later.
        assert shown[2][0] == 20 and shown[3][0] == 50

    def test_asking_again_moves_on(self, tmp_path):
        h = self._live(tmp_path, horizon=140)
        for t in (20, 25, 30, 35):
            _step(h, t, "next")
        modes = [m for _, m in _shown(h.run())]
        # Never back onto the game they are leaving.
        assert modes[:6] == ["a", "nfl_live", "a", "b", "nfl_recent", "a"]

    def test_the_games_own_plugin_does_not_hold_the_rotation(self, tmp_path):
        h = self._live(tmp_path, horizon=140)
        for t in (20, 21, 22):        # a, b, nfl_recent
            _step(h, t, "next")
        _step(h, 70, "next")          # the game has the panel again by now
        assert _shown(h.run())[4:8] == [
            (22, "nfl_recent"), (52, "nfl_live"), (70, "a"), (100, "nfl_live")]

    @pytest.mark.parametrize("direction, order, lands", [
        ("previous", ["a", "b", "x_live", "empty"], "b"),
        ("next", ["empty", "x_live", "a", "b"], "a")])
    def test_empty_screens_do_not_lead_back_to_the_game(self, tmp_path, direction, order, lands):
        kinds = {"empty": {"content": lambda t, mode: False},
                 "x_live": {"live": (0, 500), "live_priority": True}}
        h = _harness(tmp_path, *[FakePlugin(m, [m], **kinds.get(m, {})) for m in order])
        _step(h, 20, direction)
        assert _shown(h.run())[1] == (20, lands)

    def test_a_game_that_starts_later_still_takes_over(self, tmp_path):
        h = _harness(tmp_path, *_abcd()[:2],
                     FakePlugin("nfl", ["nfl_live"], live=(20, 500), live_priority=True))
        _step(h, AT, "next")
        assert [m for _, m in _shown(h.run())[:3]] == ["a", "b", "nfl_live"]

    def test_the_game_returns_when_nothing_else_has_content(self, tmp_path):
        empty = {"content": lambda t, mode: False}
        h = _harness(tmp_path, *_abcd(a=empty, b=empty)[:2],
                     FakePlugin("nfl", ["nfl_live"], live=(0, 500), live_priority=True))
        _step(h, 20, "previous")
        trace = h.run()
        # Blank for a second once a and b turned out empty, then the game.
        assert next(t for t, m in _shown(trace) if t >= 20 and m == "nfl_live") <= 22


class TestOnDemand:
    def test_steps_within_the_session(self, tmp_path):
        h = _harness(tmp_path, *_abcd()[:1], FakePlugin("w", ["w1", "w2", "w3"]))
        _post(h, 5, Command.ON_DEMAND_START, {"plugin_id": "w"})
        _step(h, 10, "next")
        _step(h, 15, "previous")
        _step(h, 20, "previous")
        assert [m for _, m in _shown(h.run())[:5]] == ["a", "w1", "w2", "w1", "w3"]

    def test_an_earlier_previous_does_not_turn_a_new_session_round(self, tmp_path):
        h = _harness(tmp_path, *_abcd()[:2], FakePlugin(
            "w", ["w1", "w2", "w3"], content=lambda t, mode: mode != "w1"))
        _step(h, 10, "previous")
        _post(h, 15, Command.ON_DEMAND_START, {"plugin_id": "w"})
        assert _shown(h.run())[2] == (15, "w2")

    def test_a_single_screen_ends_the_session(self, tmp_path):
        h = _harness(tmp_path, *_abcd())
        _post(h, 5, Command.ON_DEMAND_START, {"plugin_id": "c"})
        command = _step(h, 10, "next")
        trace = h.run()
        assert _shown(trace)[1] == (5, "c")
        assert _shown(trace)[2][0] == 10 and _shown(trace)[2][1] != "c"
        assert command.outcome.result["mode"] == _shown(trace)[2][1]
        assert not h.controller.on_demand_active


class TestRefusals:
    def _message(self, h, t=AT):
        command = _step(h, t, "next")
        h.run()
        assert command.outcome.error_code == ErrorCode.FAILED
        assert command.outcome.error_message in c.STEP_REFUSALS
        return command.outcome.error_message

    def test_one_screen(self, tmp_path):
        assert self._message(_harness(tmp_path, *_abcd()[:1], horizon=20)) == c.STEP_ONE_SCREEN

    def test_vegas(self, tmp_path):
        h = _harness(tmp_path, *_abcd(), horizon=20)
        h.enable_vegas(cycle=30)
        assert self._message(h) == c.STEP_VEGAS


class TestStepped:
    STATE = ArbiterState(current_mode="live", rotation=("a", "b", "live", "c"),
                         rotation_index=2, live_resume_index=1)

    def test_resumes_where_the_game_interrupted(self):
        nxt = self.STATE.stepped(1, ("live",))
        assert (nxt.current_mode, nxt.rotation_index, nxt.live_resume_index) == ("b", 1, None)
        assert self.STATE.stepped(-1, ("live",)).current_mode == "a"

    def test_passes_over_the_game(self):
        state = ArbiterState(current_mode="b", rotation=("a", "b", "live", "c"),
                             rotation_index=1)
        assert state.stepped(1, ("live",)).current_mode == "c"
        assert state.stepped(1).current_mode == "live"

    def test_nothing_to_step_through(self):
        empty = ArbiterState()
        assert empty.stepped(1) is empty


@pytest.mark.parametrize("bad", [{}, {"direction": "up"}, {"direction": 1}, {"direction": None}])
def test_bad_directions_are_refused(bad):
    with pytest.raises(c.ProtocolError) as e:
        c.parse_args(Command.DISPLAY_STEP, bad)
    assert e.value.code == ErrorCode.INVALID_ARGS
