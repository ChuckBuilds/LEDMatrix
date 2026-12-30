"""The examples in the plugin author docs work.

People and coding assistants copy them, so a broken example becomes a broken
plugin.
"""

import ast
import json
import re
import subprocess
import textwrap
from pathlib import Path

import pytest

from src.plugin_system.testing.harness import render_plugin_matrix

ROOT = Path(__file__).resolve().parent.parent
DOCS = sorted(p for p in (ROOT / "docs").glob("*.md")
              if "PLUGIN" in p.name and p.name != "PLUGIN_ARCHITECTURE_SPEC.md")
PYTHON_BLOCK = re.compile(r"^```python\n(.*?)^```", re.S | re.M)


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: p.name)
def test_python_examples_parse(doc):
    for block in PYTHON_BLOCK.findall(doc.read_text(encoding="utf-8")):
        ast.parse(block)


@pytest.mark.parametrize("doc", ["PLUGIN_API_REFERENCE.md", "ADVANCED_PLUGIN_DEVELOPMENT.md"])
def test_scrolling_example_renders_and_scrolls(doc, tmp_path):
    text = (ROOT / "docs" / doc).read_text(encoding="utf-8")
    block, = (b for b in PYTHON_BLOCK.findall(text)
              if "def __init__" in b and "set_scrolling_image(" in b)
    imports, methods = block.split("def __init__", 1)
    (tmp_path / "manager.py").write_text(
        "from src.plugin_system.base_plugin import BasePlugin\n" + imports
        + "class DocExample(BasePlugin):\n    def update(self):\n        pass\n\n"
        + textwrap.indent("def __init__" + methods, "    "), encoding="utf-8")
    manifest = {"id": "doc-example", "name": "Example", "version": "1.0.0",
                "entry_point": "manager.py", "class_name": "DocExample",
                "display_modes": ["doc-example"]}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    # Core calls display() only once a second unless the plugin says it scrolls.
    assert "self.enable_scrolling = True" in methods
    for result in render_plugin_matrix("doc-example", tmp_path, {"enabled": True}):
        assert result.ok, result
        assert result.image.getbbox(), "nothing was drawn"


def test_dev_script_can_replace_a_link_to_nowhere(tmp_path):
    """PLUGIN_DEVELOPMENT_GUIDE.md: "Broken Symlink"."""
    script = tmp_path / "scripts" / "dev" / "dev_plugin_setup.sh"
    script.parent.mkdir(parents=True)
    script.write_bytes((ROOT / "scripts" / "dev" / "dev_plugin_setup.sh").read_bytes())
    link = tmp_path / "plugins" / "gone"
    link.parent.mkdir()
    link.symlink_to(tmp_path / "missing")

    def run(*args):
        return subprocess.run(["bash", str(script), *args], cwd=tmp_path, text=True,
                              capture_output=True, stdin=subprocess.DEVNULL, timeout=30)

    assert "BROKEN SYMLINK" in run("status").stdout
    assert run("unlink", "gone").returncode == 0
    assert not link.is_symlink()
