# Plugin settings

How a plugin gets its settings form, what the form supports, and what happens when
someone saves it. For plugin authors; to change the settings of a plugin you use, open
its tab in the web interface ([WEB_INTERFACE_GUIDE.md](WEB_INTERFACE_GUIDE.md)).

## The short version

Put a `config_schema.json` in the plugin's directory:

```json
{
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "message": {
      "type": "string",
      "default": "Hello!",
      "maxLength": 50,
      "description": "The text to show"
    },
    "refresh_minutes": {
      "type": "integer",
      "default": 15,
      "minimum": 1,
      "maximum": 240,
      "description": "How often to fetch new data"
    }
  }
}
```

The web interface turns it into a form on the plugin's own tab. The values are saved in
`config/config.json` under the plugin's id, and the plugin reads them with
`self.config.get("message", "Hello!")`.

The file name is fixed, and no manifest field points to it. A plugin without a schema
still gets a tab, with plain inputs for the keys already in its section of
`config.json`, and its settings are not checked.

## Field types

| Schema | Shown as |
|---|---|
| `"type": "boolean"` | Switch |
| `"type": "integer"` or `"number"` | Number input, with `minimum` and `maximum` |
| `"type": "string"` | Text input, with `minLength` and `maxLength` |
| `"enum": ["small", "large"]` | Dropdown |
| `"type": "array"` of simple values | Text input, values separated by commas |
| `"type": "object"` with `properties` | A section that folds |
| Any field with `"x-widget"` | The widget with that name: colour picker, slider, file upload, table of rows and more |

An RGB colour, as an example of an array with limits:

```json
"color": {
  "type": "array",
  "items": {"type": "integer", "minimum": 0, "maximum": 255},
  "minItems": 3,
  "maxItems": 3,
  "default": [255, 255, 255],
  "x-widget": "color-picker",
  "description": "Text colour"
}
```

### Extra keywords

| Keyword | Does |
|---|---|
| `x-widget` | Chooses the input. All names, and how to make your own: [widget guide](../web_interface/static/v3/js/widgets/README.md) |
| `x-secret: true` | An API key or password: masked in the form and stored in `config/config_secrets.json`. The plugin reads it with plain `self.config.get(...)` |
| `x-advanced: true` | Moves a top-level setting to the folded **Advanced Settings** |
| `x-options.labels` | Nicer texts for the choices of an `enum` |
| `x-display: "hidden"` | Keeps a key in the schema without showing it |
| `x-propertyOrder` | A list of keys: the order of the fields, instead of the order in the file |

