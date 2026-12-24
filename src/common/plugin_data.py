"""Live data for plugins made in the Plugin Composer.

A Composer design lists *data sources*: a type from :data:`CATALOG` (sports,
weather, crypto, Home Assistant, any JSON address), its settings, and the
values ("fields") the design shows. The generated plugin hands that list to
:class:`PluginData`, which fetches each source when it is due and answers
``values()`` for drawing. The Composer's "Test" button calls :func:`probe`,
which runs the same fetchers, so the canvas shows what the panel will.

Rules every source follows:

- Settings are read from the plugin's config on every update (as
  ``<source id>_<setting>``), so whoever installs a shared plugin picks their
  own team or city without opening the Composer.
- A failed fetch keeps the last good values, across restarts too, for up to
  :data:`MAX_STALE` seconds; after that, and before the first answer, a value
  reads :data:`MISSING`.
- API keys are never part of a design. They are plugin settings marked
  ``x-secret``, so they are stored in ``config_secrets.json``.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import keyword
import logging
import math
import re
import socket
import time
import unicodedata
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import parse_qsl, quote, urljoin, urlsplit

import requests
from urllib3.exceptions import HTTPError as Urllib3Error, TimeoutError as Urllib3Timeout

from src.common.api_helper import DEFAULT_HTTP_HEADERS
from src.common.espn_dates import get_espn_scoreboard
from src.common.fetch_service import fetch_get
from src.common.json_body import response_json

logger = logging.getLogger(__name__)

#: Shown for a value that has never arrived, or is too old to trust.
MISSING = '--'
#: How long the last good values stand in for a source that stopped answering.
MAX_STALE = 6 * 3600
#: First wait after a failure; doubles up to RETRY_MAX.
RETRY_FIRST = 60
RETRY_MAX = 900
TIMEOUT = 10
#: Largest answer read from an address the user typed.
MAX_BYTES = 3 * 1024 * 1024
MIN_REFRESH = 30
MAX_SOURCES = 8
MAX_FIELDS = 40
#: Values offered when testing a JSON address.
MAX_OFFERED = 400

ESPN = 'https://site.api.espn.com/apis/site/v2/sports'
_TEAMS_MAX_AGE = 30 * 24 * 3600

LEAGUES: Dict[str, Tuple[str, str]] = {
    'nfl': ('football/nfl', 'NFL'),
    'college-football': ('football/college-football', 'College Football'),
    'nba': ('basketball/nba', 'NBA'),
    'wnba': ('basketball/wnba', 'WNBA'),
    'mens-college-basketball': ('basketball/mens-college-basketball', "Men's College Basketball"),
    'womens-college-basketball': ('basketball/womens-college-basketball', "Women's College Basketball"),
    'mlb': ('baseball/mlb', 'MLB'),
    'nhl': ('hockey/nhl', 'NHL'),
    'eng.1': ('soccer/eng.1', 'Premier League'),
    'usa.1': ('soccer/usa.1', 'MLS'),
    'esp.1': ('soccer/esp.1', 'La Liga'),
    'ger.1': ('soccer/ger.1', 'Bundesliga'),
    'ita.1': ('soccer/ita.1', 'Serie A'),
    'uefa.champions': ('soccer/uefa.champions', 'Champions League'),
}

_CURRENCY_SIGNS = {'USD': '$', 'EUR': '€', 'GBP': '£'}


def _field(name: str, label: str, sample: str, number: bool = False, picture: bool = False) -> Dict[str, Any]:
    field = {'path': [name], 'key': name, 'label': label, 'sample': sample, 'number': number}
    return {**field, 'picture': True} if picture else field


#: What the Composer offers. Settings become plugin settings, fields become
#: values the design can show; ``sample`` is what the canvas shows until the
#: source has been tested.
CATALOG: Dict[str, Dict[str, Any]] = {
    'sports': {
        'label': 'Sports scores', 'icon': 'fas fa-football-ball', 'id': 'game', 'refresh': 60,
        'description': "Your team's live, latest or next game",
        'settings': [
            {'key': 'league', 'label': 'League', 'type': 'select', 'default': 'nfl',
             'options': [[k, v[1]] for k, v in LEAGUES.items()]},
            {'key': 'team', 'label': 'Team', 'type': 'team', 'default': '', 'required': True,
             'help': 'Team abbreviation, such as TB or DAL'},
        ],
        'fields': [
            _field('team', 'My team', 'TB'),
            _field('score', 'My score', '24', True),
            _field('opponent', 'Opponent', 'ATL'),
            _field('opponent_score', 'Opponent score', '17', True),
            _field('status', 'Status or start time', 'Q3 4:12'),
            _field('away', 'Away team', 'TB'),
            _field('away_score', 'Away score', '24', True),
            _field('home', 'Home team', 'ATL'),
            _field('home_score', 'Home score', '17', True),
            _field('matchup', 'Matchup', 'TB @ ATL'),
            _field('record', 'My record', '9-5'),
            _field('opponent_record', 'Opponent record', '5-9'),
            _field('date', 'Game date', 'Sun 12/27'),
            _field('time', 'Start time', '1:00 PM'),
            _field('starts', 'Start time (for Countdown)', '1798394400', True),
            _field('team_logo', 'My team logo', 'team/nfl/27/TB', picture=True),
            _field('opponent_logo', 'Opponent logo', 'team/nfl/1/ATL', picture=True),
            _field('away_logo', 'Away team logo', 'team/nfl/27/TB', picture=True),
            _field('home_logo', 'Home team logo', 'team/nfl/1/ATL', picture=True),
        ],
    },
    'weather': {
        'label': 'Weather', 'icon': 'fas fa-cloud-sun', 'id': 'weather', 'refresh': 900,
        'description': 'Current conditions and today and tomorrow',
        'settings': [
            {'key': 'location', 'label': 'Location', 'type': 'text', 'default': '',
             'help': "City and state, or a ZIP code. Blank uses the display's own location."},
            {'key': 'units', 'label': 'Units', 'type': 'select', 'default': 'fahrenheit',
             'options': [['fahrenheit', '°F, mph'], ['celsius', '°C, km/h']]},
        ],
        'fields': [
            _field('temperature', 'Temperature', '72°', True),
            _field('feels_like', 'Feels like', '74°', True),
            _field('condition', 'Condition', 'Sunny'),
            _field('high', "Today's high", '81°', True),
            _field('low', "Today's low", '66°', True),
            _field('rain_chance', 'Chance of rain', '10%', True),
            _field('humidity', 'Humidity', '55%', True),
            _field('wind', 'Wind', '8 mph', True),
            _field('location', 'Location', 'Tampa'),
            _field('tomorrow_condition', 'Tomorrow', 'Rain'),
            _field('tomorrow_high', "Tomorrow's high", '77°', True),
            _field('tomorrow_low', "Tomorrow's low", '60°', True),
            _field('icon', 'Weather icon', 'weather/clear-day', picture=True),
            _field('tomorrow_icon', "Tomorrow's icon", 'weather/rain', picture=True),
        ],
    },
    'crypto': {
        'label': 'Crypto price', 'icon': 'fab fa-bitcoin', 'id': 'coin', 'refresh': 120,
        'description': 'Price and 24-hour change',
        'settings': [
            {'key': 'symbol', 'label': 'Coin', 'type': 'text', 'default': 'BTC', 'required': True,
             'help': 'Symbol, such as BTC, ETH or SOL'},
            {'key': 'currency', 'label': 'Currency', 'type': 'select', 'default': 'USD',
             'options': [['USD', 'US dollar'], ['EUR', 'Euro'], ['GBP', 'British pound']]},
        ],
        'fields': [
            _field('symbol', 'Coin', 'BTC'),
            _field('price', 'Price', '$46,863', True),
            _field('change', '24-hour change', '+1.7%', True),
            _field('high', '24-hour high', '$49,500', True),
            _field('low', '24-hour low', '$46,073', True),
        ],
    },
    'homeassistant': {
        'label': 'Home Assistant', 'icon': 'fas fa-home', 'id': 'home', 'refresh': 60,
        'description': 'Any sensor or device in your home',
        'settings': [
            {'key': 'address', 'label': 'Address', 'type': 'text', 'required': True,
             'default': 'http://homeassistant.local:8123',
             'help': 'The address you open Home Assistant at'},
            {'key': 'api_key', 'label': 'Access token', 'type': 'secret', 'required': True,
             'help': 'In Home Assistant: your profile, Security, Long-lived access tokens'},
        ],
        'fields': [],
    },
    'url': {
        'label': 'Any web address', 'icon': 'fas fa-link', 'id': 'feed', 'refresh': 300,
        'description': 'Pick values out of any address that returns JSON',
        'settings': [
            {'key': 'url', 'label': 'Web address', 'type': 'text', 'default': '', 'required': True,
             'help': 'If it needs a key, write {key} where the key goes'},
            {'key': 'api_key', 'label': 'API key (optional)', 'type': 'secret',
             'help': 'Sent in the header below, unless the address contains {key}'},
            {'key': 'key_header', 'label': 'Key header', 'type': 'text', 'default': 'Authorization',
             'advanced': True, 'help': 'Authorization sends "Bearer" and the key; any other header sends the key alone'},
        ],
        'fields': [],
    },
}

_WMO = {
    0: 'Clear', 1: 'Mostly clear', 2: 'Partly cloudy', 3: 'Cloudy', 45: 'Fog', 48: 'Fog',
    51: 'Drizzle', 53: 'Drizzle', 55: 'Drizzle', 56: 'Icy drizzle', 57: 'Icy drizzle',
    61: 'Light rain', 63: 'Rain', 65: 'Heavy rain', 66: 'Icy rain', 67: 'Icy rain',
    71: 'Light snow', 73: 'Snow', 75: 'Heavy snow', 77: 'Snow', 80: 'Showers', 81: 'Showers',
    82: 'Heavy showers', 85: 'Snow showers', 86: 'Snow showers', 95: 'Storms', 96: 'Storms',
    99: 'Storms',
}

#: Icons in assets/weather; {} is day or night.
_WMO_ICONS = {
    0: 'clear-{}', 1: 'partly-cloudy-{}', 2: 'partly-cloudy-{}', 3: 'overcast', 45: 'fog', 48: 'fog',
    51: 'drizzle', 53: 'drizzle', 55: 'drizzle', 56: 'sleet', 57: 'sleet',
    61: 'rain', 63: 'rain', 65: 'rain', 66: 'sleet', 67: 'sleet',
    71: 'snow', 73: 'snow', 75: 'snow', 77: 'snow',
    80: 'partly-cloudy-{}-rain', 81: 'partly-cloudy-{}-rain', 82: 'rain',
    85: 'partly-cloudy-{}-snow', 86: 'snow', 95: 'thunderstorms-rain', 96: 'thunderstorms-rain',
    99: 'thunderstorms-rain',
}


class DataError(Exception):
    """A failure whose message is written for the user and holds no secret."""

    def __init__(self, user_message: str):
        super().__init__(user_message)
        self.user_message = user_message


# ── Values ────────────────────────────────────────────────────────────────────

_NUMBER_RE = re.compile(r'[-+]?(?:\d[\d,]*(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?')


def to_number(value: Any, default: float = 0.0) -> float:
    """The first number in a value: ``'72°'`` is 72, ``'$1,204.50'`` 1204.5."""
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        match = _NUMBER_RE.search(str(value if value is not None else ''))
        number = float(match.group().replace(',', '')) if match else default
    return number if math.isfinite(number) else default


_SMALL_FONT = {'°': '', '–': '-', '—': '-', '−': '-', '’': "'", '‘': "'", '“': '"', '”': '"',
               '…': '...', '€': 'EUR ', '£': 'GBP ', '·': '-', '•': '-', 'ß': 'ss', 'ø': 'o', 'Ø': 'O'}


def small_text(text: Any) -> str:
    """``text`` in the characters the 4x6 font has: ``'82°'`` is ``'82'`` and
    ``'São Paulo'`` ``'Sao Paulo'``. It has only ASCII, and draws a box for
    anything else. composer-canvas.js does the same in the preview."""
    swapped = ''.join(_SMALL_FONT.get(c, c) for c in str(text))
    plain = (c for c in unicodedata.normalize('NFKD', swapped) if not unicodedata.combining(c))
    return ''.join(c if ' ' <= c <= '~' else '?' for c in plain)


def lookup(payload: Any, path: List[Any]) -> Any:
    """Walk ``path`` (dict keys and list indexes) into ``payload``, or None."""
    for part in path:
        if isinstance(payload, dict):
            payload = payload.get(part, payload.get(str(part)))
        elif isinstance(payload, list):
            try:
                payload = payload[int(part)]
            except (ValueError, IndexError, TypeError):
                return None
        else:
            return None
    return payload


def format_value(value: Any, field: Optional[Dict[str, Any]] = None) -> str:
    """How a value reads on the panel, with the field's prefix, suffix and decimals."""
    field = field or {}
    if value is None or value == '' or value == MISSING or isinstance(value, dict):
        return MISSING
    decimals = field.get('decimals')
    if isinstance(value, bool):
        text = 'Yes' if value else 'No'
    elif isinstance(value, list):
        # The comma-separated numbers a Sparkline draws.
        text = ','.join(str(v) for v in value[:64] if isinstance(v, (int, float, str)))
    elif decimals is not None and _is_number(value):
        text = f'{float(value):,.{decimals}f}'
    elif isinstance(value, float):
        text = f'{value:.2f}'.rstrip('0').rstrip('.')
    else:
        text = ' '.join(str(value).split())[:200]
    return f"{field.get('prefix', '')}{text}{field.get('suffix', '')}" if text else MISSING


