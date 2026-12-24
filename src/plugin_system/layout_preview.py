"""Render a plugin for the visual layout editor, and find its elements.

The layout editor (web_interface/blueprints/composer.py, /composer/layout)
lets a user click and drag the text and logos of an *installed* plugin. Every
change it makes is an ordinary ``customization.*`` config value -- the same
keys the style-editor widget writes (see docs/PLUGIN_ELEMENT_STYLING.md) -- so
the plugin's code is never touched and updates keep working.

To draw selection boxes the editor needs to know where each element is on the
panel, and no plugin reports that. It is measured instead, by rendering the
same screen a few extra times with one element changed and diffing:

* a style element with a colour is drawn once in a probe colour -- the pixels
  that change are that element;
* a layout element with offsets is pushed off the panel -- the pixels that
  change are where it was.

That works for any plugin that honours its own customization block, with no
per-plugin code. A plugin that declares no elements at all gets the ones
src/plugin_system/auto_elements.py finds in what it draws, probed by hiding
each in turn. An element the probe cannot see (not on this screen, or the
plugin ignores the setting) comes back with no box and is listed separately.

Rendering runs plugin code, so the web UI calls this in a subprocess
(``python -m src.plugin_system.layout_preview`` with a JSON request on stdin):
a plugin that hangs, leaks or crashes cannot take the web server with it, and
the frozen clock the fixtures need never touches the web process.

Fixtures come from the plugin's own ``test/harness.json`` (the deterministic
config, seeded cache and frozen time its golden images use), so a scoreboard
shows a game even in the off-season. Without one, the plugin renders live.
"""

from __future__ import annotations

import base64
import contextlib
import copy
import io
import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# Style fields the editor can change on an element, and layout fields.
STYLE_FIELDS = ('font', 'font_size', 'text_color', 'visible', 'align')
LAYOUT_FIELDS = ('x_offset', 'y_offset', 'scale')

MAX_DIMENSION = 512
# Probe renders are cheap individually but a scoreboard has ~14 elements.
MAX_PROBES = 40


def _props(block: Any) -> Dict[str, Any]:
    if isinstance(block, dict) and isinstance(block.get('properties'), dict):
        return block['properties']
    return {}


def describe_elements(schema: Dict[str, Any]) -> Dict[str, Any]:
    """The editable elements a plugin's config schema declares.

    Returns ``{"style": {key: {field: prop}}, "layout": {key: {field: prop}},
    "modes": [...]}`` from the *expanded* customization block, so
    ``x-style-elements`` declarations and adopted hand-written blocks both
    count. Only blocks that ``element_style`` itself treats as style elements
    are offered, which keeps out look-alikes such as a goal card's settings.
    """
    from src import element_style as es

    expanded = es.expand_style_elements(schema or {})
    custom = _props(expanded).get('customization') or {}
    style: Dict[str, Dict[str, Any]] = {}
    for key, block in _props(custom).items():
        if key in ('layout', 'modes') or not es._looks_like_style_block(block):
            continue
        fields = {f: p for f, p in _props(block).items() if f in STYLE_FIELDS}
        if fields:
            style[key] = fields

    layout: Dict[str, Dict[str, Any]] = {}
    for key, block in _props(_props(custom).get('layout')).items():
        fields = {f: p for f, p in _props(block).items()
                  if f.endswith('_offset') or f == 'scale'}
        if fields:
            layout[key] = fields

    modes = custom.get('x-style-modes') or []
    return {
        'style': style,
        'layout': layout,
        'modes': [m for m in modes if isinstance(m, str)],
    }


def style_mode_for(display_mode: str, style_modes: List[str]) -> Optional[str]:
    """Which ``customization.modes`` entry a display mode reads, if any.

    Scoreboards name their screens ``nhl_live``, ``nfl_recent`` ...; the style
    modes are ``live`` / ``recent`` / ``upcoming``. Longest match wins so a
    mode named ``live_recent`` cannot be claimed by ``live``.
    """
    best = None
    for m in style_modes:
        if display_mode == m or display_mode.endswith('_' + m):
            if best is None or len(m) > len(best):
                best = m
    return best


# ---------------------------------------------------------------------------
# Probes
# ---------------------------------------------------------------------------

def _set_path(cfg: Dict[str, Any], path: List[str], value: Any) -> None:
    node = cfg
    for part in path[:-1]:
        nxt = node.get(part)
        if not isinstance(nxt, dict):
            nxt = {}
            node[part] = nxt
        node = nxt
    node[path[-1]] = value


