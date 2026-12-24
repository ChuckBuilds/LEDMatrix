"""Team logos and weather icons in Composer plugins, and submitting to the store."""
import io
import json
import types
import zipfile

import flask
import jsonschema
import pytest
from PIL import Image

from src.common import plugin_data, plugin_pictures as P
from src.plugin_system import composer_designs as designs
from web_interface.blueprints import composer as C

BUCS = 'team/nfl/27/TB'


def design(elements, sources=(), config_vars=(), **metadata):
    return {
        'composer_version': '1.0',
        'metadata': {'id': 'my-card', 'name': 'My Card', 'author': 'me', 'description': 'A card.', **metadata},
        'elements': list(elements),
        'dataModel': {'configVars': list(config_vars), 'dataSources': list(sources)},
    }


def picture(**values):
    return {'id': 1, 'type': 'picture', 'x': 2, 'y': 3, 'width': 20, 'height': 10, **values}


SPORTS = {'id': 'game', 'type': 'sports', 'settings': {'league': 'nfl', 'team': 'TB'},
          'fields': [{'key': 'game_team_logo', 'path': ['team_logo']}]}


class Display:
    width, height = 64, 32
    extra_small_font = 'small'

    def __init__(self):
        self.image = Image.new('RGB', (64, 32))
        self.texts = []

    def draw_text(self, text, **where):
        self.texts.append((text, where))


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(P, '_ROOT', tmp_path)
    (tmp_path / 'assets' / 'weather').mkdir(parents=True)
    return tmp_path


@pytest.fixture
def plugin():
    warnings = []
    return types.SimpleNamespace(display_manager=Display(), cache_manager=None, warnings=warnings,
                                 logger=types.SimpleNamespace(warning=lambda *a, **k: warnings.append(a)))


def save(path, size=(40, 40), box=None, color=(255, 0, 0, 255)):
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new('RGBA', size)
    image.paste(color, box or (0, 0, *size))
    image.save(path)


# ── Names ─────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize('ref', [
    '', None, 7, '--', 'weather/../../config/config_secrets', 'weather/', 'weather/A', '/etc/passwd',
    'team/nfl/27/../TB', 'team/xfl/27/TB', 'team/nfl/x/TB', 'team/nfl/27/', 'https://example.com/a.png',
    'weather/clear-day\n', 'team/nfl/27/TB/..'])
def test_a_name_cannot_point_anywhere_else(ref):
    assert P.picture_file(ref) is None
    assert not P.valid(ref)


def test_every_weather_code_has_an_icon():
    assert set(plugin_data._WMO_ICONS) == set(plugin_data._WMO)
    names = {n.format(t) for n in plugin_data._WMO_ICONS.values() for t in ('day', 'night')}
    assert names <= set(P.icon_names())


def test_the_examples_in_the_catalog_are_pictures():
    shown = [f['sample'] for spec in plugin_data.CATALOG.values() for f in spec['fields'] if f.get('picture')]
    assert len(shown) == 6 and all(P.valid(ref) for ref in shown)


def test_teams_that_share_a_directory_do_not_share_a_file():
    assert P.picture_file('team/eng.1/337/BRE') != P.picture_file('team/ger.1/137/BRE')
    assert P.picture_file(BUCS).name == 'TB.png'  # the one that ships


def test_team_names_from_espn():
    assert plugin_data.team_picture('college-football', '245', 'TA&M') == 'team/college-football/245/TAANDM'
    assert plugin_data.team_picture('nfl', '-1', 'TBD') == ''
    assert plugin_data.team_picture('nfl', None, 'TB') == ''


# ── Drawing ───────────────────────────────────────────────────────────────────

def test_a_picture_fills_its_box_in_proportion(root, plugin):
    save(root / 'assets/weather/sun.png', (60, 60), box=(20, 20, 40, 40))  # with an empty border
    P.Pictures(plugin).draw('weather/sun', 2, 3, 20, 10)
    assert plugin.display_manager.image.getbbox() == (7, 3, 17, 13)


def test_a_missing_logo_shows_the_team_name(root, plugin):
    P.Pictures(plugin).draw(BUCS, 2, 3, 20, 10)
    assert plugin.display_manager.texts[0][0] == 'TB'


