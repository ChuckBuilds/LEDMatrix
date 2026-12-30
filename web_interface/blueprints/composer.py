"""
Plugin Composer blueprint — drag-and-drop plugin builder for LEDMatrix.

Routes:
  GET  /composer/            — Composer page
  POST /composer/api/generate — Generate and return plugin ZIP
  POST /composer/api/install  — Write plugin directly to plugins_dir
  GET  /composer/api/fonts/<name> — Serve TTF font files for canvas rendering
  GET  /composer/api/validate-id/<id> — Check if a plugin ID is already taken

Layout editor (restyle and move the elements of an installed plugin):
  GET  /composer/layout/[<id>]              — Layout editor page
  GET  /composer/api/layout/plugins         — Installed plugins it can edit
  POST /composer/api/layout/<id>/render     — Render a screen, optionally
                                              locating its elements

Live data (what a design can connect to; src/common/plugin_data.py):
  GET  /composer/api/data/catalog           — Source types, settings, values
  GET  /composer/api/data/teams/<league>    — Teams to choose from
  POST /composer/api/data/test              — Fetch a source once
  POST /composer/api/shared                 — Inspect or install an exported plugin
  GET/POST /composer/api/drafts             — Drafts saved on the device
Saving goes through the regular POST /api/v3/plugins/config.
"""
import ast
import io
import json
import math
import keyword
import logging
import os
import re
import shutil
import subprocess  # nosec B404 - fixed argv, no shell
import sys
import threading
from typing import Optional, Tuple
import zipfile
from datetime import datetime
from pathlib import Path

import jinja2
import jsonschema
from flask import Blueprint, jsonify, render_template, request, send_file
from werkzeug.utils import secure_filename

from src.common import plugin_data, plugin_pictures
from src.exceptions import ConfigError
from src.plugin_system import composer_designs as designs
from src.plugin_system.plugin_dirs import is_ignored_dir_name

logger = logging.getLogger(__name__)

composer_bp = Blueprint('composer', __name__)

# Module-level attributes injected by app.py at registration time
composer_bp.config_manager = None
composer_bp.plugin_catalog = None
composer_bp.plugins_dir = None
composer_bp.plugin_store_manager = None
composer_bp.project_root = None
composer_bp.cache_manager = None

# Fonts safe to serve to the browser for canvas rendering
_ALLOWED_FONTS = frozenset({'PressStart2P-Regular.ttf', '4x6-font.ttf', '5by7.regular.ttf'})

# Map composer font keys → DisplayManager attribute names
_FONT_ATTR_MAP = {
    'press_start': 'regular_font',
    'four_by_six': 'extra_small_font',
    'five_by_seven': 'bdf_5x7_font',
}

# Font sizes in LED pixels (used to compute second-line Y offsets)
_FONT_SIZE_MAP = {
    'press_start': 8,
    'four_by_six': 6,
    'five_by_seven': 7,
}

_PLUGIN_ID_RE = re.compile(r'\A[a-z][a-z0-9-]{0,62}\Z')
# Ids of plugins that already exist are the store's to choose: 7-segment-clock.
_INSTALLED_ID_RE = re.compile(r'\A[a-z0-9][a-z0-9-]{0,62}\Z')
#: \Z, not $. Python's $ also matches just before a trailing newline,
#: so '$' would accept "myplugin\\n" and create a directory whose name
#: ends in one. Not traversal, but not a name anything should have to
#: handle either.
_PYTHON_IDENT_RE = re.compile(r'^[a-zA-Z_][a-zA-Z0-9_]*$')

# ── Jinja2 environment (separate from Flask's; autoescape=False for code gen) ──

_jinja_env: jinja2.Environment | None = None


def _get_jinja_env() -> jinja2.Environment:
    global _jinja_env
    if _jinja_env is None:
        template_dir = Path(__file__).parent.parent / 'templates' / 'v3' / 'composer'
        _jinja_env = jinja2.Environment(  # nosec B701 - see below  # nosemgrep
            loader=jinja2.FileSystemLoader(str(template_dir)),
            # These templates emit Python source, not HTML. Autoescaping would
            # turn a quote in a plugin name into &#34; inside generated code
            # and break it, so it stays off deliberately -- and the safety has
            # to come from the values instead. It does: every numeric value is
            # coerced by _safe_int/_rgb_expr, and text that could terminate a
            # string literal is rejected by _reject_source_breaking. Both are
            # covered by test/test_composer_code_injection.py, which is where
            # to look before relaxing any of it.
            autoescape=False,  # nosemgrep - deliberate; these templates
            # emit Python, not HTML, and the safety comes from the values
            # (_safe_int / _rgb_expr / _reject_source_breaking) instead.
            trim_blocks=True,
            lstrip_blocks=True,
        )
        _jinja_env.filters['as_rgb'] = _as_rgb_filter
        _jinja_env.filters['as_fill'] = _as_fill_filter
    return _jinja_env


def _as_rgb_filter(val) -> str:
    """[r, g, b] → '(r, g, b)'"""
    if val is None:
        return 'None'
    # nosemgrep: not a Flask route -- a Jinja filter emitting a Python
    # tuple literal, with every channel coerced and clamped by _safe_int().
    return (f'({_safe_int(val[0], 0, 0, 255)}, '  # nosemgrep
            f'{_safe_int(val[1], 0, 0, 255)}, '
            f'{_safe_int(val[2], 0, 0, 255)})')


def _as_fill_filter(val) -> str:
    """[r, g, b] or None → '(r, g, b)' or 'None'"""
    if val is None:
        return 'None'
    return _as_rgb_filter(val)


# ── Helper functions ──────────────────────────────────────────────────────────

def _to_class_name(name: str) -> str:
    """'My Clock' → 'MyClockPlugin' (avoids double-suffix if name already ends with Plugin)"""
    words = re.sub(r'[^a-zA-Z0-9]', ' ', name).split()
    base = ''.join(w.capitalize() for w in words)
    return base if base.endswith('Plugin') else base + 'Plugin'


#: Attribute names BasePlugin (or the generated __init__) already owns. A
#: config var using one of these produces valid Python that quietly clobbers
#: the plugin's own state instead of failing loudly.
_RESERVED_ATTRS = frozenset({
    'config', 'logger', 'display_manager', 'cache_manager', 'plugin_manager',
    'plugin_id', 'enabled', 'global_config', 'self', 'update', 'display',
    'validate_config', 'get_info', 'cleanup', 'on_config_change',
    '_data', '_sources', '_pictures', '_read_settings', '_get_display_values',
})


def _reject_source_breaking(value: str, field: str) -> None:
    """Refuse text that could terminate a string literal in generated source.

    Anything interpolated into manager.py inside quotes has to survive being
    read back as Python. A quote, a backslash or a newline can end the literal
    early and turn the remainder into executable statements.
    """
    for bad, label in (('"', 'a double quote'), ("'", 'a single quote'),
                       ('\\', 'a backslash'), ('\n', 'a newline'),
                       ('\r', 'a carriage return')):
        if bad in value:
            raise ComposerInputError(
                f'{field} cannot contain {label}.')


def _safe_int(value, default: int = 0, lo: int | None = None,
              hi: int | None = None) -> int:
    """Coerce a payload value to int, falling back rather than raising.

    Everything this module interpolates into generated Python has to go
    through here first. The payload is JSON from the browser, so a field
    annotated `int` can arrive as any string, and these values are formatted
    straight into `manager.py` -- which /api/install writes to disk and the
    plugin loader then imports and executes. An x of

        '0 or __import__("os").system("id")'

    produced `x=0 or __import__("os").system("id")` in the generated source,
    which is valid Python and so passed the ast.parse check.
    """
    # json.loads accepts Infinity/-Infinity/NaN by default and Flask's
    # get_json passes them straight through, so a payload can hand this a
    # non-finite float. int(inf) raises OverflowError, which is neither
    # ValueError nor ComposerInputError -- it escaped both handlers and became
    # a 500 with a traceback instead of a 422.
    if isinstance(value, float) and not math.isfinite(value):
        return default
    try:
        out = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if lo is not None:
        out = max(lo, out)
    if hi is not None:
        out = min(hi, out)
    return out


def _rgb_tuple(el: dict, keys, defaults) -> str:
    """A colour tuple literal from coerced, clamped values under *keys*.

    Several element types carry prefixed channels (emptyR/G/B, labelR/G/B)
    rather than r/g/b. Those were interpolated straight into the generated
    source, so they were an injection route exactly like an uncoerced
    dimension. Every channel now goes through _safe_int.
    """
    # nosemgrep: not a Flask route -- a private helper emitting a Python
    # tuple literal, with every channel clamped to 0-255 by _safe_int.
    return "(" + ", ".join(  # nosemgrep
        str(_safe_int(el.get(k), d, 0, 255)) for k, d in zip(keys, defaults)
    ) + ")"


def _rgb_expr(el: dict, dr: int = 255, dg: int = 255, db: int = 255) -> str:
    """A colour tuple literal built from coerced, clamped channel values."""
    return _rgb_tuple(el, ('r', 'g', 'b'), (dr, dg, db))


def _compute_pos_expr(val, anchor: str | None, dim_var: str) -> str:
    """Produce a Python expression string for an anchored or fixed position.

    anchor=None/'left'/'top' → fixed pixel value
    anchor='center'          → dim_var // 2 ± offset
    anchor='right'/'bottom'  → dim_var - offset
    """
    val = _safe_int(val, 0)
    if not anchor or anchor in ('left', 'top'):
        return str(val)
    if anchor in ('center', 'middle'):
        if val == 0:
            return f"{dim_var} // 2"
        return f"{dim_var} // 2 + {val}" if val > 0 else f"{dim_var} // 2 - {abs(val)}"
    if anchor in ('right', 'bottom'):
        return dim_var if val == 0 else f"{dim_var} - {val}"
    return str(val)


# Character widths in LED pixels per font (for text-alignment x offset math)
_FONT_CHAR_W = {
    'press_start': 8,
    'four_by_six': 4,
    'five_by_seven': 5,
}