def _pick_probe_color(image) -> Tuple[int, int, int]:
    """A colour the base frame does not use, so every changed pixel is ours."""
    used = set(image.convert('RGB').getdata())
    for c in ((255, 0, 255), (0, 255, 255), (255, 255, 0), (1, 254, 129),
              (254, 1, 130), (129, 1, 254)):
        if c not in used:
            return c
    return (255, 0, 255)


def build_probes(elements: Dict[str, Any], width: int, height: int,
                 style_mode: Optional[str], probe_color: Tuple[int, int, int]
                 ) -> List[Tuple[str, str, List[Tuple[List[str], Any]]]]:
    """``(kind, key, [(config path, value), ...])`` for every element.

    A probe sets the value in the base block *and* in the active mode's
    override, so a user override on that mode cannot hide the probe.
    """
    def both(sub: List[str], value: Any) -> List[Tuple[List[str], Any]]:
        sets = [(['customization'] + sub, value)]
        if style_mode:
            sets.append((['customization', 'modes', style_mode] + sub, value))
        return sets

    probes = []
    for key, fields in elements['style'].items():
        if 'text_color' in fields:
            probes.append(('style', key, both([key, 'text_color'], list(probe_color))))
        elif 'visible' in fields:
            probes.append(('style', key, both([key, 'visible'], False)))
        elif 'font_size' in fields:
            smallest = fields['font_size'].get('minimum')
            size = smallest if isinstance(smallest, int) and smallest > 0 else 4
            probes.append(('style', key, both([key, 'font_size'], size)))
    for key, fields in elements['layout'].items():
        # Off the bottom (or the right, for an x-only element) by a whole
        # panel, so the element leaves no part of itself behind.
        y_fields = [f for f in fields if f.endswith('_offset') and f.startswith('y')]
        x_fields = [f for f in fields if f.endswith('_offset') and not f.startswith('y')]
        sets: List[Tuple[List[str], Any]] = []
        if y_fields:
            for f in y_fields:
                sets += both(['layout', key, f], height * 2)
        elif x_fields:
            for f in x_fields:
                sets += both(['layout', key, f], width * 2)
        if sets:
            probes.append(('layout', key, sets))
    for key in elements.get('auto') or {}:
        probes.append(('auto', key, [(['customization', 'auto', key, 'visible'], False)]))
    return probes[:MAX_PROBES]


def diff_mask(a, b):
    """1-bit mask of the pixels that differ between two frames."""
    from PIL import ImageChops
    return ImageChops.difference(a.convert('RGB'), b.convert('RGB')).convert('L').point(
        lambda v: 255 if v else 0).convert('1')


def diff_bbox(a, b) -> Optional[List[int]]:
    """Bounding box ``[x0, y0, x1, y1]`` (exclusive) of pixels that differ."""
    box = diff_mask(a, b).getbbox()
    return list(box) if box else None


def _count(mask) -> int:
    return mask.histogram()[-1] if mask is not None else 0


def link_styles(style_masks: Dict[str, Any], layout_masks: Dict[str, Any],
                threshold: float = 0.3) -> Dict[str, List[str]]:
    """Which layout elements each text style actually draws.

    By pixels, not boxes: one style can colour the status line *and* the date
    at opposite edges, and its bounding box then covers the score between
    them although it draws none of it.
    """
    from PIL import ImageChops
    links: Dict[str, List[str]] = {}
    for sk, smask in style_masks.items():
        hits = []
        for lk, lmask in layout_masks.items():
            n = _count(lmask)
            if smask is None or not n:
                continue
            if _count(ImageChops.logical_and(smask, lmask)) / n >= threshold:
                hits.append(lk)
        links[sk] = hits
    return links


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

