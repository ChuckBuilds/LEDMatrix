"""Reads ``displays`` and ``screens``: which network displays there are, and which
of them belong together.

A *display* is one device with panels, known by its id. A *screen* is one or more
displays with an ``arrangement``. The renderer, the web interface and the checks
all ask here; nothing here draws or sends. See docs/DISPLAY_LAYOUTS.md.

Settings from before there were ``screens`` (``display.output.address`` and
``more_displays``) are read as one screen, and saved the new way.
"""

import json
import math
import re
from typing import Any, Dict, List, Mapping, NamedTuple, Optional, Tuple

from src.copies.identity import copy_size
from src.display_geometry import compose_pixel_mapper_config, hardware_size
from src.frame_stream.ddp import DDP_PORT

#: What the displays of a screen show: each the same, or one picture that goes
#: on from each to the next, from left to right.
MIRROR, CHAIN = 'mirror', 'chain'
ARRANGEMENTS = (MIRROR, CHAIN)

#: The same as a panel's default refresh limit, so scrolling looks the same.
DEFAULT_FPS = 100
MAX_FPS = 120
MAX_DISPLAYS = 16
MAX_WIDTH, MAX_HEIGHT = 4096, 1024  # far more than anyone has

_ID = re.compile(r'[a-z0-9][a-z0-9_-]{0,39}')
#: The panels on this device. Kept free, so they can have a place in a screen.
_RESERVED_IDS = ('panels',)
_OLD_KEYS = ('address', 'port', 'fps', 'width', 'device', 'more_displays', 'arrangement')


class LayoutError(ValueError):
    """The displays are fine by themselves, but don't fit together."""


class Display(NamedTuple):
    id: str
    name: str
    address: str
    port: int = DDP_PORT
    fps: int = DEFAULT_FPS
    width: Optional[int] = None
    height: Optional[int] = None
    device: str = ''  # an id from frame_stream/devices.py
    panel: Optional[Tuple[int, int]] = None  # width and height of one of its panels
    brightness: int = 100  # percent of the brightness of the whole picture
    pitch_mm: Optional[float] = None  # from one LED to the next

    @property
    def label(self) -> str:
        return self.name or self.address

    @property
    def size(self) -> str:
        return f'{self.width}x{self.height}'


class Screen(NamedTuple):
    id: str
    arrangement: str
    displays: Tuple[Display, ...]  # from left to right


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


def read_screen(config: Any) -> Screen:
    """The screen this LEDMatrix sends. Raises ValueError with a sentence for
    whoever set it up when it can't be used."""
    displays, screens = _stored(config)
    if not isinstance(displays, Mapping) or not isinstance(screens, list):
        raise ValueError("In config.json, displays has to be an object and screens a list.")
    if not screens:
        raise ValueError("Add a network display first: it needs an address and a size.")
    if len(screens) > 1:
        raise ValueError("config.json has more than one screen, which doesn't work yet.")
    screen = screens[0]
    ids = screen.get('displays') if isinstance(screen, Mapping) else None
    if not isinstance(ids, list) or not ids:
        raise ValueError("Add a network display first: it needs an address and a size.")
    if len(ids) > MAX_DISPLAYS:
        raise ValueError(f"There can be at most {MAX_DISPLAYS} displays.")
    arrangement = screen.get('arrangement', MIRROR)
    if arrangement not in ARRANGEMENTS:
        raise ValueError(f"The arrangement {arrangement!r} is not one of: "
                         f"{', '.join(ARRANGEMENTS)}.")
    found: List[Display] = []
    for key in ids:
        if not isinstance(key, str) or key not in displays:
            raise ValueError(f"The screen has a display {key!r} that is not in displays.")
        display = _display(key, displays[key], len(found) + 1)
        if any((display.address, display.port) == (d.address, d.port) for d in found):
            raise ValueError(f"The display at {display.address} is listed twice.")
        found.append(display)
    return Screen(str(screen.get('id') or 'main'), arrangement, tuple(found))


class Place(NamedTuple):
    """Where a display is, from the left."""

    display: Display
    left: int  # in the picture drawn for it
    wide_left: int  # in the whole chain, in columns of the ticker's strip; 0 for a mirror
    step: int = 1  # columns of that strip for each of its pixels


class Picture(NamedTuple):
    """One size that plugins are drawn at, by a process of its own (src/copies)."""

    width: int
    height: int
    places: Tuple[Place, ...]

    @property
    def size(self) -> str:
        return f'{self.width}x{self.height}'

    @property
    def displays(self) -> Tuple[Display, ...]:
        return tuple(place.display for place in self.places)


