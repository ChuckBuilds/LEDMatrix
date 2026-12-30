#!/usr/bin/env bash
# Creates a Debian container (LXC) on a Proxmox VE host that runs LEDMatrix in
# Docker. Run it in the host's shell, as root:
#
#   bash -c "$(curl -fsSL https://raw.githubusercontent.com/ChuckBuilds/LEDMatrix/main/installers/proxmox/ledmatrix.sh)"
#
# Everything has a default. To change one, put it in front, as in
#   STORAGE=local-zfs CORES=1 bash -c "$(curl ...)"
#
# To update later:  pct exec <id> -- update
set -Eeuo pipefail

main() {
  # A name of our own: bash sets HOSTNAME itself, to the name of the host.
  local name=${CT_HOSTNAME:-ledmatrix}
  local cores=${CORES:-2} memory=${MEMORY:-1024} disk=${DISK:-8}
  local bridge=${BRIDGE:-vmbr0} vlan=${VLAN:-} ip=${IP:-dhcp} gateway=${GATEWAY:-}
  local address=${DISPLAY_ADDRESS:-} device=${DISPLAY_DEVICE:-}
  local id storage template_storage template timezone net address_now

  [[ $EUID -eq 0 ]] || die "Run this as root."
  command -v pct >/dev/null || die "This is not a Proxmox VE host: there is no pct."

  id=${CTID:-$(pvesh get /cluster/nextid)}
  storage=${STORAGE:-$(first_storage rootdir)}
  template_storage=${TEMPLATE_STORAGE:-$(first_storage vztmpl)}
  [[ -n $storage ]] || die "No storage here takes containers. Set STORAGE."
  [[ -n $template_storage ]] || die "No storage here takes templates. Set TEMPLATE_STORAGE."
  [[ $ip == dhcp || $ip == */* ]] || die "IP needs a prefix length, as in 192.168.1.60/24."

  echo "LEDMatrix: container $id ($name) on $storage, $cores cores, $memory MB, $disk GB, network $bridge ($ip)"
  if [[ -t 0 ]]; then
    if [[ -z $address ]]; then
      read -rp "Address of the Pi or ESP32 with the panels (Enter: set it later): " address
    fi
    read -rp "Create it? [Y/n] " answer
    [[ ${answer:-y} == [Yy]* ]] || die "Nothing was changed."
  fi
  # Both end up in a file that Docker Compose reads.
  [[ $address =~ ^[A-Za-z0-9.:-]*$ ]] || die "This is not an address: $address"
  [[ $device =~ ^[a-z0-9-]*$ ]] || die "This is not a device: $device"

  step "Getting the Debian 13 template"
  pveam update >/dev/null
  # The list has templates for other processors, too.
  template=$(pveam available --section system |
    awk -v end="_$(dpkg --print-architecture).tar" \
      '$2 ~ /^debian-13-standard_/ && index($2, end) {print $2}' | sort -V | tail -n 1)
  [[ -n $template ]] || die "Proxmox offers no Debian 13 template."
  if [[ $(pveam list "$template_storage") != *"/$template "* ]]; then
    pveam download "$template_storage" "$template" >/dev/null
  fi

  step "Creating container $id"
  net="name=eth0,bridge=$bridge,ip=$ip"
  [[ -z $gateway ]] || net+=",gw=$gateway"
  [[ -z $vlan ]] || net+=",tag=$vlan"
  # nesting and keyctl: Docker needs them in an unprivileged container.
  pct create "$id" "$template_storage:vztmpl/$template" \
    --hostname "$name" --cores "$cores" --memory "$memory" --swap 512 \
    --rootfs "$storage:$disk" --net0 "$net" --ostype debian --onboot 1 \
    --unprivileged 1 --features nesting=1,keyctl=1 --tags ledmatrix >/dev/null
  trap 'echo "Something failed. The container is still there to look at; to remove it: pct stop $id; pct destroy $id" >&2' ERR
  pct start "$id"

  step "Waiting for the network"
  for _ in $(seq 30); do
    if pct exec "$id" -- getent hosts deb.debian.org >/dev/null 2>&1; then break; fi
    sleep 2
  done
  pct exec "$id" -- getent hosts deb.debian.org >/dev/null || die "Container $id has no network."

  step "Installing Docker and LEDMatrix (a few minutes)"
  timezone=$(timedatectl show --property=Timezone --value 2>/dev/null || echo UTC)
  inside | pct exec "$id" -- bash -s -- "$timezone" "$address" "$device"

  address_now=$(pct exec "$id" -- hostname -I | awk '{print $1}')
  echo
  echo "LEDMatrix is running: http://$address_now:5000"
  echo "On a Pi with panels, enter $address_now as the server."
  echo "To update LEDMatrix later: pct exec $id -- update"
}

# Runs in the container. Arguments: time zone, display address, display device.
inside() {
  cat <<'INSIDE'
set -euo pipefail
install() {  # a function, so that nothing below can read the script as its input
export DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8
apt-get update -qq
apt-get install -y -qq --no-install-recommends ca-certificates docker.io docker-cli docker-compose >/dev/null
mkdir -p /opt/ledmatrix
cd /opt/ledmatrix
cat > .env <<EOF
TZ=$1
LEDMATRIX_DISPLAY_ADDRESS=$2
LEDMATRIX_DISPLAY_DEVICE=$3
HOST_OS=Proxmox
EOF
cat > compose.yaml <<'EOF'
services:
  ledmatrix:
    image: ghcr.io/chuckbuilds/ledmatrix:latest
    container_name: ledmatrix
    restart: unless-stopped
    stop_grace_period: 30s
    ports: ["5000:5000"]
    env_file: .env   # the display and time zone: only used on the first start
    volumes: ["ledmatrix:/data"]
volumes:
  ledmatrix: {name: ledmatrix}
EOF
# In /usr/bin: "pct exec" does not look in /usr/local/bin.
cat > /usr/bin/update <<'EOF'
#!/bin/sh
# Updates LEDMatrix. For Debian itself: apt update && apt upgrade
set -e
cd /opt/ledmatrix
docker compose pull
docker compose up -d
docker image prune -f
EOF
chmod 755 /usr/bin/update
docker compose --progress quiet up -d
for _ in $(seq 60); do
  state=$(docker inspect --format '{{.State.Health.Status}}' ledmatrix)
  [ "$state" = healthy ] && exit 0
  sleep 3
done
docker logs --tail 40 ledmatrix
echo "LEDMatrix did not start" >&2
exit 1
}
install "$@" </dev/null
INSIDE
}

# The one Proxmox itself was installed with, if there is one: another may be a slow disk.
first_storage() {
  pvesm status --content "$1" | awk 'NR > 1 && $3 == "active" {
    if (!first) first = $1
    if ($1 ~ /^local(-lvm|-zfs)?$/ && !own) own = $1
  } END {print own ? own : first}'
}
step() { echo "==> $*"; }
die() { echo "$*" >&2; exit 1; }

main "$@"
