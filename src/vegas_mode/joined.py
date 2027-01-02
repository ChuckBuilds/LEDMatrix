"""One ticker across displays of different heights, side by side.

Every height has plugins of its own, in a process of its own (src/copies), since a
plugin draws for one size. The leader runs the ticker for all: it asks the others for a
plugin's images and puts the versions of each one above the other in one image, as wide
as the widest, starting at the same place. Everything after that, the strip, its speed
and its position, is the ticker of a display as high as all of them together, so the
displays can't drift apart. Each then gets its part (``wide`` in
frame_stream/settings.py):

    picture 1   |  game on 32 rows |gap |  next ...
    picture 2   |  game on 48 rows      |  next ...
"""
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from PIL import Image

from src.logging_config import get_logger
from src.vegas_mode.render_pipeline import join_plugin_rows

logger = get_logger(__name__)

Images = List[Image.Image]
#: Asks the other processes for a plugin's images. The function it returns waits for
#: them and returns those that came in time, by size; called with False, it forgets them.
Ask = Callable[[str], Callable[..., Dict[str, Images]]]


def stack(versions: Sequence[Optional[Images]], heights: Sequence[int], config: Any) -> Images:
    """``versions`` of a plugin's images, one for each height (None: missing, left
    black), as images with all of them one above the other.

    Item by item if each version has as many, so that they stay in step. Otherwise the
    plugin's items count as one.
    """
    if len({len(images) for images in versions if images}) > 1:
        versions = [[join_plugin_rows(images, config)[0]] if images else None
                    for images in versions]
    stacked = []
    for item in range(max((len(images) for images in versions if images), default=0)):
        width = max(images[item].width for images in versions if images)
        both, top = Image.new('RGB', (width, sum(heights))), 0
        for images, height in zip(versions, heights):
            if images:
                both.paste(images[item], (0, top))
            top += height
        stacked.append(both)
    return stacked


class JoinedTicker:
    """What makes the ticker of this process one for all heights."""

    def __init__(self, sizes: Sequence[str], size: Tuple[int, int], display_manager: Any,
                 ask: Ask, ready: Callable[[], Set[str]], started: Callable[[], None]) -> None:
        """``sizes`` of the pictures, this process's first; ``size`` of the whole strip's
        window; ``ready`` says which other sizes can be asked; ``started`` is called with the first frame that goes to all."""
        self.sizes = tuple(sizes)
        self.heights = [int(one.split('x')[1]) for one in sizes]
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
        found = {**others(), self.sizes[0]: mine}
        waited = time.monotonic() - began
        if waited > 1.0:
            logger.info("[%s] Waited %.1f s for displays of other sizes", plugin_id, waited)
        return stack([found.get(size) for size in self.sizes], self.heights, config)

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
