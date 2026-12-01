# Blueprint design (binding for everything in this repo)

Goal: a new client repo is created from this template, `client.json` is filled in, `python setup.py` asks for secrets and
generates the rest – and from day one Claude has working connectors, platform skills and the safety rules. Everything
here is **client-neutral**: no client names, account ids, people, domains or URLs of a real client. Examples use
"Acme Shop" / `acme` / `acme.cz` and obviously fake ids (`123-456-7890`).

## Layout

```
client.example.json     → client.json: the ONLY place for client facts used by code (ids, currencies, domains, tools)
CLIENT.md.template      → CLIENT.md: client knowledge for Claude (people, approvals, quirks); grows with the work
CLAUDE.md.template      → CLAUDE.md: rules for Claude, rendered by setup.py from client.json
setup.py                → interactive onboarding: secrets, .mcp.json, CLAUDE.md, skills, checks (--check, --print-mcp)
connectors/registry.json  every known system: category, status, server, env, secrets, skills
mcp/<name>_mcp/         local MCP servers (python, FastMCP); config only from env vars / CLIENT_CONFIG=client.json
skills_library/<id>/SKILL.md   all skills; setup.py copies the ones of enabled connectors into .claude/skills/
tools/                  run_env.py, host.py, detect/ (daily anomaly push), ops/ (approved-operations queue),
                        scheduled/ (read-only report jobs), slack_watch/ → chat_watch/
server/                 Hetzner/any-VPS bootstrap: cloud-init.yaml, add_client.sh, systemd units (templated by slug)
campaigns/, archive/, reports/, docs/   working dirs (empty, .gitkeep)
secrets/                git-ignored; every token file lives here
```

## Naming

- MCP server names in `.mcp.json`: shared vendor/official ones keep their name (`google-ads`, `google-ads-write`,
  `merchant-center`, `google-analytics`, `google-sheets`, `meta-ads`, `mergado`); client-scoped ones are
  `<role>-<slug>`: `tasks-<slug>`, `chat-<slug>`, `mail-<slug>`, `files-<slug>`, `gsc-<slug>`, `bq-<slug>`,
  `sklik-<slug>`, `heureka-<slug>`, … Skills refer to them as e.g. "the chat server (`chat-<slug>`)", never with a
  concrete slug.
- Role-based servers (tasks, chat, mail, files, shop) hide which product the client uses; the matching skill has a
  short section per product (Linear / Jira / ClickUp / Asana / Notion …).

## Connector status (shown by setup.py and in README)

production – runs at a client today · hosted – vendor MCP we have used · vendor – vendor MCP not yet used, verify ·
template – our scaffold written without access, finish + test at onboarding · manual – no API, skill describes the UI/export way.
Skills of template/vendor/manual connectors must say so in their first lines ("Status: template – not tested").

## Rules every skill and script keeps (rendered into CLAUDE.md)

1. Spend needs an explicit OK ("spusť"/"go"): new campaigns are built PAUSED; enabling, raising budgets, loosening
   targets only after the approver says so; approval for one change does not carry over.
2. Write tools are dry-run by default; `--apply` / `dry_run=false` only after the dry run is clean.
3. Secrets stay in `secrets/`; never print or paste them.
4. OAuth/login URLs are sent as text, never opened in a browser (wrong-account risk).
5. Chat posts and emails only after the operator approves the exact text. Mail is read-only.
6. Only the client's own workspaces/accounts (hosted connectors may see other clients of the same login).
7. Customer data / HAR files: analysed locally, deleted afterwards.
8. Different currencies are never summed; convert only with `client.json → fx` and say so.
9. After every applied change: comment on the matching task (tasks connector) or append to reports/changelog.md.
10. Scheduled changes only through tools/ops/queue with the approval quoted; server LLM jobs are read-only.

## Code conventions

- Python ≥ 3.11, one venv `.venv` (requirements.txt), FastMCP for servers, `requests` for REST.
- Every local server reads config from env vars set by `.mcp.json` (see registry) or from `CLIENT_CONFIG`
  (path to client.json). No hard-coded client values; defaults must be empty or neutral and fail loudly.
- Guard rails stay: expected-domain / site-filter checks, dry-run defaults, read-only scopes.
- Write docstrings and skills in English; Claude answers the operator in `client.language`.
