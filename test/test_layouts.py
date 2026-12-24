"""Saved, shareable plugin layouts (src/plugin_system/layouts.py) and their routes."""

import io
import json
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.plugin_system import layouts as L  # noqa: E402
from test.test_layout_preview import SCHEMA, plugin_dir  # noqa: E402,F401  (fixture)

ELEMENTS = {
    "style": {
        "score_text": {
            "font_size": {"type": "integer", "default": 8, "minimum": 4, "maximum": 16},
            "text_color": {"type": "array", "default": [255, 255, 255]},
            "font": {"type": "string", "default": "PressStart2P-Regular.ttf"},
            "visible": {"type": "boolean", "default": True},
        },
    },
    "layout": {"score": {"x_offset": {"type": "integer", "default": 0},
                         "y_offset": {"type": "integer", "default": 0}}},
    "modes": ["live"],
}


# ── sanitize ─────────────────────────────────────────────────────────────────

def test_sanitize_keeps_only_declared_fields_that_differ_from_default():
    block, dropped = L.sanitize({
        "score_text": {"font_size": 10, "text_color": [255, 255, 255], "evil": 1},
        "layout": {"score": {"x_offset": 3}, "nope": {"x_offset": 1}},
        "favorite_teams": ["X"],
        "modes": {"live": {"score_text": {"font_size": None, "visible": False}},
                  "other": {"score_text": {"font_size": 5}}},
    }, ELEMENTS)
    assert block == {"score_text": {"font_size": 10}, "layout": {"score": {"x_offset": 3}},
                     "modes": {"live": {"score_text": {"visible": False}}}}
    assert dropped == []


def test_sanitize_rejects_bad_values():
    block, dropped = L.sanitize({
        "score_text": {"font_size": "big", "text_color": [300, 0, 0], "font": "../../etc/passwd",
                       "visible": 1},
        "layout": {"score": {"x_offset": True, "y_offset": float("nan")}},
    }, ELEMENTS)
    assert block == {}
    assert sorted(dropped) == ["layout.score.x_offset", "layout.score.y_offset", "score_text.font",
                               "score_text.font_size", "score_text.text_color", "score_text.visible"]


def test_sanitize_clamps_numbers_to_the_schema():
    block, _ = L.sanitize({"score_text": {"font_size": 99}, "layout": {"score": {"x_offset": 10_000}}},
                          ELEMENTS)
    assert block["score_text"]["font_size"] == 16
    assert block["layout"]["score"]["x_offset"] == L.OFFSET_LIMIT


def test_materialize_resets_every_field_it_does_not_set():
    full = L.materialize({"score_text": {"font_size": 10}}, ELEMENTS)
    assert full["score_text"] == {"font_size": 10, "text_color": [255, 255, 255],
                                  "font": "PressStart2P-Regular.ttf", "visible": True}
    assert full["layout"]["score"] == {"x_offset": 0, "y_offset": 0}
    assert full["modes"]["live"]["score_text"]["font_size"] is None
    # Default is "everything at its default", which the resolver reads as uncustomised.
    assert L.sanitize(L.materialize({}, ELEMENTS), ELEMENTS)[0] == {}


def test_changes_from_returns_only_what_differs_from_the_stored_block():
    stored = {"score_text": {"font_size": 10}, "layout": {"score": {"y_offset": -5}},
              "modes": {"live": {"score_text": {"visible": False}}}}
    # Same look, written differently: nothing to save.
    assert L.changes_from(stored, {"score_text": {"font_size": 10, "visible": True},
                                   "layout": {"score": {"y_offset": -5}},
                                   "modes": {"live": {"score_text": {"visible": False}}}}, ELEMENTS) == {}
    # Back to Default: exactly the customised fields return to default / inherit.
    assert L.changes_from(stored, {}, ELEMENTS) == {
        "score_text": {"font_size": 8}, "layout": {"score": {"y_offset": 0}},
        "modes": {"live": {"score_text": {"visible": None}}}}
    assert L.changes_from({}, {"layout": {"score": {"x_offset": 2}}}, ELEMENTS) == {
        "layout": {"score": {"x_offset": 2}}}


# ── scaling ──────────────────────────────────────────────────────────────────

def test_scale_offsets_per_axis_and_fonts_by_the_smaller_ratio():
    block = {"score_text": {"font_size": 8}, "layout": {"score": {"x_offset": 4, "y_offset": -2}},
             "modes": {"live": {"layout": {"score": {"x_offset": 2}}}}}
    out, notes = L.scale(block, ELEMENTS, [64, 32], [128, 64])
    assert out["layout"]["score"] == {"x_offset": 8, "y_offset": -4}
    assert out["modes"]["live"]["layout"]["score"]["x_offset"] == 4
    assert out["score_text"]["font_size"] == 16
    assert notes and "64×32 to 128×64" in notes[0]
    assert block["layout"]["score"]["x_offset"] == 4  # input untouched


def test_scale_clamps_fonts_and_says_so():
    out, notes = L.scale({"score_text": {"font_size": 8}}, ELEMENTS, [256, 64], [64, 32])
    assert out["score_text"]["font_size"] == 4  # 8 * 0.25 = 2, schema minimum is 4
    assert any("score_text" in n for n in notes)


