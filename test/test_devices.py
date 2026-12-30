"""The devices a picture can be sent to, and their starting settings."""
import pytest

from src.common.scroll_config import configure, solve_crisp, speed_advice
from src.frame_stream import devices
from src.frame_stream.settings import MAX_FPS, network_output, network_scroll_step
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


def test_the_scroll_step_setting():
    assert network_scroll_step(config(type="network", scroll_step=1)) == 1
    assert network_scroll_step(config(type="panels", scroll_step=1)) is None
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
