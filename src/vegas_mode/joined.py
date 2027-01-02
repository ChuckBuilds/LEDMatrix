"""One ticker across displays of different heights or LED spacings, side by side.

Every height has plugins of its own, in a process of its own (src/copies), since a
plugin draws for one size. The leader runs the ticker for all: it asks the others for a
plugin's images and puts the versions of each one above the other in one image, as wide
as the widest, starting at the same place. Everything after that, the strip, its speed
and its position, is the ticker of a display as high as all of them together, so the
displays can't drift apart. Each then gets its part (``wide`` in
frame_stream/settings.py):

    picture 1   |  game on 32 rows |gap |  next ...
    picture 2   |  game on 48 rows      |  next ...

Text has to cover the same distance on every display, not the same number of pixels. So a
pixel takes more columns of the strip where the LEDs are further apart (``step`` in
src/display_layout.py), and each display is sent one of each of those.
"""
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from PIL import Image

from src.display_layout import Row
from src.logging_config import get_logger
from src.vegas_mode.render_pipeline import join_plugin_rows

logger = get_logger(__name__)

Images = List[Image.Image]
#: Asks the other processes for a plugin's images. The function it returns waits for
#: them and returns those that came in time, by size; called with False, it forgets them.
Ask = Callable[[str], Callable[..., Dict[str, Images]]]


def stack(versions: Sequence[Optional[Images]], rows: Sequence[Row], config: Any) -> Images:
    """``versions`` of a plugin's images, one for each of ``rows`` (None: missing, left
    black), as images with all of them one above the other.

    Item by item if each version has as many, so that they stay in step. Otherwise the
    plugin's items count as one.
    """
    if len({len(images) for images in versions if images}) > 1:
        versions = [[join_plugin_rows(images, config)[0]] if images else None
                    for images in versions]
    stacked = []
    for item in range(max((len(images) for images in versions if images), default=0)):
        width = max(images[item].width * row.step for images, row in zip(versions, rows) if images)
        both, top = Image.new('RGB', (width, sum(row.height for row in rows))), 0
        for images, row in zip(versions, rows):
            if images:
                image = images[item]
                if row.step > 1:
                    image = image.resize((image.width * row.step, image.height),
                                         Image.Resampling.NEAREST)
                both.paste(image, (0, top))
            top += row.height
        stacked.append(both)
    return stacked


class JoinedTicker:
    """What makes the ticker of this process one for all heights."""

    def __init__(self, rows: Sequence[Row], size: Tuple[int, int], display_manager: Any,
                 ask: Ask, ready: Callable[[], Set[str]], started: Callable[[], None]) -> None:
        """``rows`` of the strip, one of this process's size first; ``size`` of its
        window; ``ready`` says which other sizes can be asked; ``started`` is called with the first frame that goes to all."""
        self.rows = tuple(rows)
        #: Speed and gaps are in the pixels of the display with the closest LEDs.
        self.step = min(row.step for row in rows)
        self.width, self.height = size
        self._display_manager = display_manager
        self._ask = ask
        self._ready = ready
        self._started = started
        self._strip_has: Set[str] = set()  # the sizes that were ready for it
        self._next_look = 0.0
        self.running = False

    def begin(self) -> None:
        """A strip is about to be made."""
        self._strip_has = self._ready()

    def lacks_a_size(self) -> bool:
        """Whether a size has come up that the strip is black for: another process starts
        later than this one, or again. Cheap enough for every frame."""
        now = time.monotonic()
        if now < self._next_look:
            return False
        self._next_look = now + 0.5
        ready = self._ready()
        self._strip_has &= ready
        return bool(ready - self._strip_has)

    def content(self, plugin_id: str, config: Any,
                own: Callable[[], Optional[Images]]) -> Optional[Images]:
        """The plugin's images at every height. ``own`` draws those of this process."""
        others = self._ask(plugin_id)  # they draw at the same time
        try:
            mine = own()
        except BaseException:
            others(False)
            raise
        if not mine:
            others(False)
            return mine  # nothing to show, or not now
        began = time.monotonic()
        found = {**others(), self.rows[0].size: mine}
        waited = time.monotonic() - began
        if waited > 1.0:
            logger.info("[%s] Waited %.1f s for displays of other sizes", plugin_id, waited)
        return stack([found.get(row.size) for row in self.rows], self.rows, config)

    def show(self, frame: Image.Image) -> None:
        self._display_manager.show_wide(frame)
        if not self.running:
            self.running = True
            self._started()

    def stop(self) -> None:
        """The others show something by themselves again."""
        if self.running:
            self.running = False
            self._display_manager.end_wide()
