# Server: the PPC stack without the operator's laptop

One small VPS runs, for every client, the daily anomaly check, the approved-operations queue, the scheduled read-only
reports, the chat watch and Claude Remote Control (work from the phone). The laptop stays the main workplace; the
server only reads, drafts and executes changes that were approved in advance.

## Security model

- **Reachable only over Tailscale.** The firewall drops everything else; SSH is key-only, no root, no passwords.
- **One Linux user per client**, no sudo, home 700, member of `ppc-clients`. Own repo checkout (`~/ppc`), own
  `secrets/`, own Google login, own Claude token, own systemd user timers. A client's session cannot read another
  client's files.
- **LLM runs on the server are read-only**: scheduled reports and chat-watch drafts get only read tools
  (`tools/readonly.py`), no Bash, no write tools. A draft session opened from the phone asks before every write.
- **Unattended writes only through the ops queue** (`tools/ops/queue/*.json`): deterministic scripts from
  `campaigns/`, dry-run checked, each with the approver's words quoted. No LLM decides anything at night.
- Secrets never go to git; `server/push_secrets.sh` copies them over SSH with mode 600.

## 1. Provision the server (once)

1. Hetzner Cloud (or any VPS): Ubuntu 24.04+, CPX21/CAX21 or bigger (4 GB RAM holds two open phone sessions; add
   2 GB per extra client that uses the chat watch heavily).
2. Tailscale admin console → Settings → Keys → one-time auth key (reusable off, expiry 1 day) → `secrets/tskey`.
3. `server/render_cloud_init.sh <admin> ~/.ssh/<key>.pub ppc Europe/Prague` → paste into "Cloud config".
4. After boot: `ssh <admin>@ppc` works over Tailscale. Copy this repo's `server/` there once
   (`scp -r server <admin>@ppc:ppc-admin/`) – that is where `add_client.sh` runs from.

## 2. Add a client

On the server, as the admin:

```sh
sudo sh ~/ppc-admin/server/add_client.sh <slug> git@github.com:<owner>/<client-repo>.git
```

The first run creates the user and a deploy key and stops: add the key to the client repo (read-only is enough), run
again. It clones to `~<slug>/ppc`, creates `.venv`, installs the Claude CLI, renders the systemd units with the slug and
the times from `client.json → server`, and enables the detector, ops and report timers.

On the laptop add an SSH alias for the client user:

```
Host ppc-<slug>
  HostName ppc
  User <slug>
  IdentityFile ~/.ssh/<key>
```

Then, from the client repo on the laptop:

```sh
server/push_secrets.sh ppc <slug>        # secrets/ (+ the client's Google login), regenerates .mcp.json there
ssh ppc-<slug>
~/.local/bin/claude setup-token          # headless token → ~/.claude_oauth_token (chmod 600), used by reports/drafts
~/.local/bin/claude                      # once, full claude.ai login – needed only for Remote Control
cd ppc && .venv/bin/python tools/run_env.py tools/detect/daily.py --dry
```

## 3. What runs

| Unit | When | What |
|---|---|---|
| `ppc-detect.timer` | daily `detect_time` | `tools/detect/daily.py` – one push "All good" / "We have a problem", report in `reports/` |
| `ppc-ops.timer` | every 5 min | `tools/ops/run_ops.py` – runs due, approved operations once, logs to `reports/ops/` |
| `ppc-reports.timer` | daily `report_time` | `tools/scheduled/run_due.py` – read-only Claude jobs from `schedule.json` |
| `chat-watch.timer` | every 5 min while on | `tools/chat_watch/watch.py` – DMs/mentions → draft + push |
| `claude-rc.service` | while on | Claude Remote Control (`<slug>-ppc` in the Claude app) |

Every service does `git pull --ff-only` first, so a commit + push from the laptop (a new job, an approved operation)
is live on the next run. Reports stay on the server; `server/pull_reports.sh` copies them to the laptop.

Switch the watch and Remote Control from the phone (Shortcut "Run script over SSH" as the client user):
`ppc/server/watch toggle`, `ppc/server/watch rc on|off|status`.

## 4. Logs and troubleshooting

```sh
systemctl --user list-timers
journalctl --user -u ppc-reports -n 50
ls ~/ppc/reports/logs           # failed report jobs (.err)
.venv/bin/python tools/ops/run_ops.py --list
```

Pasting tokens into a terminal can leave escape characters or extra lines in the file – check token files with
`cat -A` if a login fails.
