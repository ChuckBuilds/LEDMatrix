# Display settings

Every setting of the panel itself: size, wiring, brightness, colour and timing. You
can change them on the **Display** tab of the web interface. For all other settings,
see [CONFIG_REFERENCE.md](CONFIG_REFERENCE.md).

If you are copying my exact setup, you can likely leave the defaults alone. However, if you have different hardware or want to customize the display behavior, these settings allow you to fine-tune the LED matrix configuration.

The display settings are located in `config/config.json` under the `"display"` key and are organized into three main sections: `hardware`, `runtime`, and `display_durations`.

The defaults below are the values in `config/config.template.json`. They are what applies when you haven't set a key: on every load, LEDMatrix adds any key your `config.json` lacks from the template, so `DisplayManager`'s own fallbacks are never reached on a normal install.

The web UI and the config API refuse values the rgbmatrix library can't start with. If one is written into `config.json` by hand anyway, the display logs which setting it is (`Failed to initialize RGB Matrix` in `sudo journalctl -u ledmatrix`), runs in fallback mode, and the Display tab shows the message.

## Hardware Configuration (`display.hardware`)

These settings control the physical hardware configuration and how the matrix is driven.

### Basic Panel Configuration

- **`rows`** (integer, default: 32)
  - Number of LED rows (vertical pixels) in each panel
  - Common values: 16, 32, 48, 64
  - An even number from 8 to 64, the most the rgbmatrix library drives per panel
  - Must match your physical panel configuration

- **`cols`** (integer, default: 64)
  - Number of LED columns (horizontal pixels) in each panel
  - Common values: 32, 64, 96, 128
  - At least 16, with no upper limit
  - Must match your physical panel configuration

