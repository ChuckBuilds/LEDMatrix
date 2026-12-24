"""The layout editor's renderer and element finder (src/plugin_system/layout_preview.py).

The end-to-end tests build a tiny real plugin in tmp_path -- one text element
with a colour and offsets, one with only a colour -- and check that the probe
finds each one where it is drawn, that offsets in the editor's overlay move
it, and that a style is linked to the element it draws by pixel rather than
by bounding box.
"""
import json
import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.plugin_system import layout_preview as lp  # noqa: E402

SCHEMA = {
    "type": "object",
    "properties": {
        "enabled": {"type": "boolean", "default": True},
        "customization": {
            "type": "object",
            "x-style-elements": {
                "big": {"title": "Big", "color": {"default": [255, 255, 255]}, "offsets": True},
                "small": {"title": "Small", "color": {"default": [0, 255, 0]}},
            },
            "x-style-modes": ["live", "recent"],
        },
    },
}

MANAGER = '''
from src.plugin_system.base_plugin import BasePlugin
from src import element_style as es


class Probe(BasePlugin):
    def update(self):
        pass

    def display(self, force_clear=False):
        dm = self.display_manager
        dm.clear()
        cfg = self.config
        dx = es.layout_offset(cfg, "big", "x_offset", 0)
        dy = es.layout_offset(cfg, "big", "y_offset", 0)
        big = es.element_color(cfg, "big", (255, 255, 255))
        small = es.element_color(cfg, "small", (0, 255, 0))
        dm.draw.rectangle([10 + dx, 4 + dy, 19 + dx, 9 + dy], fill=tuple(big))
        # "small" is drawn at both ends, so its box spans the middle.
        dm.draw.rectangle([0, 28, 3, 31], fill=tuple(small))
        dm.draw.rectangle([60, 28, 63, 31], fill=tuple(small))
        dm.update_display()
'''


@pytest.fixture
def plugin_dir(tmp_path):
    d = tmp_path / "probe-plugin"
    d.mkdir()
    (d / "manifest.json").write_text(json.dumps({
        "id": "probe-plugin", "name": "Probe", "version": "1.0.0",
        "entry_point": "manager.py", "class_name": "Probe",
        "display_modes": ["probe_live"],
    }))
    (d / "config_schema.json").write_text(json.dumps(SCHEMA))
    (d / "manager.py").write_text(MANAGER)
    return d


def _run(plugin_dir, **kw):
    req = {"plugin_id": "probe-plugin", "plugin_dir": str(plugin_dir),
           "width": 64, "height": 32, "probe": True}
    req.update(kw)
    return lp.run(req)


# ── Pure helpers ─────────────────────────────────────────────────────────────

def test_describe_elements_reads_x_style_elements():
    d = lp.describe_elements(SCHEMA)
    assert set(d["style"]) == {"big", "small"}
    assert "text_color" in d["style"]["big"]
    assert set(d["layout"]) == {"big"}
    assert {"x_offset", "y_offset"} <= set(d["layout"]["big"])
    assert d["modes"] == ["live", "recent"]


def test_describe_elements_on_a_plugin_without_customization():
    assert lp.describe_elements({"properties": {"enabled": {"type": "boolean"}}}) == {
        "style": {}, "layout": {}, "modes": []}


@pytest.mark.parametrize("display_mode,expected", [
    ("nhl_live", "live"),
    ("recent", "recent"),
    ("nhl_upcoming", None),
    ("delivered", None),        # ends in "live" text but not "_live"
])
def test_style_mode_for(display_mode, expected):
    assert lp.style_mode_for(display_mode, ["live", "recent"]) == expected


def test_style_mode_prefers_the_longest_match():
    assert lp.style_mode_for("x_live_recent", ["recent", "live_recent"]) == "live_recent"


def test_probes_set_the_active_mode_too():
    probes = lp.build_probes(lp.describe_elements(SCHEMA), 64, 32, "live", (255, 0, 255))
    big_style = next(p for p in probes if p[:2] == ("style", "big"))
    paths = [tuple(path) for path, _ in big_style[2]]
    assert ("customization", "big", "text_color") in paths
    assert ("customization", "modes", "live", "big", "text_color") in paths
    big_layout = next(p for p in probes if p[:2] == ("layout", "big"))
    # pushed a whole panel down, off the bottom
    assert all(v == 64 for _, v in big_layout[2])


