"""
Smoke tests for the settings tooltips + search UI.

These render the settings partials through Flask and assert that every settings
field carries:
  - a stable search anchor id (`id="setting-..."` on its .form-group), and
  - an info tooltip (`class="help-tip"` emitted by the help_tip macro).

They guard against macro/import breakage and against fields losing their anchor
or tooltip when partials are edited. See web_interface/static/v3/js/tooltips.js
and settings-search.js for the consumers of this markup.
"""

import html
import json
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from flask import Flask

PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))


# A realistic-enough config so the hand-written partials render every field.
REALISTIC_CONFIG = {
    "web_display_autostart": True,
    "timezone": "America/Chicago",
    "location": {"city": "Dallas", "state": "Texas", "country": "US"},
    "plugin_system": {
        "auto_discover": True,
        "auto_load_enabled": True,
        "development_mode": False,
        "plugins_directory": "plugin-repos",
    },
    "schedule": {},
    "dim_schedule": {"dim_brightness": 30},
    "sync": {"role": "standalone", "port": 5765, "follower_position": "left"},
    "display": {
        "hardware": {
            "rows": 32, "cols": 64, "chain_length": 2, "parallel": 1,
            "brightness": 95, "hardware_mapping": "adafruit-hat-pwm",
            "led_rgb_sequence": "RGB", "multiplexing": 0, "panel_type": "",
            "row_address_type": 0, "scan_mode": 0, "pwm_bits": 9,
            "pwm_dither_bits": 1, "pwm_lsb_nanoseconds": 130,
            "limit_refresh_rate_hz": 120, "disable_hardware_pulsing": False,
            "inverse_colors": False, "show_refresh_rate": False,
        },
        "runtime": {"gpio_slowdown": 3, "rp1_rio": 0},
        "double_sided": {"enabled": False, "copies": 2, "axis": "horizontal"},
        "use_short_date_format": False,
        "dynamic_duration": {"max_duration_seconds": 180},
        "vegas_scroll": {
            "enabled": False, "scroll_speed": 50, "separator_width": 32,
            "target_fps": 125, "buffer_ahead": 2,
            "plugin_order": [], "excluded_plugins": [],
        },
        "display_durations": {"clock": 15, "weather": 30},
    },
}


@pytest.fixture
def client():
    base = PROJECT_ROOT / "web_interface"
    app = Flask(
        __name__,
        template_folder=str(base / "templates"),
        static_folder=str(base / "static"),
    )
    app.config["TESTING"] = True

    from web_interface.blueprints import pages_v3 as pv

    mock_cm = MagicMock()
    mock_cm.load_config.return_value = REALISTIC_CONFIG
    mock_cm.get_raw_file_content.return_value = REALISTIC_CONFIG
    mock_cm.get_config_path.return_value = "config/config.json"
    mock_cm.get_secrets_path.return_value = "config/config_secrets.json"
    pv.pages_v3.config_manager = mock_cm
    pv.pages_v3.plugin_catalog = MagicMock()

    app.register_blueprint(pv.pages_v3, url_prefix="/v3")
    return app.test_client()


# Settings tabs that must expose searchable, tooltipped fields.
SETTINGS_TABS = ["general", "display", "durations", "schedule", "wifi"]


@pytest.mark.parametrize("tab", SETTINGS_TABS)
def test_settings_partial_has_tooltips_and_anchors(client, tab):
    resp = client.get(f"/v3/partials/{tab}")
    assert resp.status_code == 200, f"{tab} partial failed to render"
    body = resp.get_data(as_text=True)

    assert 'class="help-tip"' in body, f"{tab}: no tooltips rendered"
    assert 'id="setting-' in body, f"{tab}: no search anchors rendered"
    # Every settings field should be both anchored and tooltipped; tooltip count
    # should not exceed anchor count (each field has at most one help_tip).
    anchors = body.count('id="setting-')
    tips = body.count('class="help-tip"')
    assert tips >= 1 and anchors >= 1
    assert tips <= anchors, f"{tab}: more tooltips ({tips}) than anchors ({anchors})"


