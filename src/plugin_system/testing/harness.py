"""
Plugin safety harness.

Renders a plugin across every declared screen (mode) and every supported matrix
size, capturing crashes and overflow. Used by scripts/check_plugin.py and the
pytest matrix test to guarantee a plugin change doesn't break a screen at a size
the author didn't try.

The render flow mirrors scripts/render_plugin.py (same PluginLoader call), but
this module adds: multi-size iteration, per-mode rendering, overflow detection
via BoundsCheckingDisplayManager, and golden-image comparison.
"""

import contextlib
import http.client
import inspect
import time
from datetime import timedelta
import socket
import ssl
import urllib.error
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageChops

from src.logging_config import get_logger
from .bounds_display_manager import BoundsCheckingDisplayManager
from .loading import build_config, load_manifest
from .sizes import DEFAULT_TEST_SIZES, safe_mode_filename, size_label

logger = get_logger("[Plugin Harness]")


def _tolerated_update_errors() -> Tuple[type, ...]:
    """Exception types from update() we treat as a tolerated no-connectivity
    failure (expected in CI / headless dev) rather than a real plugin bug.

    Anything NOT in this set is a genuine regression — a plugin that lets a
    non-network exception escape update() should fail the harness, not pass
    green because display() happened to survive.
    """
    types: List[type] = [
        ConnectionError, TimeoutError,        # builtins
        socket.gaierror, socket.timeout,      # DNS / socket timeouts
        ssl.SSLError,
        urllib.error.URLError,
        http.client.HTTPException,
    ]
    try:  # requests is optional; cover its whole error tree when present
        import requests
        types.append(requests.exceptions.RequestException)
    except ImportError:  # pragma: no cover - requests not installed
        logger.debug("requests not installed; its connectivity errors won't be specifically tolerated")
    return tuple(types)


_TOLERATED_UPDATE_ERRORS = _tolerated_update_errors()


@dataclass
class RenderResult:
    """Outcome of rendering one (size, mode) of a plugin."""
    plugin_id: str
    width: int
    height: int
    mode: str
    image: Optional[Image.Image] = None
    error: Optional[str] = None          # fatal: load/display crash, or a non-network update() error
    update_error: Optional[str] = None   # tolerated: connectivity error from update() (no network in CI)
    overflow: Optional[Tuple[int, int, int, int]] = None  # bbox past the panel
    # golden comparison (populated only when a golden was provided)
    golden_checked: bool = False
    golden_ok: Optional[bool] = None
    golden_diff_pixels: int = 0
    golden_max_delta: int = 0
    # what display() handed back; the controller skips a mode only on False
    display_returned: Any = None
    # empty-frame check: rendered nothing while not reporting "no content"
    empty_claimed: Optional[bool] = None   # True when that happened
    empty_ok: Optional[bool] = None        # False only in strict mode
    # fill / scale-up check (populated only for sizes >= 2x the design size)
    fill_checked: bool = False
    fill_ok: Optional[bool] = None       # False only in strict mode
    fill_extent: Optional[Tuple[float, float]] = None  # (extent_x, extent_y)
    # warnings worth printing that do not fail the result
    notes: List[str] = field(default_factory=list)

    @property
    def size_label(self) -> str:
        return size_label(self.width, self.height)

    @property
    def ok(self) -> bool:
        """Phase-1 pass: rendered without crashing and without overflow, and if a
        golden was checked it matched."""
        if self.error is not None or self.overflow is not None:
            return False
        if self.golden_checked and self.golden_ok is False:
            return False
        if self.fill_ok is False:
            return False
        if self.empty_ok is False:
            return False
        return True


def list_modes(plugin_instance: Any, manifest: Dict[str, Any], plugin_id: str) -> List[str]:
    """Enumerate a plugin's screens: instance.modes wins, then manifest
    display_modes, then the plugin id as a single mode."""
    modes = getattr(plugin_instance, "modes", None)
    if modes:
        return [str(m) for m in modes]
    declared = manifest.get("display_modes")
    if declared:
        return [str(m) for m in declared]
    return [plugin_id]