def test_scale_is_a_no_op_on_the_same_or_unknown_panel():
    block = {"layout": {"score": {"x_offset": 3}}}
    assert L.scale(block, ELEMENTS, [128, 32], [128, 32]) == (block, [])
    assert L.scale(block, ELEMENTS, None, [128, 32]) == (block, [])


# ── documents and storage ────────────────────────────────────────────────────

def test_parse_document_checks_plugin_format_and_size():
    with pytest.raises(L.LayoutError, match="not valid JSON"):
        L.parse_document("{nope", "p", ELEMENTS)
    with pytest.raises(L.LayoutError, match="not an LEDMatrix layout"):
        L.parse_document({"name": "x"}, "p", ELEMENTS)
    with pytest.raises(L.LayoutError, match='for "other"'):
        L.parse_document({"plugin": "other", "customization": {}}, "p", ELEMENTS)
    with pytest.raises(L.LayoutError, match="newer"):
        L.parse_document({"format": 99, "customization": {}}, "p", ELEMENTS)
    with pytest.raises(L.LayoutError, match="too large"):
        L.parse_document("x" * (L.MAX_LAYOUT_BYTES + 1), "p", ELEMENTS)
    doc, notes = L.parse_document({"name": "  Big   score ", "panel": [64, "x"],
                                   "customization": {"score_text": {"font_size": 12, "junk": 1},
                                                     "layout": {"score": {"x_offset": "a"}}}},
                                  "p", ELEMENTS)
    assert doc["name"] == "Big score" and doc["panel"] is None
    assert doc["customization"] == {"score_text": {"font_size": 12}}
    assert notes and "layout.score.x_offset" in notes[0]


def test_save_list_load_delete(tmp_path, plugin_dir):  # noqa: F811
    els = L.elements_for(plugin_dir)
    root = tmp_path / "layouts"
    (plugin_dir / "layouts").mkdir()
    (plugin_dir / "layouts" / "compact.json").write_text(json.dumps(
        {"name": "Compact", "panel": [64, 32], "customization": {"layout": {"big": {"x_offset": 2}}}}))
    (plugin_dir / "layouts" / "Bad Name.json").write_text("{}")  # not a valid slug: ignored

    doc = L.build_document("My Look!", "probe-plugin", "1.0.0", [128, 32],
                           {"layout": {"big": {"y_offset": 1}}})
    assert L.save_layout(doc, "probe-plugin", root) == "my-look"
    with pytest.raises(FileExistsError):
        L.save_layout(doc, "probe-plugin", root)
    L.save_layout(doc, "probe-plugin", root, overwrite=True)
    with pytest.raises(L.LayoutError):
        L.save_layout(L.build_document("Default", "probe-plugin", "", [1, 1], {}), "probe-plugin", root)

    ids = [e["id"] for e in L.list_layouts("probe-plugin", plugin_dir, root, els)]
    assert ids == ["default/default", "plugin/compact", "user/my-look"]

    loaded, _ = L.load_layout("user", "my-look", "probe-plugin", plugin_dir, root, els)
    assert loaded["customization"] == {"layout": {"big": {"y_offset": 1}}}
    for bad in [("user", "../x"), ("plugin", "nope"), ("system", "x")]:
        with pytest.raises(L.LayoutError):
            L.load_layout(*bad, "probe-plugin", plugin_dir, root, els)

    # The stored config tells which layout is on the display, scaled to the panel.
    assert L.active_layout({}, "probe-plugin", plugin_dir, root, els, [128, 32]) == "default/default"
    assert L.active_layout({"layout": {"big": {"y_offset": 1, "x_offset": 0}}}, "probe-plugin",
                           plugin_dir, root, els, [128, 32]) == "user/my-look"
    assert L.active_layout({"layout": {"big": {"x_offset": 4}}}, "probe-plugin",
                           plugin_dir, root, els, [128, 32]) == "plugin/compact"
    assert L.active_layout({"layout": {"big": {"x_offset": 9}}}, "probe-plugin",
                           plugin_dir, root, els, [128, 32]) == ""

    assert L.delete_layout("my-look", "probe-plugin", root)
    assert not L.delete_layout("my-look", "probe-plugin", root)
    assert not L.delete_layout("../../x", "probe-plugin", root)
    assert L.user_dir(root, "../escape") is None


# ── routes ───────────────────────────────────────────────────────────────────

@pytest.fixture
def client(plugin_dir, tmp_path):  # noqa: F811
    from flask import Flask
    from web_interface.blueprints import composer as C

    root = Path(__file__).resolve().parent.parent
    app = Flask(__name__, template_folder=str(root / "web_interface/templates"))
    cfg_path = tmp_path / "config" / "config.json"
    cfg_path.parent.mkdir()
    cfg_path.write_text(json.dumps({"probe-plugin": {"customization": {}}}))

    class CM:
        config_path = str(cfg_path)

        def load_config(self):
            return json.loads(cfg_path.read_text())

    C.composer_bp.plugins_dir = plugin_dir.parent
    C.composer_bp.project_root = root
    C.composer_bp.config_manager = CM()
    if "composer" not in app.blueprints:
        app.register_blueprint(C.composer_bp, url_prefix="/composer")
    yield app.test_client()
    C.composer_bp.config_manager = None


