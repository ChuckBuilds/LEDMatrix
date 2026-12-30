#!/usr/bin/env python3
"""Build the GitHub wiki from docs/, so there is only one copy to keep right.

    python3 scripts/build_wiki.py OUTPUT_DIR

.github/workflows/wiki.yml publishes the result when docs/ changes on main.
Pages not listed here stay in docs/ only; links to them lead there.
"""
import posixpath
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = "https://github.com/ChuckBuilds/LEDMatrix"
HOME = "wiki/HOME.md"

#: The sidebar: section -> (title of the wiki page, file in docs/).
SECTIONS = {
    "Setting up": [
        ("Hardware", "HARDWARE.md"),
        ("Prepare the SD card", "PREPARE_SD_CARD.md"),
        ("Getting started", "GETTING_STARTED.md"),
        ("WiFi", "WIFI_NETWORK_SETUP.md"),
        ("Low-memory boards", "LOW_MEMORY_BOARDS.md"),
        ("Docker", "DOCKER.md"),
        ("Network display", "NETWORK_DISPLAY.md"),
        ("ESP32 with WLED", "WLED.md"),
    ],
    "Using it": [
        ("Web interface", "WEB_INTERFACE_GUIDE.md"),
        ("Plugin Store", "PLUGIN_STORE_GUIDE.md"),
        ("Starlark apps", "STARLARK_APPS_GUIDE.md"),
        ("Vegas mode and on-demand", "ADVANCED_FEATURES.md"),
        ("Display settings", "DISPLAY_SETTINGS.md"),
        ("Command line", "OPERATIONS.md"),
        ("Gallery", "GALLERY.md"),
    ],
    "Fixing a problem": [
        ("Troubleshooting", "TROUBLESHOOTING.md"),
        ("Permissions", "PERMISSIONS.md"),
        ("Upgrading", "MIGRATION_GUIDE.md"),
    ],
    "Making plugins": [
        ("Plugin Composer", "PLUGIN_COMPOSER.md"),
        ("Developing plugins", "PLUGIN_DEVELOPMENT_GUIDE.md"),
        ("Plugin settings", "PLUGIN_CONFIGURATION_GUIDE.md"),
        ("Testing plugins", "DEV_PREVIEW.md"),
        ("Layout for any panel size", "ADAPTIVE_LAYOUT.md"),
        ("Fonts", "FONT_MANAGER.md"),
        ("Smooth scrolling", "SCROLL_PERFORMANCE.md"),
        ("Python packages", "PLUGIN_DEPENDENCY_GUIDE.md"),
    ],
    "Looking things up": [
        ("Settings", "CONFIG_REFERENCE.md"),
        ("REST API", "REST_API_REFERENCE.md"),
        ("Plugin API", "PLUGIN_API_REFERENCE.md"),
        ("Architecture", "ARCHITECTURE.md"),
    ],
}
PAGES = {source: title for pages in SECTIONS.values() for title, source in pages}
PAGES[HOME] = "Home"

LINK = re.compile(r"(\]\()([^)\s]+)(\))")
FILE_NAME_LINK = re.compile(r"\[`?[\w./-]+\.md`?(\]\(([^)#\s]+))")
FENCE = re.compile(r"^\s*(```|~~~)")


def file_name(title):
    return title.replace(" ", "-")


def address(source, target):
    """Where a link in docs/<source> leads from the wiki."""
    if re.match(r"[a-z]+:|#", target):
        return target
    path, _, section = target.partition("#")
    section = f"#{section}" if section else ""
    path = posixpath.normpath(posixpath.join("docs", posixpath.dirname(source), path))
    title = PAGES.get(path.removeprefix("docs/")) if path.startswith("docs/") else None
    if title:
        return f"{REPO}/wiki/{file_name(title)}{section}"
    kind = "tree" if (ROOT / path).is_dir() else "blob"
    return f"{REPO}/{kind}/main/{path}{section}"


def with_title(source, link):
    """A link named after a file is named after the wiki page instead."""
    path = posixpath.normpath(posixpath.join(posixpath.dirname(source), link[2]))
    return f"[{PAGES[path]}{link[1]}" if path in PAGES else link[0]


def convert(source, text):
    """A page of docs/ as a wiki page. The wiki shows the title itself."""
    lines = text.splitlines()
    if lines and lines[0].startswith("# "):
        lines = lines[1:]
    in_code = False
    for number, line in enumerate(lines):
        if FENCE.match(line):
            in_code = not in_code
        elif not in_code:
            line = FILE_NAME_LINK.sub(lambda link: with_title(source, link), line)
            lines[number] = LINK.sub(
                lambda link: link[1] + address(source, link[2]) + link[3], line)
    return "\n".join(lines).strip() + "\n"


def sidebar():
    lines = [f"**[Home]({REPO}/wiki)**"]
    for section, pages in SECTIONS.items():
        lines += ["", f"**{section}**", ""]
        lines += [f"- [{title}]({REPO}/wiki/{file_name(title)})" for title, _ in pages]
    lines += ["", "**More**", "",
              "- [All plugins](https://github.com/ChuckBuilds/ledmatrix-plugins#available-plugins)",
              "- [Discord](https://discord.gg/RdrC37rEag)"]
    return "\n".join(lines) + "\n"


FOOTER = (f"This wiki is made from the [documentation in the repository]({REPO}/tree/main/docs) "
          "and updated with it. Changes made here are overwritten: please "
          f"[suggest them there]({REPO}/blob/main/CONTRIBUTING.md).\n")


def build(output):
    output.mkdir(parents=True, exist_ok=True)
    for old in output.iterdir():  # all formats; .git is a directory
        if old.is_file():
            old.unlink()
    for source, title in PAGES.items():
        text = (ROOT / "docs" / source).read_text(encoding="utf-8")
        (output / f"{file_name(title)}.md").write_text(convert(source, text), encoding="utf-8")
    (output / "_Sidebar.md").write_text(sidebar(), encoding="utf-8")
    (output / "_Footer.md").write_text(FOOTER, encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    build(Path(sys.argv[1]))
