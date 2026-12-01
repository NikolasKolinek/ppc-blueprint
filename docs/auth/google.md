# Google login (Ads, GA4, Merchant Center, Sheets, Drive, GTM, BigQuery, GSC, Gmail)

## 1. Cloud project (once per operator or per client)

1. Create a Google Cloud project (or use the client's) and put its id into `client.json → google.cloud_project`.
2. Enable APIs: Google Ads API, Analytics Admin + Data API, Merchant API, Sheets, Drive, Tag Manager, BigQuery,
   Search Console, Gmail (only what the client uses).
3. OAuth consent screen (External, in production) + an **OAuth client of type Desktop**. Download it to
   `~/.config/ppc/google-oauth-client.json` (chmod 600). The same file serves every client.
4. Merchant Center only: register the project against the client's MC account (parent MCA, not a sub-account) via
   `accounts.developerRegistration:registerGcp` – without it every call is 401/403.

## 2. Google Ads developer token

- One token per **MCC** (Google Ads → Tools → API Center). Put it into `secrets/google_ads_developer_token`
  (setup.py asks for it). If the client sits under your own MCC, the token you already have works.
- The access level (Explorer / Basic / Standard) belongs to the Cloud project: request Basic early (design document +
  privacy page on the client's domain), Explorer is capped hard.
- `client.json → google.ads_mcc` = the MCC id without dashes (login-customer-id).
- New refresh tokens for the Ads scope need a **passkey** on the Google account – create one in advance.

## 3. ADC login (one login, all Google servers)

Send the URL as text and open it in the browser profile of the client account – never let a tool open a browser.

```shell
gcloud auth application-default login --no-launch-browser \
  --client-id-file=$HOME/.config/ppc/google-oauth-client.json \
  --scopes=https://www.googleapis.com/auth/adwords,\
https://www.googleapis.com/auth/analytics.readonly,https://www.googleapis.com/auth/analytics.edit,\
https://www.googleapis.com/auth/spreadsheets,https://www.googleapis.com/auth/content,\
https://www.googleapis.com/auth/cloud-platform,https://www.googleapis.com/auth/drive.readonly,\
https://www.googleapis.com/auth/tagmanager.readonly,https://www.googleapis.com/auth/tagmanager.edit.containers,\
https://www.googleapis.com/auth/tagmanager.edit.containerversions,https://www.googleapis.com/auth/tagmanager.publish
```

ADC is one file per machine user (`~/.config/gcloud/application_default_credentials.json`). With several clients on one
Mac either use one Google identity that has access to all of them, or set `CLOUDSDK_CONFIG` per client folder. On the
server every client is its own Linux user, so ADC is separate automatically.

## 4. Separate logins (own refresh tokens in secrets/)

- Search Console: `LOGIN_HINT=you@client.com .venv/bin/python mcp/gsc_mcp/login.py` → `secrets/gsc_token.json`
- Gmail (read-only): `LOGIN_HINT=you@client.com .venv/bin/python mcp/gmail_mcp/login.py` → `secrets/gmail_token.json`

They are separate so a mail or GSC login can never change what the Ads login reaches.

## 5. Official MCP binaries

```shell
pipx install git+https://github.com/googleads/google-ads-mcp.git   # google-ads (read)
pipx install analytics-mcp                                        # google-analytics
```