def _aligned_x_expr(x_base_expr: str, text_align: str, char_count: int, char_w: int) -> str:
    """Return Python x expression for text alignment.

    left   → x_base_expr (no change)
    center → x_base_expr - half_text_width
    right  → x_base_expr - text_width
    """
    if text_align == 'left' or not text_align:
        return x_base_expr
    text_px = char_count * char_w
    if text_align == 'center':
        offset = text_px // 2
        return f"({x_base_expr}) - {offset}" if offset else x_base_expr
    if text_align == 'right':
        return f"({x_base_expr}) - {text_px}" if text_px else x_base_expr
    return x_base_expr


#: The release after 3.9.0 is the first with plugin_data and plugin_pictures.
_FIRST_VERSION_WITH_DATA = '3.10.0'

#: Element types manager.py.j2 has a drawing branch for. Kept next to the
#: preprocessor because the two must agree: a type here with no branch emits an
#: empty block, and a type with a branch but missing here is silently dropped.
_RENDERABLE_ELEMENT_TYPES = frozenset({
    'text', 'dynamic_text', 'clock', 'countdown', 'rectangle', 'arc',
    'ellipse', 'pixel', 'rounded_rectangle', 'pips', 'sparkline', 'gauge',
    'marquee', 'progress_bar', 'line', 'divider', 'picture',
})


