"""Plugins from the user's saved registries install and update, not only the
official registry's.

Before this, a plugin listed by a saved registry (a third-party monorepo with
its own plugins.json) could be browsed and installed from the custom-registry
panel, but:

- update_plugin looked only in the official registry, so a non-git install of
  it failed with "not found in registry", every time;
- nothing recorded where a URL install came from, so there was nowhere else
  to look;
- a saved repo's "registry" type was guessed from its URL, so a registry not
  named like ``ledmatrix-plugins`` (``someone/someone-ledmatrixplugins``) was
  saved as "single" and the store listing skipped it.
"""

import json
import subprocess
import threading
from unittest.mock import MagicMock

import pytest

from src.plugin_system import compatibility, store_install, store_update
from src.plugin_system.saved_repositories import SavedRepositoriesManager
from src.plugin_system.store_manager import PluginStoreManager
from test._api_v3_test_helpers import api_v3_client, api_v3_module  # noqa: F401

CUSTOM_REPO = "https://github.com/someone/someone-ledmatrixplugins"
OTHER_REPO = "https://github.com/someone/single-plugin"


def entry(plugin_id="ketchup", version="1.2.2", **extra):
    return {"id": plugin_id, "name": plugin_id.title(), "repo": CUSTOM_REPO,
            "branch": "main", "plugin_path": f"plugins/{plugin_id}",
            "latest_version": version, **extra}


@pytest.fixture
def store(tmp_path, monkeypatch):
    plugins_dir = tmp_path / "plugin-repos"
    plugins_dir.mkdir()
    store = PluginStoreManager(
        plugins_dir=str(plugins_dir),
        uninstalled_registry_path=str(tmp_path / "uninstalled.json"))

    saved = SavedRepositoriesManager(config_path=str(tmp_path / "saved.json"))
    saved.add(CUSTOM_REPO)   # guessed "single": the name has no "ledmatrix-plugins"
    saved.add(OTHER_REPO)
    store.saved_repositories_manager = saved

    # No network: an empty official registry, one custom registry, and no
    # GitHub metadata.
    store.registries = {CUSTOM_REPO: {"plugins": [entry()]}}
    store.registry_fetches = []

    def fetch_registry_from_url(url):
        store.registry_fetches.append(url)
        return store.registries.get(url)

    monkeypatch.setattr(store, "fetch_registry", lambda *a, **k: {"plugins": []})
    monkeypatch.setattr(store, "fetch_registry_from_url", fetch_registry_from_url)
    monkeypatch.setattr(store, "_get_github_repo_info", lambda *a, **k: {})
    monkeypatch.setattr(store, "_get_latest_commit_info", lambda *a, **k: None)
    monkeypatch.setattr(store, "_fetch_manifest_from_github", lambda *a, **k: None)
    monkeypatch.setattr(store, "_install_dependencies", lambda *a, **k: True)
    return store


def install_dir(store, plugin_id="ketchup", version="1.2.1", origin=None):
    path = store.plugins_dir / plugin_id
    path.mkdir()
    (path / "manifest.json").write_text(json.dumps(
        {"id": plugin_id, "name": "K", "version": version}))
    if origin is not None:
        (path / ".plugin_metadata.json").write_text(json.dumps(origin))
    return path


# ── looking a plugin up ───────────────────────────────────────────────────────

class TestLookup:
    def test_only_when_asked(self, store):
        """Every other caller keeps the official-registry-only answer."""
        assert store.get_plugin_info("ketchup") is None
        assert store.registry_fetches == []

    def test_found_in_a_saved_registry_and_marked(self, store):
        info = store.get_plugin_info("ketchup", include_saved_repos=True)
        assert info["repo"] == CUSTOM_REPO
        assert info["plugin_path"] == "plugins/ketchup"
        assert info["_source"] == "custom_repository"
        assert info["_repository_url"] == CUSTOM_REPO

    def test_the_official_registry_wins(self, store, monkeypatch):
        official = {"id": "ketchup", "repo": "https://github.com/official/plugins"}
        monkeypatch.setattr(store, "fetch_registry", lambda *a, **k: {"plugins": [official]})
        info = store.get_plugin_info("ketchup", include_saved_repos=True)
        assert info["repo"] == "https://github.com/official/plugins"
        assert store.registry_fetches == []

    def test_an_entry_without_repo_gets_the_registry_url(self, store):
        store.registries[CUSTOM_REPO] = {"plugins": [{"id": "ketchup", "plugin_path": "plugins/ketchup"}]}
        assert store.get_plugin_info("ketchup", include_saved_repos=True)["repo"] == CUSTOM_REPO

    def test_a_non_plugin_entry_is_not_offered(self, store):
        store.registries[CUSTOM_REPO] = {"plugins": [entry(type="skin")]}
        assert store.get_plugin_info("ketchup", include_saved_repos=True) is None

    def test_a_misguessed_type_is_corrected(self, store):
        store.get_plugin_info("ketchup", include_saved_repos=True)
        types = {r["url"]: r["type"] for r in store.saved_repositories_manager.get_all()}
        assert types == {CUSTOM_REPO: "registry", OTHER_REPO: "single"}
        # ...and saved, not just in memory.
        reloaded = SavedRepositoriesManager(config_path=str(store.saved_repositories_manager.config_path))
        assert {r["url"]: r["type"] for r in reloaded.get_all()}[CUSTOM_REPO] == "registry"

    def test_registries_and_misses_are_cached(self, store):
        """A single-plugin repo has no plugins.json: without caching the miss,
        every store listing would re-probe it."""
        store.get_plugin_info("ketchup", include_saved_repos=True)
        store.get_plugin_info("nope", include_saved_repos=True)
        assert sorted(store.registry_fetches) == sorted([CUSTOM_REPO, OTHER_REPO])
        store.get_plugin_info("nope", include_saved_repos=True, force_refresh=True)
        assert len(store.registry_fetches) == 4

    def test_no_saved_repositories_manager(self, store):
        store.saved_repositories_manager = None
        assert store.get_plugin_info("ketchup", include_saved_repos=True) is None


