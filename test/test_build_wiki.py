"""The wiki made from docs/ has no dead links, and links stay in the wiki."""
import re

import pytest

from scripts import build_wiki
from test.test_doc_links import _anchors


@pytest.fixture(scope="module")
def wiki(tmp_path_factory):
    output = tmp_path_factory.mktemp("wiki")
    (output / "Old-page.md").write_text("out of date")
    (output / "Old-page.mediawiki").write_text("out of date")
    (output / ".git").mkdir()
    build_wiki.build(output)
    return output


def test_old_pages_go(wiki):
    assert not list(wiki.glob("Old-page.*"))
    assert (wiki / ".git").is_dir()


def test_links_have_readable_names():
    text = "See [WLED.md](WLED.md#x), [`DOCKER.md`](DOCKER.md) and [AGENTS.md](../AGENTS.md)."
    page = build_wiki.convert("NETWORK_DISPLAY.md", text)
    assert "[ESP32 with WLED](" in page and "[Docker](" in page and "[AGENTS.md](" in page


def test_links_between_pages_work(wiki):
    broken = []
    for page in wiki.glob("*.md"):
        text = page.read_text(encoding="utf-8")
        for name, section in re.findall(
                re.escape(build_wiki.REPO) + r"/wiki/([\w-]+)(?:#([\w-]+))?\)", text):
            target = wiki / f"{name}.md"
            if not target.exists() or (section and section not in _anchors(target)):
                broken.append(f"{page.name} -> {name}#{section}")
    assert not broken


def test_no_relative_links_are_left(wiki):
    for page in wiki.glob("*.md"):
        in_code = False
        for line in page.read_text(encoding="utf-8").splitlines():
            if build_wiki.FENCE.match(line):
                in_code = not in_code
            elif not in_code:
                for target in build_wiki.LINK.findall(line):
                    assert re.match(r"[a-z]+:|#", target[1]), f"{page.name}: {target[1]}"


@pytest.mark.parametrize("target, expected", [
    ("TROUBLESHOOTING.md#weather-shows-no-data", "/wiki/Troubleshooting#weather-shows-no-data"),
    ("IPC_CONTROL_SOCKET.md", "/blob/main/docs/IPC_CONTROL_SOCKET.md"),
    ("../src/vegas_mode", "/tree/main/src/vegas_mode"),
    ("../README.md#install", "/blob/main/README.md#install"),
])
def test_where_a_link_leads(target, expected):
    assert build_wiki.address("GETTING_STARTED.md", target) == build_wiki.REPO + expected