def test_probe_colour_avoids_colours_in_the_frame():
    img = Image.new("RGB", (4, 4), (255, 0, 255))
    assert lp._pick_probe_color(img) != (255, 0, 255)


# ── End to end ───────────────────────────────────────────────────────────────

def test_finds_each_element_where_it_is_drawn(plugin_dir):
    out = _run(plugin_dir)
    assert out["status"] == "success"
    assert out["modes"] == ["probe_live"]
    assert out["style_mode"] == "live"
    assert out["boxes"]["style"]["big"] == [10, 4, 20, 10]
    assert out["boxes"]["layout"]["big"] == [10, 4, 20, 10]
    assert out["boxes"]["style"]["small"] == [0, 28, 64, 32]


def test_links_are_by_pixel_not_by_box(plugin_dir):
    out = _run(plugin_dir, customization={"layout": {"big": {"y_offset": 20}}})
    # big now sits between small's two squares, inside small's bounding box
    assert out["boxes"]["layout"]["big"] == [10, 24, 20, 30]
    assert out["links"]["big"] == ["big"]
    assert out["links"]["small"] == []


def test_unsaved_offsets_move_the_render(plugin_dir):
    out = _run(plugin_dir, probe=False, customization={"layout": {"big": {"x_offset": 5}}})
    import base64
    import io
    img = Image.open(io.BytesIO(base64.b64decode(out["image"]))).convert("RGB")
    assert img.getpixel((15, 5)) == (255, 255, 255)
    assert img.getpixel((10, 5)) == (0, 0, 0)
    assert out["boxes"] == {"style": {}, "layout": {}}


def test_saved_customization_is_the_starting_point(plugin_dir):
    saved = {"customization": {"big": {"text_color": [255, 0, 0]}}}
    out = _run(plugin_dir, probe=False, user_config=saved)
    import base64
    import io
    img = Image.open(io.BytesIO(base64.b64decode(out["image"]))).convert("RGB")
    assert img.getpixel((12, 5)) == (255, 0, 0)
    assert out["saved_customization"] == saved["customization"]


def test_main_reports_errors_as_json(monkeypatch, capsys):
    import io
    monkeypatch.setattr(sys, "stdin", io.StringIO('{"plugin_id": "x", "plugin_dir": "/nonexistent"}'))
    assert lp.main() == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "error"


# ── Routes ───────────────────────────────────────────────────────────────────

@pytest.fixture
def client(plugin_dir):
    from flask import Flask
    from web_interface.blueprints import composer as C

    root = Path(__file__).resolve().parent.parent
    app = Flask(__name__, template_folder=str(root / "web_interface/templates"))
    C.composer_bp.plugins_dir = plugin_dir.parent
    C.composer_bp.project_root = root
    C.composer_bp.config_manager = None
    if "composer" not in app.blueprints:
        app.register_blueprint(C.composer_bp, url_prefix="/composer")
    return app.test_client()


def test_layout_page_renders(client):
    r = client.get("/composer/layout/probe-plugin")
    assert r.status_code == 200
    assert b"layoutEditor(&#34;probe-plugin&#34;)" in r.data or b'layoutEditor("probe-plugin")' in r.data


def test_layout_page_ignores_a_bad_id(client):
    r = client.get("/composer/layout/NOT_VALID")
    assert r.status_code == 200
    assert b"NOT_VALID" not in r.data


def test_layout_plugins_lists_editable_plugins(client):
    data = client.get("/composer/api/layout/plugins").get_json()
    assert [p["id"] for p in data["plugins"]] == ["probe-plugin"]
    assert data["plugins"][0]["elements"] == 2
    assert data["panel"] == {"width": 128, "height": 32}


@pytest.mark.parametrize("plugin_id,status", [("..", 400), ("Bad_ID", 400), ("missing", 404)])
def test_render_rejects_bad_ids(client, plugin_id, status):
    r = client.post(f"/composer/api/layout/{plugin_id}/render", json={})
    assert r.status_code == status


def test_render_rejects_a_bad_mode_and_customization(client):
    r = client.post("/composer/api/layout/probe-plugin/render", json={"mode": "a b;c"})
    assert r.status_code == 400
    r = client.post("/composer/api/layout/probe-plugin/render", json={"customization": [1]})
    assert r.status_code == 400


