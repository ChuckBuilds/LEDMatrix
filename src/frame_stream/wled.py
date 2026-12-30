"""Reads and corrects the settings of a network display that runs WLED.

WLED shows our pictures but never answers them, so the web interface asks it
over HTTP: https://kno.wled.ge/interfaces/json-api/. Written for WLED 16.
"""

import contextlib
import copy
import http.client
import json
import re
import socket
import threading
from typing import Any, Dict, List, Mapping, NamedTuple, Optional, Tuple

from src.display_geometry import compose_pixel_mapper_config
from src.frame_stream.devices import running_wled

HTTP_PORT = 80
TIMEOUT = (2, 4)  # seconds to connect, and for each part of the answer
MAX_ANSWER = 256 * 1024
MAX_SECONDS = 10.0  # for a whole answer that arrives bit by bit
#: WLED's LED types for HUB75 panels (const.h).
HUB75 = range(64, 72)
#: The most panels WLED drives.
MAX_PANELS = 4


class WledError(Exception):
    """``sentence`` is ours, for the web interface."""

    def __init__(self, sentence: str) -> None:
        super().__init__(sentence)
        self.sentence = sentence


class Panels(NamedTuple):
    """How the panels are arranged, from ``display.hardware``."""

    cols: int
    rows: int
    chain_length: int
    parallel: int

    @property
    def size(self) -> Dict[str, int]:
        return {'w': self.cols * self.chain_length, 'h': self.rows * self.parallel}

    @property
    def pins(self) -> List[int]:
        """What WLED keeps in place of a HUB75 output's pins."""
        return [self.cols, self.rows, self.chain_length * self.parallel,
                self.parallel, self.chain_length]

    def fit(self, pins: Any) -> bool:
        """Whether WLED's ``pins`` say the same. One row may also be 1 x 1."""
        return pins == self.pins or (self.parallel == 1 and pins == [*self.pins[:3], 1, 1])


def panels_from(config: Mapping[str, Any]) -> Optional[Panels]:
    """The panels to set WLED up for, or None when they can't be told: a rotated
    or remapped picture doesn't say how the panels stand."""
    hardware = (config.get('display') or {}).get('hardware') or {}
    try:
        if compose_pixel_mapper_config(hardware):
            return None
        panels = Panels(*(int(hardware[key]) for key in Panels._fields))
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    return panels if min(panels) > 0 else None


def _ask(address: str, path: str, send: Optional[Dict[str, Any]] = None,
         timeout: Tuple[float, float] = TIMEOUT) -> Dict[str, Any]:
    """WLED's answer. Redirects are not followed: only this device is asked."""
    if not re.fullmatch(r'[A-Za-z0-9._-]+', address):
        raise WledError(f"{address} is not an address.")
    # WLED has no HTTPS. Only display settings go over it, no passwords.
    connection = http.client.HTTPConnection(address, HTTP_PORT, timeout=timeout[0])
    late = threading.Event()
    timer = None
    try:
        connection.connect()
        sock = connection.sock
        sock.settimeout(timeout[1])

        def cut() -> None:
            # The timeout above starts anew with every byte, so something that
            # answers slowly enough would never end.
            late.set()
            with contextlib.suppress(OSError):  # over at the same moment
                sock.shutdown(socket.SHUT_RDWR)
        timer = threading.Timer(MAX_SECONDS, cut)
        timer.daemon = True
        timer.start()
        connection.request('GET' if send is None else 'POST', f'/json/{path}',
                           None if send is None else json.dumps(send).encode(),
                           {'Content-Type': 'application/json'})
        answer = connection.getresponse()
        if answer.status == 401:
            raise WledError(f"WLED at {address} is locked with a PIN. Enter the PIN in "
                            "WLED's settings, then try again.")
        if answer.status != 200:
            raise WledError(f"{address} answered with an error ({answer.status}).")
        body = answer.read(MAX_ANSWER + 1)
        if late.is_set():
            raise WledError(f"{address} answers too slowly.")
        if len(body) > MAX_ANSWER:
            raise WledError(f"{address} sent an answer that is too long.")
        found = json.loads(body)
    except (http.client.HTTPException, OSError) as e:
        raise WledError(f"{address} answers too slowly." if late.is_set()
                        else f"{address} can't be reached over HTTP.") from e
    except (ValueError, RecursionError) as e:
        raise WledError(f"{address} sent an answer that can't be read.") from e
    finally:
        if timer:
            timer.cancel()
        connection.close()
    if not isinstance(found, dict):
        raise WledError(f"{address} sent an answer that can't be read.")
    return found


def ask_info(address: str) -> Dict[str, Any]:
    """What the device at ``address`` says it is, for a search: it must be quick."""
    return _ask(address, 'info', timeout=(1, 2))


