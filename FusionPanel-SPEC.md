# FusionPanel — Implementation Specification

Status: Requirements agreed in the planning conversation; ready to begin implementation.

## 1. Product and scope

Build an original, self-hosted, publicly distributable VPN management panel for AmneziaWG, TrustTunnel and OpenVPN Community Edition. The first target is a fresh, fully updated Ubuntu 26.04 server. Design the application and its future installer for other operators, not just this particular server. Do not hardcode the development server's IP address, hostname, credentials or network interface names.

Phase 1 is a single managed VPN server, with administrators, customers, reusable service plans, VPN credentials and devices, endpoint/access-point configuration, configuration distribution, usage and expiration enforcement, service monitoring, audit logs, a customer portal, and a comprehensive REST API. No reseller functionality, remote node management, payments or billing in Phase 1. Reseller and remote-node management are Phase 2 requirements and must be accounted for in the data and authorization boundaries from the beginning.

## 2. Technology and deployment

- Django with PostgreSQL; Django REST Framework for the API.
- Custom panel and customer UI using Django templates, Bootstrap 5, HTMX where useful, and Chart.js for meaningful charts. Do not use Django Admin as the main panel.
- Native Linux deployment: Python virtual environment, Gunicorn, Nginx, systemd, nftables, and Let's Encrypt for production HTTPS. No Docker, Redis, Celery, or separate SPA framework unless a concrete need is identified and agreed.
- Use a separate Python VPN management service with narrow privileges. Django must never run as root, invoke arbitrary shell commands, or write privileged configuration files directly. Use a protected local Unix socket and validated, typed requests for the local agent. Protocol adapters should isolate implementation differences. The same agent design should be suitable for a secured remote transport in Phase 2, without implementing that transport now.
- VPN services must keep running if the web application is unavailable. Design quota enforcement and authentication so that their operation does not depend on an HTTP request to the public web app. Define/test authentication failure and agent/database outage behavior; never quietly fail open.
- Use supported dependency versions verified against installed Ubuntu/Python and upstream documentation, pinned reproducibly. Use Git from the beginning. Keep secrets out of Git, logs, shell histories, and plaintext publicly accessible files; provide an environment example without secrets. Preserve operator-defined configuration across future upgrades.
- Public installer is a planned deliverable: prepare an idempotent install/upgrade workflow with safe defaults and documented backups/rollback; do not assume an operator will be the developer. Avoid needless infrastructure and complexity.

### Required deployment workflow

Maintain install.sh in Git from the first installation. For every change,
including bug fixes, edit the source checkout, commit and push to the remote,
then run the installer again and verify the installed application. Keep the
running installation separate from source. Apply the same workflow on the
development server as on an operator’s server.

## 3. User interface and localization

- Completely bilingual English (`en`, LTR) and Persian (`fa`, RTL); use Django internationalization for all labels, messages, validation errors, and customer-facing strings.
- Persian uses Vazirmatn hosted locally. Preserve LTR display for URLs, IPs, ports, encryption keys, code, and technical/numeric inputs regardless of interface language.
- Remember user language selection. Store timezone-aware timestamps consistently in UTC. Jalali display is proposed; consider the developer's `django-jalali-suite` package and obtain agreement before making a calendar dependency mandatory.
- Use the familiar labels **Iran / ایران** and **Kharej / خارج** when describing tunnel ingress and remote VPN servers, while keeping internal/API naming geographically neutral and interoperable for international operators. Use Direct Connection / اتصال مستقیم and Tunneled Connection / اتصال تونلی as appropriate.
- Provide dashboard statistics, service and host health, account and quota states, active/recent activity, upload/download charts, and clear errors. Distinguish an AmneziaWG recent handshake from a truly connected OpenVPN or TrustTunnel session; do not misrepresent protocol activity.

## 4. Networking and topology

Default service bindings (VPN ports configurable):

