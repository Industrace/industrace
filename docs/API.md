# API reference

REST API for Industrace 2.x: authenticated application API and optional external integration API.

Industrace provides a REST API built with FastAPI and OpenAPI. **OpenAPI at `/docs` is the source of truth** for request/response schemas; this page is an overview.

## API Overview

### Development Environment
- **Base URL**: `http://localhost:8000`
- **OpenAPI Documentation**: `http://localhost:8000/docs` (on unless `ENVIRONMENT=production`)
- **ReDoc Documentation**: `http://localhost:8000/redoc`
- **OpenAPI JSON**: `http://localhost:8000/openapi.json`

### Production Environment
- **Base URL**: `https://industrace.local/api`
- **OpenAPI / ReDoc**: off by default (`EXTERNAL_API_DOCS_ENABLED=false` in production). Enable explicitly if you need `/api/docs`.
- **OpenAPI JSON**: `https://industrace.local/api/openapi.json` (same flag)

### Custom Certificates Environment
- **Base URL**: `https://yourdomain.com/api`
- **OpenAPI Documentation**: `https://yourdomain.com/api/docs` (when docs are enabled)
- **ReDoc Documentation**: `https://yourdomain.com/api/redoc`
- **OpenAPI JSON**: `https://yourdomain.com/api/openapi.json`

**Version**: 2.3.4 (see [Release Notes](release-notes.md)). Interactive schema: `/docs`.

Module-specific APIs:

