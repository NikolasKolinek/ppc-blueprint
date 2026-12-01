"""Slack MCP server for ONE client workspace (SLACK_TEAM_DOMAIN, e.g. acme for acme.slack.com).

Project-scoped on purpose: it is configured in this project's .mcp.json, so other clients' projects never see this
workspace. Uses the operator's user token (xoxp-…, file in SLACK_TOKEN_FILE): it sees the channels they are in and
posts under their name.

Guardrails, as in the other local servers:
  - reading is free (channels, history, threads, search, mentions)
  - post_message defaults to dry_run=True and returns exactly what would be sent; nothing is posted without
    dry_run=False, which is only used after the operator approves the text
  - no edit, delete, reactions, channel management or file upload
  - every call checks the token still belongs to the expected workspace
"""

import os
import re
import time

import requests
from fastmcp import FastMCP

API = "https://slack.com/api/"
TOKEN_FILE = os.environ["SLACK_TOKEN_FILE"]
EXPECTED_TEAM = os.environ["SLACK_TEAM_DOMAIN"]
CLIENT_SLUG = os.environ.get("CLIENT_SLUG", "client")

mcp = FastMCP(f"chat-{CLIENT_SLUG}")
_state = {"token": None, "me": None, "users": {}, "channels": None}


def _token() -> str:
    if not _state["token"]:
        found = re.findall(r"xox[a-z]-[A-Za-z0-9-]+", open(TOKEN_FILE).read())
        if not found:
            raise RuntimeError(f"no Slack token in {TOKEN_FILE}")
        _state["token"] = found[0]
    return _state["token"]


def _api(method: str, http: str = "GET", **params) -> dict:
    for _ in range(3):
        kw = {"params": params} if http == "GET" else {"json": params}
        r = requests.request(http, API + method, headers={"Authorization": "Bearer " + _token()}, timeout=60, **kw)
        if r.status_code == 429:
            time.sleep(int(r.headers.get("Retry-After", "5")))
            continue
        body = r.json()
        if not body.get("ok"):
            raise RuntimeError(f"Slack {method}: {body.get('error')}")
        return body
    raise RuntimeError(f"Slack {method}: rate limited")


def _me() -> dict:
    if not _state["me"]:
        me = _api("auth.test")
        if f"//{EXPECTED_TEAM}.slack.com" not in me.get("url", ""):
            raise RuntimeError(f"token belongs to {me.get('url')}, expected {EXPECTED_TEAM}.slack.com – refusing")
        _state["me"] = me
    return _state["me"]


def _user(uid: str) -> str:
    if uid not in _state["users"]:
        try:
            u = _api("users.info", user=uid)["user"]
            _state["users"][uid] = u.get("real_name") or u.get("name") or uid
        except RuntimeError:
            _state["users"][uid] = uid
    return _state["users"][uid]


def _channels() -> list:
    if _state["channels"] is None:
        out, cursor = [], None
        while True:
            body = _api("conversations.list", types="public_channel,private_channel", exclude_archived="true",
                        limit=1000, **({"cursor": cursor} if cursor else {}))
            out += body["channels"]
            cursor = body.get("response_metadata", {}).get("next_cursor")
            if not cursor:
                break
        _state["channels"] = out
    return _state["channels"]


def _channel_id(channel: str) -> str:
    """Accept an id (C…/G…/D…) or a name with or without #."""
    if re.fullmatch(r"[CGD][A-Z0-9]{6,}", channel):
        return channel
    name = channel.lstrip("#").lower()
    for c in _channels():
        if c["name"].lower() == name:
            return c["id"]
    raise RuntimeError(f"channel {channel!r} not found among channels visible to the user")


def _text(t: str) -> str:
    t = re.sub(r"<@([A-Z0-9]+)(\|[^>]*)?>", lambda m: "@" + _user(m.group(1)), t or "")
    t = re.sub(r"<#[A-Z0-9]+\|([^>]*)>", r"#\1", t)
    t = re.sub(r"<(https?://[^|>]+)\|([^>]+)>", r"\2 (\1)", t)
    return re.sub(r"<(https?://[^>]+)>", r"\1", t)