def _instantiate(plugin_id: str, manifest: Dict[str, Any], plugin_dir: Path,
                 config: Dict[str, Any], mock_data: Dict[str, Any],
                 display_manager: Any, cache_manager: Any = None) -> Any:
    """Load and construct a plugin instance with mocked managers.

    Pass ``cache_manager`` to share one cache across the renders of a plugin.
    Building a fresh one per (size, mode) made every render a cold start, so a
    plugin that fetches per game or per player re-fetched everything N times --
    baseball-scoreboard took 840s for nine renders where ~72s was the arithmetic
    -- and the cache-hit path, which is what a running rig executes almost
    always, was never exercised.
    """
    from src.plugin_system.plugin_loader import PluginLoader
    from src.plugin_system.testing import MockCacheManager, MockPluginManager

    if cache_manager is None:
        cache_manager = MockCacheManager()
        for key, value in (mock_data or {}).items():
            cache_manager.set(key, value)

    loader = PluginLoader()
    plugin_instance, _module = loader.load_plugin(
        plugin_id=plugin_id,
        manifest=manifest,
        plugin_dir=plugin_dir,
        config=config,
        display_manager=display_manager,
        cache_manager=cache_manager,
        plugin_manager=MockPluginManager(),
        install_deps=False,
    )
    return plugin_instance


def _render_mode(plugin_instance: Any, mode: str) -> Any:
    """Render a specific screen. Prefer an explicit display_mode kwarg; otherwise
    drive the plugin's internal mode state machine (first display() call renders
    modes[current_mode_index] when current_display_mode is None).

    Returns whatever display() returned. The display controller skips a mode
    whose display() returns False, so that value decides whether an empty mode
    is rotated past or sat on -- which makes it worth reporting rather than
    discarding."""
    sig = inspect.signature(plugin_instance.display)
    if "display_mode" in sig.parameters:
        return plugin_instance.display(force_clear=True, display_mode=mode)

    modes = getattr(plugin_instance, "modes", None)
    if modes and mode in modes:
        plugin_instance.current_mode_index = list(modes).index(mode)
    if hasattr(plugin_instance, "current_display_mode"):
        plugin_instance.current_display_mode = None
    return plugin_instance.display(force_clear=False)


# How many extra frames to drive before believing a mode really draws nothing.
# A scroll starts with its content off-panel, so frame 1 is legitimately blank;
# measured across the fleet, content appears by frame 2-4 (f1-scoreboard),
# frame 4 (ledmatrix-elections) and frame 38 at 64px (ledmatrix-leaderboard).
EMPTY_RECHECK_FRAMES = 48
# Seconds to advance the clock between those frames. Scroll position is usually
# driven by elapsed time, which a frozen clock never provides.
EMPTY_RECHECK_STEP = 0.05


def _has_content(image) -> bool:
    """True when any pixel is lit above the threshold."""
    if image is None:
        return False
    return image.convert("L").point(
        lambda p: 255 if p > _LIT_THRESHOLD else 0).getbbox() is not None


def _render_mode_again(plugin_instance: Any, mode: str) -> Any:
    """Draw one more frame WITHOUT force_clear.

    _render_mode passes force_clear=True, which for a scrolling plugin means
    "reset the scroll to the start" -- so repeating it would redraw frame 1 for
    ever. The re-check needs the plugin to advance.
    """
    sig = inspect.signature(plugin_instance.display)
    if "display_mode" in sig.parameters:
        return plugin_instance.display(force_clear=False, display_mode=mode)
    return plugin_instance.display(force_clear=False)


def _settle_empty_frame(inst, mode, dm, result, freezer) -> None:
    """Give an apparently-empty mode a few frames to draw before believing it.

    One frame is not evidence: a scroll's first frame is its blank scroll-in
    buffer. Without this, every scrolling plugin was warned about -- 60 of 76
    warnings on a 44-plugin rig were false, which is the rate at which people
    stop reading a warning.
    """
    if result.error is not None or result.display_returned is False:
        return
    if _has_content(result.image):
        return
    # The frozen clock is shared by every render in the matrix, so any time this
    # probe borrows has to be given back -- otherwise a mode that scrolls in
    # leaves the clock advanced and every later mode renders at the wrong
    # instant, drifting its golden. Seen as 5 spurious f1_upcoming drifts.
    resume_at = None
    if freezer is not None:
        try:
            resume_at = freezer()
        except (AttributeError, TypeError, ValueError):
            # Not a freezegun factory, or a version whose factory is not
            # callable. Only used to restore the clock, never load-bearing.
            resume_at = None
    try:
        _settle_loop(inst, mode, dm, result, freezer)
    finally:
        if resume_at is not None:
            try:
                freezer.move_to(resume_at)
            except (AttributeError, TypeError, ValueError):
                pass


