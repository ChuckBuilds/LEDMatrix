"""A download that stops half-way must never look like an installed plugin."""

import errno
import io
import json
import os
import shutil
import zipfile

import flask
import pytest

from src.plugin_system.plugin_dirs import is_ignored_dir_name
from src.plugin_system.store_manager import PluginStoreManager

URL = "https://github.com/ChuckBuilds/ledmatrix-plugins"
FILES = {"manifest.json": json.dumps({"id": "demo"}).encode(),
         "manager.py": b"import helper", "lib/helper.py": b"x = 1"}


class Response:
    def __init__(self, status=200, content=b"", data=None):
        self.status_code, self.content, self._data = status, content, data

    def json(self):
        return self._data


@pytest.fixture
def store(tmp_path):
    return PluginStoreManager(plugins_dir=str(tmp_path / "plugins"))


def serve(store, monkeypatch, on_file=lambda name: None, files=FILES):
    def get(url, **_kwargs):
        if "/git/trees/" in url:
            return Response(data={"tree": [
                {"path": f"plugins/demo/{name}", "type": "blob"} for name in files]})
        name = url.split("/plugins/demo/")[1]
        return on_file(name) or Response(content=files[name])
    monkeypatch.setattr(store, "_http_get_with_retries", get)


def download(store):
    return store._install_from_monorepo_api(URL, "main", "plugins/demo", store.plugins_dir / "demo")


def test_a_finished_download_is_the_plugin_and_nothing_else(store, monkeypatch):
    serve(store, monkeypatch)
    assert download(store)
    assert [p.name for p in store.plugins_dir.iterdir()] == ["demo"]
    for name, content in FILES.items():
        assert (store.plugins_dir / "demo" / name).read_bytes() == content


def test_a_power_cut_leaves_no_plugin_and_the_next_install_works(store, monkeypatch):
    def cut(name):
        if name == "lib/helper.py":
            raise KeyboardInterrupt  # like a power cut: no clean-up runs
    serve(store, monkeypatch, cut)
    with pytest.raises(KeyboardInterrupt):
        download(store)
    assert not (store.plugins_dir / "demo").exists()
    assert all(is_ignored_dir_name(p.name) for p in store.plugins_dir.iterdir())

    serve(store, monkeypatch, files={k: v for k, v in FILES.items() if k != "manager.py"})
    assert download(store)
    assert [p.name for p in store.plugins_dir.iterdir()] == ["demo"]
    assert not (store.plugins_dir / "demo" / "manager.py").exists()  # nothing of the first try


@pytest.mark.parametrize("files,on_file", [
    (FILES, lambda name: Response(status=404) if name == "manager.py" else None),
    ({**FILES, "../../outside.py": b""}, lambda name: None)])
def test_a_failed_download_leaves_nothing(store, monkeypatch, files, on_file):
    serve(store, monkeypatch, on_file, files)
    assert not download(store)
    assert list(store.plugins_dir.iterdir()) == []


def test_the_folder_of_an_install_from_a_url_may_exist(store, monkeypatch, tmp_path):
    serve(store, monkeypatch)
    target = tmp_path / "made-before"
    target.mkdir()
    assert store._install_from_monorepo_api(URL, "main", "plugins/demo", target)
    assert (target / "lib" / "helper.py").exists()


def archive(folder):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as made:
        for name, content in FILES.items():
            made.writestr(f"{folder}/{name}", content)
    return data.getvalue()


@pytest.mark.parametrize("folder,download_zip", [
    ("repo-main/plugins/demo", lambda store, target: store._install_from_monorepo_zip(
        URL, "plugins/demo", target)),
    ("repo-main", lambda store, target: store._install_via_download(URL, target))])
def test_an_archive_from_another_disk_is_all_or_nothing_too(store, monkeypatch, folder, download_zip):
    class Archive(Response):
        def raise_for_status(self):
            pass

        def iter_content(self, chunk_size):
            yield archive(folder)
    monkeypatch.setattr(store, "_http_get_with_retries", lambda *a, **k: Archive())
    target = store.plugins_dir / "demo"
    rename, copy = os.rename, shutil.copy2

    def other_disk(source, to, **kwargs):
        if ".downloading-" in str(to):
            raise OSError(errno.EXDEV, "another disk")
        return rename(source, to, **kwargs)

    def cut(source, to, **kwargs):
        if os.fspath(source).endswith("manager.py"):
            raise KeyboardInterrupt
        return copy(source, to, **kwargs)
    monkeypatch.setattr(os, "rename", other_disk)
    with monkeypatch.context() as power:
        power.setattr(shutil.move, "__defaults__", (cut,))
        with pytest.raises(KeyboardInterrupt):
            download_zip(store, target)
    assert not target.exists()
    assert download_zip(store, target)
    assert [p.name for p in store.plugins_dir.iterdir()] == ["demo"]
    assert (target / "lib" / "helper.py").read_bytes() == FILES["lib/helper.py"]


def test_the_files_are_on_the_disk_before_the_plugin_is_there(store, monkeypatch):
    serve(store, monkeypatch)
    target, written = store.plugins_dir / "demo", []
    write_out = store._write_out

    def note(path):
        written.append((os.path.relpath(path, store.plugins_dir), target.exists()))
        write_out(path)
    monkeypatch.setattr(store, "_write_out", note)
    assert download(store)
    assert written[-1] == (".", True)
    assert not any(there for _, there in written[:-1])
    assert {name for name, _ in written[:-1]} == {
        f".downloading-demo{rest}" for rest in ("", "/manifest.json", "/manager.py", "/lib", "/lib/helper.py")}


def test_the_composer_does_not_offer_an_unfinished_download(store, monkeypatch):
    from web_interface.blueprints import composer
    monkeypatch.setattr(composer.composer_bp, "plugins_dir", str(store.plugins_dir), raising=False)
    for name in ("whole", ".downloading-demo"):
        (store.plugins_dir / name).mkdir()
        (store.plugins_dir / name / "manifest.json").write_text(json.dumps({"id": name}))
    app = flask.Flask(__name__)
    app.register_blueprint(composer.composer_bp, url_prefix="/composer")
    assert [p["id"] for p in app.test_client().get("/composer/api/plugins").get_json()] == ["whole"]