def test_layout_routes_round_trip(client, tmp_path):
    base = "/composer/api/layout/probe-plugin/layouts"
    r = client.get(base)
    assert r.get_json()["active"] == "default/default"
    assert [x["id"] for x in r.get_json()["layouts"]] == ["default/default"]

    r = client.post(base, json={"name": "Shifted", "customization": {
        "layout": {"big": {"x_offset": 5}}, "enabled": False}})
    assert r.status_code == 200 and r.get_json()["id"] == "user/shifted"
    stored = json.loads((tmp_path / "config/layouts/probe-plugin/shifted.json").read_text())
    assert stored["customization"] == {"layout": {"big": {"x_offset": 5}}}  # "enabled" dropped
    assert stored["panel"] == [128, 32]
    assert client.post(base, json={"name": "Shifted", "customization": {}}).status_code == 409

    r = client.get(base + "/user/shifted")
    data = r.get_json()
    assert data["customization"]["layout"]["big"] == {"x_offset": 5, "y_offset": 0}
    assert data["changes"] == {"layout": {"big": {"x_offset": 5}}}
    assert data["customization"]["big"]["text_color"] == [255, 255, 255]
    assert data["notes"] == []

    # Export builds the shareable file (the browser downloads it).
    shared = client.post(base, json={"name": "Shifted", "export": True, "customization":
                                     data["customization"]}).get_json()["document"]

    # Someone on a 64x32 panel exported this; it scales to ours.
    shared.update(name="From a friend", panel=[64, 32])
    r = client.post(base + "/import", json={"document": json.dumps(shared), "save": True})
    data = r.get_json()
    assert data["customization"]["layout"]["big"]["x_offset"] == 10
    assert data["notes"] and "Scaled" in data["notes"][0]
    assert data["id"] == "user/from-a-friend"

    assert client.post(base + "/import", json={"document": "{}"}).status_code == 400
    r = client.post(base, json={"name": "x", "customization": {}, "export": True})
    assert r.get_json()["document"]["plugin"] == "probe-plugin"
    assert not (tmp_path / "config/layouts/probe-plugin/x.json").exists()

    assert client.delete(base + "/user/shifted").status_code == 200
    assert client.delete(base + "/user/shifted").status_code == 404
    assert client.get("/composer/api/layout/..%2Fx/layouts").status_code in (400, 404)


# ── backups ──────────────────────────────────────────────────────────────────

def test_backup_round_trips_saved_layouts(tmp_path):
    from src import backup_manager as B

    src = tmp_path / "src"
    (src / "config/layouts/hockey-scoreboard").mkdir(parents=True)
    (src / "config/config.json").write_text("{}")
    (src / "config/layouts/hockey-scoreboard/big-score.json").write_text('{"customization": {}}')
    (src / "config/layouts/hockey-scoreboard/notes.txt").write_text("not a layout")
    assert B.preview_backup_contents(src)["layouts"] == 1

    zip_path = B.create_backup(src, tmp_path / "out")
    names = zipfile.ZipFile(zip_path).namelist()
    assert "config/layouts/hockey-scoreboard/big-score.json" in names
    assert "config/layouts/hockey-scoreboard/notes.txt" not in names
    assert "layouts" in B.validate_backup(zip_path)[2]["detected_contents"]

    dst = tmp_path / "dst"
    dst.mkdir()
    res = B.restore_backup(zip_path, dst, B.RestoreOptions(reinstall_plugins=False))
    assert "layouts (1)" in res.restored
    assert (dst / "config/layouts/hockey-scoreboard/big-score.json").exists()

    dst2 = tmp_path / "dst2"
    dst2.mkdir()
    res = B.restore_backup(zip_path, dst2, B.RestoreOptions(restore_config=False, reinstall_plugins=False))
    assert "layouts" in res.skipped
    assert not (dst2 / "config/layouts").exists()


def test_restore_rejects_odd_layout_paths(tmp_path):
    from src import backup_manager as B

    zip_path = tmp_path / "b.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr(B.MANIFEST_NAME, json.dumps(B._build_manifest(["layouts"])))
        zf.writestr("config/layouts/p/run.py", "print(1)")
        zf.writestr("config/layouts/p/ok.json", "{}")
    dst = tmp_path / "dst"
    dst.mkdir()
    res = B.restore_backup(zip_path, dst, B.RestoreOptions(reinstall_plugins=False))
    assert not (dst / "config/layouts/p/run.py").exists()
    assert (dst / "config/layouts/p/ok.json").exists()
    assert any("run.py" in e for e in res.errors)


def test_layout_file_is_plain_data():
    """A shared layout is JSON with only these keys; nothing executes on load."""
    doc = L.build_document("x", "p", "1", [64, 32], {})
    assert set(doc) == {"format", "name", "description", "plugin", "plugin_version",
                        "panel", "created", "customization"}
    io.StringIO(json.dumps(doc))  # serialisable
