"""The devices a picture can be sent to, and settings each one starts well with.

To add one, add a line to DEVICES. Values someone has seen working on the real
device are TESTED; anything else is EXPECTED to work, and the web interface says
so. They are starting points: every setting can still be changed.
"""
import re
from typing import Any, Dict, NamedTuple, Optional

from src.pi5_matrix_support import MODEL_PATH

TESTED = 'tested'
EXPECTED = 'expected'


class Device(NamedTuple):
    id: str
    name: str
    #: Frames sent per second, and the most that is known to be of use.
    fps: int
    max_fps: int
    support: str
    #: Most pixels a scroll may move per frame; None leaves it to LEDMatrix.
    scroll_step: Optional[int] = None
    note: str = ''
    #: Its setup guide, in docs/.
    guide: str = 'NETWORK_DISPLAY.md'


_PI = 'Install LEDMatrix there as display-only.'

DEVICES = (
    Device('esp32-s3-waveshare', 'ESP32-S3: Waveshare RGB-Matrix, with WLED', 21, 50, TESTED, 1,
           'Up to 4 panels. Scrolling is easiest to read slowly on this board.', 'WLED.md'),
    Device('esp32-s3-wled', 'ESP32-S3: another board with WLED', 21, 50, EXPECTED, 1,
           'Up to 4 panels, on a board whose HUB75 connector WLED supports.', 'WLED.md'),
    Device('pi-zero', 'Raspberry Pi Zero or Zero W', 30, 30, TESTED, 1,
           _PI + ' It has one processor core, so more frames per second make it drop some.'),
    Device('pi-zero-2', 'Raspberry Pi Zero 2 W', 50, 120, EXPECTED, None, _PI),
    Device('pi-2', 'Raspberry Pi 2', 50, 120, EXPECTED, None, _PI),
    Device('pi-3', 'Raspberry Pi 3', 100, 120, EXPECTED, None, _PI),
    Device('pi-4', 'Raspberry Pi 4', 100, 120, TESTED, None, _PI),
    Device('pi-5', 'Raspberry Pi 5', 100, 120, EXPECTED, None, _PI),
)
BY_ID: Dict[str, Device] = {device.id: device for device in DEVICES}


#: The usual ``gpio_slowdown`` per board: the starting points the Display tab gives.
USUAL_SLOWDOWN = {'pi-zero': (0, 1), 'pi-zero-2': (1, 3), 'pi-2': (1, 3), 'pi-3': (1, 3),
                  'pi-4': (2, 4), 'pi-5': (1, 3)}


def this_board() -> Dict[str, Any]:
    """What the Display tab can say about the Pi it runs on; {} when it is none."""
    model = board_model()
    device = raspberry_pi(model)
    if not device:
        return {}
    low, high = USUAL_SLOWDOWN[device]
    return {'id': device, 'model': model.split(' Rev ')[0], 'low': low, 'high': high}


def running_wled(board: Any) -> str:
    """The id of the device WLED's release name says it runs on, or ''."""
    name = board.lower() if isinstance(board, str) else ''
    if 's3' not in name or 'hub75' not in name:
        return ''
    return 'esp32-s3-waveshare' if 'waveshare' in name else 'esp32-s3-wled'


def board_model() -> str:
    """What this board calls itself, or ''."""
    try:
        with open(MODEL_PATH, 'rb') as file:
            return file.read(100).decode('utf-8', 'replace').strip('\0 \n')
    except OSError:
        return ''


def raspberry_pi(model: Any) -> str:
    """The id of the device a board_model() is, or ''."""
    match = re.match(r'Raspberry Pi (?:Compute Module )?(Zero 2|Zero|[2-5])(?:00)?\b',
                     model if isinstance(model, str) else '')
    return 'pi-' + match[1].lower().replace(' ', '-') if match else ''


def find(value: Any) -> Optional[Device]:
    """The device with this id, or None for another one."""
    return BY_ID.get(value) if isinstance(value, str) else None
