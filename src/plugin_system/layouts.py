"""Named, shareable plugin layouts.

A *layout* is data, never code: a plugin's ``customization`` block (the
per-element fonts, colours and offsets described in
docs/PLUGIN_ELEMENT_STYLING.md) with a name and the panel size it was made
for. Choosing one copies its values into ``config.json`` under
``<plugin>.customization``, so plugins read exactly the keys they read
today. That is the difference from the retired skin system (#615), which
needed a code hook no plugin implemented.

Where layouts come from:

* ``default``: the plugin as its author drew it, i.e. every declared field
  at its schema default.
* ``plugin``: presets a plugin ships in ``<plugin_dir>/layouts/*.json``.
* ``user``: saved by the user in ``config/layouts/<plugin-id>/<slug>.json``
  (included in config backups).

A layout file only ever carries fields the plugin's schema declares for its
elements; anything else is dropped when a file is read or imported, so a
shared layout cannot reach teams, API keys or any non-style setting.

Layouts made for another panel size are scaled on load: x offsets by the
width ratio, y offsets by the height ratio, font sizes by the smaller of the
two, clamped to what the schema allows. Pixel art doesn't scale perfectly,
so a scaled layout is a starting point and the editor says it was scaled.
"""

from __future__ import annotations

import json
import math
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from src.plugin_system.auto_elements import AUTO_FIELDS, MAX_KEYS, valid_key
from src.plugin_system.layout_preview import describe_elements

FORMAT_VERSION = 1
MAX_LAYOUT_BYTES = 64 * 1024
MAX_NAME_LEN = 60
MAX_LAYOUTS_PER_PLUGIN = 100
OFFSET_LIMIT = 512

_SLUG_RE = re.compile(r'\A[a-z0-9][a-z0-9-]{0,59}\Z')
_FONT_RE = re.compile(r'\A[A-Za-z0-9][A-Za-z0-9._ -]{0,99}\Z')
_ALIGNS = ('left', 'center', 'right')


class LayoutError(ValueError):
    """A layout file or request that can't be used.

    ``user_message`` is a sentence written in this module for the person in
    the editor; it is what the routes return (never ``str()`` of an
    exception), the convention web_interface/auth.py's AuthError follows.
    """

    def __init__(self, user_message: str):
        super().__init__(user_message)
        self.user_message = user_message


# ── Names ────────────────────────────────────────────────────────────────────

def slugify(name: str) -> str:
    slug = re.sub(r'[^a-z0-9]+', '-', str(name).lower()).strip('-')[:MAX_NAME_LEN].strip('-')
    if not slug or not _SLUG_RE.match(slug):
        raise LayoutError('Give the layout a name with at least one letter or number.')
    return slug


def clean_name(name: Any) -> str:
    text = re.sub(r'\s+', ' ', str(name or '')).strip()[:MAX_NAME_LEN]
    if not text:
        raise LayoutError('Give the layout a name.')
    return text


def valid_slug(slug: str) -> bool:
    return bool(_SLUG_RE.match(slug or ''))


# ── Element fields ───────────────────────────────────────────────────────────

def _fields(elements: Dict[str, Any]) -> List[Tuple[List[str], str, Dict[str, Any]]]:
    """``(path inside customization, field, schema prop)`` for every base field."""
    out = []
    for key, fields in elements['style'].items():
        for f, prop in fields.items():
            out.append(([key], f, prop))
    for key, fields in elements['layout'].items():
        for f, prop in fields.items():
            out.append((['layout', key], f, prop))
    for key in elements.get('auto') or ():
        for f, prop in AUTO_FIELDS.items():
            out.append((['auto', key], f, prop))
    return out


def _with_auto(elements: Dict[str, Any], *blocks: Any) -> Dict[str, Any]:
    """``elements`` plus the auto elements these customization blocks mention.

    Only for a plugin that declares none of its own. What it draws is known
    only by running it (auto_elements.py), so a key is accepted by its form;
    one the plugin never draws has no effect.
    """
    if elements['style'] or elements['layout']:
        return elements
    keys = dict.fromkeys(elements.get('auto') or ())
    for block in blocks:
        auto = block.get('auto') if isinstance(block, dict) else None
        keys.update(dict.fromkeys(k for k in (auto if isinstance(auto, dict) else ()) if valid_key(k)))
    return {**elements, 'auto': list(keys)[:MAX_KEYS]}


def _default(field: str, prop: Dict[str, Any]) -> Any:
    if 'default' in prop:
        return prop['default']
    if field.endswith('_offset'):
        return 0
    if field == 'scale':
        return 1.0
    return None


def _types(prop: Dict[str, Any]) -> List[str]:
    t = prop.get('type')
    return [t] if isinstance(t, str) else [x for x in (t or []) if isinstance(x, str)]


