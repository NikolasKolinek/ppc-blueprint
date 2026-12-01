"""Run a script with the env of the project's MCP servers (from .mcp.json, as written by setup.py), without printing it.

    .venv/bin/python tools/run_env.py <script.py> [args…]

Every server's env block is loaded (google-ads-write last, so its values win on a clash). A value "@secret:<name>"
is resolved from secrets/<name>. CLIENT_CONFIG points to client.json.
"""
import os, sys, runpy
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import ROOT, mcp_servers, secret  # noqa: E402

servers = mcp_servers()
for name in sorted(servers, key=lambda n: n == "google-ads-write"):
    for k, v in (servers[name].get("env") or {}).items():
        if isinstance(v, str) and v.startswith("@secret:"):
            v = secret(v.split(":", 1)[1], "")
        os.environ[k] = str(v)
os.environ.setdefault("CLIENT_CONFIG", os.path.join(ROOT, "client.json"))
if len(sys.argv) < 2:
    sys.exit(__doc__)
sys.argv = sys.argv[1:]
sys.path.insert(0, os.path.dirname(os.path.abspath(sys.argv[0])))
runpy.run_path(sys.argv[0], run_name="__main__")