| Area | Doc |
|------|-----|
| Print (PDF / kit) | [PRINT.md](PRINT.md) |
| Network Probes | [probe/NETWORK_PROBE.md](../probe/NETWORK_PROBE.md) |
| MFA / TOTP | [ADMINISTRATION.md](ADMINISTRATION.md#multi-factor-authentication-mfa--totp) |
| IEC 62443 | [IEC62443.md](IEC62443.md) |
| MCP (AI clients) | [MCP.md](MCP.md) |

## Authentication

The application API uses JWT in an **HttpOnly cookie** (`access_token_cookie`). Do not send `Authorization: Bearer` from the Vue app.

1. **Login**: `POST /login` with `application/x-www-form-urlencoded` (`email`, `password`)
2. **Cookie**: access JWT is set automatically on success
3. **Session**: later requests send the cookie (`credentials: include`)

If the user has TOTP enabled, `POST /login` does **not** set the cookie. It returns `{ "mfa_required": true, "mfa_token": "...", "expires_in": ... }`. Complete login with:

```http
POST /login/mfa
Content-Type: application/json

{ "mfa_token": "<from /login>", "code": "123456" }
```

`code` is a TOTP value or a one-time backup code. Tenant MFA policy can also return `403` with `MFA_SETUP_REQUIRED` and `mfa_setup_token` — see [ADMINISTRATION.md](ADMINISTRATION.md#multi-factor-authentication-mfa--totp).

SSO users authenticate via the OIDC redirect; they receive the same cookie (no TOTP step unless you also enroll local MFA).

### Login Example
```bash
curl -X POST http://localhost:8000/login \
  -H "Content-Type: application/x-www-form-urlencoded" \
  -d "email=admin@example.com&password=Admin@123456!" \
  -c cookies.txt
```

## Tenant isolation

Create/update payloads must **not** set `tenant_id`. The server binds every row to `current_user.tenant_id` from the session.

- **v2.3.3:** `POST /asset-types` and `POST /asset-statuses` ignore a body `tenant_id` (field removed from the OpenAPI create schema; extra JSON keys are ignored). Responses still include `tenant_id`.
- The same rule already applies to manufacturers, suppliers, API keys, and most other creates.
- `GET`/`PUT`/`DELETE` on `/asset-types/{id}` only see types that belong to the current tenant or global types (`tenant_id` is `null`). Other tenants' types return `404`.

## Core Endpoints

### System Endpoints

#### Health Check
```http
GET /health
```
Returns system health status and version information.

#### Setup Status
```http
GET /setup/status
```
Returns system configuration status and statistics.

### Asset Management

#### List Assets
```http
GET /assets?limit=10&offset=0&search=server
```

#### Get Asset by ID
```http
GET /assets/{asset_id}
```

#### Create Asset
```http
POST /assets
Content-Type: application/json

{
  "name": "Production Server",
  "asset_type_id": "uuid",
  "location_id": "uuid",
  "description": "Main production server"
}
```

#### Update Asset
```http
PUT /assets/{asset_id}
```

#### Delete Asset
```http
DELETE /assets/{asset_id}
```

### User Management

#### List Users
```http
GET /users
```

#### Create User
```http
POST /users
Content-Type: application/json

{
  "name": "Jane Doe",
  "email": "user@example.com",
  "password": "securepassword",
  "role_id": "uuid"
}
```

`tenant_id` is taken from the authenticated admin, not from the body.

#### Get Current User
```http
GET /users/me
```

### Asset types and statuses

Tenant-scoped catalogue used by assets. Create never accepts `tenant_id`.

```http
GET    /asset-types
POST   /asset-types
GET    /asset-types/{asset_type_id}
PUT    /asset-types/{asset_type_id}
DELETE /asset-types/{asset_type_id}

GET    /asset-statuses
POST   /asset-statuses
GET    /asset-statuses/{status_id}
PUT    /asset-statuses/{status_id}
DELETE /asset-statuses/{status_id}
```

```http
POST /asset-types
Content-Type: application/json

{
  "name": "PLC",
  "description": "Programmable logic controller",
  "purdue_level": 1.5
}
```

### Print, probes, MFA

- **Print:** `POST /print/generate`, `GET /print/download/{print_id}`, `POST /print/kit`, `GET /print/kit/download/{filename}`, `POST /print/templates/init-defaults` — [PRINT.md](PRINT.md)
- **Probes:** `/network-probes`, `/discovered-devices` (probe client uses `X-API-Key`) — [NETWORK_PROBE.md](../probe/NETWORK_PROBE.md)
- **MFA (self):** `GET/POST /users/me/mfa/*` — [ADMINISTRATION.md](ADMINISTRATION.md#multi-factor-authentication-mfa--totp)

### Search and Filtering

#### Global Search
```http
GET /search/global?q=server
```

#### Asset Search with Filters
```http
GET /assets?status_id=uuid&site_id=uuid&risk_level=high
```

## Response Format

### Standard Response
```json
{
  "items": [...],
  "total": 100,
  "page": 1,
  "size": 10,
  "pages": 10
}
```

### Error Response
```json
{
  "detail": "INVALID_CREDENTIALS",
  "error_code": "AUTH_001"
}
```

## Error Codes

| Code | Description |
|------|-------------|
| `AUTH_001` | Invalid credentials |
| `AUTH_002` | Expired token |
| `PERM_001` | Insufficient permissions |
| `VAL_001` | Invalid input data |
| `NOT_FOUND` | Resource not found |
| `CONFLICT` | Resource conflict |

## Rate Limiting

The API implements rate limiting to protect against abuse:
- **Default**: 100 requests/hour
- **Strict**: 10 requests/minute for sensitive endpoints

Rate limit headers are included in responses:
```
X-RateLimit-Limit: 100
X-RateLimit-Remaining: 95
X-RateLimit-Reset: 1640995200
```

## Pagination

Most list endpoints support pagination:

```http
GET /assets?page=1&size=20&offset=0
```

Parameters:
- `page`: Page number (1-based)
- `size`: Items per page (max 1000)
- `offset`: Skip items (alternative to page)

## Filtering and Sorting

### Filtering
```http
GET /assets?status=active&site_id=uuid&risk_level=high
```

### Sorting
```http
GET /assets?sort_by=name&sort_order=desc
```

## File Uploads

### Upload Asset Photo
```http
POST /assets/{asset_id}/photos
Content-Type: multipart/form-data

file: [binary data]
```

### Upload Asset Document
```http
POST /assets/{asset_id}/documents
Content-Type: multipart/form-data

file: [binary data]
description: "Technical documentation"
```

## Bulk Operations

### Bulk Update Assets
```http
POST /assets/bulk-update
Content-Type: application/json

{
  "asset_ids": ["uuid1", "uuid2"],
  "updates": {
    "status_id": "new-status-uuid",
    "site_id": "new-site-uuid"
  }
}
```

### Bulk Soft Delete
```http
POST /assets/bulk-soft-delete
Content-Type: application/json

{
  "asset_ids": ["uuid1", "uuid2"]
}
```

## Testing the API

### Using cURL
```bash
# Health check
curl http://localhost:8000/health

# Login and save cookies
curl -X POST http://localhost:8000/login \
  -H "Content-Type: application/x-www-form-urlencoded" \
  -d "email=admin@example.com&password=password123" \
  -c cookies.txt

# Use authenticated session
curl http://localhost:8000/assets -b cookies.txt
```

### Using Python
```python
import requests

# Login
session = requests.Session()
response = session.post('http://localhost:8000/login', data={
    'email': 'admin@example.com',
    'password': 'password123'
})

# Use session for authenticated requests
assets = session.get('http://localhost:8000/assets').json()
```

### Using Swagger UI
1. Open `http://localhost:8000/docs`
2. Click "Authorize" to enter credentials
3. Test endpoints directly from the interface

## SDK and Client Libraries

### Python Client Example
```python
from industrace_client import IndustraceClient

client = IndustraceClient('http://localhost:8000')
client.login('admin@example.com', 'password123')

assets = client.get_assets(limit=10)
```

## Best Practices

1. **Always handle errors**: Check response status codes
2. **Use pagination**: For large datasets, use pagination
3. **Cache when appropriate**: Cache static data like asset types
4. **Rate limiting**: Respect rate limits and implement backoff
5. **Security**: Never expose credentials in client-side code
6. **Validation**: Validate data before sending to API

## Support

For API support:
1. Check the OpenAPI documentation at `/docs`
2. Review error codes and messages
3. Check system logs for detailed error information
4. Verify authentication and permissions 
---

# External API (integrations)

The external API is **optional**. Set `EXTERNAL_API_ENABLED=true` to mount `/external/v1/*`. In production, `/docs` is off unless `EXTERNAL_API_DOCS_ENABLED=true`. See [CONFIGURATION.md](CONFIGURATION.md).

Industrace provides a tenant-scoped HTTP API for third-party integrations, authenticated with API keys (not the user cookie).

## Security Features

### API Key Authentication
- Every request must include an `X-API-Key` header
- API Keys are securely generated and hashed in the database
- Support for automatic key expiration

### Rate Limiting
- Configurable limits per API Key
- Response headers with limit information
- Protection against abuse and DDoS attacks

### Multi-Tenant Isolation
- Each API Key is associated with a specific tenant
- Access only to authorized tenant data
- No possibility of cross-tenant access

### Audit Logging
- All requests are logged
- Tracking of IP, User-Agent, and endpoint
- API Key usage monitoring

### Multi-Deployment Support
- **Production**: https://industrace.local/api
- **Custom Certificates**: https://yourdomain.com/api

## Configuration

### Creating API Keys

In the web UI: **Setup → API Keys** (permission `api_keys`). The plaintext `ind_…` secret is shown only once.

To create a key via API, use the **session cookie** (same as the rest of the app), not a Bearer token:

```bash
POST /api-keys
Content-Type: application/json
Cookie: access_token_cookie=<jwt>

{
  "name": "External System Integration",
  "scopes": ["read"],
  "rate_limit": "100/hour",
  "expires_at": "2024-12-31T23:59:59Z"
}
```

### Response
```json
{
  "id": "api-key-uuid",
  "name": "External System Integration",
  "key": "ind_abc123...", // Plain key (only during creation)
  "scopes": ["read"],
  "rate_limit": "100/hour",
  "expires_at": "2024-12-31T23:59:59Z",
  "created_at": "2024-01-15T10:00:00Z"
}
```

## API Usage

### Authentication

Always include the `X-API-Key` header in requests:

```bash
curl -H "X-API-Key: ind_abc123..." \
     https://industrace.local/api/external/v1/assets
```

### Available Endpoints

#### API Information
```http
GET /external/v1/info
```

#### Verify API Key
```http
GET /external/v1/auth/verify
```

#### List Assets
```http
GET /external/v1/assets?skip=0&limit=100&status_id=uuid&site_id=uuid
```

#### Specific Asset
```http
GET /external/v1/assets/{asset_id}
```

#### Asset Statistics
```http
GET /external/v1/assets/stats/overview
```

#### High-Risk Assets
```http
GET /external/v1/assets/risk/high
```

#### Inventory search
```http
GET /external/v1/search?q=plc&limit=8
```

#### Tenant overview
```http
GET /external/v1/overview
```

#### Asset context (dossier)
```http
GET /external/v1/assets/{asset_id}/context
```

#### Asset vulnerabilities
```http
GET /external/v1/assets/{asset_id}/vulnerabilities?status=unreviewed
```

#### Asset impact
```http
GET /external/v1/assets/{asset_id}/impact?max_depth=4
```

#### Zone compliance (IEC 62443)
```http
GET /external/v1/security-zones/{zone_id}/compliance
```

#### Discovered devices
```http
GET /external/v1/discovered-devices
```

#### Health Check
```http
GET /external/v1/health
```

## MCP (AI clients)

Optional **read-only** JSON-RPC endpoint at `POST /mcp`, mounted only when `EXTERNAL_API_ENABLED=true`. Same `X-API-Key` (or `Authorization: Bearer`) as the External API. It is not a UI module and does not start at login.

See **[MCP.md](MCP.md)** for Cursor / Claude Desktop configuration, tool list, and OT notes.

## API Key Management

### Using Python Script

```bash
# Enter the container
docker-compose exec backend bash

# Generate basic API Key (read-only)
python generate_api_key.py create "Test API" admin@example.com

# Generate API Key with specific scopes
python generate_api_key.py create "Read Only" admin@example.com read 50/hour 30

# Generate API Key with all scopes
python generate_api_key.py create "Full Access" admin@example.com "read,write" 100/hour 365

# List all API Keys for a user
python generate_api_key.py list admin@example.com
```

### API Key Parameters

| Parameter | Description | Default | Examples |
|-----------|-------------|---------|----------|
| `name` | Descriptive name | - | "Test API", "Read Only" |
| `scopes` | Permissions | `["read"]` | `["read"]`, `["read", "write"]` |
| `rate_limit` | Request limit | `"100/hour"` | `"50/hour"`, `"10/minute"` |
| `expires_days` | Duration in days | `365` | `30`, `90`, `365` |

### Available Scopes

| Scope | Description | Endpoints |
|-------|-------------|-----------|
| `read` | Asset read access | `GET /external/v1/assets/*` |
| `write` | Asset write access | `POST/PUT/DELETE /external/v1/assets/*` |
| `stats` | Statistics access | `GET /external/v1/assets/stats/*` |
| `risk` | Risk assessment | `GET /external/v1/assets/risk/*` |

## Usage Examples

### Verify API Key
```bash
curl -X GET "http://localhost:8000/external/v1/auth/verify" \
  -H "X-API-Key: YOUR_API_KEY_HERE"
```

### List Assets
```bash
curl -X GET "http://localhost:8000/external/v1/assets" \
  -H "X-API-Key: YOUR_API_KEY_HERE"
```

### Get Specific Asset
```bash
curl -X GET "http://localhost:8000/external/v1/assets/ASSET_ID" \
  -H "X-API-Key: YOUR_API_KEY_HERE"
```

### Asset Statistics
```bash
curl -X GET "http://localhost:8000/external/v1/assets/stats/overview" \
  -H "X-API-Key: YOUR_API_KEY_HERE"
```

### High-Risk Assets
```bash
curl -X GET "http://localhost:8000/external/v1/assets/risk/high" \
  -H "X-API-Key: YOUR_API_KEY_HERE"
```

## Response Format

### Success Response
```json
{
  "success": true,
  "data": [...],
  "total": 100,
  "page": 1,
  "size": 10
}
```

### Error Response
```json
{
  "success": false,
  "error": "INVALID_API_KEY",
  "error_code": "AUTH_001",
  "message": "Invalid or expired API key"
}
```

## Error Codes

| Code | Description |
|------|-------------|
| `AUTH_001` | Invalid or expired API key |
| `AUTH_002` | Insufficient permissions |
| `RATE_001` | Rate limit exceeded |
| `TENANT_001` | Tenant access denied |
| `VAL_001` | Invalid request parameters |

## Rate Limiting

Rate limits are enforced per API Key:

- **Default**: 100 requests/hour
- **Strict**: 10 requests/minute for sensitive operations
- **Headers**: Include current usage information

```http
X-RateLimit-Limit: 100
X-RateLimit-Remaining: 95
X-RateLimit-Reset: 1640995200
```

## Best Practices

### Security
1. **Secure Storage**: Store API keys securely, never in client-side code
2. **Key Rotation**: Regularly rotate API keys
3. **Minimal Permissions**: Use the minimum required scopes
4. **HTTPS**: Always use HTTPS in production

### Performance
1. **Caching**: Cache static data like asset types
2. **Pagination**: Use pagination for large datasets
3. **Rate Limits**: Respect rate limits and implement backoff
4. **Connection Pooling**: Reuse connections when possible

### Error Handling
1. **Status Codes**: Check HTTP status codes
2. **Error Messages**: Handle error responses appropriately
3. **Retry Logic**: Implement retry logic for transient errors
4. **Logging**: Log errors for debugging

## Monitoring and Logging

### Audit Logs
All external API requests are logged with:
- API Key ID
- IP address
- User-Agent
- Endpoint accessed
- Response status
- Timestamp

### Usage Monitoring
Monitor API usage through:
- Rate limit headers
- Audit log analysis
- Dashboard statistics

## Troubleshooting

### Common Issues

#### Invalid API Key
```json
{
  "error": "INVALID_API_KEY",
  "message": "The provided API key is invalid or expired"
}
```
**Solution**: Verify the API key is correct and not expired

#### Rate Limit Exceeded
```json
{
  "error": "RATE_LIMIT_EXCEEDED",
  "message": "Rate limit exceeded. Try again later."
}
```
**Solution**: Implement exponential backoff and respect rate limits

#### Insufficient Permissions
```json
{
  "error": "INSUFFICIENT_PERMISSIONS",
  "message": "API key does not have required permissions"
}
```
**Solution**: Request additional scopes for the API key

## Support

For external API support:
1. Check the API documentation
2. Verify API key permissions
3. Review rate limiting settings
4. Check audit logs for request details
5. Contact system administrator for access issues 