class TestSearch:
    def test_lists_a_registry_saved_as_single(self, store):
        plugins = store.search_plugins(fetch_commit_info=False,
                                       saved_repositories_manager=store.saved_repositories_manager)
        assert [(p["id"], p["_source"]) for p in plugins] == [("ketchup", "custom_repository")]

    def test_does_not_grow_the_cached_official_registry(self, store, monkeypatch):
        """The custom entries were appended to the cached official list itself,
        so each listing added another copy until the cache expired."""
        official = {"plugins": [{"id": "clock", "repo": "https://github.com/official/plugins"}]}
        monkeypatch.setattr(store, "fetch_registry", lambda *a, **k: official)
        for _ in range(3):
            plugins = store.search_plugins(fetch_commit_info=False,
                                           saved_repositories_manager=store.saved_repositories_manager)
        assert [p["id"] for p in plugins] == ["clock", "ketchup"]
        assert official["plugins"] == [{"id": "clock", "repo": "https://github.com/official/plugins"}]
        assert "_source" not in store.registries[CUSTOM_REPO]["plugins"][0]


# ── installing ────────────────────────────────────────────────────────────────

def fake_monorepo_download(version="1.2.2"):
    def _install_from_monorepo(download_url, subpath, target):
        target.mkdir(parents=True, exist_ok=True)
        (target / "manifest.json").write_text(json.dumps({
            "id": "ketchup", "name": "K", "class_name": "K",
            "display_modes": ["k"], "version": version}))
        return True
    return _install_from_monorepo


class TestInstall:
    def test_install_finds_a_saved_registry_plugin_and_records_its_origin(self, store, monkeypatch):
        monkeypatch.setattr(store, "_install_from_monorepo", fake_monorepo_download())
        assert store.install_plugin("ketchup") is True
        origin = json.loads((store.plugins_dir / "ketchup" / ".plugin_metadata.json").read_text())
        assert origin == {"install_type": "url", "repo_url": CUSTOM_REPO,
                          "plugin_path": "plugins/ketchup", "branch": "main"}

    def test_an_official_install_records_nothing(self, store, monkeypatch):
        official = dict(entry(), repo="https://github.com/official/plugins")
        monkeypatch.setattr(store, "fetch_registry", lambda *a, **k: {"plugins": [official]})
        monkeypatch.setattr(store, "_install_from_monorepo", fake_monorepo_download())
        assert store.install_plugin("ketchup") is True
        assert not (store.plugins_dir / "ketchup" / ".plugin_metadata.json").exists()

    def test_install_from_url_records_a_monorepo_subdirectory(self, store, monkeypatch):
        monkeypatch.setattr(store, "_install_from_monorepo", fake_monorepo_download())
        result = store.install_from_url(CUSTOM_REPO, plugin_path="plugins/ketchup", branch="main")
        assert result["success"], result
        origin = json.loads((store.plugins_dir / "ketchup" / ".plugin_metadata.json").read_text())
        assert origin["repo_url"] == CUSTOM_REPO and origin["plugin_path"] == "plugins/ketchup"

    def test_install_from_url_records_nothing_for_a_git_checkout(self, store, monkeypatch):
        def clone(repo_url, target, branches):
            fake_monorepo_download()(None, None, target)
            (target / ".git").mkdir()
            return "main"
        monkeypatch.setattr(store, "_install_via_git", clone)
        assert store.install_from_url(OTHER_REPO)["success"]
        assert not (store.plugins_dir / "ketchup" / ".plugin_metadata.json").exists()


