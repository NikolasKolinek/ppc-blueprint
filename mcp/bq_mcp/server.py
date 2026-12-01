"""BigQuery MCP server for one client – read-only, project-scoped (.mcp.json), uses the ADC login (cloud-platform scope).

Access to a client's BigQuery is usually broader than marketing needs, so this server limits itself:

  * only SELECT / WITH statements; every referenced table must be in BQ_ALLOWED (comma-separated project.dataset list)
  * no columns that look like personal data (e-mail, phone, address, names, IP) – customer data never leaves BigQuery
  * a dry run first; refused above MAX_BYTES; results capped at MAX_ROWS rows
Describe the client's datasets (costs table, orders, report layer) in CLIENT.md; never sum currencies.
"""

import re
import time

import google.auth
import google.auth.transport.requests as tr
import requests
from fastmcp import FastMCP

JOB_PROJECT, QUOTA_PROJECT = os.environ["BQ_JOB_PROJECT"], os.environ["QUOTA_PROJECT"]
ALLOWED = {x.strip() for x in os.environ.get("BQ_ALLOWED", "").split(",") if x.strip()}
PII = re.compile(r"\b(e_?mail\w*|phone\w*|telefon\w*|mobile\w*|address\w*|adres\w*|street\w*|ulice|first_?name|last_?name|"
                 r"jmeno|prijmeni|ip_?address|ip)\b", re.I)
MAX_BYTES, MAX_ROWS = 5 * 10**9, 500
API = "https://bigquery.googleapis.com/bigquery/v2/projects/"

mcp = FastMCP(f"bq-{os.environ.get('CLIENT_SLUG', 'client')}")
_creds = {"c": None}


def _headers() -> dict:
    c = _creds["c"]
    if c is None:
        c, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        _creds["c"] = c
    if not c.valid:
        c.refresh(tr.Request())
    return {"Authorization": "Bearer " + c.token, "x-goog-user-project": QUOTA_PROJECT}


def _get(url: str) -> dict:
    r = requests.get(url, headers=_headers(), timeout=60)
    if r.status_code != 200:
        raise RuntimeError(f"BigQuery {r.status_code}: {r.text[:300]}")
    return r.json()


def _allowed(project: str, dataset: str):
    if f"{project}.{dataset}" not in ALLOWED:
        raise RuntimeError(f"{project}.{dataset} is not in the allowed datasets: {sorted(ALLOWED)}")


def _check_sql(sql: str):
    s = re.sub(r"--[^\n]*|/\*.*?\*/", " ", sql, flags=re.S).strip()
    if not re.match(r"(?i)^(select|with)\b", s) or ";" in s.rstrip(";"):
        raise RuntimeError("only one SELECT / WITH statement is allowed")
    if re.search(r"(?i)\b(insert|update|delete|merge|create|drop|alter|truncate|grant|revoke|export|call|execute)\b", s):
        raise RuntimeError("read-only: data/DDL statements are refused")
    m = PII.search(s)
    if m:
        raise RuntimeError(f"'{m.group(0)}' looks like personal data – not allowed through this server")
    refs = re.findall(r"`([\w-]+)\.([\w-]+)\.([\w*-]+)`", s)
    if not refs:
        raise RuntimeError("reference tables fully qualified in backticks: `project.dataset.table`")
    for p, d, _ in refs:
        _allowed(p, d)
    if re.search(r"(?i)\bfrom\s+[^`\s(]", s) or re.search(r"(?i)\bjoin\s+[^`\s(]", s):
        raise RuntimeError("every FROM / JOIN table must be fully qualified in backticks")


@mcp.tool
def list_tables(project: str, dataset: str) -> list:
    """Tables of an allowed dataset with row counts. Allowed: the datasets in BQ_ALLOWED
    (marketing, performance, performance_2, ga4, kpi, metrics_daily, promo, product, margin, order, unit_economy, …)."""
    _allowed(project, dataset)
    out = []
    for t in _get(f"{API}{project}/datasets/{dataset}/tables?maxResults=500").get("tables", []):
        out.append({"table": t["tableReference"]["tableId"], "type": t.get("type")})
    return out


@mcp.tool
def table_schema(project: str, dataset: str, table: str) -> dict:
    """Columns, row count, size and last change of one table."""
    _allowed(project, dataset)
    t = _get(f"{API}{project}/datasets/{dataset}/tables/{table}")
    return {"columns": [(f["name"], f["type"], f.get("description", "")) for f in t.get("schema", {}).get("fields", [])],
            "rows": t.get("numRows"), "bytes": t.get("numBytes"), "location": t.get("location"),
            "modified": time.strftime("%Y-%m-%d %H:%M", time.localtime(int(t.get("lastModifiedTime", 0)) / 1000)),
            "description": t.get("description", "")}


@mcp.tool
def query(sql: str, location: str = "US") -> dict:
    """Read-only standard SQL. Tables fully qualified in backticks (`project.dataset.table`). Aggregate –
    at most 500 rows come back. Personal-data columns are refused. A dry run checks the size first (max 5 GB).
    location: see CLIENT.md (US or EU); check table_schema."""
    _check_sql(sql)
    body = {"query": sql, "useLegacySql": False, "location": location, "maximumBytesBilled": str(MAX_BYTES)}
    dry = requests.post(f"{API}{JOB_PROJECT}/queries", headers=_headers(), json={**body, "dryRun": True}, timeout=60)
    if dry.status_code != 200:
        raise RuntimeError(f"BigQuery {dry.status_code}: {dry.text[:500]}")
    est = int(dry.json().get("totalBytesProcessed", 0))
    if est > MAX_BYTES:
        raise RuntimeError(f"query would scan {est / 1e9:.1f} GB (limit {MAX_BYTES / 1e9:.0f} GB) – filter by date/partition")
    r = requests.post(f"{API}{JOB_PROJECT}/queries", headers=_headers(), timeout=180,
                      json={**body, "timeoutMs": 120000, "maxResults": MAX_ROWS})
    if r.status_code != 200:
        raise RuntimeError(f"BigQuery {r.status_code}: {r.text[:500]}")
    b = r.json()
    if not b.get("jobComplete"):
        raise RuntimeError("query did not finish within 2 minutes – narrow it")
    cols = [f["name"] for f in b["schema"]["fields"]]
    rows = [[c.get("v") for c in row["f"]] for row in b.get("rows", [])]
    return {"columns": cols, "rows": rows, "total_rows": b.get("totalRows"), "bytes_processed": b.get("totalBytesProcessed"),
            "truncated": int(b.get("totalRows", 0)) > len(rows)}


if __name__ == "__main__":
    mcp.run()
