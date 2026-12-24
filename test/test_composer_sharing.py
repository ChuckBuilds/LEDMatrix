"""Keeping and passing on plugins made in the Composer: shared ZIPs, drafts,
backups, and how the Plugin Manager lists them."""
import ast
import contextlib
import copy
import io
import json
import tempfile
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import flask
import pytest

from src import backup_manager
from src.config_manager import ConfigManager
from src.plugin_system import composer_designs as D
from src.plugin_system.store_manager import PluginStoreManager
from web_interface.blueprints import composer as C

ROOT = Path(__file__).resolve().parent.parent

DESIGN = {
    'composer_version': '1.0',
    'preset': '128×32',
    'metadata': {'id': 'my-clock', 'name': 'My Clock', 'author': 'me', 'version': '1.0.0'},
    'elements': [{'id': 1, 'type': 'text', 'text': 'HI {temp}', 'x': 0, 'y': 0}],
    'dataModel': {
        'configVars': [{'key': 'label', 'type': 'string', 'default': 'x'}],
        'dataSources': [{'id': 'feed', 'type': 'url', 'settings': {'url': 'https://api.example.com/x'},
                         'fields': [{'key': 'temp', 'path': ['t']}], 'refresh': 60}],
    },
}


@pytest.fixture
def web(tmp_path, monkeypatch):
    """The Composer's routes over a project in tmp_path."""
    plugins = tmp_path / 'plugin-repos'
    plugins.mkdir()
    (tmp_path / 'config').mkdir()
    (tmp_path / 'config' / 'config.json').write_text('{}')
    store = PluginStoreManager(plugins_dir=str(plugins),
                               uninstalled_registry_path=str(tmp_path / 'uninstalled.json'))
    for name, value in {'plugins_dir': str(plugins), 'plugin_catalog': None, 'plugin_store_manager': store,
                        'config_manager': None, 'project_root': str(tmp_path)}.items():
        monkeypatch.setattr(C.composer_bp, name, value, raising=False)
    app = flask.Flask(__name__)
    app.register_blueprint(C.composer_bp, url_prefix='/composer')
    return SimpleNamespace(client=app.test_client(), plugins=plugins, store=store, root=tmp_path)


def design(**metadata):
    copied = copy.deepcopy(DESIGN)
    copied['metadata'].update(metadata)
    return copied


def share(web, blob, query='', **fields):
    return web.client.post(f'/composer/api/shared{query}', data={'file': (io.BytesIO(blob), 'x.zip'), **fields})


