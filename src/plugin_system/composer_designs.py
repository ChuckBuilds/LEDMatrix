"""Plugin Composer designs: drafts kept on the device, and shared files.

A design is the JSON the Composer edits. An installed plugin and an exported
ZIP both carry it as ``_composer_state.json``. Someone else's ZIP also carries
Python, which is never read: the plugin is generated again from the design, so
installing a shared plugin runs no code its sender wrote.
"""
import io
import ipaddress
import json
import os
import re
import threading
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from src.common import plugin_data
from src.config_manager_atomic import atomic_write_text

STATE_NAME = '_composer_state.json'
MAX_DESIGN_BYTES = 1024 * 1024
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_MEMBERS = 200
MAX_DRAFTS = 100

_DRAFTS_LOCK = threading.Lock()
_SLUG_RE = re.compile(r'\A[a-z0-9][a-z0-9-]{0,62}\Z')


class DesignError(ValueError):
    """Something the user can act on; ``user_message`` is safe to show."""

    def __init__(self, user_message: str):
        super().__init__(user_message)
        self.user_message = user_message


class DraftExists(DesignError):
    """Another draft has the name."""

    def __init__(self, slug: str, message: str = 'Another draft has that name.') -> None:
        super().__init__(message)
        self.slug = slug


def check_design(data: Any) -> Dict[str, Any]:
    """``data`` with the shape the Composer and the generator rely on."""
    model = data.get('dataModel') if isinstance(data, dict) else None
    if (not isinstance(data, dict) or not data.get('composer_version')
            or not isinstance(data.get('metadata'), dict)
            or not isinstance(model, dict)
            or not all(isinstance(rows, list) and all(isinstance(row, dict) for row in rows)
                       for rows in (data.get('elements'), model.get('configVars', []),
                                    model.get('dataSources') or []))):
        raise DesignError('This is not a Plugin Composer design.')
    return data


def shareable(design: Dict[str, Any]) -> Dict[str, Any]:
    """A copy that can be stored or shared: no API key, nothing unknown."""
    state: Dict[str, Any] = json.loads(json.dumps(design))
    state.pop('_force', None)
    model = state.get('dataModel') or {}
    kept = []
    for source in model.get('dataSources') or []:
        spec = plugin_data.CATALOG.get(str(source.get('type')))
        if spec is None:
            continue
        found = source.get('settings')
        settings = found if isinstance(found, dict) else {}
        source['settings'] = {s['key']: settings[s['key']] for s in spec['settings']
                              if s['key'] in settings and s['type'] != 'secret'}
        for name in ('url', 'address'):
            if plugin_data.key_in_url(str(source['settings'].get(name) or '')):
                raise DesignError('The web address holds a key. Move the key to the API key box first.')
        kept.append({k: v for k, v in source.items()
                     if k in ('id', 'type', 'settings', 'fields', 'refresh', 'samples')})
    if kept or 'dataSources' in model:
        model['dataSources'] = kept
    return state


# ── The store ─────────────────────────────────────────────────────────────────

def for_store(design: Dict[str, Any]) -> Dict[str, Any]:
    """``design`` as anyone can use it, or DesignError if nobody else could.

    A location is left for each person to fill in, and values fetched while
    designing are replaced by the examples: they say where the author lives.
    """
    state = shareable(design)
    if not str(state['metadata'].get('description') or '').strip():
        raise DesignError('Write a description first: it is what people see in the store.')
    for source in (state.get('dataModel') or {}).get('dataSources') or []:
        kind, settings = source['type'], source['settings']
        if kind == 'homeassistant':
            raise DesignError('Home Assistant values are from your own home, so this plugin would not work for '
                              'anyone else. Share it as a ZIP instead.')
        if kind == 'url' and _is_private(str(settings.get('url') or '')):
            raise DesignError('The web address is on your own network, so this plugin would not work for anyone else.')
        if 'location' in settings:
            settings['location'] = ''
        examples = {json.dumps(f['path']): f['sample'] for f in plugin_data.CATALOG[kind]['fields']}
        if examples:
            source['samples'] = {f['key']: examples.get(json.dumps(f.get('path')), plugin_data.MISSING)
                                 for f in source.get('fields') or [] if f.get('key')}
    return state


