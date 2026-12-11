"""Plugin store: the plugin registry, GitHub metadata, search and manifest
validation.

Part of PluginStoreManager (store_manager.py), which mixes this class in;
methods reach shared state and helpers through ``self``.
"""

import json
import requests
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Optional, Any
from jsonschema import Draft7Validator, ValidationError
from src.plugin_system.plugin_dirs import PLUGIN_DIR_PREFIX
from src.plugin_system.repo_urls import (
    github_api_headers, github_owner_repo, normalize_repo_url,
)


# Registry entry fields the plugin monorepo's update_registry.py added after
# 3.7.0. All optional: an older plugins.json has none of them, and every
# reader here treats a missing or malformed one as "not stated".
#
# - ``ledmatrix_min_version``: the floor the plugin's manifest declares, so an
#   incompatible install or update is refused before the download
#   (`registry_incompatibility`). The post-download gate stays as the fallback.
# - ``aliases``: other ids the plugin goes by (the manifest id when it differs
#   from the registry id, e.g. ``ledmatrix-weather`` for ``weather``). With
#   ``plugin_path``'s name, the only proof the store accepts that a folder
#   under another name is this plugin (`alternate_ids`).
# - ``commit``: the monorepo commit that introduced ``latest_version``.
#   Informational only -- installs still come from the branch head.


def declared_aliases(entry: Dict[str, Any]) -> Optional[List[str]]:
    """The entry's ``aliases``, or None when it carries no such list."""
    aliases = entry.get('aliases')
    if not isinstance(aliases, list):
        return None
    own = entry.get('id')
    return [a for a in aliases if isinstance(a, str) and a and a != own]


def alternate_ids(entry: Dict[str, Any]) -> List[str]:
    """Ids other than the registry id that the registry *proves* an installed
    copy may carry: the entry's ``aliases``, then its ``plugin_path``
    directory name (all an older registry has).

    Never ``ledmatrix-<id>`` on its own say-so. Store operations delete and
    replace what these ids resolve to, and an unrelated plugin can live in a
    folder of that name (owner decision on #686). A guess is only a hint:
    see `prefix_hint`.
    """
    own = entry.get('id')
    ids: List[str] = list(declared_aliases(entry) or [])
    path = entry.get('plugin_path')
    if isinstance(path, str) and path.strip('/'):
        ids.append(path.rstrip('/').rsplit('/', 1)[-1])
    return [g for i, g in enumerate(ids) if g and g != own and g not in ids[:i]]


def prefix_hint(plugin_id: Any) -> Optional[str]:
    """``ledmatrix-<id>``: the legacy folder name worth *mentioning* when
    ``plugin_id`` is not found -- never one to act on without registry proof."""
    if isinstance(plugin_id, str) and plugin_id and not plugin_id.startswith(PLUGIN_DIR_PREFIX):
        return PLUGIN_DIR_PREFIX + plugin_id
    return None


