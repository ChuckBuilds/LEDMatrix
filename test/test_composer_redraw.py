"""A generated plugin must not draw a new value over the old one.

It only cleared when the display asked for it (once, as the plugin came up),
so a clock's 12:01 was drawn on top of its 12:00.
"""
import json

import pytest

from src.plugin_system.testing import MockCacheManager
from src.plugin_system.testing.harness import _instantiate
from src.plugin_system.testing.visual_display_manager import VisualTestDisplayManager
from web_interface.blueprints import composer as C


@pytest.mark.parametrize('background', [None, {'r': 0, 'g': 0, 'b': 40}])
def test_a_changed_value_replaces_the_old_one(tmp_path, background):
    files = C._generate_plugin_files({
        'metadata': {'id': 'redraw-test', 'name': 'Redraw Test', 'author': 'me', 'bgColor': background},
        'elements': [{'id': 1, 'type': 'dynamic_text', 'x': 2, 'y': 2, 'font': 'press_start',
                      'binding': {'source': 'config', 'key': 'score'}}],
        'dataModel': {'configVars': [{'key': 'score', 'type': 'string', 'default': '24'}]},
    })
    for name, content in files.items():
        (tmp_path / name).write_text(content)
    manifest = json.loads(files['manifest.json'])

    def plugin_on(display):
        return _instantiate('redraw-test', manifest, tmp_path, {'enabled': True}, {}, display, MockCacheManager())

    used, fresh = (VisualTestDisplayManager(width=64, height=32) for _ in range(2))
    plugin = plugin_on(used)
    plugin.display(force_clear=True)
    plugin.score = '17'
    plugin.display()
    other = plugin_on(fresh)
    other.score = '17'
    other.display(force_clear=True)
    assert used.get_image().tobytes() == fresh.get_image().tobytes()