@pytest.mark.parametrize("tab", SETTINGS_TABS)
def test_settings_partial_has_per_tab_filter(client, tab):
    body = client.get(f"/v3/partials/{tab}").get_data(as_text=True)
    assert 'class="settings-filter' in body, f"{tab}: per-tab filter box missing"


def test_display_tooltip_carries_rich_text(client):
    # The brightness tooltip should include the authored guidance, not just a label.
    body = client.get("/v3/partials/display").get_data(as_text=True)
    assert 'id="setting-display-brightness"' in body
    assert "Recommended:" in body  # rich detail authored into a tooltip


def test_search_index_endpoint(client):
    """The server-built search index powers the global settings search."""
    resp = client.get("/v3/settings/search-index")
    assert resp.status_code == 200
    data = resp.get_json()
    assert isinstance(data, dict) and isinstance(data.get("fields"), list)
    fields = data["fields"]
    assert len(fields) >= 40, "expected the core settings fields to be indexed"

    by_id = {f["anchorId"]: f for f in fields}
    # Representative fields across tabs must be present with usable text.
    for anchor in ("setting-general-timezone", "setting-display-brightness",
                   "setting-wifi-password", "setting-durations-clock"):
        assert anchor in by_id, f"{anchor} missing from search index"
        entry = by_id[anchor]
        assert entry["label"], f"{anchor} has no label"
        assert entry["help"], f"{anchor} has no tooltip help"
        assert entry["tab"] and entry["tabLabel"]

    # Every entry must carry a non-empty label and a stable anchor id.
    assert all(f["label"] and f["anchorId"].startswith("setting-") for f in fields)
    # Section context is captured for grouped fields (e.g. Display hardware).
    assert by_id["setting-display-brightness"]["section"] == "Hardware Configuration"


def test_plugin_config_partial_has_filter_and_nested_anchors():
    """Plugin config tabs expose the per-tab filter and anchor nested fields.

    The client fixture has no installed plugins, so render the partial directly
    with a schema that includes a nested section (render_nested_section).
    """
    from jinja2 import Environment, FileSystemLoader, select_autoescape

    env = Environment(
        loader=FileSystemLoader(str(PROJECT_ROOT / "web_interface" / "templates")),
        autoescape=select_autoescape(["html"]),
    )
    plugin = {
        "id": "demo-plugin", "name": "Demo Plugin", "description": "A demo",
        "enabled": True, "author": "me", "version": "1.0.0",
    }
    schema = {
        "type": "object",
        "properties": {
            "title_text": {"type": "string", "title": "Title Text",
                           "description": "The heading."},
            "advanced": {
                "type": "object", "title": "Advanced Options",
                "description": "Nested options.",
                "properties": {
                    "scroll_speed": {"type": "integer", "title": "Scroll Speed",
                                     "description": "Pixels per second."},
                },
            },
        },
    }
    config = {"title_text": "Hi", "advanced": {"scroll_speed": 50}}
    html = env.get_template("v3/partials/plugin_config.html").render(
        plugin=plugin, schema=schema, config=config
    )

    assert 'class="settings-filter' in html, "plugin config: per-tab filter box missing"
    assert "nested-content" in html, "plugin config: nested section not rendered"
    assert 'id="setting-' in html, "plugin config: no search anchors rendered"
    assert 'class="help-tip"' in html, "plugin config: no tooltips rendered"


def test_in_docker_the_search_leaves_out_what_is_hidden(client, monkeypatch):
    from web_interface.blueprints import pages_v3
    monkeypatch.setitem(pages_v3._SEARCH_INDEX_CACHE, "fields", None)
    monkeypatch.setenv("LEDMATRIX_CONTAINER", "1")
    fields = client.get("/v3/settings/search-index").get_json()["fields"]
    pages_v3._SEARCH_INDEX_CACHE["fields"] = None
    found = {f["anchorId"] for f in fields}
    assert "setting-general-timezone" in found
    assert not found & {"setting-general-auto_update", "setting-general-web_display_autostart",
                        "setting-general-auto_update_channel"}
    assert not any(f["tab"] == "wifi" for f in fields)