def _is_private(address: str) -> bool:
    try:
        host = urlsplit(address).hostname or ''
    except ValueError:
        return True
    try:
        return not ipaddress.ip_address(host).is_global
    except ValueError:
        return '.' not in host.rstrip('.') or host.rstrip('.').endswith(('.local', '.lan', '.internal', '.home.arpa'))


def design_size(design: Dict[str, Any]) -> Tuple[int, int]:
    """The display the design was made on. Things are placed by the pixel, so
    a smaller one cuts it off."""
    match = re.fullmatch(r'([0-9]{1,4})[x×]([0-9]{1,4})', str(design.get('preset') or ''))
    width, height = (int(match.group(1)), int(match.group(2))) if match else (0, 0)
    return (width, height) if width and height else (128, 32)


def render_sizes(size: Tuple[int, int]) -> List[List[int]]:
    """What the store's render check should use: its own sizes that fit."""
    from src.plugin_system.testing.sizes import DEFAULT_TEST_SIZES
    fitting = [s for s in DEFAULT_TEST_SIZES if s[0] >= size[0] and s[1] >= size[1]]
    return [list(s) for s in dict.fromkeys([size, *fitting])]


def readme(design: Dict[str, Any]) -> str:
    metadata = design['metadata']
    width, height = design_size(design)
    lines = [f"# {metadata['name']}", '', str(metadata['description']).strip(), '',
             f'Made for a {width}×{height} display. It needs one at least that size.', '', '## Settings', '',
             '| Setting | What it does |', '|---|---|',
             '| `enabled` | Turns the plugin on |', '| `display_duration` | Seconds on screen |']

    def cell(text: Any) -> str:
        return ' '.join(str(text or '').split()).replace('|', '\\|')

    model = design.get('dataModel') or {}
    for var in model.get('configVars') or []:
        lines.append(f"| `{cell(var.get('key'))}` | {cell(var.get('description') or var.get('label'))} |")
    for source in model.get('dataSources') or []:
        for setting in plugin_data.CATALOG[source['type']]['settings']:
            text = setting['label'] + (f". {setting['help']}" if setting.get('help') else '')
            lines.append(f"| `{source['id']}_{setting['key']}` | {cell(text)} |")
    found = contacts(design)
    lines += ['', '## Data', '', f"Gets data from: {', '.join(found)}." if found else 'Uses no online data.', '',
              'Made with the LEDMatrix Plugin Composer. Open it there to change the design.', '']
    return '\n'.join(lines)


# ── Shared files ──────────────────────────────────────────────────────────────

def read_shared(blob: bytes) -> Dict[str, Any]:
    """The design inside an exported ZIP or design file."""
    if len(blob) > MAX_UPLOAD_BYTES:
        raise DesignError('That file is too large to be a Composer plugin.')
    if blob[:2] == b'PK':
        blob = _design_member(blob)
    try:
        data = json.loads(blob.decode('utf-8'))
    except (ValueError, RecursionError) as exc:
        raise DesignError('That file is not a plugin made in the Plugin Composer.') from exc
    return shareable(check_design(data))


def _design_member(blob: bytes) -> bytes:
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as zf:
            members = zf.infolist()
            found = [m for m in members[:MAX_MEMBERS]
                     if m.filename.split('/')[-1] == STATE_NAME and m.filename.count('/') <= 1]
            if len(members) > MAX_MEMBERS or len(found) != 1:
                raise DesignError('That ZIP was not made by the Plugin Composer. '
                                  'Install other plugins from the store or their GitHub address.')
            with zf.open(found[0]) as member:
                content = member.read(MAX_DESIGN_BYTES + 1)
    except (zipfile.BadZipFile, OSError, EOFError, RuntimeError, NotImplementedError) as exc:
        raise DesignError('That ZIP file is damaged.') from exc
    if len(content) > MAX_DESIGN_BYTES:
        raise DesignError('That design is too large.')
    return content


def contacts(design: Dict[str, Any]) -> List[str]:
    """What the finished plugin talks to, to show before installing it."""
    found = []
    for source in (design.get('dataModel') or {}).get('dataSources') or []:
        settings = source.get('settings') or {}
        address = str(settings.get('url') or settings.get('address') or '')
        try:
            host = urlsplit(address).hostname
        except ValueError:
            host = None
        label = plugin_data.CATALOG[source['type']]['label']
        entry = f'{label} ({host})' if host else label
        if entry not in found:
            found.append(entry)
    if any(str(el.get('picture') or '').startswith('team/') for el in design.get('elements') or []):
        found.append('Team logos (ESPN)')
    return found