def _preprocess_elements(elements: list) -> list:
    """Expand raw element dicts into template-ready dicts with anchor expressions.

    Invisible elements (visible=False) are excluded from generated code entirely.
    """
    result = []
    for el in elements:
        # Skip hidden elements — they exist only in the preview
        if el.get('visible') is False:
            continue

        p = dict(el)
        t = el.get('type', '')

        # Section elements are layer-list annotations only — no canvas output
        if t == 'section':
            continue

        # A type the template has no branch for still gets its breakpoint and
        # blink wrappers emitted, and those would open an `if` with nothing in
        # it -- ast.parse then fails and the caller is told only "Generated
        # code has a syntax error". Drop it here instead. The template also
        # emits a `pass` fallback, so a type added to the canvas before its
        # branch exists degrades to a no-op rather than a broken plugin.
        if t not in _RENDERABLE_ELEMENT_TYPES:
            logger.info("composer: skipping element type %r with no template branch", t)
            continue

        x_anchor = el.get('xAnchor') or None
        y_anchor = el.get('yAnchor') or None
        p['min_width'] = _safe_int(el.get('minWidth', 0) or 0, 0, 0, 4096)

        if t in ('text', 'clock'):
            font_key = el.get('font', 'press_start')
            p['font_attr'] = _FONT_ATTR_MAP.get(font_key, 'regular_font')
            p['rgb_tuple'] = _rgb_expr(el, 255, 255, 255)
            text_align = el.get('textAlign', 'left')
            raw_x = el.get('x', 0)
            x_base_expr = _compute_pos_expr(raw_x, x_anchor, 'width')
            p['y_expr'] = _compute_pos_expr(el.get('y', 0), y_anchor, 'height')
            font_size = _FONT_SIZE_MAP.get(font_key, 8)
            char_w = _FONT_CHAR_W.get(font_key, 8)
            line_spacing = _safe_int(el.get('lineSpacing', 2), 2, 0, 256)
            y_expr = p['y_expr']
            p['y2_expr'] = f"({y_expr}) + {font_size + line_spacing}"
            if t == 'text':
                t1 = el.get('text', '') or ''
                t2 = el.get('text2', '') or ''
                # p is a copy of the raw element, so a payload omitting these
                # leaves the key absent and the template renders
                # {{ el.text | tojson }} over a jinja2.Undefined. tojson then
                # raises TypeError, which no handler catches -- so a missing
                # key came back as a 500 rather than a validation error.
                p['text'] = t1
                p['text2'] = t2
                # Detect {variable} tokens — generate format_map() call instead of literal
                _var_re = re.compile(r'\{([a-zA-Z_]\w*)\}')
                p['text_is_template'] = bool(_var_re.search(t1) or _var_re.search(t2))
                ref_len = max(len(t1), len(t2)) if t2 else len(t1)
                p['x_expr'] = _aligned_x_expr(x_base_expr, text_align, ref_len, char_w)
                p['x2_expr'] = p['x_expr']  # second line uses same x
            else:  # clock
                fmt1 = el.get('format', '%H:%M') or '%H:%M'
                p['format'] = fmt1
                fmt2 = el.get('format2', '') or ''
                p['format2'] = fmt2
                ref_len = max(len(fmt1), len(fmt2)) if fmt2 else len(fmt1)
                p['x_expr'] = _aligned_x_expr(x_base_expr, text_align, ref_len, char_w)
                p['x2_expr'] = p['x_expr']
            p['blink'] = bool(el.get('blink', False))

        elif t == 'dynamic_text':
            binding = el.get('binding', {})
            p['binding_source'] = binding.get('source', 'config')
            p['binding_key'] = binding.get('key', '')
            p['binding_format'] = binding.get('format')
            font_key = el.get('font', 'press_start')
            p['font_attr'] = _FONT_ATTR_MAP.get(font_key, 'regular_font')
            p['rgb_tuple'] = _rgb_expr(el, 255, 200, 100)
            x_base_expr = _compute_pos_expr(el.get('x', 0), x_anchor, 'width')
            p['x_expr'] = x_base_expr  # dynamic text: runtime content determines width; use raw pos
            p['y_expr'] = _compute_pos_expr(el.get('y', 0), y_anchor, 'height')
            p['blink'] = bool(el.get('blink', False))

        elif t == 'rectangle':
            x_expr = _compute_pos_expr(el.get('x', 0), x_anchor, 'width')
            y_expr = _compute_pos_expr(el.get('y', 0), y_anchor, 'height')
            w = _safe_int(el.get('width'), 10, 0, 4096)
            h = _safe_int(el.get('height'), 8, 0, 4096)
            p['x_expr'] = x_expr
            p['y_expr'] = y_expr
            # x2/y2 as runtime expressions to support anchored positions
            p['x2_expr'] = f"({x_expr}) + {w}"
            p['y2_expr'] = f"({y_expr}) + {h}"
            fill = (
                [el.get('fillR', 0), el.get('fillG', 0), el.get('fillB', 128)]
                if el.get('hasFill', True) else None
            )
            outline = (
                [el.get('outR', 255), el.get('outG', 255), el.get('outB', 255)]
                if el.get('hasOutline', True) else None
            )
            p['fill_tuple'] = _as_fill_filter(fill)
            p['outline_tuple'] = _as_fill_filter(outline)
            p['blink'] = bool(el.get('blink', False))

        elif t in ('line', 'divider'):
            if t == 'divider':
                orient = el.get('orientation', 'horizontal')
                if orient == 'horizontal':
                    y_val = el.get('y', 16)
                    y_expr = _compute_pos_expr(y_val, y_anchor, 'height')
                    p.update(x0_expr='0', y0_expr=y_expr, x1_expr='width - 1', y1_expr=y_expr)
                else:
                    x_val = el.get('x', 64)
                    x_expr = _compute_pos_expr(x_val, x_anchor, 'width')
                    p.update(x0_expr=x_expr, y0_expr='0', x1_expr=x_expr, y1_expr='height - 1')
            else:
                p['x0_expr'] = _compute_pos_expr(el.get('x0', 0), x_anchor, 'width')
                p['y0_expr'] = _compute_pos_expr(el.get('y0', 0), y_anchor, 'height')
                p['x1_expr'] = str(_safe_int(el.get('x1'), 127))
                p['y1_expr'] = str(_safe_int(el.get('y1'), 0))
            p['rgb_tuple'] = _rgb_expr(el, 180, 180, 180)
            p['line_width'] = _safe_int(el.get('lineWidth'), 1, 1, 64)
            p['blink'] = bool(el.get('blink', False))

        elif t == 'progress_bar':
            p['x_expr'] = _compute_pos_expr(el.get('x', 0), x_anchor, 'width')
            p['y_expr'] = _compute_pos_expr(el.get('y', 0), y_anchor, 'height')
            p['bar_width'] = _safe_int(el.get('barWidth', 40), 40, 0, 4096)
            p['bar_height'] = _safe_int(el.get('barHeight', 6), 6, 0, 4096)
            binding = el.get('binding', {})
            p['binding_key'] = binding.get('key', '')
            p['fill_tuple'] = _rgb_tuple(el, ('r', 'g', 'b'), (100, 200, 100))
            bg = (
                [el.get('bgR', 30), el.get('bgG', 30), el.get('bgB', 30)]
                if el.get('hasBg', True) else None
            )
            outline = (
                [el.get('outR', 100), el.get('outG', 100), el.get('outB', 100)]
                if el.get('hasOutline', True) else None
            )
            p['bg_tuple'] = _as_fill_filter(bg)
            p['outline_tuple'] = _as_fill_filter(outline)
            p['blink'] = bool(el.get('blink', False))

        elif t == 'arc':
            x_expr = _compute_pos_expr(el.get('x', 0), x_anchor, 'width')
            y_expr = _compute_pos_expr(el.get('y', 0), y_anchor, 'height')
            w = _safe_int(el.get('width'), 24, 0, 4096)
            h = _safe_int(el.get('height'), 24, 0, 4096)
            p['x_expr'] = x_expr
            p['y_expr'] = y_expr
            p['x2_expr'] = f"({x_expr}) + {w}"
            p['y2_expr'] = f"({y_expr}) + {h}"
            p['start_angle'] = _safe_int(el.get('startAngle', 0), 0, -3600, 3600)
            p['end_angle'] = _safe_int(el.get('endAngle', 270), 270, -3600, 3600)
            p['line_width'] = _safe_int(el.get('lineWidth'), 2, 1, 64)
            p['rgb_tuple'] = _rgb_expr(el, 255, 200, 0)
            p['blink'] = bool(el.get('blink', False))

        elif t == 'ellipse':
            x_expr = _compute_pos_expr(el.get('x', 0), x_anchor, 'width')
            y_expr = _compute_pos_expr(el.get('y', 0), y_anchor, 'height')
            w = _safe_int(el.get('width'), 24, 0, 4096)
            h = _safe_int(el.get('height'), 12, 0, 4096)
            p['x_expr'] = x_expr
            p['y_expr'] = y_expr
            p['x2_expr'] = f"({x_expr}) + {w}"
            p['y2_expr'] = f"({y_expr}) + {h}"
            fill = (
                [el.get('fillR', 0), el.get('fillG', 100), el.get('fillB', 200)]
                if el.get('hasFill', True) else None
            )
            outline = (
                [el.get('outR', 100), el.get('outG', 180), el.get('outB', 255)]
                if el.get('hasOutline', True) else None
            )
            p['fill_tuple'] = _as_fill_filter(fill)
            p['outline_tuple'] = _as_fill_filter(outline)
            p['blink'] = bool(el.get('blink', False))

        elif t == 'pixel':
            p['x_expr'] = _compute_pos_expr(el.get('x', 0), x_anchor, 'width')
            p['y_expr'] = _compute_pos_expr(el.get('y', 0), y_anchor, 'height')
            p['rgb_tuple'] = _rgb_expr(el, 255, 255, 255)
            p['blink'] = bool(el.get('blink', False))

        elif t == 'rounded_rectangle':
            x_expr = _compute_pos_expr(el.get('x', 0), x_anchor, 'width')
            y_expr = _compute_pos_expr(el.get('y', 0), y_anchor, 'height')
            w = _safe_int(el.get('width'), 24, 0, 4096)
            h = _safe_int(el.get('height'), 10, 0, 4096)
            p['x_expr'] = x_expr
            p['y_expr'] = y_expr
            p['x2_expr'] = f"({x_expr}) + {w}"
            p['y2_expr'] = f"({y_expr}) + {h}"
            p['border_radius'] = _safe_int(el.get('borderRadius', 3), 3, 0, 128)
            fill = (
                [el.get('fillR', 0), el.get('fillG', 80), el.get('fillB', 180)]
                if el.get('hasFill', True) else None
            )
            outline = (
                [el.get('outR', 120), el.get('outG', 180), el.get('outB', 255)]
                if el.get('hasOutline', True) else None
            )
            p['fill_tuple'] = _as_fill_filter(fill)
            p['outline_tuple'] = _as_fill_filter(outline)
            p['blink'] = bool(el.get('blink', False))

        elif t == 'countdown':
            font_key = el.get('font', 'four_by_six')
            p['font_attr'] = _FONT_ATTR_MAP.get(font_key, 'extra_small_font')
            p['rgb_tuple'] = _rgb_expr(el, 255, 180, 0)
            binding = el.get('binding', {})
            p['binding_key'] = binding.get('key', '')
            p['countdown_format'] = el.get('countdownFormat', 'dh')
            x_base_expr = _compute_pos_expr(el.get('x', 0), x_anchor, 'width')
            p['x_expr'] = x_base_expr
            p['y_expr'] = _compute_pos_expr(el.get('y', 0), y_anchor, 'height')
            p['blink'] = bool(el.get('blink', False))

        elif t == 'picture':
            p['x_expr'] = _compute_pos_expr(el.get('x', 0), x_anchor, 'width')
            p['y_expr'] = _compute_pos_expr(el.get('y', 0), y_anchor, 'height')
            p['box_width'] = _safe_int(el.get('width'), 24, 1, 512)
            p['box_height'] = _safe_int(el.get('height'), 24, 1, 512)
            # Either one picture for good, or the one a live value names.
            p['picture'] = str(el.get('picture') or '')
            p['binding_key'] = str((el.get('binding') or {}).get('key') or '')
            if p['picture'] and not plugin_pictures.valid(p['picture']):
                raise ComposerInputError('The design has a picture this version does not know. Choose another one.')
            p['blink'] = bool(el.get('blink', False))

        elif t == 'pips':
            p['x_expr'] = _compute_pos_expr(el.get('x', 0), x_anchor, 'width')
            p['y_expr'] = _compute_pos_expr(el.get('y', 0), y_anchor, 'height')
            p['pip_count'] = _safe_int(el.get('count', 5), 5, 1, 256)
            p['pip_size'] = _safe_int(el.get('pipSize', 4), 4, 1, 256)
            p['pip_spacing'] = _safe_int(el.get('pipSpacing', 2), 2, 0, 256)
            p['show_empty'] = bool(el.get('showEmpty', True))
            binding = el.get('binding', {})
            p['binding_key'] = binding.get('key', '')
            p['fill_tuple'] = _rgb_tuple(el, ('r', 'g', 'b'), (255, 200, 0))
            p['empty_tuple'] = _rgb_tuple(el, ('emptyR', 'emptyG', 'emptyB'), (50, 50, 50))
            p['blink'] = bool(el.get('blink', False))

        elif t == 'sparkline':
            x_expr = _compute_pos_expr(el.get('x', 0), x_anchor, 'width')
            y_expr = _compute_pos_expr(el.get('y', 0), y_anchor, 'height')
            p['x_expr'] = x_expr
            p['y_expr'] = y_expr
            p['bar_width_px'] = _safe_int(el.get('width', 40), 40, 0, 4096)
            p['bar_height_px'] = _safe_int(el.get('height', 12), 12, 0, 4096)
            p['bar_count'] = _safe_int(el.get('barCount', 8), 8, 1, 256)
            p['bar_spacing'] = _safe_int(el.get('barSpacing', 1), 1, 0, 256)
            binding = el.get('binding', {})
            p['binding_key'] = binding.get('key', '')
            p['fill_tuple'] = _rgb_tuple(el, ('r', 'g', 'b'), (80, 200, 120))
            bg = [el.get('bgR', 30), el.get('bgG', 30), el.get('bgB', 30)] if el.get('hasBg', False) else None
            p['bg_tuple'] = _as_fill_filter(bg)
            p['blink'] = bool(el.get('blink', False))

        elif t == 'gauge':
            x_expr = _compute_pos_expr(el.get('x', 0), x_anchor, 'width')
            y_expr = _compute_pos_expr(el.get('y', 0), y_anchor, 'height')
            w = _safe_int(el.get('width'), 32, 0, 4096)
            h = _safe_int(el.get('height'), 32, 0, 4096)
            p['x_expr'] = x_expr
            p['y_expr'] = y_expr
            p['x2_expr'] = f"({x_expr}) + {w}"
            p['y2_expr'] = f"({y_expr}) + {h}"
            p['start_angle'] = _safe_int(el.get('startAngle', 135), 135, -3600, 3600)
            p['end_angle'] = _safe_int(el.get('endAngle', 45), 45, -3600, 3600)
            p['line_width'] = _safe_int(el.get('lineWidth'), 3, 1, 64)
            p['rgb_tuple'] = _rgb_expr(el, 80, 220, 80)
            track = (
                [el.get('trackR', 40), el.get('trackG', 40), el.get('trackB', 40)]
                if el.get('hasTrack', True) else None
            )
            p['track_tuple'] = _as_fill_filter(track)
            binding = el.get('binding', {})
            p['binding_key'] = binding.get('key', '')
            font_key = el.get('font', 'four_by_six')
            p['font_attr'] = _FONT_ATTR_MAP.get(font_key, 'extra_small_font')
            p['show_label'] = bool(el.get('showLabel', True))
            p['label_tuple'] = _rgb_tuple(el, ('labelR', 'labelG', 'labelB'), (200, 200, 200))
            p['blink'] = bool(el.get('blink', False))

        elif t == 'marquee':
            font_key = el.get('font', 'press_start')
            p['font_attr'] = _FONT_ATTR_MAP.get(font_key, 'regular_font')
            p['rgb_tuple'] = _rgb_expr(el, 255, 255, 255)
            p['y_expr'] = _compute_pos_expr(el.get('y', 0), y_anchor, 'height')
            p['text'] = el.get('text', 'Scrolling text')
            p['char_w'] = _FONT_CHAR_W.get(font_key, 8)
            p['gap'] = _safe_int(el.get('gap', 16), 16, 0, 4096)
            p['scroll_speed'] = _safe_int(el.get('scrollSpeed', 1), 1, 1, 256)
            p['direction'] = el.get('direction', 'left')
            # Data key stored in self._data for stateful scrolling across
            # display() calls. It is spliced UNQUOTED into variable names
            # (_{{ data_key }}_text = ...), so anything that is not an
            # identifier character lands in the generated source as code.
            # ast.parse catches the result, but the caller then gets an opaque
            # "Generated code has a syntax error" instead of being told the id
            # is unusable. Restrict it to identifier characters and bound it.
            raw_id = re.sub(r'[^A-Za-z0-9_]', '_', str(el.get('id', 0)))[:64]
            p['data_key'] = f"mq_{raw_id or '0'}"
            p['blink'] = bool(el.get('blink', False))

        # Text only known when it runs; what is known now is converted now.
        p['small'] = (p.get('font_attr') == 'extra_small_font'
                      and (t == 'dynamic_text' or bool(p.get('text_is_template'))))
        if p.get('font_attr') == 'extra_small_font' and t in ('text', 'marquee'):
            for name in ('text', 'text2'):
                if isinstance(p.get(name), str):
                    p[name] = plugin_data.small_text(p[name])

        result.append(p)
    return result


