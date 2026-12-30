"""Guard: relative markdown links in active docs must resolve.

Scans repo-root *.md and docs/ (excluding docs/archive/, which is allowed
to rot). External URLs and mailto links are skipped, as are links inside
fenced code blocks. A link to a section (``PAGE.md#section``, ``#section``)
must name a heading of that page.
"""
import re
from functools import lru_cache
from pathlib import Path
from typing import Iterator

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LINK_RE = re.compile(r'\[[^\]]*\]\(([^)\s]+)\)')
FENCE_RE = re.compile(r'^(```|~~~)')


def _md_files() -> Iterator[Path]:
    """Yield active markdown files (repo root + docs/, excluding docs/archive/)."""
    yield from PROJECT_ROOT.glob('*.md')
    for path in PROJECT_ROOT.glob('docs/**/*.md'):
        if 'archive' not in path.parts:
            yield path


@lru_cache(maxsize=None)
def _anchors(md: Path) -> frozenset:
    """The section anchors GitHub gives a page's headings, plus explicit ids."""
    text = md.read_text(encoding='utf-8')
    found = re.findall(r'<a (?:id|name)="([^"]+)"', text)
    seen: dict = {}
    in_fence = False
    for line in text.splitlines():
        if FENCE_RE.match(line.strip()):
            in_fence = not in_fence
        heading = None if in_fence else re.match(r'#{1,6}\s+(.+?)\s*#*$', line)
        if not heading:
            continue
        title = re.sub(r'!?\[([^\]]*)\]\([^)]*\)', r'\1', heading.group(1))  # links read as their text
        slug = re.sub(r'[^\w\- ]', '', title.lower()).replace(' ', '-')
        count = seen.get(slug, 0)
        seen[slug] = count + 1
        found.append(f'{slug}-{count}' if count else slug)
    return frozenset(found)


def test_relative_markdown_links_resolve() -> None:
    """Every relative markdown link outside code fences must resolve on disk."""
    broken = []
    for md in _md_files():
        in_fence = False
        for lineno, line in enumerate(md.read_text(encoding='utf-8').splitlines(), 1):
            if FENCE_RE.match(line.strip()):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            for target in LINK_RE.findall(line):
                if target.startswith(('http://', 'https://', 'mailto:')):
                    continue
                page, _, section = target.partition('#')
                resolved = (md.parent / page).resolve() if page else md
                if not resolved.exists() or (
                        section and resolved.suffix == '.md' and section not in _anchors(resolved)):
                    broken.append(
                        f'{md.relative_to(PROJECT_ROOT)}:{lineno} -> {target}'
                    )
    assert not broken, 'Broken relative markdown links:\n' + '\n'.join(broken)
