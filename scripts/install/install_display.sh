#!/bin/bash
# Make this Pi a display for a LEDMatrix that runs on another computer: no
# plugins, no web interface, and little enough for a Pi Zero W. See
# docs/NETWORK_DISPLAY.md. Called by one-shot-install.sh --display-only; run it
# again, with sudo, to change a setting:
#
#   sudo ./scripts/install/install_display.sh --brightness 70
#
# --help lists the settings. --rebuild compiles the panel library again.
set -Eeuo pipefail

STEP="starting"
trap 'echo "✗ Failed while $STEP. It is safe to run this again." >&2' ERR
ROOT=$(cd "$(dirname "$0")/../.." && pwd)

REBUILD=0
ARGS=()
for arg in "$@"; do
    case "$arg" in
        --rebuild) REBUILD=1 ;;
        -h|--help) exec python3 -B "$ROOT/scripts/install/display_only_config.py" --help ;;
        *) ARGS+=("$arg") ;;
    esac
done

if [ "$(id -u)" -ne 0 ]; then
    exec sudo bash "$0" "$@"
fi
if [ -f /etc/systemd/system/ledmatrix-web.service ]; then
    echo "This Pi has the full LEDMatrix. Make it a network display in its web interface"
    echo "instead: Display > Network Display > Shows the picture of another LEDMatrix."
    exit 1
fi

# shellcheck source=scripts/install/lib_os.sh
. "$ROOT/scripts/install/lib_os.sh"
# shellcheck source=scripts/install/lib_lowmem.sh
. "$ROOT/scripts/install/lib_lowmem.sh"
# shellcheck source=scripts/install/lib_systemd_render.sh
. "$ROOT/scripts/install/lib_systemd_render.sh"
if ! lm_os_release >/dev/null; then
    lm_print_supported_os_help
    exit 1
fi

# First, so a wrong setting is reported before the long part.
STEP="writing the settings"
python3 -B "$ROOT/scripts/install/display_only_config.py" ${ARGS[@]+"${ARGS[@]}"} || exit 1

LIB="$ROOT/rpi-rgb-led-matrix-master"
OWNER=$(stat -c %U "$ROOT")
# Git refuses to work as root in someone else's checkout.
as_owner() { if [ "$OWNER" = root ]; then "$@"; else runuser -u "$OWNER" -- "$@"; fi; }
lib_git() { as_owner git -C "$LIB" "$@"; }

# What the library is built from. An older one, or one from elsewhere, may lack
# the patch that a Pi with one core can't do without.
STAMP=/var/lib/ledmatrix/display-library
STEP="checking the panel library"
command -v git >/dev/null || apt-get -o DPkg::Lock::Timeout=180 install -y git
WANTED=$( { as_owner git -C "$ROOT" ls-tree HEAD rpi-rgb-led-matrix-master
            cat "$ROOT"/patches/rpi-rgb-led-matrix/*.patch; } | sha256sum | cut -d' ' -f1)
# With the installed file itself, in case something else has replaced it since.
built() {
    echo "$WANTED"
    python3 -c 'import rgbmatrix.core as c; print(c.__file__)' | xargs sha256sum
}

if [ "$REBUILD" = 1 ] || [ "$(cat "$STAMP" 2>/dev/null)" != "$(built 2>/dev/null || true)" ] || ! python3 -c 'import freetype, rgbmatrix; from PIL import Image; rgbmatrix.RGBMatrix' 2>/dev/null; then
    STEP="installing system packages"
    [ "${LEDMATRIX_APT_UPDATED:-0}" = 1 ] || apt-get -o DPkg::Lock::Timeout=180 update
    apt-get -o DPkg::Lock::Timeout=180 install -y git python3-pip python-dev-is-python3 \
        python3-pil build-essential cmake ninja-build

    STEP="installing Python packages"
    python3 -m pip install --break-system-packages --prefer-binary --ignore-installed \
        --root-user-action=ignore -r <(grep -E '^(Pillow|freetype-py)[<>=]' "$ROOT/requirements.txt")

    STEP="downloading the panel library"
    as_owner git -C "$ROOT" submodule update --init rpi-rgb-led-matrix-master

    STEP="building the panel library"
    RAM=$(lm_total_ram_mb)
    BUILD_DIR=$(lm_disk_backed_tmpdir)
    BUILD_DIR=$(mktemp -d "${BUILD_DIR:-/tmp}/ledmatrix-build.XXXXXX")
    clean_up() {
        rm -rf "$BUILD_DIR"
        lm_remove_build_swap
        lib_git checkout --quiet -- .
    }
    trap clean_up EXIT
    lib_git checkout --quiet -- .
    for patch in "$ROOT"/patches/rpi-rgb-led-matrix/*.patch; do
        lib_git apply "$patch"
    done
    lm_ensure_build_swap "$(lm_swap_needed_mb "$RAM" "$(lm_total_swap_mb)")"
    echo "Building the panel library: a few minutes, or up to 30 on a Pi Zero W."
    TMPDIR="$BUILD_DIR" CMAKE_BUILD_PARALLEL_LEVEL=$(lm_build_jobs "$RAM" "$(nproc)") \
        python3 -m pip install --break-system-packages --root-user-action=ignore \
        --force-reinstall --no-deps "$LIB"
    python3 -c 'from rgbmatrix import RGBMatrix'
    mkdir -p "$(dirname "$STAMP")"
    built > "$STAMP"
    clean_up
    trap - EXIT
fi

# The panels use the same timing hardware as the Pi's own sound output.
STEP="turning off the Pi's own sound output"
echo "blacklist snd_bcm2835" > /etc/modprobe.d/ledmatrix-display.conf
modprobe -r snd_bcm2835 2>/dev/null || true

STEP="installing the display service"
sed "s|__PROJECT_ROOT_DIR__|$(sed_escape_replacement "$ROOT")|g; s|__USER__|root|g" \
    "$ROOT/systemd/ledmatrix.service" > /etc/systemd/system/ledmatrix.service
chmod 644 /etc/systemd/system/ledmatrix.service
systemctl daemon-reload
systemctl enable --quiet ledmatrix.service
STATUS=/tmp/led_matrix_network_display.json  # written once the panels are on
rm -f "$STATUS"
systemctl restart ledmatrix.service

echo ""
if grep -q '^snd_bcm2835 ' /proc/modules; then
    echo "✓ Installed. Restart the Pi once to start the panels: sudo reboot"
else
    echo "Starting the display ..."
    for _ in $(seq 45); do  # a Pi Zero W needs about 40 seconds
        if [ -e "$STATUS" ]; then break; fi
        systemctl is-active --quiet ledmatrix.service || break
        sleep 2
    done
    if [ ! -e "$STATUS" ]; then
        echo "✗ Installed, but the display didn't start. To see why:" >&2
        echo "  sudo journalctl -u ledmatrix -n 50" >&2
        exit 1
    fi
    echo "✓ The display is running, and starts by itself when the Pi does."
fi
echo "  This Pi's address, for the other LEDMatrix: $(hostname -I | awk '{print $1}')"
echo "  Change a setting:  sudo $ROOT/scripts/install/install_display.sh --brightness 70"
echo "  See what it does:  sudo journalctl -u ledmatrix -f"
