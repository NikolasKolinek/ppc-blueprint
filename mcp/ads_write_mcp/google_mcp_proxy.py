"""stdio -> HTTP proxy for Google's hosted MCP endpoints (Merchant, Sheets, ...).

These endpoints want an OAuth bearer token, and ADC access tokens expire after
an hour, so a static Authorization header in .mcp.json would quietly stop
working. This pumps JSON-RPC between Claude's stdio transport and the HTTP
endpoint, refreshing credentials as needed on every request.

Configure per server with MCP_ENDPOINT and MCP_SCOPES (comma separated).
"""

import json
import os
import sys

import google.auth
import google.auth.transport.requests
import requests

ENDPOINT = os.environ["MCP_ENDPOINT"]
SCOPES = [s.strip() for s in os.environ["MCP_SCOPES"].split(",") if s.strip()]
PROJECT = os.environ.get("GOOGLE_CLOUD_PROJECT", "")
# Optional debug trace of request bodies and upstream replies (never headers,
# so the bearer token stays out of it). Off unless MCP_PROXY_LOG is set.
LOG = os.environ.get("MCP_PROXY_LOG", "")


def _log(*parts) -> None:
    if LOG:
        with open(LOG, "a") as f:
            f.write(" | ".join(str(p) for p in parts) + "\n")

_creds = None
_session_id = None


def _token() -> str:
    global _creds
    if _creds is None:
        _creds, _ = google.auth.default(scopes=SCOPES)
    if not _creds.valid:
        _creds.refresh(google.auth.transport.requests.Request())
    return _creds.token


def _headers(message: dict) -> dict:
    h = {
        "Authorization": f"Bearer {_token()}",
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    if PROJECT:
        h["X-Goog-User-Project"] = PROJECT
    if _session_id:
        h["Mcp-Session-Id"] = _session_id
    # Stateless MCP (2026-07-28) carries the protocol version in params._meta
    # and requires it mirrored in HTTP headers along with the method and, for
    # named calls, the target; Google rejects the request with "Header missing"
    # or "Header mismatch" otherwise. Older clients send no _meta, so nothing
    # changes for them.
    params = message.get("params") or {}
    version = (params.get("_meta") or {}).get("io.modelcontextprotocol/protocolVersion")
    if version:
        h["MCP-Protocol-Version"] = version
        h["Mcp-Method"] = message.get("method", "")
        name = params.get("name") or params.get("uri")
        if name:
            h["Mcp-Name"] = name
    return h


def _parse(resp: requests.Response):
    """The endpoint may answer as plain JSON or as an SSE stream."""
    if "text/event-stream" in resp.headers.get("Content-Type", ""):
        for line in resp.text.splitlines():
            if line.startswith("data:"):
                payload = line[5:].strip()
                if payload:
                    return json.loads(payload)
        return None
    return resp.json() if resp.text.strip() else None


def main() -> None:
    global _session_id
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            continue

        try:
            _log("->", line[:1000])
            resp = requests.post(ENDPOINT, headers=_headers(message), data=line, timeout=120)
            _log("<-", resp.status_code, resp.headers.get("Content-Type", ""), resp.text[:1000])
            if sid := resp.headers.get("Mcp-Session-Id"):
                _session_id = sid
            reply = _parse(resp)
            if resp.status_code >= 400 and reply is None:
                reply = {
                    "jsonrpc": "2.0",
                    "id": message.get("id"),
                    "error": {
                        "code": resp.status_code,
                        "message": resp.text[:500] or "upstream error",
                    },
                }
        except Exception as exc:  # keep the pipe alive; surface as JSON-RPC error
            reply = {
                "jsonrpc": "2.0",
                "id": message.get("id"),
                "error": {"code": -32603, "message": str(exc)[:500]},
            }

        # Notifications carry no id and expect no response.
        if reply is not None and message.get("id") is not None:
            sys.stdout.write(json.dumps(reply) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