# ── updating ──────────────────────────────────────────────────────────────────

class TestUpdateFromSavedRegistry:
    """A non-git install with no recorded origin -- every install made before
    this change -- is found through the saved registries."""

    def test_a_newer_version_is_reinstalled(self, store, monkeypatch):
        install_dir(store, version="1.2.1")
        calls = []
        monkeypatch.setattr(store, "_reinstall_with_rollback",
                            lambda pid, path: calls.append(pid) or True)
        assert store.update_plugin("ketchup") is True
        assert calls == ["ketchup"]

    def test_the_same_version_is_left_alone(self, store, monkeypatch):
        install_dir(store, version="1.2.2")
        monkeypatch.setattr(store, "_reinstall_with_rollback",
                            MagicMock(side_effect=AssertionError("reinstalled")))
        assert store.update_plugin("ketchup") is True

    def test_end_to_end_the_reinstall_comes_from_the_saved_registry(self, store, monkeypatch):
        install_dir(store, version="1.2.1")
        monkeypatch.setattr(store, "_install_from_monorepo", fake_monorepo_download("1.2.2"))
        assert store.update_plugin("ketchup") is True
        manifest = json.loads((store.plugins_dir / "ketchup" / "manifest.json").read_text())
        assert manifest["version"] == "1.2.2"
        # ...and from now on it knows where it came from.
        assert (store.plugins_dir / "ketchup" / ".plugin_metadata.json").exists()

    def test_still_fails_when_no_registry_lists_it(self, store, monkeypatch):
        install_dir(store, plugin_id="unknown")
        assert store.update_plugin("unknown") is False


class TestUpdateFromOrigin:
    ORIGIN = {"install_type": "url", "repo_url": CUSTOM_REPO,
              "plugin_path": "plugins/ketchup", "branch": "dev"}

    def _remote(self, store, monkeypatch, manifest):
        asked = []

        def fetch(repo_url, branch, path, force_refresh=False):
            asked.append((repo_url, branch, path))
            return manifest
        monkeypatch.setattr(store, "_fetch_manifest_from_github", fetch)
        return asked

    def test_a_newer_remote_is_installed_from_the_recorded_place(self, store, monkeypatch):
        install_dir(store, version="1.2.1", origin=self.ORIGIN)
        asked = self._remote(store, monkeypatch, {"version": "1.3.0"})
        calls = []
        monkeypatch.setattr(store, "install_from_url",
                            lambda *a, **k: calls.append((a, k)) or {"success": True})
        assert store.update_plugin("ketchup") is True
        assert asked == [(CUSTOM_REPO, "dev", "plugins/ketchup/manifest.json")]
        assert calls == [((CUSTOM_REPO,), {"plugin_id": "ketchup", "plugin_path": "plugins/ketchup",
                                           "branch": "dev", "branch_only": True})]

    @pytest.mark.parametrize("remote", ["1.2.1", "v1.2.1", "1.0.0"])
    def test_an_equal_or_older_remote_is_nothing_to_do(self, store, monkeypatch, remote):
        install_dir(store, version="1.2.1", origin=self.ORIGIN)
        self._remote(store, monkeypatch, {"version": remote})
        monkeypatch.setattr(store, "install_from_url",
                            MagicMock(side_effect=AssertionError("reinstalled")))
        assert store.update_plugin("ketchup") is True

    def test_an_unreadable_remote_fails_and_leaves_the_install(self, store, monkeypatch):
        install_dir(store, version="1.2.1", origin=self.ORIGIN)
        self._remote(store, monkeypatch, None)
        monkeypatch.setattr(store, "install_from_url",
                            MagicMock(side_effect=AssertionError("reinstalled")))
        assert store.update_plugin("ketchup") is False
        assert (store.plugins_dir / "ketchup" / "manifest.json").exists()

    def test_the_origin_beats_an_official_plugin_of_the_same_id(self, store, monkeypatch):
        """It says where this install actually came from."""
        official = dict(entry(version="9.9.9"), repo="https://github.com/official/plugins")
        monkeypatch.setattr(store, "fetch_registry", lambda *a, **k: {"plugins": [official]})
        install_dir(store, version="1.2.1", origin=self.ORIGIN)
        self._remote(store, monkeypatch, {"version": "1.2.1"})
        monkeypatch.setattr(store, "_reinstall_with_rollback",
                            MagicMock(side_effect=AssertionError("used the official registry")))
        assert store.update_plugin("ketchup") is True

    def test_a_failed_install_is_reported(self, store, monkeypatch):
        install_dir(store, version="1.2.1", origin=self.ORIGIN)
        self._remote(store, monkeypatch, {"version": "1.3.0"})
        monkeypatch.setattr(store, "install_from_url",
                            lambda *a, **k: {"success": False, "error": "download failed"})
        assert store.update_plugin("ketchup") is False

    def test_a_bundled_plugin_is_still_left_to_ledmatrix(self, store, monkeypatch):
        install_dir(store, origin={"install_type": "bundled"})
        monkeypatch.setattr(store, "install_from_url",
                            MagicMock(side_effect=AssertionError("reinstalled")))
        assert store.update_plugin("ketchup") is True


