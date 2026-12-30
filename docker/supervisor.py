#!/usr/bin/env python3
"""Runs the display service and the web interface in the Docker image.

On a Raspberry Pi systemd does this. The web interface starts, stops and
restarts the services and reads their logs with ``sudo``, ``systemctl`` and
``journalctl``; in the image those are links to this same file. The last two
ask the supervisor over a socket, and ``sudo`` just runs the command. The web
interface therefore needs no special code for it.

Standard library only.
"""
import contextlib
import errno
import json
import os
import shutil
import signal
import socket
import socketserver
import subprocess  # nosec B404 - its two services, from COMMANDS
import sys
import threading
import time
from collections import deque
from pathlib import Path

APP = Path(os.environ.get('LEDMATRIX_APP', '/app'))
DATA = Path(os.environ.get('LEDMATRIX_DATA', '/data'))
SOCKET = os.environ.get('LEDMATRIX_SUPERVISOR_SOCKET', '/tmp/ledmatrix-supervisor.sock')  # nosec B108
DISPLAY, WEB = 'ledmatrix', 'ledmatrix-web'
COMMANDS = {DISPLAY: ['run.py'], WEB: ['web_interface/start.py']}

RESTART_SECONDS = 10.0  # like the units' RestartSec
STOP_SECONDS = 15.0
LEFTOVER_SECONDS = 3.0  # for what a service started and left running
LOG_LINES = 5000

#: What outlives the container: folder in the volume, and where the code looks.
KEPT = {'config': 'config', 'plugins': 'plugin-repos', 'fonts': 'assets/fonts',
        'uploads': 'assets/plugins', 'starlark-apps': 'starlark-apps', 'bin': 'bin',
        'data': 'data'}


def signal_group(process, number):
    """Signal a service and all it started; False when none of it is left."""
    try:
        os.killpg(process.pid, number)  # its own group: start_new_session
    except (ProcessLookupError, PermissionError):
        return False
    return True


class Service:
    """One process, restarted when it ends by itself.

    What it started ends with it, as under systemd. A pip still installing a
    plugin's packages would otherwise go on, and hold the log open.
    """

    def __init__(self, name, command, cwd):
        self.name, self.command, self.cwd = name, command, cwd
        self.lines = deque(maxlen=LOG_LINES)
        self.process = None
        self.wanted = False
        self.changed = threading.Condition(threading.RLock())
        threading.Thread(target=self._keep_running, daemon=True).start()

    @property
    def active(self):
        process = self.process
        return process is not None and process.poll() is None

    def start(self):
        with self.changed:
            self.wanted = True
            self.changed.notify_all()
            self.changed.wait_for(lambda: self.active or not self.wanted, 5)

    def stop(self):
        with self.changed:
            self.wanted = False
            self.changed.notify_all()
            process = self.process
            if process is None:
                return
            signal_group(process, signal.SIGTERM)
        try:
            process.wait(STOP_SECONDS)
        except subprocess.TimeoutExpired:
            signal_group(process, signal.SIGKILL)
        with self.changed:
            self.changed.wait_for(lambda: self.process is not process)

    @staticmethod
    def _end_leftovers(process):
        """The service has ended: end what it started, too."""
        deadline = time.monotonic() + LEFTOVER_SECONDS
        left = signal_group(process, signal.SIGTERM)
        while left and time.monotonic() < deadline:
            time.sleep(0.05)
            left = signal_group(process, 0)
        if left:
            signal_group(process, signal.SIGKILL)

    def _read_log(self, process):
        for raw in process.stdout:
            self.log(raw.decode('utf-8', 'replace').rstrip('\n'))

    def _keep_running(self):
        while True:
            with self.changed:
                self.changed.wait_for(lambda: self.wanted)
                self.process = process = subprocess.Popen(  # nosec B603 - fixed argv, no shell  # nosemgrep
                    self.command, cwd=self.cwd, stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    start_new_session=True)
                self.changed.notify_all()
            reader = threading.Thread(target=self._read_log, args=(process,), daemon=True)
            reader.start()
            code = process.wait()
            self._end_leftovers(process)
            reader.join(LEFTOVER_SECONDS)
            with self.changed:
                self.process = None
                self.changed.notify_all()
                if self.wanted:
                    self.log(f'{self.name} ended with code {code}; '
                             f'starting it again in {RESTART_SECONDS:.0f} seconds')
                    self.changed.wait_for(lambda: not self.wanted, RESTART_SECONDS)

    def log(self, line):
        self.lines.append(f"{time.strftime('%Y-%m-%dT%H:%M:%S%z')} {self.name}: {line}")
        print(f'{self.name}: {line}', flush=True)


