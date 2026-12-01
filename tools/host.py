"""Host helpers shared by the scheduled reports, the detector and the chat watch – the same code runs on the
operator's Mac and on the server (one Linux user per client).

  claude_bin()   ~/.local/bin/claude (server, native install) or the binary inside the VS Code extension (Mac)
  claude_env()   environment for headless runs; on the server the OAuth token comes from ~/.claude_oauth_token
  notify()       ntfy push (topic in secrets/ntfy_topic) + a macOS notification when on the Mac
"""
import glob, os, subprocess, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import ROOT, CLIENT  # noqa: E402

TOPIC_FILE = os.path.join(ROOT, CLIENT.get("server", {}).get("ntfy_topic_file") or "secrets/ntfy_topic")


def claude_bin():
    local = os.path.expanduser("~/.local/bin/claude")
    found = glob.glob(os.path.expanduser("~/.vscode/extensions/anthropic.claude-code-*/resources/native-binary/claude"))
    if sys.platform != "darwin" and os.path.exists(local):
        return local
    if found:
        return max(found, key=os.path.getmtime)
    if os.path.exists(local):
        return local
    raise RuntimeError("Claude binary not found")


def claude_env():
    env = dict(os.environ)
    tok = os.path.expanduser("~/.claude_oauth_token")
    if "CLAUDE_CODE_OAUTH_TOKEN" not in env and os.path.exists(tok):
        env["CLAUDE_CODE_OAUTH_TOKEN"] = open(tok).read().strip()
    return env


def notify(title, text, tags="", url=None):
    """macOS notification (on the Mac) + ntfy push; tags = ntfy emoji tags, url = what a tap on the push opens."""
    text = text.replace('"', "'")[:300]
    if sys.platform == "darwin":
        subprocess.run(["osascript", "-e", f'display notification "{text}" with title "{title.replace(chr(34), chr(39))}"'],
                       check=False)
    if os.path.exists(TOPIC_FILE):
        topic = open(TOPIC_FILE).read().strip()
        hdr = ["-H", f"Title: {title}".encode("ascii", "ignore").decode()]
        if tags:
            hdr += ["-H", f"Tags: {tags}"]
        if url:
            hdr += ["-H", f"Click: {url}"]
        subprocess.run(["curl", "-s", "-o", "/dev/null", "--max-time", "15", *hdr, "-d", text, f"https://ntfy.sh/{topic}"],
                       check=False)