def _is_number(value: Any) -> bool:
    try:
        float(value)
        return True
    except (TypeError, ValueError):
        return False


def field_values(source: Dict[str, Any], payload: Any) -> Dict[str, str]:
    return {f['key']: format_value(lookup(payload, f['path']), f) for f in source['fields']}


# ── Fetching ──────────────────────────────────────────────────────────────────

class Context:
    """What a fetcher may use besides its settings."""

    def __init__(self, cache: Any = None, device_location: Any = None, tz: Any = None,
                 guarded: bool = False):
        self.cache = cache
        self.device_location = device_location if isinstance(device_location, dict) else {}
        self.tz = tz or timezone.utc
        #: Set for requests made on behalf of a browser; see _refuse_own_host.
        self.guarded = guarded

    def cached(self, key: str, max_age: float) -> Any:
        try:
            return self.cache.get(key, max_age=max_age) if self.cache is not None else None
        except Exception:  # noqa: BLE001 - a cache problem is a cache miss
            logger.debug('Could not read %s from the cache', key, exc_info=True)
            return None

    def store(self, key: str, value: Any) -> None:
        try:
            if self.cache is not None:
                self.cache.set(key, value)
        except Exception:  # noqa: BLE001 - the caller still has its data
            logger.debug('Could not cache %s', key, exc_info=True)


