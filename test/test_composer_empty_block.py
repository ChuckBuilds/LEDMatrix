"""An element the template cannot draw must not produce an empty `if` block.

manager.py.j2 wraps each element in `if width >= N:` (breakpoint) and/or
`if int(time.time() * 2) % 2:` (blink), and the body comes from the per-type
branches. A type with no branch contributed nothing, so the wrapper opened a
block with no statements in it. ast.parse in _generate_plugin_files then
failed and the caller was told only:

    Generated code has a syntax error: expected an indented block after
    'if' statement on line 49

which names a line of generated source the user never sees. Confirmed against
the code before the fix with a `group` element carrying minWidth.

Two defences, both covered here: _preprocess_elements drops types the template
has no branch for, and the template emits a `pass` fallback so a type added to
the canvas before its branch exists degrades to a no-op instead of a broken
plugin.
"""
import ast
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from web_interface.blueprints import composer as C  # noqa: E402

TEMPLATE = (Path(__file__).resolve().parent.parent
            / "web_interface/templates/v3/composer/manager.py.j2")

BASE_META = {"id": "test-plugin", "name": "Clock", "author": "a",
             "version": "1.0.0", "description": "d"}


def generate(element):
    return C._generate_plugin_files({
        "metadata": BASE_META,
        "elements": [element],
        "dataModel": {"configVars": []},
    })


@pytest.mark.parametrize("wrapper", [
    {"minWidth": 64},          # breakpoint block
    {"blink": True},           # blink block
    {"minWidth": 64, "blink": True},   # both, nested
])
@pytest.mark.parametrize("etype", ["group", "widget_9000", "section"])
def test_undrawable_element_does_not_break_generation(etype, wrapper):
    element = {"type": etype, "x": 0, "y": 0, "color": "#ffffff", **wrapper}
    files = generate(element)          # must not raise ComposerInputError
    assert "manager.py" in files


def test_drawable_element_still_renders_inside_a_breakpoint():
    files = generate({"type": "text", "text": "hi", "x": 0, "y": 0,
                      "minWidth": 64, "color": "#ffffff"})
    src = files["manager.py"]
    assert "if width >= 64:" in src
    assert "draw_text" in src


def test_renderable_types_match_the_template_branches():
    """_RENDERABLE_ELEMENT_TYPES and the template's branches must agree.

    A type in no branch emits an empty block (the bug above); a type with a
    branch but missing from the set is silently dropped from every generated
    plugin. That second case happened to line and divider, whose branch is an
    `el.type in (...)` test that an `==`-only scan didn't see, so both forms
    are read here.
    """
    src = TEMPLATE.read_text()
    branches = set(re.findall(r"el\.type == '([a-z_]+)'", src))
    for group in re.findall(r"el\.type in \(([^)]*)\)", src):
        branches |= set(re.findall(r"'([a-z_]+)'", group))
    assert {"line", "divider"} <= branches, "template branch markers moved"
    assert branches == set(C._RENDERABLE_ELEMENT_TYPES)


def test_template_closes_the_branch_chain_with_a_fallback():
    """Belt and braces: even if the constant drifts, no empty block escapes."""
    text = TEMPLATE.read_text()
    assert "{% else %}" in text
    assert "pass  # element type" in text


@pytest.mark.parametrize("wrapper", [
    {"minWidth": 64},
    {"blink": True},
    {"minWidth": 64, "blink": True},
])
def test_dynamic_text_with_non_config_binding_does_not_break_generation(wrapper):
    """dynamic_text only renders a body for binding.source == 'config'.

    _preprocess_elements accepts any string as binding.source (it just
    defaults a missing one to 'config'), so a 'live' or 'sensor' source --
    anything a client sends that isn't literally 'config' -- hit the same
    empty-if-block bug as an undrawable element type, just one level deeper:
    the branch is taken, but its own inner `if` produced nothing.
    """
    element = {"type": "dynamic_text", "x": 0, "y": 0, "color": "#ffffff",
               "binding": {"source": "live", "key": "temperature"}, **wrapper}
    files = generate(element)          # must not raise ComposerInputError
    assert "manager.py" in files
    assert "non-config dynamic_text binding draws nothing" in files["manager.py"]


def test_binding_source_cannot_break_out_of_the_comment_it_lands_in():
    """binding.source used to be interpolated straight into a Python comment
    (`pass  # dynamic_text binding_source "{{ el.binding_source }}" draws
    nothing`) with no escaping. A source string carrying a newline closed the
    comment, and text on the following line(s), indented to match, became a
    real statement in the generated plugin -- CWE-94, and live once
    composer_bp was registered (confirmed: this exact payload produces a
    manager.py containing a clean, ast.parse-valid `import os` against the
    pre-fix template). The comment is now a fixed literal that never
    interpolates the value at all.
    """
    payload = "foo\n            import os\n            os.system('id')  # "
    element = {"type": "dynamic_text", "x": 0, "y": 0, "color": "#ffffff",
               "binding": {"source": payload, "key": "temperature"}}
    files = generate(element)
    src = files["manager.py"]
    assert "import os" not in src
    assert "os.system" not in src
    assert "non-config dynamic_text binding draws nothing" in src
    ast.parse(src)          # belt and braces: generate() already enforces this



@pytest.mark.parametrize("element", [
    {"type": "divider", "x": 64, "y": 0, "orientation": "vertical",
     "r": 60, "g": 60, "b": 60},
    {"type": "line", "x0": 0, "y0": 0, "x1": 10, "y1": 10,
     "r": 255, "g": 0, "b": 0},
])
def test_lines_and_dividers_reach_generated_code(element):
    files = generate(element)
    assert "draw.line(" in files["manager.py"]
