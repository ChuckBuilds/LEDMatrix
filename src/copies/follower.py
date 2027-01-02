"""A copy's side: a DisplayController that shows what the leader shows.

It loads the same plugins and draws them at its own size, but decides nothing:
the mode, the schedule, the brightness and on-demand come from the leader.
"""
import json
import os
import signal
import socket
import threading
import time
from collections import deque
from dataclasses import replace
from typing import Any, Deque, Dict, FrozenSet, List, Optional, Tuple

from src import display_watchdog
from src.copies.identity import FD_ENV, copy_size
from src.copies.leader import pack_images
from src.display_arbiter import SCREEN_PREEMPTERS, ScreenPlan, Source
from src.display_controller import DisplayController, _raise_keyboard_interrupt
from src.frame_stream.settings import is_joined
from src.ipc.contract import Command, PluginReloadArgs
from src.ipc.server import QueuedCommand
from src.logging_config import get_logger

logger = get_logger(__name__)

ALIVE_SECONDS = 5.0


class Leader:
    """The connection to the leader, in the place of the control socket: the
    controller's waits wake for it as they do for a command there."""

    def __init__(self, connection: socket.socket) -> None:
        self._socket = connection
        self._sending = threading.Lock()
        self._news = threading.Condition()
        self._state: Optional[Dict[str, Any]] = None
        self._reloads: Deque[str] = deque()
        self._wanted: Deque[Tuple[int, str]] = deque()
        self._closed = threading.Event()
        for target in (self._listen, self._stay_alive):
            threading.Thread(target=target, name='leader', daemon=True).start()

    @property
    def has_pending(self) -> bool:
        return self._state is not None or bool(self._reloads) or bool(self._wanted)

    def wait_for_command(self, timeout: float) -> bool:
        with self._news:
            return bool(self._news.wait_for(lambda: self.has_pending, timeout))

    def take(self) -> Tuple[Optional[Dict[str, Any]], List[str]]:
        """The newest state, if there is one, and the plugins to reload."""
        with self._news:
            state, self._state = self._state, None
            reloads = list(self._reloads)
            self._reloads.clear()
            return state, reloads

    def wanted(self) -> Optional[Tuple[int, str]]:
        """A plugin whose images the leader asked for, with the number for the answer."""
        with self._news:
            return self._wanted.popleft() if self._wanted else None

    def wake(self) -> None:
        with self._news:
            self._news.notify_all()

    def tell(self, **message: Any) -> None:
        with self._sending:
            try:
                self._socket.sendall(json.dumps(message).encode() + b'\n')
            except OSError:
                pass  # _listen sees the end as well

    def _listen(self) -> None:
        try:
            with self._socket.makefile('rb') as lines:
                for line in lines:
                    message = json.loads(line)
                    with self._news:
                        if 'show' in message:
                            self._state = message['show']
                        if 'reload' in message:
                            self._reloads.append(message['reload'])
                        if 'content' in message:
                            self._wanted.append((message['content'], message['plugin']))
                        self._news.notify_all()
        except (OSError, ValueError) as exc:
            logger.debug("Reading from the leader failed: %s", exc)
        if not self._closed.is_set():
            os.kill(os.getpid(), signal.SIGTERM)  # the leader is gone

    def _stay_alive(self) -> None:
        started = time.monotonic()
        while not self._closed.wait(ALIVE_SECONDS):
            age = display_watchdog.watchdog.liveness()['heartbeat_age_seconds']
            limit = display_watchdog.HEARTBEAT_STALE_SECONDS
            if age is None:  # no frame yet: plugins are loading, maybe with pip
                age = time.monotonic() - started
                limit = display_watchdog.STARTUP_ALLOWANCE_SECONDS
            if age < limit or display_watchdog.watchdog.busy:
                self.tell(alive=True)

    def close(self) -> None:
        self._closed.set()
        try:
            self._socket.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