def test_settings_of_unused_panels_are_not_found(client, monkeypatch):
    """The Display tab hides them while the picture only goes over the network."""
    from web_interface.blueprints import pages_v3

    def found():
        monkeypatch.setitem(pages_v3._SEARCH_INDEX_CACHE, "sig", None)
        return {f["anchorId"] for f in client.get("/v3/settings/search-index").get_json()["fields"]}
    with_panels = found()
    monkeypatch.setattr(pages_v3, "is_network", lambda _config: True)
    without = found()
    # As a receiver it does use its panels, whatever the picture settings say.
    monkeypatch.setattr(pages_v3.pages_v3.config_manager.load_config, "return_value", {
        **REALISTIC_CONFIG, "display": {**REALISTIC_CONFIG["display"], "receiver": {"enabled": True}}})
    assert "setting-display-hardware_mapping" in found()
    pages_v3._SEARCH_INDEX_CACHE["sig"] = None
    gone = with_panels - without
    assert "setting-display-hardware_mapping" in gone
    assert all(anchor.startswith("setting-display-") for anchor in gone)
    assert "setting-display-brightness" in without


def test_in_docker_the_picture_always_goes_to_a_network_display(client):
    body = client.get("/v3/partials/display").get_data(as_text=True)
    assert '<select id="display_role"' in body
    client.application.template_context_processors[None].append(
        lambda: {"in_container": True})
    body = client.get("/v3/partials/display").get_data(as_text=True)
    assert '<select id="display_role"' not in body
    assert 'name="display_role" value="network"' in body
    assert '<div id="network_output_settings" class="grid grid-cols-1 md:grid-cols-3 gap-4"\n                 >' in body


def test_the_display_tab_knows_its_board(client, monkeypatch):
    from src.frame_stream import devices

    def page(model):
        monkeypatch.setattr(devices, "board_model", lambda: model)
        response = client.get("/v3/partials/display")
        assert response.status_code == 200
        return response.get_data(as_text=True)
    body = page("Raspberry Pi 3 Model B Rev 1.2")
    assert 'data-model="Raspberry Pi 3 Model B" data-low="1" data-high="3"' in body
    assert "little for plugins" not in body
    assert "A Raspberry Pi Zero W has one processor core, which is little for plugins" in page("Raspberry Pi Zero W Rev 1.1")
    assert 'id="slowdown_hint"' not in page("")


def test_the_form_starts_with_the_role_that_runs(client, monkeypatch):
    """With both set, run.py shows the other device's picture; a save must keep that."""
    from web_interface.blueprints import pages_v3 as pv
    config = {**REALISTIC_CONFIG, "display": {
        **REALISTIC_CONFIG["display"], "output": {"type": "network", "address": "a"},
        "receiver": {"enabled": True, "server": "s"}}}
    monkeypatch.setattr(pv.pages_v3.config_manager.load_config, "return_value", config)
    body = client.get("/v3/partials/display").get_data(as_text=True)
    assert '<option value="receiver" selected>' in body
    assert '<option value="network" selected>' not in body


def test_the_form_lists_the_displays_as_it_reads_them(client, monkeypatch):
    from src.display_layout import save_form
    from web_interface.blueprints import pages_v3 as pv
    config = {**REALISTIC_CONFIG, "display": {**REALISTIC_CONFIG["display"], "output": {"type": "network"}}}
    save_form(config, [{"name": "'<b>\"", "address": "a", "width": 128, "height": 32},
                       {"address": "b", "width": 64, "height": 32}], "chain")
    monkeypatch.setattr(pv.pages_v3.config_manager.load_config, "return_value", config)
    body = client.get("/v3/partials/display").get_data(as_text=True)
    assert "'<b>" not in body
    shown = body.split('name="network_displays" value="')[1].split('"')[0]
    assert [d["id"] for d in json.loads(html.unescape(shown))] == list(config["displays"])
    assert json.loads(html.unescape(shown))[0]["name"] == "'<b>\""
    assert '<option value="chain" selected>' in body