| Service | Transport | Default port |
|---|---|---:|
| FusionPanel HTTPS | TCP | 443 (configurable) |
| HTTP redirect and ACME HTTP validation | TCP | 80 |
| TrustTunnel | TCP/UDP | 4443 |
| AmneziaWG | UDP | 51820 |
| OpenVPN | TCP and/or UDP | 1194 |
| SSH | TCP | Preserve operator's existing SSH port |

Validate actual required listeners and avoid conflicts. Do not expose database, internal sockets, management interfaces, or metrics publicly. Keep forwarding/NAT/firewall rules narrow and block unauthorized private-network/host service access from VPN clients. Support IPv6 when server connectivity and chosen protocol permit it; explicitly handle DNS/IPv6 leak-prevention behavior.

**Critical design requirement: Actual service bindings and advertised customer connection addresses are separate.** Many customers in Iran connect to an Iran relay, which then forwards/tunnels their traffic to a VPN endpoint on the Kharej server. Operators must be able to create multiple access points (including direct and relay) for one endpoint, each with its own public host/IP, external port, transport, display name, enabled/default status, and any protocol-specific TLS identity fields required. A relay may expose a different port from the actual backend binding. Generated config/deep links/QR codes must reference the selected access point, not blindly the backend address. Support both direct and relayed configurations in parallel.

Illustrative examples only:

- OpenVPN: `remote ir1.example.com 443` even if the backend listens on 1194.
- AmneziaWG: `Endpoint = ir1.example.com:51820`.
- TrustTunnel: separate public connection address/port from the TLS hostname/certificate identity; retain secure certificate verification. Select the matching export options and validate against a real client and installed endpoint version.

Phase 1 assumes operators independently create and maintain Iran-to-Kharej tunnels/forwarding; the panel models the external access points and generates correct client configurations. It does not remotely configure Iran relay machines. Stage later remote management with secure authenticated node communication. Do not conflate an access point with a managed node.

## 5. Accounts, plans and authorization

- Distinct panel users (administrators/customer portal authentication) and VPN customer identity/credentials. Use Django's security facilities and a custom user model from the first migration if required for the planned identity structure. Bootstrap the first superadmin securely; no default hardcoded password. Administrators should have 2FA and least-privilege permissions.
- A customer has a unique identity/username, display name, optional email/mobile/notes, account state, permitted protocols, optional service plan, and multiple devices/configurations. The administration UI must provide creation, edit, disable/enable, extend validity, reset/change quota, disconnect where supported, regenerate/revoke credentials/configurations, and download/export.
- Reusable service plans: validity/duration, optional traffic quota, permitted protocols and configurable applicable connection limits. No hardcoded sample plans as policy. Support fixed expiration and duration after first successful use; define first-use and unlimited semantics precisely in the model/service tests.
- A customer's single VPN username/password is shared by OpenVPN and TrustTunnel. AmneziaWG uses cryptographic keys. Panel login credentials remain separate. VPN passwords are not Linux user passwords. TrustTunnel may need recoverable plaintext in its protected credentials configuration; encrypt recoverable secrets at rest in application storage with a separately protected key, strictly restrict runtime file access, and do not expose them casually through the API. Use a modern password hash for OpenVPN verification whenever practical. Update credentials for both protocols consistently and audit without logging secrets.
- OpenVPN: each device receives a unique client certificate and private key, plus the account's shared username/password. Require valid client certificates and valid account credentials; bind device cert identity to the authorized customer, avoid accepting another customer's certificate with a valid username/password, and support revocation (including CRL handling). CA and server keys remain protected. Never disable server/client certificate verification merely to simplify relayed connectivity. Client export includes the appropriate TLS/certificate material and `auth-user-pass`; do not silently embed account passwords. Use the native OpenVPN management interface and a secure authentication integration. Validate exact implementation options against the installed version; do not call a public web API to authenticate a VPN connection.
- AmneziaWG: one peer/key pair per device; track assigned VPN address allocation without conflicts, generate client config and QR, add/update/remove peers without unnecessarily restarting the entire service, and provide per-peer traffic/handshake monitoring. Keep private keys and preshared keys protected.
- TrustTunnel: use upstream endpoint and native configuration/export mechanisms; generate TOML/deep link/QR, and subscription URLs only where appropriate and supported. Verify per-user traffic API availability and safe credential updates/revocations on the installed release. Do not promise seamless selective live disconnection if upstream lacks it. Investigate and explicitly document/test bounded revocation latency and any impact on other users, then choose the appropriate implementation with the operator.
- Credentials and device identity must map consistently to customers and usage accounting. Enabling/disabling access must apply across every allowed protocol and every device. Keep panel administrators/reseller ownership scopes and customer ownership boundaries extensible for Phase 2, without implementing speculative reseller screens or distributed services now.

