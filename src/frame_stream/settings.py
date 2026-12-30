"""Reads ``display.output`` and ``display.receiver``: where the picture goes,
and whether this device shows one sent by another.

Standard library only, so anything that needs the display's frame rate can ask
without loading the display stack.
"""

import math
import os
from typing import Any, List, Mapping, NamedTuple, Optional, Tuple

from src.display_geometry import physical_size
from src.frame_stream.ddp import DDP_PORT

#: The same as a panel's default refresh limit, so scrolling looks the same.
DEFAULT_FPS = 100
MAX_FPS = 120
MAX_DISPLAYS = 16
MAX_SCROLL_STEP = 6
MAX_WIDTH = 4096  # added next to the panels here; far more than anyone has
#: display.output.type for panels here and network displays at the same time.
BOTH = 'panels_and_network'


class NetworkOutput(NamedTuple):
    """The first network display, and any others the picture goes to as well."""

    address: str
    port: int
    fps: int
    width: Optional[int] = None  # its part of a picture shown side by side
    more: Tuple['NetworkOutput', ...] = ()
    side_by_side: bool = False

    @property
    def displays(self) -> Tuple['NetworkOutput', ...]:
        """Every display, from left to right."""
        return (self, *self.more)

    @property
    def pace(self) -> int:
        """Frames per second drawn: what the fastest display gets."""
        return max(display.fps for display in self.displays)

    def parts(self, width: int) -> List[Tuple[int, int]]:
        """Left edge and width of each display's part of a picture.

        Raises ValueError when the displays don't add up to ``width``.
        """
        if not self.side_by_side:
            return [(0, width)] * len(self.displays)
        given = [display.width for display in self.displays]
        left = width - sum(part or 0 for part in given)
        without = given.count(None)
        if without and (left < without or left % without):
            raise ValueError(f"A picture {width} pixels wide can't be shared equally by "
                             f"{len(given)} displays side by side. Change the chain length, "
                             "or give each display a width in config.json.")
        if not without and left:
            raise ValueError(f"The displays side by side are {width - left} pixels wide "
                             f"together, but the picture is {width}.")
        parts, start = [], 0
        for part in given:
            part = left // without if part is None else part
            parts.append((start, part))
            start += part
        return parts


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
    return _output(config).get('type', 'panels') in ('panels', BOTH)


def network_fps(config: Any) -> Optional[int]:
    """Frames per second sent to the network display; None when it is not used.

    This stands in for the panel's refresh rate: scroll speeds are whole
    pixels per frame, and frames leave at this rate. Never raises; an
    unusable value counts as the default (the display refuses to start on it).
    """
    if not is_network(config):
        return None
    output = _output(config)
    more = output.get('more_displays')
    return max(whole_number(display.get('fps', DEFAULT_FPS), 1, MAX_FPS) or DEFAULT_FPS
               for display in (output, *(more if isinstance(more, list) else ()))
               if isinstance(display, Mapping))


def network_scroll_step(config: Any) -> Optional[int]:
    """Most pixels a scroll moves per frame (display.output.scroll_step), at the
    rate of the fastest display: a slower one skips frames.

    None leaves it to scroll_config, also when panels here set the pace. Never
    raises, like network_fps().
    """
    if not is_network(config):
        return None
    return whole_number(_output(config).get('scroll_step'), 1, MAX_SCROLL_STEP)


def network_output(config: Any) -> Optional[NetworkOutput]:
    """The network display to send to, or None for panels on this device.

    Raises ValueError, naming the setting, when one is missing or unusable.
    """
    output = _output(config)
    kind = output.get('type', 'panels')
    if kind == 'panels':
        return None
    if kind not in ('network', BOTH):
        raise ValueError(f"display.output.type {kind!r} is not 'panels', 'network' or "
                         f"'{BOTH}'.")
    first = _one_display(output, 'display.output')
    more = output.get('more_displays') or []
    if (not isinstance(more, list) or len(more) >= MAX_DISPLAYS
            or not all(isinstance(display, Mapping) for display in more)):
        raise ValueError("display.output.more_displays is not a list of up to "
                         f"{MAX_DISPLAYS - 1} displays.")
    step = output.get('scroll_step')
    if step is not None and whole_number(step, 1, MAX_SCROLL_STEP) is None:
        raise ValueError(f"display.output.scroll_step {step!r} is not a whole number "
                         f"from 1 to {MAX_SCROLL_STEP}.")
    arrangement = output.get('arrangement', 'same')
    if arrangement not in ('same', 'side_by_side'):
        raise ValueError(f"display.output.arrangement {arrangement!r} is not 'same' or "
                         "'side_by_side'.")
    others = tuple(_one_display(display, f'display.output.more_displays[{number}]')
                   for number, display in enumerate(more))
    places = [(display.address, display.port) for display in (first, *others)]
    for place in places:
        if places.count(place) > 1:
            raise ValueError(f"The display at {place[0]} is listed twice.")
    result = first._replace(more=others, side_by_side=arrangement == 'side_by_side')
    if result.side_by_side:
        try:
            width, _ = physical_size(config)
        except TypeError as e:
            raise ValueError(f"display.hardware can't be used: {e}") from e
        if kind == BOTH:
            if (config['display'].get('double_sided') or {}).get('enabled'):
                raise ValueError("One wide picture across these panels and network displays "
                                 "doesn't work with the double-sided display. Turn one of "
                                 "them off.")
            # One without a width is as wide as the panels here.
            displays = [display if display.width else display._replace(width=width)
                        for display in result.displays]
            if sum(display.width or 0 for display in displays) > MAX_WIDTH:
                raise ValueError(f"The network displays are more than {MAX_WIDTH} pixels wide "
                                 "together.")
            result = displays[0]._replace(more=tuple(displays[1:]), side_by_side=True)
        else:
            result.parts(width)  # refuses displays that don't add up
    return result


