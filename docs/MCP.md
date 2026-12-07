# Industrace MCP

Optional **read-only** Model Context Protocol server so an AI client (Cursor, Claude Desktop, ChatGPT) can query a tenant CMDB. It is **not** on by default for browser users and it is **not** a control-system channel.

Industrace remains a CMDB / assessment tool. MCP answers do not certify IEC 62443 compliance and do not command PLCs.

## How you turn it on

MCP is an integration channel, same family as the [External API](API.md#external-api-integrations). Three voluntary steps:

1. **Instance** — `EXTERNAL_API_ENABLED=true` (already the default). If you disable the External API, `/mcp` is unmounted too.
2. **Tenant admin** — in the web UI open **Setup → API Keys** (RBAC section `api_keys`) and create a key with scope `read`. Copy the `ind_…` value shown **once** at creation.
3. **AI client** — add Industrace as an MCP server (URL + key, or stdio proxy). Until this step, nothing changes in the web UI.

Plant operators who only use the browser never see a new sidebar item; the Setup tile is visible only with the `api_keys` permission.

## HTTP (recommended)

Base URL is the same as the REST API (`http://localhost:8000` in development, `https://your-host/api` behind Nginx).

```http
POST /mcp
X-API-Key: ind_…
Content-Type: application/json
```

`Authorization: Bearer ind_…` is accepted as an alias of `X-API-Key`.

JSON-RPC methods: `initialize`, `notifications/initialized`, `ping`, `tools/list`, `tools/call`.

```bash
curl -s -H "X-API-Key: ind_…" https://localhost/api/mcp
# lists tool names

curl -s -X POST https://localhost/api/mcp \
  -H "X-API-Key: ind_…" \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```

### Cursor (HTTP)

Works only if Node trusts the TLS certificate (public CA, or a cert in the trust store). **A local `make prod` self-signed cert will not work**: Cursor logs `Transient error connecting to streamableHttp server: fetch failed` (`DEPTH_ZERO_SELF_SIGNED_CERT`). Use stdio below.

```json
{
  "mcpServers": {
    "industrace": {
      "url": "https://your-host/api/mcp",
      "headers": {
        "X-API-Key": "ind_your_key_here"
      }
    }
  }
}
```

### Cursor / Claude Desktop (stdio)

From a clone of this repository (`python3`, no extra packages):

```json
{
  "mcpServers": {
    "industrace": {
      "command": "python3",
      "args": ["/absolute/path/to/industrace/mcp/industrace_mcp.py"],
      "env": {
        "INDUSTRACE_URL": "https://localhost/api",
        "INDUSTRACE_API_KEY": "ind_your_key_here",
        "INDUSTRACE_TLS_VERIFY": "false"
      }
    }
  }
}
```

`INDUSTRACE_URL` must be the API root (no trailing `/mcp`). Development without Nginx: `http://localhost:8000`. The proxy is stdlib-only (no `pip install`). Stdio framing is newline-delimited JSON, not LSP `Content-Length`.

### `fetch failed` in Cursor

That message is a **TLS/network** failure, not a bad API key. Reproduce with Node:

```bash
node -e 'fetch("https://localhost/api/mcp").catch(e => console.error(e.cause))'
```

Self-signed localhost prints `DEPTH_ZERO_SELF_SIGNED_CERT`. Switch the MCP server from `"url"` to the stdio `command` block with `INDUSTRACE_TLS_VERIFY=false`, then reload MCP in Cursor.

## Tools (v1, read-only)

| Tool | Purpose |
|------|---------|
| `search_inventory` | Spotlight search (assets, sites, locations, areas, contacts, manufacturers, suppliers, zones, linked CVEs) |
| `get_asset_context` | One-shot dossier: Purdue, risk, interfaces, zones, top CVEs, review date |
| `list_high_risk` | Assets with `risk_score >= 7` |
| `list_asset_vulnerabilities` | CVE links and status for one asset |
| `get_zone_compliance` | IEC 62443 gap analysis (or `FEATURE_DISABLED`) |
| `list_discovered_devices` | Probe devices not yet imported |
| `get_impact` | What else is affected if this asset fails |
| `tenant_overview` | Counts: assets, high-risk, overdue reviews, unreviewed CVEs, probes |

List endpoints cap at **20** rows. Write/delete/bulk/onboard tools are out of scope.

Equivalent REST (same API key) lives under `/external/v1/` — see [API.md](API.md).

## Example prompts

English:

- “Which high-risk assets are on the main production site?”
- “Give me the dossier for tag `PLC-01`, including unreviewed CVEs.”
- “IEC 62443 gap for the Safety zone — SL-T vs SL-A, not a certification.”
- “What showed up on the probes that is still not in the CMDB?”

Italiano:

- “Quali asset high-risk ho sul sito di produzione principale?”
- “Dossier dell’asset `PLC-01`, CVE ancora unreviewed.”
- “Gap IEC 62443 della zona Safety: SL-T rispetto a SL-A (non è una certificazione).”
- “Dispositivi visti dalle probe e non ancora in anagrafica.”

## Security notes (OT)

- One API key = one tenant. Never pass `tenant_id` from the prompt.
- Use a laptop on the **management** network, not the process network.
- Rotate or expire keys; usage is audited as `api_key_used`.
- Probe API keys are **not** valid for MCP.
- Disable the whole channel with `EXTERNAL_API_ENABLED=false`.
