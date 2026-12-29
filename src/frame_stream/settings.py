"""Reads ``display.output`` and ``display.receiver``: where the picture goes,
and whether this device shows one sent by another.

Standard library only, so anything that needs the display's frame rate can ask
without loading the display stack.
"""

import math
from typing import Any, Mapping, NamedTuple, Optional

from src.frame_stream.ddp import DDP_PORT

#: The same as a panel's default refresh limit, so scrolling looks the same.
DEFAULT_FPS = 100
MAX_FPS = 120


class NetworkOutput(NamedTuple):
    address: str
    port: int
    fps: int


class ReceiverSettings(NamedTuple):
    server: str
    port: int


def _output(config: Any) -> Mapping[str, Any]:
    display = config.get('display') if isinstance(config, Mapping) else None
    output = display.get('output') if isinstance(display, Mapping) else None
    return output if isinstance(output, Mapping) else {}


def whole_number(value: Any, low: float = -math.inf, high: float = math.inf) -> Optional[int]:
    """``value`` as an int, also from ``'60'`` and ``60.0``; None if it isn't one."""
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(number) or number != int(number):
        return None
    return int(number) if low <= number <= high else None


def is_network(config: Any) -> bool:
    """Whether the picture goes to a network display instead of panels here."""
    return _output(config).get('type') == 'network'


def wants_panels(config: Any) -> bool:
    """Whether the picture is meant for panels on this device, the default.

    An unknown type is neither this nor is_network(): network_output() refuses it.
    """
    return bool(_output(config).get('type', 'panels') == 'panels')


def network_fps(config: Any) -> Optional[int]:
    """Frames per second sent to the network display; None when it is not used.

    This stands in for the panel's refresh rate: scroll speeds are whole
    pixels per frame, and frames leave at this rate. Never raises; an
    unusable value counts as the default (the display refuses to start on it).
    """
    if not is_network(config):
        return None
    return whole_number(_output(config).get('fps', DEFAULT_FPS), 1, MAX_FPS) or DEFAULT_FPS


def network_output(config: Any) -> Optional[NetworkOutput]:
    """The network display to send to, or None for panels on this device.

    Raises ValueError, naming the setting, when one is missing or unusable.
    """
    output = _output(config)
    kind = output.get('type', 'panels')
    if kind == 'panels':
        return None
    if kind != 'network':
        raise ValueError(f"display.output.type {kind!r} is not 'panels' or 'network'.")
    address = output.get('address')
    if not isinstance(address, str) or not address.strip():
        raise ValueError("display.output.address is empty: set it to the network "
                         "display's address.")
    if '\0' in address:
        raise ValueError(f"display.output.address {address!r} is not an address.")
    port = whole_number(output.get('port', DDP_PORT), 1, 65535)
    if port is None:
        raise ValueError(f"display.output.port {output.get('port')!r} is not a "
                         "whole number from 1 to 65535.")
    fps = whole_number(output.get('fps', DEFAULT_FPS), 1, MAX_FPS)
    if fps is None:
        raise ValueError(f"display.output.fps {output.get('fps')!r} is not a "
                         f"whole number from 1 to {MAX_FPS}.")
    return NetworkOutput(address.strip(), port, fps)


def receiver_settings(config: Any) -> Optional[ReceiverSettings]:
    """The server whose picture this device shows, or None when it runs plugins.

    Raises ValueError, naming the setting, when one is missing or unusable.
    """
    display = config.get('display') if isinstance(config, Mapping) else None
    receiver = display.get('receiver') if isinstance(display, Mapping) else None
    if not isinstance(receiver, Mapping) or receiver.get('enabled') is not True:
        return None
    server = receiver.get('server')
    if not isinstance(server, str) or not server.strip():
        raise ValueError("display.receiver.server is empty: set it to the address "
                         "of the server that sends the picture.")
    if '\0' in server:
        raise ValueError(f"display.receiver.server {server!r} is not an address.")
    port = whole_number(receiver.get('port', DDP_PORT), 1, 65535)
    if port is None:
        raise ValueError(f"display.receiver.port {receiver.get('port')!r} is not a "
                         "whole number from 1 to 65535.")
    return ReceiverSettings(server.strip(), port)
