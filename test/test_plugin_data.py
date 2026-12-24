"""Live data for Composer plugins (src/common/plugin_data.py), end to end:
fetching, what a design may contain, and the plugin generated from it."""
import contextlib
import gzip
import io
import json
import logging
import socket
import threading
import time
import zipfile
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.common import plugin_data as pd

ROOT = Path(__file__).resolve().parent.parent


class Cache(dict):
    def get(self, key, max_age=None, memory_ttl=None):
        return dict.get(self, key)

    def set(self, key, value, ttl=None):
        self[key] = json.loads(json.dumps(value))  # as the disk would


# ── A server to talk to ──────────────────────────────────────────────────────

@pytest.fixture
def server():
    """Answers from ``server.routes[path] = (status, headers, body)``; logs requests."""
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append((self.path, dict(self.headers)))
            status, headers, body = routes.get(self.path, (404, {}, b'{}'))
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except OSError:
                pass  # the client hung up on an answer that is too long

        def log_message(self, *args):
            pass

    routes, seen = {}, []
    http = HTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    yield SimpleNamespace(routes=routes, seen=seen, url=f'http://127.0.0.1:{http.server_port}')
    http.shutdown()
    http.server_close()


def ok(value):
    return 200, {'Content-Type': 'application/json'}, json.dumps(value).encode()


def test_key_goes_in_the_header_or_in_the_address(server):
    server.routes['/a'] = server.routes['/b?k=s%26cret'] = ok({'n': 1})
    pd.fetch_url({'url': server.url + '/a', 'api_key': 's&cret'}, pd.Context())
    pd.fetch_url({'url': server.url + '/a', 'api_key': 'abc', 'key_header': 'X-Api-Key'}, pd.Context())
    pd.fetch_url({'url': server.url + '/b?k={key}', 'api_key': 's&cret'}, pd.Context())
    headers = [h for _, h in server.seen]
    assert headers[0]['Authorization'] == 'Bearer s&cret'
    assert headers[1]['X-Api-Key'] == 'abc' and 'Authorization' not in headers[1]
    assert 'Authorization' not in headers[2]


def test_key_does_not_follow_a_redirect_to_another_site(server):
    port = server.url.rsplit(':', 1)[1]
    server.routes['/here'] = (302, {'Location': '/there'}, b'')
    server.routes['/away'] = (302, {'Location': f'http://localhost:{port}/there'}, b'')
    server.routes['/there'] = ok({'n': 1})
    for path in ('/here', '/away'):
        assert pd.fetch_url({'url': server.url + path, 'api_key': 'k'}, pd.Context()) == {'n': 1}
    arrived = [h.get('Authorization') for p, h in server.seen if p == '/there']
    assert arrived == ['Bearer k', None]


@pytest.mark.parametrize('route, words', [
    ((200, {}, b'<html>'), 'did not return JSON'),
    ((401, {}, b'{}'), 'API key'),
    ((500, {}, b'{}'), '500'),
    ((200, {}, b'"' + b'x' * (pd.MAX_BYTES + 10) + b'"'), 'too much data'),
    ((302, {'Location': '/x'}, b''), 'too many times'),
    ((302, {'Location': 'file:///etc/passwd'}, b''), 'http://'),
])
def test_failures_are_explained_without_the_key(server, route, words):
    server.routes['/x?k=sesame'] = server.routes['/x'] = route
    with pytest.raises(pd.DataError) as error:
        pd.fetch_url({'url': server.url + '/x?k={key}', 'api_key': 'sesame'}, pd.Context())
    assert words in error.value.user_message and 'sesame' not in error.value.user_message


