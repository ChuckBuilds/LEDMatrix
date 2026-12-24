"""Find and adjust a plugin's text and images without its help.

A plugin that declares no movable ``customization`` elements still draws through a few
Pillow calls. Those calls are intercepted, each one is traced back to the
plugin source line responsible, and that place in the code becomes an element
that can be moved, recoloured or hidden. The values live in the plugin's
config under ``customization.auto``::

    "customization": {"auto": {"display.cd_name": {"y_offset": -3}}}

Elements are named from the source, not from drawing order::

    draw.text((x, y), time_str, ...)   in _draw_clock  ->  "draw_clock.time"

so adding or reordering other draws does not re-point a saved setting. A helper
that draws whatever text it is handed (``_draw_text_with_outline(draw, text,
...)``) is seen through: the element belongs to the helper's caller. Everything
one line draws in a loop is one element.

Two users:

* the layout editor's preview process records what a render draws
  (:func:`capture`);
* the display service applies saved values (:func:`configure`, called when a
  plugin loads and when its config changes).

Pillow is only patched while at least one plugin needs it, and a patched call
acts only when plugin code configured here is on the stack, so other plugins
and core's own drawing are unaffected. A failure in here draws the original.

Limits: shapes are not elements; a plugin that sets pixels itself is
invisible; renaming the variable or the method renames the element. Plugins
that declare layout elements (docs/PLUGIN_ELEMENT_STYLING.md) do not use this;
ones that only declare text styles use both.
"""

from __future__ import annotations

import ast
import contextlib
import logging
import re
import sys
import threading
from pathlib import Path
from typing import Any, Dict, Iterator, List, NamedTuple, Optional, Tuple

logger = logging.getLogger(__name__)

#: What can be set on an auto element, as config-schema properties.
AUTO_FIELDS: Dict[str, Dict[str, Any]] = {
    'x_offset': {'type': 'integer', 'default': 0},
    'y_offset': {'type': 'integer', 'default': 0},
    'text_color': {'type': 'array'},
    'visible': {'type': 'boolean', 'default': True},
}
MAX_KEYS = 200
OFFSET_LIMIT = 512
# How far up the stack to look for plugin code. Core helpers between the
# plugin and Pillow are a few calls deep.
_MAX_DEPTH = 12

_KEY_RE = re.compile(r'\A[A-Za-z0-9_]{1,80}\.[A-Za-z0-9_]{1,80}\Z')
_FILLER = {'str', 'text', 'txt', 'string', 'label', 'img', 'image', 'self', 'get',
           'format', 'strftime', 'upper', 'lower', 'strip', 'f', 'surf'}


def valid_key(key: Any) -> bool:
    return isinstance(key, str) and bool(_KEY_RE.match(key))


def clean(block: Any) -> Dict[str, Dict[str, Any]]:
    """The usable part of a ``customization.auto`` block, minus no-ops."""
    out: Dict[str, Dict[str, Any]] = {}
    for key, fields in (block.items() if isinstance(block, dict) else ()):
        if not valid_key(key) or not isinstance(fields, dict) or len(out) >= MAX_KEYS:
            continue
        o: Dict[str, Any] = {}
        for axis in ('x_offset', 'y_offset'):
            v = fields.get(axis)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and v and abs(v) <= OFFSET_LIMIT:
                o[axis] = int(v)
        color = fields.get('text_color')
        if (isinstance(color, (list, tuple)) and len(color) == 3
                and all(isinstance(c, int) and 0 <= c <= 255 for c in color)):
            o['text_color'] = tuple(color)
        if fields.get('visible') is False:
            o['visible'] = False
        if o:
            out[key] = o
    return out


# ── Naming ───────────────────────────────────────────────────────────────────

def _slug(node: Optional[ast.AST], fallback: str) -> str:
    words: List[str] = []
    for n in ast.walk(node) if node is not None else ():
        raw = (n.id if isinstance(n, ast.Name) else n.attr if isinstance(n, ast.Attribute)
               else n.value if isinstance(n, ast.Constant) and isinstance(n.value, str) else '')
        for w in re.findall(r'[A-Za-z]+|\d+', raw):
            if w.lower() not in words:
                words.append(w.lower())
    useful = [w for w in words if w not in _FILLER and not w.isdigit()] or words
    return '_'.join(useful[:3])[:80] or fallback


