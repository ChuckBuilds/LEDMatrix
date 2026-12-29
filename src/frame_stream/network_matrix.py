"""A stand-in for ``RGBMatrix`` that sends each frame over the network.

``DisplayManager`` draws to it exactly as to a panel. ``SwapOnVSync`` paces the
render loop the way a panel's refresh does, at the configured frame rate, so
scrolling (whole pixels per frame) needs no special case.
"""

import json
import os
import socket
import tempfile
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image

from src.frame_stream.ddp import Packetizer, parse_status
from src.frame_stream.settings import NetworkOutput
from src.logging_config import get_logger

logger = get_logger(__name__)

#: A picture that doesn't change is sent again this often: the display then
#: knows the server is alive, and a lost picture is soon replaced.
RESEND_SECONDS = 1.0
#: How often to look the address up, when that worked and when it didn't.
LOOKUP_SECONDS = 300.0
STATUS_WRITE_SECONDS = 2.0
LOOKUP_RETRY_SECONDS = 5.0

#: What the web interface shows about the display: written here, read there.
STATUS_PATH = '/tmp/led_matrix_network_display.json'  # nosec B108


def write_status(status: Dict[str, Any], path: str = STATUS_PATH) -> None:
    """Replace the status file; a planted symlink is replaced, not followed."""
    try:
        fd, temporary = tempfile.mkstemp(dir=os.path.dirname(path), prefix='.led_net_')
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                json.dump(status, handle)
            os.chmod(temporary, 0o644)
            os.replace(temporary, path)
        except BaseException:
            os.unlink(temporary)
            raise
    except (OSError, ValueError, RecursionError) as exc:  # the last two: json
        logger.debug("Could not write %s: %s", path, exc)


class NetworkCanvas:
    """What ``CreateFrameCanvas`` returns: a picture waiting to be sent.

    Method names mirror the rgbmatrix API.
    """

    # pylint: disable=invalid-name
    def __init__(self, width: int, height: int) -> None:
        self.width = width
        self.height = height
        self.image = Image.new('RGB', (width, height))

    def SetImage(self, image: Image.Image, offset_x: int = 0, offset_y: int = 0,
                 *_args: Any, **_kwargs: Any) -> None:
        self.image.paste(image, (offset_x, offset_y))

    def SetPixel(self, x: int, y: int, red: int, green: int, blue: int) -> None:
        if 0 <= x < self.width and 0 <= y < self.height:
            self.image.putpixel((x, y), (red, green, blue))

    def Fill(self, red: int, green: int, blue: int) -> None:
        self.image.paste((red, green, blue), (0, 0, self.width, self.height))

    def Clear(self) -> None:
        self.Fill(0, 0, 0)