class TestReviewFollowUps:
    """Regressions from review of the first version of this change."""

    @pytest.fixture(autouse=True)
    def _core_version(self, monkeypatch):
        # A trustworthy core, so the compatibility gate decides on evidence.
        monkeypatch.setattr(compatibility, "current_core_version", lambda: "3.9.0")

    def test_a_malformed_registry_or_entry_hides_nothing_else(self, store):
        """A null entry used to raise out of search_plugins, losing every
        repository's plugins; a non-list "plugins" likewise."""
        store.registries[CUSTOM_REPO] = {"plugins": [None, "junk", entry()]}
        store.registries[OTHER_REPO] = {"plugins": {"not": "a list"}}
        plugins = store.search_plugins(fetch_commit_info=False,
                                       saved_repositories_manager=store.saved_repositories_manager)
        assert [p["id"] for p in plugins] == ["ketchup"]
        assert store.get_plugin_info("ketchup", include_saved_repos=True)["id"] == "ketchup"

    def test_an_alias_install_survives_a_refused_reinstall(self, store, monkeypatch):
        """Installed under the saved entry's alias, the copy was not found,
        so not set aside -- and the manifest-id rename deleted it before the
        compatibility gate refused the download."""
        store.registries[CUSTOM_REPO] = {"plugins": [
            entry("custom-clock", aliases=["ledmatrix-custom-clock"])]}
        installed = install_dir(store, plugin_id="ledmatrix-custom-clock", version="1.0.0")

        def download(url, subpath, target):
            target.mkdir(parents=True, exist_ok=True)
            (target / "manifest.json").write_text(json.dumps({
                "id": "ledmatrix-custom-clock", "name": "C", "class_name": "C",
                "display_modes": ["c"], "version": "2.0.0",
                "compatible_versions": ["1.0.0 - 1.9.9"]}))
            return True
        monkeypatch.setattr(store, "_install_from_monorepo", download)

        assert store.install_plugin("custom-clock") is False
        assert json.loads((installed / "manifest.json").read_text())["version"] == "1.0.0"

    def test_the_origin_record_is_staged_with_the_files(self, store, monkeypatch):
        """Written after the move (and the lock), a concurrent reinstall's
        copy could get this install's record."""
        seen = {}
        real_move = __import__("shutil").move

        def move(src, dst):
            seen["staged"] = (__import__("pathlib").Path(src) / ".plugin_metadata.json").exists()
            return real_move(src, dst)
        monkeypatch.setattr("src.plugin_system.store_install.shutil.move", move)
        monkeypatch.setattr(store, "_install_from_monorepo", fake_monorepo_download())

        assert store.install_from_url(CUSTOM_REPO, plugin_path="plugins/ketchup")["success"]
        assert seen == {"staged": True}

    def test_an_origin_update_stays_on_its_branch(self, store, monkeypatch):
        install_dir(store, version="1.2.1", origin=TestUpdateFromOrigin.ORIGIN)
        monkeypatch.setattr(store, "_fetch_manifest_from_github", lambda *a, **k: {"version": "1.3.0"})
        tried = []

        def download(url, subpath, target):
            tried.append(url.rsplit("/", 1)[-1])
            return False  # the recorded branch's download fails
        monkeypatch.setattr(store, "_install_from_monorepo", download)

        assert store.update_plugin("ketchup") is False
        assert tried == ["dev.zip"]  # never main.zip / master.zip
        assert json.loads((store.plugins_dir / "ketchup" / "manifest.json").read_text())["version"] == "1.2.1"

    def test_an_incompatible_origin_update_is_a_refusal(self, store, monkeypatch):
        install_dir(store, version="1.2.1", origin=TestUpdateFromOrigin.ORIGIN)
        monkeypatch.setattr(store, "_fetch_manifest_from_github", lambda *a, **k: {"version": "1.3.0"})
        monkeypatch.setattr(store, "install_from_url", lambda *a, **k: {
            "success": False, "error": "needs LEDMatrix 999.0.0", "refused": True})
        assert store.update_plugin("ketchup") is False
        assert store.pop_refusal("ketchup") == "needs LEDMatrix 999.0.0"

    def test_a_failed_download_is_not_a_refusal(self, store, monkeypatch):
        install_dir(store, version="1.2.1", origin=TestUpdateFromOrigin.ORIGIN)
        monkeypatch.setattr(store, "_fetch_manifest_from_github", lambda *a, **k: {"version": "1.3.0"})
        monkeypatch.setattr(store, "install_from_url",
                            lambda *a, **k: {"success": False, "error": "download failed"})
        assert store.update_plugin("ketchup") is False
        assert store.pop_refusal("ketchup") is None

    def test_install_from_url_flags_a_compatibility_refusal(self, store, monkeypatch):
        def download(url, subpath, target):
            target.mkdir(parents=True, exist_ok=True)
            (target / "manifest.json").write_text(json.dumps({
                "id": "ketchup", "name": "K", "class_name": "K", "display_modes": ["k"],
                "compatible_versions": ["1.0.0 - 1.9.9"]}))
            return True
        monkeypatch.setattr(store, "_install_from_monorepo", download)
        result = store.install_from_url(CUSTOM_REPO, plugin_path="plugins/ketchup")
        assert result["success"] is False and result["refused"] is True


