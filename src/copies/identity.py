"""Which size this process draws, when the displays of a screen have several.

The *leader* is the display service itself and draws the size of the first display.
For every other size it starts a *copy*: the same program with ``LEDMATRIX_COPY``
set to a size. The files and cache entries in which the display service says how
it is doing exist once per process, so a copy adds its size to their names.

Standard library only: logging and the cache ask here.
"""
import os

COPY_ENV = 'LEDMATRIX_COPY'
#: The file descriptor of the copy's connection to the leader.
FD_ENV = 'LEDMATRIX_COPY_FD'

_OWN_KEYS = frozenset({
    'display_current_state', 'display_on_demand_state', 'display_on_demand_config',
    'font_usage_snapshot', 'plugin_error_snapshot', 'fetch_stats_snapshot',
    'plugin_runtime_snapshot', 'plugin_metrics_snapshot'})
_OWN_PREFIXES = ('plugin_health:', 'plugin_metrics:')


def copy_size() -> str:
    """Such as ``'192x48'``; empty in the leader and everywhere else."""
    return os.environ.get(COPY_ENV, '')


def own_path(path: str, size: str = '') -> str:
    """``path`` for the copy of ``size``, or for this process."""
    size = size or copy_size()
    if not size:
        return path
    base, extension = os.path.splitext(path)
    return f'{base}-{size}{extension}'


def own_key(key: str) -> str:
    """The cache key for ``key``: downloaded data is shared, a process's state isn't."""
    size = copy_size()
    if size and isinstance(key, str) and (key in _OWN_KEYS or key.startswith(_OWN_PREFIXES)):
        return f'{key}@{size}'
    return key
