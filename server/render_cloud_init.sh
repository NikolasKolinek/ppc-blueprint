#!/bin/sh
# Render server/cloud-init.yaml for a new server. The Tailscale key (one-time, expiry 1 day, reusable off) is read
# from secrets/tskey and never printed to the terminal history: the result goes to the clipboard on macOS, else stdout.
#   server/render_cloud_init.sh <admin-user> <ssh-public-key-file> <hostname> [timezone, default Europe/Prague]
set -eu
[ $# -ge 3 ] || { echo "usage: $0 <admin-user> <ssh-public-key-file> <hostname> [timezone]"; exit 1; }
cd "$(dirname "$0")/.."
[ -s secrets/tskey ] || { echo "put a one-time Tailscale auth key into secrets/tskey first"; exit 1; }
out=$(sed -e "s|{admin}|$1|g" -e "s|{ssh_key}|$(cat "$2")|g" -e "s|{hostname}|$3|g" -e "s|{tz}|${4:-Europe/Prague}|g" \
          -e "s|{tskey}|$(cat secrets/tskey)|g" server/cloud-init.yaml)
if command -v pbcopy >/dev/null; then printf '%s\n' "$out" | pbcopy; echo "cloud-init copied to the clipboard"; else printf '%s\n' "$out"; fi
