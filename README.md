# PPC blueprint – Claude Code workspace for a new client

A template repo: create a client repo from it, fill in `client.json`, run `setup.py`, sign in – and Claude has the
connectors, platform skills, safety rules, daily checks and the approved-operations queue from the first session.
Built from a production setup that runs a CZ/SK e-commerce client (Google Ads, Merchant Center, Sklik, Heureka,
Mergado, Meta, GA4 …), made client-neutral.

**Architecture and data flow diagram:** https://claude.ai/artifact/DwEHmSseh4FCdfrPUvUnEj

## Start a new client (≈ 1 hour, mostly logins)

```shell
gh repo create <you>/<client>-ppc --private --template <you>/ppc-blueprint --clone
cd <client>-ppc
python3 setup.py                       # creates client.json from the example and stops
$EDITOR client.json                    # name, slug, markets + account ids, enabled connectors, task/chat/mail/files tool
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
python3 setup.py                       # asks for secrets, writes .mcp.json, CLAUDE.md, CLIENT.md, .claude/skills
python3 setup.py --check               # what is still missing
```

Then the logins in `docs/auth/` (Google ADC, GSC, Gmail, chat token …), open the folder in Claude Code, `/mcp` for the
hosted servers (Meta, Mergado, task tool), and start with: *"Proveď onboarding"* – the `onboarding` skill lists the
accounts it can see, fills the gaps in `CLIENT.md` with you and writes a first audit to `reports/`.

## What is inside

| Part | Where | Notes |
|---|---|---|
| Client config | `client.json` (from `client.example.json`) | ids, currencies, fx, enabled connectors – no secrets, committed |
| Client knowledge | `CLIENT.md` (from template) | people, approvals, measurement quirks, do-not-touch – grows with the work |
| Rules for Claude | `CLAUDE.md` (rendered from `CLAUDE.md.template`) | spend needs OK, dry-run first, secrets, approvals, currencies |
| Connector registry | `connectors/registry.json` | every system: status, MCP server, env, secrets, skills |
| Local MCP servers | `mcp/` | Google Ads write, Sklik, Fénix, Heureka, Beed, GSC, BigQuery, Gmail, Drive, Slack, Microsoft Ads, TikTok, ClickUp, Microsoft 365, shop platforms; `_template/` for new ones |
| Skills | `skills_library/` → `.claude/skills/` | only those of enabled connectors are installed |
| Builders | `mcp/ads_write_mcp/build_search_campaign.py`, `mcp/sklik_mcp/build_sklik_campaign.py`, `campaigns/lib/shopping_tiering.py` | Search campaigns from JSON specs, hero PMax + Manual tiers |
| Daily checks | `tools/detect/` | anomalies vs median, plan pacing, push via ntfy |
| Scheduled jobs | `tools/scheduled/` | read-only LLM reports on the server |
| Approved operations | `tools/ops/` | timed launches/pauses/budgets, deterministic, no LLM |
| Chat watch | `tools/chat_watch/` | DMs/mentions → draft reply → push; posts only after approval |
| Server | `server/` | VPS bootstrap, one Linux user per client, systemd timers |

## Connector catalogue

Status: **production** runs at a client today · **hosted** vendor MCP we have used · **vendor** vendor MCP not used
yet, verify at onboarding · **template** our scaffold, written without access, test before relying on it ·
**manual** no API, the skill describes exports/UI.

| Category | Systems |
|---|---|
| Ads | Google Ads (production) · Meta Ads (hosted) · Sklik (production) · Microsoft Ads (template) · TikTok Ads (template) · LinkedIn Ads (manual) |
| Feeds & comparison | Merchant Center (production) · Mergado (hosted) · Heureka + Beed (production) · Zboží/Fénix (production) · GLAMI, Pricemania, Ceneo … (manual) |
| Analytics | GA4, GTM, Search Console, BigQuery (production) |
| Shop platform | Shopify (vendor) · Shoptet, WooCommerce, Upgates (template) · custom (manual) |
| Tasks | Linear (hosted) · Jira, Asana, Notion, monday (vendor) · ClickUp (template) · Trello / none → `reports/changelog.md` |
| Chat | Slack (production) · MS Teams (template) · Google Chat (manual) |
| Mail | Gmail (production) · Outlook (template) – read-only |
| Files | Google Drive + Sheets (production) · SharePoint/OneDrive (template) · Dropbox (manual) |

Adding a system: copy `mcp/_template/`, add an entry to `connectors/registry.json`, a skill to `skills_library/`, the
auth steps to `docs/auth/`, and a key to `client.example.json → connectors`.

## Several clients on one machine

- One repo per client, one `secrets/` per repo; project-scoped MCP servers only (never claude.ai account connectors).
- Hosted servers (Meta, Linear, Mergado …) keep one login per Claude user – `client.json` ids are the allow-list.
- Google ADC is per machine user: one Google identity with access to all clients, or `CLOUDSDK_CONFIG` per repo.
  On the server each client is its own Linux user, so everything is separate (`server/README.md`).

## Keeping clients up to date with the blueprint

Improvements found at one client (a new gotcha in a skill, a fix in a server) go back here first, then into each
client repo: `git remote add blueprint <url> && git fetch blueprint && git merge blueprint/main` (the first time with `--allow-unrelated-histories`, because a template copy starts a new history) – client files
(`client.json`, `CLIENT.md`, `campaigns/`, `reports/`) never exist in the blueprint, so merges do not conflict there.