def _known_api(url: str, params: Optional[Dict[str, Any]], what: str) -> Any:
    """GET from one of the fixed services above."""
    try:
        response = fetch_get(requests.Session(), url, params=params, timeout=TIMEOUT,
                             headers=dict(DEFAULT_HTTP_HEADERS))
        if response.status_code == 404:
            raise DataError(f'{what} was not found.')
        response.raise_for_status()
        return response_json(response)
    except (requests.RequestException, ValueError) as exc:
        raise DataError(f'Could not reach the service for {what}.') from exc


def _refuse_own_host(host: str) -> None:
    """Keep the Composer's Test button away from services on this device.

    The web server makes that request, and what it can reach on its own
    loopback is not all meant for whoever is using the browser. Addresses on
    the home network stay allowed: Home Assistant lives there.
    """
    try:
        found = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except OSError as exc:
        raise DataError(f'Could not find "{host}". Check the address.') from exc
    for text in found:
        ip = ipaddress.ip_address(str(text).split('%')[0])
        ip = getattr(ip, 'ipv4_mapped', None) or ip
        if ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast:
            raise DataError("That address points at this device itself. Use its address on your network.")


def _web_url(url: Any) -> str:
    text: str = str(url or '').strip()
    try:
        parts = urlsplit(text)
        ok = parts.scheme in ('http', 'https') and bool(parts.hostname)
        _ = parts.port
    except ValueError:
        ok = False
    if not ok:
        raise DataError('Enter a web address starting with http:// or https://')
    return text


def site_of(url: Any) -> Any:
    """What a key belongs to: scheme, host and port. None if not an address."""
    try:
        parts = urlsplit(str(url or '').strip())
        port = parts.port or {'http': 80, 'https': 443}.get(parts.scheme)
        return (parts.scheme, parts.hostname, port) if parts.hostname else None
    except ValueError:
        return None