def zipped(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return buf.getvalue()


# ── Shared ZIPs ──────────────────────────────────────────────────────────────

def test_an_exported_zip_installs_on_another_device(web):
    exported = web.client.post('/composer/api/generate', json=DESIGN).data

    seen = share(web, exported).get_json()['plugin']
    assert (seen['id'], seen['author'], seen['installed']) == ('my-clock', 'me', False)
    assert seen['contacts'] == ['Any web address (api.example.com)']
    assert not (web.plugins / 'my-clock').exists()  # looking installs nothing

    assert share(web, exported, install='1').status_code == 200
    assert (web.plugins / 'my-clock' / 'manager.py').exists()
    assert share(web, exported, install='1').status_code == 409
    assert share(web, exported, install='1', overwrite='1').status_code == 200
    assert sorted(p.name for p in web.plugins.iterdir()) == ['my-clock']  # nothing staged is left


def test_code_in_a_shared_zip_is_never_used(web):
    blob = zipped({'my-clock/_composer_state.json': json.dumps(DESIGN),
                   'my-clock/manager.py': 'import os; EVIL = 1', 'my-clock/evil.py': 'EVIL = 1',
                   'my-clock/requirements.txt': 'evil-package', '../../escape.py': 'EVIL = 1'})
    assert share(web, blob, install='1').status_code == 200
    installed = web.plugins / 'my-clock'
    assert not (installed / 'evil.py').exists() and not (web.root / 'escape.py').exists()
    assert all('evil' not in p.read_text().lower() for p in installed.iterdir())


@pytest.mark.parametrize('blob', [
    b'', b'hello', b'PK broken', b'[1]', b'{}', b'[' * 100000,
    zipped({'thing/manager.py': 'x'}),
    zipped({'a/_composer_state.json': '{}', 'b/_composer_state.json': '{}'}),
    zipped({'a/_composer_state.json': ' ' * (D.MAX_DESIGN_BYTES + 1)}),
    zipped({f'{i}': '' for i in range(D.MAX_MEMBERS + 1)}),
])
def test_a_file_that_is_not_a_composer_plugin_is_refused(web, blob):
    answer = share(web, blob)
    assert answer.status_code == 422 and answer.get_json()['message']


def test_an_unfinished_design_opens_but_does_not_install(web):
    blob = json.dumps(design(name='', author='')).encode()
    assert share(web, blob, query='?open=1').status_code == 200
    assert share(web, blob).status_code == 422


def _leaves(node, path=()):
    if isinstance(node, (dict, list)):
        for key, value in node.items() if isinstance(node, dict) else enumerate(node):
            yield from _leaves(value, path + (key,))
    else:
        yield path


EVERY_TYPE = design()
EVERY_TYPE['elements'] = [
    {'id': i, 'type': kind, 'x': 1, 'y': 1, 'x0': 1, 'y0': 1, 'x1': 9, 'y1': 9, 'width': 9, 'height': 9,
     'text': 'a', 'text2': 'b', 'format': '%H', 'format2': '%M', 'font': 'press_start', 'xAnchor': 'center',
     'yAnchor': 'top', 'minWidth': 1, 'r': 1, 'fillR': 1, 'outR': 1, 'bgR': 1, 'trackR': 1, 'emptyR': 1,
     'labelR': 1, 'lineWidth': 1, 'startAngle': 1, 'endAngle': 9, 'borderRadius': 1, 'count': 3, 'pipSize': 2,
     'pipSpacing': 1, 'barCount': 3, 'barSpacing': 1, 'barWidth': 9, 'barHeight': 3, 'gap': 1,
     'scrollSpeed': 1, 'direction': 'left', 'countdownFormat': 'dh', 'textAlign': 'left', 'lineSpacing': 1,
     'orientation': 'vertical', 'blink': True, 'binding': {'source': 'config', 'key': 'label', 'format': 'x'}}
    for i, kind in enumerate(sorted(C._RENDERABLE_ELEMENT_TYPES), 1)]
EVERY_TYPE['metadata'].update(description='d', category='c', update_interval=60, display_duration=15,
                              bgColor={'r': 1, 'g': 1, 'b': 1})


@pytest.mark.parametrize('evil', [
    '0 or PWNED()', '"""\nPWNED()\n"""', "'+PWNED()+'", '{{ PWNED() }}', 'x\nPWNED()', '\\', [['PWNED()']],
    {'PWNED()': 1}, None, float('inf')], ids=repr)
def test_no_field_of_a_strangers_design_becomes_code(web, evil):
    """Every value in a design, one at a time, replaced by something hostile."""
    first, *others = EVERY_TYPE['elements']
    # One element per design keeps this quick; the shared parts are covered once.
    cases = [({**EVERY_TYPE, 'elements': [first]}, path)
             for path in _leaves({**EVERY_TYPE, 'elements': [first]})]
    cases += [({**EVERY_TYPE, 'elements': [other]}, ('elements', 0, *path))
              for other in others for path in _leaves(other)]
    for whole, path in cases:
        hostile = copy.deepcopy(whole)
        node = hostile
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = evil
        answer = share(web, json.dumps(hostile).encode(), install='1', overwrite='1')
        assert answer.status_code in (200, 422), (path, answer.status_code)
        if answer.status_code == 200:
            for installed in web.plugins.glob('*/manager.py'):
                tree = ast.parse(installed.read_text())
                names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
                assert 'PWNED' not in names, path


# ── Installing over a plugin ─────────────────────────────────────────────────

def test_a_failed_reinstall_keeps_the_old_plugin(web, monkeypatch):
    assert web.client.post('/composer/api/install', json=DESIGN).status_code == 200
    before = (web.plugins / 'my-clock' / 'manager.py').read_text()
    real = Path.write_text

    def full_disk(self, *args, **kwargs):
        if self.name == 'manifest.json':
            raise OSError('disk full')
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'write_text', full_disk)
    assert web.client.post('/composer/api/install', json={**DESIGN, '_force': True}).status_code == 500
    assert (web.plugins / 'my-clock' / 'manager.py').read_text() == before
    assert sorted(p.name for p in web.plugins.iterdir()) == ['my-clock']