#: LED spacings that can be entered, in millimetres, and how fine the strip may be for them.
MIN_PITCH, MAX_PITCH = 1.0, 20.0
MAX_STEP = 16


def _steps(screen: Screen) -> List[int]:
    """How many columns of the ticker's strip a pixel of each display takes.

    Whole numbers in proportion to the LED spacing (5 and 8 for 2.5 and 4 mm), so that a
    display shows its own pixels unchanged at any position, and text covers the same
    distance on all. 1 for all when a spacing is missing, or they are the same.
    """
    pitches = [display.pitch_mm for display in screen.displays]
    known = [pitch for pitch in pitches if pitch]
    if screen.arrangement != CHAIN or len(known) < len(pitches) or len(set(known)) == 1:
        return [1] * len(pitches)
    smallest, best, least = min(known), [1] * len(known), math.inf
    for fine in range(1, MAX_STEP + 1):
        steps = [round(pitch / smallest * fine) for pitch in known]
        if max(steps) > MAX_STEP and fine > 1:
            break
        error = max(abs(step * smallest / (pitch * fine) - 1) for step, pitch in zip(steps, known))
        if error < least - 0.001:
            best, least = steps, error
        if error < 0.01:
            break
    return best


def pictures(screen: Screen) -> Tuple[Picture, ...]:
    """What is drawn for ``screen``, the first display's picture first.

    A mirror has one for every size of display. In a chain, neighbours of the same
    height and LED spacing share one as wide as all of them; the ticker then joins the pictures
    (src/vegas_mode/joined.py). Raises LayoutError when the displays don't fit
    together, ValueError when the size of one is missing.
    """
    found: Dict[Tuple[int, int], List[Place]] = {}
    run: List[Place] = []  # neighbours of the same height
    kind, run_left, left, wide_left = (0, 0), 0, 0, 0  # kind: height and step of the run

    def finish() -> None:
        if run:
            found.setdefault((left - run_left, kind[0]), []).extend(run)

    for display, step in zip(screen.displays, _steps(screen)):
        if not display.width or not display.height:
            raise ValueError(f"{display.label}: enter its width and height.")
        if screen.arrangement == MIRROR:
            found.setdefault((display.width, display.height), []).append(Place(display, 0, 0))
            continue
        if (display.height, step) != kind:
            finish()
            run, run_left, kind = [], left, (display.height, step)
        run.append(Place(display, left - run_left, wide_left, step))
        left += display.width
        wide_left += display.width * step
    finish()
    if max(left, *(width for width, _ in found)) > MAX_WIDTH:
        raise LayoutError(f"The displays are more than {MAX_WIDTH} pixels wide together.")
    return tuple(Picture(*size, tuple(places)) for size, places in found.items())


class Row(NamedTuple):
    """A band of the ticker's strip: plugins drawn at ``size``, each pixel ``step`` columns wide."""

    size: str
    height: int
    step: int


def rows(screen: Screen) -> Tuple[Row, ...]:
    """The bands of the strip for a chain, from the top: one for each size and LED spacing.
    Raises like pictures()."""
    return tuple(dict.fromkeys(Row(picture.size, picture.height, place.step)
                               for picture in pictures(screen) for place in picture.places))


def picture_here(screen: Screen) -> Picture:
    """The one this process draws (src/copies/identity.py).

    Raises like pictures(), and LayoutError in a copy for a size that is no longer needed.
    """
    found, size = pictures(screen), copy_size()
    if not size:
        return found[0]
    for picture in found:
        if picture.size == size:
            return picture
    raise LayoutError(f"Nothing is {size} any more. Restart the display.")


def for_form(config: Any) -> Dict[str, Any]:
    """``{displays, arrangement}`` as the Display tab lists them. Never raises:
    settings that can't be used have to be shown to be corrected."""
    try:
        displays, screens = _stored(config)
    except ValueError:
        displays, screens = _from_output(config, sizes=False)
    screen = screens[0] if isinstance(screens, list) and screens else {}
    screen = screen if isinstance(screen, Mapping) else {}
    ids = screen.get('displays')
    found = []
    for key in ids if isinstance(ids, list) else []:
        entry = displays.get(key) if isinstance(displays, Mapping) and isinstance(key, str) else None
        if isinstance(entry, Mapping):
            found.append({'id': key, **{k: entry[k] for k in _FIELDS if entry.get(k) is not None}})
    arrangement = screen.get('arrangement')
    return {'displays': found,
            'arrangement': arrangement if arrangement in ARRANGEMENTS else MIRROR}


_FIELDS = ('name', 'address', 'port', 'fps', 'width', 'height', 'device', 'panel', 'brightness',
           'pitch_mm')


