"""displays and screens (src/display_layout.py): what is read, saved and refused."""
import copy
import json

import pytest

from src.display_geometry import logical_size, physical_size
from src.display_layout import CHAIN, MIRROR, for_form, pictures, read_screen, save_form, set_brightness
from src.frame_stream.settings import BOTH, check_layout, network_fps, network_output

ESP32 = {"name": "Shelf", "address": "10.0.0.1", "width": 128, "height": 32, "fps": 21,
         "device": "esp32-s3-waveshare", "panel": [64, 32]}
PI = {"name": "Desk", "address": "10.0.0.2", "width": 64, "height": 32}


@pytest.fixture(autouse=True)
def no_emulator(monkeypatch):
    monkeypatch.delenv("EMULATOR", raising=False)


def config(*displays, arrangement=MIRROR, kind="network", **more):
    found = {"display": {"output": {"type": kind}, "hardware": {"rows": 32, "cols": 64, "chain_length": 2}},
             **more}
    save_form(found, list(displays), arrangement)
    return found


def test_a_saved_list_is_read_back():
    cfg = config(ESP32, PI, arrangement=CHAIN)
    assert cfg["screens"] == [{"id": "main", "arrangement": "chain", "displays": ["shelf", "desk"]}]
    assert json.loads(json.dumps(cfg)) == cfg
    screen = read_screen(cfg)
    assert [d.label for d in screen.displays] == ["Shelf", "Desk"]
    assert screen.displays[0].panel == (64, 32) and screen.displays[1].fps == 100
    assert pictures(screen)[0][:2] == physical_size(cfg) == logical_size(cfg) == (192, 32)
    output = network_output(cfg)
    assert output.parts(192) == [(0, 128), (128, 64)]
    assert network_fps(cfg) == output.pace == 21  # side by side, the slowest sets the pace


def test_the_size_is_that_of_the_displays_not_of_panels_here(monkeypatch):
    cfg = config({**PI, "width": 512, "height": 64})
    assert physical_size(cfg) == (512, 64)
    cfg["display"]["output"]["type"] = "panels"
    assert physical_size(cfg) == (128, 32)
    cfg["display"]["output"]["type"] = "network"
    monkeypatch.setenv("EMULATOR", "true")  # it shows display.hardware
    assert physical_size(cfg) == (128, 32)


def test_brightness_of_one_display():
    cfg = config({**ESP32, "brightness": 40}, PI, arrangement=CHAIN)
    assert [d.brightness for d in network_output(cfg).displays] == [40, 100]
    before = copy.deepcopy(cfg)
    assert set_brightness(cfg, "desk", "70") is None
    assert [d["brightness"] for d in for_form(cfg)["displays"]] == [40, 70]
    before["displays"]["desk"]["brightness"] = 70
    assert cfg == before
    for key, value in (("desk", 0), ("desk", 101), ("desk", None), ("gone", 50), (["desk"], 50)):
        assert set_brightness(cfg, key, value)
    assert cfg == before
    # A chain of several heights, and network displays beside panels.
    tall = config({**ESP32, "brightness": 40}, {**PI, "height": 64, "brightness": 30}, arrangement=CHAIN)
    assert [d.brightness for d in (*network_output(tall).displays, *network_output(tall).others)] == [40, 30]
    both = config({**ESP32, "brightness": 40}, kind=BOTH)
    assert network_output(both).brightness == 40


def test_led_spacing():
    cfg = config({**ESP32, "pitch_mm": "4"}, {**PI, "pitch_mm": 2.5}, arrangement=CHAIN)
    assert [d["pitch_mm"] for d in for_form(cfg)["displays"]] == [4.0, 2.5]
    for wrong in (0, 0.5, 21, "wide", True, float("nan"), [4]):
        with pytest.raises(ValueError, match="LED spacing"):
            config({**ESP32, "pitch_mm": wrong})
    save_form(cfg, [{**d, "pitch_mm": ""} for d in for_form(cfg)["displays"]], CHAIN)  # emptied
    assert all("pitch_mm" not in d for d in cfg["displays"].values())


def test_moving_a_display_changes_its_place_only():
    cfg = config(ESP32, PI, arrangement=CHAIN)
    cfg["displays"]["desk"]["note"] = "x"  # not on the form
    before = copy.deepcopy(cfg["displays"])
    form = for_form(cfg)
    assert [d["id"] for d in form["displays"]] == ["shelf", "desk"]
    save_form(cfg, form["displays"][::-1], CHAIN)
    assert cfg["screens"][0]["displays"] == ["desk", "shelf"] and cfg["displays"] == before


def test_a_new_name_keeps_the_id_and_a_removed_display_goes():
    cfg = config(ESP32, PI)
    renamed = {**for_form(cfg)["displays"][1], "name": "Bedroom"}
    save_form(cfg, json.dumps([renamed]), MIRROR)
    assert list(cfg["displays"]) == ["desk"] and cfg["displays"]["desk"]["name"] == "Bedroom"
    save_form(cfg, [], MIRROR)
    assert "displays" not in cfg and "screens" not in cfg


def test_a_display_in_no_screen_is_kept():
    cfg = config(ESP32, PI)
    cfg["displays"]["spare"] = {"address": "s"}
    save_form(cfg, for_form(cfg)["displays"][:1], MIRROR)
    assert set(cfg["displays"]) == {"shelf", "spare"}
    save_form(cfg, [], MIRROR)
    assert cfg["displays"] == {"spare": {"address": "s"}} and "screens" not in cfg