def _settle_loop(inst, mode, dm, result, freezer) -> None:
    tick = getattr(freezer, "tick", None) if freezer is not None else None
    for _ in range(EMPTY_RECHECK_FRAMES):
        if tick is not None:
            # timedelta rather than a bare float: freezegun has accepted a
            # number only since 1.x, and a stale pin would raise here.
            try:
                tick(timedelta(seconds=EMPTY_RECHECK_STEP))
            except (AttributeError, TypeError, ValueError):
                # Pacing is best-effort; a freezegun that will not take a
                # timedelta just means this probe runs without advancing time.
                pass
        else:
            # No frozen clock, so the real one has to do the advancing. Without
            # this the 48 frames run in microseconds, elapsed time stays ~0, and
            # a scroll driven by elapsed time never moves -- which is exactly
            # the plugin this check is trying not to slander.
            time.sleep(EMPTY_RECHECK_STEP)
        try:
            result.display_returned = _render_mode_again(inst, mode)
        except Exception as e:  # noqa: BLE001
            # Deliberately broad: this calls a plugin's display(), which can
            # raise anything. Recorded rather than swallowed -- a mode that
            # renders one good frame and then crashes on the next is broken,
            # and returning silently here reported it as passing. The frame
            # already captured stays on the result so the failure is still
            # inspectable.
            result.error = repr(e)
            return
        image = dm.get_image()
        if _has_content(image):
            result.image = image
            result.overflow = dm.check_overflow()
            return


def _freeze(freeze_time: Optional[str]):
    """Context manager that freezes wall-clock time when freeze_time is given,
    so time-dependent plugins (clocks, countdowns) render deterministic goldens."""
    if not freeze_time:
        return contextlib.nullcontext()
    try:
        from freezegun import freeze_time as _ft
    except ImportError as e:  # pragma: no cover - only hit without the dep
        raise RuntimeError(
            "freeze_time requires the 'freezegun' package (pip install freezegun)"
        ) from e
    return _ft(freeze_time)


def render_plugin_matrix(
    plugin_id: str,
    plugin_dir: Path,
    config: Optional[Dict[str, Any]] = None,
    mock_data: Optional[Dict[str, Any]] = None,
    sizes: Optional[List[Tuple[int, int]]] = None,
    run_update: bool = True,
    freeze_time: Optional[str] = None,
) -> List[RenderResult]:
    """Render every (size, mode) combination for a plugin.

    Returns a flat list of RenderResult. A fresh plugin instance is built per
    (size, mode) so state never leaks between screens. Pass freeze_time (e.g.
    "2025-08-01 15:25:00") to make time-dependent plugins reproducible.
    """
    plugin_dir = Path(plugin_dir)
    manifest = load_manifest(plugin_dir)
    # Start from config_schema.json defaults so the plugin behaves like a real
    # install; explicit caller config still wins over a schema default.
    config = build_config(plugin_dir, config)
    sizes = sizes or DEFAULT_TEST_SIZES
    results: List[RenderResult] = []

    # The largest panel in this run. Every (smaller) canvas is padded out to it
    # so a coordinate meant for the biggest configuration is still caught when
    # rendering a smaller one, instead of being clipped into a false pass.
    extent = (max(w for w, _ in sizes), max(h for _, h in sizes))

    # One cache for the whole matrix: see _instantiate. The display manager
    # stays per-render (the bounds checking depends on that); only fetched data
    # is shared.
    from src.plugin_system.testing import MockCacheManager
    cache_manager = MockCacheManager()
    for key, value in (mock_data or {}).items():
        cache_manager.set(key, value)

    with _freeze(freeze_time) as freezer:
        for width, height in sizes:
            results.extend(_render_size(
                plugin_id, manifest, plugin_dir, config, mock_data or {},
                width, height, run_update, extent, cache_manager, freezer,
            ))

    return results


