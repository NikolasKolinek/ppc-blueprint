"""Chat watch: new DMs and mentions of the operator in the client's chat → a Claude session drafts what to do and a
reply → ntfy push (mobile + Mac). Nothing is changed and nothing is posted by the watcher: the operator approves the
draft ("approve task <id>" in a normal session, or in the phone session the server opens), and that session does the
work, showing the reply text first.

Chat products: Slack is implemented (mcp/slack_mcp, server chat-<slug>). Microsoft Teams: TODO – the chat-<slug> server
would be mcp/msgraph_mcp in teams mode; new_messages()/context() need a Graph version (chats/getAllMessages delta).
Google Chat: manual.

Only a one-line summary leaves the machine (ntfy topic in secrets/ntfy_topic); the draft stays in tasks/.

    watch.py            one poll (systemd timer every 5 minutes while switched on, see server/watch)
    watch.py --dry      show what would be processed, start nothing
"""
import datetime as dt, glob, json, os, re, subprocess, sys, tempfile, time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
HERE = os.path.join(ROOT, "tools", "chat_watch")
TASKS = os.path.join(HERE, "tasks")
STATE = os.path.join(HERE, "state.json")
QUIET = 180          # a conversation is processed once its last message is 3 min old (people send bursts)
MAX_PER_HOUR = 6     # cost guard: above this only a notification, no session
sys.path.insert(0, os.path.join(ROOT, "tools"))
import host  # noqa: E402
from config import CLIENT, SLUG, NAME, enabled, mcp_servers, secret  # noqa: E402
from readonly import readonly_config  # noqa: E402

CHAT = enabled("chat")
SERVER = f"chat-{SLUG}"
cfg = mcp_servers()
if CHAT != "slack" or SERVER not in cfg:
    sys.exit(f"chat watch: chat product is {CHAT!r} (server {SERVER} {'present' if SERVER in cfg else 'missing'}) – "
             "only Slack is implemented, run setup.py first")
for k, v in (cfg[SERVER].get("env") or {}).items():
    os.environ[k] = secret(v.split(":", 1)[1], "") if str(v).startswith("@secret:") else str(v)
sys.path.insert(0, os.path.join(ROOT, "mcp", "slack_mcp"))
import server as slack  # noqa: E402

READ_SERVERS, ALLOWED = readonly_config()


def claude_bin():
    return host.claude_bin()


def notify(title, text, task_id="", url=None):
    text = re.sub(r"[#*`]", "", text).strip()[:200]
    suffix = "\n→ tap: opens the Claude session with the draft" if url else (f"\n→ in Claude: approve task {task_id}" if task_id else "")
    host.notify(title, text + suffix, "speech_balloon", url)


def load_state():
    if os.path.exists(STATE):
        return json.load(open(STATE))
    return {"since": time.time(), "done": {}, "runs": []}   # first run: no backlog


_bots = {}


def is_bot(uid):   # apps and bots post updates into DMs: not requests
    if uid not in _bots:
        try:
            u = slack._api("users.info", user=uid)["user"]
            _bots[uid] = bool(u.get("is_bot") or u.get("is_app_user") or uid == "USLACKBOT")
        except RuntimeError:
            _bots[uid] = False
    return _bots[uid]


def new_messages(state, me):
    """DMs (im/mpim) and @mentions newer than state['since'], not from the operator, grouped by conversation/thread."""
    after = time.strftime("%Y-%m-%d", time.localtime(state["since"] - 86400))
    found = []
    def pages(q):   # newest first; page on until we reach state['since'] (busy workspaces have hundreds of messages a day)
        for page in range(1, 21):
            res = slack._api("search.messages", query=q, count=100, page=page, sort="timestamp", sort_dir="desc")["messages"]
            yield from res["matches"]
            if not res["matches"] or float(res["matches"][-1]["ts"]) <= state["since"] or page >= res["paging"]["pages"]:
                return

    for q in (f"after:{after}", f"<@{me['user_id']}> after:{after}"):
        for m in pages(q):
            ch = m.get("channel") or {}
            if float(m["ts"]) <= state["since"] or m.get("user") == me["user_id"] or not m.get("user") or is_bot(m["user"]):
                continue
            mention = f"<@{me['user_id']}>" in (m.get("text") or "")
            if not (ch.get("is_im") or ch.get("is_mpim") or mention):
                continue
            thread = (re.search(r"thread_ts=([0-9.]+)", m.get("permalink", "")) or [None, None])[1] or m["ts"]
            found.append({"channel": ch.get("id"), "channel_name": ch.get("name"), "is_dm": bool(ch.get("is_im") or ch.get("is_mpim")),
                          "thread": thread, "ts": m["ts"], "user": slack._user(m["user"]), "permalink": m.get("permalink")})
    convs = {}
    for f in found:
        convs.setdefault(f"{f['channel']}:{f['thread']}", []).append(f)
    return convs


