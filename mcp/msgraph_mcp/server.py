"""Microsoft 365 MCP server (Graph) – one server, three roles chosen by MS_GRAPH_MODE. STATUS: template, test at onboarding.
  mail   Outlook mailbox, read-only (search, read, list attachments)           → server name mail-<slug>
  teams  Teams chats and channels: read; post only with dry_run=False after OK → server name chat-<slug>
  files  OneDrive / SharePoint: search and download, read-only                 → server name files-<slug>
Login: python mcp/msgraph_mcp/login.py <modes> (device code, token in secrets/ms_graph_token.json).
Guard rail: the signed-in user must be on MS_EXPECTED_DOMAIN.
"""
import json
import os
import re
import time

import requests
from fastmcp import FastMCP

G = "https://graph.microsoft.com/v1.0"
MODE = os.environ["MS_GRAPH_MODE"]
TOKEN_FILE = os.environ["MS_TOKEN_FILE"]
DOMAIN = os.environ.get("MS_EXPECTED_DOMAIN", "")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ROLE = {"mail": "mail", "teams": "chat", "files": "files"}[MODE]
mcp = FastMCP(f"{ROLE}-{os.environ.get('CLIENT_SLUG', 'client')}")
_s = {"tok": None, "exp": 0, "me": None}


def _app() -> dict:
    out = {}
    for line in open(os.path.join(ROOT, "secrets", "ms_graph_app")).read().splitlines():
        m = re.match(r'\s*(\w+)\s*=\s*"?([^"]*)"?', line)
        if m:
            out[m.group(1)] = m.group(2)
    return out


def _h() -> dict:
    if time.time() > _s["exp"] - 60:
        a, saved = _app(), json.load(open(TOKEN_FILE))
        t = requests.post(f"https://login.microsoftonline.com/{a.get('tenant', 'organizations')}/oauth2/v2.0/token",
                          data={"grant_type": "refresh_token", "client_id": a["client_id"], "refresh_token": saved["refresh_token"],
                                "scope": saved["scope"]}, timeout=30).json()
        if "access_token" not in t:
            raise RuntimeError(f"token refresh failed: {t.get('error')} – run mcp/msgraph_mcp/login.py")
        _s.update(tok=t["access_token"], exp=time.time() + t.get("expires_in", 3600))
        if t.get("refresh_token"):
            json.dump({**saved, "refresh_token": t["refresh_token"]}, open(TOKEN_FILE, "w"))
    h = {"Authorization": "Bearer " + _s["tok"]}
    if _s["me"] is None:
        me = requests.get(G + "/me", headers=h, timeout=30).json()
        upn = me.get("userPrincipalName", "")
        if DOMAIN and not upn.lower().endswith("@" + DOMAIN.lower()):
            raise RuntimeError("signed-in user is not on the client domain – refusing")
        _s["me"] = upn
    return h


def _get(path: str, **params) -> dict:
    r = requests.get(G + path, headers={**_h(), "ConsistencyLevel": "eventual"}, params=params, timeout=60)
    if r.status_code != 200:
        raise RuntimeError(f"Graph {path} {r.status_code}: {r.text[:300]}")
    return r.json()


if MODE == "mail":
    @mcp.tool
    def search_messages(query: str, limit: int = 20) -> list:
        """Mailbox search (KQL, e.g. from:heureka subject:feed). Newest first: id, from, subject, date, preview."""
        j = _get("/me/messages", **{"$search": f'"{query}"', "$top": min(limit, 50),
                                    "$select": "id,from,subject,receivedDateTime,bodyPreview,hasAttachments"})
        return [{"id": m["id"], "from": ((m.get("from") or {}).get("emailAddress") or {}).get("address"), "subject": m["subject"],
                 "date": m["receivedDateTime"], "preview": m["bodyPreview"][:300], "attachments": m["hasAttachments"]} for m in j["value"]]

    @mcp.tool
    def get_message(message_id: str, max_chars: int = 8000) -> dict:
        """One message as text plus attachment names."""
        m = _get(f"/me/messages/{message_id}", **{"$select": "from,toRecipients,subject,receivedDateTime,body,uniqueBody"})
        body = re.sub(r"<[^>]+>", " ", (m.get("body") or {}).get("content", ""))
        att = _get(f"/me/messages/{message_id}/attachments", **{"$select": "name,size"})["value"]
        return {"subject": m["subject"], "date": m["receivedDateTime"], "body": re.sub(r"\s+", " ", body)[:max_chars],
                "attachments": [{"name": a["name"], "size": a["size"]} for a in att]}