def _generate_plugin_files(data: dict) -> dict:
    """
    Generate all plugin file contents as strings.

    Returns dict: {'manager.py', 'manifest.json', 'config_schema.json', 'requirements.txt'}
    Raises ValueError with a human-readable message on any validation failure.
    """
    metadata = data.get('metadata', {})
    elements = data.get('elements', [])
    data_model = data.get('dataModel', {})
    config_vars = data_model.get('configVars', [])

    plugin_id = metadata.get('id', '').strip()
    if not _PLUGIN_ID_RE.match(plugin_id):
        raise ComposerInputError(
            'Plugin ID must start with a lowercase letter and contain only '
            'lowercase letters, numbers, and hyphens (max 63 chars).'
        )

    plugin_name = metadata.get('name', '').strip()
    if not plugin_name:
        raise ComposerInputError('Plugin name is required.')
    # The template drops this straight into manager.py's module docstring. A
    # name carrying a triple quote closes that docstring and everything after
    # it becomes module-level code, which /api/install writes to disk and the
    # loader imports and runs:
    #
    #     Clock"""\nimport os; PWNED = os.getuid()\n"""
    #       -> import os          <- executed on load
    #          PWNED = os.getuid()
    #
    # ast.parse further down only rejects invalid syntax, and that is valid.
    _reject_source_breaking(plugin_name, 'Plugin name')

    author = metadata.get('author', '').strip()
    if not author:
        raise ComposerInputError('Author is required.')

    version = metadata.get('version', '1.0.0').strip()

    # Validate config var keys are valid Python identifiers
    for cv in config_vars:
        key = cv.get('key', '')
        if not _PYTHON_IDENT_RE.match(key):
            raise ComposerInputError(f'Config variable key "{key}" is not a valid Python identifier.')
        # A keyword produces `self.class = ...`, which the ast.parse check
        # below does catch -- but as "Generated code has a syntax error:
        # invalid syntax (line 17)", which tells the user nothing about which
        # field to fix.
        if keyword.iskeyword(key) or keyword.issoftkeyword(key):
            raise ComposerInputError(
                f'Config variable key "{key}" is a Python keyword.')
        # These generate *valid* code that silently shadows the plugin's own
        # state. "config" is the worst: the assignment runs immediately after
        # super().__init__(), so
        #     self.config = config.get("config", "x")
        # replaces the plugin's config dict with a string and every later
        # self.config.get(...) fails at runtime.
        if key in _RESERVED_ATTRS:
            raise ComposerInputError(
                f'Config variable key "{key}" is reserved by BasePlugin.')

    try:
        sources = plugin_data.clean_sources(
            data_model.get('dataSources'), [cv.get('key') for cv in config_vars])
    except plugin_data.DataError as exc:
        raise ComposerInputError(exc.user_message) from exc

    class_name = _to_class_name(plugin_name)
    # Only consider visible elements for code generation flags
    visible_elements = [e for e in elements if e.get('visible') is not False]
    processed = _preprocess_elements(elements)
    has_clock = any(e.get('type') == 'clock' for e in visible_elements)
    has_blink = any(e.get('blink') for e in visible_elements)
    has_countdown = any(e.get('type') == 'countdown' for e in visible_elements)
    _var_re = re.compile(r'\{[a-zA-Z_]\w*\}')
    has_text_template = any(
        e.get('type') == 'text' and (
            _var_re.search(e.get('text', '') or '') or
            _var_re.search(e.get('text2', '') or '')
        )
        for e in visible_elements
    )

    # Background fill color (None → don't render, use LED panel's native black)
    bg_color: str | None = None
    bg_raw = metadata.get('bgColor')
    if isinstance(bg_raw, dict):
        r, g, b = int(bg_raw.get('r', 0)), int(bg_raw.get('g', 0)), int(bg_raw.get('b', 0))
        if r or g or b:
            bg_color = f'({r}, {g}, {b})'

    # Render manager.py
    env = _get_jinja_env()
    try:
        tmpl = env.get_template('manager.py.j2')
    except jinja2.TemplateNotFound:
        raise ComposerInputError('Code generation template not found. This is a server configuration issue.')

    manager_py = tmpl.render(
        plugin_name=plugin_name,
        class_name=class_name,
        plugin_id=plugin_id,
        generated_date=datetime.now().strftime('%Y-%m-%d'),
        config_vars=config_vars,
        elements=processed,
        has_clock=has_clock,
        has_blink=has_blink,
        has_countdown=has_countdown,
        has_text_template=has_text_template,
        has_pictures=any(p['type'] == 'picture' for p in processed),
        fixed_pictures=list(dict.fromkeys(p['picture'] for p in processed if p.get('picture'))),
        bg_color=bg_color,
        sources_json=json.dumps(sources) if sources else '',
        data_names=', '.join(
            (['PluginData'] if sources else []) + (['small_text'] if any(p['small'] for p in processed) else [])
            + (['to_number'] if sources else [])),
    )

    # Syntax-check the generated Python
    try:
        ast.parse(manager_py)
    except SyntaxError as exc:
        raise ComposerInputError(f'Generated code has a syntax error: {exc}') from exc

    # update() is only called this often, so it bounds how fresh live data is.
    update_interval = int(metadata.get('update_interval', 60))
    if sources:
        update_interval = min([update_interval, *(s['refresh'] for s in sources)])
        if any(s['type'] == 'sports' for s in sources):
            update_interval = min(update_interval, plugin_data.MIN_REFRESH)

    # Build manifest
    manifest = {
        'id': plugin_id,
        'name': plugin_name,
        'version': version,
        'author': author,
        'description': metadata.get('description', 'Custom plugin created with LEDMatrix Plugin Composer'),
        'category': metadata.get('category', 'custom'),
        'tags': ['composer', 'custom'],
        'entry_point': 'manager.py',
        'class_name': class_name,
        'display_modes': [plugin_id],
        'compatible_versions': ['>=2.0.0'],
        'last_updated': datetime.now().strftime('%Y-%m-%d'),
        'update_interval': update_interval,
        'default_duration': float(metadata.get('display_duration', 15)),
        # No store has it, so Update has nothing to fetch. "Submit to the
        # store" leaves this out.
        'local_only': True,
        'versions': [
            {'released': datetime.now().strftime('%Y-%m-%d'), 'version': version}
        ],
    }

    # Validate manifest against the project's schema
    if composer_bp.project_root:
        schema_path = Path(composer_bp.project_root) / 'schema' / 'manifest_schema.json'
        if schema_path.exists():
            schema = json.loads(schema_path.read_text())
            validator = jsonschema.Draft7Validator(schema)
            errors = list(validator.iter_errors(manifest))
            if errors:
                msgs = '; '.join(e.message for e in errors[:3])
                raise ComposerInputError(f'Manifest validation failed: {msgs}')

    # Build config_schema
    type_map = {
        'string': {'type': 'string'},
        'number': {'type': 'number', 'minimum': 0},
        'boolean': {'type': 'boolean'},
        'color': {
            'type': 'array',
            'items': {'type': 'integer', 'minimum': 0, 'maximum': 255},
            'minItems': 3,
            'maxItems': 3,
        },
    }

    config_properties = {
        'enabled': {'type': 'boolean', 'default': True},
        'display_duration': {'type': 'number', 'minimum': 1, 'default': float(metadata.get('display_duration', 15))},
    }
    for cv in config_vars:
        cv_type = cv.get('type', 'string')
        prop = dict(type_map.get(cv_type, {'type': 'string'}))
        if cv.get('description'):
            prop['description'] = cv['description']
        if cv.get('label'):
            prop['title'] = cv['label']
        default = cv.get('default', '')
        if cv_type == 'number':
            try:
                prop['default'] = float(default) if default != '' else 0
            except (TypeError, ValueError):
                prop['default'] = 0
        elif cv_type == 'boolean':
            prop['default'] = bool(default)
        else:
            prop['default'] = default
        config_properties[cv['key']] = prop
    config_properties.update(plugin_data.settings_schema(sources))

    config_schema = {
        '$schema': 'http://json-schema.org/draft-07/schema#',
        'type': 'object',
        'properties': config_properties,
    }

    return {
        'manager.py': manager_py,
        'manifest.json': json.dumps(manifest, indent=2),
        'config_schema.json': json.dumps(config_schema, indent=2),
        'requirements.txt': '',
    }


class ComposerInputError(ValueError):
    """A validation failure whose message is safe to show the caller.

    _generate_plugin_files raises this for input the user can fix. Anything
    else reaching the handlers is unexpected, and its text may name internal
    paths or library internals, so it is logged and answered generically.
    """

    def __init__(self, user_message: str):
        super().__init__(user_message)
        self.user_message = user_message


def _plugin_dir(plugin_id: str, installed: bool = False) -> Optional[Path]:
    """Resolve a plugin directory, refusing anything outside plugins_dir.

    _PLUGIN_ID_RE already rejects '/', '.' and '..', so this cannot currently
    fail -- every traversal payload is blocked before it gets here. It exists
    anyway for two reasons: the guarantee then lives with the path building
    rather than in a regex several hundred lines away, so loosening that regex
    later cannot silently open a traversal; and it is the form static analysis
    recognises, which is why CodeQL reported sixteen path-injection alerts
    against code that was already safe.

    Returns None for a malformed id or one that escapes the base. It returns
    rather than raises so the handlers answer with a fixed literal: routing a
    caught exception's text into a response is what py/stack-trace-exposure
    flags, and there is nothing here a caller needs beyond "that id is not ok".

    ``installed`` accepts any id an installed plugin can have (the layout
    editor); without it, only ids the composer would create.
    """
    if not (_INSTALLED_ID_RE if installed else _PLUGIN_ID_RE).match(plugin_id or ''):
        return None
    # secure_filename strips path separators and traversal. Every id the regex
    # above accepts passes through it byte-for-byte -- verified across the whole
    # accepted alphabet -- so this cannot rewrite a caller's id into a
    # different plugin's directory; if it changes anything, the id was not one
    # we accept and we refuse rather than silently redirect.
    safe_id = secure_filename(plugin_id)
    if safe_id != plugin_id:
        return None
    base = os.path.realpath(str(composer_bp.plugins_dir))
    candidate = os.path.realpath(os.path.join(base, safe_id))
    # A plugin directory must be a *child* of the base, never the base itself:
    # install() calls shutil.rmtree(target) when force is set, so resolving to
    # the plugins root would delete every installed plugin.
    #
    # commonpath, not startswith: "/plugins-evil" starts with "/plugins" but is
    # a different directory. This is also the form static analysis recognises
    # as a containment check.
    if candidate == base or os.path.commonpath([base, candidate]) != base:
        return None
    return Path(candidate)


