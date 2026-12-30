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


def _words_by_section(page):
    """{the setting a section is about, "" for the rest: the words in its code}."""
    sections = {}
    for part in re.split(r"^## ", page, flags=re.M)[1:]:
        heading = part.split("\n", 1)[0]
        name = re.match(r"`([\w.]+)`", heading)
        words = {word for code in CODE.findall(part) for word in re.findall(r"[\w-]+", code)}
        sections.setdefault(name.group(1) if name else "", set()).update(words)
    # "Same shape as `schedule`", says the page.
    sections["dim_schedule"] |= sections["schedule"]
    return sections


def _is_documented(path, sections):
    """Whether the closest section about ``path`` names it, or its own heading does."""
    if ".".join(path) in sections:
        return True
    for length in range(len(path) - 1, -1, -1):
        section = ".".join(path[:length])
        if section in sections:
            return path[-1] in sections[section]
    return False


def test_every_setting_is_documented():
    sections = _words_by_section((DOCS / "CONFIG_REFERENCE.md").read_text(encoding="utf-8"))
    missing = []
    for name in ("config.template.json", "config_secrets.template.json"):
        settings = json.loads((ROOT / "config" / name).read_text(encoding="utf-8"))
        for path in _keys(settings):
            # Named by the user, not by LEDMatrix: weekdays, and servers.
            if path[-1] in WEEKDAYS or path[:-1] == ("fetch_service", "rate_limits"):
                continue
            if not _is_documented(path, sections):
                missing.append(".".join(path))
    assert not missing, "Add these to their section of docs/CONFIG_REFERENCE.md"


def test_a_setting_counts_only_in_its_own_section():
    sections = _words_by_section(
        "## Top level\n`timezone`\n## `schedule` — hours\n`enabled`\n"
        "## `dim_schedule` — dimming\n## `sync` — displays\n`role`\n")
    assert _is_documented(("timezone",), sections)
    assert _is_documented(("dim_schedule", "enabled"), sections)
    assert not _is_documented(("sync", "enabled"), sections)
