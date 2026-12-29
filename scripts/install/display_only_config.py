#!/usr/bin/env python3
"""Write the settings of a display-only device to config/config.json.

Run by install_display.sh, which passes its options on. Only what is given
changes, so running it again with one option changes that one setting.
Standard library only: it runs before anything is installed.
"""
import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.frame_stream.settings import receiver_settings  # noqa: E402
from src.matrix_support import (  # noqa: E402
    DISPLAY_MANAGER_DEFAULTS, INT_SETTING_LIMITS, MAPPING_OUTPUTS, describe_range,
    library_refusals, refusal_message)
from src.pi5_matrix_support import is_raspberry_pi_5  # noqa: E402

NUMBERS = {'rows': 'rows of one panel', 'cols': 'columns of one panel',
           'chain_length': 'panels in a row on one connector',
           'parallel': 'connectors in use',
           'brightness': 'percent',
           'pwm_bits': 'colour quality; less is less work (a Pi Zero W starts with 6)',
           'gpio_slowdown': 'raise it when pixels are wrong or sparkle'}


def number(field):
    _section, low, high, even = INT_SETTING_LIMITS[field]

    def parse(text):
        try:
            value = int(text)
        except ValueError:
            value = None
        if value is None or not low <= value <= high or (even and value % 2):
            raise argparse.ArgumentTypeError(f"must be {describe_range(low, high, even)}")
        return value
    return parse


def parser():
    options = argparse.ArgumentParser(
        prog='install_display.sh',
        description="Make this Pi a display for a LEDMatrix that runs on another "
                    "computer: no plugins and no web interface here. Run it again "
                    "to change a setting.")
    options.add_argument('--server', help="address of the computer that runs LEDMatrix")
    for field, text in NUMBERS.items():
        options.add_argument('--' + field.replace('_', '-'), type=number(field),
                             metavar='N', help=text)
    options.add_argument('--hardware-mapping', choices=sorted(MAPPING_OUTPUTS),
                         help="how the panels are wired: adafruit-hat for the HAT or "
                              "bonnet, adafruit-hat-pwm with its solder jumper, regular "
                              "for boards with three connectors")
    options.add_argument('--orientation', choices=['normal', '90', '180', '270'])
    return options


def apply(config, options):
    """Put the given options in ``config``. Returns what is wrong, or None."""
    display = config.setdefault('display', {})
    hardware = display.setdefault('hardware', {})
    runtime = display.setdefault('runtime', {})
    for field in (*NUMBERS, 'hardware_mapping', 'orientation'):
        value = getattr(options, field)
        if value is not None:
            (runtime if field == 'gpio_slowdown' else hardware)[field] = value
    receiver = display.setdefault('receiver', {})
    if options.server is not None:
        receiver['server'] = options.server.strip()
    if not str(receiver.get('server') or '').strip():
        return "--server is missing: the address of the computer that runs LEDMatrix"
    receiver['enabled'] = True
    try:
        receiver_settings(config)
    except ValueError as exc:
        return str(exc)
    return refusal_message(library_refusals(hardware, runtime, pi5=is_raspberry_pi_5()))


def save(path, config, like):
    """Swap the file in whole, with the owner and mode of ``like``."""
    original = os.stat(like)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix='.config.')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as file:
            json.dump(config, file, indent=4)
            file.write('\n')
        os.chmod(tmp, original.st_mode & 0o777)
        os.chown(tmp, original.st_uid, original.st_gid)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def main(argv=None, folder=ROOT / 'config'):
    options = parser().parse_args(argv)
    path = folder / 'config.json'
    source = path if path.exists() else folder / 'config.template.json'
    try:
        config = json.loads(source.read_text(encoding='utf-8'))
    except ValueError as exc:
        sys.exit(f"{source} can't be read: {exc}")
    if source != path and os.cpu_count() == 1 and options.pwm_bits is None:
        options.pwm_bits = 6  # with more, the picture flashes now and then
    problem = apply(config, options)
    if problem:
        sys.exit(problem)
    save(path, config, source)
    hardware = {**DISPLAY_MANAGER_DEFAULTS, **config['display']['hardware']}
    print("Panels: {cols}x{rows}, {chain_length} in a row, {parallel} connector(s), "
          "wiring {hardware_mapping}".format(**hardware))
    print(f"Picture from: {config['display']['receiver']['server']}")


if __name__ == '__main__':
    main()