def _composer_state(payload: dict) -> str:
    """The design as saved with the plugin, for reopening it in the Composer.

    An API key must never be in it: this file goes into the ZIP people share.
    The page does not send one, so this is for anything else that might.
    """
    return json.dumps(designs.shareable(payload), indent=2, ensure_ascii=False)


def _remove_dir(path: Path) -> None:
    """Remove a directory of ours. The display runs as root and may have left
    root-owned bytecode in it, which the store knows how to remove."""
    if not path.exists():
        return
    store = getattr(composer_bp, 'plugin_store_manager', None)
    if store:
        store._safe_remove_directory(path)
    else:
        shutil.rmtree(path, ignore_errors=True)


def _write_plugin(target: Path, files: dict) -> None:
    """Put a plugin in place whole: a failure leaves what was there before."""
    staged = target.with_name(f'.{target.name}.new')
    old = target.with_name(f'.{target.name}.old')
    for leftover in (staged, old):
        _remove_dir(leftover)
    try:
        staged.mkdir(parents=True)
        for filename, content in files.items():
            (staged / filename).write_text(content, encoding='utf-8')
        replacing = target.exists()
        if replacing:
            os.replace(target, old)
        try:
            os.replace(staged, target)
        except OSError:
            if replacing:
                os.replace(old, target)
            raise
    finally:
        _remove_dir(staged)
    _remove_dir(old)


def _pack_zip(files: dict, plugin_id: str) -> io.BytesIO:
    """Pack generated plugin files into an in-memory ZIP."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        for filename, content in files.items():
            info = zipfile.ZipInfo(f'{plugin_id}/{filename}')
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, content.encode('utf-8') if isinstance(content, str) else content)
    buf.seek(0)
    return buf


# ── Routes ────────────────────────────────────────────────────────────────────

@composer_bp.route('/')
def index():
    return render_template('v3/composer.html', panel=_panel_size())


@composer_bp.route('/api/generate', methods=['POST'])
def generate_zip():
    data = request.get_json(force=True, silent=True)
    if not data:
        return jsonify({'status': 'error', 'message': 'No JSON body'}), 400
    try:
        files = _generate_plugin_files(data)
    except ComposerInputError as exc:
        return jsonify({'status': 'error', 'message': exc.user_message}), 422
    except ValueError as exc:
        # Not one of ours: the text may name internal paths or library
        # internals, so log it and answer generically.
        logger.exception('Unexpected error generating plugin files: %s', exc)
        return jsonify({'status': 'error', 'message': 'Could not generate plugin files'}), 422

    # .strip() to match _generate_plugin_files, which strips before it
    # validates. Without it " my-plugin " generates successfully and then
    # fails the id check here, which reads as a bug in the generator.
    plugin_id = data.get('metadata', {}).get('id', 'plugin').strip() or 'plugin'
    try:
        files[designs.STATE_NAME] = _composer_state(data)
    except designs.DesignError as exc:
        return jsonify({'status': 'error', 'message': exc.user_message}), 422
    zip_buf = _pack_zip(files, plugin_id)
    return send_file(
        zip_buf,
        mimetype='application/zip',
        as_attachment=True,
        download_name=f'{plugin_id}.zip',
    )


@composer_bp.route('/api/install', methods=['POST'])
def install_locally():
    data = request.get_json(force=True, silent=True)
    if not data:
        return jsonify({'status': 'error', 'message': 'No JSON body'}), 400
    return _install_design(data, force=bool(data.get('_force', False)))


def _restore_settings(plugin_id: str, removed: dict) -> None:
    """Put back what _drop_settings_for_another_site removed, and only that.

    The addresses go first, and the keys only if every address is as it was:
    a key must not end up with an address it was not saved for.
    """
    manager = getattr(composer_bp, 'config_manager', None)
    for name in ('main', 'secrets'):
        values = removed.get(name)
        if not values:
            continue
        try:
            content = manager.get_raw_file_content(name)
            section = content.setdefault(plugin_id, {})
            missing = {key: value for key, value in values.items() if key not in section}
            if missing:
                section.update(missing)
                manager.save_raw_file_content(name, content)
        except (ConfigError, OSError) as exc:
            logger.error('Could not put back the settings of %s: %s', plugin_id, exc)
            return
        if any(section[key] != value for key, value in values.items()):
            return  # someone has saved other settings since; theirs stand


def _drop_settings_for_another_site(plugin_id: str, data: dict) -> Tuple[bool, dict]:
    """Forget a source's saved settings unless they are for the same site.

    Settings outlive the plugin they were entered for, and are found by name.
    A design from someone else can use the same names with its own address,
    and would then be sent the key saved here. Returns whether a key was
    removed, and what was removed from each file, for _restore_settings.
    """
    manager = getattr(composer_bp, 'config_manager', None)
    sources = [s for s in plugin_data.clean_sources((data.get('dataModel') or {}).get('dataSources'))
               if s['settings'].keys() & {'url', 'address'}]  # the rest go to sites of ours, without a key
    if manager is None or not sources:
        return False, {}
    keys_file = manager.get_secrets_path()
    if os.path.exists(keys_file) and not os.access(keys_file, os.R_OK):
        raise OSError('the saved keys cannot be read')  # reads as empty, but the display can read it
    main, private = manager.get_raw_file_content('main'), manager.get_raw_file_content('secrets')
    saved = {name: content[plugin_id] for name, content in (('main', main), ('secrets', private))
             if isinstance(content.get(plugin_id), dict)}
    removed: dict = {'main': {}, 'secrets': {}}
    key_removed = False
    for source in sources:
        spec = plugin_data.CATALOG[source['type']]['settings']
        address = 'url' if 'url' in source['settings'] else 'address'
        before = saved.get('main', {}).get(f"{source['id']}_{address}")
        if before and plugin_data.site_of(before) == plugin_data.site_of(source['settings'][address]):
            continue
        for setting in spec:
            for name, section in saved.items():
                key = f"{source['id']}_{setting['key']}"
                if key in section:
                    removed[name][key] = section.pop(key)
                    key_removed = key_removed or bool(setting['type'] == 'secret' and removed[name][key])
    # The keys first: without its address a key is harmless, not the reverse.
    try:
        if removed['secrets']:
            manager.save_raw_file_content('secrets', private)
        if removed['main']:
            manager.save_raw_file_content('main', main)
    except (ConfigError, OSError):
        _restore_settings(plugin_id, removed)
        raise
    return key_removed, removed


def _show_new_version(plugin_id: str) -> dict:
    """Have the display run the code just written over a plugin it has loaded.

    The same as a store update does: reload it, or say a restart is needed.
    """
    from web_interface.blueprints import api_v3 as api
    if getattr(api.api_v3, 'config_manager', None) is None:
        return {}
    enabled = api._plugin_enabled_in_config(plugin_id)
    fields = api._reload_after_store_update(plugin_id, api._store_restart_fields('update', enabled))
    return {**fields, 'enabled': enabled}


def _install_design(data: dict, force: bool):
    """Generate a design's plugin and install it, disabled until the user enables it."""
    if not composer_bp.plugins_dir:
        return jsonify({'status': 'error', 'message': 'Plugin directory not configured'}), 503

    try:
        files = _generate_plugin_files(data)
        files[designs.STATE_NAME] = _composer_state(data)
    except (ComposerInputError, designs.DesignError) as exc:
        return jsonify({'status': 'error', 'message': exc.user_message}), 422
    except ValueError as exc:
        # Not one of ours: the text may name internal paths or library
        # internals, so log it and answer generically.
        logger.exception('Unexpected error generating plugin files: %s', exc)
        return jsonify({'status': 'error', 'message': 'Could not generate plugin files'}), 422

    plugin_id = data.get('metadata', {}).get('id', '').strip()
    # _generate_plugin_files() above already validates metadata.id via this
    # same regex before it will return, but that guarantee lives in a
    # different function -- re-check here, at the point the path is actually
    # built, so this route stays safe on its own if that call is ever
    # reordered or changed.
    target = _plugin_dir(plugin_id)
    if target is None:
        return jsonify({'status': 'error', 'message': 'Invalid plugin ID'}), 400

    if target.exists() and not force:
        return jsonify({
            'status': 'conflict',
            'message': f'Plugin "{plugin_id}" is already installed.',
        }), 409

    # An id uninstalled earlier is on a list whose directories the web app
    # deletes at every start; leaving it there would delete this plugin.
    store = getattr(composer_bp, 'plugin_store_manager', None)
    if store and not store.forget_uninstalled_plugin(plugin_id):
        return jsonify({'status': 'error', 'message': 'Could not update the list of uninstalled plugins, '
                                                      'so nothing was installed. Is the disk full?'}), 500
    try:
        key_removed, settings_removed = _drop_settings_for_another_site(plugin_id, data)
    except (ConfigError, OSError) as exc:
        logger.error('Could not check the saved settings of %s: %s', plugin_id, exc)
        return jsonify({'status': 'error', 'message': 'Could not update the saved settings, '
                                                      'so nothing was installed.'}), 500

    replaced = target.exists()
    try:
        _write_plugin(target, files)
    except OSError as exc:
        logger.error('Failed to write plugin files for %s: %s', plugin_id, exc)
        _restore_settings(plugin_id, settings_removed)  # the old plugin is still there
        return jsonify({'status': 'error', 'message': 'Failed to write plugin files'}), 500

    # Trigger plugin discovery so it shows up in the Plugin Manager immediately
    if composer_bp.plugin_catalog:
        try:
            composer_bp.plugin_catalog.discover_plugins()
        except Exception as exc:
            logger.warning('discover_plugins() failed after composer install: %s', exc)

    return jsonify({
        'status': 'success',
        'message': f'Plugin "{plugin_id}" installed successfully.',
        'plugin_id': plugin_id,
        'key_removed': key_removed,
        **(_show_new_version(plugin_id) if replaced else {}),
    })