def test_a_scoreboards_stand_in_is_not_a_logo(root, plugin):
    path = P.picture_file(BUCS)
    path.parent.mkdir(parents=True)
    P.logo_downloader.LogoDownloader().create_placeholder_logo('TB', str(path.parent), filepath=path)
    assert P.logo_downloader.is_placeholder_logo(path)
    P.Pictures(plugin).draw(BUCS, 2, 3, 20, 10)
    assert plugin.display_manager.texts[0][0] == 'TB' and plugin.display_manager.image.getbbox() is None


@pytest.mark.parametrize('ref', [None, '', '--', 'weather/no-such-icon'])
def test_nothing_to_show_draws_nothing(root, plugin, ref):
    P.Pictures(plugin).draw(ref, 0, 0, 10, 10)
    assert plugin.display_manager.image.getbbox() is None and not plugin.display_manager.texts


def test_a_damaged_file_does_not_stop_the_plugin(root, plugin):
    path = P.picture_file(BUCS)
    path.parent.mkdir(parents=True)
    path.write_bytes(b'not a picture')
    P.Pictures(plugin).draw(BUCS, 0, 0, 10, 10)
    assert plugin.display_manager.texts


# ── Downloading ───────────────────────────────────────────────────────────────

@pytest.fixture
def espn(monkeypatch):
    asked = []
    rows = [('27', 'TB', 'https://a.espncdn.com/i/teamlogos/nfl/500/tb.png'), ('1', 'ATL', 'https://evil.example/atl.png'),
            ('2', 'X', 'http://a.espncdn.com/x.png'), ('3', 'Y', 'https://notespncdn.com/x.png')]
    monkeypatch.setattr(plugin_data, 'teams', lambda league, ctx: [
        {'id': i, 'abbr': a, 'logo': u} for i, a, u in rows])

    def download(league, team_id, abbr, path, url, create_placeholder=True):
        asked.append(url)
        assert create_placeholder is False
        save(path)
        return True
    monkeypatch.setattr(P.logo_downloader, 'download_missing_logo', download)
    return asked


def test_a_missing_logo_is_downloaded_once(root, plugin, espn):
    now = [1000.0]
    pictures = P.Pictures(plugin, [BUCS], clock=lambda: now[0])
    pictures.draw(BUCS, 0, 0, 10, 10)
    pictures.update({'score': '24', 'logo': BUCS})
    now[0] += 5000
    pictures.update()
    pictures.draw(BUCS, 0, 0, 10, 10)
    assert len(espn) == 1 and plugin.display_manager.image.getbbox()


@pytest.mark.parametrize('ref', ['team/nfl/1/ATL', 'team/nfl/2/X', 'team/nfl/3/Y', 'team/nfl/99/Z'])
def test_logos_come_from_espn_only(root, espn, ref):
    assert P.ensure(ref, plugin_data.Context()) is False
    assert espn == []


def test_one_teams_logo_is_never_saved_as_anothers(root, espn):
    assert P.ensure('team/nfl/27/ATL', plugin_data.Context()) is False
    assert espn == [] and P.ensure(BUCS, plugin_data.Context()) is True


def test_a_failing_download_waits_before_the_next(root, plugin, monkeypatch):
    tries, now = [], [0.0]
    monkeypatch.setattr(P, 'ensure', lambda *a: tries.append(1) or 1 / 0)
    pictures = P.Pictures(plugin, [BUCS], clock=lambda: now[0])
    for _ in range(5):
        now[0] += 60
        pictures.update()
    assert len(tries) == 1 and len(plugin.warnings) == 1


# ── Generated plugins ─────────────────────────────────────────────────────────

def run_plugin(code, config):
    from src.plugin_system import base_plugin  # noqa: F401 - the generated module imports it
    space = {'__name__': 'generated'}
    exec(compile(code, 'manager.py', 'exec'), space)  # noqa: S102  # nosec B102 - our own generator's output
    made = next(v for k, v in space.items() if k.endswith('Plugin') and k != 'BasePlugin')
    manager = types.SimpleNamespace(config_manager=None)
    return made('my-card', config, Display(), None, manager)


