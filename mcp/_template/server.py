"""TEMPLATE for a new local MCP server – copy to mcp/<name>_mcp/server.py and register it in connectors/registry.json.

Rules every local server keeps (docs/DESIGN.md):
  - config only from env vars set by .mcp.json (setup.py renders them from client.json + secrets/)
  - token read from a file in secrets/, never printed, never returned in a tool result
  - read tools are free; every write tool takes dry_run=True by default and returns exactly what it would send
  - guard rail: check on first call that the token belongs to the expected client (account id, domain, workspace)
  - small results: aggregate, cap rows, no customer personal data
"""
import os

import requests
from fastmcp import FastMCP

API = "https://api.example.com/v1"
TOKEN_FILE = os.environ["EXAMPLE_TOKEN_FILE"]
EXPECTED = os.environ.get("EXAMPLE_EXPECTED_ACCOUNT", "")
mcp = FastMCP(f"example-{os.environ.get('CLIENT_SLUG', 'client')}")


def _headers() -> dict:
    return {"Authorization": "Bearer " + open(TOKEN_FILE).read().strip(), "Accept": "application/json"}


def _get(path: str, **params) -> dict:
    r = requests.get(API + path, headers=_headers(), params=params, timeout=60)
    if r.status_code != 200:
        raise RuntimeError(f"{path} {r.status_code}: {r.text[:300]}")
    return r.json()


@mcp.tool
def whoami() -> dict:
    """Which account the token belongs to – run first; refuses a foreign account."""
    me = _get("/me")
    if EXPECTED and str(me.get("account_id")) != EXPECTED:
        raise RuntimeError("token belongs to another account – refusing")
    return {"account": me.get("account_id"), "name": me.get("name")}


@mcp.tool
def update_something(item_id: str, value: str, dry_run: bool = True) -> dict:
    """Example write: dry_run=True returns the request only; dry_run=False only after the operator's explicit OK."""
    req = {"method": "PATCH", "path": f"/items/{item_id}", "json": {"value": value}}
    if dry_run:
        return {"mode": "DRY RUN – nothing sent", "request": req}
    r = requests.patch(API + req["path"], headers=_headers(), json=req["json"], timeout=60)
    return {"mode": "APPLIED", "status": r.status_code, "body": r.text[:300]}


if __name__ == "__main__":
    mcp.run()
