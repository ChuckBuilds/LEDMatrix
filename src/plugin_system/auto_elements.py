"""PROTOTYPE: find and adjust a plugin's text and images without its help.

A plugin that declares no ``customization`` elements still draws through a few
Pillow calls. Inside :func:`capture`, those calls are intercepted, each one is
traced back to the plugin source line responsible, and that place in the code
becomes an element that can be moved, recoloured or hidden.

Elements are named from the source, not from drawing order::

    draw.text((x, y), time_str, ...)   in _draw_clock  ->  "draw_clock.time"

so adding or reordering other draws does not re-point a saved setting. A helper
that draws whatever text it is handed (``_draw_text_with_outline(draw, text,
...)``) is seen through: the element belongs to the helper's caller. Everything
one line draws in a loop is one element.

Limits: shapes are not elements; a plugin that sets pixels itself is invisible;
renaming the variable or the method renames the element.

Only the preview subprocess uses this. It patches Pillow for the whole
process, so it must not be used in the web server or, as written, on a panel.
"""

from __future__ import annotations

import ast
import contextlib
import re
import sys
import threading
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

_FILLER = {'str', 'text', 'txt', 'string', 'label', 'img', 'image', 'self', 'get',
           'format', 'strftime', 'upper', 'lower', 'strip', 'f', 'surf'}


def _words(node: Optional[ast.AST]) -> List[str]:
    """The naming words in an expression, in source order."""
    out: List[str] = []
    for n in ast.walk(node) if node is not None else ():
        raw = (n.id if isinstance(n, ast.Name) else n.attr if isinstance(n, ast.Attribute)
               else n.value if isinstance(n, ast.Constant) and isinstance(n.value, str) else '')
        for w in re.findall(r'[A-Za-z]+|\d+', raw):
            if w.lower() not in out:
                out.append(w.lower())
    return out


def _slug(node: Optional[ast.AST], fallback: str) -> str:
    words = _words(node)
    useful = [w for w in words if w not in _FILLER and not w.isdigit()] or words
    return '_'.join(useful[:3]) or fallback


class _Source:
    """The calls in one plugin file, addressable by position."""

    def __init__(self, path: Path):
        self.calls: Dict[Tuple[int, int, int, int], Tuple[ast.Call, Any]] = {}
        tree = ast.parse(path.read_text(encoding='utf-8'))
        self._visit(tree, None)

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
        # Python < 3.11 has line numbers only: the widest call on the line.
        on_line = [(k, v) for k, v in self.calls.items() if k[0] <= frame.f_lineno <= k[1]]
        return max(on_line, key=lambda kv: kv[0][0])[1] if on_line else (None, None)


def _params(func: Any) -> List[str]:
    if func is None:
        return []
    return [a.arg for a in func.args.posonlyargs + func.args.args + func.args.kwonlyargs]


def _argument(call: ast.Call, name: str, index: int) -> Optional[ast.AST]:
    for kw in call.keywords:
        if kw.arg == name:
            return kw.value
    return call.args[index] if 0 <= index < len(call.args) else None


class Capture:
    """Elements seen during one render, and the overrides applied to them.

    ``overrides`` is ``{key: {"x_offset", "y_offset", "text_color", "visible"}}``;
    the key ``"*"`` applies to every element.
    """

    def __init__(self, plugin_dir: Path, overrides: Optional[Dict[str, Dict[str, Any]]] = None):
        self.root = str(Path(plugin_dir).resolve())
        self.overrides = overrides or {}
        self.elements: Dict[str, Dict[str, Any]] = {}
        self._sources: Dict[str, Optional[_Source]] = {}
        self._keys: Dict[Tuple, str] = {}
        self._busy = threading.local()

    # -- naming --------------------------------------------------------------

    def _source(self, filename: str) -> Optional[_Source]:
        if filename not in self._sources:
            try:
                self._sources[filename] = _Source(Path(filename))
            except (OSError, SyntaxError, ValueError):
                self._sources[filename] = None
        return self._sources[filename]

    def _in_plugin(self, frame) -> bool:
        return str(Path(frame.f_code.co_filename).resolve()).startswith(self.root)

    def _attribute(self, frame, kind: str) -> Optional[str]:
        """The element key for the draw happening below ``frame``."""
        while frame is not None and not self._in_plugin(frame):
            frame = frame.f_back
        if frame is None:
            return None  # core's own drawing, not the plugin's
        source = self._source(frame.f_code.co_filename)
        call, func = source.at(frame) if source else (None, None)
        if call is None:
            return self._name(frame, None, None, kind)
        attr = getattr(call.func, 'attr', getattr(call.func, 'id', ''))
        if kind == 'text':
            # ImageDraw.text(xy, text); draw_text(text, ...); draw_bdf_text(draw, text).
            expr = _argument(call, 'text', 1 if attr in ('text', 'multiline_text',
                                                         'draw_bdf_text', '_draw_text') else 0)
        else:
            expr = _argument(call, 'im', 0)
        # See through helpers that draw what they are handed.
        while isinstance(expr, ast.Name) and func is not None and expr.id in _params(func):
            caller = frame.f_back
            if caller is None or not self._in_plugin(caller):
                break
            source = self._source(caller.f_code.co_filename)
            up_call, up_func = source.at(caller) if source else (None, None)
            if up_call is None:
                break
            params = _params(func)
            index = params.index(expr.id)
            if params[0] in ('self', 'cls') and isinstance(up_call.func, ast.Attribute):
                index -= 1
            up_expr = _argument(up_call, expr.id, index)
            if up_expr is None:
                break
            frame, call, func, expr = caller, up_call, up_func, up_expr
        return self._name(frame, call, expr, kind)

    def _name(self, frame, call, expr, kind: str) -> str:
        site = (frame.f_code.co_filename, frame.f_code.co_name,
                (call.lineno, call.col_offset) if call is not None else frame.f_lineno, kind)
        if site not in self._keys:
            self._keys[site] = f"{frame.f_code.co_name.strip('_')}.{_slug(expr, kind)}"
        # Two lines drawing the same thing in one method (the branches of an
        # if, usually) share a key, and so are adjusted together.
        return self._keys[site]

    def draw(self, kind: str, text: Any, frame) -> Optional[Dict[str, Any]]:
        """Record a draw; the override for it, or None to leave it alone."""
        key = self._attribute(frame, kind)
        if key is None:
            return None
        seen = self.elements.setdefault(key, {'kind': kind, 'samples': [], 'draws': 0})
        seen['draws'] += 1
        if text and str(text) not in seen['samples'] and len(seen['samples']) < 4:
            seen['samples'].append(str(text))
        return {**self.overrides.get('*', {}), **self.overrides.get(key, {})} or None

    @contextlib.contextmanager
    def outermost(self) -> Iterator[bool]:
        """False inside a draw already being handled (draw_text -> text)."""
        if getattr(self._busy, 'on', False):
            yield False
            return
        self._busy.on = True
        try:
            yield True
        finally:
            self._busy.on = False


