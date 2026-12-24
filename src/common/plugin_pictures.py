"""Team logos and weather icons for plugins made in the Plugin Composer.

A design names a picture, it never holds a path or an address, because a
design can come from anyone:

- ``weather/clear-day``: an icon in ``assets/weather``;
- ``team/nfl/27/TB``: league, ESPN team id and abbreviation. The logo is the
  one the scoreboard plugins use, downloaded when it is missing.

``Pictures`` belongs to a generated plugin: ``update()`` downloads, ``draw()``
only ever reads files.
"""
import logging
import re
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional
from urllib.parse import urlsplit

from PIL import Image

from src import logo_downloader
from src.common import plugin_data

logger = logging.getLogger(__name__)

_ROOT = Path(__file__).resolve().parents[2]
_WEATHER_RE = re.compile(r'weather/([a-z0-9]+(?:-[a-z0-9]+)*)')
_TEAM_RE = re.compile(r'team/([a-z0-9.-]+)/([0-9]{1,9})/([A-Z0-9]{1,12})')

#: Leagues whose logos ship as ABBR.png in a directory of their own. The rest
#: share one directory, where two teams can have the same abbreviation, so
#: their files carry the team id as well.
_OWN_DIRECTORY = ('nfl', 'nba', 'wnba', 'mlb', 'nhl')
_KEPT = 16
_RETRY = 1800.0


def weather_file(ref: Any) -> Optional[Path]:
    match = _WEATHER_RE.fullmatch(str(ref or ''))
    return _ROOT / 'assets' / 'weather' / f'{match.group(1)}.png' if match else None


def _team_parts(ref: Any) -> Optional[List[str]]:
    match = _TEAM_RE.fullmatch(str(ref or ''))
    return list(match.groups()) if match and match.group(1) in plugin_data.LEAGUES else None


def _team_file(league: str, team_id: str, abbr: str) -> Path:
    if league in _OWN_DIRECTORY:
        return _ROOT / 'assets' / 'sports' / f'{league}_logos' / f'{abbr}.png'
    directory = 'soccer_logos' if plugin_data.LEAGUES[league][0].startswith('soccer/') else 'ncaa_logos'
    return _ROOT / 'assets' / 'sports' / directory / f'{abbr}_{team_id}.png'


def picture_file(ref: Any) -> Optional[Path]:
    """Where a picture is or will be, or None for a name no picture can have."""
    team = _team_parts(ref)
    return _team_file(*team) if team else weather_file(ref)


def valid(ref: Any) -> bool:
    """Whether a design may hold ``ref``: any known team, or an icon there is."""
    path = weather_file(ref)
    return path.is_file() if path else _team_parts(ref) is not None


def icon_names() -> List[str]:
    return sorted(p.stem for p in (_ROOT / 'assets' / 'weather').glob('*.png')
                  if _WEATHER_RE.fullmatch(f'weather/{p.stem}'))


def ensure(ref: Any, context: plugin_data.Context) -> bool:
    """Download a team's logo if it is missing. True when the file is there."""
    path, team = picture_file(ref), _team_parts(ref)
    if path is None:
        return False
    if team is None or (path.is_file() and not logo_downloader.is_placeholder_logo(path)):
        return path.is_file()
    league, team_id, abbr = team
    # Both parts must be the same team: the file is found by abbreviation and
    # shared with the scoreboards, so one team's logo must not land in another's.
    found = next((t for t in plugin_data.teams(league, context)
                  if plugin_data.team_picture(league, t['id'], t['abbr']) == ref), None)
    address = str((found or {}).get('logo') or '')
    host = urlsplit(address).hostname or ''
    if not address.startswith('https://') or not host.endswith('.espncdn.com'):
        return False
    return logo_downloader.download_missing_logo(league, team_id, abbr, path, address,
                                                 create_placeholder=False)


def open_picture(ref: Any) -> Optional[Image.Image]:
    """The picture without its empty border, or None if there is none to read."""
    path = picture_file(ref)
    if path is None or not path.is_file():
        return None
    if _team_parts(ref) and logo_downloader.is_placeholder_logo(path):
        return None  # a scoreboard's grey stand-in for a failed download
    with Image.open(path) as source:
        picture = source.convert('RGBA')
    box = picture.getchannel('A').getbbox()
    return picture.crop(box) if box else None


def fitted(picture: Image.Image, width: int, height: int) -> Image.Image:
    """``picture`` as large as fits, in proportion."""
    scale = min(width / picture.width, height / picture.height)
    size = (max(1, round(picture.width * scale)), max(1, round(picture.height * scale)))
    return picture.resize(size, Image.Resampling.LANCZOS)


class Pictures:
    """The pictures of one generated plugin."""

    def __init__(self, plugin: Any, fixed: Iterable[str] = (), clock: Callable[[], float] = time.time):
        self.plugin = plugin
        self.fixed = list(fixed)
        self._clock = clock
        self._retry: Dict[str, float] = {}
        self._ready: 'OrderedDict[tuple, Image.Image]' = OrderedDict()

    def update(self, values: Optional[Dict[str, str]] = None) -> None:
        """Fetch logos that are missing. Never raises, and waits between tries."""
        now = self._clock()
        for ref in dict.fromkeys([*self.fixed, *(values or {}).values()]):
            if _team_parts(ref) is None or now < self._retry.get(ref, 0.0):
                continue
            try:
                there = ensure(ref, plugin_data.Context(self.plugin.cache_manager))
            except Exception as exc:  # noqa: BLE001 - a plugin without its logo still works
                self.plugin.logger.warning('Could not get the logo %s: %s', ref, type(exc).__name__)
                there = False
            self._retry[ref] = now + _RETRY
            if there:
                self._ready = OrderedDict((k, v) for k, v in self._ready.items() if k[0] != ref)

    def draw(self, ref: Any, x: int, y: int, width: int, height: int) -> None:
        """Draw a picture centred in its box; a team without a logo shows its name."""
        display = self.plugin.display_manager
        key = (ref, width, height)
        picture = self._ready.get(key)
        if picture is None:
            try:
                source = open_picture(ref)
            except (OSError, ValueError, Image.DecompressionBombError):
                source = None
            if source is None:
                team = _team_parts(ref)
                if team:
                    display.draw_text(team[2], x=x, y=y + max(0, (height - 6) // 2), color=(200, 200, 200),
                                      font=display.extra_small_font)
                return
            picture = self._ready[key] = fitted(source, width, height)
            while len(self._ready) > _KEPT:
                self._ready.popitem(last=False)
        else:
            self._ready.move_to_end(key)
        display.image.paste(picture, (x + (width - picture.width) // 2, y + (height - picture.height) // 2), picture)
