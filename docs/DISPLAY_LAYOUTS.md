# Several displays of different sizes (design)

**Status, 2027-01-01: steps 1 to 3 [of 4](#in-what-order) are built**: the list of
displays, `mirror` across different sizes, and one scroll across different heights. What works today is in [NETWORK_DISPLAY.md](NETWORK_DISPLAY.md#several-displays).

The goal: one LEDMatrix server drives any mix of displays. They can continue one
another's scroll, show the same thing, or each have plugins of their own, whatever
their sizes.

## Three words

| Word | What it is | Has |
| --- | --- | --- |
| **Display** | One device with panels | A name, an address, a size in pixels, LED spacing, frames per second |
| **Screen** | One or more displays that belong together | Its displays from left to right, an arrangement, and what it shows |
| **Copy** | One plugin running at one size | The size it was started with |

Everything asked for so far is a combination of these:

| Wish | Setup |
| --- | --- |
| One scroll across all displays | One screen, `chain` |
| The same everywhere, drawn to fit each | One screen, `mirror` |
| A display with only one plugin | A screen of its own that shows that plugin |
| Two chained, one separate | Two screens |

## Settings

In the end they look like this. `type`, `show` and a second screen come with
later steps; [CONFIG_REFERENCE.md](CONFIG_REFERENCE.md#displays-and-screens) has what is
read now.

```json
"displays": {
  "esp32": {"name": "Shelf", "type": "network", "address": "192.168.1.50",
            "width": 128, "height": 32, "pitch_mm": 2.5, "fps": 60}
},
"screens": [
  {"id": "main", "arrangement": "chain", "displays": ["esp32", "devpi", "hdpi"],
   "show": {"type": "vegas"}},
  {"id": "door", "arrangement": "mirror", "displays": ["door"],
   "show": {"type": "plugins", "plugins": ["clock-simple"]}}
]
```

Rules that keep this open to change:

- **Displays are named by id, not by place.** Moving one changes only the order in its
  screen, and its address and size stay.
- **`arrangement` and `show.type` are words from a list.** A new kind is a new word. An
  unknown one is refused with a message, not guessed at.
- **A display is in one screen at most.** Two senders to one display clash.
- **One place reads this**, a module without drawing or network code. The renderer, the
  web interface and the checks all ask it.
- **Keys it doesn't know are kept** when the Display tab is saved.
- **Addresses in `display.output` keep working**, read as one screen. A Pi with its own panels needs
  no change.

## One copy of a plugin for each size

Tried on 2026-12-30 with all 51 plugins of the store's main repository, at 128x32,
192x48 and 512x64. One running plugin was asked for every size, and compared pixel by
pixel with a copy started at that size:

| Result | Plugins |
| --- | --- |
| The same | 22 |
| Wrong: stretched logos, or the layout of another size | 21, among them most scoreboards, stocks, odds, weather and flights |
| Can't be compared, different every time | 2 |
| Nothing to show in the test | 6 |

Many plugins work out sizes, fonts and logos once, when they start. So each size gets
its own copy. That needs no change to any plugin. Displays of the same size share one.

The copies share the cache of downloaded data. With one after another, the first
updates took 6.5 s for 49 plugins together, and those of the second and third size about 1 s
each. Drawing took under 1 s for each size. This was on a desktop PC.

## Chain: one strip, drawn at every height

Each display is a window on one long strip. The strip exists once for every height, all
of them as wide and at the same position (`src/vegas_mode/joined.py`):

- **An item starts at the same place at every height.** Its slot is as wide as its widest
  version, so nothing overlaps. Smaller displays have a larger gap after it.
- **Items, not plugins, are kept in step.** Scoreboards return the same number of games
  at every size. When a plugin's numbers differ, all of its items count as one.
- **The leader runs the ticker for all.** It asks the copies for a plugin's images, puts the
  versions above one another in one image, and from there on it is the ticker of one
  high display. It sends every display its part, and the copies send nothing meanwhile.
  With one clock and one sender nothing can drift apart.
- **All get every frame**, at the rate of the slowest display.

**Different LED spacing.** With a `pitch_mm` for every display, the strip is finer than the
pixels: a pixel takes a whole number of its columns, in proportion to the spacing (`step`:
5 for 2.5 mm, 8 for 4 mm). Each display is sent one of each of its pixels' columns, so
it shows its own pixels unchanged at any position, and nothing is blurred. Speed and gaps are
multiplied by the smallest step. The strip takes that many times the memory, on the server.
Without spacings every step is 1. The space between displays is left out.

While an item crosses from one display to another of a different height, its two parts
are drawn at different sizes. Displays also don't refresh at exactly the same moment.

Outside Vegas mode, a plugin isn't cut up across different heights: each display shows
it at its own size. Neighbours of the same height share one wide picture.

## Where it runs

**Each size is a process of its own** (`src/copies`). The first display's is the display
service itself, the *leader*. It starts one more, a *copy*, for each other size.

- **A copy is the whole program**, with `LEDMATRIX_COPY=192x48` in its environment.
  `display_layout.drawn_here` then gives it only the displays of that size, and all
  that asks for the size of the picture follows from that.
- **It decides nothing.** The leader tells it over a socket pair what is on: the mode,
  on or off, the brightness, on-demand, the ticker, a plugin to load again. It
  answers when its plugin has finished its cycle, and the leader waits for that.
- **What a process says of itself exists once for each**: status files and some cache
  keys have the size in their name (`src/copies/identity.py`). Downloaded data is shared.
- **Copies start one after another**, so that each finds what the one before downloaded.
  One that ends, or whose render loop stops for 90 seconds, is started again.

This was first meant to be one process for all sizes of a screen. But the display
manager exists once per process, and enabling, reloading and showing a plugin
on demand all count on one instance of each. With processes none of that changes, a crash
stops one size only, and several processor cores are used.

Later, each screen will have a leader of its own.

On a Pi with its own panels, one screen stays the limit until measured.

## In what order

Each step is useful without the next, and is documented and tested when it is merged.

1. **Settings and the list of displays (built).** The module that reads them, moving from
   `display.output`, and a list on the Display tab: add, find, name, move up and down.
2. **A copy for each size, and `mirror`** across different sizes (built).
3. **`chain`** in Vegas mode, across different heights (built).
4. **Several screens**, each with its own plugins.

Possible later without changing the above: displays above one another, a screen that
takes over for a live game, other settings for the same plugin on two screens.

## Open questions

- Does each screen have its own plugin settings, or only its own choice of plugins?
  Step 4 begins with the choice only.
- What does the web interface preview when there are several screens? With several
  sizes it shows the first one; the others already write their preview files.
- Live updates of items already on the strip have to reach every height together. Until
  then they are off for a ticker across several heights.
