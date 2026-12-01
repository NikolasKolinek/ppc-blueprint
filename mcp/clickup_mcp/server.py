"""ClickUp MCP server (tasks connector) – STATUS: template, written without access to a ClickUp workspace; test at
onboarding. If ClickUp's official MCP is available for the client, prefer it and keep this as a fallback.

API v2 (https://developer.clickup.com/reference). Personal API token (pk_…) in CLICKUP_TOKEN_FILE.
  - reading is free: lists, tasks, comments
  - comment_task / set_status default to dry_run=True; dry_run=False only after the operator approves
  - every call checks the token sees the expected workspace (CLICKUP_WORKSPACE = team id)
"""
import os

import requests
from fastmcp import FastMCP

API = "https://api.clickup.com/api/v2"
TOKEN_FILE = os.environ["CLICKUP_TOKEN_FILE"]
WORKSPACE = os.environ.get("CLICKUP_WORKSPACE", "")
DEFAULT_LIST = os.environ.get("CLICKUP_LIST", "")
mcp = FastMCP(f"tasks-{os.environ.get('CLIENT_SLUG', 'client')}")
_ok = {"checked": False}


def _h() -> dict:
    return {"Authorization": open(TOKEN_FILE).read().strip(), "Content-Type": "application/json"}


def _req(method: str, path: str, **kw) -> dict:
    if not _ok["checked"]:
        teams = requests.get(API + "/team", headers=_h(), timeout=60).json().get("teams", [])
        if WORKSPACE and WORKSPACE not in {str(t["id"]) for t in teams}:
            raise RuntimeError("token does not see the client's workspace – refusing")
        _ok["checked"] = True
    r = requests.request(method, API + path, headers=_h(), timeout=60, **kw)
    if r.status_code >= 300:
        raise RuntimeError(f"ClickUp {path} {r.status_code}: {r.text[:300]}")
    return r.json() if r.text else {}


def _task(t: dict) -> dict:
    return {"id": t["id"], "custom_id": t.get("custom_id"), "name": t["name"], "status": (t.get("status") or {}).get("status"),
            "assignees": [a.get("username") for a in t.get("assignees", [])], "due": t.get("due_date"), "url": t.get("url")}


@mcp.tool
def list_tasks(list_id: str = "", query: str = "", include_closed: bool = False, page: int = 0) -> list:
    """Tasks of a list (default CLICKUP_LIST); query filters by name (case-insensitive, client side)."""
    j = _req("GET", f"/list/{list_id or DEFAULT_LIST}/task", params={"include_closed": str(include_closed).lower(), "page": page})
    out = [_task(t) for t in j.get("tasks", [])]
    return [t for t in out if query.lower() in t["name"].lower()] if query else out


@mcp.tool
def get_task(task_id: str) -> dict:
    """One task with description and the last 20 comments."""
    t = _req("GET", f"/task/{task_id}")
    c = _req("GET", f"/task/{task_id}/comment").get("comments", [])[:20]
    return {**_task(t), "description": (t.get("text_content") or "")[:4000],
            "comments": [{"by": (x.get("user") or {}).get("username"), "text": x.get("comment_text", "")[:1000]} for x in c]}


@mcp.tool
def comment_task(task_id: str, text: str, dry_run: bool = True) -> dict:
    """Add a comment (what changed, why, who approved). dry_run=True returns it only."""
    if dry_run:
        return {"mode": "DRY RUN – nothing sent", "task": task_id, "comment": text}
    _req("POST", f"/task/{task_id}/comment", json={"comment_text": text, "notify_all": False})
    return {"mode": "APPLIED", "task": task_id}


@mcp.tool
def set_status(task_id: str, status: str, dry_run: bool = True) -> dict:
    """Move a task to a status that exists in its list. dry_run=True returns the change only."""
    if dry_run:
        return {"mode": "DRY RUN – nothing sent", "task": task_id, "status": status}
    _req("PUT", f"/task/{task_id}", json={"status": status})
    return {"mode": "APPLIED", "task": task_id, "status": status}


if __name__ == "__main__":
    mcp.run()