- **`chain_length`** (integer, default: 2)
  - Number of LED panels chained together horizontally
  - 1 to 255 (the library's Python binding stores it in one byte); longer chains lower the refresh rate
  - If you have 2 panels side-by-side, set to 2
  - If you have 4 panels in a row, set to 4
  - Total display width = `cols × chain_length`

- **`parallel`** (integer, default: 1)
  - Number of parallel chains (panels stacked vertically)
  - Use 1 for a single row of panels
  - Use 2 if you have panels stacked in two rows
  - 1–3, and no more than your `hardware_mapping` has outputs: `regular` and `classic` have 3 (e.g. the Adafruit Triple LED Matrix Bonnet); `adafruit-hat`, `adafruit-hat-pwm`, `regular-pi1` and `classic-pi1` have 1. The library stops the display service outright on a mismatch, so it is refused
  - Total display height = `rows × parallel`

### Brightness and Visual Settings

- **`brightness`** (integer, 1-100, default: 90)
  - Display brightness level
  - Lower values (1-50) are dimmer, higher values (50-100) are brighter
  - Recommended: 70-90 for indoor use, 90-100 for bright environments
  - Very high brightness may cause distortion or require more power

### Hardware Mapping

- **`hardware_mapping`** (string, default: "adafruit-hat")
  - Specifies which GPIO pin mapping to use for your hardware
  - **`"adafruit-hat-pwm"`**: Use this for Adafruit RGB Matrix Bonnet/HAT WITH the jumper mod (PWM enabled). This is the recommended setting for Adafruit hardware with the PWM jumper soldered.
  - **`"adafruit-hat"`**: Use this for Adafruit RGB Matrix Bonnet/HAT WITHOUT the jumper mod (no PWM). Remove `-pwm` from the value if you did not solder the jumper.
  - **`"regular"`**: Standard GPIO pin mapping for direct GPIO connections (Generic). Also the right choice for the Adafruit Triple LED Matrix Bonnet
  - **`"regular-pi1"`**: Standard GPIO pin mapping for Raspberry Pi 1 (older hardware or non-standard hat mapping)
  - **`"classic"`** / **`"classic-pi1"`**: the library's original pin-outs, for old adapter boards wired to them. Not used by current HATs
  - Any other name is refused. `compute-module` is only compiled in when the library is built with `ENABLE_WIDE_GPIO_COMPUTE_MODULE`, which the installer doesn't do. On a Raspberry Pi 5, `classic-pi1` isn't supported
  - Choose the option that matches your specific hardware setup, if aren't sure try them all.
  - Hardware pulsing (see `disable_hardware_pulsing`) needs the panel's OE line on GPIO 18, which `adafruit-hat-pwm` and `regular` provide and `adafruit-hat` does not

### PWM (Pulse Width Modulation) Settings

These settings affect color fidelity and smoothness of color transitions:

- **`pwm_bits`** (integer, 1-11, default: 9)
  - Color depth per channel: how many brightness levels each LED gets
  - Higher values (9-11) = more color levels, smoother gradients, lower refresh rate
  - Lower values (7-8) = the subtlest shades are dropped for a higher refresh rate; `1` gives 8 colors
  - Recommended: 9-10

- **`pwm_dither_bits`** (integer, 0-2, default: 1)
  - Time-dithers the lowest color bits: their brightness comes from showing them on only some frames
  - Raises the refresh rate; the cost is that dark shades can shimmer slightly
  - `0` = steadiest dim colors, `2` = fastest
  - The rgbmatrix library accepts only 0-2; a higher value stops the display starting

- **`pwm_lsb_nanoseconds`** (integer, 50-3000, default: 130)
  - On-time of the least significant color bit; each higher bit doubles it
  - Lower values = higher refresh rate, but can cost color accuracy or add ghosting on some panels
  - Higher values = less ghosting (faint trails behind bright text on black), lower refresh rate
  - Typical range: 100-300 nanoseconds

### Advanced Hardware Settings

- **`scan_mode`** (integer, 0-1, default: 0)
  - Order the rows are refreshed in: `0` = progressive, `1` = interlaced
  - Interlaced can look a little smoother when the refresh rate is very low, but usually shows a comb effect on anything moving
  - Leave at `0` unless you are tuning a slow setup

- **`limit_refresh_rate_hz`** (integer, default: 100)
  - Caps the panel refresh rate in Hz; `0` = no cap
  - A steady cap reduces flicker caused by other activity on the Pi, and in camera recordings
  - Scroll speeds are worked out against this value (against 100 Hz when it is `0`), so a cap the panel can actually hold keeps scrolling even
  - Recommended: 80-120. `sudo python3 scripts/scroll_speeds.py --measure` reports the rate your panel really achieves

- **`disable_hardware_pulsing`** (boolean, default: false)
  - `false` = the Pi's hardware PWM times each brightness pulse; `true` = software timing
  - Leave `false` where possible. Software timing is less exact, so a row, or the whole panel, can briefly flash brighter
  - Hardware pulsing needs the panel's OE line on GPIO 18 (`adafruit-hat-pwm`, `regular`, the Adafruit Triple LED Matrix Bonnet). With `adafruit-hat` the library uses software timing anyway
  - It also needs the Pi's onboard sound driver (`snd_bcm2835`) disabled, which `first_time_install.sh` does. Set `true` only if you need the Pi's own audio

- **`inverse_colors`** (boolean, default: false)
  - Inverts all colors (red becomes cyan, etc.)
  - Useful if your panel has inverted color channels
  - Set to `true` only if colors appear inverted

- **`show_refresh_rate`** (boolean, default: false)
  - Prints the live refresh rate to the console; nothing is drawn on the panel
  - Readable when you stop the service and run `sudo python3 run.py` in a terminal; under the service the output is buffered
  - `sudo python3 scripts/scroll_speeds.py --measure` is an easier way to see the real refresh rate

### Advanced Panel Configuration (Advanced Users Only)

These settings are typically only needed for non-standard panels or custom configurations:

- **`led_rgb_sequence`** (string, default: "RGB")
  - Color channel order for your LED panel
  - Common values: "RGB", "RBG", "GRB", "GBR", "BRG", "BGR"
  - Most panels use "RGB", but some use "GRB" or other orders
  - If red shows as blue, try "BGR" (the Waveshare 96x48 V2 needs it)
  - Check your panel datasheet if colors appear wrong

- **`pixel_mapper_config`** (string, default: "")
  - Advanced pixel mapping configuration
  - Used for custom panel layouts, rotations, or transformations
  - Examples: "U-mapper", "Rotate:90", "Mirror:H"
  - Leave empty unless you need custom mapping
  - See rpi-rgb-led-matrix documentation for full options

- **`orientation`** (string, default: "normal")
  - Rotates the rendered image to match how the panel is physically mounted
  - Set to `"180"` (or use the "Upside Down" option in the web UI's Display
    settings) if the panel is mounted upside down — useful for optimizing
    where the Raspberry Pi and wiring sit relative to the mounting location
  - `"90"` and `"270"` are for a panel mounted on its side; they swap the
    display's width and height
  - Applied independently of `pixel_mapper_config` (appended as a trailing
    `Rotate:<degrees>` mapper), so custom mapper configs keep working alongside it

- **`row_address_type`** (integer, default: 0)
  - How rows are addressed on the panel
  - Most panels use 0 (direct addressing)
  - 1 = AB-addressed, 2 = direct row select, 3 = ABC-addressed,
    4 = ABC shift + DE direct (SM5266), 5 = SM5368 / B707 row shift register
  - ABC panels (no E line, e.g. many 128x64 FM6124 panels) use 3
  - Panels with SM5368 row drivers use 5 with `led_rgb_sequence` `"BGR"` —
    e.g. the Waveshare 96x48 V2 (back silkscreen `24S-A1`; the V1, `24S-A2.1`,
    uses the defaults). This is what Waveshare's `96X48_1_24_SM5368` panel
    type sets in their library fork.
  - SM5368 row drivers are timing-sensitive: if rows jump up and down or the
    bottom row shows a copy of other rows, raise `gpio_slowdown`. On a Pi 4
    with an Adafruit Triple LED Matrix Bonnet, 4 left rows jumping; 6–8 gave a
    stable image.
  - On a Raspberry Pi 5 the rgbmatrix library currently supports only 0 and 2
    (and `parallel` 1-3). Anything else would crash the display service, so on
    a Pi 5 the web UI offers only 0 and 2, the config API refuses the others,
    and if one is set in `config.json` anyway the display logs why and runs in
    fallback mode
  - Check your panel datasheet if display appears corrupted

- **`multiplexing`** (integer, 0-22, default: 0)
  - How pixels are wired on outdoor/specialty panels (P10, P8, P4 and P3 outdoor modules and similar) whose LEDs aren't laid out in straight rows
  - `0` = direct (standard indoor panels)
  - `1` Stripe, `2` Checkered, `3` Spiral, `4` ZStripe, `5` ZnMirrorZStripe,
    `6` Coreman, `7` Kaler2Scan, `8` ZStripeUneven, `9` P10-128x4-Z,
    `10` QiangLiQ8, `11` InversedZStripe, `12`–`14` P10Outdoor1R1G1B v1–v3,
    `15` P10CoremanMapper, `16` P8Outdoor1R1G1B, `17` FlippedStripe,
    `18` P10-32x16-HalfScan, `19` P10-32x16-QuarterScan, `20` P3Outdoor-64x64,
    `21` DoubleZMultiplex, `22` P4Outdoor-80x40
  - If the image is scrambled in a repeating pattern, try the value named after your panel first

- **`panel_type`** (string, default: `""`)
  - Sends a start-up initialization sequence to driver chips that need one
  - `""` = Standard (no initialization) — right for most panels, including FM6124 / FM6124D / FM6124DJ
  - `"FM6126A"` or `"FM6127"` for panels with those chips; try `"FM6126A"` if the panel stays dark or lights only the first pixel on Standard

## Runtime Configuration (`display.runtime`)

These settings control runtime behavior and GPIO timing:

- **`gpio_slowdown`** (integer, default: 3)
  - GPIO timing slowdown factor (0-10): slows GPIO writes so the panel electronics keep up. Higher is more reliable but lowers the refresh rate
  - **Critical setting**: depends on your Raspberry Pi model and your panel
  - **Raspberry Pi Zero/1**: 0-1
  - **Raspberry Pi 2/3**: 1-3
  - **Raspberry Pi 4**: 2-4 (the config template ships 3)
  - **Raspberry Pi 5**: 1–3 in PIO mode (`rp1_rio: 0`, the default). Start at `1` (the library treats `0` as `1` there) and raise it a step at a time if the image flickers or shows garbage — chained panels are the likeliest to need it
  - Panels on `row_address_type` 5 (SM5368 row drivers) can need 6-8 on a Pi 4
  - Too low: garbage, flicker or rows jumping. Too high: a lower refresh rate
  - If you experience issues, try adjusting this value up or down by 1

- **`rp1_rio`** (integer, 0 or 1, default: 0) — Raspberry Pi 5 only
  - Which driver the Pi 5's RP1 chip uses: `0` = PIO (default, less CPU), `1` = RIO (registered I/O, can reach a higher refresh rate)
  - In RIO mode the effect of `gpio_slowdown` is inverted: higher values may be faster
  - Ignored on a Pi 0-4, and applied only if the installed rgbmatrix library supports it

## Display Durations (`display.display_durations`)

Controls how long each screen stays visible in seconds before switching to the next one, keyed by screen. The easy way is the **Rotation** tab, which lists every screen.

- **Durations per screen**
  - Many plugins have several screens: hockey has `nhl_live`, `nhl_recent` and `nhl_upcoming`
  - Format: `"<screen>": <seconds>`
  - Example: `"nhl_live": 45` shows live hockey for 45 seconds
  - Example: `"weather": 20` shows the current weather for 20 seconds
  - If a screen has no duration here, the plugin's own is used (usually 15 seconds)
  - You can also set `display_duration` in each plugin's individual configuration

**Tips for Display Durations:**
- Longer durations (30-60 seconds) = more time to read content, slower cycling
- Shorter durations (10-20 seconds) = faster cycling, less time per display
- Balance based on your preference and how much information each display shows
- For example, if you want more focus on stocks, increase the stock plugin's duration value

## Display Format Settings

- **`use_short_date_format`** (boolean, default: true)
  - Currently has no effect. The web UI still saves it, but no core code
    reads it. Scoreboard plugins that offer a short date format read the
    setting from their own plugin config instead. See
    [CONFIG_REFERENCE.md](CONFIG_REFERENCE.md#display--other-keys).

## Dynamic Duration Settings (`display.dynamic_duration`)

- **`max_duration_seconds`** (integer, optional)
  - Maximum duration cap for plugins that use dynamic durations
  - Some plugins can automatically adjust their display time based on content
  - This setting limits how long they can extend (prevents one display from dominating)
  - Example: If set to 60, a plugin can extend up to 60 seconds even if it requests longer
  - Leave unset to use the default cap (180 seconds; the web UI accepts 30-1800)

## Example Configuration

```json
{
  "display": {
    "hardware": {
      "rows": 32,
      "cols": 64,
      "chain_length": 2,
      "parallel": 1,
      "brightness": 90,
      "hardware_mapping": "adafruit-hat",
      "scan_mode": 0,
      "pwm_bits": 9,
      "pwm_dither_bits": 1,
      "pwm_lsb_nanoseconds": 130,
      "disable_hardware_pulsing": false,
      "inverse_colors": false,
      "show_refresh_rate": false,
      "limit_refresh_rate_hz": 100
    },
    "runtime": {
      "gpio_slowdown": 4
    },
    "display_durations": {
      "calendar": 30,
      "nhl_live": 45,
      "weather": 20,
      "stocks": 25
    },
    "use_short_date_format": true,
    "dynamic_duration": {
      "max_duration_seconds": 60
    }
  }
}
```

## Several rows, and long chains

A chain is a row of panels, each connected to the next. **Chain Length** counts the panels in
it. For panels above each other there are two ways:

**With a board that has several outputs**, such as the Triple Bonnet: one chain for each row.
Set **Parallel** to the number of rows, up to 3, and **Chain Length** to the panels in one
row. This gives the higher refresh rate.

**With a single output**, such as the Adafruit Bonnet: **Parallel** stays at 1; anything else
is refused. Connect all panels as one long chain, and fold it with `pixel_mapper_config`,
which is in the **Config Editor** tab under `display` → `hardware`:

| Layout of 64x32 panels | Chain Length | `pixel_mapper_config` | Wiring |
|---|---|---|---|
| 2, one above the other (64x64) | 2 | `"V-mapper"` | The Pi connects to the **bottom** panel. Both the right way up |
| 4, as 2 x 2 (128x64) | 4 | `"U-mapper"` | The Pi connects to the **top** row. The chain goes on into the bottom row, whose panels are **upside down** |

Rows and columns stay those of one panel. We took this from the panel library's code and
haven't built these two layouts ourselves.

**Long chains.** People on our Discord run 5 and even 11 panels in one row. What helps:

- Start with two or three panels, and add more when those work.
- The longer the chain, the lower the refresh rate. If it flickers, lower **PWM Bits** to 8
  or 7. If the far end shows garbage, raise **GPIO Slowdown** by one.
- Give every panel its power [straight from the supply](HARDWARE.md#power).
- One screen can look lost on a very wide display.
  [Vegas mode](ADVANCED_FEATURES.md#1-vegas-scroll-mode) fills it.

## Troubleshooting Display Settings

**Display is blank or shows garbage:**
- Check `rows`, `cols`, `chain_length`, and `parallel` match your physical setup
- Verify `hardware_mapping` matches your HAT/connection type
- Try adjusting `gpio_slowdown`
- Ensure your display doesn't need the E-Addressable line
- If it went blank right after a settings change, the Display tab shows a "simulation mode" banner, and `sudo journalctl -u ledmatrix` shows `Failed to initialize RGB Matrix` followed by the reason. When LEDMatrix refused the settings (for example more than 64 `rows`, `parallel` 2 on an `adafruit-hat` mapping, a misspelled `hardware_mapping`, or on a Raspberry Pi 5 a `row_address_type` other than 0 or 2), the message names each one: change them, save, and restart the display service. Otherwise the library itself failed, and its own message just before names the problem
- A repeating scramble points at `row_address_type` or `multiplexing`; a panel that stays dark, at `panel_type`

**Rows jump up and down, or the bottom row repeats other rows:**
- Raise `gpio_slowdown` a step at a time (SM5368 panels on `row_address_type` 5 can need 6-8 on a Pi 4)

**A row or the whole panel briefly flashes brighter:**
- Set `disable_hardware_pulsing` to `false` (needs the OE line on GPIO 18; see `hardware_mapping`)

**Colors are wrong or inverted:**
- Check `led_rgb_sequence` (try "GRB" if "RGB" doesn't work)
- Try setting `inverse_colors` to `true`
- Verify `hardware_mapping` is correct for your hardware

**Display flickers or is unstable:**
- Increase `gpio_slowdown` by 1-2
- Lower `limit_refresh_rate_hz` to 60-80
- Check power supply (LED matrices need adequate power)

**Display is too dim or too bright:**
- Adjust `brightness` (0-100)
- Very high brightness may require better power supply

**Performance issues:**
- Lower `limit_refresh_rate_hz`
- Reduce `pwm_bits` to 8
- Set `pwm_dither_bits` to 0