More on `x-options`, `x-advanced` and `x-display` is in the
[widget guide](../web_interface/static/v3/js/widgets/README.md#schema-keywords-the-form-understands).

### Writing a good schema

- Give every field a `description`: it is the help text users see.
- Give every field a `default` that works. The plugin should show something useful
  before anyone changes a setting.
- Set limits, so a wrong value is refused in the form instead of failing on the panel.
- Put the settings most people change first, and mark the rest `x-advanced`.

## Settings every plugin has

LEDMatrix handles these itself, whether or not the schema names them. The list is
`CORE_PLUGIN_PROPERTIES` in
[`schema_manager.py`](../src/plugin_system/schema_manager.py).

| Setting | Default | Meaning |
|---|---|---|
| `enabled` | `true`; `false` without a `config_schema.json` | Whether the plugin is on |
| `display_duration` | `15` | Seconds it stays on the panel, 1 to 300 |
| `live_priority` | `false` | Take over the panel while the plugin has live content |
| `vegas_participation` | the plugin's own | `"scroll"`, `"pause"` or `"exclude"` in Vegas mode. See [Vegas participation](PLUGIN_API_REFERENCE.md#vegas-participation) |
| `vegas_live` | on | Whether cards already scrolling change with the data. Only for plugins with [live Vegas elements](PLUGIN_API_REFERENCE.md#live-vegas-elements) |
| `vegas_width_pct`, `vegas_overflow`, `vegas_max_width_screens` | none | Vegas card width as a percentage of the panel, `"rotate"` or `"truncate"` when it is too long, and the widest it may be in screens |

You may put `enabled`, `display_duration` and `live_priority` in your schema, for
example to give `display_duration` another default. Don't list them under `required`:
LEDMatrix takes them out again when it checks the settings.

### How often `update()` runs

The first of these that is set: the plugin's `get_update_interval()`,
`update_interval` in its `manifest.json`, `update_interval` in its settings, 60 seconds.
So an `update_interval` setting only changes the schedule of a plugin whose manifest has
none. See [`get_update_interval()`](PLUGIN_API_REFERENCE.md#get_update_interval---optionalfloat).

### Staying on until everything was shown

A plugin that scrolls or has several pages can ask for as much time as it needs. It
overrides `supports_dynamic_duration()`, `is_cycle_complete()` and
`reset_cycle_state()`, and the user can set a limit:

```json
{
  "football-scoreboard": {
    "dynamic_duration": {"enabled": true, "max_duration_seconds": 240}
  },
  "display": {
    "dynamic_duration": {"max_duration_seconds": 180}
  }
}
```

The smaller of the two limits counts, here 180 seconds. A plugin whose normal
`display_duration` is longer than the limit keeps that duration.

## The tab's icon

`icon` in `manifest.json` is a [Font Awesome 6 Free](https://fontawesome.com/icons)
class, style prefix included: `"icon": "fas fa-cloud-sun"`. Without one, the tab shows a
puzzle piece. Emoji, picture files and web addresses don't work, and a misspelled or
Pro-only name shows as a blank space.

## What happens on save

1. The browser checks the form and posts it to `POST /api/v3/plugins/config`.
2. The handler starts from the stored settings and puts the posted fields on top, so a
   field the form doesn't show is never lost. Nested fields have dotted names, such as
   `transition.type`.
3. It fills in missing defaults and checks the result against the schema. If something is
   wrong, it answers `400` with the errors and saves nothing.
4. `x-secret` fields go to `config_secrets.json`, the rest to `config.json`. A secret
   left masked or empty keeps its stored value. The secrets are saved first, then the
   rest. If the second save fails, the answer is an error, but the new secrets stay.
5. The display service sees the changed file within seconds and calls the plugin's
   `on_config_change(new_config)`. No restart is needed.

Other programs can post `{"plugin_id": "...", "config": {...}}` to the same address; see
the [REST API](REST_API_REFERENCE.md#save-plugin-configuration). Settings survive
reinstalling the plugin, because they are not in its directory.

| To change | Look in |
|---|---|
| Loading the tab, masking secrets | [`pages_v3.py`](../web_interface/blueprints/pages_v3.py), `_load_plugin_config_partial` |
| The form | [`plugin_config.html`](../web_interface/templates/v3/partials/plugin_config.html), `render_field` |
| Save, read, schema and reset | [`api_v3/plugin_config.py`](../web_interface/blueprints/api_v3/plugin_config.py) |
| Schema loading, defaults, checks | [`schema_manager.py`](../src/plugin_system/schema_manager.py) |
| Splitting off and masking secrets | [`secret_helpers.py`](../src/web_interface/secret_helpers.py) |
| Widgets | [`widgets/`](../web_interface/static/v3/js/widgets/README.md) |

Buttons that run a script of the plugin are declared in the manifest; see
[PLUGIN_WEB_UI_ACTIONS.md](PLUGIN_WEB_UI_ACTIONS.md).

## When it doesn't work

| Problem | Check |
|---|---|
| No tab | Is the plugin listed under **Plugin Manager**? Reload the page |
| Plain inputs instead of a form | `config_schema.json` is in the plugin's directory and is valid JSON |
| A field is missing or odd | It has a `type`, and its `default` has that type |
| Saving is refused | The message names the field. Compare its value with the schema's limits |
| The plugin ignores a change | It copies settings in `__init__` and has no `on_config_change()` |

To see the form while you work on it, without a panel, use the
[development server](DEV_PREVIEW.md). Wrong or broken settings files are covered in
[Troubleshooting](TROUBLESHOOTING.md#settings-problems).
