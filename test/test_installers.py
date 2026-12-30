"""installers/: the same Docker image for Home Assistant, Unraid and Proxmox."""
import re
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path, PurePosixPath

import pytest
import yaml

from src.common import container
from src.frame_stream.devices import BY_ID

ROOT = Path(__file__).resolve().parent.parent
INSTALLERS = ROOT / "installers"
APP = INSTALLERS / "home-assistant" / "ledmatrix"
PUBLISH = INSTALLERS / "publish_home_assistant.sh"
PROXMOX = (INSTALLERS / "proxmox" / "ledmatrix.sh").read_text()
COMPOSE = yaml.safe_load((ROOT / "docker" / "compose.yaml").read_text())["services"]["ledmatrix"]


def unraid():
    return ET.parse(INSTALLERS / "unraid" / "ledmatrix.xml").getroot()


def test_unraid_offers_every_device_and_the_settings_of_compose():
    configs = {c.get("Target"): c for c in unraid().iter("Config")}
    offered = configs["LEDMATRIX_DISPLAY_DEVICE"].get("Default").split("|")
    # Unraid passes the whole list if the value is empty.
    assert configs["LEDMATRIX_DISPLAY_DEVICE"].text == offered[0] == "later"
    assert set(offered[1:]) == set(BY_ID)
    # Unraid passes TZ itself.
    assert set(COMPOSE["environment"]) - {"TZ"} <= set(configs)
    assert {"5000", "/data"} <= set(configs)
    assert unraid().findtext("Repository") == COMPOSE["image"]


@pytest.mark.parametrize("path", [ROOT / "ca_profile.xml", INSTALLERS / "unraid" / "ledmatrix.xml"])
def test_pictures_on_main_exist(path):
    main = "https://raw.githubusercontent.com/ChuckBuilds/LEDMatrix/main/"
    icon = next(ET.parse(path).getroot().iter("Icon")).text
    assert icon.startswith(main) and (ROOT / icon.removeprefix(main)).is_file()


def test_the_proxmox_script_runs_what_compose_does():
    text = re.search(r"cat > compose\.yaml <<'EOF'\n(.*?)\nEOF\n", PROXMOX, re.S)[1]
    service = yaml.safe_load(text)["services"]["ledmatrix"]
    for key in ("image", "ports", "volumes", "restart", "stop_grace_period"):
        assert service[key] == COMPOSE[key], key
    variables = re.search(r"cat > \.env <<EOF\n(.*?)\nEOF\n", PROXMOX, re.S)[1]
    names = {line.split("=")[0] for line in variables.splitlines()}
    assert names == set(COMPOSE["environment"]) | {"HOST_OS"}


@pytest.mark.parametrize("processor", ["amd64", "arm64"])
def test_the_proxmox_script_takes_the_newest_template_for_the_processor(processor, tmp_path):
    names = [f"debian-{v}_{p}.tar.zst" for p in ("amd64", "arm64")
             for v in ("12-standard_12.12-1", "13-standard_13.10-1", "13-standard_13.1-2")]
    for name, output in (("pveam", "\n".join(f"system  {n}" for n in names)), ("dpkg", processor)):
        (tmp_path / name).write_text(f"#!/bin/sh\ncat <<'E'\n{output}\nE\n")
        (tmp_path / name).chmod(0o755)
    command = re.search(r"^  template=\$\(.*?tail -n 1\)$", PROXMOX, re.S | re.M)[0]
    found = subprocess.run(["bash", "-c", f"{command}\necho $template"], capture_output=True, text=True,
                           check=True, env={"PATH": f"{tmp_path}:/usr/bin:/bin"}).stdout.strip()
    assert found == f"debian-13-standard_13.10-1_{processor}.tar.zst"


