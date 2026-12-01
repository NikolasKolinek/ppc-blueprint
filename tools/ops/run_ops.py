"""Queue of approved operations – scheduled launches, pauses, budget changes, run once at a set time without an LLM.

An operation is a JSON file in tools/ops/queue/ (committed + pushed from the operator's machine) or
tools/ops/queue_local/ (written on the server, e.g. from a phone session; git-ignored). It exists only after the
approver (client.json → client.approvers) said "go" for exactly that change:

  {"when": "2026-03-01 00:05",                      local time of the server (set the timezone in cloud-init)
   "script": "campaigns/task123_spring_sale.py",    under campaigns/ or archive/, already in git and dry-run checked
   "args": ["--apply"],
   "approved_by": "Jana", "approved_at": "2026-02-27", "approval": "their words, e.g. 'yes, launch it on 1 March'",
   "task": "MKT-123", "note": "what it does"}

The runner (systemd timer every 5 min on the server) runs each due operation once through tools/run_env.py – no LLM –,
logs to reports/ops/<id>.log and pushes a notification. An operation more than 6 h overdue (server was down) is not run
late: it is marked stale and pushed, the approver decides again.

    run_ops.py            run what is due
    run_ops.py --list     pending and finished operations
    run_ops.py --check F  validate one queue file without running it
"""
import datetime as dt, glob, json, os, subprocess, sys
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
HERE = os.path.join(ROOT, "tools", "ops")
STATE = os.path.join(HERE, "state.json")
PY = os.path.join(ROOT, ".venv", "bin", "python")
STALE_H = 6
sys.path.insert(0, os.path.join(ROOT, "tools"))
from host import notify  # noqa: E402


def load(path):
    op = json.load(open(path))
    op["id"] = os.path.splitext(os.path.basename(path))[0]
    op["_when"] = dt.datetime.strptime(op["when"], "%Y-%m-%d %H:%M")
    return op


def validate(op):
    errs = []
    s = op.get("script", "")
    if not (s.startswith("campaigns/") or s.startswith("archive/")) or ".." in s or not s.endswith(".py"):
        errs.append("script must be a .py under campaigns/ or archive/")
    elif not os.path.exists(os.path.join(ROOT, s)):
        errs.append(f"script {s} not found")
    for k in ("approved_by", "approved_at", "approval"):
        if not op.get(k):
            errs.append(f"missing {k}")
    if not isinstance(op.get("args", []), list):
        errs.append("args must be a list")
    return errs


def ops():
    files = sorted(glob.glob(os.path.join(HERE, "queue", "*.json")) + glob.glob(os.path.join(HERE, "queue_local", "*.json")))
    return [load(f) for f in files]


def main():
    state = json.load(open(STATE)) if os.path.exists(STATE) else {}
    if "--check" in sys.argv:
        op = load(sys.argv[sys.argv.index("--check") + 1])
        e = validate(op)
        print("OK" if not e else "INVALID: " + "; ".join(e), "|", op["id"], op["when"], op["script"], op.get("args"))
        sys.exit(1 if e else 0)
    if "--list" in sys.argv:
        for op in ops():
            st = state.get(op["id"], {}).get("status", "pending")
            print(f"{op['when']}  {st:8}  {op['id']}  {op['script']} {' '.join(op.get('args', []))}")
        return
    now = dt.datetime.now()
    for op in ops():
        if op["id"] in state or op["_when"] > now:
            continue
        e = validate(op)
        if e:
            state[op["id"]] = {"status": "invalid", "at": now.isoformat(timespec="minutes"), "errors": e}
            notify("❌ Op invalid", f"{op['id']}: {'; '.join(e)}")
        elif (now - op["_when"]).total_seconds() > STALE_H * 3600:
            state[op["id"]] = {"status": "stale", "at": now.isoformat(timespec="minutes")}
            notify("⏸ Op not run (stale)", f"{op['id']} was due {op['when']} – decide again")
        else:
            os.makedirs(os.path.join(ROOT, "reports", "ops"), exist_ok=True)
            log = os.path.join(ROOT, "reports", "ops", op["id"] + ".log")
            r = subprocess.run([PY, os.path.join(ROOT, "tools", "run_env.py"), os.path.join(ROOT, op["script"]), *op.get("args", [])],
                               cwd=ROOT, capture_output=True, text=True, timeout=1800, stdin=subprocess.DEVNULL)
            open(log, "w").write(f"$ {op['script']} {' '.join(op.get('args', []))}\nexit {r.returncode}\n\n{r.stdout}\n{r.stderr}")
            ok = r.returncode == 0
            state[op["id"]] = {"status": "done" if ok else "failed", "exit": r.returncode, "at": now.isoformat(timespec="minutes")}
            tail = (r.stdout.strip().splitlines() or [""])[-1][:150]
            notify("✅ Op done" if ok else "❌ Op failed", f"{op['id']}: {tail}" + ("" if ok else " – see reports/ops"))
        json.dump(state, open(STATE, "w"), indent=1)


if __name__ == "__main__":
    main()