# -- the commands the web interface runs -----------------------------------

def answer(services, argv):
    """Carry out one command: (exit code, output, what to do after replying)."""
    if argv[0] == 'journalctl':
        return _journalctl(services, argv)
    words = [a for a in argv[1:] if not a.startswith('-')]
    action, units = (words[0] if words else ''), words[1:]
    unit = units[0].removesuffix('.service') if units else ''
    service = services.get(unit)
    if action == 'is-active':
        active = service is not None and service.active
        return (0, 'active', None) if active else (3, 'inactive', None)
    if service is None:
        return 4, f'Unit {unit or "?"} is not in the Docker image', None
    if action == 'is-enabled':
        # Neither word the web interface knows: Docker decides what starts, so
        # there is no switch to show.
        return 0, 'static', None
    if action in ('stop', 'restart') and service.name == WEB:
        # The one asking runs inside it: reply before it goes away.
        def restart():
            time.sleep(1)
            service.stop()
            service.start()
        return 0, '', restart
    if action in ('start', 'stop', 'restart'):
        if action != 'start':
            service.stop()
        if action != 'stop':
            service.start()
            if not service.active:
                return 1, f'{service.name} did not start', None
        return 0, '', None
    return 1, f'systemctl {action}: Docker does this (see docs/DOCKER.md)', None


def _journalctl(services, argv):
    lines, count = [], 100
    for option, value in zip(argv, argv[1:]):
        if option == '-n' and value.isdigit():
            count = int(value)
        elif option == '-u':
            service = services.get(value.removesuffix('.service'))
            lines += list(service.lines) if service else []
    if count <= 0:
        return 0, '', None
    return 0, '\n'.join(sorted(lines, key=lambda line: line[:19])[-count:]), None


class _Handler(socketserver.StreamRequestHandler):
    def handle(self):
        try:
            argv = json.loads(self.rfile.readline(65536))
            code, output, after = answer(self.server.services, argv)
        except (ValueError, TypeError, IndexError, AttributeError) as exc:
            code, output, after = 1, f'bad request: {exc}', None
        self.wfile.write(json.dumps([code, output]).encode())
        self.wfile.flush()
        self.connection.shutdown(socket.SHUT_WR)
        if after:
            after()


class _Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True

    def __init__(self, path, services):
        with contextlib.suppress(FileNotFoundError):
            os.unlink(path)
        super().__init__(path, _Handler)
        os.chmod(path, 0o600)
        self.services = services


def sudo(argv):
    """Run the command as we are: nothing in the image needs root."""
    command = argv[1:]
    while command and command[0] in ('-n', '--non-interactive', '--'):
        command = command[1:]
    if not command:
        print('sudo: no command given', file=sys.stderr)
        return 1
    try:
        # No rights are gained: the caller could have run it without us.
        os.execvp(command[0], command)  # nosec B606  # nosemgrep
    except OSError:
        print(f'{command[0]} is not available in the Docker image', file=sys.stderr)
    return 1


def ask(argv):
    """The other end: what ``systemctl`` and ``journalctl`` do."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(STOP_SECONDS + 10)
            sock.connect(SOCKET)
            sock.sendall(json.dumps(argv).encode() + b'\n')
            code, output = json.loads(sock.makefile('rb').read())
    except (OSError, ValueError) as exc:
        print(f'the LEDMatrix supervisor did not answer: {exc}', file=sys.stderr)
        return 1
    if output:
        print(output, file=sys.stdout if code in (0, 3) else sys.stderr)
    return code


# -- first start -----------------------------------------------------------

def known_devices():
    """The devices that have starting settings (src/frame_stream/devices.py)."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    try:
        from src.frame_stream.devices import BY_ID
    finally:
        sys.path.pop(0)
    return BY_ID


