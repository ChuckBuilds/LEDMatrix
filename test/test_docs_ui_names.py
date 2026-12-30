"""Buttons, tabs and settings the user guides name exist in the web interface.

Only names in bold that the text says to use are checked: "choose **Save**",
"the **Display** tab". The rest of the bold text is emphasis.
"""
import html
import re
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web_interface"
GUIDES = ["README.md"] + [f"docs/{name}.md" for name in (
    "ADVANCED_FEATURES", "DISPLAY_SETTINGS", "DOCKER", "GETTING_STARTED", "HARDWARE",
    "LOW_MEMORY_BOARDS", "NETWORK_DISPLAY", "PLUGIN_COMPOSER", "PLUGIN_STORE_GUIDE",
    "STARLARK_APPS_GUIDE", "TROUBLESHOOTING", "WEB_INTERFACE_GUIDE", "WIFI_NETWORK_SETUP", "WLED")]
#: Buttons of other programs, and names of plugins.
ELSEWHERE = {
    "docs/DOCKER.md": {"Open Web UI", "Add Container"},
    "docs/GETTING_STARTED.md": {"PowerShell"},
    "docs/WEB_INTERFACE_GUIDE.md": {"Hockey Scoreboard"},
    "docs/WLED.md": {"2D Configuration", "1st LED", "HUB75 Matrix"},
}
NAME = r"\*\*([^*\n]{2,50})\*\*"
USED = [
    re.compile(r"\b(?:[Cc]hoose|[Cc]lick(?: on)?|[Pp]ress|[Oo]pen|[Uu]ntick|[Tt]ick|[Ss]witch o(?:n|ff)|"
               r"[Tt]urn o(?:n|ff)|[Rr]aise|[Uu]nder|[Ss]et(?: your| the)?)\s+(?:the\s+)?" + NAME),
    re.compile(NAME + r"\s+(?:tab|button|section|toggle)\b"),
]


def _plain(text):
    return re.sub(r"[^a-z0-9]+", " ", html.unescape(text).lower()).strip()


@lru_cache(maxsize=None)
def _interface():
    files = [*WEB.glob("templates/**/*.html"), *WEB.glob("static/v3/**/*.js")]
    text = " ".join(path.read_text(encoding="utf-8", errors="ignore") for path in files)
    # Also as it is: a "<" in a script can look like the start of a tag.
    return f" {_plain(re.sub(r'<[^>]+>', ' ', text))} {_plain(text)} "


def _names(text):
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    text = re.sub(r"\s*\n\s*", " ", text)  # a name can follow a line break
    for pattern in USED:
        for name in pattern.findall(text):
            yield from (part.strip(" .:") for part in re.split(r"→|>", name))


def test_the_guides_name_what_the_web_interface_shows():
    unknown = []
    for guide in GUIDES:
        for name in _names((ROOT / guide).read_text(encoding="utf-8")):
            if name not in ELSEWHERE.get(guide, ()) and f" {_plain(name)} " not in _interface():
                unknown.append(f"{guide}: {name}")
    assert not unknown, "The web interface has no such name"


def test_a_wrong_name_is_found():
    names = list(_names("Open the **Display** tab, then choose\n**Restart Everything**. **Note:** x"))
    assert sorted(set(names)) == ["Display", "Restart Everything"]
    assert " display " in _interface() and " restart everything " not in _interface()
