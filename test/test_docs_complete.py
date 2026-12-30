"""The reference pages list every API address and every setting, and no others."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
CODE = re.compile(r"`([^`\n]+)`")
WEEKDAYS = {"monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"}


def _path(address):
    """An address without its query, and with every ``<name>`` alike."""
    return re.sub(r"<[^>]+>", "<>", address.split("?")[0]).rstrip("/")


def test_every_api_address_is_documented():
    routes = json.loads((ROOT / "test/fixtures/api_v3_url_map.json").read_text(encoding="utf-8"))
    code = {(method, _path(rule)) for rule, _, methods in routes
            for method in methods if method not in ("HEAD", "OPTIONS")}
    # The live streams are on the app itself, not in the blueprint.
    code |= {("GET", f"/api/v3/stream/{name}") for name in ("stats", "display", "logs")}

    page = (DOCS / "REST_API_REFERENCE.md").read_text(encoding="utf-8")
    documented = {(method, _path(address)) for method, address in
                  re.findall(r"^\*\*(GET|POST|PUT|DELETE|PATCH)\*\* `(/api/v3/[^`]+)`", page, re.M)}

    assert not sorted(code - documented), "Add these to docs/REST_API_REFERENCE.md"
    assert not sorted(documented - code), "docs/REST_API_REFERENCE.md has addresses that don't exist"


def _keys(section, path=()):
    for key, value in section.items():
        yield path + (key,)
        if isinstance(value, dict):
            yield from _keys(value, path + (key,))


def test_every_setting_is_documented():
    page = (DOCS / "CONFIG_REFERENCE.md").read_text(encoding="utf-8")
    words = {word for code in CODE.findall(page) for word in re.findall(r"[\w-]+", code)}
    missing = []
    for name in ("config.template.json", "config_secrets.template.json"):
        settings = json.loads((ROOT / "config" / name).read_text(encoding="utf-8"))
        for path in _keys(settings):
            # Named by the user, not by LEDMatrix: weekdays, and servers.
            if path[-1] in WEEKDAYS or path[:-1] == ("fetch_service", "rate_limits"):
                continue
            if path[-1] not in words:
                missing.append(".".join(path))
    assert not missing, "Add these to docs/CONFIG_REFERENCE.md"
