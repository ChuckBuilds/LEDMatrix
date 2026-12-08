"""
Saved Repositories Manager for LEDMatrix

Manages saved GitHub repository URLs for easy plugin discovery and installation.
"""

import json
import os
from pathlib import Path
from typing import List, Dict, Optional, cast

from src.logging_config import get_logger
from src.plugin_system.repo_urls import normalize_repo_url


class SavedRepositoriesManager:
    """Manages saved GitHub repository URLs."""
    
    def __init__(self, config_path: str = "config/saved_repositories.json"):
        """
        Initialize the saved repositories manager.
        
        Args:
            config_path: Path to JSON file storing saved repositories
        """
        self.config_path = Path(config_path)
        self.logger = get_logger(__name__)
        self.repositories = self._load_repositories()
    
    def _load_repositories(self) -> List[Dict[str, str]]:
        """Load saved repositories from file."""
        try:
            if self.config_path.exists():
                with open(self.config_path, 'r') as f:
                    data = json.load(f)
                    # Ensure it's a list
                    if isinstance(data, list):
                        return data
                    elif isinstance(data, dict) and 'repositories' in data:
                        return cast(List[Dict[str, str]], data['repositories'])
                    else:
                        return []
            return []
        except Exception as e:
            self.logger.error(f"Error loading saved repositories: {e}")
            return []
    
    def _save_repositories(self) -> bool:
        """Save repositories to file atomically.

        Writes to a temp file in the same directory and os.replace()s it
        over the target, so a failed write can never truncate or
        half-overwrite an existing saved_repositories.json.
        """
        tmp_path = self.config_path.with_suffix(self.config_path.suffix + '.tmp')
        try:
            # Ensure directory exists
            self.config_path.parent.mkdir(parents=True, exist_ok=True)

            with open(tmp_path, 'w') as f:
                json.dump(self.repositories, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, self.config_path)

            self.logger.info(f"Saved {len(self.repositories)} repositories to {self.config_path}")
            return True
        except Exception as e:
            self.logger.error(f"Error saving repositories: {e}")
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
            return False
    
    def get_all(self) -> List[Dict[str, str]]:
        """Get all saved repositories."""
        return self.repositories.copy()
    
    def add(self, repo_url: str, name: Optional[str] = None,
            repo_type: Optional[str] = None) -> bool:
        """
        Add a repository to saved list.

        Args:
            repo_url: GitHub repository URL
            name: Optional friendly name for the repository
            repo_type: "registry" or "single" when the caller checked the
                repository (does it have a plugins.json?). Without it the type
                is guessed from the URL, which misses registries not named
                like ledmatrix-plugins; the store corrects such a guess the
                first time it finds the plugins.json (see set_type).

        Returns:
            True if added successfully
        """
        repo_url = normalize_repo_url(repo_url)

        # Check if already exists
        for repo in self.repositories:
            if repo.get('url') == repo_url:
                self.logger.warning(f"Repository already exists: {repo_url}")
                return False

        # Extract name from URL if not provided
        if not name:
            parts = repo_url.split('/')
            if len(parts) >= 2:
                name = parts[-1]
            else:
                name = repo_url

        if repo_type not in ('registry', 'single'):
            repo_type = 'registry' if 'plugins.json' in repo_url or 'ledmatrix-plugins' in repo_url.lower() else 'single'

        # Add repository
        self.repositories.append({
            'url': repo_url,
            'name': name,
            'type': repo_type
        })

        if not self._save_repositories():
            # Keep memory consistent with disk: a failed save must not leave
            # a phantom entry that only this process can see.
            self.repositories.pop()
            return False
        return True
    
    def remove(self, repo_url: str) -> bool:
        """
        Remove a repository from saved list.
        
        Args:
            repo_url: GitHub repository URL to remove
            
        Returns:
            True if removed successfully
        """
        repo_url = normalize_repo_url(repo_url)

        previous = self.repositories
        remaining = [r for r in previous if r.get('url') != repo_url]

        if len(remaining) < len(previous):
            self.repositories = remaining
            if not self._save_repositories():
                # Failed save: restore so memory matches disk.
                self.repositories = previous
                return False
            return True
        else:
            self.logger.warning(f"Repository not found: {repo_url}")
            return False
    
    def has(self, repo_url: str) -> bool:
        """Check if a repository is already saved."""
        repo_url = normalize_repo_url(repo_url)
        return any(r.get('url') == repo_url for r in self.repositories)
    
    def set_type(self, repo_url: str, repo_type: str) -> bool:
        """Correct a saved repository's ``type`` ("registry" or "single").

        Returns True if the stored type now says ``repo_type``. Unchanged in
        memory when the save fails, as add() and remove() are.
        """
        if repo_type not in ('registry', 'single'):
            return False
        repo_url = normalize_repo_url(repo_url)
        for repo in self.repositories:
            if repo.get('url') != repo_url:
                continue
            if repo.get('type') == repo_type:
                return True
            previous = repo.get('type')
            repo['type'] = repo_type
            if not self._save_repositories():
                if previous is None:
                    repo.pop('type', None)
                else:
                    repo['type'] = previous
                return False
            self.logger.info(f"Saved repository {repo_url} is a {repo_type}")
            return True
        return False

    def get_registry_repositories(self) -> List[Dict[str, str]]:
        """Get only registry-style repositories."""
        return [r for r in self.repositories if r.get('type') == 'registry']