def _get_user_url(url: str, headers: Dict[str, str], ctx: Context) -> Any:
    """GET an address the user typed: bounded in size, time and redirects.

    Errors never quote the URL, which may hold the key.
    """
    deadline = time.monotonic() + 2 * TIMEOUT
    origin = urlsplit(url)[:2]
    for _ in range(4):
        parts = urlsplit(_web_url(url))
        if ctx.guarded:
            _refuse_own_host(parts.hostname or '')
        # The key is for the site the user named, not for wherever it redirects.
        extra = headers if parts[:2] == origin else {}
        try:
            with requests.get(url, headers={**DEFAULT_HTTP_HEADERS, **extra}, timeout=TIMEOUT,
                              stream=True, allow_redirects=False) as response:
                if response.is_redirect:
                    url = urljoin(url, response.headers['location'])
                    continue
                if response.status_code in (401, 403):
                    raise DataError('The site refused the request. Check the API key.')
                if response.status_code == 404:
                    raise DataError('Nothing was found at that address (404).')
                if response.status_code >= 400:
                    raise DataError(f'The site answered with an error ({response.status_code}).')
                body = bytearray()
                # read1 returns what has arrived. iter_content waits for a full
                # chunk, so a site sending a byte a second would never time out.
                while chunk := response.raw.read1(65536, decode_content=True):
                    body += chunk
                    if len(body) > MAX_BYTES:
                        raise DataError('That address returns too much data (over 3 MB).')
                    if time.monotonic() > deadline:
                        raise DataError('The site took too long to answer.')
        except (requests.Timeout, Urllib3Timeout) as exc:
            raise DataError('The site took too long to answer.') from exc
        except (requests.RequestException, Urllib3Error, UnicodeError) as exc:
            raise DataError(f'Could not connect to {parts.hostname}.') from exc
        try:
            return json.loads(body)
        except ValueError as exc:
            raise DataError('That address did not return JSON. Look for an "API" or "JSON" '
                            'address in the site\'s documentation.') from exc
    raise DataError('That address redirects too many times.')


# ── Sports ────────────────────────────────────────────────────────────────────

def _league(settings: Dict[str, Any]) -> str:
    league = str(settings.get('league') or '')
    if league not in LEAGUES:
        raise DataError('Choose a league.')
    return LEAGUES[league][0]


def teams(league: str, ctx: Context) -> List[Dict[str, str]]:
    """``[{id, abbr, name, logo}]`` for a league, by name; kept for a month."""
    path = _league({'league': league})
    key = f"plugin_data:teams2:{path.replace('/', '_')}"  # 2: with logos
    found = ctx.cached(key, _TEAMS_MAX_AGE)
    if isinstance(found, list) and found:
        return found
    data = _known_api(f'{ESPN}/{path}/teams', {'limit': 1000}, 'the team list')
    rows = lookup(data, ['sports', 0, 'leagues', 0, 'teams']) or []
    found = []
    for row in rows:
        team = row.get('team') or {}
        if team.get('id') and team.get('abbreviation'):
            found.append({'id': str(team['id']), 'abbr': str(team['abbreviation']),
                          'name': str(team.get('displayName') or team['abbreviation']),
                          'logo': str(lookup(team, ['logos', 0, 'href']) or '')})
    found.sort(key=lambda t: t['name'])
    if found:
        ctx.store(key, found)
    return found


def _find_team(settings: Dict[str, Any], ctx: Context) -> Dict[str, str]:
    wanted = str(settings.get('team') or '').strip().lower()
    if not wanted:
        raise DataError('Choose a team.')
    everyone = teams(settings['league'], ctx)
    for name in ('abbr', 'id', 'name'):
        for team in everyone:
            if team[name].lower() == wanted:
                return team
    raise DataError(f"There is no team \"{str(settings['team'])[:40]}\" in {LEAGUES[settings['league']][1]}.")


def team_picture(league: str, team_id: Any, abbr: Any) -> str:
    """The name plugin_pictures knows a team's logo by, or '' for no team (TBD)."""
    short = re.sub(r'[^A-Z0-9]', '', str(abbr or '').upper().replace('&', 'AND'))[:12]
    return f'team/{league}/{team_id}/{short}' if short and str(team_id).isdecimal() else ''


def _event_teams(event: Any) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    competition = lookup(event, ['competitions', 0]) or {}
    return competition, [c for c in competition.get('competitors') or [] if isinstance(c, dict)]


def _score(side: Dict[str, Any], started: bool) -> str:
    if not started:
        return '-'
    score = side.get('score')
    if isinstance(score, dict):  # the team endpoint's spelling
        score = score.get('displayValue')
    return str(score) if score not in (None, '') else '0'


def _record(side: Dict[str, Any]) -> str:
    for key in ('records', 'record'):
        rows = side.get(key)
        if isinstance(rows, list) and rows and isinstance(rows[0], dict):
            return str(rows[0].get('summary') or rows[0].get('displayValue') or '')
    return ''


def _clock(moment: datetime) -> str:
    return moment.strftime('%I:%M %p').lstrip('0')


def _pick_event(events: Any, team_id: str) -> Any:
    """The team's game: a live one first, else the next, else the latest."""
    mine = [e for e in events or [] if isinstance(e, dict) and any(
        str(lookup(c, ['team', 'id'])) == team_id for c in _event_teams(e)[1])]
    order = {'in': 0, 'post': 1, 'pre': 2}

    def rank(event):
        state = lookup(event, ['competitions', 0, 'status', 'type', 'state'])
        # Of several finished games (a doubleheader, a week's list) the latest.
        age = -_start(event) if state == 'post' else _start(event)
        return order.get(state, 3), age

    return min(mine, key=rank) if mine else None


def _start(event: Any) -> int:
    text = str(lookup(event, ['date']) or lookup(event, ['competitions', 0, 'date']) or '')
    try:
        moment = datetime.fromisoformat(text.replace('Z', '+00:00'))
    except ValueError:
        return 0
    return int((moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).timestamp())


