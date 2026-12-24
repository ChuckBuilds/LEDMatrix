#!/usr/bin/env python3
"""Find style and layout settings a plugin declares but never uses.

A plugin's config_schema.json can offer per-element settings (fonts, colours,
offsets: see docs/PLUGIN_ELEMENT_STYLING.md) that its drawing code never
reads. The settings page then shows fields that do nothing, and the Layout
Editor cannot find the element. This renders every screen of each plugin,
changes one setting at a time, and reports the ones that change no screen.

It uses the same probes as the Layout Editor (src/plugin_system/layout_preview.py),
each plugin in its own subprocess, with the plugin's test/harness.json
fixtures. A setting reported here is either ignored by the code or drawn
only in a state the fixtures don't reach (a red-zone colour, say); check
the code before changing anything.

Usage:
    python scripts/check_layout_settings.py ../ledmatrix-plugins/plugins/football-scoreboard
    python scripts/check_layout_settings.py --all ../ledmatrix-plugins/plugins
    python scripts/check_layout_settings.py --all ../ledmatrix-plugins/plugins --strict

Report only, unless --strict (exit 1 when anything is unused).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess  # nosec B404 - fixed argv
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.plugin_system.layout_preview import describe_elements  # noqa: E402


def check_plugin(plugin_dir: Path, width: int, height: int, timeout: int) -> dict:
    schema_path = plugin_dir / 'config_schema.json'
    if not (plugin_dir / 'manifest.json').exists() or not schema_path.exists():
        return {'skipped': 'no manifest or schema'}
    described = describe_elements(json.loads(schema_path.read_text(encoding='utf-8')))
    if not (described['style'] or described['layout']):
        return {'skipped': 'declares no elements'}
    job = {'plugin_id': plugin_dir.name, 'plugin_dir': str(plugin_dir),
           'width': width, 'height': height, 'locate': 'all'}
    env = dict(os.environ, EMULATOR='true', PYTHONPATH=str(PROJECT_ROOT))
    try:
        proc = subprocess.run(  # nosec B603 - fixed argv; the job goes on stdin  # nosemgrep
            [sys.executable, '-m', 'src.plugin_system.layout_preview'],
            input=json.dumps(job), capture_output=True, text=True,
            cwd=str(PROJECT_ROOT), env=env, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return {'error': f'timed out after {timeout}s'}
    try:
        result = json.loads(proc.stdout or '{}')
    except ValueError:
        result = {}
    if result.get('status') != 'success':
        return {'error': result.get('message') or (proc.stderr or '').strip()[-300:] or 'no result'}
    unused = [f'{kind}.{key}' if kind == 'style' else f'layout.{key}'
              for kind, keys in result['found'].items()
              for key, modes in keys.items() if not modes]
    return {'unused': sorted(unused), 'modes': result['modes'],
            'has_fixtures': result.get('has_fixtures'), 'errors': result.get('errors') or {}}


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or '').split('\n\n')[0])
    ap.add_argument('paths', nargs='+', type=Path,
                    help='plugin directories, or with --all directories of plugins')
    ap.add_argument('--all', action='store_true', help='treat each path as a directory of plugins')
    ap.add_argument('--width', type=int, default=128)
    ap.add_argument('--height', type=int, default=32)
    ap.add_argument('--timeout', type=int, default=300, help='seconds per plugin')
    ap.add_argument('--strict', action='store_true', help='exit 1 if any setting is unused')
    ap.add_argument('--json', action='store_true', help='print the results as JSON')
    args = ap.parse_args()

    dirs = []
    for p in args.paths:
        dirs.extend(sorted(d for d in p.iterdir() if d.is_dir()) if args.all else [p])

    results = {}
    for d in dirs:
        r = check_plugin(d.resolve(), args.width, args.height, args.timeout)
        results[d.name] = r
        if args.json:
            continue
        if 'skipped' in r:
            continue
        if 'error' in r:
            print(f'ERROR {d.name}: {r["error"]}')
            continue
        note = '' if r['has_fixtures'] else '  (no test/harness.json: rendered live)'
        if r['unused']:
            print(f'{d.name}: {len(r["unused"])} unused{note}')
            for u in r['unused']:
                print(f'    {u}')
        else:
            print(f'{d.name}: OK{note}')
        for mode, err in r['errors'].items():
            print(f'    ! {mode} failed to render: {err}')

    if args.json:
        print(json.dumps(results, indent=2))
    any_unused = any(r.get('unused') for r in results.values())
    return 1 if (args.strict and any_unused) else 0


if __name__ == '__main__':
    sys.exit(main())