def test_ids_are_unique_and_readable():
    names = ["Küche 1!", "Küche 1!", "", "", "Panels", "日本"]
    cfg = config(*({"name": n, "address": f"a{i}", "width": 64, "height": 32}
                   for i, n in enumerate(names)))
    assert list(cfg["displays"]) == ["k-che-1", "k-che-1-2", "display-1", "display-2",
                                     "panels-2", "display-3"]
    assert len(read_screen(cfg).displays) == 6


@pytest.mark.parametrize("bad,said", [
    ({"address": ""}, "Shelf: enter its address"), ({"address": "a b"}, "not an address"),
    ({"address": "http://a"}, "not an address"), ({"address": "pi\0.local"}, "not an address"),
    ({"port": 70000}, "Shelf: the port"), ({"port": "x"}, "port"), ({"port": 10**400}, "port"),
    ({"fps": 0}, "frames per second"), ({"fps": 29.97}, "frames per second"), ({"fps": True}, "frames"),
    ({"width": -1}, "width"), ({"height": 2**31}, "height"),
])
def test_an_entry_that_cannot_be_used_changes_nothing(bad, said):
    cfg = config(PI)
    before = copy.deepcopy(cfg)
    with pytest.raises(ValueError, match=said):
        save_form(cfg, [PI, {**ESP32, **bad}], MIRROR)
    assert cfg == before


@pytest.mark.parametrize("displays", ["x", "{}", [1], None, "[" * 100_000, [PI] * 17])
def test_a_list_that_is_none_is_refused(displays):
    with pytest.raises(ValueError):
        save_form({}, displays, MIRROR)


@pytest.mark.parametrize("second,arrangement,said", [
    ({"width": 4000}, CHAIN, "4096 pixels wide"),
    ({"width": None}, CHAIN, "Desk: enter its width and height"),
    ({"address": ESP32["address"]}, CHAIN, "listed twice"),
])
def test_displays_that_do_not_fit_together(second, arrangement, said):
    cfg = config(ESP32, {**PI, **second}, arrangement=arrangement)
    with pytest.raises(ValueError, match=said):
        network_output(cfg)
    assert physical_size(cfg) == (128, 32)  # display.hardware stands in


@pytest.mark.parametrize("change,said", [
    ({"screens": []}, "Add a network display first"), ({"screens": "x"}, "a list"),
    ({"displays": [1]}, "an object"), ({"displays": {"desk": 1}}, "has no settings"),
    ({"screens": [{"displays": ["gone"]}]}, "not in displays"),
    ({"screens": [{"displays": [["x"]]}]}, "not in displays"), ({"screens": [1]}, "Add a network"),
    ({"screens": [{"displays": ["desk"], "arrangement": "above"}]}, "above"),
    ({"screens": [{"displays": ["desk"]}, {"displays": ["desk"]}]}, "more than one screen"),
    ({"displays": {"A b": PI}, "screens": [{"displays": ["A b"]}]}, "id of a display"),
])
def test_what_is_wrong_in_config_json_is_said(change, said):
    cfg = {**config(PI), **change}
    with pytest.raises(ValueError, match=said):
        network_output(cfg)
    assert isinstance(for_form(cfg)["displays"], list) and network_fps(cfg) == 100


def test_several_screens_are_not_lost_by_a_save():
    cfg = config(PI)
    cfg["screens"] *= 2
    with pytest.raises(ValueError, match="more than one screen"):
        save_form(cfg, [PI], MIRROR)


def test_beside_panels_here():
    cfg = config({"address": "a"}, kind=BOTH)
    assert network_output(cfg).parts(128) == [(0, 128)]  # no size: that of the panels here
    cfg = config({**PI, "height": 48}, kind=BOTH)
    with pytest.raises(ValueError, match="Desk is 64x48 and the panels here 128x32"):
        check_layout(cfg)
    cfg["screens"][0]["arrangement"] = CHAIN
    with pytest.raises(ValueError, match="48 pixels high and the panels here 32"):
        check_layout(cfg)


OLD = {"type": "network", "address": "a"}


def test_settings_from_before_there_were_screens():
    old = {"display": {"hardware": {"rows": 32, "cols": 64, "chain_length": 3}, "output": {
        "type": "network", "address": "a", "fps": 60, "width": 128, "device": "pi-4", "scroll_step": 1,
        "arrangement": "side_by_side", "more_displays": [{"address": "b", "port": 4049}]}}}
    before = network_output(old)
    assert before.parts(192) == [(0, 128), (128, 64)] and physical_size(old) == (192, 32)
    form = for_form(old)
    assert form["arrangement"] == CHAIN and form["displays"][0]["panel"] == [64, 32]
    save_form(old, form["displays"], form["arrangement"])
    assert old["display"]["output"] == {"type": "network", "scroll_step": 1}
    assert network_output(old) == before and physical_size(old) == (192, 32)
    for wrong in ({"output": {**OLD, "arrangement": "above"}}, {"output": OLD, "hardware": {"rows": None}}):
        with pytest.raises(ValueError, match="above|hardware"):
            network_output({"display": wrong})
        assert for_form({"display": wrong})["displays"][0]["address"] == "a"
        assert network_fps({"display": wrong}) == 100
    # Turned panels: the size is known, how they stand is not.
    turned = {"display": {"hardware": {"rows": 32, "cols": 64, "chain_length": 1, "orientation": "90"},
                          "output": {"type": "network", "address": "a"}}}
    assert physical_size(turned) == (32, 64) and "panel" not in for_form(turned)["displays"][0]