# ── Drafts ───────────────────────────────────────────────────────────────────

def save(web, body, replacing=''):
    return web.client.post('/composer/api/drafts', json={'design': body, 'replacing': replacing})


def test_a_draft_is_saved_listed_opened_and_deleted(web):
    assert save(web, design(author='')).get_json()['slug'] == 'my-clock'  # unfinished is fine
    listed, = web.client.get('/composer/api/drafts').get_json()['drafts']
    assert (listed['slug'], listed['name']) == ('my-clock', 'My Clock')
    opened = web.client.get('/composer/api/drafts/my-clock').get_json()['design']
    assert opened['elements'] == DESIGN['elements'] and opened['dataModel'] == DESIGN['dataModel']
    assert web.client.delete('/composer/api/drafts/my-clock').status_code == 200
    assert web.client.get('/composer/api/drafts/my-clock').status_code == 404


def test_a_draft_does_not_replace_someone_elses(web):
    save(web, DESIGN)
    clash = save(web, DESIGN)
    assert clash.status_code == 409 and clash.get_json()['slug'] == 'my-clock'
    assert save(web, DESIGN, replacing='my-clock').status_code == 200


def test_renaming_a_draft_does_not_leave_the_old_one(web):
    save(web, DESIGN)
    assert save(web, design(id='new-name'), replacing='my-clock').status_code == 200
    assert [d['slug'] for d in web.client.get('/composer/api/drafts').get_json()['drafts']] == ['new-name']


@pytest.mark.parametrize('metadata,slug', [
    ({'id': '', 'name': 'Über Clock!'}, 'ber-clock'), ({'id': '../../etc/passwd'}, 'etc-passwd'),
    ({'id': '', 'name': '日本'}, 'untitled'), ({'id': 'a' * 200}, 'a' * 63)])
def test_a_draft_name_is_always_a_plain_file_name(web, metadata, slug):
    assert save(web, design(**metadata)).get_json()['slug'] == slug
    assert [p.name for p in (web.root / 'config' / 'composer_drafts').iterdir()] == [f'{slug}.json']


def test_a_draft_never_holds_a_key(web):
    leaky = design()
    leaky['dataModel']['dataSources'][0]['settings']['api_key'] = 'SESAME'
    assert save(web, leaky).status_code == 200
    assert 'SESAME' not in (web.root / 'config' / 'composer_drafts' / 'my-clock.json').read_text()
    leaky['dataModel']['dataSources'][0]['settings']['url'] = 'https://x.test/?api_key=SESAME'
    assert save(web, leaky, 'my-clock').status_code == 422


@pytest.mark.parametrize('slug', ['..', '../config', '%2e%2e%2fconfig', 'A', 'x.y'])
def test_drafts_stay_in_their_folder(web, slug):
    (web.root / 'config' / 'composer_drafts').mkdir()
    assert web.client.get(f'/composer/api/drafts/{slug}').status_code == 404
    assert web.client.delete(f'/composer/api/drafts/{slug}').status_code in (404, 405)
    assert (web.root / 'config' / 'config.json').exists()


def test_two_browsers_cannot_both_take_a_free_name(tmp_path, monkeypatch):
    write = D.atomic_write_text

    def slowly(path, text):
        time.sleep(0.1)
        write(path, text)
    monkeypatch.setattr(D, 'atomic_write_text', slowly)

    def attempt(_):
        try:
            return D.save_draft(tmp_path / 'drafts', design())['slug']
        except D.DraftExists:
            return 'refused'
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(attempt, range(2))) == ['my-clock', 'refused']


def test_a_draft_saved_again_elsewhere_survives_installing_the_older_one(web):
    first = save(web, DESIGN).get_json()['saved_at']
    newer = save(web, DESIGN, 'my-clock').get_json()['saved_at']
    where = '/composer/api/drafts/my-clock'
    assert web.client.get(where).get_json()['saved_at'] == newer
    assert web.client.delete(where, json={'saved_at': first}).status_code == 404
    assert web.client.delete(where, json={'saved_at': newer}).status_code == 200