class TestSecondReview:
    """Regressions from the second review round."""

    ORIGIN = {"install_type": "url", "repo_url": CUSTOM_REPO,
              "plugin_path": "plugins/ketchup", "branch": "main"}

    def test_a_removed_repository_proves_no_alias(self, store):
        store.registries[CUSTOM_REPO] = {"plugins": [entry("clock", aliases=["my-clock"])]}
        store.get_plugin_info("clock", include_saved_repos=True)  # cached now
        assert "my-clock" in store._installed_id_candidates("clock")
        store.saved_repositories_manager.remove(CUSTOM_REPO)
        assert "my-clock" not in store._installed_id_candidates("clock")

    def test_aliases_come_from_the_first_saved_registry(self, store):
        store.registries[CUSTOM_REPO] = {"plugins": [entry("clock", aliases=["first"])]}
        store.registries[OTHER_REPO] = {"plugins": [entry("clock", aliases=["second"])]}
        # Fetched in the opposite order to the saved list.
        store._fetch_saved_registry(OTHER_REPO)
        store._fetch_saved_registry(CUSTOM_REPO)
        candidates = store._installed_id_candidates("clock")
        assert "first" in candidates and "second" not in candidates

    def _new_release(self, store, monkeypatch, succeed=True):
        monkeypatch.setattr(store, "_fetch_manifest_from_github", lambda *a, **k: {"version": "1.3.0"})

        def install_from_url(repo_url, plugin_id=None, plugin_path=None, branch=None, branch_only=False):
            if not succeed:
                return {"success": False, "error": "download failed"}
            new = store.plugins_dir / plugin_id
            new.mkdir()
            (new / "manifest.json").write_text(json.dumps({"id": plugin_id, "version": "1.3.0"}))
            return {"success": True, "plugin_id": plugin_id}
        monkeypatch.setattr(store, "install_from_url", install_from_url)

    def test_an_update_keeps_the_plugins_local_files(self, store, monkeypatch):
        old = install_dir(store, version="1.2.1", origin=self.ORIGIN)
        (old / "token.json").write_text("secret")
        self._new_release(store, monkeypatch)

        assert store.update_plugin("ketchup") is True
        new = store.plugins_dir / "ketchup"
        assert json.loads((new / "manifest.json").read_text())["version"] == "1.3.0"
        assert (new / "token.json").read_text() == "secret"
        assert [p.name for p in store.plugins_dir.iterdir()] == ["ketchup"]  # no backup left

    def test_an_install_in_the_legacy_folder_is_replaced_not_duplicated(self, store, monkeypatch):
        """Found in the sibling plugins/ folder, it used to get a second copy
        in plugins_dir, the old one left in place with its local files."""
        legacy = store.plugins_dir.parent / "plugins"
        legacy.mkdir()
        old = legacy / "ketchup"
        old.mkdir()
        (old / "manifest.json").write_text(json.dumps({"id": "ketchup", "version": "1.2.1"}))
        (old / ".plugin_metadata.json").write_text(json.dumps(self.ORIGIN))
        (old / "token.json").write_text("secret")
        self._new_release(store, monkeypatch)

        assert store.update_plugin("ketchup") is True
        assert (store.plugins_dir / "ketchup" / "token.json").read_text() == "secret"
        assert list(legacy.iterdir()) == []

    def test_a_failed_update_restores_the_install_where_it_was(self, store, monkeypatch):
        old = install_dir(store, version="1.2.1", origin=self.ORIGIN)
        (old / "token.json").write_text("secret")
        self._new_release(store, monkeypatch, succeed=False)

        assert store.update_plugin("ketchup") is False
        assert json.loads((old / "manifest.json").read_text())["version"] == "1.2.1"
        assert (old / "token.json").read_text() == "secret"
        assert [p.name for p in store.plugins_dir.iterdir()] == ["ketchup"]