### Customer portal

- Generate a random UUID v4 link per customer and an independent master
  password. Customers enter only that password on their personal page.
  Require HTTPS, rate-limit password checks and scope portal sessions and
  profile downloads to the authenticated customer.
- Show the administrator a copyable link and password at creation. Support
  independent link rotation and password reset. Invalidate prior sessions
  on either change. Customers may change their own master password.
- Show account status, plan, expiration, usage and remaining traffic,
  permitted protocols, device profiles, QR links, official client software
  links and setup instructions in both languages. Expiration must leave
  account information accessible while blocking new VPN profiles.

## 6. Persistent accounting and enforcement

- One shared customer traffic quota across permitted protocols and devices, counting upload + download. Track raw bytes separately by direction and protocol; use integer byte units and define the GB/GiB calculation convention in the interface. Unlimited is an explicit state, not a special negative byte count.
- Track usage periods, total consumption, traffic records/aggregates and connection activity as appropriate. Reboots, VPN restarts, peer removal/recreation, reconnects, counter resets, password or certificate regeneration, and quota resets must not double-count or discard known usage. Persist snapshots/deltas and stable counter generation identities; test reset/restart behavior. Note the unavoidable uncertainty of unobserved counters lost during unexpected crashes; do not claim perfect crash accounting without proof.
- Enforce disabled, expired, quota-exhausted and unauthorized customers on new connections and revoke/disconnect existing connections wherever the protocol supports it. Use a backend/agent enforcement loop with bounded latency, not a GUI action or Django request. Define/test acceptable enforcement latency and overshoot, including TrustTunnel limitations. Detect reconciliation drift and report failures explicitly.
- No logging of destinations or customers' browsing activity by default. Keep only operational/accounting data required by the product with appropriate retention controls.

## 7. REST API

Versioned full REST API (`/api/v1/`) built on DRF, covering administrative and customer operations with the correct authorization boundary, not merely basic CRUD. Support token creation/expiration/rotation/revocation and scoped permissions with securely stored tokens; OpenAPI schema and interactive API documentation; pagination, filtering, search, validation and consistent error responses. Ensure sensitive fields never leak through list/detail endpoints. Rate-limit relevant authentication/export operations. Audit security-sensitive mutations. Both HTML views and API endpoints must use the same application/domain services for validation, policy and configuration changes (no duplicate logic).

## 8. Suggested core data concepts and code organization

Use proper constraints, indexes and relationships; UUIDs may be useful for externally exposed identities. Finalize schema and migration plan before adding tables. Suggested concepts: PanelUser/Role, Customer, ServicePlan, Node, Endpoint, AccessPoint, Device, protocol-specific Credential and certificate/peer identities, UsagePeriod, TrafficRecord, SessionRecord, AuditLog. A Node is an actual managed VPN server, Endpoint a service instance and binding on a node, and AccessPoint a public advertised path to an endpoint. Model optional ownership/scoping for later reseller access. Keep protocol-specific settings validated and extensible rather than flattening all settings into one rigid shared schema or unvalidated JSON blob.

Suggested Django apps: `accounts`, `customers`, `plans`, `nodes`, `vpn`, `traffic`, `audit`, with API organization as appropriate; templates/static/locales and protocol adapters in a local agent package. Use a sensible modular monolith and avoid unnecessary abstraction.