# ── Drafts ────────────────────────────────────────────────────────────────────

def draft_slug(design: Dict[str, Any]) -> str:
    metadata = design['metadata']
    for name in (metadata.get('id'), metadata.get('name')):
        slug = re.sub(r'[^a-z0-9]+', '-', str(name or '').lower()).strip('-')[:63].strip('-')
        if slug:
            return slug
    return 'untitled'


def _draft_path(root: Path, slug: str) -> Optional[Path]:
    """The path of a draft, or None for a name no draft can have."""
    if not _SLUG_RE.match(slug or ''):
        return None
    base = os.path.realpath(root)
    path = os.path.realpath(os.path.join(base, f'{slug}.json'))
    return Path(path) if path.startswith(base + os.sep) else None


def list_drafts(root: Path) -> List[Dict[str, Any]]:
    """Newest first. A file that cannot be read is left out."""
    drafts = []
    for path in root.glob('*.json') if root.is_dir() else ():
        document = load_draft(root, path.stem)
        if document:
            drafts.append({'slug': path.stem, 'saved_at': document['saved_at'],
                           'name': str(document['design']['metadata'].get('name') or path.stem)})
    return sorted(drafts, key=lambda d: d['saved_at'], reverse=True)


def load_draft(root: Path, slug: str) -> Optional[Dict[str, Any]]:
    path = _draft_path(root, slug)
    if path is None or not path.is_file():
        return None
    try:
        document = json.loads(path.read_text(encoding='utf-8'))
        return {'saved_at': float(document.get('saved_at') or 0), 'design': check_design(document.get('design'))}
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def save_draft(root: Path, design: Any, replacing: str = '',
               opened: Optional[float] = None) -> Dict[str, Any]:
    """Save a draft under its plugin's id, returning its name and time.

    ``replacing`` is the draft this session opened or last saved. Any other
    draft that has the name raises DraftExists rather than being lost.
    So does this one if ``opened``, the save that session has, is not the
    latest: another browser saved it since.
    """
    state = shareable(check_design(design))
    slug = draft_slug(state)
    saved_at = time.time()
    text = json.dumps({'saved_at': saved_at, 'design': state}, indent=2, ensure_ascii=False)
    if len(text.encode('utf-8')) > MAX_DESIGN_BYTES:
        raise DesignError('This design is too large to save.')
    path = _draft_path(root, slug)
    if path is None:
        raise DesignError('This design cannot be saved under that name.')
    with _DRAFTS_LOCK:  # two browsers saving at once must not both find the name free
        if path.exists() and slug != replacing:
            raise DraftExists(slug)
        if opened is not None and _changed_since(root, slug, opened):
            raise DraftExists(slug, 'It was saved again from another browser.')
        root.mkdir(parents=True, exist_ok=True)
        if not path.exists() and len(list(root.glob('*.json'))) >= MAX_DRAFTS:
            raise DesignError(f'There are already {MAX_DRAFTS} drafts. Delete one first.')
        atomic_write_text(path, text)
        if replacing and replacing != slug and not (opened is not None and _changed_since(root, replacing, opened)):
            _delete(root, replacing)  # renamed
    return {'slug': slug, 'saved_at': saved_at}


def _changed_since(root: Path, slug: str, saved_at: float) -> bool:
    """Whether there is a draft that is not that save. One that cannot be read
    counts: it may be newer."""
    path = _draft_path(root, slug)
    if path is None or not path.exists():
        return False
    document = load_draft(root, slug)
    return document is None or document['saved_at'] != saved_at


def _delete(root: Path, slug: str) -> bool:
    path = _draft_path(root, slug)
    if path is None or not path.is_file():
        return False
    path.unlink()
    return True


def delete_draft(root: Path, slug: str, saved_at: Optional[float] = None) -> bool:
    """Delete a draft; with ``saved_at``, only if it was not saved again since."""
    with _DRAFTS_LOCK:
        if saved_at is not None and _changed_since(root, slug, saved_at):
            return False
        return _delete(root, slug)