def save_form(config: Dict[str, Any], displays: Any, arrangement: Any) -> None:
    """Store the Display tab's list, in its order. Raises ValueError, changing
    nothing, when an entry can't be used.

    A display keeps its id, and what else config.json says about it. Displays
    that were in no screen, and so not in the list, stay.
    """
    if isinstance(displays, str):
        try:
            displays = json.loads(displays)
        except (ValueError, RecursionError):
            displays = None
    if not isinstance(displays, list) or not all(isinstance(d, Mapping) for d in displays):
        raise ValueError("The list of displays can't be read.")
    if len(displays) > MAX_DISPLAYS:
        raise ValueError(f"There can be at most {MAX_DISPLAYS} displays.")
    if arrangement not in ARRANGEMENTS:
        raise ValueError(f"The arrangement {arrangement!r} is not one of: "
                         f"{', '.join(ARRANGEMENTS)}.")
    old, screens = config.get('displays'), config.get('screens')
    old = old if isinstance(old, Mapping) else {}
    if isinstance(screens, list) and len(screens) > 1:
        raise ValueError("config.json has more than one screen, which can't be changed here yet.")
    new: Dict[str, Any] = {}
    for number, entry in enumerate(displays, 1):
        wanted = entry.get('id')
        known = isinstance(wanted, str) and wanted in old and wanted not in new
        key = wanted if known else _new_id(entry.get('name'), {*old, *new})
        stored = old.get(key) if known else None
        kept = {k: v for k, v in (stored.items() if isinstance(stored, Mapping) else ())
                if k not in _FIELDS}
        given = {k: entry[k] for k in _FIELDS if entry.get(k) not in (None, '')}
        display = _display(key, given, number)
        new[key] = {
            **kept, 'name': display.name, 'address': display.address, 'port': display.port,
            'fps': display.fps, 'width': display.width, 'height': display.height,
            'device': display.device, 'panel': list(display.panel) if display.panel else None,
            'brightness': display.brightness if display.brightness != 100 else None,
            'pitch_mm': display.pitch_mm}
        new[key] = {k: v for k, v in new[key].items() if v is not None}
    before = screens[0] if isinstance(screens, list) and screens else {}
    before = before if isinstance(before, Mapping) else {}
    listed = before.get('displays')
    listed = listed if isinstance(listed, list) else []
    unused = {key: entry for key, entry in old.items() if key not in listed}
    config['displays'] = {**unused, **new}
    if not config['displays']:
        del config['displays']
    if new:
        config['screens'] = [{**before, 'id': before.get('id') or 'main',
                              'arrangement': arrangement, 'displays': list(new)}]
    else:
        config.pop('screens', None)
    display_section = config.get('display')
    output = display_section.get('output') if isinstance(display_section, Mapping) else None
    if isinstance(output, dict):
        for key in _OLD_KEYS:
            output.pop(key, None)


def set_brightness(config: Dict[str, Any], key: Any, value: Any) -> Optional[str]:
    """Change only the brightness of the display with the id ``key``. Returns a sentence
    for the user when that can't be done."""
    displays = config.get('displays')
    entry = displays.get(key) if isinstance(displays, dict) and isinstance(key, str) else None
    if not isinstance(entry, dict):
        return "That display isn't in the saved settings. Save first."
    brightness = whole_number(value, 1, 100)
    if brightness is None:
        return "The brightness has to be a whole number from 1 to 100."
    entry['brightness'] = brightness
    return None


def _new_id(name: Any, taken: Any) -> str:
    """An id from ``name``: readable in config.json, and never changed again."""
    text = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')[:30] if isinstance(name, str) else ''
    base = text or 'display'
    for number in range(1, 10_000):
        key = base if number == 1 and text else f'{base}-{number}'
        if key not in taken and key not in _RESERVED_IDS:
            return key
    raise ValueError("There are too many displays.")