def test_testing_refuses_this_device_but_a_plugin_may_use_it(server):
    server.routes['/a'] = ok({'n': 1})
    assert pd.fetch_url({'url': server.url + '/a'}, pd.Context()) == {'n': 1}
    for url in (server.url + '/a', 'http://localhost/a', 'http://0.0.0.0/', 'http://169.254.169.254/',
                'http://[::1]/', 'http://[::ffff:127.0.0.1]/'):
        with pytest.raises(pd.DataError, match='this device itself'):
            pd.fetch_url({'url': url}, pd.Context(guarded=True))
    assert len(server.seen) == 1


def test_home_assistant_lists_everything_then_fetches_only_what_is_used(server):
    def entity(name, state, **attributes):
        return {'entity_id': name, 'state': state, 'attributes': attributes}
    temp = entity('sensor.porch', '71.5', friendly_name='Porch', unit_of_measurement='°F')
    door = entity('binary_sensor.door', 'not_home', friendly_name='Door')
    server.routes['/api/states'] = ok([temp, door, entity('sensor.gone', 'unavailable')])
    server.routes['/api/states/sensor.porch'] = ok(temp)
    settings = {'address': server.url + '/', 'api_key': 'tok'}
    offered = {v['label']: v for v in pd.probe('homeassistant', settings, pd.Context())}
    assert offered['Porch']['value'] == '71.5°F' and offered['Porch']['key'] == 'porch'
    assert offered['Door']['value'] == 'Not home' and offered['sensor.gone']['value'] == pd.MISSING

    server.seen.clear()
    fields = [{'key': 'a', 'path': ['sensor.porch', 'text']}, {'key': 'b', 'path': ['sensor.removed', 'text']}]
    values = pd.field_values({'fields': fields}, pd.fetch_homeassistant(settings, pd.Context(), fields))
    assert values == {'a': '71.5°F', 'b': pd.MISSING}  # a removed sensor does not blank the other
    assert [p for p, _ in server.seen] == ['/api/states/sensor.porch', '/api/states/sensor.removed']


def test_probe_offers_every_value_in_a_document(server):
    server.routes['/j'] = ok({'now': {'temp': 71.25, 'ok': True}, 'days': [{'hi': 80}, {'hi': 82}],
                              'trend': [1, 2.5, 3], 'none': None})
    rows = {tuple(r['path']): r for r in pd.probe('url', {'url': server.url + '/j'}, pd.Context())}
    assert rows[('now', 'temp')]['value'] == '71.25' and rows[('now', 'temp')]['key'] == 'temp'
    assert rows[('days', 1, 'hi')]['value'] == '82'
    assert rows[('trend',)]['value'] == '1,2.5,3'
    assert ('none',) not in rows


# ── Sports ───────────────────────────────────────────────────────────────────

def game(state, start, score=('0', '0'), ids=('27', '1')):
    def side(team_id, abbr, where, points):
        return {'homeAway': where, 'score': points, 'team': {'id': team_id, 'abbreviation': abbr},
                'records': [{'summary': '5-9'}]}
    return {'date': start.strftime('%Y-%m-%dT%H:%MZ'), 'competitions': [{
        'status': {'type': {'state': state, 'shortDetail': 'Q3 4:12'}},
        'competitors': [side(ids[1], 'ATL', 'home', score[1]), side(ids[0], 'TB', 'away', score[0])]}]}


@pytest.fixture
def sports(monkeypatch):
    now = datetime.now(timezone.utc)
    board = {'events': []}
    monkeypatch.setattr(pd, 'teams', lambda league, ctx: [{'id': '27', 'abbr': 'TB', 'name': 'Tampa Bay Buccaneers'}])
    monkeypatch.setattr(pd, 'get_espn_scoreboard', lambda *a, **k: board)
    monkeypatch.setattr(pd, '_known_api', lambda *a, **k: {'team': {}})
    return SimpleNamespace(board=board, now=now, get=lambda team='tb': pd.fetch_sports(
        {'league': 'nfl', 'team': team}, pd.Context()))


