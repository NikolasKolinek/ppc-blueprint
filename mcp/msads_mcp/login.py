"""Microsoft Advertising OAuth login (one client per repo).

App registered in the operator's own Entra tenant (any Entra tenant + personal Microsoft accounts, public client,
redirect https://login.microsoftonline.com/common/oauth2/nativeclient). Secrets stay in files:
  secrets/msads_token          developer_token = "…", client_id = "…"
  secrets/msads_refresh.json   refresh token written by this script (never printed)

  login.py listen      prints the sign-in URL (send it as text – never open a browser here) and waits on
                       http://localhost:8765 for the redirect (app redirect URI "http://localhost"); use this one
  login.py url         nativeclient variant – does NOT work in a browser (redirects to /wrongplace, code lost)
  login.py exchange    reads the address the operator lands on from the file msads_code (the whole URL or just the code),
                       exchanges it, writes msads_refresh.json and deletes msads_code
"""
import json, os, re, sys
from urllib.parse import urlencode, urlparse, parse_qs
import requests

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "secrets")
REDIRECT = "https://login.microsoftonline.com/common/oauth2/nativeclient"
SCOPE = "https://ads.microsoft.com/msads.manage offline_access"
AUTH = "https://login.microsoftonline.com/common/oauth2/v2.0/"


def creds():
    out = {}
    for line in open(os.path.join(ROOT, "msads_token")).read().splitlines():
        m = re.match(r'\s*([A-Za-z_ ]+?)\s*[=:]\s*"?([^"]*)"?\s*$', line)
        if m:
            out[m.group(1).strip().lower()] = m.group(2).strip()
    return out


def listen(c, port=8765):
    """Redirect to http://localhost:<port> (registered as "http://localhost", any port works for public clients): a local
    one-shot server takes the code – the nativeclient page drops it (redirects to /wrongplace in a browser)."""
    from http.server import BaseHTTPRequestHandler, HTTPServer
    redirect = f"http://localhost:{port}"
    got = {}

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            q = parse_qs(urlparse(self.path).query)
            got.update({k: v[0] for k, v in q.items()})
            self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.end_headers()
            self.wfile.write("Hotovo, okno můžeš zavřít.".encode() if "code" in q else "Přihlášení selhalo.".encode())

        def log_message(self, *a):
            pass

    print(AUTH + "authorize?" + urlencode({"client_id": c["client_id"], "response_type": "code", "redirect_uri": redirect,
                                           "scope": SCOPE, "prompt": "select_account"}), flush=True)
    srv = HTTPServer(("127.0.0.1", port), H)
    while "code" not in got and "error" not in got:
        srv.handle_request()
    if "error" in got:
        sys.exit(f"login failed: {got.get('error')}: {got.get('error_description', '')[:200]}")
    r = requests.post(AUTH + "token", timeout=60, data={"client_id": c["client_id"], "grant_type": "authorization_code",
                                                         "code": got["code"], "redirect_uri": redirect, "scope": SCOPE})
    if r.status_code != 200:
        sys.exit(f"token exchange failed: {r.status_code} {r.json().get('error')}: {r.json().get('error_description', '')[:200]}")
    path = os.path.join(ROOT, "msads_refresh.json")
    json.dump({"refresh_token": r.json()["refresh_token"]}, open(path, "w"))
    os.chmod(path, 0o600)
    print("saved msads_refresh.json (refresh token)", flush=True)


def main():
    c = creds()
    if sys.argv[1] == "listen":
        return listen(c)
    if sys.argv[1] == "url":
        print(AUTH + "authorize?" + urlencode({"client_id": c["client_id"], "response_type": "code", "redirect_uri": REDIRECT,
                                               "scope": SCOPE, "prompt": "select_account"}))
    else:
        path = os.path.join(ROOT, "msads_code")
        raw = open(path).read().strip()
        code = parse_qs(urlparse(raw).query).get("code", [raw])[0] if "://" in raw else raw
        r = requests.post(AUTH + "token", timeout=60, data={"client_id": c["client_id"], "grant_type": "authorization_code",
                                                             "code": code, "redirect_uri": REDIRECT, "scope": SCOPE})
        if r.status_code != 200:
            sys.exit(f"token exchange failed: {r.status_code} {r.json().get('error')}: {r.json().get('error_description', '')[:200]}")
        json.dump({"refresh_token": r.json()["refresh_token"]}, open(os.path.join(ROOT, "msads_refresh.json"), "w"))
        os.chmod(os.path.join(ROOT, "msads_refresh.json"), 0o600)
        os.remove(path)
        print("saved msads_refresh.json (refresh token), msads_code deleted")


if __name__ == "__main__":
    main()