def test_a_live_picture_and_a_fixed_one():
    code = C._generate_plugin_files(design(
        [picture(binding={'key': 'game_team_logo'}), picture(picture=BUCS)], [SPORTS]))['manager.py']
    assert "Pictures(self, [\"team/nfl/27/TB\"])" in code
    assert 'self._pictures.update(self._sources.values())' in code


def test_a_fixed_picture_without_any_data(monkeypatch):
    code = C._generate_plugin_files(design([picture(picture='weather/clear-day')]))['manager.py']
    made = run_plugin(code, {'enabled': True})
    made.display_manager.draw = types.SimpleNamespace(rectangle=lambda *a, **k: None)
    made.display_manager.update_display = lambda: None
    made.update()
    made.display()
    assert made.display_manager.image.getbbox()


def test_an_unknown_picture_is_refused():
    with pytest.raises(C.ComposerInputError):
        C._generate_plugin_files(design([picture(picture='weather/../../secrets')]))


def test_a_changed_setting_shows_without_a_restart():
    code = C._generate_plugin_files(design(
        [{'id': 1, 'type': 'dynamic_text', 'binding': {'source': 'config', 'key': 'message'}}],
        config_vars=[{'key': 'message', 'type': 'string', 'default': 'Hi'}]))['manager.py']
    made = run_plugin(code, {'enabled': True})
    assert made._get_display_values() == {'message': 'Hi'}
    made.on_config_change({'enabled': True, 'message': 'Bye'})
    assert made._get_display_values() == {'message': 'Bye'}


def test_a_shared_design_says_it_gets_logos():
    assert designs.contacts(design([picture(picture=BUCS)])) == ['Team logos (ESPN)']


# ── Routes ────────────────────────────────────────────────────────────────────

@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(C.composer_bp, 'plugins_dir', str(tmp_path / 'plugins'), raising=False)
    for name in ('plugin_catalog', 'plugin_store_manager', 'config_manager', 'cache_manager'):
        monkeypatch.setattr(C.composer_bp, name, None, raising=False)
    app = flask.Flask(__name__)
    app.register_blueprint(C.composer_bp, url_prefix='/composer')
    return app.test_client()


def test_the_canvas_gets_a_picture(client):
    answer = client.get('/composer/api/pictures/weather/clear-day')
    assert answer.status_code == 200 and Image.open(io.BytesIO(answer.data)).format == 'PNG'
    for bad in ('weather/no-such-icon', 'weather/..%2F..%2Fconfig', 'team/xfl/1/A', 'config'):
        assert client.get(f'/composer/api/pictures/{bad}').status_code == 404
    assert 'clear-day' in client.get('/composer/api/pictures').get_json()['icons']


def submitted(client, body):
    answer = client.post('/composer/api/submission', json=body)
    assert answer.status_code == 200, answer.get_json()
    with zipfile.ZipFile(io.BytesIO(answer.data)) as zf:
        return {name.split('/', 1)[1]: zf.read(name).decode() for name in zf.namelist()}


def test_a_submission_is_ready_for_the_store(client):
    weather = {'id': 'weather', 'type': 'weather', 'settings': {'location': 'Tampa, FL', 'units': 'fahrenheit'},
               'fields': [{'key': 'weather_location', 'path': ['location']}], 'samples': {'weather_location': 'Lutz'}}
    files = submitted(client, design([picture(picture=BUCS)], [weather]))
    manifest = json.loads(files['manifest.json'])
    assert 'local_only' not in manifest
    assert manifest['versions'][0]['ledmatrix_min_version'] == C._FIRST_VERSION_WITH_DATA
    assert '`weather_location`' in files['README.md'] and 'A card.' in files['README.md']
    assert 'Tampa, FL' not in ''.join(files.values()) and 'Lutz' not in ''.join(files.values())
    assert designs.STATE_NAME in files


def test_a_submission_is_checked_at_the_size_it_was_made_for(client):
    wide = {**design([picture(picture=BUCS)]), 'preset': '192×32'}
    files = submitted(client, wide)
    manifest = json.loads(files['manifest.json'])
    assert manifest['requires']['display_size'] == {'min_width': 192, 'min_height': 32}
    assert json.loads(files['test/harness.json'])['sizes'] == [[192, 32], [256, 32], [256, 128]]
    assert '192×32' in files['README.md']
    schema = json.loads((P._ROOT / 'schema' / 'manifest_schema.json').read_text())
    jsonschema.validate(manifest, schema)