def test_a_live_game_wins_over_a_finished_and_a_future_one(sports):
    hour = timedelta(hours=1)
    sports.board['events'] = [game('post', sports.now - 5 * hour, ('3', '6')),
                              game('pre', sports.now + 48 * hour), game('in', sports.now - hour, ('24', '17')),
                              game('in', sports.now, ids=('8', '9'))]
    got = sports.get()
    assert (got['score'], got['opponent_score'], got['opponent'], got['status']) == ('24', '17', 'ATL', 'Q3 4:12')
    assert (got['away'], got['home'], got['matchup']) == ('TB', 'ATL', 'TB @ ATL')
    assert pd._sports_refresh(got, 60) == pd.MIN_REFRESH


def test_before_the_game_there_is_a_start_time_and_no_score(sports):
    sports.board['events'] = [game('pre', sports.now + timedelta(days=3))]
    got = sports.get('Tampa Bay Buccaneers')
    assert got['score'] == '-' and got['date'] in got['status'] and got['time'] in got['status']
    assert pd._sports_refresh(got, 60) == 900
    sports.board['events'] = [game('pre', sports.now + timedelta(seconds=300))]
    assert 60 <= pd._sports_refresh(sports.get(), 60) <= 300  # wakes up for the start


def test_no_game_and_unknown_team(sports):
    assert sports.get()['status'] == 'No game'
    with pytest.raises(pd.DataError, match='no team "XX"'):
        sports.get('XX')


# ── Values ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize('value, number', [
    ('72°', 72), ('-4.5%', -4.5), ('$46,863', 46863), ('--', 0), ('', 0), (None, 0), (7, 7), ('+1.7%', 1.7)])
def test_to_number(value, number):
    assert pd.to_number(value) == number


def test_format_value():
    assert pd.format_value(1234.5678, {'decimals': 1, 'prefix': '$'}) == '$1,234.6'
    assert pd.format_value('12.0', {'decimals': 0, 'suffix': 'W'}) == '12W'
    assert pd.format_value(3.10) == '3.1' and pd.format_value(100) == '100' and pd.format_value(100.0) == '100'
    assert pd.format_value(True) == 'Yes'
    for nothing in (None, '', {}, []):
        assert pd.format_value(nothing, {'suffix': 'W'}) == pd.MISSING


# ── What a design may hold ───────────────────────────────────────────────────

def source(**over):
    return {'id': 'feed', 'type': 'url', 'settings': {'url': 'https://x.test/a'},
            'fields': [{'key': 'feed_temp', 'path': ['now', 'temp']}], **over}


def test_clean_sources_drops_secrets_and_strangers():
    raw = source(secret='s', extra=1, refresh=1)
    raw['settings'].update(api_key='sesame', other='x')
    clean, = pd.clean_sources([raw])
    assert 'sesame' not in json.dumps(clean) and set(clean['settings']) == {'url', 'key_header'}
    assert set(clean) == {'id', 'type', 'settings', 'fields', 'refresh'} and clean['refresh'] == pd.MIN_REFRESH


@pytest.mark.parametrize('bad', [
    {'id': 'Feed'}, {'id': 'a-b'}, {'type': 'ftp'}, {'fields': [{'key': 'class', 'path': []}]},
    {'fields': [{'key': 'x"); import os', 'path': ['a']}]}, {'fields': [{'key': 'a', 'path': 'now'}]},
    {'fields': [{'key': 'a', 'path': [{}]}]}, {'fields': [{'key': 'taken', 'path': ['a']}]},
    {'fields': [{'key': 'a', 'path': ['a']}, {'key': 'a', 'path': ['b']}]}, {'fields': 'x'},
    {'settings': {'url': 'https://x.test/a?api_key=sesame'}}, {'settings': {'url': 'https://me:pw@x.test/'}},
])
def test_clean_sources_refuses(bad):
    with pytest.raises(pd.DataError) as error:
        pd.clean_sources([source(**bad)], taken=['taken'])
    assert 'sesame' not in error.value.user_message