@pytest.mark.parametrize("storages, chosen", [
    (["hdd active", "local active", "local-lvm active"], "local"),
    (["hdd active", "local-lvm active"], "local-lvm"),
    (["hdd active", "local-zfs inactive", "ssd active"], "hdd"),
    ([], ""),
])
def test_the_proxmox_script_prefers_the_storage_proxmox_came_with(storages, chosen, tmp_path):
    lines = ["Name Type Status"] + [s.replace(" ", " dir ") for s in storages]
    (tmp_path / "pvesm").write_text("#!/bin/sh\ncat <<'E'\n" + "\n".join(lines) + "\nE\n")
    (tmp_path / "pvesm").chmod(0o755)
    function = re.search(r"^first_storage\(\) \{.*?^\}$", PROXMOX, re.S | re.M)[0]
    found = subprocess.run(["bash", "-c", f"{function}\nfirst_storage rootdir"], capture_output=True,
                           text=True, check=True, env={"PATH": f"{tmp_path}:/usr/bin:/bin"}).stdout.strip()
    assert found == chosen


def test_the_proxmox_update_command_is_where_pct_exec_looks():
    assert "cat > /usr/bin/update <<" in PROXMOX and "chmod 755 /usr/bin/update" in PROXMOX


def test_home_assistant_leaves_only_what_is_made_again_out_of_backups():
    excluded = yaml.safe_load((APP / "config.yaml").read_text())["backup_exclude"]

    def left_out(name):  # as the Supervisor does it
        path = PurePosixPath("/data/addons/data/a1b2c3d4_ledmatrix") / name
        return any(path.match(pattern) for pattern in excluded)

    assert left_out("cache") and left_out("tmp")
    assert not any(map(left_out, ("config", "plugins", "plugins/weather/cache", "python", "uploads")))


@pytest.mark.parametrize("host, file", [
    ("Home Assistant", APP / "Dockerfile"),
    ("Proxmox", INSTALLERS / "proxmox" / "ledmatrix.sh"),
    ("Unraid", None),  # sets it itself
])
def test_the_web_interface_says_how_to_update_there(host, file, monkeypatch):
    if file:
        assert re.search(rf'HOST_OS="?{host}"?$', file.read_text(), re.M)
    monkeypatch.setenv("HOST_OS", host)
    assert host in container.update_message() and "docker" not in container.update_message()
    monkeypatch.delenv("HOST_OS")
    assert "docker compose pull" in container.update_message()


@pytest.fixture
def target(tmp_path):
    subprocess.run(["git", "init", "-q", "--bare", str(tmp_path / "target")], check=True)
    return tmp_path / "target"


def publish(target, version):
    return subprocess.run([str(PUBLISH), version, str(target)], capture_output=True, text=True,
                          env={"PATH": "/usr/local/bin:/usr/bin:/bin", "SKIP_IMAGE_CHECK": "1"})


def published(target, path):
    return subprocess.run(["git", "-C", str(target), "show", f"home-assistant:{path}"],
                          capture_output=True, text=True, check=True).stdout


def test_publishing_the_home_assistant_app(target):
    for version, image in (("v3.11.0", "3.11.0"), ("3.11.0-1", "3.11.0"), ("3.12.0", "3.12.0")):
        done = publish(target, version)
        assert done.returncode == 0, done.stderr
        config = yaml.safe_load(published(target, "ledmatrix/config.yaml"))
        assert config["version"] == version.removeprefix("v")
        assert f"ARG IMAGE=ghcr.io/chuckbuilds/ledmatrix:{image}\n" in published(target, "ledmatrix/Dockerfile")
    assert yaml.safe_load(published(target, "repository.yaml"))["name"]
    assert "Nothing changed" in publish(target, "3.12.0").stdout
    files = subprocess.run(["git", "-C", str(target), "ls-tree", "-r", "home-assistant"],
                           capture_output=True, text=True, check=True).stdout
    assert re.search(r"^100755 .*\tledmatrix/start\.sh$", files, re.M)


@pytest.mark.parametrize("version", ["", "latest", "3.11", "3.11.0-beta", "3.11.0;x"])
def test_only_a_version_is_published(target, version):
    assert publish(target, version).returncode != 0
