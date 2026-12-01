"""Client config shared by the tools: client.json (no secrets), secrets/ and .mcp.json.

    from config import CLIENT, ROOT, enabled, markets, secret, fx
"""
import json, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SECRETS = os.path.join(ROOT, "secrets")
_path = os.environ.get("CLIENT_CONFIG") or os.path.join(ROOT, "client.json")
if not os.path.exists(_path):
    _path = os.path.join(ROOT, "client.example.json")
CLIENT = json.load(open(_path))
SLUG = CLIENT.get("client", {}).get("slug", "client")
NAME = CLIENT.get("client", {}).get("name", SLUG)


def enabled(connector):
    """True for a boolean connector switched on; for role connectors (tasks, chat …) the chosen product or None."""
    v = CLIENT.get("connectors", {}).get(connector)
    if isinstance(v, str):
        return None if v in ("", "none") else v
    return bool(v)


def markets():
    return CLIENT.get("markets", [])


def secret(name, default=None):
    p = os.path.join(SECRETS, name)
    return open(p).read().strip() if os.path.exists(p) else default


def fx(amount, currency):
    """Convert to the report currency with client.json → fx.rates; returns (value, note or '')."""
    f = CLIENT.get("fx", {})
    base = f.get("report_currency", "")
    if not currency or currency == base:
        return amount, ""
    rate = f.get("rates", {}).get(currency)
    if not rate:
        raise KeyError(f"no fx rate for {currency} in client.json")
    return amount * rate, f"{currency} converted at {rate} {base}/{currency} for the comparison only"


def mcp_servers():
    p = os.path.join(ROOT, ".mcp.json")
    return json.load(open(p)).get("mcpServers", {}) if os.path.exists(p) else {}