Configuration operations should be idempotent, validated before application, atomic where possible, and reconciled with actual runtime state. Record failures rather than claiming success before a service change is applied. Back up DB and protected VPN configuration/key material; address restore, upgrades, failure recovery, and audit logs during production hardening.

## 9. Implementation roadmap

Start with Phase 1 preparations, report verifiable findings, then advance incrementally with automated tests and Git checkpoints. Do not build everything in a single unreviewable change.

1. Read-only server inspection (Ubuntu release, kernel, virtualization and TUN/module capability, architecture, package availability, disk/RAM, Python, Git, existing listeners/network routes and firewall, privileges). Preserve SSH and existing network configuration. Inspect official AmneziaWG, TrustTunnel and OpenVPN documentation, release prerequisites/compatibility and authentication/revocation/metrics mechanisms; distinguish verified facts from assumptions. No downloaded installer should be blindly piped into a root shell.
2. Initialize the repository in an operator-approved project directory, pin dependencies and establish Django/PostgreSQL foundation, development configuration, test suite, environment example, custom user model if appropriate, localization and API skeleton. Do not embed live secrets, server IP, or operator-specific paths. Present concrete models and initial migrations for review.
3. Implement protected local VPN agent/service boundary and tests, including validation and safe configuration lifecycle.
4. Integrate AmneziaWG with real client testing, peers, direct/relay access-point exports, accounting and revocation.
5. Integrate OpenVPN with per-device certificates, combined username/password, authentication policy, client testing, TCP/UDP handling, direct/relay configuration and revocation/accounting.
6. Integrate TrustTunnel with real client testing, TLS, shared credentials, address/hostname exports, metrics and verified safe revocation behavior.
7. Implement unified traffic/expiration enforcement and recovery tests across all protocols. Run integration tests for quota exhaustion, disable, expiration, resets, reconnect and restart; explicitly report limitations.
8. Build bilingual operator dashboard and CRUD/configuration flows, complete the documented API and customer self-service portal, and test English/Persian layouts.
9. Production hardening: HTTPS, least privilege, firewall, service reliability, configured backups/restore, logging/retention, security-focused tests, performance testing and documentation. Build reproducible public installer/upgrader as the product matures.
10. Phase 2 (not now): remote managed nodes and reseller management with properly scoped identities/permissions and secure node communication.

## 10. First Codex task on the server

Read this specification fully. The user has approved starting implementation and wants to collaborate in stages. Begin with the read-only server/environment and upstream protocol compatibility inspection and a concrete foundation plan. Verify the actual working directory and confirm the intended Git/project directory before writing. Then create the minimal maintainable Django project foundation, initial tests and documentation, without performing irreversible or SSH-risking infrastructure changes or installing all VPN protocols at once. Explain blockers, unverified capabilities and design choices; ask only for decisions that genuinely affect implementation. Do not reset or reconfigure existing networking without a tested safe path. Run checks/tests and report exact files and results. Maintain this specification in the repository as project documentation and revise it only when new decisions are agreed.

### Upstream references to re-check against installed versions

- AmneziaWG kernel module: https://github.com/amnezia-vpn/amneziawg-linux-kernel-module
- AmneziaWG tools: https://github.com/amnezia-vpn/amneziawg-tools
- TrustTunnel endpoint: https://github.com/TrustTunnel/TrustTunnel
- TrustTunnel configuration: https://github.com/TrustTunnel/TrustTunnel/blob/master/CONFIGURATION.md
- TrustTunnel metrics: https://github.com/TrustTunnel/TrustTunnel/blob/master/METRICS.md
- OpenVPN Community documentation: https://openvpn.net/community-docs/
- OpenVPN authentication: https://openvpn.net/community-docs/using-alternative-authentication-methods/
- OpenVPN management interface: https://openvpn.net/community-docs/management-interface/
- Django: https://docs.djangoproject.com/
- DRF: https://www.django-rest-framework.org/