def _coerce(field: str, prop: Dict[str, Any], value: Any) -> Any:
    """``value`` as the type the schema declares, or raise LayoutError."""
    types = _types(prop)
    if isinstance(value, bool) and 'boolean' not in types:
        raise LayoutError(f'{field}: expected a number')
    if field == 'text_color' or 'array' in types:
        if (not isinstance(value, list) or len(value) != 3
                or not all(isinstance(c, int) and not isinstance(c, bool) and 0 <= c <= 255 for c in value)):
            raise LayoutError(f'{field}: expected [r, g, b]')
        return list(value)
    if 'boolean' in types:
        if not isinstance(value, bool):
            raise LayoutError(f'{field}: expected true or false')
        return value
    if field == 'align':
        if value not in _ALIGNS:
            raise LayoutError(f'{field}: expected left, center or right')
        return value
    if field == 'font' or 'string' in types:
        if not isinstance(value, str) or not _FONT_RE.match(value):
            raise LayoutError(f'{field}: not a font file name')
        return value
    if 'integer' in types or 'number' in types:
        if not isinstance(value, (int, float)) or not math.isfinite(value):
            raise LayoutError(f'{field}: expected a number')
        lo = prop.get('minimum', -OFFSET_LIMIT if field.endswith('_offset') else None)
        hi = prop.get('maximum', OFFSET_LIMIT if field.endswith('_offset') else None)
        if lo is not None:
            value = max(lo, value)
        if hi is not None:
            value = min(hi, value)
        return int(round(value)) if 'integer' in types and 'number' not in types else float(value)
    raise LayoutError(f'{field}: unsupported setting')


def _get(d: Any, path: List[str]) -> Any:
    for p in path:
        if not isinstance(d, dict) or p not in d:
            return None
        d = d[p]
    return d


def _put(d: Dict[str, Any], path: List[str], value: Any) -> None:
    for p in path[:-1]:
        d = d.setdefault(p, {})
    d[path[-1]] = value


def sanitize(customization: Any, elements: Dict[str, Any],
             minimal: bool = True) -> Tuple[Dict[str, Any], List[str]]:
    """Only the declared element fields of ``customization``, type-checked.

    With ``minimal`` (what files store), base values equal to the schema
    default and unset mode overrides are left out, so a layout records only
    what differs from the author's design and keeps tracking it when a
    plugin update changes a default. Returns ``(block, dropped)`` where
    ``dropped`` lists values that were present but unusable.
    """
    src = customization if isinstance(customization, dict) else {}
    elements = _with_auto(elements, src)
    out: Dict[str, Any] = {}
    dropped: List[str] = []
    scopes: List[Tuple[List[str], bool]] = [([], False)]
    scopes += [(['modes', m], True) for m in elements['modes']]
    for prefix, is_mode in scopes:
        for path, field, prop in _fields(elements):
            full = prefix + path + [field]
            value = _get(src, full)
            if value is None:
                continue
            try:
                value = _coerce(field, prop, value)
            except LayoutError:
                dropped.append('.'.join(full))
                continue
            if minimal and not is_mode and value == _default(field, prop):
                continue
            _put(out, full, value)
    return out, dropped


def materialize(customization: Dict[str, Any], elements: Dict[str, Any]) -> Dict[str, Any]:
    """Every declared field, ready to save over the stored block.

    The config save deep-merges, so applying a layout has to write a value
    for every field it doesn't set: the schema default for base fields (the
    resolver reads "equal to default" as "not customised") and ``None`` for
    mode overrides ("inherit").
    """
    elements = _with_auto(elements, customization)
    out: Dict[str, Any] = {}
    for path, field, prop in _fields(elements):
        value = _get(customization, path + [field])
        _put(out, path + [field], value if value is not None else _default(field, prop))
    for m in elements['modes']:
        for path, field, _prop in _fields(elements):
            _put(out, ['modes', m] + path + [field],
                 _get(customization, ['modes', m] + path + [field]))
    return out


def changes_from(stored: Any, target: Dict[str, Any], elements: Dict[str, Any]) -> Dict[str, Any]:
    """The edits that turn the stored customization into ``target``.

    Both sides are compared as full blocks (missing base fields read as
    their default, missing mode overrides as ``None``), so only fields whose
    effective value changes are returned. Saving the result through the
    deep-merging config save leaves the display showing ``target``.
    """
    elements = _with_auto(elements, stored, target)
    current = materialize(sanitize(stored, elements, minimal=False)[0], elements)
    wanted = materialize(sanitize(target, elements, minimal=False)[0], elements)
    out: Dict[str, Any] = {}
    prefixes = [[]] + [['modes', m] for m in elements['modes']]
    for prefix in prefixes:
        for path, field, _prop in _fields(elements):
            full = prefix + path + [field]
            if _get(wanted, full) != _get(current, full):
                _put(out, full, _get(wanted, full))
    return out


