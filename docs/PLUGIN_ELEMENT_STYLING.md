# Per-element styling for plugin authors

Users want to change the font, size and colour of individual things on screen,
nudge them a few pixels, hide the ones they do not care about, and scale a logo
down. This is the one system that does that, and a plugin joins it by
**declaring elements in its `config_schema.json`** — not by writing a style
resolver, a font cache or a web form.

The short version:

```jsonc
"customization": {
  "type": "object",
  "title": "Display Customization",
  "x-style-elements": {
    "score_text": {
      "title": "Score",
      "font":  { "default": "PressStart2P-Regular.ttf" },
      "size":  { "default": 10, "min": 4, "max": 16 },
      "color": { "default": [255, 255, 255] },
      "offsets": true,
      "visible": true,
      "align": true
    },
    "home_logo": { "title": "Home logo", "offsets": true, "scale": true }
  },
  "x-style-modes": ["live", "upcoming", "recent"]
}
```

That is the whole declaration. The core expands it into a full JSON Schema, the
web UI renders a compact style editor with a row per element, and the values
land in `config.json` under the keys you named.

## What each key does

| Key | Effect |
|---|---|
| `font` | Font picker listing every shipped **and user-uploaded** font. |
| `size` | Number field. `min`/`max` also cap which fixed-size fonts are offered. |
| `color` | Colour swatch; stored as `[r, g, b]`. |
| `offsets` | X/Y nudge, stored under `customization.layout.<element>`. |
| `visible` | Show/hide toggle. |
| `align` | `left` / `center` / `right`. |
| `scale` | Size multiplier, for logos and images. Also under `layout`. |

`x-style-modes` is optional. Declare it and every element gains a per-mode
override tab — a scoreboard can then style its live, upcoming and recent cards
separately. **A mode field left blank means "inherit", not zero.**

## Reading the values

Every plugin inherits `BasePlugin.styles`, which finds your `config_schema.json`
on its own:

```python
style = self.styles.style(
    "score_text",
    classic_font="PressStart2P-Regular.ttf",   # what you shipped
    classic_size=10,
    classic_color=(255, 255, 255),
)
if style.visible:
    draw.text((x + style.offset[0], y + style.offset[1]),
              text, font=style.font, fill=style.color)
```

For a specific mode, use `self.styles_for("recent")`, or set
`STYLE_MODE = "recent"` on the class and keep calling `self.styles`.

### The one rule that matters

**Pass your shipped values as the `classic_*` arguments.** The resolver returns
them verbatim unless the user actually changed something, which is what keeps an
untouched install rendering byte-identically. It can tell the difference because
a value only counts as user-forced when it *differs from the schema default* —
the save path writes the full default object into `config.json` on every save,
so "present in config" proves nothing.

Never compare against the default yourself; that rule lives in exactly one place.

### Stateless readers

For helpers handed a config dict rather than a plugin instance:

```python
from src.element_style import (element_color, element_visible,
                               element_align, element_scale, layout_offset)

colour = element_color(config, "score_text", (255, 255, 255), mode)
shown  = element_visible(config, "records", True, mode)
dy     = layout_offset(config, "score", "y_offset", 0, mode)
```

## Sports scoreboards

`SportsCoreSharedMixin` wires most of this up already. Two things to know:

* **Name your draws.** `_draw_text_with_outline(..., element="score_text")`
  resolves the colour by name *and* honours the visibility toggle. Without it
  the colour has to be guessed from the identity of the font object, which
  cannot tell two elements apart when they share a face — the case every
  bitmap font is in.
* **Modes are free.** Live/upcoming/recent are separate instances, so setting
  `SKIN_MODE` on each is enough; no call site passes a mode.

## Adopting an existing hand-written block

If your schema already spells out `font` / `font_size` / `text_color` per
element longhand, **you do not need to change anything**. The core recognises
that shape and upgrades it in place: the style editor, the real font picker
(including uploaded fonts) and per-mode overrides all appear on a core update.
Add `x-style-modes` if you want the mode tabs.

## Fonts, and why size is sometimes locked

32 of the 35 shipped fonts are fixed-strike BDF bitmaps: they render at exactly
one pixel size and ignore `font_size`. The picker knows which, and the editor
locks the size field to the native size and labels it `fixed`. A font too tall
for the `max` you declared is not offered at all.

Uploaded fonts (Fonts tab) land in `assets/fonts/` and appear in the picker
automatically.

## The Layout Editor