class TestThirdReview:
    """Regressions from the third review round."""

    ORIGIN = TestSecondReview.ORIGIN

    def test_install_uses_the_entry_it_protected(self, store, monkeypatch):
        """The entry is resolved once: a second lookup inside the install
        could get another answer (here, a registry whose next reply moves
        the plugin) than the one whose installed copy was set aside."""
        monkeypatch.setattr(compatibility, "current_core_version", lambda: "3.9.0")
        replies = iter([
            {"plugins": [entry("clock", aliases=["old-clock"])]},
            {"plugins": [entry("clock", plugin_path="plugins/moved")]},
        ])
        monkeypatch.setattr(store, "fetch_registry_from_url",
                            lambda url: next(replies) if url == CUSTOM_REPO else None)
        installed = install_dir(store, plugin_id="old-clock", version="1.0.0")
        subpaths = []

        def download(url, subpath, target):
            subpaths.append(subpath)
            target.mkdir(parents=True, exist_ok=True)
            (target / "manifest.json").write_text(json.dumps({
                "id": "old-clock", "name": "C", "class_name": "C", "display_modes": ["c"],
                "compatible_versions": ["1.0.0 - 1.9.9"]}))  # refused after download
            return True
        monkeypatch.setattr(store, "_install_from_monorepo", download)

        assert store.install_plugin("clock") is False
        assert subpaths == ["plugins/clock"]  # the entry that was protected
        assert json.loads((installed / "manifest.json").read_text())["version"] == "1.0.0"

    def _locks(self, store, monkeypatch, on_acquire=None):
        keys = []
        real = store._get_reinstall_lock

        def lock(key):
            keys.append(key)
            if on_acquire is not None and len(keys) == 1:
                on_acquire()
            return real(key)
        monkeypatch.setattr(store, "_get_reinstall_lock", lock)
        return keys

    def _remote(self, store, monkeypatch, version="1.3.0"):
        monkeypatch.setattr(store, "_fetch_manifest_from_github", lambda *a, **k: {"version": version})

    def test_aliases_of_one_install_share_its_lock(self, store, monkeypatch):
        store.registries[CUSTOM_REPO] = {"plugins": [entry("clock", aliases=["ledmatrix-clock"])]}
        install_dir(store, plugin_id="ledmatrix-clock", version="1.3.0", origin=self.ORIGIN)
        self._remote(store, monkeypatch)
        keys = self._locks(store, monkeypatch)
        assert store.update_plugin("clock") is True
        # Both, as install_plugin takes them: an install of `clock` waits
        # even while ledmatrix-clock/ is set aside and no longer found.
        assert keys[:2] == ["clock", "ledmatrix-clock"]

    def test_an_install_moved_while_waiting_is_not_updated(self, store, monkeypatch):
        path = install_dir(store, version="1.2.1", origin=self.ORIGIN)
        self._remote(store, monkeypatch)
        self._locks(store, monkeypatch, on_acquire=lambda: path.rename(path.with_name("elsewhere")))
        monkeypatch.setattr(store, "install_from_url",
                            MagicMock(side_effect=AssertionError("installed")))
        assert store.update_plugin("ketchup") is False

    def test_an_install_updated_while_waiting_is_left_alone(self, store, monkeypatch):
        path = install_dir(store, version="1.2.1", origin=self.ORIGIN)
        self._remote(store, monkeypatch)

        def concurrent_update():
            (path / "manifest.json").write_text(json.dumps({"id": "ketchup", "version": "1.3.0"}))
        self._locks(store, monkeypatch, on_acquire=concurrent_update)
        monkeypatch.setattr(store, "install_from_url",
                            MagicMock(side_effect=AssertionError("installed twice")))
        assert store.update_plugin("ketchup") is True

    def test_an_install_of_an_alias_takes_the_updates_lock(self, store, monkeypatch):
        """install_plugin("clock") and an origin update of ledmatrix-clock/
        replace the same directory, so they must hold the same lock."""
        store.registries[CUSTOM_REPO] = {"plugins": [entry("clock", aliases=["ledmatrix-clock"])]}
        install_dir(store, plugin_id="ledmatrix-clock", version="1.2.1")
        keys = self._locks(store, monkeypatch)
        monkeypatch.setattr(store, "_install_plugin_impl", MagicMock(return_value=False))
        assert store.install_plugin("clock") is False
        assert keys[:2] == ["clock", "ledmatrix-clock"]
        assert (store.plugins_dir / "ledmatrix-clock" / "manifest.json").exists()

    def test_an_install_renamed_while_waiting_is_relocked_under_its_new_name(self, store, monkeypatch):
        store.registries[CUSTOM_REPO] = {
            "plugins": [entry("clock", aliases=["ledmatrix-clock", "old-clock"])]}
        path = install_dir(store, plugin_id="ledmatrix-clock", version="1.2.1")
        keys = self._locks(store, monkeypatch,
                           on_acquire=lambda: path.rename(path.with_name("old-clock")))
        impl = MagicMock(return_value=False)
        monkeypatch.setattr(store, "_install_plugin_impl", impl)
        assert store.install_plugin("clock") is False
        assert "old-clock" in keys and impl.call_count == 1
        assert (store.plugins_dir / "old-clock" / "manifest.json").exists()  # restored

    def test_installs_of_one_id_serialize_while_its_copy_is_set_aside(self, store):
        """The first install sets ledmatrix-clock/ aside; a second install of
        `clock` then finds nothing installed, and must still wait for it."""
        store.registries[CUSTOM_REPO] = {"plugins": [entry("clock", aliases=["ledmatrix-clock"])]}
        install_dir(store, plugin_id="ledmatrix-clock", version="1.2.1")
        inside, release, calls = threading.Event(), threading.Event(), []

        def impl(plugin_id, branch=None, **kwargs):
            calls.append(plugin_id)
            if len(calls) == 1:
                inside.set()
                release.wait(10)
            return False
        store._install_plugin_impl = impl

        first = threading.Thread(target=store.install_plugin, args=("clock",))
        first.start()
        assert inside.wait(10)
        second = threading.Thread(target=store.install_plugin, args=("clock",))
        second.start()
        second.join(0.5)
        assert calls == ["clock"]  # still waiting on the first
        release.set()
        first.join(10)
        second.join(10)
        assert len(calls) == 2
        assert (store.plugins_dir / "ledmatrix-clock" / "manifest.json").exists()

    def test_a_strict_branch_clone_never_falls_back_to_the_default(self, store, monkeypatch):
        cloned = []

        def run(cmd, **kwargs):
            cloned.append(cmd)
            raise subprocess.CalledProcessError(128, cmd)
        monkeypatch.setattr(store_install.subprocess, "run", run)
        monkeypatch.setattr(store, "_install_via_download", lambda *a, **k: False)

        result = store.install_from_url("https://github.com/x/clock", plugin_id="clock",
                                        branch="release", branch_only=True)
        assert result["success"] is False
        assert all("--branch" in cmd for cmd in cloned) and cloned

        cloned.clear()
        store.install_from_url("https://github.com/x/clock", plugin_id="clock")
        assert any("--branch" not in cmd for cmd in cloned)  # ordinary installs keep it