def fetch_sports(settings: Dict[str, Any], ctx: Context, fields: Any = None) -> Dict[str, Any]:
    path = _league(settings)
    team = _find_team(settings, ctx)
    sport, league = path.split('/', 1)
    try:
        board = get_espn_scoreboard(None, sport, league, cache_manager=ctx.cache,
                                    max_age=MIN_REFRESH - 5,  # older, or every other poll reads the cache
                                    timeout=TIMEOUT)
    except (requests.RequestException, ValueError) as exc:
        raise DataError('Could not reach ESPN for the scoreboard.') from exc
    event = _pick_event((board or {}).get('events'), team['id'])
    summary = ''
    if event is None:
        info = _known_api(f"{ESPN}/{path}/teams/{quote(team['id'])}", None, 'the next game')
        event = lookup(info, ['team', 'nextEvent', 0])
        summary = str(lookup(info, ['team', 'record', 'items', 0, 'summary']) or '')
    blank = {f['key']: '' for f in CATALOG['sports']['fields']}
    if not event:
        return {**blank, 'team': team['abbr'], 'record': summary, 'status': 'No game', 'state': 'none',
                'team_logo': team_picture(settings['league'], team['id'], team['abbr'])}

    competition, sides = _event_teams(event)
    mine = next((s for s in sides if str(lookup(s, ['team', 'id'])) == team['id']), {})
    other = next((s for s in sides if s is not mine), {})
    home = next((s for s in sides if s.get('homeAway') == 'home'), other)
    away = next((s for s in sides if s is not home), mine)
    kind = lookup(competition, ['status', 'type']) or lookup(event, ['status', 'type']) or {}
    state = str(kind.get('state') or 'pre')
    started = state != 'pre'
    begins = _start(event)
    local = datetime.fromtimestamp(begins, ctx.tz) if begins else None
    timed = competition.get('timeValid', event.get('timeValid', True)) is not False
    clock = _clock(local) if local and timed else 'TBD'
    day = local.strftime('%a') + f' {local.month}/{local.day}' if local else ''
    if started:
        status = str(kind.get('shortDetail') or kind.get('description') or '')
    else:
        today = datetime.now(ctx.tz).date()
        status = clock if local and local.date() == today else f'{day} {clock}'.strip()

    def abbr(side):
        return str(lookup(side, ['team', 'abbreviation']) or '')

    def logo(side):
        return team_picture(settings['league'], lookup(side, ['team', 'id']), abbr(side))

    return {
        'team': team['abbr'], 'score': _score(mine, started), 'record': _record(mine) or summary,
        'opponent': abbr(other), 'opponent_score': _score(other, started),
        'opponent_record': _record(other),
        'home': abbr(home), 'home_score': _score(home, started),
        'away': abbr(away), 'away_score': _score(away, started),
        'matchup': f'{abbr(away)} @ {abbr(home)}', 'status': status, 'state': state,
        'date': day, 'time': clock, 'starts': begins or '',
        'team_logo': team_picture(settings['league'], team['id'], team['abbr']),
        'opponent_logo': logo(other), 'away_logo': logo(away), 'home_logo': logo(home),
    }


def _sports_refresh(payload: Dict[str, Any], base: float) -> float:
    """Every 30 s during a game; otherwise rarely, but in time for the start."""
    if payload.get('state') == 'in':
        return MIN_REFRESH
    wait = max(base, 900.0)
    if payload.get('state') == 'pre' and payload.get('starts'):
        return max(base, min(wait, float(payload['starts']) - time.time()))
    return wait


# ── Weather ───────────────────────────────────────────────────────────────────

def _place(settings: Dict[str, Any], ctx: Context) -> Dict[str, Any]:
    from src.device_location import (
        COORDS_MAX_AGE, GEOCODE_RESULT_COUNT, GEOCODE_URL, pick_geocode_result)

    typed = [p.strip() for p in str(settings.get('location') or '').split(',') if p.strip()]
    if typed:
        city = typed[0]
        state = typed[1] if len(typed) > 1 else ''
        country = typed[2] if len(typed) > 2 else state
    else:
        city, state, country = (str(ctx.device_location.get(k) or '').strip()
                                for k in ('city', 'state', 'country'))
    if not city:
        raise DataError('Enter a location, or set the display\'s own location in General settings.')
    spelled = re.sub(r'[^a-z0-9]+', '_', f'{city}_{state}_{country}'.lower())
    key = f'plugin_data:place:{spelled}'
    place = ctx.cached(key, COORDS_MAX_AGE)
    if isinstance(place, dict) and 'lat' in place:
        return place
    data = _known_api(GEOCODE_URL, {'name': city, 'count': GEOCODE_RESULT_COUNT,
                                    'language': 'en', 'format': 'json'}, 'that location')
    best = pick_geocode_result((data or {}).get('results') or [], state, country)
    if best is None:
        raise DataError(f'Could not find "{city[:60]}". Try the nearest larger city.')
    place = {'lat': best['latitude'], 'lng': best['longitude'], 'name': best.get('name') or city}
    ctx.store(key, place)
    return place