@composer_bp.route('/api/submission', methods=['POST'])
def submission():
    """The ZIP to attach to a store submission. Nothing is sent from here."""
    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    try:
        design = designs.for_store(designs.check_design(data))
        files = _generate_plugin_files(design)
        plugin_id = design['metadata']['id'].strip()
        manifest = json.loads(files['manifest.json'])
        files['README.md'] = designs.readme(design)
    except (ComposerInputError, designs.DesignError) as exc:
        return jsonify({'status': 'error', 'message': exc.user_message}), 422
    except (ValueError, TypeError, AttributeError, KeyError) as exc:
        logger.warning('composer: could not prepare a submission: %r', exc)
        return jsonify({'status': 'error', 'message': 'Could not prepare the plugin'}), 422
    if request.args.get('update') != '1' and _in_store(plugin_id):
        return jsonify({'status': 'exists', 'message': f'The store already has a plugin with the id "{plugin_id}".'}), 409
    manifest.pop('local_only', None)
    if 'src.common.plugin_' in files['manager.py']:
        manifest['versions'][0]['ledmatrix_min_version'] = _FIRST_VERSION_WITH_DATA
    size = designs.design_size(design)
    manifest['requires'] = {'display_size': {'min_width': size[0], 'min_height': size[1]}}
    files['test/harness.json'] = json.dumps({'sizes': designs.render_sizes(size)})
    files['manifest.json'] = json.dumps(manifest, indent=2)
    files[designs.STATE_NAME] = _composer_state(design)
    return send_file(_pack_zip(files, plugin_id), mimetype='application/zip', as_attachment=True,
                     download_name=f'{plugin_id}.zip')


def _in_store(plugin_id: str) -> bool:
    store = getattr(composer_bp, 'plugin_store_manager', None)
    try:
        registry = store.fetch_registry() if store else {}
    except Exception as exc:  # noqa: BLE001 - offline: the reviewer will see it
        logger.info('composer: could not check the store for %s: %s', plugin_id, exc)
        return False
    return any(p.get('id') == plugin_id for p in (registry or {}).get('plugins') or [])


# ── Pictures ──────────────────────────────────────────────────────────────────

@composer_bp.route('/api/pictures')
def picture_list():
    return jsonify({'status': 'success', 'icons': plugin_pictures.icon_names()})


@composer_bp.route('/api/pictures/<path:ref>')
def picture_get(ref):
    """A picture for the canvas, as the plugin will draw it but full size."""
    try:
        plugin_pictures.ensure(ref, _data_context())
        picture = plugin_pictures.open_picture(ref)
    except Exception as exc:  # noqa: BLE001 - the canvas shows the name instead
        logger.info('composer: no picture %r: %s', ref[:80], exc)
        picture = None
    if picture is None:
        return '', 404
    picture.thumbnail((256, 256))
    out = io.BytesIO()
    picture.save(out, 'PNG')
    out.seek(0)
    return send_file(out, mimetype='image/png', max_age=86400)


# ── Shared plugins and drafts ─────────────────────────────────────────────────

@composer_bp.route('/api/shared', methods=['POST'])
def shared_plugin():
    """Read an exported ZIP or design file; with ``install`` set, install it.

    Only the design is used. The Python in the ZIP is ignored and generated
    again here, so the sender's code never runs.
    """
    upload = request.files.get('file')
    if upload is None:
        return jsonify({'status': 'error', 'message': 'Choose a file first'}), 400
    try:
        design = designs.read_shared(upload.stream.read(designs.MAX_UPLOAD_BYTES + 1))
        if request.form.get('install') == '1':
            return _install_design(design, force=request.form.get('overwrite') == '1')
        if request.args.get('open') == '1':  # to edit: it may be unfinished
            return jsonify({'status': 'success', 'design': design})
        _generate_plugin_files(design)  # so a design that cannot work says so now
    except (ComposerInputError, designs.DesignError) as exc:
        return jsonify({'status': 'error', 'message': exc.user_message}), 422
    except (ValueError, TypeError, AttributeError, KeyError, IndexError, OverflowError) as exc:
        # The file is someone else's, so any field can be any type.
        logger.warning('Unusable shared plugin: %r', exc)
        return jsonify({'status': 'error', 'message': 'That design is damaged.'}), 422
    metadata = design['metadata']
    target = _plugin_dir(metadata['id'].strip()) if composer_bp.plugins_dir else None
    return jsonify({
        'status': 'success',
        'design': design,
        'plugin': {**{k: str(metadata.get(k) or '') for k in ('id', 'name', 'author', 'version', 'description')},
                   'installed': bool(target and target.exists()), 'contacts': designs.contacts(design)},
    })


def _drafts_root() -> Path:
    return _layouts_root().parent / 'composer_drafts'


@composer_bp.route('/api/drafts')
def draft_list():
    return jsonify({'status': 'success', 'drafts': designs.list_drafts(_drafts_root())})


@composer_bp.route('/api/drafts', methods=['POST'])
def draft_save():
    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    try:
        saved = designs.save_draft(_drafts_root(), data.get('design'), str(data.get('replacing') or ''),
                                   data.get('opened'))
    except designs.DraftExists as exc:
        return jsonify({'status': 'exists', 'slug': exc.slug, 'message': exc.user_message}), 409
    except designs.DesignError as exc:
        return jsonify({'status': 'error', 'message': exc.user_message}), 422
    except OSError as exc:
        logger.error('composer: could not save a draft: %s', exc)
        return jsonify({'status': 'error', 'message': 'Could not write the draft'}), 500
    return jsonify({'status': 'success', **saved})


@composer_bp.route('/api/drafts/<slug>')
def draft_get(slug):
    document = designs.load_draft(_drafts_root(), slug)
    if document is None:
        return jsonify({'status': 'error', 'message': 'Draft not found'}), 404
    return jsonify({'status': 'success', 'design': document['design'], 'saved_at': document['saved_at']})


@composer_bp.route('/api/drafts/<slug>', methods=['DELETE'])
def draft_delete(slug):
    data = request.get_json(silent=True)
    saved_at = data.get('saved_at') if isinstance(data, dict) else None  # delete only that save of it
    try:
        found = designs.delete_draft(_drafts_root(), slug, saved_at)
    except OSError as exc:
        logger.error('composer: could not delete a draft: %s', exc)
        return jsonify({'status': 'error', 'message': 'Could not delete the draft'}), 500
    if not found:
        return jsonify({'status': 'error', 'message': 'Draft not found'}), 404
    return jsonify({'status': 'success'})


@composer_bp.route('/api/fonts/<font_name>')
def serve_font(font_name):
    """Serve an allowlisted font file for canvas FontFace loading."""
    # Build the path from the allowlist entry, not from the request value.
    # They are equal strings, so this changes nothing at runtime -- but the
    # name that reaches the filesystem now provably originates in a module
    # constant, which is the difference between "guarded" and "not derived
    # from user input at all".
    allowed_name = next((f for f in sorted(_ALLOWED_FONTS) if f == font_name), None)
    if allowed_name is None:
        return '', 404
    if not composer_bp.project_root:
        return '', 503
    font_path = Path(composer_bp.project_root) / 'assets' / 'fonts' / allowed_name
    if not font_path.exists():
        return '', 404
    return send_file(str(font_path), mimetype='font/ttf')


@composer_bp.route('/api/validate-id/<plugin_id>')
def validate_id(plugin_id):
    """Check whether a plugin ID is valid and available."""
    if not _PLUGIN_ID_RE.match(plugin_id):
        return jsonify({'valid': False, 'available': False, 'reason': 'Invalid format'})
    if composer_bp.plugins_dir:
        resolved = _plugin_dir(plugin_id)
        if resolved is None:
            return jsonify({'valid': False, 'available': False, 'reason': 'Invalid format'})
        taken = resolved.exists()
        if taken:
            return jsonify({'valid': True, 'available': False, 'reason': 'Already installed'})
    return jsonify({'valid': True, 'available': True})


@composer_bp.route('/api/plugins')
def list_plugins():
    """List installed plugins, flagging which ones have a saved composer state."""
    if not composer_bp.plugins_dir:
        return jsonify([])
    plugins_dir = Path(composer_bp.plugins_dir)
    if not plugins_dir.is_dir():
        # Configured but not created yet -- a fresh install, or a bad path.
        # iterdir() raises FileNotFoundError/NotADirectoryError here, which
        # surfaced as a 500 rather than "no plugins".
        logger.warning("Plugin directory %s does not exist", plugins_dir)
        return jsonify([])
    results = []
    for entry in sorted(plugins_dir.iterdir()):
        if not entry.is_dir() or is_ignored_dir_name(entry.name):
            continue
        manifest_path = entry / 'manifest.json'
        if not manifest_path.exists():
            continue
        try:
            manifest = json.loads(manifest_path.read_text())
        except Exception as e:
            logger.warning("Skipping %s: unreadable manifest.json (%s)", entry.name, e)
            continue
        has_state = (entry / '_composer_state.json').exists()
        results.append({
            'id': manifest.get('id', entry.name),
            'name': manifest.get('name', entry.name),
            'version': manifest.get('version', ''),
            'author': manifest.get('author', ''),
            'has_composer_state': has_state,
        })
    return jsonify(results)


@composer_bp.route('/api/preview', methods=['POST'])
def preview_code():
    """Generate plugin files and return them as JSON for the code preview modal."""
    data = request.get_json(force=True, silent=True)
    if not data:
        return jsonify({'status': 'error', 'message': 'No JSON body'}), 400
    try:
        files = _generate_plugin_files(data)
    except ComposerInputError as exc:
        return jsonify({'status': 'error', 'message': exc.user_message}), 422
    except ValueError as exc:
        # Not one of ours: the text may name internal paths or library
        # internals, so log it and answer generically.
        logger.exception('Unexpected error generating plugin files: %s', exc)
        return jsonify({'status': 'error', 'message': 'Could not generate plugin files'}), 422
    return jsonify({
        'status': 'ok',
        'files': {
            'manager.py': files['manager.py'],
            'manifest.json': files['manifest.json'],
            'config_schema.json': files['config_schema.json'],
        },
    })


