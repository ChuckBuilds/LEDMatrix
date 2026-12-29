"""The display-only installation: its settings, and how it is reached."""
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
INSTALL = ROOT / "scripts" / "install"

spec = importlib.util.spec_from_file_location("display_only_config",
                                              INSTALL / "display_only_config.py")
settings = importlib.util.module_from_spec(spec)
spec.loader.exec_module(settings)

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="the installer runs under Linux")


@pytest.fixture
def folder(tmp_path):
    shutil.copy(ROOT / "config" / "config.template.json", tmp_path)
    return tmp_path


def display(folder):
    return json.loads((folder / "config.json").read_text(encoding="utf-8"))["display"]


def test_a_new_display(folder):
    settings.main(["--server", "10.0.0.5", "--cols", "96", "--hardware-mapping", "regular",
                   "--parallel", "2", "--gpio-slowdown", "2"], folder)
    found = display(folder)
    assert found["receiver"]["enabled"] is True
    assert found["receiver"]["server"] == "10.0.0.5"
    assert (found["hardware"]["cols"], found["hardware"]["parallel"]) == (96, 2)
    assert found["runtime"]["gpio_slowdown"] == 2


def test_the_display_service_becomes_a_receiver(folder):
    from src.frame_stream.settings import receiver_settings
    settings.main(["--server", "10.0.0.5"], folder)
    assert receiver_settings({"display": display(folder)}).server == "10.0.0.5"


def test_a_second_run_changes_only_what_is_given(folder):
    settings.main(["--server", "10.0.0.5", "--cols", "96"], folder)
    before = display(folder)
    settings.main(["--brightness", "40"], folder)
    before["hardware"]["brightness"] = 40
    assert display(folder) == before


def test_one_core_starts_with_less_colour(folder, monkeypatch):
    monkeypatch.setattr(settings.os, "cpu_count", lambda: 1)
    settings.main(["--server", "a"], folder)
    assert display(folder)["hardware"]["pwm_bits"] == 6
    settings.main(["--pwm-bits", "8"], folder)
    settings.main(["--brightness", "40"], folder)
    assert display(folder)["hardware"]["pwm_bits"] == 8


@pytest.mark.parametrize("options", [
    [],  # no server yet
    ["--server", " "],
    ["--server", "a", "--rows", "33"],
    ["--server", "a", "--parallel", "4"],
    ["--server", "a", "--brightness", "bright"],
    ["--server", "a", "--hardware-mapping", "adafruit-hat", "--parallel", "2"],
])
def test_wrong_settings_write_nothing(folder, options):
    with pytest.raises(SystemExit) as stopped:
        settings.main(options, folder)
    assert stopped.value.code
    assert not (folder / "config.json").exists()


@pytest.mark.parametrize("receiver", [{"server": " "}, {"server": "a", "port": 0}])
def test_an_unusable_stored_receiver_is_not_enabled(folder, receiver):
    stored = json.dumps({"display": {"receiver": receiver}})
    (folder / "config.json").write_text(stored, encoding="utf-8")
    with pytest.raises(SystemExit):
        settings.main(["--brightness", "40"], folder)
    assert (folder / "config.json").read_text(encoding="utf-8") == stored


def test_a_short_config_is_enough(folder, capsys):
    (folder / "config.json").write_text('{"display": {"receiver": {"server": "a"}}}',
                                        encoding="utf-8")
    settings.main(["--brightness", "40"], folder)
    assert "Panels: 64x32" in capsys.readouterr().out


def test_a_damaged_config_is_left_alone(folder):
    (folder / "config.json").write_text("{", encoding="utf-8")
    with pytest.raises(SystemExit):
        settings.main(["--server", "a"], folder)
    assert (folder / "config.json").read_text(encoding="utf-8") == "{"


def test_one_shot_hands_over_before_the_full_installation():
    text = (INSTALL / "one-shot-install.sh").read_text(encoding="utf-8")
    branch = text.index('CURRENT_STEP="Display-only installation"')
    assert branch < text.index("bash ./first_time_install.sh -y")
    refusal = text.index("ledmatrix-web.service")
    assert refusal < text.index("if _lm_update_existing_checkout")
    assert text.count('install_display.sh" "$@"') == 2


@pytest.mark.parametrize("script", ["install_display.sh", "one-shot-install.sh"])
def test_the_scripts_parse(script):
    subprocess.run(["bash", "-n", str(INSTALL / script)], check=True)


def test_help_needs_no_root_and_installs_nothing():
    shown = subprocess.run(["bash", str(INSTALL / "install_display.sh"), "--help"],
                           capture_output=True, text=True, check=True)
    assert "--server" in shown.stdout


def test_a_clone_that_breaks_off_halfway_starts_afresh(tmp_path):
    text = (INSTALL / "one-shot-install.sh").read_text(encoding="utf-8")
    clone = text[text.index("_lm_clone() {"):]
    clone = clone[:clone.index("\n}\n") + 3]
    script = clone + """
git() {
    if [ "$1" = clone ]; then [ ! -e "$REPO_DIR" ] && mkdir "$REPO_DIR"; return; fi
    tries=$((tries + 1)); [ "$tries" -ge 2 ]
}
tries=0; DISPLAY_ONLY=1; REPO_URL=x; REPO_DIR="$1"
_lm_clone && echo "worked at once"
_lm_clone && echo "worked again"
"""
    done = subprocess.run(["bash", "-c", script, "bash", str(tmp_path / "repo")],
                          capture_output=True, text=True, check=False)
    assert done.stdout == "worked again\n", done.stderr
