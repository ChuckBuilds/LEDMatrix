"""Reads ``display.output`` and ``display.receiver``: where the picture goes,
and whether this device shows one sent by another.

Standard library only, so anything that needs the display's frame rate can ask
without loading the display stack.
"""

import os
from typing import Any, List, Mapping, NamedTuple, Optional, Tuple, Sequence

from src.copies.identity import copy_size
from src.display_geometry import hardware_size
from src.display_layout import (
    CHAIN, DEFAULT_FPS, MAX_WIDTH, Display, LayoutError, Row, Screen, picture_here,
    pictures, read_screen, rows, whole_number)
from src.frame_stream.ddp import DDP_PORT

MAX_SCROLL_STEP = 6
#: display.output.type for panels here and network displays at the same time.
BOTH = 'panels_and_network'


class NetworkOutput(NamedTuple):
    """The first network display, and any others the picture goes to as well."""

    address: str
    port: int
    fps: int
    width: Optional[int] = None  # its part of a picture shown side by side
    name: str = ''
    more: Tuple['NetworkOutput', ...] = ()
    side_by_side: bool = False
    height: Optional[int] = None
    left: Optional[int] = None  # where its part starts; None: after the one before it
    #: A chain of several heights or LED spacings, whose ticker one process sends to all displays
    #: (src/vegas_mode/joined.py): left and top of its part there. ``others`` are the
    #: displays that get nothing else from that process.
    wide: Optional[Tuple[int, int]] = None
    wide_step: int = 1  # columns there for each of its pixels (display_layout.Row)
    others: Tuple['NetworkOutput', ...] = ()
    drawn_fps: Optional[int] = None  # unless it is what the fastest display gets
    brightness: int = 100  # percent of that of the whole picture

    @property
    def displays(self) -> Tuple['NetworkOutput', ...]:
        """Every display, from left to right."""
        return (self, *self.more)

    @property
    def pace(self) -> int:
        """Frames per second drawn."""
        return self.drawn_fps or max(display.fps for display in self.displays)

    def parts(self, width: int) -> List[Tuple[int, int]]:
        """Left edge and width of each display's part of a picture."""
        if not self.side_by_side:
            return [(0, width)] * len(self.displays)
        parts, start = [], 0
        for display in self.displays:
            start = start if display.left is None else display.left
            parts.append((start, display.width or 0))
            start += display.width or 0
        return parts


class ReceiverSettings(NamedTuple):
    server: str
    port: int


def _output(config: Any) -> Mapping[str, Any]:
    display = config.get('display') if isinstance(config, Mapping) else None
    output = display.get('output') if isinstance(display, Mapping) else None
    return output if isinstance(output, Mapping) else {}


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
    try:
        screen = read_screen(config)
        return _fps(screen.arrangement, screen.displays if screen.arrangement == CHAIN
                    else picture_here(screen).displays)
    except ValueError:
        return DEFAULT_FPS


def _fps(arrangement: str, displays: Sequence[Display]) -> int:
    """Side by side, all get every frame: one that skipped some would be out of step with
    the next where they meet. Otherwise the fastest decides, and the others skip."""
    return (min if arrangement == CHAIN else max)(display.fps for display in displays)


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
    """The network displays this process sends to, or None for panels on this device only.

    Raises ValueError, saying what to change, when the settings can't be used.
    """
    output = _output(config)
    kind = output.get('type', 'panels')
    if kind == 'panels':
        return None
    if kind not in ('network', BOTH):
        raise ValueError(f"display.output.type {kind!r} is not 'panels', 'network' or "
                         f"'{BOTH}'.")
    step = output.get('scroll_step')
    if step is not None and whole_number(step, 1, MAX_SCROLL_STEP) is None:
        raise ValueError(f"display.output.scroll_step {step!r} is not a whole number "
                         f"from 1 to {MAX_SCROLL_STEP}.")
    screen = read_screen(config)
    chained = screen.arrangement == CHAIN
    displays: Sequence[Display] = screen.displays
    if kind != BOTH:
        double_sided = config['display'].get('double_sided')
        if (isinstance(double_sided, Mapping) and double_sided.get('enabled')
                and is_joined(config)):
            raise LayoutError("One wide picture across displays of different heights or "
                              "LED spacings doesn't work with the double-sided display. Turn one of them off.")
        return _sent_from_here(screen)
    if chained:
        displays = _beside_panels(config, displays)
    else:
        _like_panels(config, displays)
    first, *more = [NetworkOutput(d.address, d.port, d.fps, d.width if chained else None, d.name,
                                  brightness=d.brightness)
                    for d in displays]
    return first._replace(more=tuple(more), side_by_side=chained)