def _is_dark(fill: Any) -> bool:
    """Black is an outline or a shadow: a new text colour must not fill it."""
    if fill is None:
        return False
    if isinstance(fill, (tuple, list)):
        return not any(fill[:3])
    return fill in (0, 'black', '#000', '#000000')


@contextlib.contextmanager
def capture(plugin_dir: Path, overrides: Optional[Dict[str, Dict[str, Any]]] = None
            ) -> Iterator[Capture]:
    """Intercept the text and images drawn by the plugin in ``plugin_dir``."""
    from PIL import Image, ImageDraw

    from src.common import bdf_font

    cap = Capture(plugin_dir, overrides)
    real_text = ImageDraw.ImageDraw.text
    real_paste = Image.Image.paste
    real_alpha = Image.Image.alpha_composite
    real_bdf = bdf_font.draw_bdf_text

    def moved(xy, o):
        return (xy[0] + int(o.get('x_offset') or 0), xy[1] + int(o.get('y_offset') or 0))

    def recolored(fill, o):
        color = o.get('text_color')
        return tuple(color) if color and not _is_dark(fill) else fill

    def text(self, xy, text, fill=None, *args, **kwargs):
        with cap.outermost() as outer:
            o = cap.draw('text', text, sys._getframe(1)) if outer else None
            if o:
                if o.get('visible') is False:
                    return None
                xy, fill = moved(xy, o), recolored(fill, o)
            return real_text(self, xy, text, fill, *args, **kwargs)

    def bdf(draw, text, x, y, face, color=(255, 255, 255), *args, **kwargs):
        with cap.outermost() as outer:
            o = cap.draw('text', text, sys._getframe(1)) if outer else None
            if o:
                if o.get('visible') is False:
                    return None
                (x, y), color = moved((x, y), o), recolored(color, o)
            return real_bdf(draw, text, x, y, face, color, *args, **kwargs)

    def composes(dest, im, box) -> bool:
        """Copying a finished frame about, rather than drawing a picture."""
        return (not isinstance(im, Image.Image)
                or im.width >= dest.width and im.height >= dest.height
                or im.height >= dest.height and im.width >= 64)

    def paste(self, im, box=None, mask=None):
        with cap.outermost() as outer:
            if outer and not composes(self, im, box) and (box is None or len(box) in (2, 4)):
                o = cap.draw('image', None, sys._getframe(1))
                if o:
                    if o.get('visible') is False:
                        return None
                    box = moved((box or (0, 0))[:2], o)
            return real_paste(self, im, box, mask)

    def alpha(self, im, dest=(0, 0), source=(0, 0)):
        with cap.outermost() as outer:
            if outer and not composes(self, im, dest):
                o = cap.draw('image', None, sys._getframe(1))
                if o:
                    if o.get('visible') is False:
                        return None
                    # alpha_composite refuses a negative destination.
                    dest = tuple(max(0, v) for v in moved(dest, o))
            return real_alpha(self, im, dest, source)

    holders = [m for m in list(sys.modules.values())
               if getattr(m, 'draw_bdf_text', None) is real_bdf]
    ImageDraw.ImageDraw.text = text
    Image.Image.paste = paste
    Image.Image.alpha_composite = alpha
    for m in holders:
        m.draw_bdf_text = bdf
    try:
        yield cap
    finally:
        ImageDraw.ImageDraw.text = real_text
        Image.Image.paste = real_paste
        Image.Image.alpha_composite = real_alpha
        for m in list(sys.modules.values()):
            if getattr(m, 'draw_bdf_text', None) is bdf:
                m.draw_bdf_text = real_bdf
