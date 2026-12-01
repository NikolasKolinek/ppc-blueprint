# Chat connectors

## Slack (production)

User token (`xoxp-…`) of the operator in the client's workspace, saved to `secrets/slack_token`.
Create a Slack app in the client workspace (or ask their admin), add **User Token Scopes**:
`channels:history, channels:read, groups:history, groups:read, im:history, im:read, mpim:history, mpim:read,
search:read, users:read, chat:write, files:read` – install to workspace, copy the User OAuth Token.
`client.json → chat.workspace` = the subdomain (acme for acme.slack.com); the server refuses any other workspace.
Without `im:history`/`files:read` DMs and attachments are unreadable – ask for them up front.

## Microsoft Teams (template)

Uses `mcp/msgraph_mcp` (mode teams). App registration in Entra (public client, device-code flow), client id + tenant in
`secrets/ms_graph_app`, then `.venv/bin/python mcp/msgraph_mcp/login.py teams`. Reading channel messages needs
`ChannelMessage.Read.All`, which requires tenant admin consent – ask the client's IT early.

## Google Chat (manual)

No connector: the operator pastes messages. Add one only if the client lives in Google Chat.