## 11. Approved operator experience

Provide a single README command to download and run an English installer.
Default to stable GitHub releases and persist the channel. Use pushed main
for development. Operators select VPN protocols and can add more later.
Support optional panel and TrustTunnel domains subject to verified TLS
support. Keep the browser interface bilingual.

After setup, operators manage the installation from their browser. The
installer and panel automatically reconcile only the required firewall,
forwarding and NAT rules. Preserve SSH and unrelated policy, isolate
clients, validate changes and recover safely. Never require operators
to choose a firewall backend or edit network rules. Report conflicts
in plain language. Opening a service requires a verified safe policy.

## 12. Approved installation and terminal workflow

- The GitHub command in the README and the installed `fusionpanel` command
  open the same English installation manager. Downloading the manager is
  allowed before selection. Do not install packages, change network policy
  or ask configuration questions on launch.
- Show the colored FusionPanel wordmark, concise OS, CPU, memory, storage,
  network and virtualization information, install state and release.
  On a fresh host offer 1 Install FusionPanel, 2 Check system requirements,
  0 Exit. Keep checks read-only. Support narrow SSH terminals and NO_COLOR.
- Ask for an optional panel domain (no hostname default), configurable
  panel port (443 by default) and administrator username and hidden password
  with confirmation. No email for installation, certificates or the first
  administrator. Keep optional customer contact details separate. Use
  Let's Encrypt for public DNS and a verifiable certificate for IP access.
  Review, edit or cancel before applying. Preserve settings across upgrades.
- Show operator-facing progress and elapsed time. Keep command output in
  protected logs. Report failures honestly. Start and verify the panel with
  zero VPN services, show the URL and return to management.
- Entries 1, 2 and 3 read Install AmneziaWG, Install OpenVPN and Install
  TrustTunnel, changing individually to Manage after installation. Install
  one protocol at a time. Support update, restart, panel settings, password
  reset, backup and restore, diagnostics and confirmed uninstall. Retain
  unrelated services, SSH and data. Confirm disruptive operations.
- Each service has its own review/edit/cancel wizard. AmneziaWG has UDP
  port, subnet, MTU, DNS and automatic or custom obfuscation. OpenVPN asks
  for UDP, TCP or both, then independent ports and non-overlapping subnets
  for the selected transports only. Both may use 1194. Suggest available
  private subnets, starting with 10.7.0.0/24, 10.8.0.0/24 and 10.9.0.0/24
  respectively. Reject listener and route conflicts. TrustTunnel has a
  separate optional domain, TCP/UDP port and appropriate certificate choices.
- Use a shared DNS catalog. Show purpose and the matching address pair for
  Cloudflare standard (default), security and family, Google Public DNS,
  Quad9 secure and unfiltered with and without ECS, AdGuard default, family
  and unfiltered, and OpenDNS standard and FamilyShield. Explain ECS privacy.
  Offer custom primary and optional secondary. Preserve the selected profile
  per protocol and include its purpose and addresses in review. Include
  corresponding IPv6 addresses when IPv6 is enabled and supported.
- Installed service health and customer access are distinct. Keep access
  closed until the protocol's account, authorization and isolation controls
  are available and tested under the roadmap. Do not install sample accounts.

- Use short, simple English. Separate prompts, warnings and menu groups
  with blank lines. Confirm removal with “Are you sure? [y/N]”. Enter
  cancels. Show only the confirmation prompt. Panel uninstall removes all managed
  VPN services, keys, accounts, settings, databases, automatic snapshots,
  panel certificates and panel firewall rules in one operation. On fresh
  Ubuntu, purge installer-added packages including Nginx, PostgreSQL,
  Certbot and VPN dependencies. Track ownership across updates. Protect
  pre-existing packages, shared services and unrelated data. Individual
  VPN uninstall removes that service’s managed settings and keys.
  Neither operation creates a backup. Keep manual backups and the
  separate backup option.