def fetch_weather(settings: Dict[str, Any], ctx: Context, fields: Any = None) -> Dict[str, Any]:
    place = _place(settings, ctx)
    metric = settings.get('units') == 'celsius'
    data = _known_api('https://api.open-meteo.com/v1/forecast', {
        'latitude': place['lat'], 'longitude': place['lng'], 'timezone': 'auto', 'forecast_days': 2,
        'current': 'temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,'
                   'wind_speed_10m,is_day',
        'daily': 'weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max',
        'temperature_unit': 'celsius' if metric else 'fahrenheit',
        'wind_speed_unit': 'kmh' if metric else 'mph',
    }, 'the weather')
    now, daily = data.get('current') or {}, data.get('daily') or {}

    def whole(value, unit=''):
        return f'{round(float(value))}{unit}' if _is_number(value) else ''

    def sky(code, day=True):
        text = _WMO.get(code, '') if isinstance(code, int) else ''
        return {'Clear': 'Sunny', 'Mostly clear': 'Mostly sunny'}.get(text, text) if day else text

    def icon(code, day=True):
        name = _WMO_ICONS.get(code, '') if isinstance(code, int) else ''
        return f"weather/{name.format('day' if day else 'night')}" if name else ''

    def of_day(name, index, unit='°'):
        return whole(lookup(daily, [name, index]), unit)

    return {
        'temperature': whole(now.get('temperature_2m'), '°'),
        'feels_like': whole(now.get('apparent_temperature'), '°'),
        'condition': sky(now.get('weather_code'), bool(now.get('is_day', 1))),
        'humidity': whole(now.get('relative_humidity_2m'), '%'),
        'wind': whole(now.get('wind_speed_10m'), ' km/h' if metric else ' mph'),
        'high': of_day('temperature_2m_max', 0), 'low': of_day('temperature_2m_min', 0),
        'rain_chance': of_day('precipitation_probability_max', 0, '%'),
        'tomorrow_condition': sky(lookup(daily, ['weather_code', 1])),
        'tomorrow_high': of_day('temperature_2m_max', 1), 'tomorrow_low': of_day('temperature_2m_min', 1),
        'location': place['name'],
        'icon': icon(now.get('weather_code'), bool(now.get('is_day', 1))),
        'tomorrow_icon': icon(lookup(daily, ['weather_code', 1])),
    }


# ── Crypto ────────────────────────────────────────────────────────────────────

def _price(value: Any, sign: str) -> str:
    amount = float(value)
    places = 0 if amount >= 1000 else 2 if amount >= 1 else 5
    return f'{sign}{amount:,.{places}f}'


def fetch_crypto(settings: Dict[str, Any], ctx: Context, fields: Any = None) -> Dict[str, Any]:
    symbol = str(settings.get('symbol') or '').strip().upper()
    currency = str(settings.get('currency') or 'USD')
    if not re.fullmatch(r'[A-Z0-9]{1,12}', symbol) or currency not in _CURRENCY_SIGNS:
        raise DataError('Enter a coin symbol, such as BTC.')
    data = _known_api(f'https://api.exchange.coinbase.com/products/{symbol}-{currency}/stats',
                      None, f'{symbol} in {currency}')
    try:
        opened, last = float(data['open']), float(data['last'])
        sign = _CURRENCY_SIGNS[currency]
        return {'symbol': symbol, 'price': _price(last, sign),
                'change': f'{(last / opened - 1) * 100:+.1f}%' if opened else '',
                'high': _price(data['high'], sign), 'low': _price(data['low'], sign)}
    except (KeyError, TypeError, ValueError) as exc:
        raise DataError(f'No price for {symbol} in {currency}.') from exc


# ── Home Assistant and any address ────────────────────────────────────────────

def _ha_entity(row: Dict[str, Any]) -> Dict[str, Any]:
    attributes = row.get('attributes') or {}
    unit = str(attributes.get('unit_of_measurement') or '')
    state = str(row.get('state') or '')
    if state in ('unavailable', 'unknown'):
        state = ''
    elif not unit and not _is_number(state):
        state = state.replace('_', ' ').capitalize()
    return {'state': state, 'text': f"{state}{'' if unit[:1] in '°%' else ' '}{unit}" if state and unit else state,
            'name': str(attributes.get('friendly_name') or row.get('entity_id') or '')}


def _ha_get(settings: Dict[str, Any], ctx: Context, path: str) -> Any:
    token = str(settings.get('api_key') or '').strip()
    if not token:
        raise DataError('Enter a Home Assistant access token.')
    base = _web_url(settings.get('address')).rstrip('/')
    return _get_user_url(f'{base}/api/{path}', {'Authorization': f'Bearer {token}'}, ctx)


def fetch_homeassistant(settings: Dict[str, Any], ctx: Context, fields: Any = None) -> Dict[str, Any]:
    if fields is None:  # testing: everything there is to choose from
        rows = _ha_get(settings, ctx, 'states')
        if not isinstance(rows, list):
            raise DataError('That address is not Home Assistant.')
        return {str(r['entity_id']): _ha_entity(r) for r in rows
                if isinstance(r, dict) and r.get('entity_id')}
    result, failed = {}, None
    for entity in sorted({str(f['path'][0]) for f in fields if f.get('path')}):
        try:
            row = _ha_get(settings, ctx, f'states/{quote(entity)}')
            result[entity] = _ha_entity(row if isinstance(row, dict) else {})
        except DataError as exc:
            failed = exc  # one removed sensor must not blank the others
    if failed and not result:
        raise failed
    return result


def fetch_url(settings: Dict[str, Any], ctx: Context, fields: Any = None) -> Any:
    url, key = _web_url(settings.get('url')), str(settings.get('api_key') or '').strip()
    headers = {}
    if '{key}' in (urlsplit(url).hostname or ''):
        # Errors name the site, and so would show the key.
        raise DataError('The key cannot be part of the site name.')
    if '{key}' in url:
        if not key:
            raise DataError('This address needs its API key.')
        url = url.replace('{key}', quote(key, safe=''))
    elif key:
        name = str(settings.get('key_header') or 'Authorization').strip()
        if not re.fullmatch(r'[A-Za-z0-9-]{1,60}', name) or not key.isprintable():
            raise DataError('The key or its header name has characters that cannot be sent.')
        plain = name.lower() != 'authorization' or ' ' in key
        headers[name] = key if plain else f'Bearer {key}'
    return _get_user_url(url, headers, ctx)


FETCHERS: Dict[str, Callable[..., Any]] = {
    'sports': fetch_sports, 'weather': fetch_weather, 'crypto': fetch_crypto,
    'homeassistant': fetch_homeassistant, 'url': fetch_url,
}


