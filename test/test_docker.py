"""The Docker image's supervisor and what the web interface asks of it."""
import importlib.util
import json
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("supervisor", ROOT / "docker" / "supervisor.py")
supervisor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(supervisor)


def wait_for(condition, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture
def services(tmp_path):
    script = "import time; print('hello', flush=True); time.sleep(60)"
    made = {name: supervisor.Service(name, [sys.executable, "-c", script], tmp_path)
            for name in (supervisor.DISPLAY, supervisor.WEB)}
    yield made
    for service in made.values():
        service.stop()


def ask(services, *argv):
    code, output, after = supervisor.answer(services, list(argv))
    return code, output, after


def test_start_stop_and_restart(services):
    active = ("systemctl", "is-active", "ledmatrix")
    assert ask(services, *active)[:2] == (3, "inactive")
    assert ask(services, "systemctl", "start", "ledmatrix.service")[0] == 0
    assert ask(services, *active)[:2] == (0, "active")
    first = services["ledmatrix"].process.pid
    assert ask(services, "systemctl", "restart", "ledmatrix.service")[0] == 0
    assert services["ledmatrix"].process.pid != first
    assert ask(services, "systemctl", "stop", "ledmatrix.service")[0] == 0
    assert ask(services, *active)[:2] == (3, "inactive")


def test_the_web_interface_gets_its_answer_before_it_is_restarted(services):
    services["ledmatrix-web"].start()
    before = services["ledmatrix-web"].process.pid
    code, _, after = ask(services, "systemctl", "restart", "ledmatrix-web.service")
    assert code == 0 and services["ledmatrix-web"].process.pid == before
    after()
    assert services["ledmatrix-web"].active
    assert services["ledmatrix-web"].process.pid != before


def test_what_docker_does_is_refused(services):
    assert ask(services, "systemctl", "is-active", "hostapd")[:2] == (3, "inactive")
    assert ask(services, "systemctl", "start", "hostapd")[0] != 0
    assert ask(services, "systemctl", "enable", "ledmatrix.service")[0] != 0
    # Neither "enabled" nor "disabled": the General tab then hides its switch.
    assert ask(services, "systemctl", "is-enabled", "ledmatrix.service")[1] == "static"


def test_a_service_that_ends_is_started_again(tmp_path, monkeypatch):
    monkeypatch.setattr(supervisor, "RESTART_SECONDS", 0.05)
    service = supervisor.Service("ledmatrix", [sys.executable, "-c", "print('x')"], tmp_path)
    service.start()
    assert wait_for(lambda: sum("ended with code 0" in x for x in service.lines) >= 2)
    service.stop()


def test_logs(services):
    services["ledmatrix"].start()
    assert wait_for(lambda: services["ledmatrix"].lines)
    code, output, _ = ask(services, "journalctl", "-u", "ledmatrix.service", "-u",
                          "ledmatrix-web.service", "-n", "50", "--no-pager")
    assert code == 0 and output.endswith("ledmatrix: hello")
    assert ask(services, "journalctl", "-n", "0", "-u", "ledmatrix")[1] == ""


def test_the_commands_reach_the_supervisor(tmp_path, services):
    """As the image has them: links to supervisor.py, run by name."""
    sock = tmp_path / "s"
    server = supervisor._Server(str(sock), services)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    links = {}
    for name in ("sudo", "systemctl"):
        links[name] = tmp_path / name
        links[name].symlink_to(ROOT / "docker" / "supervisor.py")

    def run(name, *args):
        return subprocess.run([sys.executable, str(links[name]), *args], text=True,
                              capture_output=True, timeout=30,
                              env={"LEDMATRIX_SUPERVISOR_SOCKET": str(sock)})
    try:
        assert run("systemctl", "is-active", "ledmatrix").stdout.strip() == "inactive"
        assert run("sudo", "-n", sys.executable, "-c", "print(5)").stdout == "5\n"
        failed = run("sudo", "no-such-command")
        assert failed.returncode and "not available in the Docker image" in failed.stderr
    finally:
        server.shutdown()
        server.server_close()
    assert run("systemctl", "is-active", "ledmatrix").returncode == 1


@pytest.fixture
def image(tmp_path):
    """The image's /app/docker/bundled, and an empty volume."""
    app, data = tmp_path / "app", tmp_path / "data"
    config = app / "docker" / "bundled" / "config"
    plugin = app / "docker" / "bundled" / "plugins" / "web-ui-info"
    config.mkdir(parents=True)
    plugin.mkdir(parents=True)
    data.mkdir()
    template = (ROOT / "config" / "config.template.json").read_text()
    (config / "config.template.json").write_text(template)
    (plugin / "manifest.json").write_text("new")
    return app, data


def test_the_first_start_sets_up_a_network_display(image):
    app, data = image
    supervisor.prepare(app, data, {"TZ": "Europe/Paris", "LEDMATRIX_DISPLAY_ADDRESS": "pi"})
    config = json.loads((data / "config" / "config.json").read_text())
    assert config["display"]["output"] == {
        "type": "network", "address": "pi", "port": 4048, "fps": 100}
    assert config["timezone"] == "Europe/Paris"


def test_an_update_keeps_what_is_yours(image):
    app, data = image
    supervisor.prepare(app, data, {})
    (data / "config" / "config.json").write_text("{}")
    (data / "plugins" / "mine").mkdir()
    (data / "plugins" / "web-ui-info" / "manifest.json").write_text("old")
    supervisor.prepare(app, data, {"LEDMATRIX_DISPLAY_ADDRESS": "other"})
    assert (data / "config" / "config.json").read_text() == "{}"
    assert (data / "plugins" / "mine").is_dir()
    assert (data / "plugins" / "web-ui-info" / "manifest.json").read_text() == "new"


def test_no_device_files_go_into_the_image():
    ignored = (ROOT / ".dockerignore").read_text().split()
    for kept_out in ("config/*", "plugin-repos/*", ".git", ".env", "assets/plugins"):
        assert kept_out in ignored
    bundled = re.findall(r"^!plugin-repos/(\S+)$", "\n".join(ignored), re.M)
    tracked = subprocess.run(["git", "ls-files", "plugin-repos"], cwd=ROOT, text=True,
                             capture_output=True).stdout.split()
    if tracked:
        assert sorted(bundled) == sorted({Path(p).parts[1] for p in tracked})


def test_updates_point_to_the_image(monkeypatch):
    from src.common import container
    from web_interface.blueprints.api_v3 import system
    assert not container.in_container()
    monkeypatch.setenv("LEDMATRIX_CONTAINER", "1")
    result = system.perform_core_update()
    assert result["status"] == "error" and "docker compose pull" in result["message"]