def test_render_runs_in_a_subprocess(client):
    r = client.post("/composer/api/layout/probe-plugin/render",
                    json={"probe": True, "width": 64, "height": 32})
    data = r.get_json()
    assert r.status_code == 200, data
    assert data["boxes"]["layout"]["big"] == [10, 4, 20, 10]


# ── locate: which screens an element is on, and declared-but-unused settings ─

def test_locate_reports_the_screens_an_element_is_on(plugin_dir):
    out = lp.run({"plugin_id": "probe-plugin", "plugin_dir": str(plugin_dir),
                  "width": 64, "height": 32, "locate": "all"})
    assert out["status"] == "success"
    assert out["found"]["layout"]["big"] == ["probe_live"]
    assert out["found"]["style"]["small"] == ["probe_live"]


def test_locate_reports_a_setting_the_plugin_ignores(plugin_dir):
    schema = json.loads((plugin_dir / "config_schema.json").read_text())
    schema["properties"]["customization"]["x-style-elements"]["ghost"] = {
        "title": "Ghost", "color": {"default": [255, 0, 0]}, "offsets": True}
    (plugin_dir / "config_schema.json").write_text(json.dumps(schema))
    out = lp.run({"plugin_id": "probe-plugin", "plugin_dir": str(plugin_dir),
                  "width": 64, "height": 32, "locate": [["layout", "ghost"], ["style", "ghost"]]})
    assert out["found"] == {"style": {"ghost": []}, "layout": {"ghost": []}}


def test_route_validates_locate_targets(client):
    from web_interface.blueprints import composer as C
    assert C._locate_targets([["layout", "big"], ["bad", "x"], ["style", "a.b"], "junk"]) == [["layout", "big"]]
    assert C._locate_targets("all") is None
    r = client.post("/composer/api/layout/probe-plugin/render",
                    json={"locate": [["layout", "big"]], "width": 64, "height": 32})
    assert r.status_code == 200
    assert r.get_json()["found"]["layout"]["big"] == ["probe_live"]