# ── Designing ─────────────────────────────────────────────────────────────────

def _leaves(node: Any, path: List[Any], out: List[Dict[str, Any]]) -> None:
    if len(out) >= MAX_OFFERED or len(path) > 10:
        return
    if isinstance(node, dict):
        for key, value in node.items():
            _leaves(value, path + [key], out)
    elif isinstance(node, list):
        if len(node) > 1 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in node):
            out.append({'path': path, 'label': 'All values, for a Sparkline', 'value': format_value(node)[:80]})
        for index, value in enumerate(node[:25]):
            _leaves(value, path + [index], out)
    elif node is not None and node != '':
        out.append({'path': path, 'label': '', 'value': format_value(node)[:80]})


def probe(kind: str, settings: Dict[str, Any], ctx: Context) -> List[Dict[str, Any]]:
    """Fetch once and list the values on offer: ``[{path, label, value, key}]``."""
    payload = FETCHERS[kind](settings, ctx)
    if CATALOG[kind]['fields']:
        return [{**f, 'value': format_value(payload.get(f['key']))} for f in CATALOG[kind]['fields']]
    if kind == 'homeassistant':
        return [{'path': [entity, 'text'], 'label': row['name'], 'value': format_value(row['text']),
                 'key': slug(entity.split('.', 1)[-1])}
                for entity, row in sorted(payload.items(), key=lambda item: item[1]['name'].lower())]
    found: List[Dict[str, Any]] = []
    _leaves(payload, [], found)
    for row in found:
        names = [str(p) for p in row['path'] if not isinstance(p, int)]
        row['label'] = row['label'] or ' › '.join(str(p) for p in row['path']) or 'Value'
        row['key'] = slug(names[-1] if names else 'value')
    return found


def slug(text: str) -> str:
    return re.sub(r'_+', '_', re.sub(r'[^a-z0-9]', '_', str(text).lower())).strip('_')[:40] or 'value'


_SOURCE_ID_RE = re.compile(r'[a-z][a-z0-9_]{0,30}')
_FIELD_KEY_RE = re.compile(r'[a-z][a-z0-9_]{0,79}')
#: Query parameters that carry a credential.
_KEY_PARAM_RE = re.compile(r'(^|[_-])(api_?key|app_?id|key|token|secret|password|auth)$', re.IGNORECASE)


def key_in_url(url: str) -> Optional[str]:
    """The name of a query parameter that looks like it holds a key, if any."""
    try:
        parts = urlsplit(url)
        if parts.username or parts.password:
            return 'user name'
        for name, value in parse_qsl(parts.query):
            if _KEY_PARAM_RE.search(name) and value and '{key}' not in value:
                return name
    except ValueError:
        pass
    return None


def clean_sources(raw: Any, taken: Any = ()) -> List[Dict[str, Any]]:
    """A design's sources reduced to what a plugin may hold, or DataError.

    Only known settings survive, and a secret never does, so nothing else a
    design file carries reaches generated code or a shared ZIP.
    """
    if not raw:
        return []
    if not isinstance(raw, list) or len(raw) > MAX_SOURCES:
        raise DataError(f'A plugin can have up to {MAX_SOURCES} data sources.')
    # Two separate sets: "weather_location" may be both the setting and the
    # value shown. Neither may share a name with one of the design's own settings.
    settings_used, values_used = set(taken), set(taken)
    result = []

    def claim(key: str, used: set) -> None:
        if key in used:
            raise DataError(f'The name "{key}" is used twice. Rename one of them.')
        used.add(key)

    for source in raw:
        if not isinstance(source, dict) or source.get('type') not in CATALOG:
            raise DataError('The design has a data source this version does not know.')
        sid, spec = str(source.get('id') or ''), CATALOG[source['type']]
        if not _SOURCE_ID_RE.fullmatch(sid):
            raise DataError('A data source name must be lowercase letters, numbers and underscores.')
        found = source.get('settings')
        given: Dict[str, Any] = found if isinstance(found, dict) else {}
        settings = {}
        for setting in spec['settings']:
            claim(f"{sid}_{setting['key']}", settings_used)
            if setting['type'] == 'secret':
                continue
            value = str(given.get(setting['key'], setting.get('default', '')) or '').strip()[:1000]
            if setting['type'] == 'select' and value not in [o[0] for o in setting['options']]:
                value = setting['default']
            settings[setting['key']] = value
        for name in ('url', 'address'):
            leak = key_in_url(settings.get(name, ''))
            if leak:
                raise DataError(f'The address holds a key ("{leak}"). Move the key to the API key box and '
                                'write {key} in its place, so it is not shared with the plugin.')
        rows = source.get('fields') or []
        if not isinstance(rows, list) or len(rows) > MAX_FIELDS:
            raise DataError(f'A data source can have up to {MAX_FIELDS} values.')
        fields = []
        for row in rows:
            row = row if isinstance(row, dict) else {}
            key, path = str(row.get('key') or ''), row.get('path')
            if not _FIELD_KEY_RE.fullmatch(key) or keyword.iskeyword(key):
                raise DataError(f'"{key[:40]}" cannot be used as a value name.')
            if (not isinstance(path, list) or len(path) > 12
                    or not all(isinstance(p, (str, int)) and len(str(p)) <= 200 for p in path)):
                raise DataError(f'The value "{key}" does not say where it comes from.')
            claim(key, values_used)
            field: Dict[str, Any] = {'key': key, 'path': path}
            for name in ('prefix', 'suffix'):
                if row.get(name):
                    field[name] = str(row[name])[:20]
            if str(row.get('decimals', '')) in ('0', '1', '2', '3', '4'):
                field['decimals'] = int(row['decimals'])
            fields.append(field)
        try:
            refresh = int(source.get('refresh') or spec['refresh'])
        except (TypeError, ValueError):
            refresh = spec['refresh']
        result.append({'id': sid, 'type': source['type'], 'settings': settings, 'fields': fields,
                       'refresh': max(MIN_REFRESH, min(refresh, 86400))})
    return result