class _RegistryMixin:
    """PluginStoreManager methods: see the module docstring."""

    def _load_github_token(self) -> Optional[str]:
        """
        Load GitHub API token from config_secrets.json if available.
        
        Returns:
            GitHub token or None if not configured
        """
        try:
            config_path = Path(__file__).parent.parent.parent / "config" / "config_secrets.json"
            if config_path.exists():
                with open(config_path, 'r', encoding='utf-8') as f:
                    config = json.load(f)
                    token = config.get('github', {}).get('api_token', '').strip()
                    # The config template's placeholder, not a credential.
                    if token and token != "YOUR_GITHUB_PERSONAL_ACCESS_TOKEN":  # nosec B105  # nosemgrep
                        return token
        except Exception as e:
            self.logger.debug(f"Could not load GitHub token: {e}")
        return None

    def _validate_github_token(self, token: str) -> tuple[bool, Optional[str]]:
        """
        Validate a GitHub token by making a lightweight API call.
        
        Args:
            token: GitHub personal access token to validate
            
        Returns:
            Tuple of (is_valid, error_message)
            - is_valid: True if token is valid, False otherwise
            - error_message: None if valid, error description if invalid
        """
        if not token:
            return (False, "No token provided")
        
        # Check cache first
        cache_key = token[:10]  # Use first 10 chars as cache key for privacy
        if cache_key in self._token_validation_cache:
            cached_valid, cached_time, cached_error = self._token_validation_cache[cache_key]
            if time.time() - cached_time < self._token_validation_cache_timeout:
                return (cached_valid, cached_error)
        
        # Validate token by making a lightweight API call to /user endpoint
        try:
            api_url = "https://api.github.com/user"
            response = requests.get(api_url, headers=github_api_headers(token), timeout=5)
            
            if response.status_code == 200:
                # Token is valid
                result = (True, None)
                self._token_validation_cache[cache_key] = (True, time.time(), None)
                return result
            elif response.status_code == 401:
                # Token is invalid or expired
                error_msg = "Token is invalid or expired"
                result = (False, error_msg)
                self._token_validation_cache[cache_key] = (False, time.time(), error_msg)
                return result
            elif response.status_code == 403:
                # Rate limit or forbidden (but token might be valid)
                # Check if it's a rate limit issue
                if 'rate limit' in response.text.lower():
                    # Rate limit: return error but don't cache (rate limits are temporary)
                    error_msg = "Rate limit exceeded"
                    result = (False, error_msg)
                    return result
                else:
                    # Token lacks permissions: cache the result (permissions don't change)
                    error_msg = "Token lacks required permissions"
                    result = (False, error_msg)
                    self._token_validation_cache[cache_key] = (False, time.time(), error_msg)
                    return result
            else:
                # Other error
                error_msg = f"GitHub API error: {response.status_code}"
                result = (False, error_msg)
                self._token_validation_cache[cache_key] = (False, time.time(), error_msg)
                return result
                
        except requests.exceptions.Timeout:
            error_msg = "GitHub API request timed out"
            result = (False, error_msg)
            # Don't cache timeout errors
            return result
        except requests.exceptions.RequestException as e:
            error_msg = f"Network error: {str(e)}"
            result = (False, error_msg)
            # Don't cache network errors
            return result
        except Exception as e:
            error_msg = f"Unexpected error: {str(e)}"
            result = (False, error_msg)
            # Don't cache unexpected errors
            return result

    @staticmethod
    def _iso_to_date(iso_timestamp: str) -> str:
        """Convert an ISO timestamp to YYYY-MM-DD string."""
        if not iso_timestamp:
            return ""

        try:
            dt = datetime.fromisoformat(iso_timestamp.replace('Z', '+00:00'))
            return dt.strftime('%Y-%m-%d')
        except Exception:
            return ""

    @staticmethod
    def _distinct_sequence(values: List[str]) -> List[str]:
        """Return list preserving order while removing duplicates and falsey entries."""
        return list(dict.fromkeys(v for v in values if v))

    def _validate_manifest_version_fields(self, manifest: Dict[str, Any]) -> List[str]:
        """
        Validate version-related fields in manifest for consistency.
        
        Checks:
        - compatible_versions is present and is an array
        - Standardized field names are used (min_ledmatrix_version, max_ledmatrix_version)
        - Deprecated fields are not used (ledmatrix_version)
        - versions array entries use ledmatrix_min_version instead of ledmatrix_min
        
        Args:
            manifest: Manifest dictionary to validate
            
        Returns:
            List of validation error/warning messages (empty if valid)
        """
        errors = []
        
        # Check compatible_versions is an array
        if 'compatible_versions' in manifest:
            if not isinstance(manifest['compatible_versions'], list):
                errors.append("compatible_versions must be an array")
            elif len(manifest['compatible_versions']) == 0:
                errors.append("compatible_versions array cannot be empty")
        
        # Warn about deprecated ledmatrix_version field
        if 'ledmatrix_version' in manifest:
            errors.append("ledmatrix_version is deprecated, use compatible_versions instead")
        
        # Check versions array entries use standardized field names
        if 'versions' in manifest and isinstance(manifest['versions'], list):
            for i, version_entry in enumerate(manifest['versions']):
                if not isinstance(version_entry, dict):
                    continue
                
                # Check for old ledmatrix_min field
                if 'ledmatrix_min' in version_entry and 'ledmatrix_min_version' not in version_entry:
                    errors.append(f"versions[{i}] uses deprecated 'ledmatrix_min', should use 'ledmatrix_min_version'")
        
        return errors

    def _validate_manifest_schema(self, manifest: Dict[str, Any], plugin_id: str) -> List[str]:
        """
        Validate manifest against JSON schema if available.
        
        Args:
            manifest: Manifest dictionary to validate
            plugin_id: Plugin ID for error messages
            
        Returns:
            List of validation error messages (empty if valid or schema unavailable)
        """
        try:
            # Load manifest schema
            schema_path = Path(__file__).parent.parent.parent / "schema" / "manifest_schema.json"
            if not schema_path.exists():
                return []  # Schema not available, skip validation
            
            with open(schema_path, 'r', encoding='utf-8') as f:
                schema = json.load(f)
            
            # Validate schema itself
            Draft7Validator.check_schema(schema)
            
            # Validate manifest against schema
            validator = Draft7Validator(schema)
            errors = []
            for error in validator.iter_errors(manifest):
                error_path = '.'.join(str(p) for p in error.path)
                errors.append(f"{error_path}: {error.message}")
            
            return errors
        except json.JSONDecodeError as e:
            self.logger.warning(f"Could not parse manifest schema: {e}")
            return []
        except ValidationError as e:
            self.logger.warning(f"Manifest schema is invalid: {e}")
            return []
        except Exception as e:
            self.logger.debug(f"Error validating manifest schema for {plugin_id}: {e}")
            return []

    _EMPTY_REPO_INFO: Dict[str, Any] = {
        'stars': 0,
        'forks': 0,
        'open_issues': 0,
        'updated_at_iso': '',
        'last_commit_iso': '',
        'last_commit_date': '',
        'language': '',
        'license': '',
        'default_branch': 'main',
    }

    def _get_github_repo_info(self, repo_url: str) -> Dict[str, Any]:
        """GitHub metadata for a repository (stars, default branch, last push).

        Returns zeroed defaults (``_EMPTY_REPO_INFO``) for a non-GitHub URL or
        when GitHub cannot be asked and nothing is cached.
        """
        try:
            owner_repo = github_owner_repo(repo_url)
            if owner_repo is None:
                return dict(self._EMPTY_REPO_INFO)
            owner, repo = owner_repo
            cache_key = f"{owner}/{repo}"

            if cache_key in self.github_cache:
                cached_time, cached_data = self.github_cache[cache_key]
                if time.time() - cached_time < self.cache_timeout:
                    return cached_data

            api_url = f"https://api.github.com/repos/{owner}/{repo}"
            try:
                response = requests.get(
                    api_url, headers=github_api_headers(self.github_token), timeout=10)
            except requests.RequestException as req_err:
                # Network error: prefer a stale cache hit over an empty
                # default so the UI keeps working on a flaky Pi WiFi link.
                # Bump the cached entry's timestamp into a short backoff
                # window so subsequent requests serve the stale payload
                # cheaply instead of re-hitting the network on every request.
                if cache_key in self.github_cache:
                    _, stale = self.github_cache[cache_key]
                    self._record_cache_backoff(self.github_cache, cache_key, self.cache_timeout, stale)
                    self.logger.warning(
                        "GitHub repo info fetch failed for %s (%s); serving stale cache.",
                        cache_key, req_err,
                    )
                    return stale
                raise

            if response.status_code == 200:
                data = response.json()
                pushed_at = data.get('pushed_at', '') or data.get('updated_at', '')
                repo_info = {
                    'stars': data.get('stargazers_count', 0),
                    'forks': data.get('forks_count', 0),
                    'open_issues': data.get('open_issues_count', 0),
                    'updated_at_iso': data.get('updated_at', ''),
                    'last_commit_iso': pushed_at,
                    'last_commit_date': self._iso_to_date(pushed_at),
                    'language': data.get('language', ''),
                    'license': data.get('license', {}).get('name', '') if data.get('license') else '',
                    'default_branch': data.get('default_branch', 'main')
                }
                self.github_cache[cache_key] = (time.time(), repo_info)
                return repo_info

            if response.status_code == 403:
                # Rate limit or authentication issue. A stale star count is
                # better than a reset to zero, and the backoff bump stops the
                # store hammering the API while rate-limited.
                if cache_key in self.github_cache:
                    _, stale = self.github_cache[cache_key]
                    self._record_cache_backoff(self.github_cache, cache_key, self.cache_timeout, stale)
                    self.logger.warning(
                        "GitHub API 403 for %s; serving stale cache.", cache_key,
                    )
                    return stale
                if not self.github_token:
                    self.logger.warning(
                        "GitHub API rate limit likely exceeded (403). "
                        "Add a GitHub personal access token to config/config_secrets.json "
                        "under 'github.api_token' to increase rate limits from 60 to 5000/hour."
                    )
                else:
                    self.logger.warning(
                        f"GitHub API request failed: 403 for {api_url}. "
                        f"Your token may have insufficient permissions or rate limit exceeded."
                    )
            else:
                self.logger.warning(f"GitHub API request failed: {response.status_code} for {api_url}")
                if cache_key in self.github_cache:
                    _, stale = self.github_cache[cache_key]
                    self._record_cache_backoff(self.github_cache, cache_key, self.cache_timeout, stale)
                    return stale

            return dict(self._EMPTY_REPO_INFO)

        except requests.exceptions.RequestException as e:
            # Offline, DNS or a timeout reaching GitHub: the listing still
            # works without the extra repo info, so this is not an error.
            self.logger.warning("GitHub repo info unavailable for %s: %s", repo_url, e)
            return dict(self._EMPTY_REPO_INFO)
        except Exception as e:
            self.logger.error(f"Error fetching GitHub repo info for {repo_url}: {e}")
            return dict(self._EMPTY_REPO_INFO)

    def _http_get_with_retries(self, url: str, *, timeout: int = 10, stream: bool = False, headers: Dict[str, str] = None, max_retries: int = 3, backoff_sec: float = 0.75):
        """
        HTTP GET with simple retry strategy and exponential backoff.

        Returns a requests.Response or raises the last exception.
        """
        last_exc = None
        for attempt in range(1, max_retries + 1):
            try:
                resp = requests.get(url, timeout=timeout, stream=stream, headers=headers)
                return resp
            except requests.RequestException as e:
                last_exc = e
                self.logger.warning(f"HTTP GET failed (attempt {attempt}/{max_retries}) for {url}: {e}")
                if attempt < max_retries:
                    time.sleep(backoff_sec * attempt)
        # Exhausted retries
        raise last_exc

    def fetch_registry_from_url(self, repo_url: str) -> Optional[Dict]:
        """
        Fetch a registry-style plugins.json from a custom GitHub repository URL.
        
        This allows users to point to a registry-style monorepo (like the official
        ledmatrix-plugins repo) and browse/install plugins from it.
        
        Args:
            repo_url: GitHub repository URL (e.g., https://github.com/user/ledmatrix-plugins)
            
        Returns:
            Registry dict with plugins list, or None if not found/invalid
        """
        try:
            repo_url = normalize_repo_url(repo_url)

            # plugins.json or registry.json at the root of main, then master.
            registry_urls = []
            owner_repo = github_owner_repo(repo_url)
            if owner_repo is not None:
                owner, repo = owner_repo
                for branch in ['main', 'master']:
                    registry_urls.append(f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/plugins.json")
                    registry_urls.append(f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/registry.json")

            for url in registry_urls:
                try:
                    response = self._http_get_with_retries(url, timeout=10)
                    if response.status_code == 200:
                        registry = response.json()
                        # Validate it looks like a registry
                        if isinstance(registry, dict) and 'plugins' in registry:
                            self.logger.info(f"Successfully fetched registry from {url}")
                            return registry
                except Exception as e:
                    self.logger.debug(f"Failed to fetch from {url}: {e}")
                    continue
            
            self.logger.warning(f"No valid registry found at {repo_url}")
            return None

        except Exception as e:
            self.logger.error(f"Error fetching registry from URL: {e}", exc_info=True)
            return None

    def _fetch_saved_registry(self, repo_url: str, force_refresh: bool = False) -> Optional[Dict]:
        """`fetch_registry_from_url` for a saved repository, cached.

        The store listing walks every saved repository on each request, and a
        single-plugin repo has no plugins.json to find -- four failed GETs
        each time without the cache. A miss is cached like a hit, for the
        official registry's lifetime, so a repo that gains a plugins.json is
        picked up within that window (or at once with ``force_refresh``).
        """
        cache = self.__dict__.setdefault('_saved_registry_cache', {})
        timeout = getattr(self, 'registry_cache_timeout', 900)
        cached = cache.get(repo_url)
        if cached is not None and not force_refresh and time.time() - cached[0] < timeout:
            return cached[1]
        registry = self.fetch_registry_from_url(repo_url)
        cache[repo_url] = (time.time(), registry)
        return registry

    @staticmethod
    def _registry_entries(registry: Any) -> List[Dict]:
        """A fetched registry's plugin entries, the well-formed ones only.

        A saved registry is third-party JSON: ``plugins`` may not be a list,
        and an entry may be null or a string. Dropped here, so one malformed
        registry or entry can't raise out of the store listing and hide every
        other repository's plugins.
        """
        plugins = registry.get('plugins') if isinstance(registry, dict) else None
        if not isinstance(plugins, list):
            return []
        return [p for p in plugins if isinstance(p, dict)]

    def _saved_registries(self, saved_repositories_manager=None,
                          force_refresh: bool = False) -> List[tuple]:
        """``(repo_info, registry)`` for each saved repository with a plugins.json.

        Every saved repository is checked, whatever its stored ``type``: the
        type is guessed from the URL when the repo is saved, and the guess
        misses registries whose name lacks "ledmatrix-plugins" (e.g.
        ``someone/someone-ledmatrixplugins``). A repo found to be a registry
        has its stored type corrected so the saved list says so too.
        """
        manager = saved_repositories_manager or self.saved_repositories_manager
        if manager is None:
            return []
        found = []
        for repo_info in manager.get_all():
            repo_url = repo_info.get('url')
            if not repo_url:
                continue
            try:
                registry = self._fetch_saved_registry(repo_url, force_refresh=force_refresh)
            except Exception as e:  # noqa: BLE001 - one bad repo must not hide the rest
                self.logger.warning(f"Failed to fetch plugins from saved repository {repo_url}: {e}")
                continue
            if not registry:
                continue
            if repo_info.get('type') != 'registry' and hasattr(manager, 'set_type'):
                manager.set_type(repo_url, 'registry')
            found.append((repo_info, registry))
        return found

    def _find_in_saved_registries(self, plugin_id: str,
                                  force_refresh: bool = False) -> Optional[Dict]:
        """The saved registries' entry for ``plugin_id``, marked with its source.

        First match wins, in saved order. The entry is a copy carrying
        ``_source`` / ``_repository_url`` / ``_repository_name`` (as the
        store listing marks custom entries), and the registry's own URL as
        ``repo`` when the entry leaves it out.
        """
        for repo_info, registry in self._saved_registries(force_refresh=force_refresh):
            entry = self._match_registry_entry(self._registry_entries(registry), plugin_id)
            if entry is None or not self.is_plugin_entry(entry):
                continue
            entry = dict(entry)
            repo_url = repo_info.get('url')
            if not entry.get('repo'):
                entry['repo'] = repo_url
            entry['_source'] = 'custom_repository'
            entry['_repository_url'] = repo_url
            entry['_repository_name'] = repo_info.get('name', repo_url)
            self.logger.info(f"Found {plugin_id} in saved repository {repo_url}")
            return entry
        return None

    def fetch_registry(self, force_refresh: bool = False, raise_on_failure: bool = False) -> Dict:
        """
        Fetch the plugin registry from GitHub.

        Args:
            force_refresh: Force refresh even if cached
            raise_on_failure: If True, re-raise network / JSON errors instead
                of silently falling back to stale cache / empty dict. UI
                callers prefer the stale-fallback default so the plugin
                list keeps working on flaky WiFi; the state reconciler
                needs the explicit failure signal so it can distinguish
                "plugin genuinely not in registry" from "I couldn't reach
                the registry at all" and not mark everything unrecoverable.

        Returns:
            Registry data with list of available plugins

        Raises:
            requests.RequestException / json.JSONDecodeError when
            ``raise_on_failure`` is True and the fetch fails.
        """
        # Check if cache is still valid (within timeout)
        current_time = time.time()
        if (self.registry_cache and self.registry_cache_time and
            not force_refresh and
            (current_time - self.registry_cache_time) < self.registry_cache_timeout):
            return self.registry_cache

        with self._registry_fetch_lock:
            # Re-check inside the lock — a concurrent caller that was waiting
            # may have already populated the cache while we blocked.
            current_time = time.time()
            if (self.registry_cache and self.registry_cache_time and
                    not force_refresh and
                    (current_time - self.registry_cache_time) < self.registry_cache_timeout):
                return self.registry_cache

            try:
                self.logger.info(f"Fetching plugin registry from {self.REGISTRY_URL}")
                response = self._http_get_with_retries(self.REGISTRY_URL, timeout=10)
                response.raise_for_status()
                self.registry_cache = response.json()
                self.registry_cache_time = current_time
                self.logger.info(f"Fetched registry with {len(self.registry_cache.get('plugins', []))} plugins")
                return self.registry_cache
            except requests.RequestException as e:
                self.logger.error(f"Error fetching registry: {e}")
                if raise_on_failure:
                    raise
                # Prefer stale cache over an empty list so the plugin list UI
                # keeps working on a flaky connection (e.g. Pi on WiFi). Bump
                # registry_cache_time into a short backoff window so the next
                # request serves the stale payload cheaply instead of
                # re-hitting the network on every request (matches the
                # pattern used by github_cache / commit_info_cache).
                if self.registry_cache:
                    self.logger.warning("Falling back to stale registry cache")
                    self.registry_cache_time = (
                        time.time() + self._failure_backoff_seconds - self.registry_cache_timeout
                    )
                    return self.registry_cache
                return {"plugins": []}
            except json.JSONDecodeError as e:
                self.logger.error(f"Error parsing registry JSON: {e}")
                if raise_on_failure:
                    raise
                if self.registry_cache:
                    self.registry_cache_time = (
                        time.time() + self._failure_backoff_seconds - self.registry_cache_timeout
                    )
                    return self.registry_cache
                return {"plugins": []}

    def search_plugins(self, query: str = "", category: str = "", tags: List[str] = None, fetch_commit_info: bool = True, include_saved_repos: bool = True, saved_repositories_manager = None) -> List[Dict]:
        """
        Search for plugins in the registry with enhanced metadata.

        GitHub supplies live metadata such as stars and last commit
        timestamps; the registry supplies descriptive information (name,
        description, repo URL, etc.).

        Args:
            query: Search query string (searches name, description, id, author)
            category: Filter by category (e.g., 'sports', 'weather', 'time')
            tags: Filter by tags (matches any tag in list)
            fetch_commit_info: If True (default), fetch commit metadata from GitHub.
            include_saved_repos: If True (default), also search the
                registry-style repositories the user saved.
            saved_repositories_manager: The SavedRepositoriesManager holding
                those repositories; without it only the official registry is
                searched.

        Returns:
            List of matching plugin metadata enriched with GitHub information
        """
        if tags is None:
            tags = []

        # Fetch from official registry
        registry = self.fetch_registry()
        plugins = registry.get('plugins', []) or []
        
        # Also fetch from saved repositories if enabled
        if include_saved_repos and saved_repositories_manager:
            # Copied, not extended in place: plugins is the cached official
            # registry's own list, and the cached custom registries' entries
            # would otherwise be marked (and appended) on every search.
            plugins = list(plugins)
            for repo_info, custom_registry in self._saved_registries(saved_repositories_manager):
                repo_url = repo_info.get('url')
                for plugin in self._registry_entries(custom_registry):
                    # Mark these as from custom repository
                    plugin = dict(plugin)
                    plugin['_source'] = 'custom_repository'
                    plugin['_repository_url'] = repo_url
                    plugin['_repository_name'] = repo_info.get('name', repo_url)
                    plugins.append(plugin)

        # First pass: apply cheap filters (category/tags/query) so we only
        # fetch GitHub metadata for plugins that will actually be returned.
        filtered: List[Dict] = []
        for plugin in plugins:
            if category and plugin.get('category') != category:
                continue
            if tags and not any(tag in plugin.get('tags', []) for tag in tags):
                continue
            if query:
                query_lower = query.lower()
                searchable_text = ' '.join([
                    plugin.get('name', ''),
                    plugin.get('description', ''),
                    plugin.get('id', ''),
                    plugin.get('author', ''),
                ]).lower()
                if query_lower not in searchable_text:
                    continue
            filtered.append(plugin)

        def _enrich(plugin: Dict) -> Dict:
            """Enrich a single plugin with GitHub metadata.

            Called concurrently from a ThreadPoolExecutor. Both HTTP helpers
            (``_get_github_repo_info`` / ``_get_latest_commit_info``) are
            thread-safe -- they use ``requests`` and write their own cache
            keys on Python dicts, which is atomic under the GIL for
            single-key assignments.
            """
            enhanced_plugin = plugin.copy()
            repo_url = plugin.get('repo', '')
            if not repo_url:
                return enhanced_plugin

            github_info = self._get_github_repo_info(repo_url)
            enhanced_plugin['stars'] = github_info.get('stars', plugin.get('stars', 0))
            enhanced_plugin['default_branch'] = github_info.get('default_branch', plugin.get('branch', 'main'))
            enhanced_plugin['last_updated_iso'] = github_info.get('last_commit_iso')
            enhanced_plugin['last_updated'] = github_info.get('last_commit_date')

            if fetch_commit_info:
                branch = plugin.get('branch') or github_info.get('default_branch', 'main')

                commit_info = self._get_latest_commit_info(repo_url, branch)
                if commit_info:
                    enhanced_plugin['last_commit'] = commit_info.get('short_sha')
                    enhanced_plugin['last_commit_sha'] = commit_info.get('sha')
                    enhanced_plugin['last_updated'] = commit_info.get('date') or enhanced_plugin.get('last_updated')
                    enhanced_plugin['last_updated_iso'] = commit_info.get('date_iso') or enhanced_plugin.get('last_updated_iso')
                    enhanced_plugin['last_commit_message'] = commit_info.get('message')
                    enhanced_plugin['last_commit_author'] = commit_info.get('author')
                    enhanced_plugin['branch'] = commit_info.get('branch', branch)
                    enhanced_plugin['last_commit_branch'] = commit_info.get('branch')

                # Intentionally NO per-plugin manifest.json fetch here.
                # The registry's plugins.json already carries ``description``
                # (it is generated from each plugin's manifest by
                # ``update_registry.py``), and ``last_updated`` is filled in
                # from the commit info above. Fetching manifest.json per
                # plugin costs one extra HTTPS round trip per result; on a Pi4
                # with a flaky WiFi link the tail retries of that one call
                # (_http_get_with_retries does 3 attempts with exponential
                # backoff) dominate wall time even with the thread pool.

            return enhanced_plugin

        # Fan out the per-plugin GitHub enrichment. Serially, a Pi4 with ~15
        # plugins and a cold cache makes 30+ HTTP requests in strict sequence
        # (the "connecting to display" hang users reported). With a thread
        # pool, latency is dominated by the slowest request rather than
        # their sum. Workers capped at 10 to stay well under the
        # unauthenticated GitHub rate limit burst and avoid overwhelming a
        # Pi's WiFi link.
        if not filtered:
            return []

        # Not worth the pool overhead for tiny workloads. Parenthesized to
        # make Python's default ``and`` > ``or`` precedence explicit: a
        # single plugin, OR a small batch where we don't need commit info.
        if (len(filtered) == 1) or ((not fetch_commit_info) and (len(filtered) < 4)):
            return [_enrich(p) for p in filtered]

        max_workers = min(10, len(filtered))
        with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix='plugin-search') as executor:
            # executor.map preserves input order, which the UI relies on.
            return list(executor.map(_enrich, filtered))

    def _fetch_manifest_from_github(self, repo_url: str, branch: str = "master", manifest_path: str = "manifest.json", force_refresh: bool = False) -> Optional[Dict]:
        """
        Fetch manifest.json directly from a GitHub repository.

        Args:
            repo_url: GitHub repository URL
            branch: Branch name (default: master)
            manifest_path: Path to manifest within the repo (default: manifest.json).
                          For monorepo plugins this will be e.g. "plugins/football-scoreboard/manifest.json".
            force_refresh: If True, bypass the cache.

        Returns:
            Manifest data or None if not found
        """
        try:
            owner_repo = github_owner_repo(repo_url)
            if owner_repo is None:
                return None
            owner, repo = owner_repo

            cache_key = f"{owner}/{repo}:{branch}:{manifest_path}"
            if not force_refresh and cache_key in self.manifest_cache:
                cached_time, cached_data = self.manifest_cache[cache_key]
                if time.time() - cached_time < self.manifest_cache_timeout:
                    return cached_data

            raw_url = f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{manifest_path}"
            response = self._http_get_with_retries(raw_url, timeout=10)
            if response.status_code == 200:
                result = response.json()
                self.manifest_cache[cache_key] = (time.time(), result)
                return result
            if response.status_code == 404 and branch != "main":
                raw_url = f"https://raw.githubusercontent.com/{owner}/{repo}/main/{manifest_path}"
                response = self._http_get_with_retries(raw_url, timeout=10)
                if response.status_code == 200:
                    result = response.json()
                    self.manifest_cache[cache_key] = (time.time(), result)
                    return result

            # Cache the miss too, so a plugin without a manifest at this path
            # is not re-fetched on every browse.
            self.manifest_cache[cache_key] = (time.time(), None)
        except Exception as e:
            self.logger.debug(f"Could not fetch manifest from GitHub for {repo_url}: {e}")

        return None

    def _get_latest_commit_info(self, repo_url: str, branch: str = "main", force_refresh: bool = False) -> Optional[Dict[str, Any]]:
        """Return metadata about the latest commit on the given branch."""
        try:
            owner_repo = github_owner_repo(repo_url)
            if owner_repo is None:
                return None
            owner, repo = owner_repo

            cache_key = f"{owner}/{repo}:{branch}"
            if not force_refresh and cache_key in self.commit_info_cache:
                cached_time, cached_data = self.commit_info_cache[cache_key]
                if time.time() - cached_time < self.commit_cache_timeout:
                    return cached_data

            branches_to_try = self._distinct_sequence([branch, 'main', 'master'])
            headers = github_api_headers(self.github_token)

            last_error = None
            for branch_name in branches_to_try:
                api_url = f"https://api.github.com/repos/{owner}/{repo}/commits/{branch_name}"
                try:
                    response = requests.get(api_url, headers=headers, timeout=10)
                except requests.RequestException as req_err:
                    # Network failure: fall back to a stale cache hit if
                    # available so the plugin store UI keeps populating
                    # commit info on a flaky WiFi link. Bump the cached
                    # timestamp into the backoff window so we don't
                    # re-retry on every request.
                    if cache_key in self.commit_info_cache:
                        _, stale = self.commit_info_cache[cache_key]
                        if stale is not None:
                            self._record_cache_backoff(
                                self.commit_info_cache, cache_key,
                                self.commit_cache_timeout, stale,
                            )
                            self.logger.warning(
                                "GitHub commit fetch failed for %s (%s); serving stale cache.",
                                cache_key, req_err,
                            )
                            return stale
                    last_error = str(req_err)
                    continue
                if response.status_code == 200:
                    commit_data = response.json()
                    commit_sha_full = commit_data.get('sha', '')
                    commit_sha_short = commit_sha_full[:7] if commit_sha_full else ''
                    commit_meta = commit_data.get('commit', {})
                    commit_author = commit_meta.get('author', {})
                    commit_date_iso = commit_author.get('date', '')

                    result = {
                        'branch': branch_name,
                        'sha': commit_sha_full,
                        'short_sha': commit_sha_short,
                        'date_iso': commit_date_iso,
                        'date': self._iso_to_date(commit_date_iso),
                        'author': commit_author.get('name', ''),
                        'message': commit_meta.get('message', ''),
                    }
                    self.commit_info_cache[cache_key] = (time.time(), result)
                    return result

                if response.status_code == 403 and not self.github_token:
                    self.logger.debug("GitHub commit API rate limited (403). Consider adding a token.")
                    last_error = response.text
                else:
                    last_error = response.text

            if last_error:
                self.logger.debug(f"Unable to fetch commit info for {repo_url}: {last_error}")

            # All branches returned a non-200 response (e.g. 404 on every
            # candidate, or a transient 5xx). If we already had a good
            # cached value, prefer serving that — overwriting it with
            # None here would wipe out commit info the UI just showed
            # on the previous request. Bump the timestamp into the
            # backoff window so subsequent lookups hit the cache.
            if cache_key in self.commit_info_cache:
                _, prior = self.commit_info_cache[cache_key]
                if prior is not None:
                    self._record_cache_backoff(
                        self.commit_info_cache, cache_key,
                        self.commit_cache_timeout, prior,
                    )
                    return prior

            # No prior good value — cache the negative result so we don't
            # hammer a plugin that genuinely has no reachable commits.
            self.commit_info_cache[cache_key] = (time.time(), None)

        except Exception as e:
            self.logger.debug(f"Error fetching latest commit metadata for {repo_url}: {e}")

        return None

    def get_plugin_info(self, plugin_id: str, fetch_latest_from_github: bool = True,
                        force_refresh: bool = False,
                        include_saved_repos: bool = False) -> Optional[Dict]:
        """
        Get detailed information about a plugin from the registry.

        GitHub provides authoritative metadata such as stars and the latest
        commit. The registry supplies descriptive information (name, id, repo URL).

        Args:
            plugin_id: Plugin identifier
            fetch_latest_from_github: If True (default), augment with GitHub commit metadata.
            force_refresh: If True, bypass caches for commit/manifest data.
            include_saved_repos: If True, a plugin the official registry does
                not list is looked up in the user's saved registries
                (``saved_repositories_manager``). Off by default: only install
                and the non-git update path ask for it.

        Returns:
            Plugin metadata or None if not found
        """
        registry = self.fetch_registry()
        plugins = registry.get('plugins', []) or []
        plugin_info = self._match_registry_entry(plugins, plugin_id)

        if not plugin_info and include_saved_repos:
            plugin_info = self._find_in_saved_registries(plugin_id, force_refresh=force_refresh)

        if not plugin_info:
            return None

        if fetch_latest_from_github:
            repo_url = plugin_info.get('repo')
            if repo_url:
                plugin_info = plugin_info.copy()

                github_info = self._get_github_repo_info(repo_url)
                branch = plugin_info.get('branch') or github_info.get('default_branch', 'main')

                plugin_info['default_branch'] = github_info.get('default_branch', branch)
                plugin_info['stars'] = github_info.get('stars', plugin_info.get('stars', 0))
                plugin_info['last_updated'] = github_info.get('last_commit_date', plugin_info.get('last_updated'))
                plugin_info['last_updated_iso'] = github_info.get('last_commit_iso', plugin_info.get('last_updated_iso'))

                commit_info = self._get_latest_commit_info(repo_url, branch, force_refresh=force_refresh)
                if commit_info:
                    plugin_info['last_commit'] = commit_info.get('short_sha')
                    plugin_info['last_commit_sha'] = commit_info.get('sha')
                    plugin_info['last_commit_message'] = commit_info.get('message')
                    plugin_info['last_commit_author'] = commit_info.get('author')
                    plugin_info['last_updated'] = commit_info.get('date') or plugin_info.get('last_updated')
                    plugin_info['last_updated_iso'] = commit_info.get('date_iso') or plugin_info.get('last_updated_iso')
                    plugin_info['branch'] = commit_info.get('branch', branch)
                    plugin_info['last_commit_branch'] = commit_info.get('branch')

                plugin_subpath = plugin_info.get('plugin_path', '')
                manifest_rel = f"{plugin_subpath}/manifest.json" if plugin_subpath else "manifest.json"
                github_manifest = self._fetch_manifest_from_github(repo_url, branch, manifest_rel, force_refresh=force_refresh)
                if github_manifest:
                    if 'last_updated' in github_manifest and not plugin_info.get('last_updated'):
                        plugin_info['last_updated'] = github_manifest['last_updated']
                    if 'description' in github_manifest:
                        plugin_info['description'] = github_manifest['description']

        return plugin_info

    @staticmethod
    def _match_registry_entry(plugins: List[Dict], plugin_id: str) -> Optional[Dict]:
        """Find a registry entry by its id, or by the directory it installs to.

        Four shipped plugins have a registry ``id`` that differs from the ``id``
        in their own manifest: ``weather`` installs to ``plugins/ledmatrix-weather``,
        and likewise stocks, music and leaderboard. Installation already prefers
        the manifest id for the directory name, so on disk, in ``config.json``
        and in a backup manifest those plugins are called ``ledmatrix-weather``.

        Only the registry calls them ``weather``, and nothing resolved that in
        reverse: restoring a backup asked the store for ``ledmatrix-weather``
        and got "Plugin not found in registry", silently dropping four enabled
        plugins from a restored device.

        Matching ``plugin_path`` fixes it without renaming any published id,
        which would orphan ``plugin_state.json`` entries keyed on the old ones.
        Exact id always wins, so an entry whose *path* happens to collide with
        another entry's id cannot shadow it. An entry's ``aliases`` (registries
        from after 3.7.0) come next, then ``plugin_path``, which is what an
        older registry has to go on.
        """
        if not plugin_id:
            return None
        exact = next((p for p in plugins if p.get('id') == plugin_id), None)
        if exact is not None:
            return exact
        for entry in plugins:
            if plugin_id in (declared_aliases(entry) or ()):
                return entry
        for entry in plugins:
            path = (entry.get('plugin_path') or '').rstrip('/')
            if path and path.rsplit('/', 1)[-1] == plugin_id:
                return entry
        return None

    def registry_incompatibility(self, plugin_id: str,
                                 entry: Optional[Dict[str, Any]] = None) -> Optional[str]:
        """Why the registry says this core cannot run the plugin's latest
        release, or None when it says nothing against it.

        Reads the entry's ``ledmatrix_min_version`` and asks
        ``compatibility.check`` -- the same function, and so the same wording
        and the same leniency (an untrustworthy or unparseable core version
        allows), as the gate that runs on the downloaded manifest. That gate
        stays: it also sees ``compatible_versions``, and an older registry
        without the field says nothing here.

        ``entry`` defaults to the registry entry for ``plugin_id``. Any
        failure to read the registry answers None: the pre-check exists to
        refuse early on evidence, never to block on a guess.
        """
        if entry is None:
            try:
                entry = self.get_registry_info(plugin_id)
            except Exception as e:  # noqa: BLE001 - never block an install on this
                self.logger.debug("Registry lookup for %s failed: %s", plugin_id, e)
                return None
        if not isinstance(entry, dict):
            return None
        floor = entry.get('ledmatrix_min_version')
        if not isinstance(floor, str) or not floor.strip():
            return None
        from src.plugin_system import compatibility
        compatible, reason = compatibility.check(
            {'id': entry.get('id') or plugin_id, 'name': entry.get('name'),
             'min_ledmatrix_version': floor.strip()},
            compatibility.current_core_version())
        return None if compatible else reason

    def _refuse_if_registry_incompatible(self, plugin_id: str, entry: Optional[Dict[str, Any]],
                                         action: str, record_as: Optional[str] = None) -> bool:
        """Log and record a registry-based refusal; True when refused.

        ``record_as`` is the id the caller will ask `pop_refusal` about (the
        id it was handed, which may be an alias of ``plugin_id``).
        """
        reason = self.registry_incompatibility(plugin_id, entry)
        if reason is None:
            return False
        self.logger.error("Refusing to %s %s before downloading it: %s",
                          action, plugin_id, reason)
        self._note_refusal(record_as or plugin_id, reason)
        return True

    def _note_refusal(self, plugin_id: str, reason: str) -> None:
        """Remember why an install or update of ``plugin_id`` was refused, so
        the web route can say so instead of "check logs for details"."""
        refusals = self.__dict__.setdefault('_refusals', {})
        refusals[plugin_id] = reason

    def pop_refusal(self, *plugin_ids: str) -> Optional[str]:
        """The compatibility refusal recorded for any of ``plugin_ids`` since
        the last call, clearing them all; None when there was none."""
        refusals = self.__dict__.get('_refusals') or {}
        found = None
        for plugin_id in plugin_ids:
            reason = refusals.pop(plugin_id, None)
            if found is None and reason:
                found = reason
        return found

    def _installed_id_candidates(self, plugin_id: str) -> List[str]:
        """``plugin_id`` and the other ids the registry proves its installed
        copy may carry.

        From the registry already in memory -- no fetch, because uninstall
        and the update lookup must work offline. With an entry: its id and
        `alternate_ids` (``aliases``, ``plugin_path`` name). Without one (no
        registry loaded yet, or a plugin that isn't in it): the id alone.
        A folder whose manifest declares one of these ids is found by the
        resolver's manifest pass whatever it is called.
        """
        ids: List[str] = [plugin_id]
        cache = getattr(self, 'registry_cache', None)
        plugins = cache.get('plugins') if isinstance(cache, dict) else None
        entry = None
        if isinstance(plugins, list) and isinstance(plugin_id, str):
            entry = self._match_registry_entry(
                [p for p in plugins if isinstance(p, dict)], plugin_id)
        manager = self.saved_repositories_manager
        if entry is None and isinstance(plugin_id, str) and manager is not None:
            # A saved registry's entry proves its aliases just as an official
            # one does -- from those already fetched only, still no network.
            # Walked in the saved list's order, and only the repositories
            # still on it: a removed one's cache entry proves nothing.
            cache = self.__dict__.get('_saved_registry_cache', {})
            for repo_info in manager.get_all():
                cached = cache.get(repo_info.get('url'))
                if cached is None:
                    continue
                entry = self._match_registry_entry(self._registry_entries(cached[1]), plugin_id)
                if entry is not None:
                    break
        if entry is not None:
            ids.append(entry.get('id'))
            ids.extend(alternate_ids(entry))
        unique: List[str] = []
        for candidate in ids:
            if isinstance(candidate, str) and candidate and candidate not in unique:
                unique.append(candidate)
        return unique

    def get_registry_info(self, plugin_id: str) -> Optional[Dict]:
        """
        Get plugin information from the registry (plugins.json).

        Makes no GitHub API calls, but it does go through `fetch_registry`:
        when the in-memory copy is missing or older than
        ``registry_cache_timeout`` it downloads plugins.json, and with no
        network that waits out the timeout and retries. A caller that must
        not block on the network (the installed-plugins list) uses
        `get_cached_registry_info` instead.

        Args:
            plugin_id: Plugin identifier

        Returns:
            Plugin metadata from registry or None if not found
        """
        registry = self.fetch_registry()
        plugins = registry.get('plugins', []) or []
        return self._match_registry_entry(plugins, plugin_id)

    def get_cached_registry_info(self, plugin_id: str) -> Optional[Dict]:
        """The registry entry for ``plugin_id`` from the copy already in
        memory, however old; never touches the network.

        None when no registry has been loaded yet, or the plugin isn't in it.
        When the copy is missing or past ``registry_cache_timeout`` this
        starts `refresh_registry_in_background`, so a later call has it.
        """
        cache = getattr(self, 'registry_cache', None)
        cache_time = getattr(self, 'registry_cache_time', None)
        if (not cache or not cache_time
                or (time.time() - cache_time) >= self.registry_cache_timeout):
            self.refresh_registry_in_background()
        plugins = cache.get('plugins') if isinstance(cache, dict) else None
        if not isinstance(plugins, list):
            return None
        return self._match_registry_entry(
            [p for p in plugins if isinstance(p, dict)], plugin_id)

    def refresh_registry_in_background(self) -> bool:
        """Fetch the registry on a daemon thread; True when one was started.

        At most one runs at a time. After a fetch that left no registry in
        memory (offline), no new one starts for ``_failure_backoff_seconds``,
        so an offline Pi doesn't retry on every page load.
        """
        with self._registry_refresh_lock:
            running = self._registry_refresh_thread
            if running is not None and running.is_alive():
                return False
            if time.time() < self._registry_refresh_retry_after:
                return False
            thread = threading.Thread(
                target=self._background_registry_refresh,
                name='registry-refresh', daemon=True)
            self._registry_refresh_thread = thread
            thread.start()
            return True

    def _background_registry_refresh(self) -> None:
        try:
            self.fetch_registry()
        except Exception as e:  # noqa: BLE001 - a background warm-up must not crash
            self.logger.warning("Background registry refresh failed: %s", e)
        if not getattr(self, 'registry_cache', None):
            with self._registry_refresh_lock:
                self._registry_refresh_retry_after = (
                    time.time() + self._failure_backoff_seconds)
