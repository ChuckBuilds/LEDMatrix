# Plugin Composer

Make a plugin without writing code: open **Plugin Composer** (`/composer`) in
the web interface, put things on the display, and click **Install**. To change
the look of a plugin you already have, use the Layout Editor instead
([PLUGIN_ELEMENT_STYLING.md](PLUGIN_ELEMENT_STYLING.md)).

## Quick start

1. **Templates** → *Live Scoreboard* or *Live Weather*, or start blank.
2. **Connect data** and choose a source (below). Click **Get data** to see its
   current values, then click a value to put it on the display.
3. Drag things where you want them. A value listed under *Live Data* can also
   be dragged onto the display again.
4. Name the plugin, click **Install**, then enable it in the Plugin Manager.

## Data sources

| Source | You choose | Needs a key |
|---|---|---|
| Sports scores | League and team: the live game, else the latest, else the next | No |
| Weather | City and state, or ZIP code; blank uses the display's location | No |
| Crypto price | Coin and currency | No |
| Home Assistant | Address, then any sensor or device | Access token |
| Any web address | An address that returns JSON, then any value in it | If the site does |

Text can mix words and values: `H {weather_high}  L {weather_low}`. Gauges,
progress bars and pips use the number in a value (`72°` is 72). Bind a
Countdown to the sports source's *Start time (for Countdown)*.

## Logos and icons

Sports scores have a logo for your team, the opponent, and the home and away
team; Weather has an icon for now and for tomorrow. Click one under **Get data**
like any other value and it follows the game or the sky. For a picture that
stays the same, add a **Picture** and choose a team or an icon.

A picture keeps its proportions inside its box. Logos are the ones the
scoreboard plugins use, downloaded once when missing; until then the team's
abbreviation is shown.

## What the plugin does with them

- Each choice (team, city, address) is a setting of the finished plugin, so
  someone you share it with picks their own without opening the Composer.
- Sports refresh every 30 seconds during a game and rarely otherwise; weather
  every 15 minutes. You choose for Home Assistant and web addresses.
- When a source stops answering, the last good values stay up for six hours,
  restarts included. After that, and before the first answer, a value shows `--`.
- **API keys** are saved in `config/config_secrets.json` when you install. They
  are never in the design, an exported file or the ZIP. A key pasted as part of
  a web address is moved to the key box.

The Composer's *Get data* button will not fetch from the device it runs on
(`localhost`); use the address on your network. Installed plugins have no such
limit.

Plugins with live data need a LEDMatrix version that has
`src/common/plugin_data.py`, which does the fetching.

## Saving, sharing and backups

- **Save draft** (Ctrl+S) keeps an unfinished design on the LEDMatrix. Open it
  from any device under **Open**. Installing the plugin removes its draft,
  because the design is then kept with the plugin.
- An installed plugin is marked **Made in Composer** in the Plugin Manager.
  **Edit in Composer** takes the place of Update: no store has a copy.
- **ZIP** downloads the plugin to share. The other person installs it with
  *Plugin Manager → Install a Shared Plugin*, or opens it in the Composer to
  change it first. Only the design in the ZIP is used and the plugin's code is
  generated again, so changes made by hand to `manager.py` are not shared, and
  a stranger's ZIP cannot run code of its own. They are shown what it gets data
  from before it is installed.
- **Backups** include plugins made in the Composer, hand edits too, and drafts.
  A restore puts back the ones that are missing and leaves installed ones alone.

- Installing a new version over a plugin that is on makes the display load it.
  If that is not possible, you are told to restart the display.

## Submitting to the store

**Submit** downloads a ZIP made for the store and opens a filled-in GitHub form.
Drag the ZIP into the form and post it; a maintainer reviews it. Nothing is
sent until you post, and you need a GitHub account.

The ZIP has a README, no API keys, and no weather location, so each person's own
is used. It cannot be made for a plugin that only works in your home: one with
Home Assistant values, or an address on your own network. To change a plugin
that is in the store, raise its version and submit it again under the same id.

## Adding a source type

Add an entry to `CATALOG` (settings and values) and a function to `FETCHERS` in
`src/common/plugin_data.py`. The Composer, the generated settings and the
plugin all read from there. Raise `DataError` with a message for the user when
something is wrong, and never put a key in it.
