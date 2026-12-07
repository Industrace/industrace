# Industrace MCP (stdio proxy)

Thin stdio client that forwards MCP JSON-RPC to an Industrace instance (`POST /mcp`). Tool logic lives in the backend; this process only needs URL + API key.

Uses the Python **standard library** (no `pip install`). Full product notes: [docs/MCP.md](../docs/MCP.md).

```bash
export INDUSTRACE_URL=https://localhost/api
export INDUSTRACE_API_KEY=ind_…
export INDUSTRACE_TLS_VERIFY=false
python3 mcp/industrace_mcp.py
```

| Env | Meaning |
|-----|---------|
| `INDUSTRACE_URL` | API root (`http://localhost:8000` or `https://host/api`) |
| `INDUSTRACE_API_KEY` | Tenant External API key (`ind_…`) |
| `INDUSTRACE_TLS_VERIFY` | Set `false` for local self-signed TLS |

Create the key in Industrace (Setup → API Keys, scope `read`). MCP is unmounted when `EXTERNAL_API_ENABLED=false`.

Cursor on a local `make prod` instance **must** use this proxy: HTTP `"url"` mode fails with `fetch failed` because Node rejects the self-signed certificate.
