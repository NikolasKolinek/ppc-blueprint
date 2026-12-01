"""Call a Mergado MCP tool directly over HTTP.

Bypasses the in-process MCP client, which keeps whatever header it started
with, so a token fix applies without restarting the editor. Prints the tool's
JSON result to stdout.

    python mergado_call.py <tool_name> '<json args>'
"""

import json
import pathlib
import sys

import requests

CONFIG = pathlib.Path(__file__).resolve().parent.parent / ".mcp.json"
_state = {"sid": None}


def _session():
    cfg = json.loads(CONFIG.read_text())["mcpServers"]["mergado"]
    url = cfg["url"]
    headers = {
        "Authorization": cfg["headers"]["Authorization"],
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    return url, headers


def _post(url, headers, body):
    h = dict(headers)
    if _state["sid"]:
        h["Mcp-Session-Id"] = _state["sid"]
    r = requests.post(url, headers=h, json=body, timeout=120)
    if sid := r.headers.get("Mcp-Session-Id"):
        _state["sid"] = sid
    if "text/event-stream" in r.headers.get("Content-Type", ""):
        for line in r.text.splitlines():
            if line.startswith("data:"):
                return json.loads(line[5:].strip())
        return None
    return r.json() if r.text.strip() else None


def call(tool, args):
    url, headers = _session()
    _post(url, headers, {
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                   "clientInfo": {"name": "cli", "version": "1"}}})
    _post(url, headers, {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
    resp = _post(url, headers, {
        "jsonrpc": "2.0", "id": 2, "method": "tools/call",
        "params": {"name": tool, "arguments": args}})
    result = (resp or {}).get("result", {})
    text = "".join(c.get("text", "") for c in result.get("content", []))
    if result.get("isError"):
        return {"_error": text}
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {"_raw": text}


if __name__ == "__main__":
    tool = sys.argv[1]
    args = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
    print(json.dumps(call(tool, args), ensure_ascii=False))
