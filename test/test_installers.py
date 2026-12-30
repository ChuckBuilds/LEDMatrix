"""installers/: the same Docker image on Proxmox. Home Assistant and Unraid have their own repositories."""
import re
import subprocess
from pathlib import Path

import pytest
import yaml

from src.common import container

ROOT = Path(__file__).resolve().parent.parent
INSTALLERS = ROOT / "installers"
PROXMOX = (INSTALLERS / "proxmox" / "ledmatrix.sh").read_text()
COMPOSE = yaml.safe_load((ROOT / "docker" / "compose.yaml").read_text())["services"]["ledmatrix"]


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


@pytest.mark.parametrize("host, file", [
    ("Home Assistant", None),  # its Dockerfile is in home-assistant-apps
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