def _deep_merge(base: Dict[str, Any], over: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _png_b64(image) -> str:
    buf = io.BytesIO()
    image.convert('RGB').save(buf, format='PNG')
    return base64.b64encode(buf.getvalue()).decode('ascii')


#: The extra screen for what a plugin puts in the scrolling (Vegas) ticker.
#: Often drawn by other code than its normal screens, so an edit made on one
#: of those may not show there.
TICKER_MODE = 'vegas_ticker'
#: A ticker strip can be thousands of pixels long; its items repeat one
#: design, so the editor gets the start of it.
TICKER_WIDTH = 512
TICKER_GAP = 8


def has_ticker_content(plugin: Any) -> bool:
    """Whether a plugin gives the ticker something other than its screens."""
    from src.plugin_system.base_plugin import BasePlugin
    native = getattr(type(plugin), 'get_vegas_content', None)
    return (native is not None and native is not BasePlugin.get_vegas_content
            or getattr(plugin, 'scroll_helper', None) is not None)


def run_in(strip: Any, panel_width: int) -> int:
    """How much of a scrolling strip's blank start to skip.

    A strip either opens with a panel's width of blank or it does not. Going by
    where the first pixel is instead would follow the leftmost element, so
    moving that element would look like moving everything else.
    """
    ink = strip.convert('RGB').getbbox()
    if not ink or ink[0] <= panel_width // 2:
        return 0
    return max(0, panel_width - TICKER_GAP)


class _Renderer:
    """Renders one plugin screen with config overlays, sharing one cache."""

    def __init__(self, plugin_id: str, plugin_dir: Path, width: int, height: int,
                 user_config: Dict[str, Any], use_fixtures: bool):
        from src.plugin_system.testing import MockCacheManager
        from src.plugin_system.testing.loading import (
            build_full_config, load_harness_spec, load_manifest)

        self.plugin_id = plugin_id
        self.plugin_dir = plugin_dir
        self.width, self.height = width, height
        self.manifest = load_manifest(plugin_dir)
        spec = load_harness_spec(plugin_dir) if use_fixtures else {}
        self.has_fixtures = bool(spec)
        # Schema defaults, then the fixture config (so a scoreboard has games),
        # then what the user has saved -- minus enabled/league switches that
        # would empty the fixture -- so their current look is the start point.
        self.config = build_full_config(plugin_dir, spec, {})
        saved_custom = (user_config or {}).get('customization')
        if isinstance(saved_custom, dict):
            self.config = _deep_merge(self.config, {'customization': saved_custom})
        # A plugin with no movable elements of its own: find them in what it draws.
        self.auto = False
        self.drawn: Dict[str, Dict[str, Any]] = {}
        self.freeze_time = spec.get('freeze_time')
        self.run_update = not spec.get('skip_update', False)
        self._ticker_window: Optional[Tuple[int, int]] = None
        self._scroll_left: Dict[str, int] = {}
        self.cache = MockCacheManager()
        for k, v in (spec.get('mock_data_contents') or {}).items():
            self.cache.set(k, v)

    def modes(self) -> List[str]:
        from src.plugin_system.testing.harness import _instantiate, list_modes
        from src.plugin_system.testing.visual_display_manager import VisualTestDisplayManager
        dm = VisualTestDisplayManager(width=self.width, height=self.height)
        inst = _instantiate(self.plugin_id, self.manifest, self.plugin_dir,
                            self.config, {}, dm, self.cache)
        modes = list(list_modes(inst, self.manifest, self.plugin_id))
        if has_ticker_content(inst):
            modes.append(TICKER_MODE)
        return modes

    def _ticker(self, inst: Any, dm: Any):
        """The start of the strip the scrolling ticker would show."""
        from PIL import Image
        from src.vegas_mode.config import VegasModeConfig
        from src.vegas_mode.plugin_adapter import PluginAdapter

        # Untrimmed: trimming follows the ink, so hiding one element would
        # shift all the others and they could not be told apart.
        adapter = PluginAdapter(dm, VegasModeConfig(auto_trim=False))
        images = adapter.get_content(inst, self.plugin_id) or []
        strip = Image.new('RGB', (max(1, sum(i.width + TICKER_GAP for i in images)), self.height))
        x = 0
        for im in images:
            strip.paste(im.convert('RGB'), (x, 0))
            x += im.width + TICKER_GAP
        if self._ticker_window is None:
            # Decided once, so that every render of this request shows the
            # same stretch.
            left = run_in(strip, self.width)
            right = strip.width if strip.getbbox() else self.width
            self._ticker_window = (left, min(max(self.width, TICKER_WIDTH), right - left))
        left, width = self._ticker_window
        return strip.crop((left, 0, left + width, self.height))

    @contextlib.contextmanager
    def _scroll_held(self, mode: str):
        """Hold scrolling screens where their content starts.

        A scroll opens with its content still off the panel, so its first
        frames are blank or a sliver, and later ones depend on the clock. The
        start is decided once per screen, so every render of this request
        shows the same stretch and only an edit can make them differ.
        """
        from src.common.scroll_helper import ScrollHelper

        def held(helper):
            strip = helper.cached_image
            if strip is None:
                return None
            if mode not in self._scroll_left:
                self._scroll_left[mode] = run_in(strip, helper.display_width)
            left = self._scroll_left[mode]
            return strip.convert('RGB').crop(
                (left, 0, left + helper.display_width, helper.display_height))

        real = ScrollHelper.get_visible_portion
        ScrollHelper.get_visible_portion = held
        try:
            yield
        finally:
            ScrollHelper.get_visible_portion = real

    def render(self, mode: str, overlay: Dict[str, Any]):
        with self._scroll_held(mode):
            return self._render_elements(mode, overlay)

    def _render_elements(self, mode: str, overlay: Dict[str, Any]):
        if not self.auto:
            return self._render(mode, overlay)
        from src.plugin_system import auto_elements
        custom = _deep_merge(self.config, overlay).get('customization') or {}
        with auto_elements.capture(self.plugin_dir,
                                   auto_elements.clean(custom.get('auto'))) as cap:
            image = self._render(mode, overlay)
        self.drawn = cap.elements
        return image

    def _render(self, mode: str, overlay: Dict[str, Any]):
        from src.plugin_system.testing.harness import (
            _TOLERATED_UPDATE_ERRORS, _has_content, _instantiate, _render_mode,
            _render_mode_again)
        from src.plugin_system.testing.visual_display_manager import VisualTestDisplayManager

        dm = VisualTestDisplayManager(width=self.width, height=self.height)
        cfg = _deep_merge(self.config, overlay)
        inst = _instantiate(self.plugin_id, self.manifest, self.plugin_dir,
                            cfg, {}, dm, self.cache)
        if self.run_update:
            try:
                inst.update()
            except _TOLERATED_UPDATE_ERRORS:
                pass
        if mode == TICKER_MODE:
            image = self._ticker(inst, dm)
        else:
            _render_mode(inst, mode)
            image = dm.get_image().copy()
            # A scroll or transition can start blank; give it a few frames.
            tries = 0
            while not _has_content(image) and tries < 8:
                _render_mode_again(inst, mode)
                image = dm.get_image().copy()
                tries += 1
        cleanup = getattr(inst, 'cleanup', None)
        if callable(cleanup):
            try:
                cleanup()
            except Exception as e:  # noqa: BLE001 - best effort; the frame is already captured
                logger.debug('cleanup() of %s raised %s', self.plugin_id, e)
        return image


def _freeze(freeze_time: Optional[str]):
    if not freeze_time:
        return contextlib.nullcontext()
    try:
        from freezegun import freeze_time as ft
    except ImportError:
        return contextlib.nullcontext()
    return ft(freeze_time)


def _locate(r: '_Renderer', elements: Dict[str, Any],
            request: Dict[str, Any]) -> Dict[str, Any]:
    """Which screens each element shows up on.

    ``locate`` is ``"all"`` or a list of ``[kind, key]``. An element found on
    no screen is one the plugin ignores (or never draws with the sample
    data): the editor says so instead of "not on this screen", and
    scripts/check_layout_settings.py reports it across every plugin.
    """
    wanted = request['locate']
    if wanted != 'all':
        wanted = {(str(k), str(e)) for k, e in wanted if k in ('style', 'layout', 'auto')}
    found: Dict[str, Dict[str, List[str]]] = {
        kind: {key: [] for key in elements[kind]
               if wanted == 'all' or (kind, key) in wanted}
        for kind in ('style', 'layout')}
    if r.auto:
        found['auto'] = {}
    overlay = {'customization': request.get('customization') or {}}
    errors: Dict[str, str] = {}
    with _freeze(r.freeze_time):
        modes = r.modes()
        for mode in modes:
            try:
                base = r.render(mode, overlay)
            except Exception as e:  # noqa: BLE001 - reported per mode
                errors[mode] = f'{type(e).__name__}: {e}'
                continue
            for key in r.drawn:  # auto elements: drawn here is on this screen
                if wanted == 'all' or ('auto', key) in wanted:
                    found['auto'].setdefault(key, []).append(mode)
            color = _pick_probe_color(base)
            style_mode = style_mode_for(mode, elements['modes'])
            for kind, key, sets in build_probes(elements, r.width, r.height, style_mode, color):
                if key not in found[kind]:
                    continue
                probe_overlay = copy.deepcopy(overlay)
                for path, value in sets:
                    _set_path(probe_overlay, path, value)
                try:
                    if diff_bbox(base, r.render(mode, probe_overlay)):
                        found[kind][key].append(mode)
                except Exception:  # noqa: BLE001 - one bad probe is not fatal
                    logger.debug('locate probe %s/%s on %s failed', kind, key, mode)
    return {'status': 'success', 'plugin_id': r.plugin_id, 'modes': modes,
            'found': found, 'errors': errors, 'has_fixtures': r.has_fixtures}


def run(request: Dict[str, Any]) -> Dict[str, Any]:
    """Handle one editor request. See the module docstring for the protocol.

    Request keys: ``plugin_id``, ``plugin_dir``, ``width``, ``height``,
    ``mode`` (optional; first mode if omitted), ``user_config`` (the plugin's
    saved config), ``customization`` (the editor's unsaved changes, merged
    over it), ``probe`` (bool: also locate elements), ``fixtures`` (bool,
    default true).
    """
    from PIL import ImageChops

    started = time.monotonic()
    plugin_id = str(request['plugin_id'])
    plugin_dir = Path(request['plugin_dir'])
    width = max(1, min(MAX_DIMENSION, int(request.get('width') or 128)))
    height = max(1, min(MAX_DIMENSION, int(request.get('height') or 32)))

    schema_path = plugin_dir / 'config_schema.json'
    schema = json.loads(schema_path.read_text(encoding='utf-8')) if schema_path.exists() else {}
    elements = describe_elements(schema)

    r = _Renderer(plugin_id, plugin_dir, width, height,
                  request.get('user_config') or {}, request.get('fixtures', True))
    r.auto = not elements['layout']
    if request.get('locate'):
        return _locate(r, elements, request)
    with _freeze(r.freeze_time):
        modes = r.modes()
        mode = request.get('mode') or (modes[0] if modes else plugin_id)
        style_mode = style_mode_for(mode, elements['modes'])
        overlay = {'customization': request.get('customization') or {}}
        base = r.render(mode, overlay)

        if r.auto:
            from src.plugin_system import auto_elements
            elements['auto'] = auto_elements.describe(r.drawn)
        boxes: Dict[str, Dict[str, Optional[List[int]]]] = {'style': {}, 'layout': {}}
        masks: Dict[str, Dict[str, Any]] = {'style': {}, 'layout': {}}
        if r.auto:
            boxes['auto'], masks['auto'] = {}, {}
        if request.get('probe'):
            # Pixels that change by themselves (a second hand, an animation)
            # must not be credited to whichever element is being probed.
            noise = diff_mask(base, r.render(mode, overlay)) if r.auto else None
            if noise is not None and not noise.getbbox():
                noise = None
            color = _pick_probe_color(base)
            for kind, key, sets in build_probes(elements, width, height, style_mode, color):
                probe_overlay = copy.deepcopy(overlay)
                for path, value in sets:
                    _set_path(probe_overlay, path, value)
                try:
                    mask = diff_mask(base, r.render(mode, probe_overlay))
                    if noise is not None:
                        mask = ImageChops.logical_and(mask, ImageChops.invert(noise))
                except Exception:  # noqa: BLE001 - one bad probe is not fatal
                    mask = None
                box = mask.getbbox() if mask is not None else None
                boxes[kind][key] = list(box) if box else None
                masks[kind][key] = mask if box else None

    return {
        'status': 'success',
        'plugin_id': plugin_id,
        'width': base.width,  # the ticker's strip is not panel-sized
        'height': base.height,
        'modes': modes,
        'mode': mode,
        'style_mode': style_mode,
        'style_modes': elements['modes'],
        'has_fixtures': r.has_fixtures,
        'image': _png_b64(base),
        'elements': elements,
        'auto': r.auto,
        'boxes': boxes,
        # Detected elements go by 'auto:<key>', as in layout-editor.js.
        'links': link_styles(masks['style'], {
            **masks['layout'],
            **{f'auto:{k}': m for k, m in masks.get('auto', {}).items()}}) if request.get('probe') else {},
        # What the user has saved, so the editor can show current values.
        'saved_customization': (request.get('user_config') or {}).get('customization') or {},
        'elapsed_ms': int((time.monotonic() - started) * 1000),
    }


def main() -> int:
    os.environ.setdefault('EMULATOR', 'true')
    # Plugin and core logging go to stderr; stdout carries only the result.
    real_stdout = sys.stdout
    sys.stdout = sys.stderr
    try:
        request = json.load(sys.stdin)
        result = run(request)
    except Exception as e:  # noqa: BLE001 - reported to the caller, not raised
        result = {'status': 'error', 'message': f'{type(e).__name__}: {e}'}
    sys.stdout = real_stdout
    json.dump(result, sys.stdout)
    sys.stdout.flush()
    return 0


if __name__ == '__main__':
    sys.exit(main())
