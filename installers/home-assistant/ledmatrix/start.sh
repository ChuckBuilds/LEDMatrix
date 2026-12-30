#!/bin/sh
# options.json is Home Assistant's own; everything else is LEDMatrix's.
set -e
find /data ! -user ledmatrix ! -path /data/options.json -exec chown -h ledmatrix:ledmatrix {} +
exec setpriv --reuid=ledmatrix --regid=ledmatrix --init-groups \
  python3 /app/docker/supervisor.py
