"""Microsoft 365 login (Graph, device code) for Teams / Outlook / SharePoint – STATUS: template.

Needs an app registration (public client, "Allow public client flows" on) in the operator's or client's Entra tenant.
secrets/ms_graph_app: client_id = "…" and tenant = "<tenant id or organizations>".
Prints the device-code URL and code as text (never opens a browser), then writes secrets/ms_graph_token.json (0600).
Scopes are delegated and as narrow as the enabled modes need: Mail.Read, Chat.Read, ChatMessage.Send,
ChannelMessage.Read.All (admin consent!), ChannelMessage.Send, Files.Read.All, Sites.Read.All, offline_access.
"""
import json, os, re, sys, time
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SEC = os.path.join(ROOT, "secrets")
MODES = {"mail": ["Mail.Read"], "teams": ["Chat.Read", "ChatMessage.Send", "ChannelMessage.Read.All", "ChannelMessage.Send"],
         "files": ["Files.Read.All", "Sites.Read.All"]}


def app():
    out = {}
    for line in open(os.path.join(SEC, "ms_graph_app")).read().splitlines():
        m = re.match(r'\s*(\w+)\s*=\s*"?([^"]*)"?', line)
        if m:
            out[m.group(1)] = m.group(2)
    return out


if __name__ == "__main__":
    modes = sys.argv[1:] or ["mail", "teams", "files"]
    a = app()
    scope = " ".join(["offline_access", "User.Read"] + [s for m in modes for s in MODES[m]])
    base = f"https://login.microsoftonline.com/{a.get('tenant', 'organizations')}/oauth2/v2.0/"
    d = requests.post(base + "devicecode", data={"client_id": a["client_id"], "scope": scope}, timeout=30).json()
    print(d["message"])  # URL + code as text
    while True:
        time.sleep(d.get("interval", 5))
        t = requests.post(base + "token", data={"grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                                                "client_id": a["client_id"], "device_code": d["device_code"]}, timeout=30).json()
        if "refresh_token" in t:
            path = os.path.join(SEC, "ms_graph_token.json")
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            os.write(fd, json.dumps({"refresh_token": t["refresh_token"], "scope": scope}).encode())
            os.close(fd)
            print("saved", os.path.relpath(path, ROOT))
            break
        if t.get("error") not in ("authorization_pending", "slow_down"):
            sys.exit(f"login failed: {t.get('error')}")