class TestFourthReview:
    """Regressions from the fourth review round."""

    def test_local_files_follow_a_copy_the_manifest_renamed(self, store, monkeypatch):
        """The manifest's id renames the new copy to a name no registry alias
        proves; the old copy's token must still be carried into it."""
        monkeypatch.setattr(compatibility, "current_core_version", lambda: "3.9.0")
        store.registries[CUSTOM_REPO] = {"plugins": [entry("clock")]}
        old = install_dir(store, plugin_id="clock", version="1.0.0")
        (old / "token.json").write_text("secret")

        def download(url, subpath, target):
            target.mkdir(parents=True, exist_ok=True)
            (target / "manifest.json").write_text(json.dumps({
                "id": "my-clock", "name": "C", "class_name": "C",
                "display_modes": ["c"], "version": "1.1.0"}))
            return True
        monkeypatch.setattr(store, "_install_from_monorepo", download)

        assert store.install_plugin("clock") is True
        assert (store.plugins_dir / "my-clock" / "token.json").read_text() == "secret"
        assert [p.name for p in store.plugins_dir.iterdir()] == ["my-clock"]

    def test_the_old_copy_is_kept_when_the_new_one_cannot_be_found(self, store, monkeypatch):
        old = install_dir(store, plugin_id="ketchup", version="1.0.0")
        (old / "token.json").write_text("secret")
        monkeypatch.setattr(store, "_install_plugin_impl", MagicMock(return_value=True))

        assert store.install_plugin("ketchup") is True
        kept = [p for p in store.plugins_dir.iterdir() if ".standalone-backup-" in p.name]
        assert len(kept) == 1 and (kept[0] / "token.json").read_text() == "secret"