@pytest.mark.parametrize('preset', [None, '', '0×32', 'big', '../../x', 7])
def test_a_design_without_a_size_counts_as_the_usual_one(preset):
    assert designs.design_size({'preset': preset}) == (128, 32)


def test_what_an_address_answered_is_not_submitted(client):
    feed = {'id': 'feed', 'type': 'url', 'settings': {'url': 'https://api.example.com/me'},
            'fields': [{'key': 'feed_balance', 'path': ['balance']}], 'samples': {'feed_balance': '1234.56', 'old': 'SECRET'}}
    files = submitted(client, design([picture(picture=BUCS)], [feed]))
    assert '1234.56' not in ''.join(files.values()) and 'SECRET' not in ''.join(files.values())


def test_a_plugin_without_data_runs_on_older_versions(client):
    files = submitted(client, design([{'id': 1, 'type': 'text', 'text': 'HI'}]))
    assert 'min_version' not in files['manifest.json']


def source(kind, **settings):
    return {'id': 'x', 'type': kind, 'settings': settings, 'fields': []}


@pytest.mark.parametrize('body, reason', [
    (design([picture(picture=BUCS)], description=' '), 'description'),
    (design([picture(picture=BUCS)], [source('homeassistant', address='http://10.0.0.2:8123')]), 'Home Assistant'),
    (design([picture(picture=BUCS)], [source('url', url='http://192.168.1.5/x.json')]), 'own network'),
    (design([picture(picture=BUCS)], [source('url', url='http://nas.local/x.json')]), 'own network'),
    (design([picture(picture=BUCS)], [source('url', url='http://nas/x.json')]), 'own network'),
    (design([picture(picture=BUCS)], [source('url', url='https://a.example/x?key=abc')]), 'key'),
    ({}, 'not a Plugin Composer design'),
])
def test_what_cannot_go_to_the_store_says_why(client, body, reason):
    answer = client.post('/composer/api/submission', json=body)
    assert answer.status_code == 422 and reason in answer.get_json()['message']


def test_an_id_the_store_has_is_for_a_new_version_only(client, monkeypatch):
    store = types.SimpleNamespace(fetch_registry=lambda: {'plugins': [{'id': 'my-card'}]})
    monkeypatch.setattr(C.composer_bp, 'plugin_store_manager', store)
    answer = client.post('/composer/api/submission', json=design([picture(picture=BUCS)]))
    assert answer.status_code == 409 and 'already has' in answer.get_json()['message']
    again = client.post('/composer/api/submission?update=1', json=design([picture(picture=BUCS)]))
    assert again.status_code == 200
    store.fetch_registry = lambda: 1 / 0  # offline
    assert client.post('/composer/api/submission', json=design([picture(picture=BUCS)])).status_code == 200


# ── A new version of a running plugin ─────────────────────────────────────────

@pytest.mark.parametrize('enabled, answer, expected', [
    (True, {'version': '1.0.1'}, {'reloaded': True, 'restart_required': False, 'enabled': True}),
    (True, None, {'restart_required': True, 'enabled': True}),
    (False, None, {'restart_required': False, 'enabled': False}),
])
def test_replacing_a_plugin_reloads_it(client, monkeypatch, enabled, answer, expected):
    from web_interface.blueprints import api_v3 as api
    asked = []

    def reload_it(plugin_id):
        asked.append(plugin_id)
        if answer is None:
            raise api.control_client.ControlError('no display', reason='no_socket')
        return answer
    manager = types.SimpleNamespace(load_config=lambda: {'my-card': {'enabled': enabled}})
    monkeypatch.setattr(api.api_v3, 'config_manager', manager, raising=False)
    monkeypatch.setattr(api.control_client, 'plugin_reload', reload_it)

    body = design([picture(picture=BUCS)])
    first = client.post('/composer/api/install', json=body).get_json()
    assert asked == [] and 'restart_required' not in first
    second = client.post('/composer/api/install', json={**body, '_force': True}).get_json()
    assert {k: second.get(k) for k in expected} == expected
    assert asked == (['my-card'] if enabled else [])