@composer_bp.route('/api/load/<plugin_id>')
def load_plugin(plugin_id):
    """Load a plugin's composer state for editing.

    If a _composer_state.json exists, return it verbatim.
    Otherwise, extract config vars from config_schema.json for a partial import.
    """
    if not composer_bp.plugins_dir:
        return jsonify({'status': 'error', 'message': 'Plugin directory not configured'}), 503
    plugin_dir = _plugin_dir(plugin_id)
    if plugin_dir is None:
        return jsonify({'status': 'error', 'message': 'Invalid plugin ID'}), 400
    if not plugin_dir.exists():
        return jsonify({'status': 'error', 'message': 'Plugin not found'}), 404

    # Full composer state
    state_path = plugin_dir / '_composer_state.json'
    if state_path.exists():
        try:
            state = json.loads(state_path.read_text())
            return jsonify({'status': 'ok', 'source': 'composer', 'state': state})
        except Exception as exc:
            logger.error('Failed to read composer state for %s: %s', plugin_id, exc)
            return jsonify({'status': 'error', 'message': 'Failed to read state'}), 500

    # Partial import from config_schema.json
    schema_path = plugin_dir / 'config_schema.json'
    manifest_path = plugin_dir / 'manifest.json'
    config_vars = []

    if schema_path.exists():
        try:
            schema = json.loads(schema_path.read_text())
            props = schema.get('properties', {})
            skip = {'enabled', 'display_duration', 'update_interval'}
            type_map = {'boolean': 'boolean', 'number': 'number', 'integer': 'number', 'string': 'string'}
            for key, prop in props.items():
                if key in skip:
                    continue
                prop_type = prop.get('type', 'string')
                if isinstance(prop_type, list):
                    prop_type = next((t for t in prop_type if t != 'null'), 'string')
                # Detect color arrays
                if prop_type == 'array' and prop.get('maxItems') == 3:
                    cv_type = 'color'
                else:
                    cv_type = type_map.get(prop_type, 'string')
                config_vars.append({
                    'key': key,
                    'label': prop.get('title', key.replace('_', ' ').title()),
                    'type': cv_type,
                    'default': prop.get('default', ''),
                    'description': prop.get('description', ''),
                })
        except Exception as e:
            logger.warning("Failed to parse config_schema.json for %s: %s", plugin_id, e)

    manifest = {}
    if manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text())
        except (OSError, ValueError) as exc:
            # Swallowing this left "partial import produced nothing" with no
            # way to tell a malformed manifest from an absent one.
            logger.warning("Failed to parse manifest.json for %s: %s", plugin_id, exc)

    partial_state = {
        'composer_version': '1.0',
        'metadata': {
            'id': manifest.get('id', plugin_id),
            'name': manifest.get('name', plugin_id),
            'author': manifest.get('author', ''),
            'version': manifest.get('version', '1.0.0'),
            'description': manifest.get('description', ''),
            'category': manifest.get('category', 'custom'),
            'display_duration': manifest.get('default_duration', 15),
            'update_interval': manifest.get('update_interval', 60),
            'api_requirements': manifest.get('api_requirements', []),
        },
        'elements': [],
        'dataModel': {'configVars': config_vars, 'dataSources': [], 'computedVars': []},
    }
    return jsonify({'status': 'ok', 'source': 'schema_import', 'state': partial_state})


# ── Live data ─────────────────────────────────────────────────────────────────

def _data_context() -> plugin_data.Context:
    config = {}
    if composer_bp.config_manager:
        try:
            config = composer_bp.config_manager.load_config() or {}
        except Exception as exc:  # noqa: BLE001 - a test must not fail on this
            logger.warning('composer: could not load the config: %s', exc)
    from src.common.sports_timezone import resolve_timezone
    tz = resolve_timezone(config, plugin_label='composer')
    # Guarded: this server fetches the address, on behalf of a browser.
    return plugin_data.Context(composer_bp.cache_manager, config.get('location'), tz, guarded=True)


@composer_bp.route('/api/data/catalog')
def data_catalog():
    return jsonify({'status': 'success', 'types': plugin_data.CATALOG,
                    'order': list(plugin_data.CATALOG)})  # jsonify sorts keys


@composer_bp.route('/api/data/teams/<league>')
def data_teams(league):
    if league not in plugin_data.LEAGUES:
        return jsonify({'status': 'error', 'message': 'Unknown league'}), 404
    try:
        found = plugin_data.teams(league, _data_context())
        return jsonify({'status': 'success', 'teams': [
            {**t, 'picture': plugin_data.team_picture(league, t['id'], t['abbr'])} for t in found]})
    except plugin_data.DataError as exc:
        return jsonify({'status': 'error', 'message': exc.user_message}), 502


@composer_bp.route('/api/data/test', methods=['POST'])
def data_test():
    """Fetch a source once and list its values. The key, if any, is used and forgotten."""
    body = request.get_json(force=True, silent=True)
    body = body if isinstance(body, dict) else {}
    kind, settings = body.get('type'), body.get('settings')
    if not isinstance(kind, str) or kind not in plugin_data.CATALOG or not isinstance(settings, dict):
        return jsonify({'status': 'error', 'message': 'Unknown data source'}), 400
    settings = {str(k): str(v if v is not None else '')[:4000] for k, v in settings.items()}
    try:
        values = plugin_data.probe(kind, settings, _data_context())
    except plugin_data.DataError as exc:
        return jsonify({'status': 'error', 'message': exc.user_message}), 422
    except Exception:  # noqa: BLE001 - an answer in a shape nobody expected
        logger.exception('composer: testing a %s source failed', kind)
        return jsonify({'status': 'error', 'message': 'The answer could not be understood.'}), 502
    return jsonify({'status': 'success', 'values': values})


# ── Layout editor ─────────────────────────────────────────────────────────────
#
# Renders run plugin code, so they happen in a child process
# (src/plugin_system/layout_preview.py): a plugin that hangs or crashes costs
# one request, not the web server. One at a time -- a Pi has little memory to
# spare and each child imports the whole plugin.

_LAYOUT_RENDER_TIMEOUT_S = 90
_LAYOUT_RENDER_LOCK = threading.Lock()
_LAYOUT_MAX_DIM = 512
_LAYOUT_MODE_RE = re.compile(r'\A[A-Za-z0-9_.:-]{1,80}\Z')


def _panel_size() -> tuple:
    """The configured panel in pixels, falling back to 128x32."""
    if not composer_bp.config_manager:
        return 128, 32
    try:
        cfg = composer_bp.config_manager.load_config() or {}
        hw = (cfg.get('display') or {}).get('hardware') or {}
        # Same defaults as config.template.json.
        rows = int(hw.get('rows') or 32)
        cols = int(hw.get('cols') or 64)
        chain = int(hw.get('chain_length') or 2)
        parallel = int(hw.get('parallel') or 1)
        ds = (cfg.get('display') or {}).get('double_sided') or {}
        copies = int(ds.get('copies') or 1) if ds.get('enabled') else 1
        width = cols * chain // max(1, copies)
        height = rows * parallel
        if 0 < width <= _LAYOUT_MAX_DIM and 0 < height <= _LAYOUT_MAX_DIM:
            return width, height
    except (TypeError, ValueError, AttributeError) as exc:
        logger.debug('layout editor: unreadable display size (%s)', exc)
    return 128, 32


def _saved_plugin_config(plugin_id: str) -> dict:
    if not composer_bp.config_manager:
        return {}
    try:
        section = composer_bp.config_manager.load_config().get(plugin_id)
    except Exception as exc:  # noqa: BLE001 - a preview must not fail on this
        logger.warning('layout editor: could not load config for %s: %s', plugin_id, exc)
        return {}
    return section if isinstance(section, dict) else {}


@composer_bp.route('/layout/')
@composer_bp.route('/layout/<plugin_id>')
def layout_editor(plugin_id=None):
    if plugin_id is not None and not _INSTALLED_ID_RE.match(plugin_id):
        plugin_id = None
    return render_template('v3/layout_editor.html', plugin_id=plugin_id or '')


@composer_bp.route('/api/layout/plugins')
def layout_plugins():
    """Installed plugins, and whether they declare their editable elements.

    One that declares none gets the elements the editor can detect in what it
    draws (``auto``), so its count is not known until it is rendered.
    """
    from src.plugin_system.layout_preview import describe_elements

    width, height = _panel_size()
    out = []
    plugins_dir = Path(composer_bp.plugins_dir) if composer_bp.plugins_dir else None
    if plugins_dir and plugins_dir.is_dir():
        for entry in sorted(plugins_dir.iterdir()):
            if (not entry.is_dir() or is_ignored_dir_name(entry.name)
                    or _plugin_dir(entry.name, installed=True) is None):
                continue
            manifest_path = entry / 'manifest.json'
            schema_path = entry / 'config_schema.json'
            if not manifest_path.exists():
                continue
            try:
                manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
                described = describe_elements(
                    json.loads(schema_path.read_text(encoding='utf-8')) if schema_path.exists() else {})
            except (OSError, ValueError) as exc:
                logger.warning('layout editor: skipping %s (%s)', entry.name, exc)
                continue
            count = len(set(described['style']) | set(described['layout']))
            out.append({
                'id': entry.name,
                'name': manifest.get('name', entry.name),
                'elements': count,
                'auto': not count,
                'has_fixtures': (entry / 'test' / 'harness.json').exists(),
            })
    return jsonify({'status': 'ok', 'plugins': out,
                    'panel': {'width': width, 'height': height}})