def added_width(config: Any) -> int:
    """How much wider the picture is than the panels here, because it goes on
    across network displays to their right. 0 without any, or when their
    settings can't be used. Never raises."""
    if _output(config).get('type') != BOTH:
        return 0
    if os.getenv('EMULATOR', 'false') == 'true':
        return 0  # the emulator shows this device's panels only
    try:
        output = network_output(config)
    except ValueError:
        return 0
    if output is None or not output.side_by_side:
        return 0
    return sum(display.width or 0 for display in output.displays)


def check_layout(config: Any) -> None:
    """Raise ValueError when displays side by side don't fit the picture's size.

    Anything else wrong with the settings is not this function's business.
    """
    output = _output(config)
    if not is_network(config) or output.get('arrangement') != 'side_by_side':
        return
    try:
        if receiver_settings(config) is not None:
            return  # it comes first in run.py, and nothing is sent
    except ValueError:
        pass  # can't be used, so run.py goes on to send
    display = {**config['display'], 'output': {**output, 'arrangement': 'same'}}
    try:
        displays = network_output({'display': display})
        width, _ = physical_size(config)
    except (TypeError, ValueError):
        return
    if displays is not None:
        displays._replace(side_by_side=True).parts(width)


def parse_displays(text: str, stored: Any = None) -> List[dict]:
    """The settings form's list of more displays: ``address[:port] [fps]`` a line.

    A width is not on the form; one ``stored`` for the same address is kept.
    Raises ValueError naming the line.
    """
    widths = {(str(d.get('address')).strip(), whole_number(d.get('port', DDP_PORT))): d['width']
              for d in (stored if isinstance(stored, list) else ())
              if isinstance(d, Mapping) and d.get('width') is not None}
    displays = []
    for line in filter(None, map(str.strip, text.splitlines())):
        words = line.replace(',', ' ').split()
        address, colon, port_text = (words or [''])[0].partition(':')
        port = whole_number(port_text, 1, 65535) if colon else DDP_PORT
        fps = whole_number(words[1], 1, MAX_FPS) if len(words) == 2 else DEFAULT_FPS
        if not address or port is None or fps is None or len(words) > 2:
            raise ValueError(f"Can't read the display {line!r}. Write its address and, if "
                             f"needed, frames per second (1 to {MAX_FPS}): 192.168.1.51 30")
        display = {'address': address, 'port': port, 'fps': fps}
        if (address, port) in widths:
            display['width'] = widths[address, port]
        displays.append(display)
    return displays


def _one_display(output: Mapping[str, Any], name: str) -> NetworkOutput:
    """The display that ``output``, called ``name`` in messages, describes."""
    address = output.get('address')
    if not isinstance(address, str) or not address.strip():
        raise ValueError(f"{name}.address is empty: set it to the network "
                         "display's address.")
    if '\0' in address:
        raise ValueError(f"{name}.address {address!r} is not an address.")
    port = whole_number(output.get('port', DDP_PORT), 1, 65535)
    if port is None:
        raise ValueError(f"{name}.port {output.get('port')!r} is not a "
                         "whole number from 1 to 65535.")
    fps = whole_number(output.get('fps', DEFAULT_FPS), 1, MAX_FPS)
    if fps is None:
        raise ValueError(f"{name}.fps {output.get('fps')!r} is not a "
                         f"whole number from 1 to {MAX_FPS}.")
    width = output.get('width')
    if width is not None and whole_number(width, 1) is None:
        raise ValueError(f"{name}.width {width!r} is not a whole number of pixels.")
    return NetworkOutput(address.strip(), port, fps, whole_number(width))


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