@pytest.mark.parametrize('kind', [k for k, v in pd.CATALOG.items() if v['fields']])
def test_every_ready_made_value_can_be_used_at_once(kind):
    spec = pd.CATALOG[kind]
    fields = [{**f, 'key': f"{spec['id']}_{f['key']}"} for f in spec['fields']]
    clean, = pd.clean_sources([{'id': spec['id'], 'type': kind, 'settings': {}, 'fields': fields}])
    assert len(clean['fields']) == len(fields)


def test_a_design_setting_cannot_share_a_name_with_a_source():
    for taken in ('feed_url', 'feed_temp'):
        with pytest.raises(pd.DataError, match='used twice'):
            pd.clean_sources([source()], taken=[taken])


def test_to_number_reads_exponents_and_is_always_finite():
    assert pd.to_number('5e1') == 50 and pd.to_number('5e') == 5
    assert pd.to_number('1e999') == 0 and pd.to_number(float('nan')) == 0


@pytest.mark.parametrize('text,shown', [
    ('82°', '82'), ('São Paulo', 'Sao Paulo'), ('−3', '-3'), ('€5', 'EUR 5'), ('日', '?'), (7, '7')])
def test_the_small_font_is_only_given_characters_it_has(text, shown):
    assert pd.small_text(text) == shown


def test_key_placeholder_is_not_mistaken_for_a_key():
    assert pd.clean_sources([source(settings={'url': 'https://x.test/a?api_key={key}&city=x'})])


def test_a_site_that_dribbles_does_not_hold_up_the_display(monkeypatch):
    listener = socket.create_server(('127.0.0.1', 0))
    stop = threading.Event()

    def dribble():
        client, _ = listener.accept()
        with client:
            client.recv(4096)
            client.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 100000\r\n\r\n')
            try:
                while not stop.wait(0.05):
                    client.sendall(b'1')
            except OSError:
                pass
    thread = threading.Thread(target=dribble, daemon=True)
    thread.start()
    monkeypatch.setattr(pd, 'TIMEOUT', 0.3)
    began = time.monotonic()
    try:
        with pytest.raises(pd.DataError, match='too long'):
            pd.fetch_url({'url': f'http://127.0.0.1:{listener.getsockname()[1]}/'}, pd.Context())
        assert time.monotonic() - began < 3
    finally:
        stop.set()
        thread.join(5)
        listener.close()


def test_a_compressed_answer_is_read_whole(server):
    body = json.dumps({'rows': [str(n) * 9 for n in range(30000)]}).encode()
    server.routes['/z'] = (200, {'Content-Encoding': 'gzip'}, gzip.compress(body))
    assert pd.fetch_url({'url': server.url + '/z'}, pd.Context()) == json.loads(body)


def test_a_key_cannot_be_part_of_the_site_name():
    # Every connection error names the site.
    with pytest.raises(pd.DataError) as error:
        pd.fetch_url({'url': 'https://{key}.example.invalid/x', 'api_key': 'sesame'}, pd.Context())
    assert 'sesame' not in str(error.value)


def test_a_live_game_is_fetched_at_every_poll(sports, monkeypatch):
    used = {}
    monkeypatch.setattr(pd, 'get_espn_scoreboard', lambda *a, **k: used.update(k) or {'events': []})
    with contextlib.suppress(pd.DataError):
        pd.fetch_sports({'league': 'nfl', 'team': 'TB'}, pd.Context(Cache()))
    assert used['max_age'] < pd.MIN_REFRESH


# ── Keeping values fresh ─────────────────────────────────────────────────────