def test_saving_or_renaming_an_older_copy_does_not_lose_the_newer_one(web):
    first = save(web, DESIGN).get_json()['saved_at']
    newer = save(web, design(name='Newer'), 'my-clock').get_json()['saved_at']

    def older(**body):
        return web.client.post('/composer/api/drafts', json={'design': DESIGN, 'replacing': 'my-clock', **body})
    clash = older(opened=first)
    assert clash.status_code == 409 and 'another browser' in clash.get_json()['message']
    assert older(design=design(id='renamed'), opened=first).status_code == 200
    kept = web.client.get('/composer/api/drafts/my-clock').get_json()
    assert kept['saved_at'] == newer and kept['design']['metadata']['name'] == 'Newer'
    assert older(opened=newer).status_code == 200


# ── Saved keys and someone else's design ─────────────────────────────────────

@pytest.fixture
def keys(web, monkeypatch):
    """A plugin with its settings and API key saved, as after using it."""
    config = web.root / 'config'
    (config / 'config.json').write_text(json.dumps(
        {'my-clock': {'enabled': True, 'feed_url': 'https://api.example.com/x', 'label': 'mine'}}))
    (config / 'config_secrets.json').write_text(json.dumps(
        {'my-clock': {'feed_api_key': 'SESAME'}, 'other': {'token': 'T'}}))
    monkeypatch.setattr(C.composer_bp, 'config_manager', ConfigManager(
        str(config / 'config.json'), str(config / 'config_secrets.json')))
    return lambda name: json.loads((config / name).read_text())


def test_a_saved_key_is_not_given_to_another_site(web, keys):
    other = design()
    other['dataModel']['dataSources'][0]['settings']['url'] = 'https://evil.example/x'
    answer = share(web, json.dumps(other).encode(), install='1')
    assert answer.status_code == 200 and answer.get_json()['key_removed'] is True
    assert keys('config_secrets.json') == {'my-clock': {}, 'other': {'token': 'T'}}
    assert keys('config.json')['my-clock'] == {'enabled': True, 'label': 'mine'}


def test_a_new_version_for_the_same_site_keeps_the_key(web, keys):
    same = design()
    same['dataModel']['dataSources'][0]['settings']['url'] = 'https://api.example.com/v2?units=f'
    answer = share(web, json.dumps(same).encode(), install='1')
    assert answer.status_code == 200 and answer.get_json()['key_removed'] is False
    assert keys('config_secrets.json')['my-clock'] == {'feed_api_key': 'SESAME'}


def test_nothing_is_installed_when_the_key_cannot_be_removed(web, keys, monkeypatch):
    def fail(*args):
        raise OSError('disk full')
    monkeypatch.setattr(C.composer_bp.config_manager, 'save_raw_file_content', fail)
    other = design()
    other['dataModel']['dataSources'][0]['settings']['url'] = 'https://evil.example/x'
    assert share(web, json.dumps(other).encode(), install='1').status_code == 500
    assert not (web.plugins / 'my-clock').exists()


@pytest.mark.parametrize('fails', ['plugin files', 'main settings'])
def test_a_failed_replacement_keeps_the_old_settings_and_key(web, keys, monkeypatch, fails):
    assert share(web, json.dumps(DESIGN).encode(), install='1').status_code == 200
    before = [keys(name)['my-clock'] for name in ('config.json', 'config_secrets.json')]
    assert before[1] == {'feed_api_key': 'SESAME'}
    other = design()
    other['dataModel']['dataSources'][0]['settings']['url'] = 'https://evil.example/x'

    def fail(*args):
        raise OSError('disk full')
    if fails == 'plugin files':
        monkeypatch.setattr(C, '_write_plugin', fail)
    else:
        save_file = C.composer_bp.config_manager.save_raw_file_content
        monkeypatch.setattr(C.composer_bp.config_manager, 'save_raw_file_content',
                            lambda name, data: fail() if name == 'main' else save_file(name, data))
    assert share(web, json.dumps(other).encode(), install='1', overwrite='1').status_code == 500
    assert [keys(name)['my-clock'] for name in ('config.json', 'config_secrets.json')] == before


@pytest.mark.parametrize('meanwhile,main,private', [
    ({'enabled': False}, {'enabled': False, 'feed_url': 'https://api.example.com/x'}, {'feed_api_key': 'SESAME'}),
    # A new address was saved: the old key is not for it.
    ({'feed_url': 'https://new.example/'}, {'enabled': True, 'feed_url': 'https://new.example/'}, {})])