def test_check_layout_settings_script(plugin_dir, capsys):
    import importlib.util
    root = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location("cls", root / "scripts/check_layout_settings.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.check_plugin(plugin_dir, 64, 32, 120)["unused"] == []


# ── The scrolling ticker as a screen ─────────────────────────────────────────

TICKER_PLUGIN = '''
from PIL import Image, ImageDraw
from src.plugin_system.base_plugin import BasePlugin


class Plug(BasePlugin):
    def update(self):
        pass

    def display(self, force_clear=False):
        d = ImageDraw.Draw(self.display_manager.image)
        title = "SCREEN"
        d.text((2, 2), title, fill=(255, 255, 255))
        self.display_manager.update_display()

    def _card(self, name):
        im = Image.new("RGB", (100, 32))
        d = ImageDraw.Draw(im)
        d.text((2, 2), name, fill=(255, 255, 255))
        return im

    def get_vegas_content(self):
        return [self._card("CARD%d" % n) for n in range(CARDS)]
'''


@pytest.fixture
def ticker_plugin(tmp_path):
    def make(cards=3):
        # The loader keeps a module per plugin id, so each test needs its own.
        d = tmp_path / f'{tmp_path.name.replace("_", "-")}-{cards}'
        d.mkdir()
        (d / 'manifest.json').write_text(json.dumps({
            'id': d.name, 'name': 'Tick', 'version': '1.0.0', 'class_name': 'Plug',
            'entry_point': 'manager.py', 'display_modes': ['tick']}))
        (d / 'config_schema.json').write_text(json.dumps({'type': 'object', 'properties': {}}))
        (d / 'manager.py').write_text(TICKER_PLUGIN.replace('CARDS', str(cards)))
        return d
    return make


def _run_ticker(d, **kw):
    return lp.run({'plugin_id': d.name, 'plugin_dir': str(d), 'width': 128, 'height': 32, **kw})


def test_ticker_is_a_screen_only_for_plugins_with_their_own_ticker_content(plugin_dir, ticker_plugin):
    assert lp.TICKER_MODE not in _run(plugin_dir)['modes']
    r = _run_ticker(ticker_plugin())
    assert r['modes'] == ['tick', lp.TICKER_MODE]
    assert (r['mode'], r['width']) == ('tick', 128)  # still opens on the normal screen


def test_ticker_finds_what_the_cards_draw_not_what_the_screen_draws(ticker_plugin):
    d = ticker_plugin()
    screen = _run_ticker(d, probe=True)
    ticker = _run_ticker(d, probe=True, mode=lp.TICKER_MODE)
    assert list(screen['boxes']['auto']) == ['display.title']
    assert len(ticker['boxes']['auto']) == 1 and 'display.title' not in ticker['boxes']['auto']
    assert ticker['width'] > 128 and ticker['height'] == 32
    assert all(ticker['boxes']['auto'].values())


def test_ticker_edit_changes_the_ticker_and_not_the_screen(ticker_plugin):
    d = ticker_plugin()
    key = next(iter(_run_ticker(d, probe=True, mode=lp.TICKER_MODE)['boxes']['auto']))
    edit = {'auto': {key: {'text_color': [255, 0, 0]}}}
    for mode, changes in (('tick', False), (lp.TICKER_MODE, True)):
        before = _run_ticker(d, mode=mode)['image']
        assert (_run_ticker(d, mode=mode, customization=edit)['image'] != before) is changes


def test_long_ticker_is_cut_and_an_empty_one_is_survived(ticker_plugin):
    assert _run_ticker(ticker_plugin(40), mode=lp.TICKER_MODE)['width'] == lp.TICKER_WIDTH
    assert _run_ticker(ticker_plugin(0), mode=lp.TICKER_MODE)['status'] == 'success'


def test_moving_the_leftmost_ticker_item_shows(ticker_plugin):
    d = ticker_plugin(1)
    before = _run_ticker(d, probe=True, mode=lp.TICKER_MODE)
    (key, box), = before['boxes']['auto'].items()
    after = _run_ticker(d, probe=True, mode=lp.TICKER_MODE,
                        customization={'auto': {key: {'x_offset': 10}}})
    assert after['boxes']['auto'][key][0] == box[0] + 10


def test_locate_includes_the_ticker(ticker_plugin):
    d = ticker_plugin()
    found = _run_ticker(d, locate='all')['found']['auto']
    assert sorted(m for modes in found.values() for m in modes) == ['tick', lp.TICKER_MODE]


# ── Screens that scroll ──────────────────────────────────────────────────────

SCROLL_PLUGIN = '''
from PIL import Image, ImageDraw
from src.common.scroll_helper import ScrollHelper
from src.plugin_system.base_plugin import BasePlugin


class Plug(BasePlugin):
    def update(self):
        self.scroll_helper = ScrollHelper(128, 32)
        im = Image.new("RGB", (300, 32))
        d = ImageDraw.Draw(im)
        headline = "HEADLINE"
        d.text((2, 10), headline, fill=(255, 255, 255))
        self.scroll_helper.create_scrolling_image([im], item_gap=8)

    def display(self, force_clear=False):
        self.scroll_helper.update_scroll_position()
        self.display_manager.image.paste(self.scroll_helper.get_visible_portion(), (0, 0))
        self.display_manager.update_display()
'''


def test_scrolling_screen_is_shown_where_its_content_starts(tmp_path):
    from src.common.scroll_helper import ScrollHelper
    real = ScrollHelper.get_visible_portion
    d = tmp_path / 'scroll-held'
    d.mkdir()
    (d / 'manifest.json').write_text(json.dumps({
        'id': d.name, 'name': 'Scroll', 'version': '1.0.0', 'class_name': 'Plug',
        'entry_point': 'manager.py', 'display_modes': ['scroll']}))
    (d / 'config_schema.json').write_text(json.dumps({'type': 'object', 'properties': {}}))
    (d / 'manager.py').write_text(SCROLL_PLUGIN)

    r = _run_ticker(d, probe=True)
    (key, box), = r['boxes']['auto'].items()
    assert box and box[0] < 20  # not off the right-hand edge
    assert _run_ticker(d)['image'] == r['image']  # the clock does not move it
    moved = _run_ticker(d, probe=True, customization={'auto': {key: {'x_offset': 10}}})
    assert moved['boxes']['auto'][key][0] == box[0] + 10
    assert ScrollHelper.get_visible_portion is real  # preview only
