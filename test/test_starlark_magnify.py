"""Force Render uses the same magnification rule as the display."""

import pytest

from web_interface.blueprints.api_v3 import _starlark_magnify

PANEL = {"display": {"hardware": {"rows": 64, "cols": 64, "chain_length": 2, "parallel": 1}}}


@pytest.mark.parametrize("setting, expected", [
    (None, 2), (0, 2), ("0", 2), ("auto", 2), (-1, 2),  # automatic: 128x64 fits 64x32 twice
    (1, 1), ("3", 3), (99, 8),
])
def test_magnify(setting, expected):
    assert _starlark_magnify({**PANEL, "starlark-apps": {"magnify": setting}}) == expected