class CopyController(DisplayController):
    """See the module docstring. Only what decides is overridden."""

    _FOREVER = float('inf')
    _joins = False  # the ticker goes across all sizes, and the leader draws it

    def __init__(self, leader: Leader) -> None:
        self._leader = leader
        self._shows: Dict[str, Any] = {'number': 0}
        self._screen_number = 0  # of the screen being drawn
        self._load_failed_for = -1
        super().__init__()
        self._joins = is_joined(self.config)

    # -- what the leader says -------------------------------------------------

    def _start_control_server(self) -> None:
        self._control_server = self._leader
        self._leader.tell(ready=True)

    def _drain_control_commands(self) -> None:
        state, reloads = self._leader.take()
        for plugin_id in reloads:
            command = QueuedCommand(request_id=f'leader-{plugin_id}', cmd=Command.PLUGIN_RELOAD,
                                    args=PluginReloadArgs(plugin_id), received_at=time.time())
            self._pending_plugin_reloads = self._pending_plugin_reloads + (command,)
        if state is not None:
            self._shows = state
            self._follow()
        while (wanted := self._leader.wanted()) is not None:
            self._leader.tell(content=wanted[0], images=self._images_of(wanted[1]))

    def _images_of(self, plugin_id: str) -> List[Any]:
        """What the ticker across all sizes shows of a plugin at ours."""
        try:
            plugin = self.plugin_manager.plugins.get(plugin_id) if self.plugin_manager else None
            if plugin is None or self.vegas_coordinator is None:
                return []
            adapter = self.vegas_coordinator.plugin_adapter
            adapter.invalidate_cache(plugin_id)  # the leader asks when it wants new ones
            adapter.invalidate_plugin_scroll_cache(plugin, plugin_id)
            return pack_images(adapter.get_own_content(plugin, plugin_id, offscreen_only=True) or [])
        except Exception:  # pylint: disable=broad-except
            logger.exception("[%s] No images for the ticker", plugin_id)
            return []

    @property
    def _ticker_from_leader(self) -> bool:
        """The leader draws the ticker, with our images."""
        return bool(self._joins and self._shows.get('vegas') and self._shows.get('on', True))

    def _follow(self) -> None:
        """Put the leader's state in the fields the run loop reads."""
        shows = self._shows
        mode, plugin_id = shows.get('mode'), shows.get('plugin')
        self.display_manager.mute_network(bool(shows.get('joined')))
        if self._ticker_from_leader:
            mode = None
        # Off wins: the leader keeps the display on for as long as a session lasts.
        self.on_demand_active = bool(shows.get('on_demand') and shows.get('on', True)
                                     and not shows.get('vegas'))
        self.on_demand_plugin_id = plugin_id if self.on_demand_active else None
        self.on_demand_modes = [mode] if self.on_demand_active and mode else []
        self.on_demand_mode_index = 0
        self.on_demand_expires_at = None
        self.is_display_active = bool(shows.get('on', True))
        if (self.on_demand_active and plugin_id and plugin_id not in self.plugin_display_modes
                and not self._plugin_reloading(plugin_id)
                and self._load_failed_for != shows['number']):
            # Disabled in config, and shown by request.
            if not self._load_plugin_for_on_demand(plugin_id):
                self._load_failed_for = shows['number']
        if mode != self.current_display_mode:
            self.current_display_mode = mode
            self.force_change = True
        if mode in self.available_modes:
            self.current_mode_index = self.available_modes.index(mode)

    def _evaluate_schedule(self) -> None:
        self.is_display_active = bool(self._shows.get('on', True))

    def _check_dim_schedule(self) -> int:
        brightness = self._shows.get('brightness')
        return self.current_brightness if brightness is None else int(brightness)

    def _is_vegas_mode_active(self) -> bool:
        return (super()._is_vegas_mode_active() and bool(self._shows.get('vegas'))
                and not self._joins)

    def _check_vegas_interrupt(self) -> bool:
        return super()._check_vegas_interrupt() or not self._shows.get('vegas')

    def _collect_live_modes(self) -> List[str]:
        return []

    def _hidden_plugins(self) -> FrozenSet[str]:
        """The leader has applied the plugins' schedules, but to the ticker."""
        return super()._hidden_plugins() if self._shows.get('vegas') else frozenset()

    def submit_plugin_on_demand(self, request: Dict[str, Any]) -> bool:
        return True  # the leader's instance of the plugin asks as well

    # -- one screen ------------------------------------------------------------

    def _dispatch_first_frame(self, plugin: Any, active_mode: str) -> Tuple[bool, bool, bool]:
        self._screen_number = self._shows['number']
        result = super()._dispatch_first_frame(plugin, active_mode)
        if result[0]:
            self._dark = False
        return result

    def _complete_plan(self, plan: ScreenPlan, plugin: Any) -> Optional[ScreenPlan]:
        """The screen lasts until the leader shows another."""
        completed = super()._complete_plan(plan, plugin)
        if completed is None:
            return None
        self._cycle_ends = time.monotonic() + (completed.max_duration or 0)
        if not completed.dynamic:
            self._leader.tell(done=self._screen_number)
        return replace(completed, max_duration=self._FOREVER)

    def _screen_complete(self, plugin: Any) -> bool:
        if self._told_done < self._screen_number and (
                time.monotonic() >= self._cycle_ends or self._plugin_cycle_complete(plugin)):
            self._told_done = self._screen_number
            self._leader.tell(done=self._screen_number)
        return False

    _cycle_ends = 0.0
    _told_done = 0
    _dark = False  # cleared since the last plugin drew

    def _screen_check(self, screen: Any, checkpoint: Any,
                      live_scan: Optional[Tuple[str, ...]] = None) -> Optional[ScreenPlan]:
        if self._shows['number'] != self._screen_number:
            return ScreenPlan(Source.ROTATION, mode=self._shows.get('mode'),
                              preemptible_by=SCREEN_PREEMPTERS)
        return super()._screen_check(screen, checkpoint, live_scan)

    def _note_empty_pass(self) -> None:
        """Nothing to show at this size (yet): dark, not the last plugin's picture."""
        if self._ticker_from_leader:
            # The last picture stays until the ticker begins.
            self._sleep_with_plugin_updates(self.EMPTY_ROTATION_PAUSE)
            return
        new_screen = self._told_done < self._shows['number']
        if new_screen:
            self._told_done = self._shows['number']
            self._leader.tell(done=self._told_done)
        if new_screen or not self._dark:
            self._dark = True
            self._end_scroll_before_core_screen()
            self.display_manager.clear()
            self.display_manager.update_display()
        self._sleep_with_plugin_updates(self.EMPTY_ROTATION_PAUSE)

    def _sleep_with_plugin_updates(self, duration: float, tick_interval: float = 1.0) -> None:
        # A screen here has no end of its own: look again now and then.
        super()._sleep_with_plugin_updates(
            min(duration, 1.0) if self.is_display_active else duration, tick_interval)

    def _advance_after_screen(self, plan: ScreenPlan, outcome: Any) -> None:
        self._follow()

    def _advance_on_demand(self) -> None:
        self._follow()

    def _plugin_for_mode(self, mode: Optional[str]) -> Any:
        return super()._plugin_for_mode(mode) if mode else None

    def _skip_failed_plugin_modes(self, active_mode: str) -> bool:
        self._follow()
        return True

    def _apply_pending_plugin_reloads(self) -> None:
        pending = bool(self._pending_plugin_reloads)
        super()._apply_pending_plugin_reloads()
        if pending:
            self._follow()  # not the mode picked while the plugin is away

    def _finish_plugin_reloads(self) -> None:
        jobs = self._plugin_reload_jobs
        super()._finish_plugin_reloads()
        if jobs != self._plugin_reload_jobs:
            self._follow()

    def _service_pending_reconcile(self) -> None:
        super()._service_pending_reconcile()
        self._follow()

    # -- the web interface asks the leader ----------------------------------------

    def _publish_current_mode_state(self) -> None:
        pass

    def _publish_current_mode_state_if_changed(self) -> None:
        pass

    def _publish_on_demand_state(self) -> None:
        pass


def main() -> None:
    """Run the copy that LEDMATRIX_COPY names, until the leader ends it."""
    connection = socket.socket(fileno=int(os.environ.pop(FD_ENV)))
    connection.set_inheritable(False)
    logger.info("Drawing for the displays of %s", copy_size())
    controller = CopyController(Leader(connection))
    signal.signal(signal.SIGTERM, _raise_keyboard_interrupt)
    controller.run()
