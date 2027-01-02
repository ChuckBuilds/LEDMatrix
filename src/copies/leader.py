"""The leader's side: starts a copy for every other size and tells it what to show.

One line of JSON per message, over a socket pair.

To a copy: ``{"show": {...}}``, all of what the leader shows (see :meth:`Copies.show`),
``{"reload": plugin_id}``, and ``{"content": number, "plugin": id}``, which it answers
with ``{"content": number, "images": [...]}`` for a ticker across all sizes. From a copy: ``{"alive": true}`` every few seconds while
its render loop goes round, ``{"ready": true}`` once its plugins are loaded, and
``{"done": number}`` when its plugin has finished its cycle on that screen.
"""
import base64
import json
import os
import socket
import subprocess  # nosec B404 - this same program
import sys
import threading
import time
import zlib
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set

from PIL import Image

from src.copies.identity import COPY_ENV, FD_ENV
from src.logging_config import get_logger

logger = get_logger(__name__)

ROOT = Path(__file__).resolve().parents[2]
RESTART_SECONDS = 10.0
#: One after another, so that the next finds the data the last one downloaded.
READY_SECONDS = 180.0
SILENT_SECONDS = 90.0
#: How long to wait for a plugin's images, and for a copy that still owes earlier ones.
CONTENT_SECONDS = 10.0
OWING_SECONDS = 0.5
STOP_SECONDS = 5.0
#: The leader's alone: systemd's watchdog and the web interface's socket.
_NOT_PASSED_ON = ('NOTIFY_SOCKET', 'WATCHDOG_USEC', 'WATCHDOG_PID')


def pack_images(images: Sequence[Image.Image]) -> List[List[Any]]:
    return [[*image.size, base64.b64encode(
        zlib.compress(image.convert('RGB').tobytes(), 1)).decode('ascii')] for image in images]


def unpack_images(packed: Sequence[Sequence[Any]]) -> List[Image.Image]:
    return [Image.frombytes('RGB', (width, height), zlib.decompress(base64.b64decode(data)))
            for width, height, data in packed]


class Copy:
    """One process, and what it last said."""

    def __init__(self, size: str, arguments: Sequence[str] = ()) -> None:
        self.size = size
        self.done = 0
        self.ready = threading.Event()
        self.heard = time.monotonic()
        self._sending = threading.Lock()
        self._news = threading.Condition()  # the next three
        self._asked = 0
        self._answers: Dict[int, Optional[List[Any]]] = {}  # None: not here yet
        self._late = False  # it didn't answer in time, and hasn't answered since
        self._socket, theirs = socket.socketpair()
        environ = {k: v for k, v in os.environ.items() if k not in _NOT_PASSED_ON}
        environ.update({COPY_ENV: size, FD_ENV: str(theirs.fileno()),
                        'LEDMATRIX_CONTROL_SOCKET': 'off'})
        try:
            self.process = subprocess.Popen(  # nosec B603 - fixed argv, no shell  # nosemgrep
                [sys.executable, '-u', str(ROOT / 'run.py'), *arguments], cwd=os.getcwd(),
                env=environ, stdin=subprocess.DEVNULL, pass_fds=(theirs.fileno(),))
        except BaseException:
            self._socket.close()
            raise
        finally:
            theirs.close()
        threading.Thread(target=self._listen, name=f'copy-{size}', daemon=True).start()

    @property
    def running(self) -> bool:
        return self.process.poll() is None

    def send(self, message: Dict[str, Any]) -> None:
        """Never waits, as the render loop calls it. A copy that has stopped
        reading would miss this for good, so it is started afresh."""
        line = json.dumps(message).encode() + b'\n'
        with self._sending:
            try:
                sent = self._socket.send(line, socket.MSG_DONTWAIT)
            except OSError:
                sent = 0
        if sent != len(line):
            self.close()

    def ask(self, plugin_id: str) -> int:
        """Ask for a plugin's images; returns the number for collect() or discard()."""
        with self._news:
            self._asked += 1
            number = self._asked
            self._answers[number] = None
        self.send({'content': number, 'plugin': plugin_id})
        return number

    def collect(self, number: int) -> Optional[List[Image.Image]]:
        """The images asked for under ``number``; None if they don't come in time."""
        until = time.monotonic() + (OWING_SECONDS if self._late else CONTENT_SECONDS)
        with self._news:
            while self._answers.get(number) is None and self.running:
                left = until - time.monotonic()
                if left <= 0:
                    # Busy, with pip for example: don't hold up the ticker for long again.
                    self._late = True
                    break
                self._news.wait(min(left, 0.5))
            images = self._answers.pop(number, None)
        return None if images is None else unpack_images(images)

    def discard(self, number: int) -> None:
        """The answer isn't needed any more."""
        with self._news:
            self._answers.pop(number, None)

    def _answered(self, number: int, images: List[Any]) -> None:
        with self._news:
            self._late = False
            if number in self._answers:
                self._answers[number] = images
                self._news.notify_all()

    def _listen(self) -> None:
        try:
            with self._socket.makefile('rb') as lines:
                for line in lines:
                    message = json.loads(line)
                    self.heard = time.monotonic()
                    if 'done' in message:
                        self.done = max(self.done, int(message['done']))
                    if 'content' in message:
                        self._answered(message['content'], message['images'])
                    if message.get('ready'):
                        self.ready.set()
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            logger.debug("The connection to the copy for %s ended: %s", self.size, exc)

    def close(self) -> None:
        """Ask it to stop: it does when the connection ends."""
        with self._sending:
            try:
                self._socket.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def end(self, timeout: float = STOP_SECONDS) -> None:
        self.close()
        try:
            self.process.wait(timeout)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self._socket.close()


