#!/bin/bash
#
# Download Pixlet binaries for bundled distribution
#
# This script downloads Pixlet binaries from the Tronbyte fork
# for multiple architectures to support various platforms.

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
BIN_DIR="$PROJECT_ROOT/bin/pixlet"

# Pixlet version to download (use 'latest' to auto-detect)
PIXLET_VERSION="${PIXLET_VERSION:-latest}"

# GitHub repository (Tronbyte fork)
REPO="tronbyt/pixlet"

echo "========================================"
echo "Pixlet Binary Download Script"
echo "========================================"

# Auto-detect latest version if needed
if [ "$PIXLET_VERSION" = "latest" ]; then
    echo "Detecting latest version..."
    # When this response arrives on a single line -- as it did on the device
    # where Starlark apps were failing -- `grep '"tag_name"'` matches the whole
    # document and a greedy `sed 's/.*"([^"]+)".*/\1/'` captures the LAST
    # quoted token in it rather than the tag. That resolved to
    # "mentions_count", which built a download URL for a release that does not
    # exist. (The API is pretty-printed by default, which is why the old
    # command looks correct when you try it by hand -- but the formatting is
    # not something to depend on.) Match the field itself and take the value
    # after it, which is right for either shape.
    PIXLET_VERSION=$(curl -fsSL "https://api.github.com/repos/${REPO}/releases/latest" \
        | grep -o '"tag_name"[[:space:]]*:[[:space:]]*"[^"]*"' \
        | head -n1 \
        | sed -E 's/.*:[[:space:]]*"([^"]*)".*/\1/')

    # A wrong-but-non-empty value is what made the old bug silent, so check the
    # shape rather than just that something came back. Anchored at both ends: a
    # partial match would accept "v0.53garbage" or "0.53" and build a URL for a
    # release that cannot exist, which is the failure this check is here to
    # stop. Every tronbyt/pixlet release to date is vX.Y.Z; the optional suffix
    # leaves room for a future -rc.1 or +build tag.
    if ! printf '%s' "$PIXLET_VERSION" \
        | grep -qE '^v[0-9]+\.[0-9]+\.[0-9]+([-+][0-9A-Za-z.-]+)?$'; then
        echo "Could not detect the latest version (got: '${PIXLET_VERSION:-<empty>}'), using fallback"
        PIXLET_VERSION="v0.50.2"
    fi
fi

echo "Version: $PIXLET_VERSION"
echo "Target directory: $BIN_DIR"
echo ""

# Create bin directory if it doesn't exist
mkdir -p "$BIN_DIR"

# New naming convention: pixlet_v0.50.2_linux-arm64.tar.gz
# Only the build this machine runs: ARM64 on a Raspberry Pi, AMD64 on a PC.
case "$(uname -m)" in
    x86_64|amd64) PLATFORM="linux-amd64" ;;
    *) PLATFORM="linux-arm64" ;;
esac
declare -A ARCHITECTURES=(
    ["$PLATFORM"]="pixlet_${PIXLET_VERSION}_${PLATFORM}.tar.gz"
)

download_binary() {
    local arch="$1"
    local archive_name="$2"
    local binary_name="pixlet-${arch}"

    local output_path="$BIN_DIR/$binary_name"

    # Skip if already exists
    if [ -f "$output_path" ]; then
        echo "✓ $binary_name already exists, skipping..."
        return 0
    fi

    echo "→ Downloading $arch..."

    # Construct download URL
    local url="https://github.com/${REPO}/releases/download/${PIXLET_VERSION}/${archive_name}"

    # Download next to where it goes: that has to be writable anyway, /tmp and
    # the project folder may not be
    local temp_dir
    temp_dir=$(mktemp -d -p "$BIN_DIR" -t pixlet_download.XXXXXXXXXX)
    local temp_file="$temp_dir/$archive_name"

    # -f so an HTTP error is a failure. Without it curl writes the 404 body
    # to the file and exits 0, and the first sign of trouble is tar saying
    # "not in gzip format" about what is actually a page of HTML.
    if ! curl -fL -o "$temp_file" "$url" 2>/dev/null; then
        echo "✗ Failed to download $arch from $url"
        rm -rf "$temp_dir"
        return 1
    fi

    # Belt and braces: a mirror or proxy can return 200 with an error page.
    if ! gzip -t "$temp_file" 2>/dev/null; then
        echo "✗ Downloaded file is not a gzip archive: $url"
        # These bytes come from whatever answered the request, so strip
        # everything non-printable before echoing them: an error page carrying
        # terminal escapes would otherwise be able to rewrite this output or
        # bury it in a CI log. Printable characters are kept rather than
        # hex-encoding the lot, because "<!DOCTYPE html>" is the diagnostic.
        local first_bytes
        first_bytes=$(head -c 60 "$temp_file" | tr -cd '[:print:]')
        printf '  (first bytes: %s)\n' "$first_bytes"
        rm -rf "$temp_dir"
        return 1
    fi

    # Extract binary
    echo "  Extracting..."
    if ! tar -xzf "$temp_file" -C "$temp_dir"; then
        echo "✗ Failed to extract archive: $temp_file"
        rm -rf "$temp_dir"
        return 1
    fi

    # Find the pixlet binary in extracted files
    local extracted_binary
    extracted_binary=$(find "$temp_dir" -name "pixlet" | head -n 1)

    if [ -z "$extracted_binary" ]; then
        echo "✗ Binary not found in archive"
        rm -rf "$temp_dir"
        return 1
    fi

    # Move to final location
    mv "$extracted_binary" "$output_path"

    # Make executable
    chmod +x "$output_path"

    # Clean up
    rm -rf "$temp_dir"

    # Verify
    local size
    size=$(stat -f%z "$output_path" 2>/dev/null || stat -c%s "$output_path" 2>/dev/null || echo "unknown")
    if [ "$size" = "unknown" ]; then
        echo "✓ Downloaded $binary_name"
    else
        echo "✓ Downloaded $binary_name ($(numfmt --to=iec-i --suffix=B $size 2>/dev/null || echo "${size} bytes"))"
    fi

    return 0
}

# Download binaries for each architecture
success_count=0
total_count=${#ARCHITECTURES[@]}

for arch in "${!ARCHITECTURES[@]}"; do
    if download_binary "$arch" "${ARCHITECTURES[$arch]}"; then
        success_count=$((success_count + 1))
    fi
done

echo ""
echo "========================================"
echo "Download complete: $success_count/$total_count succeeded"
echo "========================================"

# List downloaded binaries
echo ""
echo "Installed binaries:"
if compgen -G "$BIN_DIR/*" > /dev/null 2>&1; then
    ls -lh "$BIN_DIR"/*
else
    echo "No binaries found"
fi

if [ "$success_count" -lt "$total_count" ]; then
    echo "Pixlet was not installed" >&2
    exit 1
fi
