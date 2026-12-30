"""Installing a plugin from an uploaded ZIP: what is refused, and how."""
import codecs
import io
import json
import threading
import zipfile
from types import SimpleNamespace

import flask
import pytest

from src.plugin_system import plugin_zip as Z
from src.plugin_system.store_manager import PluginStoreManager
from web_interface.blueprints.api_v3 import api_v3

MANIFEST = {'id': 'tide-clock', 'name': 'Tide Clock', 'version': '1.0.0', 'author': 'Ann',
            'class_name': 'TideClock', 'display_modes': ['tide_clock']}
CODE = 'class TideClock:\n    pass\n'


def build(files=None, folder='', manifest=None, raw=()):
    """A ZIP of the sample plugin, with ``files`` added or (None) left out."""
    contents = {'manifest.json': json.dumps({**MANIFEST, **(manifest or {})}), 'manager.py': CODE, **(files or {})}
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as zf:
        for name, text in contents.items():
            if text is not None:
                zf.writestr(folder + name, text)
        for name, text in raw:
            zf.writestr(name, text)
    return out.getvalue()


@pytest.fixture
def web(tmp_path, monkeypatch):
    plugins = tmp_path / 'plugin-repos'
    plugins.mkdir()
    store = PluginStoreManager(plugins_dir=str(plugins), uninstalled_registry_path=str(tmp_path / 'gone.json'))
    installed = []
    monkeypatch.setattr(store, '_install_dependencies', lambda path: installed.append(path) or True)
    for name, value in {'plugin_store_manager': store, 'schema_manager': None, 'plugin_catalog': None,
                        'config_manager': SimpleNamespace(load_config=lambda: {})}.items():
        monkeypatch.setattr(api_v3, name, value, raising=False)
    app = flask.Flask(__name__)
    app.register_blueprint(api_v3, url_prefix='/api/v3')

    def post(blob, **fields):
        data = {**fields, 'file': (io.BytesIO(blob), 'plugin.zip')} if blob is not None else fields
        return app.test_client().post('/api/v3/plugins/install-from-zip', data=data)

    return SimpleNamespace(post=post, plugins=plugins, store=store, installed=installed)


def test_the_first_request_installs_nothing(web):
    answer = web.post(build({'requirements.txt': '# needed\nfoo>=1  # why\n\n'}))
    assert answer.status_code == 200
    plugin = answer.get_json()['plugin']
    assert (plugin['name'], plugin['author'], plugin['installed']) == ('Tide Clock', 'Ann', False)
    assert plugin['packages'] == ['foo>=1']
    assert list(web.plugins.iterdir()) == []


@pytest.mark.parametrize('folder', ['', 'tide-clock/', 'ledmatrix-tide-clock-main/', 'tide-clock\\'])
def test_installs_the_plugin_wherever_its_folder_is(web, folder):
    answer = web.post(build({'assets/a.txt': 'x'}, folder=folder), install='1')
    assert answer.status_code == 200, answer.get_json()
    home = web.plugins / 'tide-clock'
    assert (home / 'manager.py').read_text() == CODE
    assert (home / 'assets' / 'a.txt').read_text() == 'x'
    assert web.installed == [home]


def test_an_installed_plugin_is_replaced_only_when_told_to(web):
    web.post(build(), install='1')
    newer = build({'manager.py': CODE + 'NEW = True\n'})
    assert web.post(newer).get_json()['plugin']['installed'] is True
    assert web.post(newer, install='1').status_code == 409
    assert 'NEW' not in (web.plugins / 'tide-clock' / 'manager.py').read_text()
    assert web.post(newer, install='1', overwrite='1').status_code == 200
    assert 'NEW' in (web.plugins / 'tide-clock' / 'manager.py').read_text()
    assert [p.name for p in web.plugins.iterdir()] == ['tide-clock']


def test_a_copy_in_a_folder_with_another_name_is_the_one_replaced(web):
    home = web.plugins / 'ledmatrix-tide-clock'
    home.mkdir()
    (home / 'manifest.json').write_text(json.dumps(MANIFEST))
    assert web.post(build(), install='1').status_code == 409
    assert web.post(build(), install='1', overwrite='1').status_code == 200
    assert [p.name for p in web.plugins.iterdir()] == ['ledmatrix-tide-clock']


def test_a_plugin_uninstalled_before_stays_installed(web):
    web.store.record_uninstalled_plugin('tide-clock')
    web.post(build(), install='1')
    assert not web.store.is_plugin_uninstalled('tide-clock')


def test_what_only_belongs_to_the_senders_computer_is_left_out(web):
    web.post(build({'.git/config': '[core]', '.plugin_metadata.json': '{}', '__pycache__/x.pyc': 'x'},
                   folder='p/', raw=[('__MACOSX/p/._manager.py', 'x')]), install='1')
    names = {p.name for p in (web.plugins / 'tide-clock').iterdir()}
    assert names == {'manifest.json', 'manager.py'}