class Copies:
    """The copies for all sizes, each kept running by a thread of its own."""

    def __init__(self, sizes: Sequence[str], arguments: Sequence[str] = ()) -> None:
        self.sizes = tuple(sizes)
        self._arguments = tuple(arguments)
        self._running: Dict[str, Copy] = {}
        self._state: Dict[str, Any] = {'number': 0}
        self._lock = threading.Lock()  # _running and _state
        self._stopping = threading.Event()
        self._threads: List[threading.Thread] = []

    def start(self) -> None:
        logger.info("Drawing separately for displays of other sizes: %s", ', '.join(self.sizes))
        before: Optional[threading.Event] = None
        for size in self.sizes:
            started = threading.Event()
            thread = threading.Thread(target=self._keep_running, args=(size, before, started),
                                      name=f'copies-{size}', daemon=True)
            self._threads.append(thread)
            thread.start()
            before = started

    def _keep_running(self, size: str, before: Optional[threading.Event],
                      started: threading.Event) -> None:
        if before is not None:
            before.wait(READY_SECONDS)
        while not self._stopping.is_set():
            copy: Optional[Copy] = None
            try:
                copy = Copy(size, self._arguments)  # without the lock: the render loop needs it
                with self._lock:
                    self._running[size] = copy
                    copy.send({'show': self._state})
                self._watch(copy, started)
            except OSError as exc:
                logger.error("Could not start LEDMatrix for %s: %s", size, exc)
            finally:
                with self._lock:
                    self._running.pop(size, None)
                if copy is not None:
                    copy.end()
                started.set()
            if not self._stopping.is_set():
                logger.error("LEDMatrix for the displays of %s ended; starting it again in "
                             "%.0f seconds", size, RESTART_SECONDS)
                self._stopping.wait(RESTART_SECONDS)

    def _watch(self, copy: Copy, started: threading.Event) -> None:
        """Returns when ``copy`` has ended, hangs, or is to stop."""
        while copy.running and not self._stopping.wait(0.5):
            if copy.ready.is_set():
                started.set()
            if time.monotonic() - copy.heard > SILENT_SECONDS:
                logger.error("LEDMatrix for %s hangs", copy.size)
                return

    # -- from the render loop ----------------------------------------------

    def show(self, new_screen: bool = False, **state: Any) -> int:
        """Tell the copies what is shown, if that changed. Returns the screen's number.

        ``mode`` and ``plugin``; ``vegas`` for the ticker, which each runs itself;
        ``on`` and ``brightness``; ``on_demand``. ``joined``: the leader sends the ticker
        to the displays of all sizes, and the copies send nothing. ``new_screen`` starts the
        mode again even when it is the one already showing; the ticker taking over
        from a plugin is a new screen as well. Without a mode the displays are dark.
        """
        with self._lock:
            changed = {**self._state, **state}
            if changed.get('joined') and not (changed.get('vegas') and changed.get('on', True)):
                changed['joined'] = False
            if new_screen or (changed.get('vegas') and not self._state.get('vegas')):
                changed['number'] += 1
            if changed != self._state:
                self._state = changed
                for copy in self._running.values():
                    copy.send({'show': changed})
            return int(changed['number'])

    def ready(self) -> Set[str]:
        """The sizes whose copy is up."""
        with self._lock:
            return {size for size, copy in self._running.items() if copy.ready.is_set()}

    def content(self, plugin_id: str) -> Callable[..., Dict[str, List[Image.Image]]]:
        """Ask every copy that is up for a plugin's images. The function returned waits for
        them; those that don't come are left out. It has to be called: with False if they
        aren't needed after all."""
        with self._lock:
            copies = {size: copy for size, copy in self._running.items() if copy.ready.is_set()}
        numbers = {size: copy.ask(plugin_id) for size, copy in copies.items()}

        def collect(wanted: bool = True) -> Dict[str, List[Image.Image]]:
            found: Dict[str, List[Image.Image]] = {}
            for size, copy in copies.items():
                if not wanted:
                    copy.discard(numbers[size])
                    continue
                try:
                    images = copy.collect(numbers[size])
                except (ValueError, TypeError, zlib.error) as exc:
                    logger.warning("The images of %s for %s can't be read: %s",
                                   plugin_id, size, exc)
                    continue
                if images:
                    found[size] = images
                elif images is None:
                    logger.warning("[%s] No images for %s in time", plugin_id, size)
            return found

        return collect

    def reload(self, plugin_id: str) -> None:
        with self._lock:
            for copy in self._running.values():
                copy.send({'reload': plugin_id})

    def waiting(self) -> bool:
        """Whether any copy that is up has yet to finish the plugin's cycle."""
        with self._lock:
            return any(copy.ready.is_set() and copy.running and copy.done < self._state['number']
                       for copy in self._running.values())

    def stop(self) -> None:
        self._stopping.set()
        with self._lock:
            for copy in self._running.values():
                copy.close()
        for thread in self._threads:
            thread.join(STOP_SECONDS + 1)
