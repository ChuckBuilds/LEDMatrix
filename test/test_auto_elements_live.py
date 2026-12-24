"""Automatic elements where they are used: the plugin manager, config saves and layouts."""

import json
import threading

import pytest
from PIL import Image, ImageDraw

from src.plugin_system import auto_elements as ae
from src.plugin_system import layouts as L
from src.plugin_system.plugin_manager import PluginManager
from src.plugin_system.schema_manager import with_core_plugin_properties
from src.plugin_system.testing import MockCacheManager
from src.plugin_system.testing.visual_display_manager import VisualTestDisplayManager

PLUGIN = '''
import threading
from src.plugin_system.base_plugin import BasePlugin

class Demo(BasePlugin):
    def update(self):
        pass

    def display(self, force_clear=False):
        self.display_manager.clear()
        title = "HI"
        self.display_manager.draw_text(title, x=2, y=2, color=(255, 255, 255))
        self.display_manager.update_display()
'''
_loaded = []
BARE = {'style': {}, 'layout': {}, 'modes': []}


class _Config:
    def __init__(self, section):
        self.section = section

    def load_config(self):
        return {'demo-auto': self.section}

    def get_config(self):
        return self.load_config()


@pytest.fixture(autouse=True)
def _clean_hook():
    yield
    # Each test's plugin has the same id at a new path; the loader would reuse
    # the previous one's module.
    while _loaded:
        _loaded.pop().unload_plugin('demo-auto')
    for cap in list(ae._captures):
        ae._remove(cap)
    ae._live.clear()
    assert not ae._originals


def _manager(tmp_path, auto, schema=None):
    d = tmp_path / 'plugins' / 'demo-auto'
    d.mkdir(parents=True)
    (d / 'manifest.json').write_text(json.dumps({
        'id': 'demo-auto', 'name': 'Demo', 'version': '1.0.0', 'entry_point': 'manager.py',
        'class_name': 'Demo', 'display_modes': ['demo-auto']}))
    (d / 'manager.py').write_text(PLUGIN)
    (d / 'config_schema.json').write_text(json.dumps(
        schema or {'type': 'object', 'properties': {'enabled': {'type': 'boolean'}},
                   'additionalProperties': False}))
    section = {'enabled': True}
    if auto is not None:
        section['customization'] = {'auto': auto}
    dm = VisualTestDisplayManager(width=64, height=32)
    pm = PluginManager(plugins_dir=str(d.parent), config_manager=_Config(section),
                       display_manager=dm, cache_manager=MockCacheManager())
    pm.discover_plugins()
    assert pm.load_plugin('demo-auto')
    _loaded.append(pm)
    return pm, dm


def _frame(pm, dm):
    pm.plugins['demo-auto'].display(force_clear=True)
    return dm.get_image().convert('RGB').copy()


def test_nothing_is_patched_when_no_plugin_has_edits(tmp_path):
    real = ImageDraw.ImageDraw.text
    _manager(tmp_path, None)
    assert ImageDraw.ImageDraw.text is real


def test_saved_edits_apply_on_load_and_change_live(tmp_path):
    pm, dm = _manager(tmp_path, {'display.title': {'y_offset': 10}})
    x0, y0, _, _ = _frame(pm, dm).getbbox()
    pm.apply_auto_elements('demo-auto', {'customization': {'auto': {'display.title': {'y_offset': 4}}}})
    assert _frame(pm, dm).getbbox()[:2] == (x0, y0 - 6)
    pm.apply_auto_elements('demo-auto', {'customization': {'auto': {'display.title': {'visible': False}}}})
    assert _frame(pm, dm).getbbox() is None
    # Every edit gone: back to the plugin's own look, and Pillow to itself.
    pm.apply_auto_elements('demo-auto', {'customization': {'auto': {'display.title': {'y_offset': 0}}}})
    assert _frame(pm, dm).getbbox()[:2] == (x0, y0 - 10)
    assert not ae._originals


def test_edits_apply_on_threads_the_plugin_starts(tmp_path):
    pm, dm = _manager(tmp_path, {'display.title': {'visible': False}})
    t = threading.Thread(target=lambda: pm.plugins['demo-auto'].display())
    t.start()
    t.join()
    assert dm.get_image().convert('RGB').getbbox() is None