def _render_size(plugin_id, manifest, plugin_dir, config, mock_data,
                 width, height, run_update, extent,
                 cache_manager=None, freezer=None) -> List[RenderResult]:
    """Render every mode at one size. A fresh instance per mode avoids state leaks."""
    results: List[RenderResult] = []

    # Discover modes once per size (instance build can depend on config).
    try:
        probe_dm = BoundsCheckingDisplayManager(width=width, height=height, overflow_extent=extent)
        probe = _instantiate(plugin_id, manifest, plugin_dir, config, mock_data, probe_dm,
                             cache_manager)
        modes = list_modes(probe, manifest, plugin_id)
    except Exception as e:  # noqa: BLE001 — surface any load failure as a result
        return [RenderResult(plugin_id, width, height, "<load>", error=repr(e))]

    for mode in modes:
        result = RenderResult(plugin_id, width, height, mode)
        dm = BoundsCheckingDisplayManager(width=width, height=height, overflow_extent=extent)
        try:
            inst = _instantiate(plugin_id, manifest, plugin_dir, config, mock_data, dm,
                                cache_manager)
            if run_update:
                try:
                    inst.update()
                except _TOLERATED_UPDATE_ERRORS as e:
                    # Expected when CI / headless dev has no network: record it
                    # (surfaced in the report) but don't fail the run.
                    result.update_error = repr(e)
                    logger.debug("update() connectivity error for %s [%s]: %s", plugin_id, mode, e)
                except Exception as e:  # noqa: BLE001 — a non-network update() failure is a real bug
                    # A regression in update() must not pass green just because
                    # display() survives, so treat it as a failure of this render.
                    result.error = repr(e)
                    logger.warning("update() raised a non-connectivity error for %s [%s]: %s",
                                   plugin_id, mode, e)
            if result.error is None:
                result.display_returned = _render_mode(inst, mode)
                result.image = dm.get_image()
                result.overflow = dm.check_overflow()
                # A blank first frame is not proof of a blank mode; see
                # _settle_empty_frame.
                _settle_empty_frame(inst, mode, dm, result, freezer)
        except Exception as e:  # noqa: BLE001 — a display crash is a real failure
            result.error = repr(e)
        results.append(result)

    return results


# ---------------------------------------------------------------------------
# Golden-image comparison
# ---------------------------------------------------------------------------

def compare_images(rendered: Image.Image, golden: Image.Image,
                   max_delta: int = 0, max_diff_pixels: int = 0) -> Tuple[bool, int, int]:
    """Compare two images. Returns (ok, diff_pixel_count, max_per_channel_delta).

    Tolerances default to exact match; bump them only to absorb known platform
    anti-aliasing noise (requires a pinned Pillow + bundled fonts for stability).
    """
    if rendered.size != golden.size:
        return False, rendered.size[0] * rendered.size[1], 255
    a = rendered.convert("RGB")
    b = golden.convert("RGB")
    diff = ImageChops.difference(a, b)
    bbox = diff.getbbox()
    if bbox is None:
        return True, 0, 0
    # Count pixels whose largest per-channel delta exceeds the allowed tolerance,
    # and track the worst delta seen (for reporting).
    diff_pixels = 0
    observed_max = 0
    for px in diff.crop(bbox).getdata():
        m = max(px) if isinstance(px, tuple) else px
        if m > observed_max:
            observed_max = m
        if m > max_delta:
            diff_pixels += 1
    # Pass when the number of out-of-tolerance pixels is within budget.
    ok = diff_pixels <= max_diff_pixels
    return ok, diff_pixels, observed_max


def golden_path(golden_dir: Path, width: int, height: int, mode: str) -> Path:
    """Location of a golden image: <golden_dir>/<WxH>/<mode>.png.

    The mode is sanitized to a safe basename so a mode name with '/' or '..'
    can't read or write outside the golden directory.
    """
    return Path(golden_dir) / size_label(width, height) / f"{safe_mode_filename(mode)}.png"


def compare_to_goldens(results: List[RenderResult], golden_dir: Path,
                       max_delta: int = 0, max_diff_pixels: int = 0) -> List[RenderResult]:
    """Compare rendered results against committed goldens, mutating each result's
    golden_* fields. Results with no golden file on disk are left unchecked."""
    for r in results:
        if r.image is None:
            continue
        gp = golden_path(golden_dir, r.width, r.height, r.mode)
        if not gp.exists():
            continue
        r.golden_checked = True
        with Image.open(gp) as g:
            ok, diff_pixels, observed_max = compare_images(
                r.image, g, max_delta=max_delta, max_diff_pixels=max_diff_pixels)
        r.golden_ok = ok
        r.golden_diff_pixels = diff_pixels
        r.golden_max_delta = observed_max
    return results


# ---------------------------------------------------------------------------
# Fill / scale-up check
# ---------------------------------------------------------------------------
#
# Overflow catches content that is too BIG for a panel; nothing catches
# content that stays tiny on a panel much larger than the plugin's design
# size (e.g. 128x32 content in the corner of a 256x128 renders "green").
# These helpers measure how much of the panel the lit content spans so the
# harness can flag plugins that don't scale up.