class _Source:
    """The calls in one plugin file, addressable by position."""

    def __init__(self, path: Path):
        self.calls: Dict[Tuple, Tuple[ast.Call, Any]] = {}
        self._visit(ast.parse(path.read_text(encoding='utf-8')), None)

    def _visit(self, node: ast.AST, func: Any) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            func = node
        elif isinstance(node, ast.Call):
            self.calls[(node.lineno, node.end_lineno, node.col_offset,
                        node.end_col_offset)] = (node, func)
        for child in ast.iter_child_nodes(node):
            self._visit(child, func)

    def at(self, frame) -> Tuple[Optional[ast.Call], Any]:
        positions = getattr(frame.f_code, 'co_positions', None)
        if positions is not None:
            for i, pos in enumerate(positions()):
                if i == frame.f_lasti // 2:
                    return self.calls.get(pos, (None, None))
        # Python < 3.11 has line numbers only: the last call to start there.
        on_line = [(k, v) for k, v in self.calls.items() if k[0] <= frame.f_lineno <= k[1]]
        return max(on_line, key=lambda kv: kv[0][0])[1] if on_line else (None, None)


class _Param(NamedTuple):
    """The drawn value is this parameter of the enclosing function."""
    name: str
    index: int
    method: bool


class _Step(NamedTuple):
    key: str
    param: Optional[_Param]


def _argument(call: ast.Call, name: str, index: int) -> Optional[ast.AST]:
    for kw in call.keywords:
        if kw.arg == name:
            return kw.value
    return call.args[index] if 0 <= index < len(call.args) else None


def _as_param(expr: Optional[ast.AST], func: Any) -> Optional[_Param]:
    if not isinstance(expr, ast.Name) or func is None:
        return None
    params = [a.arg for a in func.args.posonlyargs + func.args.args + func.args.kwonlyargs]
    if expr.id not in params:
        return None
    return _Param(expr.id, params.index(expr.id), params[0] in ('self', 'cls'))


class Capture:
    """One plugin's elements: what was drawn, and what to change about it.

    ``overrides`` is ``{key: {"x_offset", "y_offset", "text_color", "visible"}}``;
    the key ``"*"`` applies to every element.
    """

    def __init__(self, plugin_dir: Path, overrides: Optional[Dict[str, Dict[str, Any]]] = None,
                 record: bool = True):
        self.root = str(Path(plugin_dir).resolve()) + '/'
        self.overrides = overrides or {}
        self.record = record
        self.elements: Dict[str, Dict[str, Any]] = {}
        self._sources: Dict[str, Optional[_Source]] = {}
        # Keyed by id(code), holding the code so the id stays its own. Code
        # objects compare by value, which would mix up identical functions.
        self._steps: Dict[Tuple, Tuple[Any, Optional[_Step]]] = {}

    def _source(self, filename: str) -> Optional[_Source]:
        if filename not in self._sources:
            try:
                self._sources[filename] = _Source(Path(filename))
            except (OSError, SyntaxError, ValueError):
                self._sources[filename] = None
        return self._sources[filename]

    def _step(self, frame, kind: str, param: Optional[_Param]) -> Optional[_Step]:
        memo = (id(frame.f_code), frame.f_lasti, kind, param)
        found = self._steps.get(memo)
        if found is None:
            found = (frame.f_code, self._analyse(frame, kind, param))
            self._steps[memo] = found
        return found[1]

    def _analyse(self, frame, kind: str, param: Optional[_Param]) -> Optional[_Step]:
        source = self._source(frame.f_code.co_filename)
        call, func = source.at(frame) if source else (None, None)
        if param is not None:
            if call is None:
                return None
            index = param.index - (param.method and isinstance(call.func, ast.Attribute))
            expr = _argument(call, param.name, index)
            if expr is None:
                return None
        elif call is None:
            expr = None
        elif kind == 'text':
            # ImageDraw.text(xy, text); draw_text(text, ...); draw_bdf_text(draw, text).
            attr = getattr(call.func, 'attr', getattr(call.func, 'id', ''))
            expr = _argument(call, 'text', 1 if attr in (
                'text', 'multiline_text', 'draw_bdf_text', '_draw_text') else 0)
        else:
            expr = _argument(call, 'im', 0)
        name = re.sub(r'\W', '', frame.f_code.co_name).strip('_')[:80] or 'module'
        # Two lines drawing the same thing in one method (the branches of an
        # if, usually) share a key, and so are adjusted together.
        return _Step(f'{name}.{_slug(expr, kind)}', _as_param(expr, func))

    def key_for(self, frame, kind: str) -> str:
        """The element drawn by the plugin code in ``frame``."""
        step = self._step(frame, kind, None)
        while step.param is not None:
            caller = frame.f_back
            if caller is None or _owner(caller.f_code) is not self:
                break
            above = self._step(caller, kind, step.param)
            if above is None:
                break
            frame, step = caller, above
        return step.key

    def note(self, kind: str, text: Any, frame) -> Optional[Dict[str, Any]]:
        """Record a draw; the override for it, or None to leave it alone."""
        key = self.key_for(frame, kind)
        if self.record:
            seen = self.elements.setdefault(key, {'kind': kind, 'samples': [], 'draws': 0})
            seen['draws'] += 1
            text = str(text).strip() if text is not None else ''
            if text and text not in seen['samples'] and len(seen['samples']) < 4:
                seen['samples'].append(text[:60])
        every = self.overrides.get('*')
        own = self.overrides.get(key)
        return {**every, **(own or {})} if every else own