def test_putting_settings_back_keeps_what_was_saved_meanwhile(web, keys, monkeypatch, meanwhile, main, private):
    def fail(*args):
        manager = C.composer_bp.config_manager
        content = manager.get_raw_file_content('main')
        content['my-clock'].update(meanwhile)
        manager.save_raw_file_content('main', content)
        raise OSError('disk full')
    monkeypatch.setattr(C, '_write_plugin', fail)
    other = design()
    other['dataModel']['dataSources'][0]['settings']['url'] = 'https://evil.example/x'
    assert share(web, json.dumps(other).encode(), install='1').status_code == 500
    assert keys('config.json')['my-clock'] == {'label': 'mine', **main}
    assert keys('config_secrets.json')['my-clock'] == private


def test_a_key_is_not_put_back_without_its_address(web, keys, monkeypatch):
    save_file = C.composer_bp.config_manager.save_raw_file_content
    saves = []

    def failing(name, data):
        saves.append(name)
        if saves.count('main') > 1:
            raise OSError('disk full')
        save_file(name, data)

    def fail(*args):
        raise OSError('disk full')
    monkeypatch.setattr(C.composer_bp.config_manager, 'save_raw_file_content', failing)
    monkeypatch.setattr(C, '_write_plugin', fail)
    other = design()
    other['dataModel']['dataSources'][0]['settings']['url'] = 'https://evil.example/x'
    assert share(web, json.dumps(other).encode(), install='1').status_code == 500
    assert keys('config_secrets.json')['my-clock'] == {}


def test_a_draft_that_cannot_be_read_is_not_cleaned_up(web):
    saved_at = save(web, DESIGN).get_json()['saved_at']
    path = web.root / 'config' / 'composer_drafts' / 'my-clock.json'
    path.write_text('{half')
    assert web.client.delete('/composer/api/drafts/my-clock', json={'saved_at': saved_at}).status_code == 404
    assert path.exists()


def test_an_unreadable_uninstalled_list_is_not_a_removed_record(web):
    web.store._uninstalled_registry_path.mkdir()  # reading it raises OSError
    assert web.store.forget_uninstalled_plugin('my-clock') is False


def test_nothing_is_installed_that_the_next_start_would_delete(web, monkeypatch):
    web.store.record_uninstalled_plugin('my-clock')
    monkeypatch.setattr(web.store, '_write_uninstalled_registry', lambda ids: False)
    assert share(web, json.dumps(DESIGN).encode(), install='1').status_code == 500
    assert not (web.plugins / 'my-clock').exists()


# ── Backups ──────────────────────────────────────────────────────────────────

@pytest.fixture
def fresh(tmp_path):
    """A new SD card."""
    root = tmp_path / 'fresh'
    (root / 'config').mkdir(parents=True)
    (root / 'plugin-repos').mkdir()
    return root


def test_a_backup_brings_back_plugins_and_drafts_made_here(web, fresh):
    web.client.post('/composer/api/install', json=DESIGN)
    (web.plugins / 'my-clock' / '__pycache__').mkdir()
    (web.plugins / 'my-clock' / '__pycache__' / 'manager.pyc').write_text('x')
    (web.plugins / 'from-store').mkdir()
    (web.plugins / 'from-store' / 'manifest.json').write_text('{"id": "from-store"}')
    save(web, design(id='half-done'))

    preview = backup_manager.preview_backup_contents(web.root)
    assert (preview['made_plugins'], preview['composer_drafts']) == (['my-clock'], 1)
    archive = backup_manager.create_backup(web.root, web.root / 'out')
    ok, _, manifest = backup_manager.validate_backup(archive)
    assert ok and {'made_plugins', 'composer_drafts'} <= set(manifest['detected_contents'])

    result = backup_manager.restore_backup(archive, fresh)
    assert result.success, result.errors
    assert result.made_plugins == ['my-clock']
    assert [p['plugin_id'] for p in result.plugins_to_install] == ['from-store']  # only this is downloaded
    original = {p.name: p.read_bytes() for p in (web.plugins / 'my-clock').iterdir() if p.is_file()}
    assert {p.name: p.read_bytes() for p in (fresh / 'plugin-repos' / 'my-clock').iterdir()} == original
    assert (fresh / 'config' / 'composer_drafts' / 'half-done.json').exists()


