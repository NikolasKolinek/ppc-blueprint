# Read-only report scripts

Scripts here feed scheduled jobs: a job prompt contains `{run:tools/reports/<script>.py args}` and
`tools/scheduled/run_due.py` replaces it with the script's stdout before the (tool-restricted, read-only) Claude
session starts. Rules:

- read only – no mutate calls, no `--apply`, no writes outside stdout;
- config from `client.json` via `tools/config.py`, credentials via `tools/run_env.py` (the runner uses it);
- output Markdown the report can quote; keep currencies per market.