def _sent_from_here(screen: Screen) -> NetworkOutput:
    """All that this process sends. Raises like pictures()."""
    every, here = pictures(screen), picture_here(screen)
    chained = screen.arrangement == CHAIN
    bands = rows(screen)
    joined = chained and len(bands) > 1 and here == every[0]
    tops = {band[::2]: sum(one.height for one in bands[:n]) for n, band in enumerate(bands)}
    groups = []
    for picture in every:
        if picture == here or joined:
            groups.append([
                NetworkOutput(
                    d.address, d.port, d.fps, d.width if chained else None, d.name, height=d.height,
                    brightness=d.brightness,
                    left=left if chained else None, wide_step=step,
                    wide=(wide_left, tops[picture.size, step]) if joined else None)
                for d, left, wide_left, step in picture.places])
    (first, *more), *others = groups
    return first._replace(
        more=tuple(more), side_by_side=chained, others=tuple(one for group in others for one in group),
        drawn_fps=_fps(screen.arrangement, screen.displays) if chained else None)


def is_joined(config: Any) -> bool:
    """Whether there is a chain of several heights or LED spacings, whose ticker one
    process draws.
    Never raises."""
    if not is_network(config):
        return False
    try:
        screen = read_screen(config)
        return screen.arrangement == CHAIN and len(rows(screen)) > 1
    except ValueError:
        return False


def joined_rows(config: Any) -> Tuple[Row, ...]:
    """The bands of the ticker that this process draws for a whole chain, from the top;
    none without one. Never raises."""
    return () if copy_size() or not is_joined(config) else rows(read_screen(config))


def joined_size(config: Any) -> Optional[Tuple[int, int]]:
    """Width and height of that ticker, or None. Never raises."""
    bands = joined_rows(config)
    if not bands:
        return None
    return (sum((place.display.width or 0) * place.step
                for picture in pictures(read_screen(config)) for place in picture.places),
            sum(band.height for band in bands))


def other_sizes(config: Any) -> List[str]:
    """The sizes of network displays that need a copy of their own (src/copies).
    Never raises."""
    if not is_network(config):
        return []
    try:
        return [picture.size for picture in pictures(read_screen(config))[1:]]
    except ValueError:
        return []


def _panels_size(config: Any) -> Tuple[int, int]:
    try:
        return hardware_size(config)
    except TypeError as e:
        raise ValueError(f"display.hardware can't be used: {e}") from e


def _like_panels(config: Any, displays: Sequence[Display]) -> None:
    """Refuse displays that can't show a copy of the picture on the panels here."""
    width, height = _panels_size(config)
    for display in displays:
        if display.width not in (None, width) or display.height not in (None, height):
            raise LayoutError(f"{display.label} is {display.size} and the panels here "
                              f"{width}x{height}. To show the same they have to be the same size "
                              "for now.")


def _beside_panels(config: Any, displays: Sequence[Display]) -> List[Display]:
    """The displays that the picture on the panels here goes on across."""
    if (config['display'].get('double_sided') or {}).get('enabled'):
        raise ValueError("One wide picture across these panels and network displays "
                         "doesn't work with the double-sided display. Turn one of "
                         "them off.")
    width, height = _panels_size(config)
    for display in displays:
        if display.height not in (None, height):
            raise LayoutError(f"{display.label} is {display.height} pixels high and the panels here "
                              f"{height}. One wide picture needs the same height for now.")
    found = [display._replace(width=display.width or width) for display in displays]
    if sum(display.width or 0 for display in found) > MAX_WIDTH:
        raise LayoutError(f"The network displays are more than {MAX_WIDTH} pixels wide together.")
    return found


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
    """Raise LayoutError when the displays don't fit together, or to the panels here.

    Anything else wrong with the settings is not this function's business.
    """
    try:
        if receiver_settings(config) is not None:
            return  # it comes first in run.py, and nothing is sent
    except ValueError:
        pass  # can't be used, so run.py goes on to send
    try:
        network_output(config)
    except LayoutError:
        raise
    except ValueError:
        pass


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