def _dict(value: Any) -> Dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _hub75(led: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """WLED's one HUB75 output, or None when it is set up some other way."""
    outputs = led.get('ins')
    if not isinstance(outputs, list) or len(outputs) != 1:
        return None
    return outputs[0] if _dict(outputs[0]).get('type') in HUB75 else None


def problems(info: Mapping[str, Any], cfg: Mapping[str, Any], width: int, height: int,
             panels: Optional[Panels]) -> List[str]:
    """What set_up() would change, a sentence each."""
    found = []
    led, live = _dict(_dict(cfg.get('hw')).get('led')), _dict(_dict(cfg.get('if')).get('live'))
    output = _hub75(led)
    size = _dict(_dict(info.get('leds')).get('matrix'))
    if (size.get('w'), size.get('h')) != (width, height):
        shown = f"{size['w']}x{size['h']}" if size.get('w') else 'not set'
        found.append(f"WLED's matrix is {shown}, but the picture is {width}x{height}.")
    elif panels and output and not panels.fit(output.get('pin')):
        found.append("WLED's panels are arranged differently from the panel settings here.")
    if live.get('en') is False:
        found.append("WLED is set to ignore pictures from the network.")
    if live.get('no-gc'):
        found.append("WLED's colour correction is off for pictures from the network, "
                     "so colours look washed out.")
    if output and (led.get('maxpwr') or output.get('maxpwr')):
        found.append("WLED's brightness limiter is on. It is meant for LED strips and "
                     "darkens panels.")
    if led.get('fps'):
        found.append(f"WLED is limited to {led['fps']} frames per second.")
    return found


def look(address: str, width: int, height: int,
         panels: Optional[Panels]) -> Optional[Dict[str, Any]]:
    """What the web interface shows about the display; None if it isn't WLED.

    ``width`` and ``height`` are of its picture. ``panels`` is None when
    ``display.hardware`` describes more than this display.
    """
    info = _ask(address, 'info')
    if info.get('brand') != 'WLED':
        return None
    cfg = _ask(address, 'cfg')
    state = _ask(address, 'state')
    wifi, leds = _dict(info.get('wifi')), _dict(info.get('leds'))
    size = _dict(leds.get('matrix'))
    return {
        'address': address, 'name': info.get('name'), 'version': info.get('ver'),
        'board': info.get('release') or info.get('arch'),
        'width': size.get('w'), 'height': size.get('h'),
        'device': running_wled(info.get('release')),
        'receiving': bool(info.get('live')), 'signal': wifi.get('signal'),
        'free_memory': info.get('freeheap'), 'uptime': info.get('uptime'),
        'brightness': state.get('bri') if state.get('on') else 0,
        'problems': problems(info, cfg, width, height, panels),
        'can_set_up': _hub75(_dict(_dict(cfg.get('hw')).get('led'))) is not None}


def set_up(address: str, width: int, height: int, panels: Optional[Panels]) -> None:
    """Correct everything problems() names. WLED restarts if its LED output changes."""
    info = _ask(address, 'info')
    if info.get('brand') != 'WLED':
        raise WledError(f"The display at {address} doesn't run WLED.")
    cfg = _ask(address, 'cfg')
    led = copy.deepcopy(_dict(_dict(cfg.get('hw')).get('led')))
    output = _hub75(led)
    if output is None:
        raise WledError("WLED isn't set up for HUB75 panels yet. Choose the HUB75 type once "
                        "under Config > LED Preferences in WLED.")
    size = _dict(_dict(info.get('leds')).get('matrix'))
    resize = (size.get('w'), size.get('h')) != (width, height)
    restart = False
    if panels and (resize or not panels.fit(output.get('pin'))):
        if panels.size != {'w': width, 'h': height}:
            raise WledError("The panel settings here don't match this display's picture.")
        if panels.chain_length * panels.parallel > MAX_PANELS:
            raise WledError(f"WLED drives at most {MAX_PANELS} panels.")
        restart = True
        output.update(pin=panels.pins, start=0, len=width * height)
        led['total'] = width * height
        before = _dict(led.get('matrix')).get('panels')
        first = _dict(before[0]) if isinstance(before, list) and before else {}
        # Which way up it is stays as it was.
        led['matrix'] = {'mpc': 1, 'panels': [
            {'b': False, 'r': False, 'v': False, 's': False, **first,
             'x': 0, 'y': 0, 'w': width, 'h': height}]}
    elif resize:
        raise WledError(f"Set WLED's matrix to {width}x{height} in WLED: LEDMatrix can't "
                        "tell how this display's panels are arranged.")
    led.update(maxpwr=0, fps=0)
    if output.get('maxpwr'):
        output['maxpwr'] = 0
        restart = True
    # The whole of "led": WLED resets what is missing from it, such as fps. The
    # outputs only if they change, and then with a restart: WLED starts its panel
    # driver again for them and loses about 40 KB of memory each time.
    if not restart:
        del led['ins']
    send = {'hw': {'led': led}, 'if': {'live': {'en': True, 'no-gc': False}}, 'rb': restart}
    # WLED forgets its paired remotes when they are missing. Not the rest of
    # "nw": that is its Wi-Fi.
    remotes = _dict(cfg.get('nw')).get('linked_remote')
    if remotes:
        send['nw'] = {'linked_remote': remotes}
    _ask(address, 'cfg', send)


def set_brightness(address: str, brightness: int) -> None:
    """WLED's own brightness, 1 to 255."""
    _ask(address, 'state', {'on': True, 'bri': brightness})
