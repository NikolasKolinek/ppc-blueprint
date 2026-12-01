#!/bin/sh
# Copy the client's secrets to its user on the server and regenerate .mcp.json there (paths differ from the Mac).
#   server/push_secrets.sh <host-alias> <slug>
# Needs an SSH alias "<host-alias>-<slug>" for the client user (User <slug>, HostName <host-alias> over Tailscale).
# Copies: secrets/ (all token files, incl. secrets/adc.json if the client's Google login lives there) and, if present,
# the Google ADC file of this machine as ~/.config/gcloud/application_default_credentials.json.
set -eu
[ $# -eq 2 ] || { echo "usage: $0 <host-alias> <slug>"; exit 1; }
H="$1-$2"
cd "$(dirname "$0")/.."
[ -d secrets ] || { echo "no secrets/ here – run setup.py first"; exit 1; }
rsync -a --chmod=D700,F600 secrets/ "$H:ppc/secrets/"
ADC="${GOOGLE_APPLICATION_CREDENTIALS:-$HOME/.config/gcloud/application_default_credentials.json}"
if [ ! -s secrets/adc.json ] && [ -s "$ADC" ]; then
  echo "Copy the Google login of THIS machine ($ADC) to the server? It must be the client's Google account. [y/N]"
  read -r a; [ "$a" = y ] && ssh "$H" 'mkdir -p ~/.config/gcloud && chmod 700 ~/.config/gcloud' && \
    rsync -a --chmod=F600 "$ADC" "$H:.config/gcloud/application_default_credentials.json"
fi
ssh "$H" 'cd ppc && .venv/bin/python setup.py --render-mcp && .venv/bin/python setup.py --check' || \
  echo "Regenerate .mcp.json on the server by hand: ssh $H, cd ppc, .venv/bin/python setup.py"
echo "secrets pushed to $H"
