"""POST /display/next and /display/previous."""

import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from test._api_v3_test_helpers import api_v3_client, api_v3_module  # noqa: F401,E402

from src.ipc.client import ControlError  # noqa: E402
from src.ipc.contract import STEP_DISPLAY_OFF  # noqa: E402

STEP = "web_interface.blueprints.api_v3.display.control_client.display_step"


@pytest.mark.parametrize("direction", ["next", "previous"])
def test_the_display_is_asked(api_v3_client, direction):  # noqa: F811
    answer = {"direction": direction, "mode": "weather", "plugin_id": "w"}
    with patch(STEP, return_value=answer) as step:
        response = api_v3_client.post(f"/api/v3/display/{direction}")
    step.assert_called_once_with(direction)
    assert response.status_code == 200
    assert response.get_json() == {"status": "success", "data": answer}


@pytest.mark.parametrize("error, status, words", [
    (ControlError("failed", STEP_DISPLAY_OFF, sent=True), 409, STEP_DISPLAY_OFF),
    (ControlError("failed", "/secret/path", sent=True), 409, "could not change"),
    (ControlError("no_socket"), 503, "not running"),
    (ControlError("unknown_command", sent=True), 503, "Restart"),
    (ControlError("timeout", sent=True), 503, "timeout"),
    (RuntimeError("secret"), 503, "internal"),
])
def test_errors_say_why(api_v3_client, error, status, words):  # noqa: F811
    with patch(STEP, side_effect=error):
        response = api_v3_client.post("/api/v3/display/next")
    body = response.get_json()
    assert response.status_code == status and body["status"] == "error"
    assert words in body["message"] and "secret" not in body["message"]


def test_a_busy_display_still_steps(api_v3_client):  # noqa: F811
    with patch(STEP, side_effect=ControlError("pending", sent=True)):
        response = api_v3_client.post("/api/v3/display/next")
    assert response.status_code == 202
    assert response.get_json()["data"]["pending"] is True


def test_only_post_changes_the_screen(api_v3_client):  # noqa: F811
    assert api_v3_client.get("/api/v3/display/next").status_code == 405