class NetworkMatrix:
    """Sends the picture to one network display.

    Sending never raises and never waits for the display: with the display or
    the network down, frames are dropped and the reason is logged once.
    """

    # pylint: disable=invalid-name
    def __init__(self, width: int, height: int, output: NetworkOutput,
                 brightness: int = 100) -> None:
        self.width = width
        self.height = height
        self._output = output
        self._period = 1.0 / output.fps
        self._packetizer = Packetizer(width, height)
        self._front = NetworkCanvas(width, height)
        self._lut: Optional[List[int]] = None
        self._brightness = 100
        self.brightness = brightness
        self._target: Optional[Tuple[str, int]] = None
        self._problem: Optional[str] = None
        self._answer: Optional[Dict[str, Any]] = None  # the display's last status
        self._answered_at: Optional[float] = None  # time.time()
        self._status_written = 0.0
        self._presented = time.monotonic()
        self._last_sent = 0.0
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # A full send buffer drops packets rather than stalling the render loop.
        self._socket.setblocking(False)
        self._lock = threading.Lock()  # the front canvas, numbering and socket
        self._closing = threading.Event()
        self._thread = threading.Thread(
            target=self._keep_alive, name='network-display', daemon=True)
        self._thread.start()
        threading.Thread(target=self._keep_looking_up,
                         name='network-display-lookup', daemon=True).start()

    @property
    def brightness(self) -> int:
        return self._brightness

    @brightness.setter
    def brightness(self, value: int) -> None:
        # DDP carries no brightness, so it is applied to the pixels -- which is
        # also what the rgbmatrix library does, before its colour curve.
        self._brightness = max(0, min(100, int(value)))
        self._lut = (None if self._brightness == 100 else
                     [round(level * self._brightness / 100) for level in range(256)] * 3)

    def CreateFrameCanvas(self) -> NetworkCanvas:
        return NetworkCanvas(self.width, self.height)

    def SwapOnVSync(self, canvas: NetworkCanvas, framerate_fraction: int = 1) -> NetworkCanvas:
        """Send ``canvas`` once the previous frame has had its time.

        Waits ``framerate_fraction`` frame periods from the previous frame, as
        a panel would, and returns the canvas now free to draw on.
        """
        due = self._presented + max(1, framerate_fraction) * self._period
        now = time.monotonic()
        if now < due:
            time.sleep(due - now)
            self._presented = due
        elif now < due + self._period:
            self._presented = due  # a little late: keep the rhythm
        else:
            self._presented = now
        with self._lock:
            previous, self._front = self._front, canvas
            self._send()
        return previous

    # Drawing straight on the panel. Shown at the next resend, unless a frame
    # is swapped in first: DisplayManager.clear() is always followed by one,
    # and sending the black in between would flash.
    def SetImage(self, *args: Any, **kwargs: Any) -> None:
        with self._lock:
            self._front.SetImage(*args, **kwargs)

    def SetPixel(self, *args: Any) -> None:
        with self._lock:
            self._front.SetPixel(*args)

    def Fill(self, red: int, green: int, blue: int) -> None:
        with self._lock:
            self._front.Fill(red, green, blue)

    def Clear(self) -> None:
        self.Fill(0, 0, 0)

    def close(self) -> None:
        """Send the picture as it stands and stop. Safe to call twice."""
        if self._closing.is_set():
            return
        self._closing.set()
        with self._lock:
            self._send()
            self._socket.close()

    def _send(self) -> None:
        """Send the front canvas; the caller holds the lock."""
        self._last_sent = time.monotonic()
        if self._target is None:
            return  # not looked up yet, or the lookup failed (already logged)
        image = self._front.image
        lut = self._lut  # read once: the setter runs on another thread
        if lut is not None:
            image = image.point(lut)
        try:
            for packet in self._packetizer.packets(image.tobytes()):
                self._socket.sendto(packet, self._target)
        except BlockingIOError:
            return
        except OSError as exc:
            self._report(f"could not send: {exc}")
            return
        self._report(None)

    def _report(self, problem: Optional[str]) -> None:
        """Log a problem when it starts and when it is over, not every frame."""
        if problem == self._problem:
            return
        if problem:
            logger.warning("Network display %s: %s", self._output.address, problem)
        elif self._problem:
            logger.info("Network display %s: sending again", self._output.address)
        self._problem = problem

    def _read_answers(self) -> None:
        """Take in what the display says about itself; the caller holds the lock.

        Our own receiver answers every few seconds. WLED doesn't, so silence
        is not a fault.
        """
        for _ in range(20):
            try:
                raw, sender = self._socket.recvfrom(2048)
            except BlockingIOError:
                return
            except OSError:
                continue  # an earlier packet was refused: nothing listens there
            status = parse_status(raw)
            if status is None or self._target is None or sender[0] != self._target[0]:
                continue
            size = (status.get('width'), status.get('height'))
            before = self._answer and (self._answer.get('width'), self._answer.get('height'))
            if size != before:
                if size == (self.width, self.height):
                    logger.info("Network display %s answered: %sx%s at %s Hz",
                                self._output.address, *size, status.get('refresh_hz'))
                else:
                    logger.warning(
                        "Network display %s is %sx%s but the picture is %dx%d: make "
                        "rows, cols, chain length and orientation the same on both",
                        self._output.address, *size, self.width, self.height)
            self._answer, self._answered_at = status, time.time()

    def _write_status(self) -> None:
        now = time.monotonic()
        if now - self._status_written < STATUS_WRITE_SECONDS:
            return
        self._status_written = now
        write_status({
            'address': self._output.address, 'port': self._output.port,
            'fps': self._output.fps, 'width': self.width, 'height': self.height,
            'problem': self._problem, 'written_at': time.time(),
            'answered_at': self._answered_at, 'display': self._answer})

    def _keep_alive(self) -> None:
        """Resend a picture that isn't changing."""
        while True:
            with self._lock:
                if self._closing.is_set():
                    return
                self._read_answers()
                wait = self._last_sent + RESEND_SECONDS - time.monotonic()
                if wait <= 0:
                    self._send()
                    wait = RESEND_SECONDS
            self._write_status()
            self._closing.wait(wait)

    def _keep_looking_up(self) -> None:
        """Keep the address current.

        On a thread of its own because one lookup can take many seconds, and
        neither the render loop nor the resends can wait for it.
        """
        while not self._closing.is_set():
            found = self._look_up()
            self._closing.wait(LOOKUP_SECONDS if found else LOOKUP_RETRY_SECONDS)

    def _look_up(self) -> bool:
        try:
            address = socket.gethostbyname(self._output.address)
        except (OSError, UnicodeError) as exc:
            with self._lock:
                if self._target is None and not self._closing.is_set():
                    self._report(f"could not look up the address: {exc}")
            return False
        with self._lock:
            if self._closing.is_set():
                return True
            first, self._target = self._target is None, (address, self._output.port)
            if first:
                self._send()
        return True
