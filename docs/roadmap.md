# Development Roadmap

## Overview

This roadmap outlines the development path for Industrace, the Configuration Management Database for Industrial Control Systems. The focus is on stability, documentation, and community growth.

**Current version:** v2.3.6 (December 2026) — **pilot recommended**; security patch for tenant isolation, catalog and role-assignment authorization, and authentication/outbound-request hardening; IEC 62443-3-3 catalog numbering from 2.3.5; MCP read-only for AI clients, External API composite routes, ICS Advisory feeds, upload path hardening; MFA/TOTP available for local users; not validated for production OT environments without lab testing.

## Delivered in v2.0 (June 2026)

The following major features were delivered in version 2.0:

- **ISA/IEC 62443 Compliance**: Security zones, conduits, security requirements, capabilities, SR assessments, evidence
- **Vulnerability Intelligence**: CVE management, vulnerability feeds, automatic matching, risk integration
- **Asset Dependencies and Review**: Dependency graph, risk propagation, asset review and maintenance scheduling
- **Notification System**: Templates, queue, logs, user preferences, email integration
- **Single Sign-On (SSO)**: Azure AD / Microsoft Entra ID integration
- **Extended RBAC**: New permission sections for all new modules; see [ADMINISTRATION.md](ADMINISTRATION.md#role-based-access-control-rbac)
- **Password Policy**: Stricter requirements (12+ chars, complexity); see [ADMINISTRATION.md](ADMINISTRATION.md#password-policy)
- **Asset Detail Redesign**: New layout with tabs for Security, Dependencies, Vulnerabilities, IEC 62443, Review

See [Release Notes](release-notes.md) and [CHANGELOG](../CHANGELOG.md) for full details.

## Delivered in v2.1.x and v2.2.0

### v2.1.0 — Network Probes MVP and IEC 62443 RE

- **Network Probes (MVP)**: probe client, discovered devices, asset matching, UI pages, background maintenance
- **Syslog external forwarding**: tenant syslog configuration and audit log forwarding
- **IEC 62443 RE 1–4**: requirement enhancement texts, RE-level assessment, audit export CSV/JSON

### v2.1.1 — Security hardening and pilot readiness

- Router-level RBAC on core API endpoints; setup wizard protected via `SETUP_TOKEN`
- HttpOnly cookie authentication (no `localStorage` tokens)
- [Pilot Deployment Checklist](PILOT_DEPLOYMENT_CHECKLIST.md) and [IEC 62443 scope guide](IEC62443.md)

### v2.2.0 — Pilot stability

- **CSV bulk import**: users, sites, locations (UI + templates)
- **Deep health checks**: `/health` verifies database and Redis (SSO state); Docker healthchecks on backend and PostgreSQL
- **CI coverage gate** on critical backend modules
- **Network Probes — pilot-stable**: statistics and matches API, operational [runbook](../probe/RUNBOOK.md), hardening complete per [NETWORK_PROBE.md](../probe/NETWORK_PROBE.md)
- **Asset detail**: real relation and critical vulnerability badge counts
- **IEC 62443 zone compliance**: SR-relevant asset filtering and technical characteristics in UI

## Delivered in v2.3.x

### v2.3.0 — MFA/TOTP

- TOTP second step for local password users, backup codes, tenant MFA policy, admin reset

### v2.3.1 — Probe operations

- Discovered-device bulk cleanup; systemd native probe setup; Docker `cap_add` instead of `--privileged`

### v2.3.2 — Print System

- ReportLab-only PDF path; template keys unique per tenant; tenant-scoped kit download; [PRINT.md](PRINT.md)

### v2.3.3 — Tenant bind, English default, probe capture

- Asset type/status create bound to the authenticated tenant
- UI default locale English (`setLanguage()` keeps `document.documentElement.lang` in sync)
- Probe image installs `libpcap-dev` — see [probe/README.md](../probe/README.md)

### v2.3.6 — Tenant isolation and authorization hardening

- Tenant-scoped reads and writes for inventory, evidence, packet captures, and related records
- Shared vulnerability catalog and platform feeds protected from tenant overwrite
- Role assignment cannot exceed the caller's privileges
- SSO/MFA/session, outbound URL, SMTP-secret, and probe-auth hardening
- Coordinated disclosure; credit zWorldDz. Published advisories: [GHSA-vrmq-67fx-785f](https://github.com/Industrace/industrace/security/advisories/GHSA-vrmq-67fx-785f), [GHSA-955q-p2xc-p8q6](https://github.com/Industrace/industrace/security/advisories/GHSA-955q-p2xc-p8q6), [GHSA-fwqw-4274-mfj4](https://github.com/Industrace/industrace/security/advisories/GHSA-fwqw-4274-mfj4), [GHSA-f9jj-5gxg-m2wh](https://github.com/Industrace/industrace/security/advisories/GHSA-f9jj-5gxg-m2wh), [GHSA-4pj7-p9wp-995r](https://github.com/Industrace/industrace/security/advisories/GHSA-4pj7-p9wp-995r), [GHSA-39fp-86h6-4879](https://github.com/Industrace/industrace/security/advisories/GHSA-39fp-86h6-4879), [GHSA-2w3j-mjcg-7598](https://github.com/Industrace/industrace/security/advisories/GHSA-2w3j-mjcg-7598), [GHSA-6jm6-8c9f-9746](https://github.com/Industrace/industrace/security/advisories/GHSA-6jm6-8c9f-9746), [GHSA-9xqv-mc5w-8928](https://github.com/Industrace/industrace/security/advisories/GHSA-9xqv-mc5w-8928)

### v2.3.5 — IEC 62443-3-3 catalog numbering

- SR 4.2 Information persistence, SR 4.3 Use of cryptography, SR 1.10 Authenticator feedback
- Existing databases migrate the cryptography row onto SR 4.3 without attaching old assessments to a different requirement

### v2.3.4 — MCP, External API composites, ICS Advisory, upload hardening

- Read-only MCP (`POST /mcp`) and Setup **API Keys** UI — see [MCP.md](MCP.md)
- External API composite routes (search, overview, asset context/impact, zone compliance)
- ICS Advisory Project vulnerability feed with tenant-scoped contributions
- Path-traversal fix on asset photo/document/floorplan uploads ([GHSA-qqgh-jc6v-f9mp](https://github.com/Industrace/industrace/security/advisories/GHSA-qqgh-jc6v-f9mp))

## Current Priorities

### Multi-Deployment Support ✅

- **Development**: Vite dev server with hot-reload
- **Production (local)**: Nginx + self-signed TLS (`make prod`)
- **Production (cloud)**: Traefik + Let's Encrypt (`make prod-cloud`, **BETA**)
- **Custom certificates**: Nginx + CA-signed certs (`make custom-certs-*`)
- **Automatic configuration**: CORS, cookies, and security settings

### Documentation and Support — partial (~70%)

**Done:**

- Installation, configuration, administration, API, migration, troubleshooting guides — see [docs/README.md](README.md)
- Probe documentation and operational runbook — [probe/README.md](../probe/README.md), [probe/RUNBOOK.md](../probe/RUNBOOK.md)
- Pilot deployment checklist

**Remaining:**

- Complete end-to-end user manual and FAQ
- Keep roadmap and pilot checklist aligned with each release

### Security Enhancements — delivered (MFA/TOTP)

- Multi-Factor Authentication (MFA) for local password users
- TOTP-based login step (`/login` → `/login/mfa`)
- Backup codes for account recovery
- Tenant MFA policy (`optional` / `required_admins` / `required_all`) with grace period
- Admin MFA reset + security/audit logging

**Admin guide:** [ADMINISTRATION.md](ADMINISTRATION.md#multi-factor-authentication-mfa--totp)

> **Pilot note:** Enable MFA (Industrace TOTP for local users and/or IdP MFA for SSO) when compliance requires it. See [PILOT_DEPLOYMENT_CHECKLIST.md](PILOT_DEPLOYMENT_CHECKLIST.md).

### Mobile Strategy — partial (~40%)

**Done:**

- Responsive web application design
- Touch-optimized user interface and mobile-first navigation

**Remaining (planned v2.3.x):**

- Progressive Web App (PWA): `manifest.json`, service worker
- Offline support and push notifications (future consideration)

### Stability and Performance — in progress (~60%)

**Done in v2.2.0:**

- Deep health checks and Docker healthchecks
- CI coverage gate on critical modules
- Probe and RBAC hardening

**Done in v2.3.2:**

- Print System hardening: ReportLab-only path, kit/download tenant isolation, template key uniqueness per tenant, regression tests — see [PRINT.md](PRINT.md)

**Done in v2.3.3:**

- Asset type/status create ignores client-supplied `tenant_id`
- Probe Docker image includes `libpcap-dev` for Scapy capture

**Done in v2.3.4:**

- MCP read-only endpoint and API Keys UI
- External API inventory search / overview / context routes
- ICS Advisory feed + tenant contribution scoping
- Upload path-traversal hardening (photos, documents, floorplans)

**Open:**

- Probe residual backlog (bulk ingest, frontend smoke tests) — see [NETWORK_PROBE.md](../probe/NETWORK_PROBE.md) §8
- Broader test coverage across all API paths
- Incremental performance and bug-fix work based on pilot feedback

## Future Considerations

### Potential Improvements

- Advanced reporting features
- External system integrations
- Customizable workflows
- Native mobile applications (if required; roadmap prefers PWA)

### Technology Evolution

- Architecture improvements
- Database optimizations (e.g. TimescaleDB for probe telemetry)
- API enhancements
- High availability (load balancer + DB replica)
- PWA capabilities (offline support, push notifications)

## Goals

### Technical

- Stability and reliability
- Optimal performance
- Robust security
- Easy maintenance
- Mobile accessibility

### Community

- Complete documentation
- Active support
- Organic growth
- Continuous feedback

## Conclusion

Industrace has delivered the core v2 feature set (CMDB ICS, IEC 62443, CVE intelligence, Network Probes, MFA/TOTP, MCP/External API) and remains in a **pilot stability** phase through v2.3.6. The next wave targets **PWA**, complete user documentation, and incremental hardening — driven by pilot feedback rather than large new feature blocks.

---

**Industrace** - Configuration Management Database for Industrial Control Systems  
**Author**: Maurizio Bertaboni  
**Website**: https://besafe.it/industrace  
**Contact**: industrace@besafe.it

*Last Updated: September 2026*
