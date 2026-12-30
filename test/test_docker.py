"""The Docker image's supervisor and what the web interface asks of it."""
import importlib.util
import json
import os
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


STARTS_ANOTHER = """
import subprocess, sys, time
subprocess.Popen([sys.executable, '-c', '''
import signal, sys, time
if sys.argv[1] == "stubborn":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
print("child", flush=True)
time.sleep(60)
''', sys.argv[1]])
time.sleep(float(sys.argv[2]))
"""


@pytest.mark.parametrize("child", ["willing", "stubborn"])
def test_what_a_service_started_ends_with_it(tmp_path, monkeypatch, child):
    """Like pip, installing a plugin's packages when the display is stopped."""
    monkeypatch.setattr(supervisor, "LEFTOVER_SECONDS", 0.5)
    service = supervisor.Service(
        "ledmatrix", [sys.executable, "-c", STARTS_ANOTHER, child, "60"], tmp_path)
    service.start()
    assert wait_for(lambda: service.lines)
    first = service.process
    service.stop()
    assert not service.active
    assert wait_for(lambda: not supervisor.signal_group(first, 0))
    service.start()
    assert service.active and service.process is not first
    service.stop()


def test_a_service_restarts_though_what_it_started_goes_on(tmp_path, monkeypatch):
    monkeypatch.setattr(supervisor, "RESTART_SECONDS", 0.05)
    service = supervisor.Service(
        "ledmatrix", [sys.executable, "-c", STARTS_ANOTHER, "willing", "0.3"], tmp_path)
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
        "type": "network", "address": "pi", "port": 4048, "fps": 100,
        "arrangement": "same", "more_displays": []}
    assert config["display"]["hardware"]["brightness"] == 100
    assert config["timezone"] == "Europe/Paris"
    # There before the services start, or Python leaves it out of its path.
    assert list((data / "python" / "lib").glob("python3.*/site-packages"))


@pytest.mark.parametrize("device,expected", [
    ("esp32-s3-waveshare", {"device": "esp32-s3-waveshare", "fps": 21, "scroll_step": 1}),
    ("pi-4", {"device": "pi-4", "fps": 100}), ("later", {"fps": 100}), ("toaster", {"fps": 100})])
def test_the_first_start_can_name_the_device(image, capsys, device, expected):
    app, data = image
    supervisor.prepare(app, data, {"LEDMATRIX_DISPLAY_DEVICE": device})
    output = json.loads((data / "config" / "config.json").read_text())["display"]["output"]
    assert {k: output[k] for k in ("device", "fps", "scroll_step") if k in output} == expected
    assert ("is not one of" in capsys.readouterr().out) == (device == "toaster")


def test_the_image_and_the_supervisor_keep_the_same_folders():
    dockerfile = (ROOT / "docker" / "Dockerfile").read_text()
    assert dict(re.findall(r"\bkeep ([\w-]+) ([\w/-]+);", dockerfile)) == supervisor.KEPT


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


def test_two_displays_are_two_of_the_same_setup():
    yaml = pytest.importorskip("yaml")
    one, two = (yaml.safe_load((ROOT / "docker" / name).read_text())
                for name in ("compose.yaml", "compose.two-displays.yaml"))
    usual = one["services"]["ledmatrix"]
    first, second = two["services"]["first"], two["services"]["second"]
    for service in (first, second):
        for key in ("image", "restart", "stop_grace_period"):
            assert service[key] == usual[key]
        assert service["environment"].keys() == usual["environment"].keys()
    assert (first["ports"], first["volumes"]) == (usual["ports"], usual["volumes"])
    assert two["volumes"]["ledmatrix"] == one["volumes"]["ledmatrix"]
    assert first["ports"] != second["ports"] and first["volumes"] != second["volumes"]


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


def test_backups_are_kept_on_the_volume(tmp_path, monkeypatch, caplog):
    from web_interface.blueprints import api_v3
    monkeypatch.setattr(api_v3, "PROJECT_ROOT", tmp_path / "app")
    monkeypatch.setenv("LEDMATRIX_CONTAINER", "1")
    assert api_v3._resolve_backup_export_dir() == tmp_path / "app" / "config" / "backups" / "exports"
    assert "will delete" not in caplog.text


def test_the_temporary_folder_is_emptied_but_for_downloaded_fonts(image):
    app, data = image
    supervisor.prepare(app, data, {})
    tmp = data / "tmp"
    (tmp / "half a plugin" / "lib").mkdir(parents=True)
    (tmp / "plugin.zip").write_text("half")
    (tmp / "link").symlink_to(data / "config")
    (tmp / "ledmatrix_fonts").mkdir()
    (tmp / "ledmatrix_fonts" / "a.ttf").write_text("font")
    supervisor.prepare(app, data, {})
    assert [p.name for p in tmp.iterdir()] == ["ledmatrix_fonts"]
    assert (tmp / "ledmatrix_fonts" / "a.ttf").exists()
    assert (data / "config" / "config.json").exists()


@pytest.mark.skipif(os.geteuid() == 0, reason="root may delete anything")
def test_a_temporary_folder_that_cannot_be_emptied_stops_the_start(image):
    app, data = image
    supervisor.prepare(app, data, {})
    locked = data / "tmp" / "locked"
    locked.mkdir()
    (locked / "file").write_text("")
    locked.chmod(0o500)
    try:
        with pytest.raises(PermissionError):
            supervisor.prepare(app, data, {})
    finally:
        locked.chmod(0o700)


@pytest.mark.skipif(os.geteuid() == 0, reason="root may write anywhere")
def test_a_temporary_folder_that_cannot_be_written_stops_the_start(image):
    app, data = image
    supervisor.prepare(app, data, {})
    tmp = data / "tmp"
    (tmp / "ledmatrix_fonts").mkdir()  # kept, so nothing else would notice
    tmp.chmod(0o500)
    try:
        with pytest.raises(PermissionError) as stopped:
            supervisor.prepare(app, data, {})
        assert stopped.value.filename == str(tmp)
    finally:
        tmp.chmod(0o700)