def _msg(m: dict) -> dict:
    out = {"ts": m.get("ts"), "time": time.strftime("%Y-%m-%d %H:%M", time.localtime(float(m.get("ts", 0)))),
           "user": _user(m["user"]) if m.get("user") else m.get("username") or m.get("bot_id"), "text": _text(m.get("text"))}
    if m.get("reply_count"):
        out["replies"] = m["reply_count"]
    if m.get("thread_ts") and m.get("thread_ts") != m.get("ts"):
        out["thread_ts"] = m["thread_ts"]
    if m.get("files"):
        out["files"] = [f.get("name") for f in m["files"]]
    return out


@mcp.tool
def whoami() -> dict:
    """The Slack user and workspace this server acts as."""
    me = _me()
    return {"team": me["team"], "url": me["url"], "user": me["user"], "user_id": me["user_id"]}


@mcp.tool
def list_channels(query: str = "", member_only: bool = True) -> list:
    """Channels visible to the user (name, id, members, topic). member_only: only channels the user is in."""
    _me()
    q = query.lower()
    return [{"name": c["name"], "id": c["id"], "private": c.get("is_private"), "members": c.get("num_members"),
             "topic": (c.get("topic") or {}).get("value", "")[:120]}
            for c in _channels() if (not member_only or c.get("is_member")) and q in c["name"].lower()]


@mcp.tool
def read_channel(channel: str, days: float = 3, limit: int = 100) -> list:
    """Recent top-level messages of a channel (name or id), newest first. Threads: read_thread with the ts."""
    _me()
    body = _api("conversations.history", channel=_channel_id(channel), oldest=str(time.time() - days * 86400),
                limit=min(limit, 200))
    return [_msg(m) for m in body["messages"]]


@mcp.tool
def read_thread(channel: str, ts: str) -> list:
    """All messages of a thread: channel (name or id) and the ts of the parent message."""
    _me()
    out, cursor = [], None
    while True:
        body = _api("conversations.replies", channel=_channel_id(channel), ts=ts, limit=200,
                    **({"cursor": cursor} if cursor else {}))
        out += [_msg(m) for m in body["messages"]]
        cursor = body.get("response_metadata", {}).get("next_cursor")
        if not cursor:
            return out


def _search(query: str, count: int) -> list:
    _me()
    body = _api("search.messages", query=query, count=min(count, 100), sort="timestamp", sort_dir="desc")
    return [{**_msg(m), "channel": (m.get("channel") or {}).get("name"), "permalink": m.get("permalink")}
            for m in body["messages"]["matches"]]


@mcp.tool
def search_messages(query: str, count: int = 30) -> list:
    """Slack search syntax (in:#kanal from:@jmeno after:2026-11-01 "fráze"), newest first."""
    return _search(query, count)


@mcp.tool
def my_mentions(days: float = 3, count: int = 50) -> list:
    """Messages mentioning the user in the last N days (channels and DMs the user can see)."""
    me = _me()
    after = time.strftime("%Y-%m-%d", time.localtime(time.time() - (days + 1) * 86400))
    return _search(f"<@{me['user_id']}> after:{after}", count)


@mcp.tool
def post_message(channel: str, text: str, thread_ts: str = "", dry_run: bool = True) -> dict:
    """Post as the user. dry_run=True (default) only returns what would be sent – show it to the operator and post with
    dry_run=False only after he approves the exact text. thread_ts replies in a thread."""
    me = _me()
    cid = _channel_id(channel)
    req = {"channel": cid, "text": text, **({"thread_ts": thread_ts} if thread_ts else {})}
    if dry_run:
        return {"mode": "DRY RUN – nothing posted", "as": me["user"], "workspace": me["url"], "request": req}
    body = _api("chat.postMessage", http="POST", **req)
    link = _api("chat.getPermalink", channel=cid, message_ts=body["ts"]).get("permalink")
    return {"mode": "POSTED", "ts": body["ts"], "permalink": link}


if __name__ == "__main__":
    mcp.run()