@pytest.fixture
def running(monkeypatch):
    calls, answer, now = [], {'value': {'now': {'temp': 71}}}, [1000.0]

    def fetch(settings, ctx, fields):
        calls.append(dict(settings))
        if isinstance(answer['value'], Exception):
            raise answer['value']
        return answer['value']
    monkeypatch.setitem(pd.FETCHERS, 'url', fetch)
    plugin = SimpleNamespace(plugin_id='p', config={}, global_config={}, plugin_manager=None,
                             cache_manager=Cache(), logger=logging.getLogger('test.plugin_data'))

    def start():
        return pd.PluginData(pd.clean_sources([source(refresh=300)]), plugin, clock=lambda: now[0])
    return SimpleNamespace(calls=calls, answer=answer, now=now, plugin=plugin, start=start, data=start())


def test_fetches_when_due_and_keeps_the_last_good_value(running, caplog):
    r = running
    assert r.data.values() == {'feed_temp': pd.MISSING}
    r.data.update()
    r.data.update()
    assert r.data.values() == {'feed_temp': '71'} and len(r.calls) == 1

    r.answer['value'] = pd.DataError('Site is down.')
    r.now[0] += 301
    r.data.update()
    r.data.update()  # backing off
    assert len(r.calls) == 2 and r.data.values() == {'feed_temp': '71'}
    for _ in range(5):
        r.now[0] += pd.RETRY_MAX
        r.data.update()
    assert caplog.text.count('Site is down.') == 1
    r.now[0] += pd.MAX_STALE
    assert r.data.values() == {'feed_temp': pd.MISSING}  # too old to pass off as current

    r.answer['value'] = {'now': {'temp': 60}}
    r.data.update()
    assert r.data.values() == {'feed_temp': '60'}


def test_values_survive_a_restart_but_not_a_change_of_settings(running):
    r = running
    r.plugin.config = {'feed_api_key': 'sesame'}
    r.data.update()
    assert 'sesame' not in json.dumps(r.plugin.cache_manager)
    r.answer['value'] = ValueError('boom')
    again = r.start()
    again.update()
    assert again.values() == {'feed_temp': '71'}
    r.plugin.config = {'feed_url': 'https://other.test/'}
    again.update()  # at once, not when next due
    assert r.calls[-1]['url'] == 'https://other.test/' and again.values() == {'feed_temp': pd.MISSING}


def test_values_fetched_with_one_key_are_not_shown_for_another(running):
    r = running
    r.plugin.config = {'feed_api_key': 'mine'}
    r.data.update()
    r.answer['value'] = pd.DataError('refused')
    r.plugin.config = {'feed_api_key': 'theirs'}
    r.data.update()
    assert r.data.values() == {'feed_temp': pd.MISSING}
    restarted = r.start()
    restarted.update()
    assert restarted.values() == {'feed_temp': pd.MISSING}
    r.plugin.config = {'feed_api_key': 'mine'}
    r.data.update()
    assert r.data.values() == {'feed_temp': '71'}


# ── The generated plugin ─────────────────────────────────────────────────────

def design(**source_over):
    bound = {'source': 'config', 'key': 'feed_temp'}
    return {
        'metadata': {'id': f'live-{abs(hash(str(source_over))) % 10**8}', 'name': 'Live', 'author': 'me'},
        'elements': [{'id': i, 'type': t, 'x': 0, 'y': i * 4, 'binding': bound, 'text': '{feed_temp} now'}
                     for i, t in enumerate(('text', 'dynamic_text', 'gauge', 'progress_bar', 'pips',
                                            'sparkline', 'countdown'))],
        'dataModel': {'configVars': [], 'dataSources': [source(**source_over)]},
    }


@pytest.fixture
def composer(tmp_path, monkeypatch):
    from flask import Flask

    from web_interface.blueprints import composer as C
    app = Flask(__name__, template_folder=str(ROOT / 'web_interface/templates'))
    for name, value in (('plugins_dir', tmp_path), ('project_root', ROOT), ('config_manager', None),
                        ('plugin_catalog', None), ('cache_manager', Cache())):
        monkeypatch.setattr(C.composer_bp, name, value)
    app.register_blueprint(C.composer_bp, url_prefix='/composer')
    return app.test_client()