# A pixel counts as "lit" above this luminance — low enough to catch dim
# content, high enough to ignore near-black noise.
_LIT_THRESHOLD = 16
# Content must span at least this fraction of an axis that is >= 2x the
# design size. Lenient on purpose: margins are fine, a tiny corner is not.
_MIN_FILL_EXTENT = 0.5


def fill_metrics(image: Image.Image) -> Tuple[float, float, float]:
    """Measure lit-content coverage: (extent_x, extent_y, ink_ratio).

    extent_* are the lit bounding box's spans as fractions of the panel;
    ink_ratio is the fraction of pixels lit (reporting only — sparse pixel
    fonts legitimately have low ink ratios)."""
    lit = image.convert("L").point(lambda p: 255 if p > _LIT_THRESHOLD else 0)
    bbox = lit.getbbox()
    if bbox is None:
        return (0.0, 0.0, 0.0)
    extent_x = (bbox[2] - bbox[0]) / image.width
    extent_y = (bbox[3] - bbox[1]) / image.height
    ink = sum(1 for p in lit.getdata() if p) / (image.width * image.height)
    return (extent_x, extent_y, ink)


def check_empty_claimed(results: List[RenderResult],
                        strict: bool = False) -> List[RenderResult]:
    """Flag a mode that rendered nothing without reporting "no content".

    The display controller skips a mode whose ``display()`` returns False, and
    treats anything else -- including None -- as "content was shown". A mode
    that draws nothing and does not return False therefore holds whatever is on
    the panel for its whole display duration. Since a mode switch clears first,
    that is a blank screen. Two sports plugins shipped exactly this: their
    ``display()`` returned None on every path, so an out-of-season league sat
    blank for its full duration rather than being rotated past.

    Warn-only by default, because a blank frame is not automatically wrong: a
    scroll mode whose first frame is its blank scroll-in buffer renders empty
    and is behaving correctly. ``strict=True`` sets ``empty_claimed`` such that
    ``RenderResult.ok`` fails -- opt in per plugin via harness.json
    ``{"empty_check": "strict"}`` once its modes are known to draw on the
    fixture data.

    Note this can only catch what the fixtures actually render. A plugin whose
    harness fixture seeds content never exercises its empty path here; the
    source-level gate in the plugins repo covers that case.
    """
    for r in results:
        if r.image is None or r.error is not None:
            continue
        # An explicit False is the plugin correctly saying "nothing to show".
        if r.display_returned is False:
            continue
        if r.image.convert("L").point(
                lambda p: 255 if p > _LIT_THRESHOLD else 0).getbbox() is not None:
            continue
        r.empty_claimed = True
        if strict:
            r.empty_ok = False
    return results


def check_scale_up(results: List[RenderResult],
                   design_size: Tuple[int, int] = (128, 32),
                   min_extent: float = _MIN_FILL_EXTENT,
                   strict: bool = False) -> List[RenderResult]:
    """Flag renders that leave a big panel mostly empty.

    For each result whose panel is at least 2x the design size on an axis,
    require the lit content to span >= min_extent of that axis. Mutates the
    results' fill_* fields. In the default warn-only mode fill_ok is left
    None (reported, never failing); strict=True sets fill_ok=False, which
    fails RenderResult.ok — opt in per plugin via harness.json
    {"fill_check": "strict"} once its adaptive layout is in place.
    """
    design_w, design_h = design_size
    for r in results:
        if r.image is None or r.error is not None:
            continue
        # "Nothing to show" has no size: the controller skips this turn.
        if r.display_returned is False:
            continue
        check_x = r.width >= 2 * design_w
        check_y = r.height >= 2 * design_h
        if not (check_x or check_y):
            continue
        extent_x, extent_y, _ink = fill_metrics(r.image)
        r.fill_checked = True
        r.fill_extent = (round(extent_x, 3), round(extent_y, 3))
        underfilled = ((check_x and extent_x < min_extent)
                       or (check_y and extent_y < min_extent))
        if underfilled and strict:
            r.fill_ok = False
        elif not underfilled:
            r.fill_ok = True
        # warn-only underfill: fill_ok stays None; fill_extent tells the story
    return results


def write_goldens(results: List[RenderResult], golden_dir: Path) -> int:
    """Write each successfully-rendered result to its golden path. Returns count."""
    written = 0
    for r in results:
        if r.image is None or r.error is not None:
            continue
        gp = golden_path(golden_dir, r.width, r.height, r.mode)
        gp.parent.mkdir(parents=True, exist_ok=True)
        r.image.save(gp, format="PNG")
        written += 1
    return written