Everything declared here is also editable by pointing at it: **Layout Editor**
in the web UI nav (`/composer/layout/<plugin-id>`, or *Edit visually* above a
plugin's style editor). It shows the plugin's real output, rendered by the
core, and lets the user click an element, drag it, nudge it with the arrow
keys, and change its font, size and colour. Saving writes the same
`customization.*` values the style editor does, through the normal config
save, so nothing about your plugin changes.

The editor finds your elements without any extra code. It re-renders the
screen with one element changed at a time -- a probe colour for a text
style, an offset that pushes a layout element off the panel -- and diffs the
frames (`src/plugin_system/layout_preview.py`). For that to work well:

* **Honour every setting you declare.** An element whose offset or colour
  your code ignores cannot be found, and is listed as "not on this screen".
* **Ship `test/harness.json` fixtures.** The editor renders with them (and
  their frozen clock), so a scoreboard shows a game in the off-season.
  Without fixtures it renders live data, which may be an empty screen.
* **Name the style and layout entries for the same thing alike** where you
  can (`status_text` in both). The editor folds a style into the element it
  draws either by name or by pixels, but a shared name is unambiguous.

Rendering runs in a subprocess with a timeout, so a plugin that hangs or
crashes costs one preview, not the web UI.

### The scrolling ticker

A plugin that supplies its own ticker content (`get_vegas_content()` or a
`scroll_helper`) gets an extra screen in the layout editor, "Scrolling ticker".
It shows the start of what that plugin puts in Vegas scroll, built by the same
code the display uses. If your ticker cards are drawn separately from your
normal screens, read the same `customization` settings in both, or an edit
will only show in one of them.

### Plugins that declare no layout elements

A plugin with nothing movable, or only text styles, can still be opened. The editor finds the text and
images it draws and lets the user move, recolour and hide them, with no
change to the plugin (`src/plugin_system/auto_elements.py`). Edits are stored
under `customization.auto`, keyed by the method and variable that drew them:

```json
"customization": {"auto": {"display.cd_name": {"y_offset": -3}}}
```

Declaring real elements is still better, and replaces this for your plugin:

* detected elements have no font or size setting;
* renaming the variable or method orphans the user's edit;
* shapes, and text drawn pixel by pixel, are not found;
* everything one line draws in a loop is a single element.

When you declare layout elements, edits under `customization.auto` stop applying.

### Saved layouts and presets

The editor's **Layout** menu switches between named looks for a plugin:

| Source | Where it lives | Who makes it |
|---|---|---|
| **Default** | The plugin's code and schema defaults | The plugin author |
| **Presets** | `<plugin>/layouts/<name>.json`, shipped with the plugin | The plugin author |
| **Saved layouts** | `config/layouts/<plugin-id>/<name>.json` (included in backups, restored with the config) | The user |

Choosing one previews it; **Save** puts it on the display by writing its
values into `config.json` under `<plugin>.customization`, the same keys a
hand edit writes. Plugins need no code to support layouts.

A layout file is plain JSON:

```json
{
  "format": 1,
  "name": "Big score",
  "description": "",
  "plugin": "hockey-scoreboard",
  "plugin_version": "1.55.5",
  "panel": [128, 32],
  "customization": { "score_text": { "font_size": 10 }, "layout": { "score": { "y_offset": -2 } } }
}
```

* Only fields the plugin's schema declares for its elements are kept, and
  only where they differ from the default. Anything else (teams, API keys,
  unknown keys) is dropped on save and import, so a shared file can only
  change the look.
* **Export** downloads the current look as a file; **Import** loads one.
* A layout made for another panel size is scaled when loaded: x offsets by
  the width ratio, y offsets by the height ratio, font sizes by the smaller
  ratio, clamped to the schema's limits. The editor says when it scaled
  one. Pixel layouts rarely scale perfectly, especially down to 64×32, so
  check the result before saving.
* To ship a preset, design it in the editor, export it, and commit the
  file to `layouts/` in your plugin (the file name, lower-case letters,
  digits and dashes, is its id).

## Checklist

1. Declare `x-style-elements` (and `x-style-modes` if you have modes).
2. Read through `self.styles`, passing your shipped values as `classic_*`.
3. Honour `style.visible`, `style.offset` and `style.scale` where they apply.
4. Open it in the Layout Editor: every element should get a box.
5. Confirm an untouched config renders identically:
   `python scripts/check_plugin.py --plugin <id>`.
6. Monorepo plugins: bump `manifest.json` and run `python update_registry.py`.

See also: [docs/PLUGIN_CONFIGURATION_GUIDE.md](PLUGIN_CONFIGURATION_GUIDE.md),
[docs/FONT_MANAGER.md](FONT_MANAGER.md).
