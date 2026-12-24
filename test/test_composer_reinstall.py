"""A plugin rebuilt in the Composer after being uninstalled must survive.

Uninstalling records the id, and the web app deletes the directory of every
recorded id when it starts. The Composer's install did not clear the record,
so the rebuilt plugin was gone after the next restart.
"""
import flask
import pytest

from src.plugin_system.store_manager import PluginStoreManager
from web_interface.blueprints import composer as C

DESIGN = {
    'metadata': {'id': 'my-clock', 'name': 'My Clock', 'author': 'me'},
    'elements': [{'id': 1, 'type': 'text', 'text': 'HI', 'x': 0, 'y': 0}],
    'dataModel': {'configVars': [], 'dataSources': []},
}


@pytest.fixture
def store(tmp_path, monkeypatch):
    plugins = tmp_path / 'plugins'
    plugins.mkdir()
    manager = PluginStoreManager(plugins_dir=str(plugins),
                                 uninstalled_registry_path=str(tmp_path / 'uninstalled.json'))
    monkeypatch.setattr(C.composer_bp, 'plugins_dir', str(plugins), raising=False)
    monkeypatch.setattr(C.composer_bp, 'plugin_catalog', None, raising=False)
    monkeypatch.setattr(C.composer_bp, 'plugin_store_manager', manager, raising=False)
    return manager


def test_a_rebuilt_plugin_survives_the_next_start(store):
    app = flask.Flask(__name__)
    app.register_blueprint(C.composer_bp, url_prefix='/composer')
    store.record_uninstalled_plugin('my-clock')
    store.record_uninstalled_plugin('other')

    assert app.test_client().post('/composer/api/install', json=DESIGN).status_code == 200
    store.purge_uninstalled_plugins()  # what app.py does at start

    assert (store.plugins_dir / 'my-clock' / 'manager.py').exists()
    assert store.get_uninstalled_plugins() == {'other'}