def context(conv):
    c = conv[0]
    try:
        msgs = slack._api("conversations.replies", channel=c["channel"], ts=c["thread"], limit=200)["messages"]
    except RuntimeError:
        msgs = []
    if len(msgs) <= 1 and c["is_dm"]:   # not a thread: recent DM history instead
        msgs = list(reversed(slack._api("conversations.history", channel=c["channel"], limit=15)["messages"]))
    return [slack._msg(m) for m in msgs]


LIVE_MAX = 2          # open phone sessions kept at once (each ~1.5 GB with its MCP servers; size the server for it)
LIVE_HOURS = 24      # a phone session is closed after this


def live_cleanup():
    """Close draft sessions older than LIVE_HOURS and keep at most LIVE_MAX - 1 open before a new one starts."""
    out = subprocess.run(["tmux", "list-sessions", "-F", "#{session_name} #{session_created}"], capture_output=True, text=True)
    sw = sorted((int(t), n) for n, t in (l.split() for l in out.stdout.splitlines() if l.startswith("sw-")))
    for i, (t, n) in enumerate(sw):
        if time.time() - t > LIVE_HOURS * 3600 or i < len(sw) - (LIVE_MAX - 1):
            subprocess.run(["tmux", "kill-session", "-t", n], check=False)


def run_live(task_id, d, c, prompt):
    """Interactive session with Remote Control: the push opens Claude on the phone with the draft ready.
    Read tools run without asking; any write asks for approval in the app. Returns (session url, draft) or (None, "")."""
    live_cleanup()
    open(os.path.join(d, "prompt.txt"), "w").write(prompt)
    allowed = ALLOWED + [f"Write(/{os.path.relpath(d, ROOT)}/**)"]
    sh = os.path.join(d, "start.sh")
    open(sh, "w").write("#!/bin/sh\ncd " + ROOT + "\nexec env -u CLAUDE_CODE_OAUTH_TOKEN " + claude_bin() +
                        f' --remote-control "{NAME} chat {task_id}" --permission-mode default --allowedTools "{",".join(allowed)}" -- "$(cat {d}/prompt.txt)"\n')
    os.chmod(sh, 0o700)
    name = "sw-" + task_id
    subprocess.run(["tmux", "new-session", "-d", "-s", name, "-x", "200", "-y", "50", sh], check=True)
    url, draft_path = None, os.path.join(d, "draft.md")
    for _ in range(120):                       # up to 20 min for the draft
        time.sleep(10)
        pane = subprocess.run(["tmux", "capture-pane", "-pt", name, "-S", "-200"], capture_output=True, text=True).stdout
        if not url:
            m = re.search(r"https://claude\.ai/code/session_\w+", pane)
            url = m.group(0) if m else None
        if "No, exit" in pane or "Not now" in pane:   # one-off TUI dialogs (renderer offer …) would block the phone
            subprocess.run(["tmux", "send-keys", "-t", name, "Down", "Enter"], check=False)
        if os.path.exists(draft_path) and os.path.getsize(draft_path) > 50:
            time.sleep(5)
            return url, open(draft_path).read()
        if subprocess.run(["tmux", "has-session", "-t", name], capture_output=True).returncode:
            break
    return url, ""


