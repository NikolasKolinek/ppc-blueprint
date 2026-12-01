"""Scheduled reports: runs the due jobs from schedule.json as headless, read-only Claude Code sessions.

Runs on the server (systemd timer, see server/) or on the operator's Mac. Not cloud routines: cloud agents cannot
reach the project's MCP servers. Reports go to reports/<date>_<job>.md, with a push (tools/host.py notify).

Read-only by construction: the session gets only the MCP servers that exist in .mcp.json and, of their tools, only
the read tools listed in tools/readonly.py (plus a job's own "allow" list in schedule.json). It cannot change accounts, post
to chat or run shell commands. Decisions stay with the operator in a normal session.

Data a job needs from a script (an API without MCP, a long query) is produced BEFORE the session: a placeholder
{run:tools/reports/<script>.py arg …} in the job prompt is replaced by that script's stdout. Only scripts under
tools/reports/ are allowed – keep them read-only. (A job asking the session to run a script itself fails: no Bash.)

schedule.json: [{"job": "<name in jobs/>", "when": "daily" | "every:N" | "YYYY-MM-DD", "allow": [optional extra tools]}]

    run_due.py                run what is due
    run_due.py --job <name>   run one job now (test)
"""
import json, os, re, shlex, subprocess, sys, tempfile, datetime as dt

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
HERE = os.path.join(ROOT, "tools", "scheduled")
MODEL = os.environ.get("REPORT_MODEL", "claude-sonnet-5-5")
STATE = os.path.join(HERE, "state.json")
PY = os.path.join(ROOT, ".venv", "bin", "python")
sys.path.insert(0, os.path.join(ROOT, "tools"))
from host import claude_bin, claude_env, notify  # noqa: E402
from config import NAME  # noqa: E402
from readonly import readonly_config  # noqa: E402

def _expand_runs(prompt):
    """Replace {run:tools/reports/x.py args} with the script's stdout (or an error line the report will show)."""
    def one(m):
        argv = shlex.split(m.group(1))
        rel = os.path.normpath(argv[0])
        if not rel.startswith("tools/reports/") or not rel.endswith(".py"):
            return f"ERROR: {rel} is not under tools/reports/ – not run"
        r = subprocess.run([PY, os.path.join(ROOT, "tools", "run_env.py"), os.path.join(ROOT, rel), *argv[1:]],
                           cwd=ROOT, capture_output=True, text=True, timeout=900, stdin=subprocess.DEVNULL)
        out = r.stdout.strip()
        return out if r.returncode == 0 and out else f"ERROR: {rel} failed: {(r.stderr or r.stdout)[-500:]}"
    return re.sub(r"\{run:([^}]+)\}", one, prompt)


def run_job(job, today):
    name = job["job"]
    prompt = open(os.path.join(HERE, "jobs", name + ".md")).read().replace("{today}", today)
    prompt = _expand_runs(prompt)
    servers, allowed = readonly_config(job.get("allow", []))
    # temp config with only the servers the jobs read from; mode 600 because it may hold tokens
    fd, path = tempfile.mkstemp(suffix=".json")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump({"mcpServers": servers}, f)
        r = subprocess.run([claude_bin(), "-p", prompt, "--model", MODEL, "--mcp-config", path, "--strict-mcp-config",
                            "--allowedTools", ",".join(allowed)], cwd=ROOT, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=1800, env=claude_env())
    finally:
        os.unlink(path)
    os.makedirs(os.path.join(ROOT, "reports", "logs"), exist_ok=True)
    if r.returncode != 0 or not r.stdout.strip():
        with open(os.path.join(ROOT, "reports", "logs", f"{today}_{name}.err"), "w") as f:
            f.write(r.stdout + "\n" + r.stderr)
        notify(f"{NAME}: job failed", f"{name} – see reports/logs")
        return False
    open(os.path.join(ROOT, "reports", f"{today}_{name}.md"), "w").write(r.stdout)
    first = next((l for l in r.stdout.splitlines() if l.strip()), name)
    notify(f"{NAME}: {name}", re.sub(r"[#*`]", "", first))
    return True


def main():
    today = dt.date.today().isoformat()
    path = os.path.join(HERE, "schedule.json")
    jobs = json.load(open(path)) if os.path.exists(path) else []
    if "--job" in sys.argv:
        name = sys.argv[sys.argv.index("--job") + 1]
        job = next((j for j in jobs if j["job"] == name), {"job": name})
        sys.exit(0 if run_job(job, today) else 1)
    state = json.load(open(STATE)) if os.path.exists(STATE) else {}
    for j in jobs:
        # "daily" once a day; "every:N" every N days; a dated job once, also late if the machine was off on the day
        last = state.get(j["job"])
        if j["when"] == "daily":
            due = last != today
        elif j["when"].startswith("every:"):
            due = not last or (dt.date.fromisoformat(today) - dt.date.fromisoformat(last)).days >= int(j["when"][6:])
        else:
            due = j["when"] <= today and not last
        if due and run_job(j, today):
            state[j["job"]] = today
            json.dump(state, open(STATE, "w"), indent=1)


if __name__ == "__main__":
    main()
