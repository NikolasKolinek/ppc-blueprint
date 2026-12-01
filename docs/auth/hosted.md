# Hosted (vendor) MCP servers – OAuth inside Claude Code

Meta Ads, Mergado, Linear, Jira/Confluence, Asana, Notion, monday … are remote MCP servers. setup.py writes them
into `.mcp.json` as `{"type": "http", "url": …}`; sign in with `/mcp` in Claude Code.

- **Log in with the client's identity only.** One login often reaches several businesses/workspaces (Meta Business
  Manager, Mergado shops, Linear workspaces). The ids in `client.json` are the allow-list – write them into CLIENT.md
  too, and ignore everything else the server shows.
- Hosted servers are per user, not per folder: the token is stored by Claude Code. Two clients on the same vendor =
  one login that sees both, so the allow-list rule is what keeps them apart.
- Status `vendor` in the registry = we have not used that server yet. At onboarding: check the URL still works
  (vendors move endpoints), list the tools (`/mcp`), and update the registry + skill.
- Mergado also needs a personal access token in `secrets/mergado_token` for REST fallbacks (big queries).
- Never use claude.ai account-wide connectors (Gmail, Drive, Slack …) for client work – one Claude account serves
  several clients; the project-scoped servers are the only ones allowed.
