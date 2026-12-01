# Microsoft logins

## Microsoft Advertising (template server, tested login)

1. Developer token: Microsoft Advertising → Tools → Developer settings (on the manager account).
2. App registration in the operator's Entra tenant: accounts in any directory + personal accounts, public client,
   redirect URI `http://localhost`. Put `developer_token = "…"` and `client_id = "…"` in `secrets/msads_token`.
3. `.venv/bin/python mcp/msads_mcp/login.py listen` – prints the URL (send as text), catches the redirect on
   localhost:8765, writes `secrets/msads_refresh.json`.
4. Account ids into `client.json → markets[].microsoft_ads`.

## Microsoft 365 – Outlook, Teams, SharePoint/OneDrive (template)

One app registration + one device-code login for all three modes: `secrets/ms_graph_app` (client_id, tenant),
`.venv/bin/python mcp/msgraph_mcp/login.py mail teams files`. The server refuses users outside
`client.email_domain`.