def run_task(task_id, conv, msgs):
    c = conv[0]
    d = os.path.join(TASKS, task_id)
    os.makedirs(d, exist_ok=True)
    json.dump({"conversation": conv, "messages": msgs}, open(os.path.join(d, "chat.json"), "w"), ensure_ascii=False, indent=1)
    prompt = open(os.path.join(HERE, "prompt.md")).read().format(
        today=dt.date.today().isoformat(), task_id=task_id, sender=c["user"], client=NAME,
        operator=CLIENT["client"].get("operator", "the operator"), language=CLIENT["client"].get("language", "en"),
        where=("DM" if c["is_dm"] else f"#{c['channel_name']}") + f" ({c['channel']}, thread {c['thread']})",
        permalink=c["permalink"], messages=json.dumps(msgs, ensure_ascii=False, indent=1),
        draft_path=os.path.relpath(os.path.join(d, "draft.md"), ROOT))
    url, draft = run_live(task_id, d, c, prompt) if sys.platform != "darwin" else (None, "")
    if not draft.strip():                      # Mac, or the live session failed: headless draft as before
        fd, mcp = tempfile.mkstemp(suffix=".json")
        try:
            with os.fdopen(fd, "w") as f:   # mode 600, holds tokens
                json.dump({"mcpServers": READ_SERVERS}, f)
            r = subprocess.run([claude_bin(), "-p", prompt + "\n\n(Headless run: return the draft as your answer instead of writing the file.)",
                                "--output-format", "json", "--mcp-config", mcp, "--strict-mcp-config",
                                "--allowedTools", ",".join(ALLOWED)], cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                               timeout=1800, env=host.claude_env())
        finally:
            os.unlink(mcp)
        try:
            draft = json.loads(r.stdout).get("result", "")
        except json.JSONDecodeError:
            draft = ""
        if not draft.strip():
            open(os.path.join(d, "error.log"), "w").write(r.stdout + "\n" + r.stderr)
            notify(f"Chat: {c['user']}", "Could not process the new message, see tools/chat_watch/tasks/" + task_id)
            return
        open(os.path.join(d, "draft.md"), "w").write(draft)
    json.dump({"session_url": url, "status": "draft", "created": dt.datetime.now().isoformat(timespec="seconds"),
               "sender": c["user"], "permalink": c["permalink"]}, open(os.path.join(d, "meta.json"), "w"), indent=1)
    first = next((l for l in draft.splitlines() if l.strip()), "draft ready")
    notify(f"Chat: {c['user']}", first, task_id, url)


def main():
    dry = "--dry" in sys.argv
    state = load_state()
    me = slack._me()
    now = time.time()
    convs = new_messages(state, me)
    state["runs"] = [t for t in state["runs"] if t > now - 3600]
    newest = state["since"]
    for key, conv in sorted(convs.items(), key=lambda kv: max(float(m["ts"]) for m in kv[1])):
        last = max(float(m["ts"]) for m in conv)
        if now - last < QUIET:          # still being written: next poll
            continue
        if state["done"].get(key, 0) >= last:
            continue
        task_id = dt.datetime.now().strftime("%m%d-%H%M") + "-" + re.sub(r"\W", "", conv[0]["user"].split()[0].lower())[:10]
        print("task", task_id, key, conv[0]["user"], len(conv), "message(s)")
        if not dry:
            if len(state["runs"]) >= MAX_PER_HOUR:
                notify(f"Chat: {conv[0]['user']}", "New message (hourly session limit reached – handle it by hand).")
            else:
                state["runs"].append(now)
                run_task(task_id, conv, context(conv))
            state["done"][key] = last
        newest = max(newest, last)
    if not dry:
        # keep 'since' behind conversations that are still quiet-waiting, so they are picked up next time
        pending = [max(float(m["ts"]) for m in c) for k, c in convs.items() if state["done"].get(k, 0) < max(float(m["ts"]) for m in c)]
        state["since"] = min([newest] + [p - 1 for p in pending]) if pending else max(state["since"], newest)
        state["done"] = {k: v for k, v in state["done"].items() if v > now - 7 * 86400}
        json.dump(state, open(STATE, "w"), indent=1)


if __name__ == "__main__":
    main()