# ── The hook ─────────────────────────────────────────────────────────────────

_lock = threading.RLock()
_captures: List[Capture] = []
_live: Dict[str, Capture] = {}
_owners: Dict[int, Tuple[Any, Optional[Capture]]] = {}
_busy = threading.local()
_originals: Dict[str, Any] = {}
_warned = False


def _owner(code) -> Optional[Capture]:
    """The capture whose plugin this code belongs to."""
    found = _owners.get(id(code))
    if found is None or found[0] is not code:
        try:
            filename = str(Path(code.co_filename).resolve())
        except (OSError, ValueError, RuntimeError):
            filename = ''
        found = (code, next((c for c in _captures if filename.startswith(c.root)), None))
        _owners[id(code)] = found
    return found[1]


def _override(kind: str, text: Any) -> Optional[Dict[str, Any]]:
    """What to change about the draw two frames up. Never raises."""
    global _warned
    try:
        frame = sys._getframe(2)  # pylint: disable=protected-access
        for _ in range(_MAX_DEPTH):
            if frame is None:
                return None
            cap = _owner(frame.f_code)
            if cap is not None:
                return cap.note(kind, text, frame)
            frame = frame.f_back
    except Exception:  # noqa: BLE001 - a display must draw whatever happens here
        if not _warned:
            _warned = True
            logger.warning('auto elements: could not identify a draw; drawing it unchanged',
                           exc_info=True)
    return None


def _is_dark(fill: Any) -> bool:
    """Black is an outline or a shadow: a new text colour must not fill it."""
    if isinstance(fill, (tuple, list)):
        return not any(fill[:3])
    return fill is not None and fill in (0, 'black', '#000', '#000000')


def _moved(xy, o):
    return (xy[0] + o.get('x_offset', 0), xy[1] + o.get('y_offset', 0))


def _recolored(fill, o, mode='RGB'):
    color = o.get('text_color')
    if not color or _is_dark(fill) or mode not in ('RGB', 'RGBA'):
        return fill  # a mask or greyscale surface: its values are not colours
    return tuple(color)


def _is_frame(dest, im) -> bool:
    """Copying a finished frame or strip about, rather than drawing a picture."""
    return im.height >= dest.height and (im.width >= dest.width or im.width >= 64)


def _install() -> None:
    from PIL import Image, ImageDraw

    from src.common import bdf_font

    if _originals:
        return
    real_text = ImageDraw.ImageDraw.text
    real_paste = Image.Image.paste
    real_alpha = Image.Image.alpha_composite
    real_bdf = bdf_font.draw_bdf_text

    # Only the outermost draw is an element: draw_text() calls text(), and
    # Pillow's own text() can paste.
    def text(self, xy, text, fill=None, *args, **kwargs):
        if getattr(_busy, 'on', False):
            return real_text(self, xy, text, fill, *args, **kwargs)
        o = _override('text', text)
        if o:
            if o.get('visible') is False:
                return None
            xy, fill = _moved(xy, o), _recolored(fill, o, self.mode)
        _busy.on = True
        try:
            return real_text(self, xy, text, fill, *args, **kwargs)
        finally:
            _busy.on = False

    def draw_bdf_text(draw, text, x, y, face, color=(255, 255, 255), *args, **kwargs):
        if getattr(_busy, 'on', False):
            return real_bdf(draw, text, x, y, face, color, *args, **kwargs)
        o = _override('text', text)
        if o:
            if o.get('visible') is False:
                return None
            (x, y), color = _moved((x, y), o), _recolored(color, o)
        _busy.on = True
        try:
            return real_bdf(draw, text, x, y, face, color, *args, **kwargs)
        finally:
            _busy.on = False

    def paste(self, im, box=None, mask=None):
        if (not getattr(_busy, 'on', False) and isinstance(im, Image.Image)
                and not _is_frame(self, im) and (box is None or len(box) in (2, 4))):
            o = _override('image', None)
            if o:
                if o.get('visible') is False:
                    return None
                box = _moved((box or (0, 0))[:2], o)
        return real_paste(self, im, box, mask)

    def alpha_composite(self, im, dest=(0, 0), source=(0, 0)):
        if not getattr(_busy, 'on', False) and not _is_frame(self, im):
            o = _override('image', None)
            if o:
                if o.get('visible') is False:
                    return None
                x, y = _moved(dest, o)
                # Pillow refuses a negative destination; crop instead.
                source = (source[0] + max(0, -x), source[1] + max(0, -y), *source[2:])
                if source[0] >= im.width or source[1] >= im.height or x >= self.width or y >= self.height:
                    return None
                dest = (max(0, x), max(0, y))
        return real_alpha(self, im, dest, source)

    _originals.update(text=real_text, paste=real_paste, alpha=real_alpha,
                      bdf=real_bdf, bdf_hook=draw_bdf_text)
    ImageDraw.ImageDraw.text = text
    Image.Image.paste = paste
    Image.Image.alpha_composite = alpha_composite
    _swap_bdf(real_bdf, draw_bdf_text)


