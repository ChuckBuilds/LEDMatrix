#!/usr/bin/env bash
# Puts the Home Assistant app for one LEDMatrix version on the branch home-assistant.
# .github/workflows/home-assistant.yml runs it:
#
#   publish_home_assistant.sh <version> <repository to push to>
#
# "3.11.0-1" is a fix to the app itself, with the image of LEDMatrix 3.11.0.
set -euo pipefail

version=${1#v} target=$2
image=ghcr.io/chuckbuilds/ledmatrix
source=$(cd "$(dirname "$0")" && pwd)/home-assistant
if ! [[ $version =~ ^[0-9]+\.[0-9]+\.[0-9]+(-[0-9]+)?$ ]]; then
  echo "Not a version: $version" >&2
  exit 1
fi
release=${version%-*}

# Without an account, as Home Assistant does it. A new package on ghcr.io is private.
if [[ -z ${SKIP_IMAGE_CHECK:-} ]]; then
  token=$(curl -sS "https://ghcr.io/token?scope=repository:chuckbuilds/ledmatrix:pull" |
    sed -n 's/.*"token":"\([^"]*\)".*/\1/p')
  if ! curl -fsS -o /dev/null -H "Authorization: Bearer $token" \
      -H "Accept: application/vnd.oci.image.index.v1+json" \
      "https://ghcr.io/v2/chuckbuilds/ledmatrix/manifests/$release"; then
    echo "$image:$release can't be downloaded without an account. If it exists, make the" \
      "package public in its settings on GitHub, then run this job again." >&2
    exit 1
  fi
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
if git ls-remote --exit-code --heads "$target" home-assistant >/dev/null; then
  git clone -q --depth 1 --branch home-assistant "$target" "$work"
  git -C "$work" rm -rq --ignore-unmatch .
else
  git init -q -b home-assistant "$work"
  git -C "$work" remote add origin "$target"
fi
cp -R "$source/." "$work/"
cd "$work"
sed -i "s|^version: .*|version: \"$version\"|" ledmatrix/config.yaml
sed -i "s|^ARG IMAGE=.*|ARG IMAGE=$image:$release|" ledmatrix/Dockerfile
git add -A
if git diff --cached --quiet; then
  echo "Nothing changed"
  exit 0
fi
git -c user.name="github-actions[bot]" \
  -c user.email="41898282+github-actions[bot]@users.noreply.github.com" \
  commit -qm "LEDMatrix $version"
git push -q origin home-assistant
echo "Published $version"