def prepare(app, data, environ):
    """Fill the volume with what the image brings; never touches your files.

    ``<app>/docker/bundled`` holds the image's own copies. Plugins, fonts and
    config templates that belong to LEDMatrix follow the image's version; what
    you added next to them stays.
    """
    bundled = app / 'docker' / 'bundled'
    for name in KEPT:
        (data / name).mkdir(parents=True, exist_ok=True)
        # Contents only. copy2() and copytree() would also copy the SELinux
        # label, which belongs to this container: the next one couldn't write.
        for item in sorted((bundled / name).rglob('*')):
            target = data / name / item.relative_to(bundled / name)
            if item.is_dir():
                target.mkdir(exist_ok=True)
            else:
                shutil.copyfile(item, target)
    for name in ('cache', 'home'):
        (data / name).mkdir(exist_ok=True)
    # Python leaves this folder out of its path if it is missing when a service
    # starts; packages a plugin needs would then be found only after a restart.
    version = f'python{sys.version_info.major}.{sys.version_info.minor}'
    (data / 'python' / 'lib' / version / 'site-packages').mkdir(parents=True, exist_ok=True)

    # Empty again on every start. Temporary files are kept on the volume (see
    # main()), and what is left there after a stop is of no use to anyone, but
    # for the fonts plugins have downloaded (src/font_manager.py). An error must
    # stop the start: Python would silently use the container's /tmp instead.
    (data / 'tmp').mkdir(exist_ok=True)
    for item in (data / 'tmp').iterdir():
        if item.name == 'ledmatrix_fonts':
            continue
        if item.is_dir() and not item.is_symlink():
            shutil.rmtree(item)
        else:
            item.unlink()
    if not os.access(data / 'tmp', os.W_OK | os.X_OK):
        raise PermissionError(errno.EACCES, 'not writable', str(data / 'tmp'))

    config = data / 'config' / 'config.json'
    if config.exists():
        return
    settings = json.loads((data / 'config' / 'config.template.json').read_text())
    display = settings.setdefault('display', {})
    output = display.setdefault('output', {})
    output['type'] = 'network'  # a container has no panels
    output['address'] = environ.get('LEDMATRIX_DISPLAY_ADDRESS', '')
    chosen = environ.get('LEDMATRIX_DISPLAY_DEVICE', '')
    devices = known_devices()
    device = devices.get(chosen)
    if device:
        output.update(device=device.id, fps=device.fps)
        if device.scroll_step:
            output['scroll_step'] = device.scroll_step
    elif chosen not in ('', 'later'):  # Unraid's menu can't offer an empty choice
        print(f'LEDMATRIX_DISPLAY_DEVICE {chosen!r} is not one of: '
              + ', '.join(devices), flush=True)
    # The device with the panels dims the picture; not twice.
    display.setdefault('hardware', {})['brightness'] = 100
    if environ.get('TZ'):
        settings['timezone'] = environ['TZ']
    temporary = config.with_suffix('.new')
    temporary.write_text(json.dumps(settings, indent=4))
    os.replace(temporary, config)


def main():
    try:
        prepare(APP, DATA, os.environ)
    except PermissionError as exc:
        sys.exit(f'{exc.filename} is not writable by user {os.getuid()}. Give that user the '
                 f'folder you mounted on {DATA}, or run the container as its owner '
                 '(user: "UID:GID" in compose.yaml). See docs/DOCKER.md.')
    # Plugins are unpacked in the temporary folder and then moved. With SELinux,
    # a file moved from the container to the volume keeps the label of this
    # container, and the next one, after an update, can't read it.
    os.environ['TMPDIR'] = str(DATA / 'tmp')
    services = {name: Service(name, [sys.executable, '-u', *command], APP)
                for name, command in COMMANDS.items()}
    server = _Server(SOCKET, services)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    stopping = threading.Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        signal.signal(name, lambda *_: stopping.set())
    for service in services.values():
        service.start()
    stopping.wait()
    stops = [threading.Thread(target=service.stop) for service in services.values()]
    for thread in stops:
        thread.start()
    for thread in stops:
        thread.join()


if __name__ == '__main__':
    called_as = os.path.basename(sys.argv[0])
    if called_as == 'sudo':
        sys.exit(sudo(sys.argv))
    if called_as in ('systemctl', 'journalctl'):
        sys.exit(ask([called_as, *sys.argv[1:]]))
    main()