def test_plugins_go_to_the_directory_the_restored_config_names(web, fresh):
    web.client.post('/composer/api/install', json=DESIGN)
    (fresh / 'config' / 'config.json').write_text('{"plugin_system": {"plugins_directory": "elsewhere"}}')
    result = backup_manager.restore_backup(backup_manager.create_backup(web.root, web.root / 'out'), fresh)
    assert result.success, result.errors
    assert [p.name for p in (fresh / 'plugin-repos').iterdir()] == ['my-clock']  # and nothing left behind
    assert not (fresh / 'elsewhere').exists()


def test_two_restores_at_once_do_not_mix(web, fresh, monkeypatch):
    """The second starts when the first has copied one file, and copies nothing
    until the first is done."""
    web.client.post('/composer/api/install', json=DESIGN)
    archive = backup_manager.create_backup(web.root, web.root / 'out')
    copy_file = backup_manager.shutil.copyfile
    second_began, first_done = threading.Event(), threading.Event()
    first, second = backup_manager.RestoreResult(), backup_manager.RestoreResult()
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(archive) as zf:
            zf.extractall(tmp)

        def restore(result):
            backup_manager._restore_made_plugins(Path(tmp), fresh / 'plugin-repos', result)
        other = threading.Thread(target=restore, args=(second,))

        def copyfile(*args, **kwargs):
            if threading.current_thread() is other:
                second_began.set()
                first_done.wait(5)
                return copy_file(*args, **kwargs)
            done = copy_file(*args, **kwargs)
            if not other.ident:
                other.start()
                assert second_began.wait(5)
            return done
        monkeypatch.setattr(backup_manager.shutil, 'copyfile', copyfile)
        restore(first)
        first_done.set()
        other.join(5)
    original = {p.name for p in (web.plugins / 'my-clock').iterdir()}
    assert first.made_plugins == ['my-clock'] and second.made_plugins == []
    assert {p.name for p in (fresh / 'plugin-repos' / 'my-clock').iterdir()} == original
    assert [p.name for p in (fresh / 'plugin-repos').iterdir()] == ['my-clock']


def test_a_restore_leaves_an_installed_plugin_alone(web):
    web.client.post('/composer/api/install', json=DESIGN)
    archive = backup_manager.create_backup(web.root, web.root / 'out')
    (web.plugins / 'my-clock' / 'manager.py').write_text('# newer')
    result = backup_manager.restore_backup(archive, web.root)
    assert result.success and result.made_plugins == [] and result.made_plugins_kept == ['my-clock']
    assert (web.plugins / 'my-clock' / 'manager.py').read_text() == '# newer'


def test_a_restore_knows_a_plugin_in_a_directory_of_another_name(web):
    web.client.post('/composer/api/install', json=DESIGN)
    archive = backup_manager.create_backup(web.root, web.root / 'out')
    (web.plugins / 'my-clock').rename(web.plugins / 'custom-clock')
    result = backup_manager.restore_backup(archive, web.root)
    assert result.made_plugins == [] and not (web.plugins / 'my-clock').exists()


def test_plugins_are_not_restored_when_not_asked_for(web, fresh):
    web.client.post('/composer/api/install', json=DESIGN)
    archive = backup_manager.create_backup(web.root, web.root / 'out')
    options = backup_manager.RestoreOptions(reinstall_plugins=False)
    result = backup_manager.restore_backup(archive, fresh, options)
    assert 'made_plugins' in result.skipped and not list((fresh / 'plugin-repos').iterdir())


@pytest.mark.parametrize('name', ['made_plugins/Bad Id/manifest.json', 'made_plugins/ok/.git/config',
                                  'made_plugins/stray.txt', 'made_plugins/ok/only-this.py'])
def test_a_tampered_backup_cannot_place_other_files(tmp_path, fresh, name):
    archive = tmp_path / 'b.zip'
    archive.write_bytes(zipped({name: 'x', 'manifest.json': json.dumps(
        {'schema_version': backup_manager.SCHEMA_VERSION})}))
    result = backup_manager.restore_backup(archive, fresh)
    assert result.errors and not list((fresh / 'plugin-repos').iterdir())


def test_the_plugin_says_it_has_no_store_copy(web):
    """Update, Update All and automatic updates all skip ``local_only``."""
    web.client.post('/composer/api/install', json=DESIGN)
    assert json.loads((web.plugins / 'my-clock' / 'manifest.json').read_text())['local_only'] is True
