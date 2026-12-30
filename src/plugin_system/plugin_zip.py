"""Read a plugin someone uploads as a ZIP, before any of it is installed.

Nothing here runs the plugin. The checks catch what most often goes wrong with
a plugin put together by hand or by an AI assistant, and say it in words its
author can act on. They are not a judgement of whether the code is safe.
"""

import ast
import codecs
import io
import json
import lzma
import zipfile
import zlib
from pathlib import Path, PurePosixPath
from typing import Any, Dict, Iterator, List, Tuple

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_UNPACKED_BYTES = 60 * 1024 * 1024
MAX_FILES = 2000
REQUIRED = ('id', 'name', 'version', 'class_name', 'display_modes')

#: Left behind wherever they are in the ZIP. ``.git`` could name commands that a
#: later update would run, and the metadata file is this device's own record of
#: where a plugin came from.
_SKIPPED = frozenset({'.git', '__pycache__', '__MACOSX', '.DS_Store', '.plugin_metadata.json'})


class PluginZipError(Exception):
    """Why a ZIP cannot be installed; ``user_message`` is safe to show."""

    def __init__(self, user_message: str):
        super().__init__(user_message)
        self.user_message = user_message


class PluginZip:
    """An uploaded ZIP that holds one plugin."""

    def __init__(self, blob: bytes):
        if len(blob) > MAX_UPLOAD_BYTES:
            raise PluginZipError(f'That file is larger than {MAX_UPLOAD_BYTES // 1024 ** 2} MB.')
        try:
            self._zip = zipfile.ZipFile(io.BytesIO(blob))
        except (zipfile.BadZipFile, OSError, ValueError, NotImplementedError) as exc:
            raise PluginZipError('That is not a ZIP file, or it is damaged.') from exc
        self._files = self._plugin_files()
        self.manifest = self._read_manifest()
        self._check_code()

    def _plugin_files(self) -> Dict[str, zipfile.ZipInfo]:
        """The plugin's files by path. They may be in one folder, as in a ZIP
        made by GitHub or by compressing the plugin's folder."""
        found: Dict[PurePosixPath, zipfile.ZipInfo] = {}
        for info in self._zip.infolist():
            name = info.filename.replace('\\', '/')  # some Windows tools write \
            if name.endswith('/'):
                continue  # a folder
            path = PurePosixPath(name)
            if path.is_absolute() or '..' in path.parts or ':' in info.filename:
                raise PluginZipError('That ZIP has a file with an unsafe path, so it was not opened.')
            if not _SKIPPED.intersection(path.parts):
                found[path] = info
        if len(found) > MAX_FILES or sum(i.file_size for i in found.values()) > MAX_UNPACKED_BYTES:
            raise PluginZipError('That ZIP holds more than a plugin should: at most '
                                 f'{MAX_FILES} files and {MAX_UNPACKED_BYTES // 1024 ** 2} MB unpacked.')
        manifests = [path for path in found if path.name == 'manifest.json' and len(path.parts) <= 2]
        top = [path for path in manifests if len(path.parts) == 1] or manifests
        if len(top[0].parts if top else ()) == 1:  # a plugin may ship some other manifest.json
            top += [path for path in manifests if path not in top and self._is_plugin(path, found[path])]
        if not top:
            raise PluginZipError('There is no manifest.json at the top of that ZIP, or inside one folder. '
                                 'Every plugin needs one.')
        if len(top) > 1:
            raise PluginZipError('That ZIP holds several plugins. Upload one at a time.')
        root = top[0].parent
        return {path.relative_to(root).as_posix(): info for path, info in found.items()
                if path.is_relative_to(root)}

    def _is_plugin(self, path: PurePosixPath, info: zipfile.ZipInfo) -> bool:
        """Whether a manifest.json is a plugin's, not for instance a web app's."""
        try:
            value = json.loads(self._read_member(str(path), info).decode('utf-8-sig'))
        except (PluginZipError, ValueError, RecursionError):
            return False
        return isinstance(value, dict) and 'class_name' in value

    def _read(self, name: str) -> bytes:
        return self._read_member(name, self._files[name])

    def _read_member(self, name: str, info: zipfile.ZipInfo) -> bytes:
        try:
            with self._zip.open(info) as member:
                data = member.read(info.file_size + 1)
        except (zipfile.BadZipFile, zlib.error, lzma.LZMAError, OSError, EOFError, RuntimeError,
                NotImplementedError, ValueError) as exc:
            raise PluginZipError(f'{name} in that ZIP is damaged or has a password.') from exc
        if len(data) > info.file_size:  # it lied about its size, which the limit relies on
            raise PluginZipError(f'{name} in that ZIP is damaged.')
        return data

    def _text(self, name: str) -> str:
        try:
            return self._read(name).decode('utf-8-sig')
        except UnicodeDecodeError as exc:
            raise PluginZipError(f'{name} is not a text file in UTF-8.') from exc

    def _json(self, name: str) -> Dict[str, Any]:
        try:
            value = json.loads(self._text(name))
        except json.JSONDecodeError as exc:
            raise PluginZipError(f'{name} has a mistake in line {exc.lineno}: {exc.msg}.') from exc
        except (ValueError, RecursionError) as exc:
            raise PluginZipError(f'{name} cannot be read.') from exc
        if not isinstance(value, dict):
            raise PluginZipError(f'{name} must be a JSON object, in {{ }}.')
        return value

    def _read_manifest(self) -> Dict[str, Any]:
        manifest = self._json('manifest.json')
        missing = [name for name in REQUIRED if not manifest.get(name)]
        if missing:
            raise PluginZipError(f'manifest.json has no {", ".join(missing)}.')
        for name in ('id', 'name', 'version', 'class_name'):
            if not isinstance(manifest[name], str):
                raise PluginZipError(f'"{name}" in manifest.json must be text in quotes.')
        return manifest

    def _check_code(self) -> None:
        entry = self.manifest.get('entry_point') or 'manager.py'
        if not isinstance(entry, str) or entry not in self._files:
            raise PluginZipError(f'manifest.json says the code is in {entry}, but that file is not in the ZIP.')
        try:
            tree = ast.parse(self._text(entry))
        except SyntaxError as exc:
            raise PluginZipError(f'{entry} has a mistake in line {exc.lineno}: {exc.msg}.') from exc
        except (ValueError, RecursionError, MemoryError) as exc:
            raise PluginZipError(f'{entry} cannot be read.') from exc
        wanted = self.manifest['class_name']
        if wanted not in _names(tree):
            raise PluginZipError(f'manifest.json names the class {wanted}, but {entry} has no such class.')
        if 'config_schema.json' in self._files:
            self._json('config_schema.json')

    def packages(self) -> List[str]:
        """The Python packages it asks for, as written in requirements.txt."""
        if 'requirements.txt' not in self._files:
            return []
        lines = (line.split('#')[0].strip() for line in self._text('requirements.txt').splitlines())
        return [line for line in lines if line]

    def unpack(self, target: Path) -> None:
        """Write the plugin's files into the existing, empty ``target``."""
        for name, data in self._contents():
            if name in ('manifest.json', 'config_schema.json'):
                data = data.removeprefix(codecs.BOM_UTF8)  # the rest of LEDMatrix can't read it
            destination = target / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(data)

    def _contents(self) -> Iterator[Tuple[str, bytes]]:
        for name in self._files:
            yield name, self._read(name)


def _names(tree: ast.Module) -> set:
    """Names a module defines or imports at any level."""
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            names.add(node.name)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names.update((alias.asname or alias.name) for alias in node.names)
    return names