@pytest.mark.parametrize('temp, shown', [(71, '71'), (None, pd.MISSING), ('n/a', 'n/a')])
def test_generated_plugin_draws_live_values(composer, tmp_path, running, temp, shown):
    from src.plugin_system.testing import MockCacheManager
    from src.plugin_system.testing.harness import _instantiate
    from src.plugin_system.testing.visual_display_manager import VisualTestDisplayManager
    body = design(refresh=300 + len(shown))
    assert composer.post('/composer/api/install', json=body).status_code == 200
    target = tmp_path / body['metadata']['id']
    manifest = json.loads((target / 'manifest.json').read_text())
    display = VisualTestDisplayManager(width=128, height=32)
    plugin = _instantiate(manifest['id'], manifest, target, {'enabled': True}, {}, display, MockCacheManager())
    errors = []
    plugin.logger = SimpleNamespace(error=lambda *a, **k: errors.append(a), warning=lambda *a, **k: None)
    drawn = []
    display.draw_text = lambda text, **kw: drawn.append(text)
    plugin.display(force_clear=True)  # before any data
    running.answer['value'] = {'now': {'temp': temp}}
    plugin.update()
    plugin.display(force_clear=True)
    assert errors == []
    assert f'{pd.MISSING} now' in drawn and f'{shown} now' in drawn


def test_settings_become_plugin_settings_and_no_key_leaves(composer, tmp_path):
    body = design(secret='sesame')
    body['dataModel']['dataSources'][0]['settings']['api_key'] = 'sesame'
    response = composer.post('/composer/api/generate', json=body)
    with zipfile.ZipFile(io.BytesIO(response.data)) as archive:
        files = {Path(n).name: archive.read(n).decode() for n in archive.namelist()}
    assert not [n for n, text in files.items() if 'sesame' in text]
    properties = json.loads(files['config_schema.json'])['properties']
    assert properties['feed_url']['default'] == 'https://x.test/a'
    assert properties['feed_api_key'] == {**properties['feed_api_key'], 'x-secret': True, 'default': ''}
    assert composer.post('/composer/api/install', json=body).status_code == 200
    assert 'sesame' not in ''.join(p.read_text() for p in tmp_path.rglob('*') if p.is_file())
    state = composer.get(f"/composer/api/load/{body['metadata']['id']}").get_json()['state']
    assert state['dataModel']['dataSources'][0]['fields'] == body['dataModel']['dataSources'][0]['fields']


def test_bad_source_is_explained(composer):
    response = composer.post('/composer/api/preview', json=design(settings={'url': 'https://x.test/?token=sesame'}))
    assert response.status_code == 422 and '{key}' in response.get_json()['message']


def test_data_routes(composer, server, monkeypatch):
    types = composer.get('/composer/api/data/catalog').get_json()['types']
    assert set(types) == set(pd.FETCHERS)
    assert composer.get('/composer/api/data/teams/curling').status_code == 404
    for body in ({}, [], {'type': 'nope', 'settings': {}}, {'type': ['url'], 'settings': {}}, {'type': 'url'}):
        assert composer.post('/composer/api/data/test', json=body).status_code == 400

    def test(**settings):
        return composer.post('/composer/api/data/test', json={'type': 'url', 'settings': settings})
    assert 'this device' in test(url=server.url + '/a').get_json()['message']
    monkeypatch.setattr(pd, '_refuse_own_host', lambda host: None)
    server.routes['/a'] = ok({'temp': 5})
    assert test(url=server.url + '/a').get_json()['values'][0]['value'] == '5'
    monkeypatch.setitem(pd.FETCHERS, 'url', lambda *a: 1 / 0)
    assert test(url='x').status_code == 502


def test_catalog_samples_cover_what_the_fetchers_return(sports):
    sports.board['events'] = [game('in', sports.now)]
    assert set(sports.get()) - {'state'} == {f['key'] for f in pd.CATALOG['sports']['fields']}
