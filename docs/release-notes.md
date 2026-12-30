# Release Notes

## License and Author (all versions)

- **License**: GNU Affero General Public License v3.0 (AGPL-3.0)
- **Author**: Maurizio Bertaboni
- **Website**: https://besafe.it/industrace
- **Contact**: industrace@besafe.it

---

## Version 2.3.6

**Release Date**: December 30, 2026

### Overview

Industrace v2.3.6 is a security patch. It keeps tenant data, the shared vulnerability catalog, and role assignment inside the caller's authorization boundary, and it tightens authentication, outbound requests, and a few related hardening items.

These issues were handled through coordinated disclosure. Thanks to **zWorldDz** for the original reports. Security advisories:

- [GHSA-vrmq-67fx-785f](https://github.com/Industrace/industrace/security/advisories/GHSA-vrmq-67fx-785f): Cross-tenant asset update via missing tenant checks on PUT/PATCH asset endpoints
- [GHSA-955q-p2xc-p8q6](https://github.com/Industrace/industrace/security/advisories/GHSA-955q-p2xc-p8q6): PCAP import can update assets in another tenant via global MAC or IP lookup
- [GHSA-fwqw-4274-mfj4](https://github.com/Industrace/industrace/security/advisories/GHSA-fwqw-4274-mfj4): Evidence records can reference other-tenant objects and leak related names
- [GHSA-f9jj-5gxg-m2wh](https://github.com/Industrace/industrace/security/advisories/GHSA-f9jj-5gxg-m2wh): Tenant editor can create global vulnerabilities that auto-match assets across tenants
- [GHSA-4pj7-p9wp-995r](https://github.com/Industrace/industrace/security/advisories/GHSA-4pj7-p9wp-995r): Tenant users can overwrite shared CVE records and modify platform vulnerability feeds
- [GHSA-39fp-86h6-4879](https://github.com/Industrace/industrace/security/advisories/GHSA-39fp-86h6-4879): Unchecked role_id on user create/update allows privilege escalation to tenant admin
- [GHSA-2w3j-mjcg-7598](https://github.com/Industrace/industrace/security/advisories/GHSA-2w3j-mjcg-7598): Generic OIDC login accepts a JWT without verifying its signature
- [GHSA-6jm6-8c9f-9746](https://github.com/Industrace/industrace/security/advisories/GHSA-6jm6-8c9f-9746): SSO login issues a session without enforcing the tenant MFA policy
- [GHSA-9xqv-mc5w-8928](https://github.com/Industrace/industrace/security/advisories/GHSA-9xqv-mc5w-8928): SSO configuration URLs are fetched by the server without SSRF protections

### Security
- Tenant isolation on asset, evidence, packet-capture, print, and related inventory operations, including tenant checks on foreign keys
- Tenant-scoped vulnerability contributions; tenant users cannot overwrite shared global CVE records or platform-level feeds
- Role assignment cannot grant privileges above the caller's own role
- SSO, MFA, and session handling tightened; MFA handoff uses HttpOnly cookies
- Outbound feed, SSO, and connectivity-test URLs validated before the server contacts them
- SMTP secrets encrypted at rest; hardened XML parsing for vulnerability feeds; minimal public health payload; probe authentication via `X-API-Key`

### Upgrade notes (2.3.5 → 2.3.6)

1. Pull latest `main` and rebuild containers: `docker compose -f docker-compose.prod.yml build && docker compose -f docker-compose.prod.yml up -d`
2. No new Alembic migration is required for this release. Existing SMTP secrets stored in plaintext remain readable and are encrypted on the next write.
3. Outside local development, set `SECRET_KEY` to a non-default value. Production already required this; other non-local environments now refuse empty or default values as well.
4. Network Probe clients must send the API key in the `X-API-Key` header. Query-string keys are no longer accepted.
5. Rebuild the backend image so the new `defusedxml` dependency is installed.
6. No probe image rebuild is required unless you also ship probe client updates.

See [CHANGELOG.md](../CHANGELOG.md) for the full list.

---

## Version 2.3.5

**Release Date**: December 14, 2026

### Overview

Industrace v2.3.5 corrects the IEC 62443-3-3 security-requirement catalog. SR 4.2 is Information persistence, SR 4.3 is Use of cryptography, and SR 1.10 is Authenticator feedback.

### Upgrade notes (2.3.4 → 2.3.5)

1. Pull latest `main` and rebuild containers: `docker compose -f docker-compose.prod.yml build && docker compose -f docker-compose.prod.yml up -d`
2. The backend runs `alembic upgrade heads` on startup. That migration moves the existing cryptography row to SR 4.3 and inserts SR 4.2. Do not start a 2.3.4 image after this migration has been applied.
3. If a "User session confidentiality" row already has assessments or compliance records, the migration parks it as `OBSOLETE User session confidentiality` and logs the row id. Those assessments are not relabeled as cryptography or persistence; review them.
4. If the SR 1.10 row still titled "Authentication using biometrics" has assessments or compliance records, the migration leaves it unchanged and logs the row id. Requirement-enhancement text for that row is not rewritten while the title stays on biometrics.

See [CHANGELOG.md](../CHANGELOG.md) for the full list.

---

## Version 2.3.4

**Release Date**: December 7, 2026

### Overview

Industrace v2.3.4 expands integrations for AI/clients (read-only MCP + External API composite routes), adds Setup **API Keys** UI, introduces ICS Advisory Project vulnerability feeds with tenant-scoped contributions, and hardens file uploads against path traversal ([GHSA-qqgh-jc6v-f9mp](https://github.com/Industrace/industrace/security/advisories/GHSA-qqgh-jc6v-f9mp)).

### Key Features

#### MCP and External API
- Read-only JSON-RPC endpoint `POST /mcp` (API key), plus stdio proxy in `mcp/` — see [MCP.md](MCP.md)
- External API composite routes: inventory search, tenant overview, asset context/vulnerabilities/impact, zone compliance, discovered devices
- Setup → **API Keys** UI to create/activate/deactivate/delete tenant keys (plaintext secret shown once)

#### Vulnerability intelligence
- New feed type `ics-advisory` (ICS Advisory Project CSV) with sync/import and UI support
- Local contributions tagged with `contributed_by_tenant_id` and filtered by tenant catalog visibility
- Feed `api_key` is write-only; read responses expose `has_api_key`

#### Security
- Path-traversal fix on asset photo upload; same safe-path strategy for documents and floorplans
- Outbound vulnerability/ICS Advisory feed fetches validate URLs before download
- Credit: Sean Hung ([`@seanhung07`](https://github.com/seanhung07))

### Upgrade notes (2.3.3 → 2.3.4)

1. Pull latest `main` and rebuild containers: `docker compose -f docker-compose.prod.yml build && docker compose -f docker-compose.prod.yml up -d`
2. Run migrations: `docker compose -f docker-compose.prod.yml exec backend alembic upgrade heads` — adds `vulnerabilities.contributed_by_tenant_id`
3. If you use AI clients, create a tenant API key from Setup → API Keys and configure MCP per [MCP.md](MCP.md)
4. No probe image changes required for this release

See [CHANGELOG.md](../CHANGELOG.md) for the full list.

---

## Version 2.3.3

**Release Date**: September 4, 2026

### Overview

Industrace v2.3.3 is a hardening patch on top of the Print System work in 2.3.2: tenant binding on asset type/status create, English as the UI default language, and `libpcap-dev` in the probe image.

There is **no published `v2.3.2` tag**. Operators on **2.3.1** should treat this release as 2.3.1 → 2.3.3 and apply the 2.3.2 print migration as well.

### Key Features

#### Tenant isolation
- Asset type and status **create** ignore a client-supplied `tenant_id` and bind the record to the authenticated tenant (field removed from the OpenAPI create schema)
- `GET`/`PUT`/`DELETE` `/asset-types/{id}` hide types that belong to another tenant (`404`); global types (`tenant_id` null) stay visible

#### UI language
- Default locale is **English** when there is no saved `user-lang` and the browser is neither `it` nor `en`
- Saved preference and Italian/English browser language still win
- `setLanguage()` keeps `localStorage` and `document.documentElement.lang` in sync

#### Network Probes
- `Dockerfile.probe` installs **`libpcap-dev`** so Scapy can capture packets — see [probe/README.md](../probe/README.md)
- Native installs should include the same package ([SYSTEMD_NATIVE_SETUP.md](../probe/SYSTEMD_NATIVE_SETUP.md))

### Upgrade notes (2.3.1 → 2.3.3)

1. Pull latest `main` and rebuild **server and probe** images: `docker compose -f docker-compose.prod.yml build && docker compose -f docker-compose.prod.yml up -d`
2. Run migrations (required if you have not applied 2.3.2): `docker compose -f docker-compose.prod.yml exec backend alembic upgrade heads` — print template unique constraint `(tenant_id, key)`
3. Rebuild standalone probe images so they pick up `libpcap-dev`
4. Confirm default print templates still initialize per tenant from Setup → Print Templates
5. No additional migrations landed in 2.3.3 itself

See [CHANGELOG.md](../CHANGELOG.md) for the full list.

---

## Version 2.3.2

**Release Date**: August 26, 2026

### Overview

Industrace v2.3.2 hardens the Print System: PDFs are generated server-side with ReportLab only, template keys are unique per tenant, and kit downloads are tenant-scoped. This version was merged to `main` but **not tagged**; it ships together with [v2.3.3](#version-233).

### Key Features

#### Print System
- ReportLab-only path; legacy Vue print layouts (`AssetCardPrint`, `PrintLayout`, template dialog) removed
- Template unique constraint `(tenant_id, key)` so each tenant can seed the same default keys
- Printed Kit API accepts snake_case and camelCase option fields; unused `include_photos` / `include_documents` dropped
- Asset and kit PDFs stored under `uploads/prints/{tenant_id}/` with path-traversal / cross-tenant guards
- Print history is tenant-filtered in SQL before pagination; global templates are immutable for tenants
- Protocols row no longer crashes ReportLab; special characters in names escaped; soft-deleted assets excluded
- Regression tests (`backend/tests/test_print_system.py`) and [PRINT.md](PRINT.md)

### Upgrade notes (2.3.1 → 2.3.2)

Prefer upgrading directly to **2.3.3** (see above). If you apply this changeset on its own:

1. Pull latest `main` and rebuild containers: `docker compose -f docker-compose.prod.yml build && docker compose -f docker-compose.prod.yml up -d`
2. Run migration: `docker compose -f docker-compose.prod.yml exec backend alembic upgrade heads` (print template unique constraint)
3. Existing print templates: confirm default keys still initialize per tenant from Setup → Print Templates

---

## Version 2.3.1

**Release Date**: July 29, 2026

### Overview

Industrace v2.3.1 focuses on operational hardening and probe data hygiene: bulk cleanup for discovered devices and a least-privilege deployment path for Network Probes.

### Key Features

#### Discovered Devices
- Bulk cleanup endpoint: `DELETE /discovered-devices` (optional `probe_id` filter)
- UI action to clear discovered devices per selected probe or across the tenant

#### Network Probe Operations
- Native deployment guide: [probe/SYSTEMD_NATIVE_SETUP.md](../probe/SYSTEMD_NATIVE_SETUP.md)
- Example unit file: [probe/industrace-network-probe.service.example](../probe/industrace-network-probe.service.example)
- Docker examples updated to use `cap_add` (`NET_RAW`, `NET_ADMIN`) with `--privileged` as troubleshooting fallback only

### Upgrade notes (2.3.0 -> 2.3.1)

1. Pull latest `main` and rebuild containers: `docker compose -f docker-compose.prod.yml build && docker compose -f docker-compose.prod.yml up -d`
2. No new migrations required for this release
3. Probe operators: review [probe/NETWORK_PROBE.md](../probe/NETWORK_PROBE.md), [probe/RUNBOOK.md](../probe/RUNBOOK.md), and [probe/SYSTEMD_NATIVE_SETUP.md](../probe/SYSTEMD_NATIVE_SETUP.md)

---

## Version 2.3.0

**Release Date**: July 22, 2026

### Overview

Industrace v2.3.0 delivers **MFA/TOTP** for local password users — a key requirement for controlled pilots with strict authentication policies. Also includes a Network Probe deletion fix.

### Key Features

#### MFA / TOTP
- TOTP second step at login (`/login` → `/login/mfa`) with Google Authenticator–compatible apps
- Self-service enrollment from **Profile** with QR code and one-time backup codes
- Tenant MFA policy on **SSO Config**: `optional`, `required_admins`, `required_all` with grace period
- Admin MFA reset from user detail; email notification when SMTP is configured
- SSO users may rely on IdP MFA (e.g. Azure AD Conditional Access)

#### Network Probes
- Fix: delete probes that have discovered devices (proper cascade cleanup)

### Upgrade notes (2.2.0 → 2.3.0)

1. Pull latest `main` and rebuild containers: `docker compose -f docker-compose.prod.yml build && docker compose -f docker-compose.prod.yml up -d`
2. Run migration: `docker compose -f docker-compose.prod.yml exec backend alembic upgrade heads`
3. MFA is **opt-in** by default — no impact until users enable it or admin sets tenant policy
4. Ensure `ENCRYPTION_KEY` is set in production (required for TOTP secret encryption)

See [CHANGELOG.md](../CHANGELOG.md) and [ADMINISTRATION.md](ADMINISTRATION.md) for MFA administration.

---

## Version 2.2.0

**Release Date**: July 15, 2026

### Overview

Industrace v2.2.0 focuses on **pilot stability**: completing v2 UI/backend gaps, operational observability, and Network Probes hardening. Recommended upgrade from v2.1.1 for teams running controlled pilots.

### Key Features

#### Bulk import (CSV)
- Import users, sites, and locations from CSV templates in the UI
- Complements existing export flows

#### Operations & observability
- Deep health check: database + Redis connectivity on `/health`
- Docker Compose healthchecks for backend and PostgreSQL
- CI coverage gate on critical backend modules

#### Network Probes (pilot-stable)
- `GET /network-probes/{id}/statistics` — aggregated telemetry (protocols, traffic, performance, error rate)
- `GET /discovered-devices/{id}/matches` — dedicated asset match lookup
- Operational runbook: [probe/RUNBOOK.md](../probe/RUNBOOK.md)

#### IEC 62443 & assets
- Zone compliance tab filters SR-relevant assets and shows technical characteristics
- Asset detail: real relation and critical vulnerability badge counts

### Upgrade notes (2.1.1 → 2.2.0)

1. Pull latest `main` and rebuild containers: `docker compose up -d --build`
2. No new migrations required for this release
3. Probe operators: review [probe/RUNBOOK.md](../probe/RUNBOOK.md) for day-2 procedures

See [CHANGELOG.md](../CHANGELOG.md) for full details.

---

## Version 2.1.0

**Release Date**: June 17, 2026

### Overview

Industrace v2.1.0 adds **Network Probes** (distributed network discovery), **external syslog forwarding**, **IEC 62443 RE-level assessments** with audit export, and **optional IEC 62443 per tenant** (Setup). It fixes IEC 62443 legacy API usage in the UI, aligns the compliance dashboard with the SL-A engine, and hardens SSO (no JWT in URL query string).

### Key Features

#### Network Probes
- Create and manage probes from the UI; API key shown once at creation
- Probe client (`probe/`) for passive sniffing, heartbeat, and device discovery — docs: [probe/NETWORK_PROBE.md](../probe/NETWORK_PROBE.md)
- Discovered devices page with asset matching and onboard
- RBAC permission `network_probes`; rate limiting and telemetry retention

#### Syslog
- Per-tenant syslog configuration in Setup (`external_log` permission)
- Automatic audit log forwarding (non-blocking)

#### IEC 62443
- RE 1–4 normative texts for all 52 SR
- Zone audit export (CSV/JSON)
- Optional module toggle per tenant (Setup → Optional modules)

### Upgrade notes (2.0 → 2.1)

1. Run migrations: `make migrate` or `docker compose exec backend alembic upgrade head`
2. Update roles: `make update-roles` (adds `network_probes`, `external_log`)
3. Optional env vars: `PROBE_HEARTBEAT_STALE_SECONDS`, `PROBE_RETENTION_DAYS` (see `.env.example`)
4. Production: ensure `ENCRYPTION_KEY` is set if using SSO

See [MIGRATION.md](MIGRATION.md) for backup and rollback within the 2.x line.

---

## Version policy (v1 vs v2)

| Line | Status | Guidance |
|------|--------|----------|
| **1.x** (`v1.0.0`) | Frozen | Legacy only; no new features |
| **2.x** | Current | **New installation** recommended when coming from v1 — not a simple in-place upgrade |

Full policy and manual data recovery: **[MIGRATION.md](MIGRATION.md)**.

---

## Version 2.0.0

**Release Date**: February 12, 2026

### Overview

Industrace v2.0.0 is a major release introducing ISA/IEC 62443 compliance, Security Zones, Vulnerability Intelligence, Asset Dependencies and Review, a full Notification system, Single Sign-On (Azure AD), and extended RBAC with a stronger password policy. The Asset Detail page has been redesigned with a new layout and additional tabs.

**From v1.x:** treat v2 as a **new installation** and recover exportable data manually — see [MIGRATION.md](MIGRATION.md), not in-place Alembic-only upgrade as the primary path.

### Key Features

#### ISA/IEC 62443 and Security Zones
- **Security Zones**: Full CRUD for zones, asset–zone membership, conduits between zones; zone risk calculation and risk propagation
- **Compliance engine**: SL-A, SL-C, security requirements and capabilities, SR assessments with evidence
- **Evidence system**: Compliance evidence model and API for conformity documentation
- **UI**: SecurityZones, SecurityZoneDetail, Conduits pages; Asset Detail IEC 62443 tab; Compliance page

#### Vulnerability Intelligence
- **Vulnerability and CVE management**: CRUD, feeds, automatic matching to assets
- **Integration**: Vulnerability impact on risk scoring; Asset Detail Vulnerabilities tab
- **Pages**: Vulnerabilities, VulnerabilityDetail, VulnerabilityFeeds

#### Asset Dependencies and Review
- **Asset dependencies**: Model and CRUD; dependency graph and risk propagation visualization
- **Asset Review**: Maintenance/review scheduling; AssetReviews page and Asset Detail Review tab

#### Notifications
- **Notification system**: Templates, queue, logs, user preferences
- **Email**: Notification service and email queue processor; SMTP configuration per tenant
- **UI**: Notifications page (Templates, Queue, Logs, Preferences, Test tabs)

#### Single Sign-On (SSO) / Enterprise Auth
- **Azure AD SSO**: Tenant SSO configuration, encrypted client secrets, Login integration
- **Pages**: SSOConfig, SSOSuccess, SSOError
- **Documentation**: [ADMINISTRATION.md](ADMINISTRATION.md#sso-with-azure-ad)

#### Security and Permissions
- **Extended RBAC**: New permissions for vulnerabilities, asset_reviews, asset_dependencies, compliance, security_zones, evidence, notifications, sso, api_keys
- **Password policy**: Stronger requirements (12+ characters, upper, lower, digit, special character); see [ADMINISTRATION.md](ADMINISTRATION.md#password-policy)
- **Hardening**: Security logging, account lockout, SSO secret encryption

#### UI and Asset Detail
- **New Asset Detail layout**: Header, Sidebar, tabs for Management, Overview, Relations, Security, Risk, Connections, Dependencies, Vulnerabilities, IEC 62443, Review
- **Dashboard**: New card and section components; recent changes list
- **Print**: Improved asset card print and multilingual printed kit

### Migration from v1.x

- **Recommended**: Fresh v2 install + manual import of exportable v1 data — [MIGRATION.md](MIGRATION.md)
- **Password policy**: Existing users keep current password until next change; new passwords must meet the new policy
- **Roles**: Run `make update-roles` on v2; verify role assignments

Technical in-place v1→v2 migration (high risk) is documented only as a legacy note inside [MIGRATION.md](MIGRATION.md); prefer parallel/greenfield install.

### Breaking Changes and Removed Items

- Default passwords and password rules have changed; see [ADMINISTRATION.md](ADMINISTRATION.md#password-policy)
- Removed: `SECURITY_REVIEW.md`, some frontend design docs, legacy backend tests, `scripts/deploy.sh`, `AssetsAdvancedFilters.vue` (merged into `AssetsFilters.vue`)

### Documentation (2.0.0)

Consolidated user guides (2026): [README.md](README.md) — [INSTALLATION.md](INSTALLATION.md), [MIGRATION.md](MIGRATION.md), [ADMINISTRATION.md](ADMINISTRATION.md), [API.md](API.md), [IEC62443.md](IEC62443.md).

### Support and Documentation

- **Email**: industrace@besafe.it
- **Website**: https://besafe.it/industrace
- GitHub issues for bug reports
- See `docs/README.md` for documentation index

---

## Version 1.0.0 - Initial Release

**Release Date**: August 20, 2025

### Overview

Industrace v1.0.0 represents the first stable release of the Configuration Management Database for Industrial Control Systems. This release provides a comprehensive solution for managing industrial assets, network analysis, and risk assessment.

### Key Features

#### Multi-Deployment Support
- **Development**: Vite dev server with hot-reload
- **Production**: Traefik + Let's Encrypt for automatic SSL
- **Custom Certificates**: Nginx + custom SSL certificates
- **Automatic Configuration**: CORS, cookies, and security settings

#### Multi-Tenant Architecture
- Complete tenant isolation with secure data separation
- Tenant-specific user and role management
- Customizable SMTP configurations per tenant
- Multi-organization support

#### Asset Management
- Comprehensive industrial asset catalog
- Asset classification by type, status, and criticality
- Location management with floor plan support
- Photo and document attachments
- Customizable asset fields

#### Network Analysis
- Asset connection mapping and visualization
- Network communication analysis (PCAP support)
- Automatic protocol identification
- Network topology visualization
- Communication graph generation

#### Risk Assessment
- Automated risk scoring algorithms
- Risk level classification (Low, Medium, High, Critical)
- Risk factor analysis and reporting
- Risk trend monitoring
- Asset criticality assessment

#### Dashboard and Reporting
- Operational dashboard with key metrics
- Customizable print templates
- QR code generation for assets
- Data export in multiple formats
- Real-time statistics

#### User Management and Security
- Role-Based Access Control (RBAC)
- Granular permissions for different sections
- Comprehensive audit logging
- Contact and supplier management
- Secure authentication with JWT

#### Search and Filtering
- Global search across all assets
- Advanced filtering by criticality, risk, and site
- Bulk import/export operations
- Soft delete with trash management

### Security Features

#### Authentication and Authorization
- JWT with standard claims (issuer, audience, type)
- Bcrypt password hashing
- Configurable rate limiting
- Automatic production configuration validation

#### Multi-Tenant Security
- Complete data isolation between tenants
- Automatic tenant_id control
- API Keys for external integrations
- Comprehensive audit logging for all operations

#### Data Protection
- Input validation with Pydantic
- File upload sanitization
- Proper CORS configuration
- Secure cookie handling in production

### Technical Architecture

#### Backend (FastAPI + PostgreSQL)
- Complete RESTful API
- Database migrations with Alembic
- Standardized error handling
- Centralized logging
- Optional Redis caching

#### Frontend (Vue 3 + PrimeVue)
- Modern SPA with Vue 3 Composition API
- Consistent UI/UX with PrimeVue
- Complete internationalization (IT/EN)
- State management with Pinia
- Centralized error handling

#### DevOps
- Complete containerization with Docker
- Automated deployment scripts
- Health checks for monitoring
- Automatic database backup

### System Requirements

#### Minimum Requirements
- Docker & Docker Compose
- 4GB RAM
- 20GB disk space
- PostgreSQL 15+

#### Recommended Requirements
- 8GB RAM
- 50GB SSD storage
- Multi-core CPU
- Stable network connection

### Installation

#### Quick Start
```bash
# Clone repository
git clone <repository-url>
cd industrace

# Start application
make prod

# Access application
open https://localhost
```

#### Default Credentials
- **URL**: https://localhost
- **Email**: admin@example.com
- **Password**: Admin@123456!

### API Features

#### REST API
- 137+ endpoints covering all functionality
- OpenAPI 3.0 specification
- Interactive documentation (Swagger UI)
- Comprehensive error handling
- Rate limiting and security

#### External API
- Secure API Key authentication
- Multi-tenant data isolation
- Configurable rate limiting
- Audit logging for all requests
- Statistics and risk assessment endpoints

### Database Schema

#### Core Tables
- **assets**: Main asset information
- **users**: User management
- **tenants**: Multi-tenant support
- **roles**: Role-based access control
- **audit_logs**: Comprehensive audit trail

#### Asset-Related Tables
- **asset_types**: Asset classification
- **asset_statuses**: Asset states
- **asset_connections**: Network connections
- **asset_communications**: Network traffic
- **asset_documents**: File attachments
- **asset_photos**: Image attachments

#### Supporting Tables
- **locations**: Physical locations
- **sites**: Site management
- **areas**: Area classification
- **suppliers**: Supplier information
- **manufacturers**: Manufacturer data
- **contacts**: Contact management

### Migration from Previous Versions

This is the initial release, so no migration is required.

### Known Issues

- None reported in this release

### Breaking Changes

- None in this initial release

### Deprecations

- None in this initial release

### Performance

#### Benchmarks
- **Asset List**: 1000+ assets loaded in <2 seconds
- **Search**: Global search across 10,000+ records in <1 second
- **API Response**: Average response time <200ms
- **Database**: Optimized queries with proper indexing

#### Scalability
- Horizontal scaling support
- Database connection pooling
- Efficient pagination
- Optimized file handling

### Security Considerations

#### Production Deployment
- Change default credentials immediately
- Configure proper SSL/TLS certificates
- Set up firewall rules
- Enable secure cookie settings
- Configure proper backup procedures

#### API Security
- Use API Keys for external integrations
- Implement proper rate limiting
- Monitor API usage
- Regular security audits

### Support and Documentation

#### Documentation
- Complete installation guide
- API documentation with examples
- User manual
- Administration guide
- Troubleshooting guide

#### Support
- **Email**: industrace@besafe.it
- **Website**: https://besafe.it/industrace
- GitHub issues for bug reports
- Documentation for common questions
- Community support channels

### Future Roadmap

#### Planned Features
- Advanced reporting and analytics
- Mobile application
- Integration with monitoring systems
- Advanced network analysis
- Machine learning for risk assessment

#### Technical Improvements
- Performance optimizations
- Additional database support
- Enhanced API features
- Improved user interface
- Extended customization options

### Contributing

We welcome contributions from the community. Please see the contributing guidelines for more information.

### License

This project is licensed under the GNU Affero General Public License v3.0 (AGPL-3.0). This means you are free to use, modify, and distribute the software, but any modifications must also be released under the same license.

### Acknowledgments

Thanks to all contributors and the open-source community for making this release possible.

---

**Industrace** - Configuration Management Database for Industrial Control Systems  
**Author**: Maurizio Bertaboni
**Website**: https://besafe.it/industrace  
**Contact**: industrace@besafe.it 