if MODE == "teams":
    @mcp.tool
    def list_chats(limit: int = 30) -> list:
        """Recent chats (1:1 and group): id, topic, type, last update."""
        j = _get("/me/chats", **{"$top": min(limit, 50), "$orderby": "lastMessagePreview/createdDateTime desc", "$expand": "lastMessagePreview"})
        return [{"id": c["id"], "topic": c.get("topic"), "type": c["chatType"], "updated": c.get("lastUpdatedDateTime")} for c in j["value"]]

    @mcp.tool
    def read_chat(chat_id: str, limit: int = 30) -> list:
        """Last messages of a chat as text."""
        j = _get(f"/me/chats/{chat_id}/messages", **{"$top": min(limit, 50)})
        return [{"from": ((m.get("from") or {}).get("user") or {}).get("displayName"), "date": m["createdDateTime"],
                 "text": re.sub(r"<[^>]+>", " ", (m.get("body") or {}).get("content", ""))[:2000]} for m in j["value"]]

    @mcp.tool
    def post_chat_message(chat_id: str, text: str, dry_run: bool = True) -> dict:
        """Post to a chat as the signed-in user. dry_run=True returns the text only – post after the operator approves it."""
        if dry_run:
            return {"mode": "DRY RUN – nothing sent", "chat": chat_id, "text": text}
        r = requests.post(G + f"/chats/{chat_id}/messages", headers=_h(), json={"body": {"content": text}}, timeout=60)
        return {"mode": "APPLIED" if r.status_code == 201 else f"ERROR {r.status_code}", "detail": r.text[:200]}

if MODE == "files":
    @mcp.tool
    def search_files(query: str, limit: int = 25) -> list:
        """Search OneDrive and SharePoint files the user can see: id, drive, name, path, modified, web url."""
        r = requests.post(G + "/search/query", headers=_h(), timeout=60, json={"requests": [
            {"entityTypes": ["driveItem"], "query": {"queryString": query}, "size": min(limit, 50)}]}).json()
        hits = [h for c in r["value"][0]["hitsContainers"] for h in c.get("hits", [])]
        return [{"id": h["resource"]["id"], "drive": h["resource"].get("parentReference", {}).get("driveId"), "name": h["resource"]["name"],
                 "modified": h["resource"].get("lastModifiedDateTime"), "url": h["resource"].get("webUrl")} for h in hits]

    @mcp.tool
    def download(drive_id: str, item_id: str, out_dir: str = "imports") -> dict:
        """Download one file into the repo (out_dir must stay inside the repo; imports/ is git-ignored)."""
        base = os.path.realpath(os.path.join(ROOT, out_dir))
        if not base.startswith(ROOT + os.sep):
            raise RuntimeError("out_dir must be inside the repo")
        meta = _get(f"/drives/{drive_id}/items/{item_id}")
        os.makedirs(base, exist_ok=True)
        target = os.path.join(base, os.path.basename(meta["name"]))
        with requests.get(G + f"/drives/{drive_id}/items/{item_id}/content", headers=_h(), stream=True, timeout=300) as r:
            r.raise_for_status()
            with open(target, "wb") as f:
                for chunk in r.iter_content(1 << 16):
                    f.write(chunk)
        return {"saved": os.path.relpath(target, ROOT), "size_kb": os.path.getsize(target) // 1024}

if __name__ == "__main__":
    mcp.run()