def _swap_bdf(old, new) -> None:
    """Modules hold draw_bdf_text by name (``from ... import``)."""
    for module in list(sys.modules.values()):
        if getattr(module, '__dict__', {}).get('draw_bdf_text') is old:
            module.draw_bdf_text = new


def _uninstall() -> None:
    from PIL import Image, ImageDraw

    if not _originals:
        return
    ImageDraw.ImageDraw.text = _originals['text']
    Image.Image.paste = _originals['paste']
    Image.Image.alpha_composite = _originals['alpha']
    _swap_bdf(_originals['bdf_hook'], _originals['bdf'])
    _originals.clear()


def _changed() -> None:
    _owners.clear()
    if _captures:
        _install()
    else:
        _uninstall()


def _add(cap: Capture) -> None:
    with _lock:
        _captures.append(cap)
        _changed()


def _remove(cap: Capture) -> None:
    with _lock:
        if cap in _captures:
            _captures.remove(cap)
        _changed()


@contextlib.contextmanager
def capture(plugin_dir: Path, overrides: Optional[Dict[str, Dict[str, Any]]] = None
            ) -> Iterator[Capture]:
    """Record (and adjust) what the plugin in ``plugin_dir`` draws."""
    cap = Capture(plugin_dir, overrides)
    _add(cap)
    try:
        yield cap
    finally:
        _remove(cap)


def configure(plugin_id: str, plugin_dir: Optional[Path], config: Any, schema: Any = None,
              fresh: bool = False) -> bool:
    """Apply a plugin's saved ``customization.auto`` to what it draws from now on.

    Call before the plugin is constructed and before it is told of a config
    change. ``fresh`` when (re)loading: its source files may have changed, so
    nothing learned about them is kept. True if there is anything to apply.
    """
    custom = config.get('customization') if isinstance(config, dict) else None
    overrides = clean(custom.get('auto')) if isinstance(custom, dict) else {}
    if overrides and declares_layout(schema):
        overrides = {}
    with _lock:
        current = _live.get(plugin_id)
        if current is not None and not fresh and overrides and plugin_dir is not None \
                and current.root == str(Path(plugin_dir).resolve()) + '/':
            current.overrides = overrides  # one assignment: safe mid-draw
            return True
        if current is not None:
            del _live[plugin_id]
            _remove(current)
        if overrides and plugin_dir is not None:
            _live[plugin_id] = Capture(plugin_dir, overrides, record=False)
            _add(_live[plugin_id])
            return True
    return False


def declares_layout(schema: Any) -> bool:
    """True for a plugin with movable elements of its own, used instead.

    Text styles alone (a font, a colour) do not count: nothing in such a
    plugin could be moved, which is what most people open the editor for.
    """
    from src.plugin_system.layout_preview import describe_elements

    if not isinstance(schema, dict):
        return False
    return bool(describe_elements(schema)['layout'])


# ── Describing ───────────────────────────────────────────────────────────────

def _title(key: str) -> str:
    return key.split('.', 1)[-1].replace('_', ' ').capitalize()


def describe(elements: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Captured elements for the editor, labelled by what they show.

    A person recognises the words on their display, not a variable name, so
    text is labelled with what it said.
    """
    out = {}
    for key, e in elements.items():
        if not valid_key(key):
            continue
        shown = [s if len(s) <= 16 else s[:15] + '…' for s in e['samples'][:2]]
        label = ', '.join(f'“{s}”' for s in shown)
        if label and len(e['samples']) > 2:
            label += '…'
        out[key] = {'kind': e['kind'], 'label': label or _title(key), 'name': _title(key),
                    'samples': e['samples'], 'draws': e['draws']}
    return out