def settings_schema(sources: List[Dict[str, Any]]) -> Dict[str, Any]:
    """config_schema.json properties that let the plugin's user change sources."""
    properties: Dict[str, Any] = {}
    for source in sources:
        spec = CATALOG[source['type']]
        for setting in spec['settings']:
            prop: Dict[str, Any] = {'type': 'string', 'title': f"{spec['label']}: {setting['label']}",
                                    'default': source['settings'].get(setting['key'], '')}
            if setting.get('help'):
                prop['description'] = setting['help']
            if setting['type'] == 'select':
                prop['enum'] = [o[0] for o in setting['options']]
            if setting['type'] == 'secret':
                prop['x-secret'] = True
            if setting.get('advanced'):
                prop['x-advanced'] = True
            properties[f"{source['id']}_{setting['key']}"] = prop
    return properties


# ── Running ───────────────────────────────────────────────────────────────────

class PluginData:
    """Keeps a generated plugin's values fresh. See the module docstring."""

    def __init__(self, sources: List[Dict[str, Any]], plugin: Any, clock: Callable[[], float] = time.time):
        self.sources = sources
        self.plugin = plugin
        self._clock = clock
        self._state: Dict[str, Dict[str, Any]] = {
            s['id']: {'values': {}, 'at': 0.0, 'due': 0.0, 'failures': 0, 'using': None, 'error': None,
                      'account': ''}
            for s in sources}

    def _settings(self, source: Dict[str, Any]) -> Dict[str, Any]:
        config = self.plugin.config if isinstance(self.plugin.config, dict) else {}
        found = {}
        for setting in CATALOG[source['type']]['settings']:
            value = config.get(f"{source['id']}_{setting['key']}")
            found[setting['key']] = value if value is not None else source['settings'].get(setting['key'], '')
        return found

    def _cache_key(self, source: Dict[str, Any]) -> str:
        return f"{self.plugin.plugin_id}:plugin_data:{source['id']}"

    def _context(self) -> Context:
        from src.common.sports_timezone import resolve_timezone
        shared = self.plugin.global_config
        try:
            tz = resolve_timezone(self.plugin.config, self.plugin.plugin_manager, self.plugin.cache_manager,
                                  plugin_label=self.plugin.plugin_id)
        except Exception:  # noqa: BLE001 - times in UTC beat no scores
            logger.debug('Could not work out the timezone', exc_info=True)
            tz = None
        return Context(self.plugin.cache_manager, shared.get('location'), tz)

    def update(self) -> None:
        """Fetch what is due. Never raises: a source that fails keeps its values."""
        now, context = self._clock(), None
        for source in self.sources:
            state = self._state[source['id']]
            settings = self._settings(source)
            context = context or self._context()
            if settings != state['using']:
                # Another team or city: the old values are wrong, not just old.
                state.update(values={}, at=0.0, due=0.0, failures=0, using=settings, error=None,
                             account=self._account(source, settings))
                self._restore(source, state, settings, context)
            if now < state['due']:
                continue
            try:
                payload = FETCHERS[source['type']](settings, context, source['fields'])
            except Exception as exc:  # noqa: BLE001 - see the docstring
                state['failures'] += 1
                state['due'] = now + min(RETRY_MAX, RETRY_FIRST * 2 ** min(state['failures'] - 1, 6))
                known = isinstance(exc, DataError)
                error = exc.user_message if isinstance(exc, DataError) else type(exc).__name__
                if error != state['error']:  # once, not every minute of an outage
                    self.plugin.logger.warning('%s: %s', source['id'], error, exc_info=not known)
                state['error'] = error
                continue
            refresh = float(source['refresh'])
            if source['type'] == 'sports':
                refresh = _sports_refresh(payload, refresh)
            state.update(values=field_values(source, payload), at=now, due=now + refresh, failures=0, error=None)
            context.store(self._cache_key(source), {
                'using': self._public(source, settings), 'account': state['account'], 'values': state['values'], 'at': now})

    @staticmethod
    def _public(source: Dict[str, Any], settings: Dict[str, Any]) -> Dict[str, Any]:
        secret = {s['key'] for s in CATALOG[source['type']]['settings'] if s['type'] == 'secret'}
        return {k: v for k, v in settings.items() if k not in secret}

    def _account(self, source: Dict[str, Any], settings: Dict[str, Any]) -> str:
        """Tells one key from another without revealing it, so that values
        fetched with one key are not shown after changing to another."""
        public = self._public(source, settings)
        private = json.dumps({k: str(v) for k, v in settings.items() if k not in public and v}, sort_keys=True)
        if private == '{}':
            return ''
        return hashlib.pbkdf2_hmac('sha256', private.encode(), self._cache_key(source).encode(), 20_000).hex()

    def _restore(self, source: Dict[str, Any], state: Dict[str, Any], settings: Dict[str, Any],
                 context: Context) -> None:
        saved = context.cached(self._cache_key(source), MAX_STALE)
        if (isinstance(saved, dict) and saved.get('using') == self._public(source, settings)
                and saved.get('account') == state['account']
                and isinstance(saved.get('values'), dict)):
            state.update(values=saved['values'], at=to_number(saved.get('at')))

    def values(self) -> Dict[str, str]:
        """Every value the design shows, ready to draw."""
        now, result = self._clock(), {}
        for source in self.sources:
            state = self._state[source['id']]
            fresh = now - state['at'] <= MAX_STALE
            for field in source['fields']:
                result[field['key']] = state['values'].get(field['key'], MISSING) if fresh else MISSING
        return result
