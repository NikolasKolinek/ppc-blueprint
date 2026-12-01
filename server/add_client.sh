#!/bin/sh
# Add a client to the server: own Linux user (no sudo, home 700), repo checkout in ~/ppc, venv, Claude CLI, systemd
# user timers (detect, ops queue, reports; chat watch and Remote Control are switched by server/watch).
# Run as the admin user on the server:
#   sudo sh add_client.sh <slug> <git-ssh-url-of-the-client-repo> [timezone]
# First run creates the user and an SSH deploy key and stops if the clone fails: add the printed key to the GitHub repo
# (Settings → Deploy keys, read-only; write access only if the server should push reports) and run it again.
set -eu
[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }
[ $# -ge 2 ] || { echo "usage: sudo sh $0 <slug> <repo-url> [timezone]"; exit 1; }
SLUG=$1; REPO=$2; TZ=${3:-$(timedatectl show -p Timezone --value 2>/dev/null || echo Europe/Prague)}
case "$SLUG" in *[!a-z0-9_-]*|"") echo "slug: lowercase letters, digits, - and _ only"; exit 1;; esac
H=/home/$SLUG
as() { sudo -u "$SLUG" -H sh -c "export XDG_RUNTIME_DIR=/run/user/\$(id -u); $1"; }

if ! id "$SLUG" >/dev/null 2>&1; then
  useradd -m -s /bin/bash -G ppc-clients "$SLUG"
  chmod 700 "$H"
  loginctl enable-linger "$SLUG"
  [ -f "/home/${SUDO_USER:-root}/.ssh/authorized_keys" ] && install -d -m 700 -o "$SLUG" -g "$SLUG" "$H/.ssh" && \
    install -m 600 -o "$SLUG" -g "$SLUG" "/home/${SUDO_USER}/.ssh/authorized_keys" "$H/.ssh/authorized_keys"
fi
[ -f "$H/.ssh/id_ed25519" ] || as "mkdir -p ~/.ssh && chmod 700 ~/.ssh && ssh-keygen -q -t ed25519 -N '' -C '$SLUG@ppc' -f ~/.ssh/id_ed25519 && ssh-keyscan -q github.com >> ~/.ssh/known_hosts"

if [ ! -d "$H/ppc/.git" ]; then
  if ! as "git clone -q '$REPO' ~/ppc"; then
    echo "Clone failed. Add this deploy key to the repo, then run the script again:"; cat "$H/.ssh/id_ed25519.pub"; exit 2
  fi
fi
as "cd ~/ppc && python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt"
as "command -v ~/.local/bin/claude >/dev/null || curl -fsSL https://claude.ai/install.sh | bash"

# times from client.json → server.detect_time / report_time
get() { as "cd ~/ppc && python3 -c \"import json;print(json.load(open('client.json')).get('server',{}).get('$1','$2'))\"" 2>/dev/null || echo "$2"; }
DT=$(get detect_time 08:30); RT=$(get report_time 09:30)
as "mkdir -p ~/.config/systemd/user ~/.claude"
for f in "$H"/ppc/server/systemd/*.service "$H"/ppc/server/systemd/*.timer; do
  sed -e "s|{slug}|$SLUG|g" -e "s|{detect_time}|$DT|g" -e "s|{report_time}|$RT|g" -e "s|{tz}|$TZ|g" "$f" \
    > "$H/.config/systemd/user/$(basename "$f")"
done
[ -f "$H/.claude/settings.json" ] || sed "s|{slug}|$SLUG|g" "$H/ppc/server/claude-settings.json" > "$H/.claude/settings.json"
chown -R "$SLUG:$SLUG" "$H/.config" "$H/.claude"
as "systemctl --user daemon-reload && systemctl --user enable --now ppc-detect.timer ppc-ops.timer ppc-reports.timer"

cat <<MSG
Client $SLUG ready on the server (~$SLUG/ppc, timers: detect $DT, reports $RT, ops every 5 min, $TZ).
Next, from the operator's machine (repo of the client):
  1. server/push_secrets.sh <host-alias> $SLUG        secrets/ + Google credentials, regenerates .mcp.json there
  2. ssh <host-alias>-$SLUG  then:  ~/.local/bin/claude setup-token   → save the token to ~/.claude_oauth_token (chmod 600)
  3. for Remote Control from the phone: ~/.local/bin/claude (full claude.ai login once), then  ppc/server/watch rc on
  4. test: cd ppc && .venv/bin/python tools/run_env.py tools/detect/daily.py --dry
MSG
