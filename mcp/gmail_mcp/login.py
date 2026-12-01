"""One-time login for the Gmail server: scope gmail.readonly only, token in gmail_token.json (mode 600).

Separate from the project's ADC login on purpose, so it cannot affect Google Ads, Merchant Center, Sheets, Drive or GTM. Log in with the client mailbox (LOGIN_HINT env, e.g. the operator's client address).
Prints the URL to open by hand in the client's browser profile; never opens a browser itself.

    ads_write_mcp/.venv/bin/python gmail_mcp/login.py
"""
import base64, hashlib, http.server, json, os, secrets, urllib.parse
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # repo root
TOKEN = os.path.join(ROOT, "secrets", "gmail_token.json")
c = json.load(open(os.path.expanduser(os.environ.get("GOOGLE_OAUTH_CLIENT_FILE", "~/.config/ppc/google-oauth-client.json"))))["installed"]
verifier = secrets.token_urlsafe(64)
state = secrets.token_urlsafe(16)
result = {}


class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        if "code" in q or "error" in q:
            result.update({k: v[0] for k, v in q.items()})
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write("Hotovo, toto okno můžeš zavřít.".encode())

    def log_message(self, *a):
        pass


srv = http.server.HTTPServer(("127.0.0.1", 0), H)
redirect = f"http://localhost:{srv.server_port}"
url = c["auth_uri"] + "?" + urllib.parse.urlencode({
    "client_id": c["client_id"], "redirect_uri": redirect, "response_type": "code", "access_type": "offline",
    "prompt": "consent", "scope": "https://www.googleapis.com/auth/gmail.readonly", "state": state,
    "login_hint": os.environ.get("LOGIN_HINT", ""), "code_challenge_method": "S256",
    "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()})
print(url, flush=True)
while not result:
    srv.handle_request()
if result.get("state") != state or "code" not in result:
    raise SystemExit(f"login failed: {result.get('error', 'state mismatch')}")
r = requests.post(c["token_uri"], data={"client_id": c["client_id"], "client_secret": c["client_secret"], "code": result["code"],
                                         "code_verifier": verifier, "grant_type": "authorization_code", "redirect_uri": redirect})
r.raise_for_status()
fd = os.open(TOKEN, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as f:
    json.dump({"refresh_token": r.json()["refresh_token"]}, f)
print("saved", TOKEN, "| scope:", r.json().get("scope"))
