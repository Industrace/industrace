# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [2.3.6] - 2026-12-30

### Security
- **Tenant isolation**: reads and writes for assets, evidence, packet captures, print jobs, and related inventory stay inside the authenticated tenant. Foreign keys on create and update must belong to the same tenant
- **Vulnerability catalog**: tenant contributions stay tenant-scoped. Shared global CVE records and platform-level feeds can no longer be changed by a tenant user
- **Role assignment**: creating or updating a user cannot grant a role with privileges above the caller's own. Nested role permissions are hidden from non-admin user listings
- **Authentication**: SSO, MFA, and session handling were tightened. The MFA step is handed off with HttpOnly cookies. Outside local development the API refuses an empty or default `SECRET_KEY`
- **Outbound requests**: vulnerability feeds, SSO metadata, and connectivity tests validate destination URLs before the server contacts them
- **Hardening**: tenant SMTP secrets are stored encrypted (legacy plaintext rows still decrypt); XML vulnerability feeds use a hardened parser; the public health endpoint returns a minimal payload; Network Probes authenticate with the `X-API-Key` header
- **Coordinated disclosure**: these issues were handled privately before this release. Thanks to **zWorldDz** for the original reports. Additional hardening followed a private review. Security advisories:
  - [GHSA-vrmq-67fx-785f](https://github.com/Industrace/industrace/security/advisories/GHSA-vrmq-67fx-785f): Cross-tenant asset update via missing tenant checks on PUT/PATCH asset endpoints
  - [GHSA-955q-p2xc-p8q6](https://github.com/Industrace/industrace/security/advisories/GHSA-955q-p2xc-p8q6): PCAP import can update assets in another tenant via global MAC or IP lookup
  - [GHSA-fwqw-4274-mfj4](https://github.com/Industrace/industrace/security/advisories/GHSA-fwqw-4274-mfj4): Evidence records can reference other-tenant objects and leak related names
  - [GHSA-f9jj-5gxg-m2wh](https://github.com/Industrace/industrace/security/advisories/GHSA-f9jj-5gxg-m2wh): Tenant editor can create global vulnerabilities that auto-match assets across tenants
  - [GHSA-4pj7-p9wp-995r](https://github.com/Industrace/industrace/security/advisories/GHSA-4pj7-p9wp-995r): Tenant users can overwrite shared CVE records and modify platform vulnerability feeds
  - [GHSA-39fp-86h6-4879](https://github.com/Industrace/industrace/security/advisories/GHSA-39fp-86h6-4879): Unchecked role_id on user create/update allows privilege escalation to tenant admin
  - [GHSA-2w3j-mjcg-7598](https://github.com/Industrace/industrace/security/advisories/GHSA-2w3j-mjcg-7598): Generic OIDC login accepts a JWT without verifying its signature
  - [GHSA-6jm6-8c9f-9746](https://github.com/Industrace/industrace/security/advisories/GHSA-6jm6-8c9f-9746): SSO login issues a session without enforcing the tenant MFA policy
  - [GHSA-9xqv-mc5w-8928](https://github.com/Industrace/industrace/security/advisories/GHSA-9xqv-mc5w-8928): SSO configuration URLs are fetched by the server without SSRF protections

### Changed
- **Probe authentication**: the probe API accepts the key only in the `X-API-Key` header
- **Bulk asset update**: the UI no longer sends a non-asset `vlan` field

## [2.3.5] - 2026-12-14

### Fixed
- **IEC 62443-3-3 catalog**: SR 4.2 is Information persistence and SR 4.3 is Use of cryptography. Existing databases keep the cryptography row's identity and move it to SR 4.3; a new SR 4.2 is inserted. A "User session confidentiality" row that already has assessments or compliance records is parked instead of relabeled ([#7](https://github.com/Industrace/industrace/issues/7))
- **SR 1.10**: the catalog entry is Authenticator feedback. Rows that already have assessments or compliance records stay "Authentication using biometrics" until a follow-up migration

## [2.3.4] - 2026-12-07

### Added
- **MCP (read-only)**: JSON-RPC endpoint `POST /mcp` (API key) plus stdio proxy in `mcp/`, for AI clients — [MCP.md](docs/MCP.md)
- **External API**: composite read routes for inventory search, asset context, vulnerabilities, impact, zone compliance, discovered devices, and tenant overview
- **UI**: Setup tile **API Keys** to create, activate, deactivate, and delete tenant keys (secret shown once; includes MCP client snippet)
- **ICS Advisory Project feed**: new vulnerability feed type `ics-advisory` (CSV) with sync/import and UI support
- **Vulnerability catalog scoping**: local ICS Advisory contributions are tagged with `contributed_by_tenant_id` and filtered by tenant visibility

### Changed
- **Global search**: backend search path refactored onto shared inventory search helpers used by the External API
- **Vulnerability feeds**: feed `api_key` is write-only; read responses expose `has_api_key` instead of the secret

### Fixed
- **MCP stdio proxy**: newline-delimited JSON (not LSP `Content-Length`); stdlib HTTP so Cursor can run it without `httpx`
- **MCP Cursor HTTP**: local self-signed `https://localhost` is rejected by Node `fetch` (`fetch failed`); UI snippet and docs now point at stdio + `INDUSTRACE_TLS_VERIFY=false`

### Security
- **Upload hardening** ([GHSA-qqgh-jc6v-f9mp](https://github.com/Industrace/industrace/security/advisories/GHSA-qqgh-jc6v-f9mp)): fixed path traversal in asset photo upload by removing client-controlled filename usage from filesystem paths and enforcing tenant-scoped resolved-path containment
- **File path safety**: applied the same safe-path strategy to asset documents and location floorplans, including defensive checks on read/delete for persisted file paths
- **Feed URL safety**: outbound vulnerability/ICS Advisory feed fetches validate URLs before download
- **Regression tests**: added traversal-focused tests for shared upload path utilities (`backend/tests/test_upload_paths.py`)
- **Credit**: vulnerability responsibly disclosed by Sean Hung ([`@seanhung07`](https://github.com/seanhung07))

## [2.3.3] - 2026-09-04

### Changed
- **UI language**: default locale is English when no saved preference and the browser is neither `it` nor `en`; `setLanguage()` keeps `localStorage` and `document.documentElement.lang` in sync
- **Probe image**: `Dockerfile.probe` installs `libpcap-dev` so Scapy packet capture can link against libpcap
- **API contract**: `AssetTypeCreate` / `AssetStatusCreate` no longer include `tenant_id`; create always uses the session tenant (extra body keys ignored)

### Fixed
- **Asset types / statuses**: create ignores client-supplied `tenant_id` and binds the record to the authenticated tenant
- **Asset types**: get/update/delete return `404` for types that belong to another tenant (global `tenant_id=null` types remain visible)

### Security
- Asset type/status create no longer accepts a body `tenant_id` that could collide with or override the auth tenant

## [2.3.2] - 2026-08-26

### Changed
- **Print System**: ReportLab-only PDF path; removed legacy Vue print layouts (`AssetCardPrint`, `PrintLayout`, template dialog)
- **Print templates**: unique constraint is now `(tenant_id, key)` so each tenant can seed the same default keys
- **Printed Kit API**: accepts snake_case and camelCase option fields; drops unused `include_photos` / `include_documents`

### Fixed
- **Print PDF**: protocols row no longer crashes ReportLab; special characters in names escaped; soft-deleted assets excluded
- **Print history**: tenant isolation applied in SQL before pagination
- **Print templates**: global templates are immutable for tenants; init-defaults works per tenant
- **Printed Kit download**: files stored under `uploads/prints/{tenant_id}/` with path-traversal / cross-tenant guards

### Security
- Tenant-scoped kit download (prevents cross-tenant PDF access by filename)

### Added
- Print regression tests (`backend/tests/test_print_system.py`) and [PRINT.md](docs/PRINT.md)

## [2.3.1] - 2026-07-29

### Added
- **Discovered devices cleanup**: `DELETE /discovered-devices` with optional `probe_id` filter, plus UI action to clear per-probe or tenant-wide lists
- **Probe native deployment docs**: `probe/SYSTEMD_NATIVE_SETUP.md` and `probe/industrace-network-probe.service.example` for non-root systemd execution with scoped capabilities

### Changed
- **Probe docs**: align guidance toward least-privilege capture (`CAP_NET_RAW`/`CAP_NET_ADMIN`) and document systemd-first native operations
- **Probe compose examples**: switch from `privileged: true` to `cap_add` (`NET_RAW`, `NET_ADMIN`) and remove `seccomp:unconfined` in sample stacks

### Fixed
- **prod-cloud / Traefik**: bump to `traefik:v2.11.31` so the Docker provider works with Docker Engine 29+ (fixes blanket `404` when API 1.24 is rejected); route frontend/backend on `websecure` with TLS; HTTP→HTTPS redirect; drop strict `Host(industrace.local)` so lab/NAT access by IP works
- **Makefile**: `status` / `logs` / `build` / `rebuild` detect Traefik (cloud) vs Nginx (prod) stack and load the matching `--env-file`
- **Diagnostics**: `scripts/diagnose-prod-cloud.sh` for Traefik router / 404 checks
- **Troubleshooting**: document `logs/` bind-mount permissions (backend `unhealthy` on `error.log`)

## [2.3.0] - 2026-07-22

### Added
- **MFA/TOTP**: two-factor authentication for local password users (RFC 6238), backup codes, tenant MFA policy (`optional` / `required_admins` / `required_all`), admin reset, Profile enrollment UI, and login verification step

### Fixed
- **Network Probes**: allow deleting probes that have discovered devices (cascade cleanup)

### Security
- TOTP secrets encrypted at rest (Fernet); backup codes stored as bcrypt hashes; MFA lockout and rate limiting on `/login/mfa`

## [2.2.0] - 2026-07-15

### Added
- **CSV import/export**: bulk import for users, sites, and locations (UI dialogs + templates)
- **Deep health checks**: `/health` verifies database and Redis (SSO state); Docker healthchecks on backend and Postgres
- **CI coverage gate**: progressive backend coverage threshold via `.coveragerc` (critical modules)
- **Probe statistics API**: `GET /network-probes/{id}/statistics` with `time_range` (`24h`, `7d`, `30d`)
- **Device matches API**: `GET /discovered-devices/{id}/matches` for asset match candidates
- **Probe runbook**: [probe/RUNBOOK.md](probe/RUNBOOK.md) — daily checks, incident flow, pilot go-live checklist
- **Probe tests**: `test_probe_pilot_stable.py` for statistics and matching

### Changed
- **IEC 62443 zone compliance**: filter SR-relevant assets; show technical characteristics in compliance UI
- **Network Probes docs**: status upgraded to *pilot-stable* in [probe/NETWORK_PROBE.md](probe/NETWORK_PROBE.md)
- **Discovered device matching**: shared `DiscoveredDeviceService` (list + matches endpoint)

### Fixed
- **Asset detail**: real counts for relation badges and critical vulnerability indicators (no placeholder stubs)

## [2.1.1] - 2026-06-29

### Added
- Router-level RBAC enforcement on core API endpoints (`require_section_access`)
- Setup wizard protection via `SETUP_TOKEN` and `X-Setup-Token` header
- Backend API RBAC and setup protection tests with `pytest-cov` in CI
- [Pilot Deployment Checklist](docs/PILOT_DEPLOYMENT_CHECKLIST.md) for controlled production pilots
- [IEC 62443 scope and limits guide](docs/IEC62443.md) — module coverage, boundaries, and certification disclaimer

### Changed
- JWT authentication relies on HttpOnly cookies in the frontend (removed `localStorage` token storage)
- `EXTERNAL_API_DOCS_ENABLED` defaults to `false` in production
- Performance testing router disabled when `ENVIRONMENT=production`
- `EXTERNAL_API_ENABLED` now controls mounting of the external API router
- Updated `SECURITY.md`, `CONTRIBUTING.md`, and `CONFIGURATION.md` for v2.1.x

### Security
- Extended RBAC to assets, sites, users, suppliers, and other core routers
- Tenant endpoints now require authenticated admin-level access
- Production setup endpoints require `SETUP_TOKEN`

## [2.1.0] - 2026-06-17

### Added

#### Network Probes
- **Network probe system**: models, API, service, RBAC permission `network_probes`
- **Discovered devices**: listing with asset matching, onboard as asset, status management
- **Probe client** (`probe/network_probe_client.py`): Scapy sniffing, heartbeat, data transmission, remote config sync
- **Hardening**: API key via `X-API-Key` header, rate limiting, MAC dedup, stale probe detection, telemetry retention
- **UI**: NetworkProbes and DiscoveredDevices pages with i18n (en/it)
- **Background job**: hourly probe maintenance (stale status + retention purge)

#### Syslog external forwarding
- Tenant syslog configuration (`external_log` RBAC), audit log forwarding via BSD syslog

#### IEC 62443 enhancements
- Requirement Enhancement (RE 1–4) texts for all 52 SR; RE-level assessment and audit export CSV/JSON

### Changed
- **IEC 62443 UI**: removed legacy `assessCompliance` API calls; zone assessments use `POST /compliance/zone/{id}/sr/{sr_id}/assessment`
- **Dashboard compliance summary**: aligned with `ISA62443ComplianceEngine` SL-A logic
- **SSO**: login success uses httponly cookie only (no JWT in query string); frontend bootstraps session via `/refresh`
- **`/refresh` endpoint**: returns `access_token` in JSON body for API interceptor bootstrap
- **Production config**: `ENCRYPTION_KEY` required when `ENVIRONMENT=production`

### Fixed
- Probe client stops after persistent 401 (de-authorize)
- Discovered device matching performance (hash map instead of nested loops)
- SQLite test compatibility for JSONB probe/discovered device columns

### Tests
- Re-enabled backend pytest in CI and `make test` (40 tests: IEC 62443, network probe, SSO encryption, log sanitizer)

## [2.0.0] - 2026-02-12

### Added

#### ISA/IEC 62443 and Security Zones
- **Security Zones**
  - Models: `SecurityZone`, `AssetZoneMembership`, `Conduit`, `ConduitAsset`
  - Full CRUD for zones, asset–zone membership, conduits between zones
  - Routers `security_zones.py`, `conduits.py`; pages SecurityZones, SecurityZoneDetail, Conduits
  - Zone risk calculation (`ZoneRiskCalculator`), risk propagation
- **ISA/IEC 62443 Compliance**
  - Models: `SecurityRequirement`, `SecurityCapability`, `SrAssessment`, `SrAssessmentEvidence`, `SecurityRequirementCompliance`, `SrCapability`
  - Compliance engine `ISA62443ComplianceEngine` (SL-A, SL-C, capabilities, requirements)
  - Router `compliance.py`; Asset Detail IEC 62443 tab, Compliance page
  - Init data: security requirements, capabilities, SR–capability mappings
- **Evidence System**
  - Model and CRUD for `Evidence` (compliance evidence)
  - Evidence API and router; docs `EVIDENCE_SYSTEM.md`, `TEST_EVIDENCE_API.md`

#### Vulnerability Intelligence
- **Vulnerability and CVE management**
  - `Vulnerability` model, tables and migrations for vulnerability intelligence
  - CRUD for vulnerabilities, feeds, automatic matching (`VulnerabilityMatcher`, `VulnerabilityAutoMatch`, `VulnerabilityFeed`, `VulnerabilityImpact`)
  - Router `vulnerabilities.py`; pages Vulnerabilities, VulnerabilityDetail, VulnerabilityFeeds
  - Asset Detail Vulnerabilities tab; integration with risk scoring
- Documentation: `VULNERABILITIES_DESIGN.md`, `VULNERABILITIES_STATUS.md`

#### Asset Dependencies and Review
- **Asset dependencies**
  - Model `AssetDependency`; CRUD and router `asset_dependencies.py`
  - Asset Detail Dependencies tab, risk propagation graph (`ConnectionDependencyAnalyzer`, `RiskPropagation`)
- **Asset Review (maintenance/review)**
  - Models and fields for review/next_review; router `asset_reviews.py`, service `AssetReviewService`
  - AssetReviews page, Asset Detail Review tab, `AssetReviewTable` component

#### Notifications
- **Notification system**
  - Models: `NotificationTemplate`, `NotificationQueue`, `NotificationLog`, `NotificationPreference`
  - Router `notifications.py`; services `NotificationService`, `EmailQueueProcessor`
  - Notifications page with tabs: Templates, Queue, Logs, Preferences, Test
  - Migrations and template init (`init_notification_templates`)

#### Single Sign-On (SSO) / Enterprise Auth
- **Azure AD SSO**
  - Model `TenantSsoConfig`; services `SSOAuth`, `AzureAdService`, `SSOEncryption`
  - Router `sso.py`; pages SSOConfig, SSOSuccess, SSOError; Login integration
  - Migration `add_enterprise_auth`; docs `SSO_AZURE_AD_SETUP.md`, `ENTERPRISE_AUTH_DESIGN.md`

#### Security and Permissions
- **Extended RBAC**
  - New permissions: vulnerabilities, asset_reviews, asset_dependencies, compliance, security_zones, evidence, notifications, sso, api_keys
  - Scripts `expand_rbac_permissions.py`, `update_roles_permissions.py`; doc `RBAC_PERMISSIONS.md`
- **Password policy**
  - Stronger requirements (12+ chars, upper, lower, digit, special character)
  - Doc `UPGRADE_PASSWORD_POLICY.md`; upgrade notes in `UPGRADE_NOTES_v1.1.0.md`
- **Security logging and hardening**
  - `SecurityLogging` service; account lockout and additional user fields (migrations)
  - SSO client secret encryption; encryption initialization fix

#### UI and Asset Detail
- **New Asset Detail layout**
  - Page `AssetDetailNew.vue`; Header, Sidebar, tabs: Management, Overview, Relations, Security, Risk, Connections, Dependencies, Vulnerabilities, IEC 62443, Review
  - Components: `AssetDetailSection`, `AssetDetailSidebar`, `AssetAlertBanner`, `RiskPropagationView`
- **Dashboard**
  - Components `DashboardCard`, `SectionHeader`, `RecentChangesList`; Dashboard page extensions
- **Print**
  - Improvements to `AssetCardPrint`, language parameter for printed kit

#### Backend and Infrastructure
- **API and services**
  - Routers: `asset_capabilities.py`, `asset_reviews.py`, `dashboards.py`, `evidence.py`; extended `smtp_config.py`
  - Services: `FileValidation`, extended `RateLimiter`, `RiskCache`, `BackgroundTasks`
- **Database**
  - Multiple Alembic migrations: capability, ISA62443, notifications, vulnerability, evidence, zone membership, conduit, review, lockout, manufacturer soft-delete, etc.
- **Configuration**
  - `custom-certs.env.example`, `docker-compose.custom-certs.yml`; updates to `.env.example`, `docker-compose.yml`, `docker-compose.prod.yml`
  - Makefile: review and improvements for build, backup, deploy, dev, test targets

#### Documentation
- `docs/ISA62443_DESIGN.md`, `docs/ISA_IEC_62443_IMPLEMENTATION_RECAP.md`
- Consolidated docs: `docs/MIGRATION.md`, `docs/ADMINISTRATION.md`, `docs/API.md`, `docs/IEC62443.md`
- `UPGRADE_NOTES_v1.1.0.md` (upgrade and password policy notes)
- `scripts/check-secrets.sh` for secret verification

### Changed
- **Assets**: Extended CRUD and router `assets.py` (filters, fields, zone/capability/dependency/vulnerability relations); form and tabs updated; Italian comments/strings translated to English where applicable
- **Roles and permissions**: `init_roles.py`, `RoleForm.vue`, `RoleDetails.vue`; permissions aligned to new modules
- **Email**: Improved email queue error handling; `EmailService` and SMTP config updates
- **Frontend**: `AssetsFilters.vue` (advanced filters); removal of `AssetsAdvancedFilters.vue`; unit tests `AssetsFilters.test.js`; IT/EN translations updated (assets, dashboard, menu, sso, roles, setup, vulnerabilities, assetDependencies, assetReviews, isa62443, notifications)
- **Configuration**: `config.py`, `main.py` (router mount, middleware, security); `requirements.txt`; `development.env.example`, `production.env.example`
- **Init and demo**: `init_demo_data.py` extended for zones, conduits, capabilities, vulnerabilities, notifications, SSO; `init_manufacturers.py`, `init_asset_statuses.py`, `init_asset_types.py`
- **Print**: `print.py` and `AssetCardPrint.vue` with multilingual support and layout improvements

### Fixed
- Vulnerability matching and PrimeIcons usage
- SSO: client secret management and encryption initialization
- Email queue error handling and role permissions update
- AssetsFilters tests: dropdown value change, filter props, PrimeVue plugin, dependencies
- Italian comments/strings translated to English in `assets.py`

### Removed
- `SECURITY_REVIEW.md`
- `frontend/ASSET_DETAIL_NEW_DESIGN.md`, `frontend/ASSET_DETAIL_NEW_LAYOUT.md`, `frontend/TEST_CHECKLIST_FILTRI.md`
- Backend tests: `test_performance.py`, `test_auth.py`, `test_comprehensive.py` (and partial test_users removal)
- `scripts/deploy.sh`
- `AssetsAdvancedFilters.vue` (logic merged into `AssetsFilters.vue`)

### Migration
- New tables: asset_dependencies, capability/SR/ISA62443-related, notification_*, vulnerability_*, evidence, security_zone, conduit, asset_zone_membership, tenant_sso_config, enterprise auth
- New/updated columns: manufacturer `deleted_at`, user (lockout, notifications), asset (review), conduit/governance, vulnerability status default, account lockout, role on asset_contacts, etc.
- Merge heads and constraint fixes (notification template, vulnerability status, conduit/review)

### Technical
- Backend: New routers and services for compliance, vulnerabilities, zones, conduits, notifications, SSO, evidence, dashboards, asset capabilities/reviews/dependencies
- Frontend: New pages and tabs for Security Zones, Conduits, Compliance, Vulnerabilities, Notifications, SSO; redesigned Asset Detail
- Database: Full set of Alembic migrations for 2.0; see `docs/MIGRATION.md` for moving from v1.x

## [1.1.0] - 2025-12-04

### Added
- **Trash Management for Areas**
  - Soft delete for areas with `deleted_at` column
  - Endpoint `/areas/trash` to view deleted areas
  - Endpoint `PATCH /areas/{id}/restore` to restore areas
  - Endpoint `DELETE /areas/{id}/hard` for permanent deletion
  - Endpoint `DELETE /areas/trash/empty` to empty trash
  - UI aligned with Sites and Locations for trash management

- **Multilingual Printed Kit**
  - PDF generation in Italian/English
  - Automatic support based on user interface language
  - `language` parameter in API request
  - Complete translations for all printed kit sections

- **Restructured Translation System**
  - Translation file consolidation (40 files deleted, 19 new)
  - Complete IT/EN translation alignment
  - New centralized loader (`loader-final.js`)
  - Translation automation scripts (`sync-translations.js`, `translate-keys.js`)
  - New translation files: `auditlog.json`, `globalsearch.json`, `pcap.json`, `areas.json`

- **Improved Global Search**
  - Fixed join with Area for Locations
  - Auto-search when query changes
  - Improved result descriptions with area name
  - Fixed search that wasn't finding results

- **Performance Optimizations**
  - New database indexes to improve query performance
  - Dashboard cache (`dashboard_cache.py`)
  - Performance test scripts

- **Documentation**
  - Complete upgrade guide (`docs/UPGRADE.md`)
  - Performance documentation

### Changed
- **Translation System**
  - Complete translation system restructuring
  - Consolidation of fragmented files into unified files
  - Deleted old files: `assetCommunications.json`, `assetConnections.json`, `assetCustomFields.json`, `assetDetail.json`, `assetForm.json`, `auditLogs.json`, `documents.json`, `errors.json`, `forms.json`, `interfaces.json`, `permissions.json`, `utility.json`
  - New more efficient centralized loader
  - Automatic IT/EN key alignment

- **Asset Timeline**
  - Now shows only changes related to the specific asset
  - `entity_id` filter in backend
  - Improved query performance

- **Global Search**
  - Correct join with Area for Locations
  - Improved result descriptions
  - Auto-search implemented

### Fixed
- Asset timeline showed all changes instead of only those of the specific asset
- Global search didn't find results for Locations (fixed Area join)
- IT/EN translation alignment (missing keys added)
- Fixed global search that wasn't working correctly

### Migration
- Added `deleted_at` column to `areas` table (migration `f5b3589a115e`)
- Added indexes to improve query performance (migration `add_performance_indexes`)

### Technical
- Backend: New endpoints for areas trash management
- Backend: `entity_id` filter for audit logs
- Backend: `language` parameter for printed kit
- Backend: Dashboard cache implemented
- Frontend: Translation system restructuring
- Frontend: Translation automation scripts
- Database: New Alembic migrations

## [1.0.0] - 2025 august

### 🎉 Initial Release

#### Added
- **Complete Asset Management System**
  - Full lifecycle management for industrial assets
  - Asset creation, editing, deletion, and restoration
  - Bulk operations (update, delete, restore)
  - Asset duplication functionality
  - Custom fields support for flexible asset properties
  - Asset search and filtering capabilities

- **Multi-tenant Architecture**
  - Support for multiple organizations
  - Complete data isolation between tenants
  - Tenant-specific configurations
  - Multi-tenant user management

- **Role-based Access Control (RBAC)**
  - Three predefined roles: Admin, Editor, Viewer
  - Granular permissions system
  - Permission-based UI rendering
  - Role assignment and management

- **Network Topology Visualization**
  - Interactive network mapping
  - Asset connection visualization
  - Communication flow analysis
  - Network graph with zoom and pan

- **Risk Assessment Engine**
  - Advanced risk scoring algorithm
  - Composite risk calculation (Vulnerability 35%, Impact 40%, Operational 25%)
  - Risk score breakdown and suggestions
  - Automated risk recalculation
  - Risk overview dashboard

- **Document Management**
  - Asset photo upload and management
  - Document upload and organization
  - File type validation
  - Image preview and thumbnails

- **Audit Trail System**
  - Complete activity logging
  - Change tracking for all entities
  - User action history
  - Exportable audit logs
  - IP address tracking

- **Import/Export System**
  - Excel/CSV import with preview
  - Data validation before import
  - Error reporting and correction
  - Template downloads
  - Bulk data operations

- **Print System**
  - PDF report generation
  - QR code generation for assets
  - Customizable print templates
  - Print history tracking
  - Asset card printing

- **PCAP Analysis**
  - Network traffic file upload
  - Protocol detection and analysis
  - Asset communication mapping
  - Network interface discovery

- **Floor Plan Integration**
  - Floor plan upload and management
  - Asset positioning on floor plans
  - Interactive floor plan navigation
  - Visual asset placement

- **Dashboard and Analytics**
  - Real-time dashboard with metrics
  - Asset statistics and charts
  - Risk overview visualization
  - Recent activity tracking
  - System health monitoring

- **User Interface**
  - Responsive design for all devices
  - Modern Vue.js 3 interface
  - PrimeVue component library
  - Dark/light theme support
  - Internationalization (Italian/English)

- **API and Integration**
  - Complete RESTful API
  - OpenAPI/Swagger documentation
  - JWT authentication
  - API key management
  - External API endpoints

#### Technical Features
- **Backend**: FastAPI with SQLAlchemy ORM
- **Database**: PostgreSQL with Alembic migrations
- **Frontend**: Vue.js 3 with Vite build system
- **Authentication**: JWT with secure cookies
- **Containerization**: Docker and Docker Compose
- **Testing**: Pytest framework with test coverage
- **Security**: Input validation, CORS, rate limiting
- **Performance**: Optimized queries, caching support

#### Security Features
- JWT-based authentication with refresh tokens
- Role-based access control
- Input validation and sanitization
- CORS protection
- Rate limiting
- Secure cookie configuration
- Audit logging for security events

#### Deployment Features
- Docker containerization
- Docker Compose for easy deployment
- Environment-based configuration
- Health check endpoints
- Production-ready configuration
- Backup and restore capabilities

### Fixed
- Asset name clickability in tables
- Dashboard risk threshold alignment
- Table column display issues
- Checkbox visual state updates
- Comprehensive error handling
- Null checks in data table functions

### Documentation
- Complete user manual
- API documentation
- Installation guides
- Development setup instructions
- Security best practices
- Troubleshooting guide

---

## Version History

- **v2.0.0** (February 2026): ISA/IEC 62443 compliance, Security Zones, Vulnerability Intelligence, Asset Dependencies & Review, Notifications, SSO (Azure AD), extended RBAC, password policy, new Asset Detail layout
- **v1.1.0** (December 2025): Areas trash, multilingual print kit, translation restructure, global search and performance improvements
- **v1.0.0** (August 2025): Initial release with complete asset management system