# ── Panel scaling ────────────────────────────────────────────────────────────

def scale(customization: Dict[str, Any], elements: Dict[str, Any],
          from_panel: Optional[List[int]], to_panel: List[int]) -> Tuple[Dict[str, Any], List[str]]:
    """Adapt a layout made for ``from_panel`` to ``to_panel``.

    Returns ``(block, notes)``. Offsets scale per axis; font sizes by the
    smaller ratio (text has to fit both ways) and are clamped to the schema's
    range. Logo ``scale`` is already relative to the panel and is kept.
    """
    if not from_panel or list(from_panel) == list(to_panel):
        return customization, []
    elements = _with_auto(elements, customization)
    fw, fh = from_panel
    tw, th = to_panel
    if fw <= 0 or fh <= 0:
        return customization, []
    sx, sy = tw / fw, th / fh
    sf = min(sx, sy)
    out = json.loads(json.dumps(customization))
    clamped = set()
    prefixes = [[]] + [['modes', m] for m in elements['modes']]
    for prefix in prefixes:
        for path, field, prop in _fields(elements):
            full = prefix + path + [field]
            value = _get(out, full)
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                continue
            if field.endswith('_offset'):
                ratio = sy if field.startswith('y') else sx
                _put(out, full, int(round(value * ratio)))
            elif field == 'font_size':
                new = max(1, int(round(value * sf)))
                lo, hi = prop.get('minimum'), prop.get('maximum')
                if lo is not None and new < lo:
                    new = lo
                    clamped.add('.'.join(path))
                if hi is not None and new > hi:
                    new = hi
                    clamped.add('.'.join(path))
                _put(out, full, new)
    notes = [f'Scaled from {fw}×{fh} to {tw}×{th}. Check it on the panel: '
             f'pixel layouts rarely scale perfectly.']
    if clamped:
        notes.append('Font sizes hit the plugin\'s limit for: ' + ', '.join(sorted(clamped)) + '.')
    return out, notes


# ── Documents ────────────────────────────────────────────────────────────────

def build_document(name: str, plugin_id: str, plugin_version: str,
                   panel: List[int], customization: Dict[str, Any],
                   description: str = '') -> Dict[str, Any]:
    return {
        'format': FORMAT_VERSION,
        'name': clean_name(name),
        'description': str(description or '')[:300],
        'plugin': plugin_id,
        'plugin_version': str(plugin_version or ''),
        'panel': [int(panel[0]), int(panel[1])],
        'created': datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        'customization': customization,
    }