class TestFifthReview:
    """Regressions from the fifth review round."""

    ORIGIN = TestSecondReview.ORIGIN

    def test_an_install_replaced_from_elsewhere_while_waiting_is_not_updated(self, store, monkeypatch):
        path = install_dir(store, version="1.2.1", origin=self.ORIGIN)
        monkeypatch.setattr(store, "_fetch_manifest_from_github", lambda *a, **k: {"version": "1.3.0"})

        def official_reinstall():
            (path / ".plugin_metadata.json").write_text(json.dumps(
                dict(self.ORIGIN, repo_url="https://github.com/someone-else/plugins")))
        TestThirdReview._locks(None, store, monkeypatch, on_acquire=official_reinstall)
        install = MagicMock(return_value={"success": True, "plugin_id": "ketchup"})
        monkeypatch.setattr(store, "install_from_url", install)
        assert store.update_plugin("ketchup") is False
        install.assert_not_called()  # not from the stale origin

    def test_a_registry_update_carries_local_files_to_a_renamed_copy(self, store, monkeypatch):
        monkeypatch.setattr(compatibility, "current_core_version", lambda: "3.9.0")
        store.registries[CUSTOM_REPO] = {"plugins": [entry("clock")]}
        old = install_dir(store, plugin_id="clock", version="1.0.0")
        (old / "token.json").write_text("secret")

        def download(url, subpath, target):
            target.mkdir(parents=True, exist_ok=True)
            (target / "manifest.json").write_text(json.dumps({
                "id": "my-clock", "name": "C", "class_name": "C",
                "display_modes": ["c"], "version": "1.1.0"}))
            return True
        monkeypatch.setattr(store, "_install_from_monorepo", download)

        assert store._reinstall_with_rollback("clock", old) is True
        assert (store.plugins_dir / "my-clock" / "token.json").read_text() == "secret"
        assert [p.name for p in store.plugins_dir.iterdir()] == ["my-clock"]


def test_a_git_checkout_is_never_moved_to_a_saved_registry(store, monkeypatch):
    """A clone of the plugin's own repo, also listed by a saved monorepo, would
    otherwise hit the "remote differs from registry" migration and be
    reinstalled from the monorepo. Saved registries are not asked at all."""
    install_dir(store)
    monkeypatch.setattr(store, "_get_local_git_info", lambda path: {
        "branch": "main", "sha": "abc1234", "remote_url": "https://github.com/someone/ketchup"})
    lookups = []
    real = store.get_plugin_info
    monkeypatch.setattr(store, "get_plugin_info",
                        lambda *a, **k: lookups.append(k) or real(*a, **k))

    def no_git(*a, **k):
        raise subprocess.TimeoutExpired(cmd=a[0], timeout=1)
    monkeypatch.setattr(store_update.subprocess, "run", no_git)

    store.update_plugin("ketchup")
    assert lookups and not any(k.get("include_saved_repos") for k in lookups)
    assert store.registry_fetches == []


# ── saved repositories ────────────────────────────────────────────────────────

class TestSavedRepositoryType:
    def test_a_checked_type_overrides_the_guess(self, tmp_path):
        saved = SavedRepositoriesManager(config_path=str(tmp_path / "saved.json"))
        assert saved.add(CUSTOM_REPO, repo_type="registry")
        assert saved.get_all()[0]["type"] == "registry"

    def test_without_one_the_url_guess_stands(self, tmp_path):
        saved = SavedRepositoriesManager(config_path=str(tmp_path / "saved.json"))
        saved.add(CUSTOM_REPO, repo_type="bogus")
        saved.add("https://github.com/x/ledmatrix-plugins")
        assert [r["type"] for r in saved.get_all()] == ["single", "registry"]

    def test_set_type_rolls_back_when_the_save_fails(self, tmp_path, monkeypatch):
        saved = SavedRepositoriesManager(config_path=str(tmp_path / "saved.json"))
        saved.add(CUSTOM_REPO)
        monkeypatch.setattr(saved, "_save_repositories", lambda: False)
        assert saved.set_type(CUSTOM_REPO, "registry") is False
        assert saved.get_all()[0]["type"] == "single"

    def test_set_type_of_an_unknown_repo(self, tmp_path):
        saved = SavedRepositoriesManager(config_path=str(tmp_path / "saved.json"))
        assert saved.set_type(CUSTOM_REPO, "registry") is False

    def test_saving_through_the_api_checks_for_a_plugins_json(self, api_v3_client, api_v3_module):
        api = api_v3_module.api_v3
        api.plugin_store_manager.fetch_registry_from_url.return_value = {"plugins": []}
        api.saved_repositories_manager.add.return_value = True
        api.saved_repositories_manager.get_all.return_value = []

        response = api_v3_client.post("/api/v3/plugins/saved-repositories",
                                       json={"repo_url": CUSTOM_REPO})

        assert response.status_code == 200, response.get_json()
        api.saved_repositories_manager.add.assert_called_once_with(
            CUSTOM_REPO, None, repo_type="registry")

    def test_saving_through_the_api_survives_an_unreachable_repo(self, api_v3_client, api_v3_module):
        api = api_v3_module.api_v3
        api.plugin_store_manager.fetch_registry_from_url.side_effect = OSError("offline")
        api.saved_repositories_manager.add.return_value = True
        api.saved_repositories_manager.get_all.return_value = []

        response = api_v3_client.post("/api/v3/plugins/saved-repositories",
                                       json={"repo_url": CUSTOM_REPO})

        assert response.status_code == 200
        api.saved_repositories_manager.add.assert_called_once_with(
            CUSTOM_REPO, None, repo_type=None)