def _locate_targets(value):
    """``[[kind, key], ...]`` (validated) or None. Keys are schema names, or
    for ``auto`` the names auto_elements.py gives."""
    from src.plugin_system.auto_elements import valid_key

    if not isinstance(value, list):
        return None
    out = []
    for item in value[:40]:
        if not (isinstance(item, list) and len(item) == 2 and isinstance(item[1], str)):
            continue
        if (item[0] in ('style', 'layout') and _PYTHON_IDENT_RE.match(item[1])
                or item[0] == 'auto' and valid_key(item[1])):
            out.append([item[0], item[1]])
    return out or None


@composer_bp.route('/api/layout/<plugin_id>/render', methods=['POST'])
def layout_render(plugin_id):
    """Render one screen of an installed plugin with unsaved customization."""
    plugin_dir = _plugin_dir(plugin_id, installed=True)
    if plugin_dir is None:
        return jsonify({'status': 'error', 'message': 'Invalid plugin ID'}), 400
    if not (plugin_dir / 'manifest.json').exists():
        return jsonify({'status': 'error', 'message': 'Plugin not found'}), 404

    data = request.get_json(silent=True) or {}
    customization = data.get('customization') or {}
    if not isinstance(customization, dict):
        return jsonify({'status': 'error', 'message': 'customization must be an object'}), 400
    mode = data.get('mode')
    if mode is not None and not (isinstance(mode, str) and _LAYOUT_MODE_RE.match(mode)):
        return jsonify({'status': 'error', 'message': 'Invalid mode'}), 400
    panel_w, panel_h = _panel_size()
    width = _safe_int(data.get('width'), panel_w, 1, _LAYOUT_MAX_DIM)
    height = _safe_int(data.get('height'), panel_h, 1, _LAYOUT_MAX_DIM)

    job = {
        'plugin_id': plugin_id,
        'plugin_dir': str(plugin_dir),
        'width': width,
        'height': height,
        'mode': mode,
        'customization': customization,
        'user_config': _saved_plugin_config(plugin_id),
        'probe': bool(data.get('probe')),
        'locate': _locate_targets(data.get('locate')),
        'fixtures': data.get('fixtures', True) is not False,
    }
    root = Path(composer_bp.project_root or Path(__file__).resolve().parents[2])
    env = dict(os.environ, EMULATOR='true', PYTHONPATH=str(root))
    if not _LAYOUT_RENDER_LOCK.acquire(timeout=_LAYOUT_RENDER_TIMEOUT_S):
        return jsonify({'status': 'error', 'message': 'Another preview is still rendering'}), 503
    try:
        # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit, python.flask.security.injection.subprocess-injection.subprocess-injection -- the argv is fixed (this interpreter, a fixed module); request data goes only to the child's stdin as JSON, never into argv or a shell.
        proc = subprocess.run(  # nosec B603 - fixed argv; the request travels on stdin  # nosemgrep
            [sys.executable, '-m', 'src.plugin_system.layout_preview'],
            input=json.dumps(job), capture_output=True, text=True,
            cwd=str(root), env=env, timeout=_LAYOUT_RENDER_TIMEOUT_S, check=False,
        )
    except subprocess.TimeoutExpired:
        logger.warning('layout editor: render of %s timed out', plugin_id)
        return jsonify({'status': 'error', 'message': 'The plugin took too long to render'}), 504
    finally:
        _LAYOUT_RENDER_LOCK.release()

    try:
        result = json.loads(proc.stdout or '{}')
    except ValueError:
        result = {}
    if result.get('status') != 'success':
        logger.warning('layout editor: render of %s failed: %s | %s', plugin_id,
                       result.get('message'), (proc.stderr or '')[-2000:])
        return jsonify({'status': 'error',
                        'message': 'The plugin could not be rendered. See the web service log.'}), 502
    return jsonify(result)


# ── Saved layouts ─────────────────────────────────────────────────────────────
#
# Named customization blocks: the plugin's default, presets a plugin ships in
# <plugin>/layouts/, and the user's own in config/layouts/<plugin>/. Loading
# one returns a full customization block for the editor to preview and save
# through the normal config save; nothing here writes config.json.
# See src/plugin_system/layouts.py.

def _layouts_root() -> Path:
    cfg_path = getattr(composer_bp.config_manager, 'config_path', None) if composer_bp.config_manager else None
    root = Path(composer_bp.project_root or Path(__file__).resolve().parents[2])
    if cfg_path:
        p = Path(cfg_path)
        return (p if p.is_absolute() else root / p).parent / 'layouts'
    return root / 'config' / 'layouts'


def _layout_context(plugin_id):
    """(plugin_dir, elements) or an error response."""
    from src.plugin_system import layouts as L

    plugin_dir = _plugin_dir(plugin_id, installed=True)
    if plugin_dir is None:
        return None, (jsonify({'status': 'error', 'message': 'Invalid plugin ID'}), 400)
    if not (plugin_dir / 'manifest.json').exists():
        return None, (jsonify({'status': 'error', 'message': 'Plugin not found'}), 404)
    try:
        elements = L.elements_for(plugin_dir)
    except (OSError, ValueError):
        return None, (jsonify({'status': 'error', 'message': 'Unreadable config schema'}), 500)
    return (plugin_dir, elements), None


def _plugin_version(plugin_dir: Path) -> str:
    try:
        return str(json.loads((plugin_dir / 'manifest.json').read_text(encoding='utf-8')).get('version', ''))
    except (OSError, ValueError):
        return ''


def _ready_to_apply(plugin_id, doc, elements, notes):
    """The editor's view of a layout, scaled to this panel: the full block,
    and ``changes``, just the fields that differ from the stored config."""
    from src.plugin_system import layouts as L

    panel = list(_panel_size())
    scaled, scale_notes = L.scale(doc['customization'], elements, doc.get('panel'), panel)
    stored = _saved_plugin_config(plugin_id).get('customization')
    return {
        'status': 'success',
        'layout': {k: doc.get(k) for k in ('name', 'description', 'panel', 'plugin_version', 'created')},
        'customization': L.materialize(scaled, elements),
        'changes': L.changes_from(stored, scaled, elements),
        'panel': panel,
        'notes': notes + scale_notes,
    }


@composer_bp.route('/api/layout/<plugin_id>/layouts')
def layout_list(plugin_id):
    from src.plugin_system import layouts as L

    ctx, err = _layout_context(plugin_id)
    if err:
        return err
    plugin_dir, elements = ctx
    root, panel = _layouts_root(), list(_panel_size())
    stored = _saved_plugin_config(plugin_id).get('customization')
    return jsonify({'status': 'success', 'panel': panel,
                    'layouts': L.list_layouts(plugin_id, plugin_dir, root, elements),
                    'active': L.active_layout(stored, plugin_id, plugin_dir, root, elements, panel)})


@composer_bp.route('/api/layout/<plugin_id>/layouts/<source>/<slug>')
def layout_get(plugin_id, source, slug):
    from src.plugin_system import layouts as L

    ctx, err = _layout_context(plugin_id)
    if err:
        return err
    plugin_dir, elements = ctx
    try:
        doc, notes = L.load_layout(source, slug, plugin_id, plugin_dir, _layouts_root(), elements)
    except L.LayoutError as exc:
        return jsonify({'status': 'error', 'message': exc.user_message}), 404
    return jsonify(_ready_to_apply(plugin_id, doc, elements, notes))


@composer_bp.route('/api/layout/<plugin_id>/layouts', methods=['POST'])
def layout_save(plugin_id):
    """Save (or with export=true just build) a layout from the editor's values."""
    from src.plugin_system import layouts as L

    ctx, err = _layout_context(plugin_id)
    if err:
        return err
    plugin_dir, elements = ctx
    data = request.get_json(silent=True) or {}
    try:
        customization, _dropped = L.sanitize(data.get('customization'), elements)
        doc = L.build_document(data.get('name'), plugin_id, _plugin_version(plugin_dir),
                               list(_panel_size()), customization, data.get('description', ''))
        if data.get('export'):
            return jsonify({'status': 'success', 'document': doc})
        slug = L.save_layout(doc, plugin_id, _layouts_root(), overwrite=bool(data.get('overwrite')))
    except FileExistsError:
        return jsonify({'status': 'exists', 'message': 'A layout with that name already exists.'}), 409
    except L.LayoutError as exc:
        return jsonify({'status': 'error', 'message': exc.user_message}), 400
    except OSError as exc:
        logger.error('layout editor: could not save layout for %s: %s', plugin_id, exc)
        return jsonify({'status': 'error', 'message': 'Could not write the layout file'}), 500
    return jsonify({'status': 'success', 'id': f'user/{slug}', 'name': doc['name']})


@composer_bp.route('/api/layout/<plugin_id>/layouts/import', methods=['POST'])
def layout_import(plugin_id):
    """Validate a layout file; with save=true also keep it as a user layout."""
    from src.plugin_system import layouts as L

    ctx, err = _layout_context(plugin_id)
    if err:
        return err
    plugin_dir, elements = ctx
    data = request.get_json(silent=True) or {}
    try:
        doc, notes = L.parse_document(data.get('document'), plugin_id, elements)
        result = _ready_to_apply(plugin_id, doc, elements, notes)
        if data.get('save'):
            slug = L.save_layout(doc, plugin_id, _layouts_root(), overwrite=bool(data.get('overwrite')))
            result['id'] = f'user/{slug}'
    except FileExistsError:
        return jsonify({'status': 'exists', 'message': 'A layout with that name already exists.'}), 409
    except L.LayoutError as exc:
        return jsonify({'status': 'error', 'message': exc.user_message}), 400
    except OSError as exc:
        logger.error('layout editor: could not import layout for %s: %s', plugin_id, exc)
        return jsonify({'status': 'error', 'message': 'Could not write the layout file'}), 500
    return jsonify(result)


@composer_bp.route('/api/layout/<plugin_id>/layouts/user/<slug>', methods=['DELETE'])
def layout_delete(plugin_id, slug):
    from src.plugin_system import layouts as L

    ctx, err = _layout_context(plugin_id)
    if err:
        return err
    if not L.delete_layout(slug, plugin_id, _layouts_root()):
        return jsonify({'status': 'error', 'message': 'No such layout.'}), 404
    return jsonify({'status': 'success'})
