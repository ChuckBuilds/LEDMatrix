"""The auto-element prototype: naming, overrides, and leaving Pillow as it was."""

import importlib.util

import pytest
from PIL import Image, ImageDraw, ImageFont

from src.plugin_system import auto_elements as ae

BASE = '''
from PIL import Image

class P:
    def _outlined(self, draw, text, pos, font, fill=(255, 255, 255)):
        for dx in (-1, 1):
            draw.text((pos[0] + dx, pos[1]), text, font=font, fill=(0, 0, 0))
        draw.text(pos, text, font=font, fill=fill)

    def show(self, draw, image, font):
        time_str, city = "12:30", "Tampa"
{extra}        draw.text((2, 0), time_str, font=font, fill=(255, 255, 255))
        self._outlined(draw, city, (2, 16), font)
        icon = Image.new("RGB", (6, 6), (0, 0, 255))
        image.paste(icon, (50, 4))
'''


def _render(tmp_path, overrides=None, extra='', name='plug'):
    root = tmp_path / name
    root.mkdir(exist_ok=True)
    path = root / f'mod{len(extra)}.py'
    path.write_text(BASE.format(extra=extra))
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    image = Image.new('RGB', (64, 32))
    draw = ImageDraw.Draw(image)
    draw.fontmode = '1'  # unsmoothed, as on the panel
    with ae.capture(root, overrides) as cap:
        mod.P().show(draw, image, ImageFont.load_default())
    return image, cap.elements


def test_elements_are_named_after_the_code_that_drew_them(tmp_path):
    _, found = _render(tmp_path)
    # The helper's caller owns the text, not the helper.
    assert set(found) == {'show.time', 'show.city', 'show.icon'}
    assert found['show.city']['samples'] == ['Tampa']


def test_a_new_draw_does_not_rename_the_others(tmp_path):
    _, before = _render(tmp_path)
    _, after = _render(tmp_path, extra='        draw.text((30, 0), "new", font=font)\n')
    assert set(after) - set(before) == {'show.new'}
    assert set(before) <= set(after)


def test_no_overrides_draws_the_same_pixels(tmp_path):
    plain, _ = _render(tmp_path)
    zero, _ = _render(tmp_path, {'*': {'x_offset': 0, 'y_offset': 0}})
    assert plain.tobytes() == zero.tobytes()


@pytest.mark.parametrize('key', ['show.time', 'show.city', 'show.icon'])
def test_an_offset_moves_only_its_element(tmp_path, key):
    hidden, _ = _render(tmp_path, {key: {'visible': False}})
    plain, _ = _render(tmp_path)
    moved, _ = _render(tmp_path, {key: {'x_offset': 3}})
    from PIL import ImageChops
    here = ImageChops.difference(plain, hidden)
    there = ImageChops.difference(moved, hidden)
    assert here.getbbox()
    assert there.crop((3, 0, 64, 32)).tobytes() == here.crop((0, 0, 61, 32)).tobytes()


def test_recolouring_keeps_the_black_outline(tmp_path):
    image, _ = _render(tmp_path, {'show.city': {'text_color': [255, 0, 0]}})
    plain, _ = _render(tmp_path)
    row = image.crop((0, 16, 40, 32))
    assert (255, 0, 0) in {c for _, c in row.getcolors()}
    # Outline pixels stay black, so the lit area is unchanged.
    lit = [bool(sum(p)) for p in row.getdata()]
    assert lit == [bool(sum(p)) for p in plain.crop((0, 16, 40, 32)).getdata()]


def test_pillow_is_restored_even_after_an_error(tmp_path):
    before = (ImageDraw.ImageDraw.text, Image.Image.paste, Image.Image.alpha_composite)
    with pytest.raises(ValueError):
        with ae.capture(tmp_path):
            raise ValueError
    assert (ImageDraw.ImageDraw.text, Image.Image.paste,
            Image.Image.alpha_composite) == before


def test_drawing_by_core_is_not_an_element(tmp_path):
    with ae.capture(tmp_path) as cap:
        ImageDraw.Draw(Image.new('RGB', (64, 32))).text((0, 0), 'core')
    assert cap.elements == {}