def _display(key: str, entry: Any, number: int) -> Display:
    """One entry of ``displays``, the ``number``-th of its screen."""
    if not _ID.fullmatch(key) or key in _RESERVED_IDS:
        raise ValueError(f"{key!r} can't be the id of a display: use small letters, digits, "
                         "- and _.")
    if not isinstance(entry, Mapping):
        raise ValueError(f"Display {number} ({key}) has no settings.")
    name = entry.get('name')
    name = ' '.join(name.split())[:60] if isinstance(name, str) else ''
    address = entry.get('address')
    address = address.strip() if isinstance(address, str) else ''
    label = name or address or f'Display {number}'
    if not address:
        raise ValueError(f"{label}: enter its address.")
    if re.search(r'[\0\s/]', address):
        raise ValueError(f"{label}: {address!r} is not an address.")

    def number_of(field: str, what: str, high: int, default: Optional[int] = None) -> Optional[int]:
        if entry.get(field) is None:
            return default
        value = whole_number(entry[field], 1, high)
        if value is None:
            raise ValueError(f"{label}: the {what} has to be a whole number from 1 to {high}.")
        return value

    pitch = entry.get('pitch_mm')
    if pitch is not None:
        try:
            pitch = None if isinstance(pitch, bool) else float(pitch)
        except (TypeError, ValueError, OverflowError):
            pitch = None
        if pitch is None or not MIN_PITCH <= pitch <= MAX_PITCH:
            raise ValueError(f"{label}: the LED spacing has to be a number of millimetres from "
                             f"{MIN_PITCH:g} to {MAX_PITCH:g}, such as 2.5.")
    device, panel = entry.get('device'), entry.get('panel')
    sides = ([whole_number(side, 1, MAX_WIDTH) for side in panel]
             if isinstance(panel, (list, tuple)) and len(panel) == 2 else [None])
    return Display(
        id=key, name=name, address=address,
        port=number_of('port', 'port', 65535, DDP_PORT) or DDP_PORT,
        fps=number_of('fps', 'number of frames per second', MAX_FPS, DEFAULT_FPS) or DEFAULT_FPS,
        width=number_of('width', 'width', MAX_WIDTH),
        height=number_of('height', 'height', MAX_HEIGHT),
        device=device if isinstance(device, str) else '',
        panel=(sides[0], sides[1]) if len(sides) == 2 and sides[0] and sides[1] else None,
        brightness=number_of('brightness', 'brightness', 100, 100) or 100, pitch_mm=pitch)


def _stored(config: Any) -> Tuple[Any, Any]:
    config = config if isinstance(config, Mapping) else {}
    if 'screens' in config or 'displays' in config:
        return config.get('displays') or {}, config.get('screens') or []
    return _from_output(config)


def _from_output(config: Any, sizes: bool = True) -> Tuple[Dict[str, Any], List[Any]]:
    """``displays`` and ``screens`` as ``display.output`` had them, where
    ``display.hardware`` was the size of the whole picture."""
    display = config.get('display') if isinstance(config, Mapping) else None
    output = display.get('output') if isinstance(display, Mapping) else None
    if not isinstance(output, Mapping):
        return {}, []
    more = output.get('more_displays') or []
    if not isinstance(more, list) or not all(isinstance(one, Mapping) for one in more):
        more = []
    if not output.get('address') and not more:
        return {}, []
    entries = [output, *more]
    arrangement = output.get('arrangement') or 'same'
    if sizes and arrangement not in ('same', 'side_by_side'):
        raise ValueError(f"display.output.arrangement {arrangement!r} is not 'same' or "
                         "'side_by_side'.")
    chained = arrangement == 'side_by_side'
    widths: List[Any] = [None] * len(entries)
    height, panel = None, None
    if sizes:
        try:
            width, height = hardware_size(config)
        except TypeError as e:
            raise ValueError(f"display.hardware can't be used: {e}") from e
        hardware = display.get('hardware') if isinstance(display, Mapping) else None
        hardware = hardware if isinstance(hardware, Mapping) else {}
        if not compose_pixel_mapper_config(dict(hardware)):  # else it stands another way
            panel = [hardware.get('cols'), hardware.get('rows')]
        widths = [width] * len(entries)
        if chained and output.get('type') == 'network':
            widths = _shared(width, [one.get('width') for one in entries])
        elif chained:
            widths = [one.get('width') or width for one in entries]
    displays = {}
    for number, (entry, width) in enumerate(zip(entries, widths), 1):
        displays[f'display-{number}'] = {
            k: v for k, v in {'address': entry.get('address'), 'port': entry.get('port'),
                              'fps': entry.get('fps'), 'device': entry.get('device'),
                              'width': width, 'height': height, 'panel': panel}.items()
            if v is not None}
    return displays, [{'id': 'main', 'arrangement': CHAIN if chained else MIRROR,
                       'displays': list(displays)}]


def _shared(width: int, given: List[Any]) -> List[Any]:
    """Side by side, displays without a width of their own share what is left."""
    without = sum(part is None for part in given)
    left = width - sum(whole_number(part, 0) or 0 for part in given)
    if (without and (left < without or left % without)) or (not without and left):
        raise LayoutError(f"The displays side by side don't add up to the {width} pixels of the "
                          "picture. Enter the width of each.")
    return [left // without if part is None else part for part in given]