def test_other_code_is_not_affected(tmp_path):
    _manager(tmp_path, {'*': {'visible': False}, 'display.title': {'visible': False}})
    image = Image.new('RGB', (64, 32))
    ImageDraw.Draw(image).text((2, 2), 'HI', fill=(255, 255, 255))
    assert image.getbbox()


def test_a_plugin_with_its_own_layout_ignores_auto_edits(tmp_path):
    schema = {'type': 'object', 'properties': {'customization': {
        'type': 'object', 'x-style-elements': {'title': {
            'title': 'Title', 'color': {'default': [255, 255, 255]}}},
        'properties': {'layout': {'type': 'object', 'properties': {'title': {
            'type': 'object', 'properties': {'x_offset': {'type': 'integer', 'default': 0}}}}}}}}}
    assert ae.declares_layout(schema)
    _manager(tmp_path, {'display.title': {'visible': False}}, schema)
    assert not ae._originals


def test_a_plugin_with_only_text_styles_can_still_be_moved(tmp_path):
    schema = {'type': 'object', 'properties': {'customization': {
        'type': 'object', 'x-style-elements': {'title': {
            'title': 'Title', 'color': {'default': [255, 255, 255]}}}}}}
    assert not ae.declares_layout(schema)
    pm, dm = _manager(tmp_path, {'display.title': {'visible': False}}, schema)
    assert _frame(pm, dm).getbbox() is None


def test_a_broken_lookup_draws_the_original(tmp_path, monkeypatch):
    pm, dm = _manager(tmp_path, {'display.title': {'visible': False}})
    monkeypatch.setattr(ae.Capture, 'key_for', lambda *a: 1 / 0)
    assert _frame(pm, dm).getbbox()


@pytest.mark.parametrize('bad', [
    None, [], {'nodot': {'y_offset': 1}}, {'a.b': 3}, {'a.b': {'y_offset': 'x'}},
    {'a.b': {'y_offset': True}}, {'a.b': {'y_offset': 9999}}, {'a.b': {'y_offset': float('nan')}},
    {'a.b': {'text_color': [1, 2]}}, {'a.b': {'text_color': [1, 2, 999]}}, {'../x.y': {'x_offset': 1}}])
def test_unusable_values_are_ignored(bad):
    assert ae.clean(bad) == {}


def test_a_strict_schema_accepts_auto_edits():
    import jsonschema
    schema = {'type': 'object', 'additionalProperties': False, 'properties': {
        'customization': {'type': 'object', 'additionalProperties': False, 'properties': {}}}}
    config = {'customization': {'auto': {'display.title': {'y_offset': 1, 'text_color': None}}}}
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(config, schema)
    jsonschema.validate(config, with_core_plugin_properties(schema))


def test_layouts_carry_scale_and_reset_auto_edits():
    stored = {'auto': {'display.title': {'x_offset': 4, 'text_color': [1, 2, 3]}, 'bad key': {'x_offset': 1}}}
    kept, _ = L.sanitize(stored, BARE)
    assert kept == {'auto': {'display.title': {'x_offset': 4, 'text_color': [1, 2, 3]}}}
    scaled, _ = L.scale(kept, BARE, [64, 32], [128, 32])
    assert scaled['auto']['display.title']['x_offset'] == 8
    # The default layout undoes them: values a merge can write, not absences.
    assert L.changes_from(stored, {}, BARE) == {
        'auto': {'display.title': {'x_offset': 0, 'text_color': None}}}
    assert L.changes_from(stored, kept, BARE) == {}


def test_declared_elements_leave_no_room_for_auto_in_a_layout():
    style = {'title': {'visible': {'type': 'boolean', 'default': True}}}
    auto = {'auto': {'a.b': {'x_offset': 1}}}
    layout = {'title': {'x_offset': {'type': 'integer', 'default': 0}}}
    assert L.sanitize(auto, {'style': style, 'layout': layout, 'modes': []})[0] == {}
    assert L.sanitize(auto, {'style': style, 'layout': {}, 'modes': []})[0] == auto
