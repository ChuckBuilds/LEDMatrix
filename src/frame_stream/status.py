"""What the web interface shows about a network display.

The display service writes the file, on both ends; the web interface reads it.
"""
import json
import logging
import os
import re
import tempfile
import time
from typing import Any, Collection, Dict, Mapping, Optional, Tuple

from src import __version__
from src.display_geometry import physical_size
from src.frame_stream.devices import find, raspberry_pi
from src.matrix_support import INT_SETTING_LIMITS

logger = logging.getLogger(__name__)

STATUS_PATH = '/tmp/led_matrix_network_display.json'  # nosec B108
#: Both ends write every few seconds. Older than this, nothing is running.
STALE_SECONDS = 15.0


def write_status(status: Dict[str, Any], path: str = STATUS_PATH) -> None:
    """Replace the status file; a planted symlink is replaced, not followed."""
    try:
        fd, temporary = tempfile.mkstemp(dir=os.path.dirname(path), prefix='.led_net_')
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                json.dump({**status, 'written_at': time.time()}, handle)
            os.chmod(temporary, 0o644)
            os.replace(temporary, path)
        except BaseException:
            os.unlink(temporary)
            raise
    except (OSError, ValueError, RecursionError) as exc:  # the last two: json
        logger.debug("Could not write %s: %s", path, exc)


def read_status(path: str = STATUS_PATH) -> Dict[str, Any]:
    """The last status written, or an empty one."""
    try:
        with open(path, encoding='utf-8') as handle:
            status = json.load(handle)
    except (OSError, ValueError):
        return {}
    return status if isinstance(status, dict) else {}


def _size(status: Mapping[str, Any]) -> str:
    return f"{status.get('width')}x{status.get('height')}"


def _recent(at: Any, now: float) -> bool:
    return isinstance(at, (int, float)) and abs(now - at) < STALE_SECONDS


def _panels(display: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The display's panel settings, if they are sound: they came over the network."""
    panels = display.get('panels')
    if not isinstance(panels, dict):
        return None
    found: Dict[str, Any] = {}
    for key in ('rows', 'cols', 'chain_length', 'parallel'):
        _, low, high, even = INT_SETTING_LIMITS[key]
        value = panels.get(key)
        if type(value) is not int or not low <= value <= high or (even and value % 2):
            return None
        found[key] = value
    if panels.get('orientation') not in ('normal', '90', '180', '270'):
        return None
    found['orientation'] = panels['orientation']
    size = physical_size({'display': {'hardware': found}})
    return found if size == (display.get('width'), display.get('height')) else None


def describe(role: str, status: Mapping[str, Any], now: Optional[float] = None,
             wled: Collection[str] = (), chosen: Any = None) -> Dict[str, Any]:
    """``{state, message}``, a line per display, for a device sending ('network') or showing
    ('receiver') a picture. States: ok, waiting, problem. With ``panels``, the
    display's panel settings, when the ones here don't match. ``wled`` holds the
    addresses where WLED said it is receiving a picture. ``device`` is the one a
    single display runs on, if it is in devices.py, and ``address`` its address; ``chosen`` is the one the
    settings name."""
    now = time.time() if now is None else now
    if status.get('role') != role or not _recent(status.get('written_at'), now):
        return {'state': 'waiting',
                'message': 'Not running yet. Save, then restart the display.'}
    if role == 'receiver':
        server = status.get('server')
        if _recent(status.get('received_at'), now):
            return {'state': 'ok', 'message': f'Showing the picture from {server}.'}
        return {'state': 'waiting', 'message': f'No picture from {server} at the moment.'}

    displays = [d for d in status.get('displays') or [] if isinstance(d, dict)]
    if not displays:
        return {'state': 'waiting', 'message': 'Not sending yet.'}
    found = [_one_display(display, now, wled) for display in displays]
    if len(found) == 1:
        device = find(chosen)
        if found[0].pop('silent', False) and device and device.id.startswith('pi-'):
            found[0]['message'] = (
                f"The {device.name} at {displays[0].get('address')} has not answered. Is it on, "
                "and set to show the picture of another LEDMatrix, with this server's address?")
        return found[0]
    # Without panels to copy: what suits one display would not suit the others.
    return {'state': max((one['state'] for one in found), key=_WORSE.index),
            'message': '\n'.join(one['message'] for one in found)}


_WORSE = ('ok', 'waiting', 'problem')


def _one_display(status: Mapping[str, Any], now: float,
                 wled: Collection[str]) -> Dict[str, Any]:
    """The same for one of the displays being sent to."""
    address = status.get('address')
    if status.get('problem'):
        return {'state': 'problem', 'message': f"Can't send to {address}: {status['problem']}"}
    display = status.get('display')
    if address in wled:
        return {'state': 'ok', 'message': f'WLED at {address} is receiving the picture.'}
    if not isinstance(display, dict) or not _recent(status.get('answered_at'), now):
        return {'state': 'waiting', 'silent': True, 'message':
                f'Sending to {address}. It has not answered; displays that are not '
                'LEDMatrix, such as WLED, never do.'}
    found = _answered(address, status, display)
    device = raspberry_pi(display.get('model'))
    if device:
        found['device'], found['address'] = device, address
    found['message'] += _older(display.get('version'))
    return found


def _version(text: Any) -> Optional[Tuple[int, ...]]:
    match = re.match(r'(\d{1,4})\.(\d{1,4})\.(\d{1,4})', text) if isinstance(text, str) else None
    return tuple(int(part) for part in match.groups()) if match else None


def _older(version: Any) -> str:
    """A hint when the display and this device run different versions."""
    there, here = _version(version), _version(__version__)
    if there is None or here is None or there == here:
        return ''
    return (f" It has LEDMatrix {'.'.join(map(str, there))} and this one {__version__}: "
            f"update {'the display' if there < here else 'this one'} when you can.")


def _answered(address: Any, status: Mapping[str, Any],
              display: Mapping[str, Any]) -> Dict[str, Any]:
    """What a display that is a LEDMatrix said."""
    if _size(display) != _size(status):
        panels = _panels(display)
        if not status.get('whole', True):
            return {'state': 'problem', 'message':
                    f"The display at {address} is {_size(display)} but its part of the "
                    f"picture is {_size(status)}."}
        return {**({'panels': panels} if panels else {}), 'state': 'problem', 'message':
                f"The display at {address} is {_size(display)} but the picture is "
                f"{_size(status)}. Make rows, columns, chain length and orientation "
                "the same on both."}
    if not display.get('shown'):
        return {'state': 'waiting', 'message':
                f'The display at {address} has answered but not shown a picture yet.'}
    return {'state': 'ok', 'message':
            f"The display at {address} is showing the picture: {_size(display)} "
            f"at {display.get('refresh_hz')} Hz."}