def parse_document(data: Any, plugin_id: str, elements: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
    """A layout document from a file or an import, validated for ``plugin_id``.

    Returns ``(document, notes)``; raises LayoutError if it can't be used.
    """
    if isinstance(data, (bytes, str)):
        if len(data) > MAX_LAYOUT_BYTES:
            raise LayoutError('That file is too large to be a layout.')
        try:
            data = json.loads(data)
        except ValueError:
            raise LayoutError('That file is not valid JSON.') from None
    if not isinstance(data, dict) or not isinstance(data.get('customization'), dict):
        raise LayoutError('That file is not an LEDMatrix layout.')
    fmt = data.get('format', FORMAT_VERSION)
    if not isinstance(fmt, int) or fmt > FORMAT_VERSION:
        raise LayoutError('This layout was made by a newer LEDMatrix. Update to use it.')
    if data.get('plugin') and data['plugin'] != plugin_id:
        raise LayoutError(f'This layout is for "{data["plugin"]}", not "{plugin_id}".')
    panel = data.get('panel')
    if not (isinstance(panel, list) and len(panel) == 2
            and all(isinstance(v, int) and not isinstance(v, bool) and 0 < v <= 4096 for v in panel)):
        panel = None
    customization, dropped = sanitize(data['customization'], elements)
    notes = []
    if dropped:
        notes.append('Skipped settings this version of the plugin can\'t use: ' + ', '.join(dropped[:8])
                     + ('…' if len(dropped) > 8 else ''))
    doc = {
        'format': FORMAT_VERSION,
        'name': clean_name(data.get('name') or 'Imported layout'),
        'description': str(data.get('description') or '')[:300],
        'plugin': plugin_id,
        'plugin_version': str(data.get('plugin_version') or '')[:40],
        'panel': panel,
        'created': str(data.get('created') or '')[:40],
        'customization': customization,
    }
    return doc, notes


# ── Storage ──────────────────────────────────────────────────────────────────

def _contained(base: Path, *parts: str) -> Optional[Path]:
    base_real = os.path.realpath(str(base))
    candidate = os.path.realpath(os.path.join(base_real, *parts))
    if candidate == base_real or os.path.commonpath([base_real, candidate]) != base_real:
        return None
    return Path(candidate)


def user_dir(layouts_root: Path, plugin_id: str) -> Optional[Path]:
    return _contained(layouts_root, plugin_id)


def _read_dir(directory: Optional[Path], source: str, plugin_id: str,
              elements: Dict[str, Any]) -> List[Dict[str, Any]]:
    out = []
    if not directory or not directory.is_dir():
        return out
    for f in sorted(directory.glob('*.json'))[:MAX_LAYOUTS_PER_PLUGIN]:
        slug = f.stem
        if not valid_slug(slug) or f.stat().st_size > MAX_LAYOUT_BYTES:
            continue
        try:
            doc, _notes = parse_document(f.read_bytes(), plugin_id, elements)
        except (OSError, LayoutError):
            continue
        out.append({'id': f'{source}/{slug}', 'source': source, 'slug': slug,
                    'name': doc['name'], 'description': doc['description'],
                    'panel': doc['panel'], 'created': doc['created']})
    return out


def list_layouts(plugin_id: str, plugin_dir: Path, layouts_root: Path,
                 elements: Dict[str, Any]) -> List[Dict[str, Any]]:
    entries = [{'id': 'default/default', 'source': 'default', 'slug': 'default',
                'name': 'Default', 'description': "The plugin's own design", 'panel': None}]
    entries += _read_dir(_contained(plugin_dir, 'layouts'), 'plugin', plugin_id, elements)
    entries += _read_dir(user_dir(layouts_root, plugin_id), 'user', plugin_id, elements)
    return entries


def load_layout(source: str, slug: str, plugin_id: str, plugin_dir: Path,
                layouts_root: Path, elements: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
    if source == 'default':
        return {'format': FORMAT_VERSION, 'name': 'Default', 'plugin': plugin_id,
                'panel': None, 'customization': {}}, []
    if not valid_slug(slug) or source not in ('plugin', 'user'):
        raise LayoutError('No such layout.')
    directory = _contained(plugin_dir, 'layouts') if source == 'plugin' else user_dir(layouts_root, plugin_id)
    path = _contained(directory, f'{slug}.json') if directory else None
    if not path or not path.is_file():
        raise LayoutError('No such layout.')
    return parse_document(path.read_bytes(), plugin_id, elements)


def save_layout(doc: Dict[str, Any], plugin_id: str, layouts_root: Path,
                overwrite: bool = False) -> str:
    directory = user_dir(layouts_root, plugin_id)
    if directory is None:
        raise LayoutError('Invalid plugin.')
    slug = slugify(doc['name'])
    if slug == 'default':
        raise LayoutError('"Default" is the plugin\'s own design; pick another name.')
    directory.mkdir(parents=True, exist_ok=True)
    path = _contained(directory, f'{slug}.json')
    if path is None:
        raise LayoutError('Invalid name.')
    if path.exists() and not overwrite:
        raise FileExistsError(slug)
    if not path.exists() and len(list(directory.glob('*.json'))) >= MAX_LAYOUTS_PER_PLUGIN:
        raise LayoutError(f'This plugin already has {MAX_LAYOUTS_PER_PLUGIN} saved layouts.')
    tmp = path.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(doc, indent=2) + '\n', encoding='utf-8')
    os.replace(tmp, path)
    return slug


def delete_layout(slug: str, plugin_id: str, layouts_root: Path) -> bool:
    directory = user_dir(layouts_root, plugin_id)
    path = _contained(directory, f'{slug}.json') if directory and valid_slug(slug) else None
    if not path or not path.is_file():
        return False
    path.unlink()
    return True


def active_layout(stored: Any, plugin_id: str, plugin_dir: Path, layouts_root: Path,
                  elements: Dict[str, Any], panel: List[int]) -> str:
    """The id of the layout the stored customization matches, or ''.

    Compared in minimal form, after scaling each layout to ``panel`` the way
    applying it would. User layouts are checked before presets so a copy
    saved under a new name shows as that name.
    """
    current, _ = sanitize(stored, elements)
    if not current:
        return 'default/default'
    for entry in reversed(list_layouts(plugin_id, plugin_dir, layouts_root, elements)[1:]):
        try:
            doc, _ = load_layout(entry['source'], entry['slug'], plugin_id, plugin_dir, layouts_root, elements)
        except (OSError, LayoutError):
            continue
        scaled, _ = scale(doc['customization'], elements, doc.get('panel'), panel)
        if sanitize(scaled, elements)[0] == current:
            return entry['id']
    return ''


def elements_for(plugin_dir: Path) -> Dict[str, Any]:
    schema_path = plugin_dir / 'config_schema.json'
    schema = json.loads(schema_path.read_text(encoding='utf-8')) if schema_path.exists() else {}
    return describe_elements(schema)
