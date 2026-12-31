"""The devices a picture can be sent to, and their starting settings."""
import pytest

from src.common.scroll_config import configure, solve_crisp, speed_advice
from src.frame_stream import devices, status
from src.display_layout import MAX_FPS
from src.frame_stream.settings import network_output, network_scroll_step
from test.test_network_output import config

ROOT = devices.__file__.rsplit('/src/', 1)[0]


@pytest.mark.parametrize("device", devices.DEVICES, ids=lambda device: device.id)
def test_every_device_starts_with_usable_settings(device):
    assert device.support in (devices.TESTED, devices.EXPECTED)
    assert 1 <= device.fps <= device.max_fps <= MAX_FPS
    assert network_output(config(type="network", address="a", fps=device.fps, device=device.id,
                                 scroll_step=device.scroll_step))
    with open(f"{ROOT}/docs/{device.guide}", encoding="utf-8") as guide:
        assert guide.read()


def test_the_guide_lists_every_device_as_it_is():
    said = {devices.TESTED: "Tested", devices.EXPECTED: "Should work"}
    with open(f"{ROOT}/docs/NETWORK_DISPLAY.md", encoding="utf-8") as file:
        rows = {row.split("|")[1].strip(): row for row in file if row.count("|") == 4}
    for device in devices.DEVICES:
        row = rows[device.name]
        assert f" {device.fps} frames" in row and f"| {said[device.support]} |" in row
        assert ("1 pixel at a time" in row) == (device.scroll_step == 1)


def test_ids_are_unique():
    assert len(devices.BY_ID) == len(devices.DEVICES)
    assert devices.find("pi-4").name == "Raspberry Pi 4"
    assert devices.find("toaster") is None and devices.find(["pi-4"]) is None


@pytest.mark.parametrize("model,device", [
    ("Raspberry Pi Zero W Rev 1.1", "pi-zero"), ("Raspberry Pi Zero 2 W Rev 1.0", "pi-zero-2"),
    ("Raspberry Pi 2 Model B Rev 1.1", "pi-2"), ("Raspberry Pi 3 Model B Plus Rev 1.3", "pi-3"),
    ("Raspberry Pi 4 Model B Rev 1.5", "pi-4"), ("Raspberry Pi 400 Rev 1.0", "pi-4"),
    ("Raspberry Pi 500 Rev 1.0", "pi-5"), ("Raspberry Pi Compute Module 4 Rev 1.0", "pi-4"),
    ("Raspberry Pi Model B Plus Rev 1.2", ""), ("Raspberry Pi 4000", ""), ("toaster", ""), (None, "")])
def test_a_board_is_recognised(model, device):
    assert devices.raspberry_pi(model) == device
    assert not device or devices.find(device)


def answer(**display):
    shown = {"width": 128, "height": 32, "shown": 9, "refresh_hz": 100, **display}
    return status.describe("network", {"role": "network", "written_at": 100, "displays": [
        {"address": "pi", "width": 128, "height": 32, "answered_at": 100, "display": shown}]}, 100)


def test_the_display_says_what_it_is_and_which_version(monkeypatch):
    monkeypatch.setattr(status, "__version__", "3.11.0")
    known = answer(model="Raspberry Pi 3 Model B")
    assert (known["device"], known["address"]) == ("pi-3", "pi")
    assert "device" not in answer()
    assert "update" not in answer(version="3.11.0")["message"]
    assert "3.10.0 and this one 3.11.0: update the display" in answer(version="3.10.0")["message"]
    assert "update this one" in answer(version="3.12.1")["message"]
    for odd in ("<b>9</b>", None, ["3.0.0"], "9" * 50):
        assert answer(version=odd)["message"].endswith("Hz.")


def test_a_silent_pi_gets_advice_that_fits():
    silent = {"role": "network", "written_at": 100, "displays": [{"address": "x"}]}

    def said(chosen):
        found = status.describe("network", silent, 100, chosen=chosen)
        assert found.keys() == {"state", "message"}
        return found["message"]
    assert "Raspberry Pi 3 at x has not answered. Is it on" in said("pi-3")
    assert "WLED" in said("") and "WLED" in said("esp32-s3-wled") and "WLED" in said(["odd"])


def test_the_scroll_step_setting():
    assert network_scroll_step(config(type="network", scroll_step=1)) == 1
    assert network_scroll_step(config(type="panels", scroll_step=1)) is None
    # The panels here set the pace; the Display tab hides the setting.
    assert network_scroll_step(config(type="panels_and_network", scroll_step=1)) is None
    for bad in (0, 7, "x", True):
        assert network_scroll_step(config(type="network", scroll_step=bad)) is None
        with pytest.raises(ValueError, match="scroll_step"):
            network_output(config(type="network", address="a", scroll_step=bad))


def test_few_frames_per_second_do_not_make_text_jump():
    """At 21 fps, 100 px/s would be steps of 5 pixels, which nobody can read."""
    assert solve_crisp(100, 21).pixels_per_frame == 2
    assert solve_crisp(100, 21, max_pixels_per_frame=1).pixels_per_second == 21
    assert solve_crisp(300, 100).pixels_per_frame == 3  # panels are as before


class Helper:
    def set_scroll_speed(self, speed):
        self.speed = speed

    def set_pixels_per_frame(self, step):
        self.step = step


def test_plugins_scroll_with_the_step_of_the_display():
    helper = Helper()
    configure(helper, {}, config(type="network", address="a", fps=21, scroll_step=1))
    assert (helper.step, helper.speed) == (1, 21)

    class Manager:
        refresh_hz, max_scroll_step = 50.0, 1
    configure(helper, {}, {}, display_manager=Manager())
    assert (helper.step, helper.speed) == (1, 50)


def test_advice_offers_nothing_faster_than_the_step_allows():
    advice = speed_advice(180, 100, 10, 200, 1)
    assert advice["applied"]["pixels_per_second"] == 100
    assert {a["pixels_per_frame"] for a in advice["alternatives"]} == {1}


@pytest.mark.parametrize("model,board", [
    ("Raspberry Pi 4 Model B Rev 1.5", {"id": "pi-4", "model": "Raspberry Pi 4 Model B", "low": 2, "high": 4}),
    ("Raspberry Pi Model B Plus Rev 1.2", {}), ("", {})])
def test_this_board(monkeypatch, model, board):
    monkeypatch.setattr(devices, "board_model", lambda: model)
    assert devices.this_board() == board


def test_every_pi_has_a_usual_slowdown():
    assert set(devices.USUAL_SLOWDOWN) == {d.id for d in devices.DEVICES if d.id.startswith("pi-")}
