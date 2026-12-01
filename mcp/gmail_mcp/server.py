"""Gmail MCP server for one client mailbox only – read-only, own login (gmail_mcp/login.py, token in gmail_token.json).

Project-scoped in .mcp.json like the other <role>-<slug> servers. The claude.ai Gmail connector is signed in to the operator's
personal account and must not be used for client work (one Claude account serves several clients).

Guardrails:
  - scope gmail.readonly, no tool sends, drafts, labels or deletes
  - every session checks the mailbox is on the client domain (GMAIL_EXPECTED_DOMAIN)
  - attachments are saved only under gmail_mcp/attachments/ (customer data: analyse locally, delete afterwards)
"""

import base64
import json
import os
import re
import time

import requests
from fastmcp import FastMCP

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # repo root
TOKEN_FILE = os.environ.get("GMAIL_TOKEN_FILE", os.path.join(ROOT, "secrets", "gmail_token.json"))
CLIENT_FILE = os.path.expanduser(os.environ.get("GMAIL_CLIENT_FILE", "~/.config/ppc/google-oauth-client.json"))
DOMAIN = os.environ["GMAIL_EXPECTED_DOMAIN"]
API = "https://gmail.googleapis.com/gmail/v1/users/me/"
QUOTA_PROJECT = os.environ["QUOTA_PROJECT"]
CLIENT_SLUG = os.environ.get("CLIENT_SLUG", "client")
ATTACH_DIR = os.path.join(ROOT, "mail_attachments")

mcp = FastMCP(f"mail-{CLIENT_SLUG}")
_state = {"token": None, "expires": 0, "checked": False}


def _headers() -> dict:
    if time.time() > _state["expires"] - 60:
        c = json.load(open(CLIENT_FILE))["installed"]
        r = requests.post(c["token_uri"], timeout=60, data={"client_id": c["client_id"], "client_secret": c["client_secret"],
                          "refresh_token": json.load(open(TOKEN_FILE))["refresh_token"], "grant_type": "refresh_token"})
        if r.status_code != 200:
            raise RuntimeError(f"token refresh failed: {r.status_code} – run gmail_mcp/login.py again")
        _state.update(token=r.json()["access_token"], expires=time.time() + r.json()["expires_in"])
    return {"Authorization": "Bearer " + _state["token"], "x-goog-user-project": QUOTA_PROJECT}


def _get(path: str, **params) -> dict:
    if not _state["checked"]:
        _state["checked"] = True
        email = _get("profile")["emailAddress"]
        if not email.endswith("@" + DOMAIN):
            _state["checked"] = False
            raise RuntimeError(f"mailbox is {email}, expected @{DOMAIN} – refusing")
    r = requests.get(API + path, headers=_headers(), params=params, timeout=120)
    if r.status_code != 200:
        raise RuntimeError(f"Gmail {path}: {r.status_code} {r.text[:300]}")
    return r.json()


def _hdr(msg: dict) -> dict:
    return {h["name"].lower(): h["value"] for h in msg.get("payload", {}).get("headers", [])
            if h["name"].lower() in ("from", "to", "cc", "subject", "date")}


def _body(part: dict) -> tuple[str, str, list]:
    """(plain, html, attachments) walked from a MIME tree."""
    plain, html, att = "", "", []
    mime, data = part.get("mimeType", ""), part.get("body", {}).get("data")
    if part.get("filename"):
        att.append({"filename": part["filename"], "mimeType": mime, "size": part.get("body", {}).get("size"),
                    "attachment_id": part.get("body", {}).get("attachmentId")})
    elif data and mime == "text/plain":
        plain = base64.urlsafe_b64decode(data).decode("utf-8", "replace")
    elif data and mime == "text/html":
        html = base64.urlsafe_b64decode(data).decode("utf-8", "replace")
    for p in part.get("parts", []):
        a, b, c = _body(p)
        plain, html, att = plain or a, html or b, att + c
    return plain, html, att


def _text(html: str) -> str:
    html = re.sub(r"(?is)<(script|style).*?</\1>", "", html)
    html = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</li>", "\n", html)
    text = re.sub(r"<[^>]+>", "", html)
    for a, b in (("&nbsp;", " "), ("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'), ("&#39;", "'")):
        text = text.replace(a, b)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


@mcp.tool
def search_threads(query: str, limit: int = 20) -> list:
    """Gmail search syntax (from:, to:, subject:, after:YYYY/MM/DD, has:attachment …). Newest first: thread id,
    message count, and subject/sender/date/snippet of the latest message."""
    out = []
    for t in _get("threads", q=query, maxResults=min(limit, 100)).get("threads", []):
        th = _get(f"threads/{t['id']}", format="metadata", metadataHeaders=["From", "To", "Subject", "Date"])
        last = th["messages"][-1]
        out.append({"thread_id": t["id"], "messages": len(th["messages"]), **_hdr(last), "snippet": last.get("snippet")})
    return out


@mcp.tool
def get_thread(thread_id: str, max_chars: int = 8000) -> list:
    """All messages of a thread: headers, plain-text body (HTML converted) cut to max_chars each, attachment list."""
    out = []
    for m in _get(f"threads/{thread_id}", format="full")["messages"]:
        plain, html, att = _body(m["payload"])
        out.append({"message_id": m["id"], **_hdr(m), "body": (plain or _text(html))[:max_chars], "attachments": att})
    return out


@mcp.tool
def download_attachment(message_id: str, attachment_id: str, filename: str) -> str:
    """Save one attachment under gmail_mcp/attachments/ and return the path. Delete it after use if it holds customer data."""
    data = _get(f"messages/{message_id}/attachments/{attachment_id}")["data"]
    os.makedirs(ATTACH_DIR, exist_ok=True)
    path = os.path.join(ATTACH_DIR, re.sub(r"[^\w.\- ]", "_", os.path.basename(filename)) or "attachment")
    with open(path, "wb") as f:
        f.write(base64.urlsafe_b64decode(data))
    return path


if __name__ == "__main__":
    mcp.run()