@pytest.mark.parametrize('blob, says', [
    (b'not a zip', 'not a ZIP'),
    (build({'manifest.json': None}), 'no manifest.json'),
    (build(folder='a/b/'), 'no manifest.json'),
    (build({'manifest.json': '{\n"id": }'}), 'manifest.json has a mistake in line 2'),
    (build({'manifest.json': '[]'}), 'must be a JSON object'),
    (build(manifest={'version': ''}), 'has no version'),
    (build(manifest={'id': 5}), 'must be text'),
    (build(manifest={'id': '../evil'}), 'may only have letters'),
    (build(manifest={'entry_point': '../manager.py'}), 'not in the ZIP'),
    (build({'manager.py': None}), 'not in the ZIP'),
    (build({'manager.py': 'x = 1\nclass (:\n'}), 'manager.py has a mistake in line 2'),
    (build({'manager.py': 'class Other: pass'}), 'has no such class'),
    (build({'config_schema.json': '{'}), 'config_schema.json has a mistake'),
    (build(raw=[('../evil.py', 'x')]), 'unsafe path'),
    (build(raw=[('/etc/evil', 'x')]), 'unsafe path'),
    (build(raw=[('..\\evil.py', 'x')]), 'unsafe path'),
    (build(folder='one/', raw=[('two/manifest.json', '{}')]), 'several plugins'),
    (build(raw=[('two/manifest.json', json.dumps(MANIFEST))]), 'several plugins'),
])
def test_refuses_with_a_reason_its_author_can_act_on(web, blob, says):
    for fields in ({}, {'install': '1'}):
        answer = web.post(blob, **fields)
        assert answer.status_code == 422
        assert says in answer.get_json()['message']
    assert list(web.plugins.iterdir()) == []


def test_another_programs_manifest_is_just_a_file(web):
    blob = build(raw=[('web/manifest.json', '{"short_name": "Tides"}'), ('old/manifest.json', 'x')])
    assert web.post(blob, install='1').status_code == 200
    assert (web.plugins / 'tide-clock' / 'web' / 'manifest.json').exists()


def test_folders_written_with_backslashes(web):
    assert web.post(build(raw=[('sub\\', ''), ('sub\\x.py', 'x')]), install='1').status_code == 200
    assert (web.plugins / 'tide-clock' / 'sub' / 'x.py').read_text() == 'x'


def test_a_damaged_file_is_named(web):
    code = CODE + ''.join(f'A{n} = {n * 7919}\n' for n in range(400))
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('manifest.json', json.dumps(MANIFEST))
        zf.writestr('manager.py', code)
        start = zf.getinfo('manager.py').header_offset + 30 + len('manager.py')
    blob = bytearray(out.getvalue())
    blob[start:start + 40] = b'\xff' * 40
    answer = web.post(bytes(blob))
    assert answer.status_code == 422
    assert 'manager.py in that ZIP is damaged' in answer.get_json()['message']


def test_a_byte_order_mark_is_taken_off(web):
    files = {name: codecs.BOM_UTF8 + text.encode() for name, text in
             (('manifest.json', json.dumps(MANIFEST)), ('config_schema.json', '{"type": "object"}'))}
    assert web.post(build(files), install='1').status_code == 200
    for name in files:
        json.loads((web.plugins / 'tide-clock' / name).read_text(encoding='utf-8'))


def test_another_plugin_in_a_folder_of_that_name_is_kept(web):
    home = web.plugins / 'tide-clock'
    home.mkdir()
    (home / 'manifest.json').write_text(json.dumps({**MANIFEST, 'id': 'other'}))
    answer = web.post(build(), install='1', overwrite='1')
    assert answer.status_code == 422
    assert 'belongs to another plugin' in answer.get_json()['message']
    assert json.loads((home / 'manifest.json').read_text())['id'] == 'other'


def test_a_broken_copy_can_be_replaced(web):
    home = web.plugins / 'tide-clock'
    home.mkdir()
    (home / 'manifest.json').write_text('{')
    assert web.post(build(), install='1').status_code == 409
    assert web.post(build(), install='1', overwrite='1').status_code == 200
    assert (home / 'manager.py').read_text() == CODE


def test_of_two_at_once_the_second_asks_before_replacing(web, monkeypatch):
    unpacked = threading.Barrier(2, timeout=10)
    unpack = Z.PluginZip.unpack

    def both_unpacked(self, target):
        unpack(self, target)
        unpacked.wait()

    monkeypatch.setattr(Z.PluginZip, 'unpack', both_unpacked)
    answers = []
    threads = [threading.Thread(target=lambda: answers.append(web.post(build(), install='1').status_code))
               for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(20)
    assert sorted(answers) == [200, 409]
    assert [p.name for p in web.plugins.iterdir()] == ['tide-clock']


def test_limits(web, monkeypatch):
    monkeypatch.setattr(Z, 'MAX_UNPACKED_BYTES', 1000)
    assert 'more than a plugin' in web.post(build({'big.txt': 'x' * 2000})).get_json()['message']
    monkeypatch.setattr(Z, 'MAX_FILES', 2)
    assert 'more than a plugin' in web.post(build({'one.txt': 'x'})).get_json()['message']
    monkeypatch.setattr(Z, 'MAX_UPLOAD_BYTES', 10)
    assert 'larger than' in web.post(build()).get_json()['message']


def test_a_plugin_for_a_newer_core_is_refused(web):
    answer = web.post(build(manifest={'compatible_versions': ['>=99.0.0']}), install='1')
    assert answer.status_code == 422
    assert '99.0.0' in answer.get_json()['message']
    assert list(web.plugins.iterdir()) == []


def test_no_file(web):
    assert web.post(None).status_code == 400
