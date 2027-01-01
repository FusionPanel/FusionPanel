![FusionPanel](assets/fusionpanel-logo-512.png)

# FusionPanel

Development foundation for the [approved specification](FusionPanel-SPEC.md).
Development preview. OpenVPN customer access is ready for isolated testing.

## Install from GitHub

Run this command in your home directory on Ubuntu 26.04. It requires
public access to the repository and replaces any existing install.sh there.

```sh
curl -fsSLo install.sh https://raw.githubusercontent.com/FusionPanel/FusionPanel/main/install.sh && sudo bash install.sh
```

The command downloads the manager into a temporary directory and opens
the menu. It prefers a stable GitHub release. Before the first release it
offers the development build. No email, Git checkout or GitHub login is required.

## First run

1. Choose **2** to check the host, or **1** to install the panel. **0** exits.
2. Enter a domain that points here, or leave it blank to use the server's
   outbound IPv4 address. On a server behind NAT this address might be private.
3. Choose the panel port (443 by default), enter the administrator username,
   and enter the password twice. Passwords are hidden.
4. Review the summary. Choose **1** to continue, **2** to edit or **0** to cancel.
5. Open the printed URL. With a domain, the installer uses Let's Encrypt.
   Requesting a Let's Encrypt certificate for the panel or TrustTunnel
   automatically accepts the [subscriber agreement](https://letsencrypt.org/repository/).
   IP mode uses a self-signed certificate. Compare its SHA-256 fingerprint
   in your browser with the one printed in the trusted SSH session before
   entering credentials. Do not proceed if the fingerprints differ.
6. Press Enter to return to management. The web panel runs with no VPN
   protocols installed. Add each service separately.

Ensure port 80 and your selected panel port are reachable. The installer
preserves SSH, handles active UFW for the panel and stops for an unfamiliar
nftables policy. Provider firewall settings remain outside FusionPanel.
The domain certificate uses Certbot's webroot challenge and renewal timer.
IP certificates can be reissued near expiration through repair.

## Existing installation

Run the same GitHub command and choose **4** to upgrade. Running the
command alone does not update the service. After the first upgrade,
`fusionpanel` opens the management menu, `fusionpanel status` shows
status and `fusionpanel password` changes a password. Settings include
address, port, certificate and release channel. Select **8** to back up
the database and panel settings or restore the database. Restore retains
current settings and first makes another backup.

**Option 99 removes FusionPanel, all managed VPN services, accounts, settings and keys.**
Press Enter to cancel or type y to confirm. Use option 8 first if you want a backup.

On fresh Ubuntu installations, removal also purges PostgreSQL, Nginx,
Certbot and other packages FusionPanel installed for its own use. It keeps
manual backups and protects pre-existing software. Older installations
without package records may leave dependencies installed.

## VPN setup preview

The first three entries switch from Install to Manage independently.
OpenVPN supports UDP, TCP or both with separate subnets and ports.
AmneziaWG includes MTU and obfuscation settings. The DNS list gives each
profile's purpose and paired resolvers, plus a custom option. TrustTunnel
offers an optional hostname, a shared TCP/UDP port and certificate choices.

### Use an Iran tunnel address

Set up forwarding on the tunnel server separately. In **Connections → Add connection**,
choose the service and give the connection a name. Enter the Iran hostname or IP
and the port customers use. For example, if the tunnel forwards TCP port 443 to
OpenVPN TCP port 1194 on Kharej, enter `iran.example.com` and `443`.

* **Iran only** hides all direct downloads for the service. For OpenVPN this
  includes both TCP and UDP. Add a separate connection for each transport you offer.
* **Keep other options** leaves existing choices enabled. Choose a default for
  each transport. You can enable a previously disabled direct connection manually.

Both the panel and customer page use these settings for new OpenVPN files.
Existing files keep their original address. **Revoke all files** invalidates all
OpenVPN files for that device. Hiding a download does not close the server port.
The customer page also uses these connections for AmneziaWG and TrustTunnel.
For TrustTunnel, the public destination can differ from the TLS hostname.

### Connect with AmneziaWG or TrustTunnel

1. Run `fusionpanel` and install the service. On an older installation update
   FusionPanel first, then choose **Update to supported build** for each service.
2. Enable the protocol for the customer and add a device. For TrustTunnel,
   set the VPN password after enabling the protocol, including on upgrades.
   The same VPN password works with OpenVPN. The page login stays separate.
3. Open the customer's personal link and sign in. Choose a connection.
   For AmneziaWG, import the device's .conf file in AmneziaVPN or use its QR
   code with a compatible scanner. Allow a few seconds for the first connection.
   For TrustTunnel, use **Open in TrustTunnel** or scan the QR code. The TOML
   download is an endpoint file for the official client's setup wizard.

Treat files, import links and QR codes like passwords. Each AmneziaWG device
gets one key pair and IPv4 address across connections. Disable the device to
remove the peer. TrustTunnel authenticates the account across all its devices.
Disabling one device stops downloads for it. To invalidate previously shared
TrustTunnel files, change the VPN password or disable TrustTunnel for the account.
Changing the TrustTunnel credential list restarts the endpoint, briefly
interrupting other TrustTunnel users.

The local access service checks usage, expiration and eligibility every five
seconds plus processing time. Enforcement is sampled. Traffic between samples
can be lost during restarts. TrustTunnel statistics are per account. The
simultaneous connection limit is currently enforced only by OpenVPN.
AmneziaWG private keys and recoverable TrustTunnel passwords are encrypted
in the database using a key derived from the separately stored panel secret.
Keep that secret with protected backups. Losing it prevents decryption.
TrustTunnel reads its active credentials from protected runtime storage.
Its per-user metrics listen on loopback. Restrict access to local accounts.

### Test an OpenVPN connection

1. On a fresh Ubuntu server install the panel, then choose **Install OpenVPN**.
   Select UDP, TCP or both. By default the profile uses the panel address and the
   selected VPN port. A publicly reachable IPv4 address or DNS name is required.
2. Open **Plans** in the browser. Create a plan with OpenVPN selected.
3. Under **Customers**, add a customer and apply the plan. Save the VPN
   password on the customer page and add a device.
4. Download the device's UDP or TCP file and import it into OpenVPN.
   Enter the VPN username and password. Keep the file private. It contains
   a private key. Downloading again replaces that connection’s file on that device.
5. Check traffic on the customer page. Disable the customer to test
   disconnection. Re-enable the account to permit a new connection.

Older installations with a deny-only OpenVPN configuration need to update
the panel and then update OpenVPN in its service menu. An existing service
may be interrupted during this operation.

This path targets an Ubuntu server with an unfiltered IPv4 uplink.
The up/down hook manages its own nftables table, blocks access to the VPN
host and private IPv4 networks, and enables forwarding on the tunnel and
selected uplink. Existing host or provider firewalls can still block the
listener or forwarding. IPv6 traffic is outside this IPv4 tunnel. Automatic relay setup
and automatic certificate renewal for VPN devices are pending. Test before selling access.

Target Ubuntu 26.04 x86_64 with systemd and sudo. AmneziaWG installs pinned
Ubuntu packages from the Amnezia PPA and needs a working DKMS build and
module loading. TrustTunnel uses checksum-verified upstream v1.3.1 Linux
binaries. OpenVPN uses Ubuntu packages. Updates use the supported builds
in the active manager. Service changes can interrupt connections. This is
an early preview without two-factor authentication.

## Development installation and updates

For a trusted development checkout use `git pull --ff-only origin main`
followed by `./install.sh`. Select the desired action in the menu.

Make all changes in source, commit and push to origin/main, then run
./install.sh and verify the installed service. The installer fetches
main and refuses dirty or divergent checkouts. It deploys a Git archive
under /opt/fusionpanel/releases by commit ID. Ignored files stay local.
Repeat runs check migrations and service health. Restart the service
explicitly after changing /etc/fusionpanel/panel.env. Keep this root-only
file and the database backed up together. The current installer expects
the default local database named fusionpanel.

Before migrations the installer saves a PostgreSQL custom dump and
configuration under /var/backups/fusionpanel. Protect and copy backups
off-host. Monitor disk usage since old releases and dumps are retained.
If the API probe fails after switching revisions, the installer attempts
to reactivate the previous code. Database changes persist. For recovery,
stop fusionpanel, preserve the failed database, restore the matching dump
into an empty database with pg_restore and restore its configuration.
Deploy a reviewed revert through main and verify the socket again.
Test restores on an isolated host before production use.

## Source checks

Run `for t in tests/*.sh; do bash "$t" || exit; done` and
`python3 -m unittest discover -s tests` for isolated installer checks. The following optional unit tests use a separate disposable
database. Never grant database creation privileges to the installed role.

Use an unprivileged account, Python 3.14 with venv, and a disposable
PostgreSQL 18 instance. Use a dedicated development role with database
creation permission for the test runner. The example assumes local peer
authentication and a role matching the OS account. See [.env.example](.env.example)
for optional overrides. Settings read exported environment variables directly.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip check
export FUSION_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(64))')"
createdb fusionpanel  # once
python manage.py migrate
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
```

The generated key lasts for this shell. Keep a stable private key outside
the checkout for persistent sessions. No initial accounts are seeded.
GET /api/v1/ returns 403 anonymously and version metadata for an authenticated
session. Scoped tokens and application actions are pending.
POST /i18n/setlang/ accepts en and fa through Django's CSRF-protected view.

## Customers and plans

Use **Plans** to save a reusable set of limits and protocols. Under
**Customers**, choose **Add customer**, enter a VPN username and either
apply a plan or select individual protocols. Open a customer to add
devices, change account settings, extend validity or reset traffic.
OpenVPN checks the device certificate and hashed VPN password through a
separate local monitor. Only a socket-activated signer reads the CA key
during profile issuance. The panel does not store OpenVPN client private keys.

Applying a plan copies its settings. Later edits to the plan leave existing
customers unchanged. A blank quota or connection limit means unlimited.
Traffic combines upload and download across all devices. Each GiB is
1,073,741,824 bytes. Choose a fixed UTC expiration, a duration in 24-hour
days from the first successful connection, or leave both blank. Resetting
traffic starts a new usage period without changing the first-use date.
An extension runs from the later of now and the current expiration.
For unused duration plans it adds days to the original duration.

The accounting service accepts cumulative byte samples for each device,
protocol and counter generation. A restarted counter must receive a fresh
generation UUID. Duplicate readings add nothing. Decreases within the
same generation are rejected. A quota reset preserves the last observed
counters. Deltas are assigned to the period in which they are observed.
Unobserved traffic before a crash may be lost. Daily upload and download
charts show seven UTC days across usage periods. OpenVPN samples counters every two seconds and at disconnect. These are
OpenVPN transport counters and may include protocol overhead.

The internal admission service serializes session creation per customer.
An adapter must supply a stable session UUID after authentication and
close it on disconnect. Retrying the same active session consumes no
additional slot. Ended sessions cannot be reopened. The OpenVPN monitor reconciles stale
sessions for its own transport on startup. It reserves a slot before
approval, starts the first-use clock at session establishment and rechecks
policy every two seconds. Disconnects and database delays can extend that
interval. Quota overshoot is possible. Only OpenVPN is connected so far.

## Customer portal

Creating a customer generates a personal link and a separate master
password. Choose **Copy customer details** before leaving the page and
share the message privately. Existing customers can use **Create master
password** on their customer record after upgrading. No email is required.

* **Copy link** copies the address without the password.
* **Replace link** invalidates the old address and all portal sessions.
  The password stays the same.
* **Reset master password** shows a new password once, invalidates existing
  portal sessions and keeps the link. Neither action changes VPN credentials.

The customer opens `/client/<uuid>/`, enters their master password and
can review usage, remaining traffic, plan, expiration and devices. Sessions
last up to 12 hours. Five failed attempts in a five-minute window temporarily
block password checks for that portal. Customers can change their master
password using the current one. The portal requires HTTPS.

OpenVPN downloads require an eligible account, an enabled device and a
configured VPN password. Each device can have a separate file for each connection.
The portal lists running transports, links to official apps and explains how
to import the file. Scan a device QR code with a phone camera to open the
protected page. The OpenVPN page code contains a link and device anchor only. It does
not contain a password, profile or private key. Expired customers can still
check their account. No profile is issued while access is paused.

The operator API returns `portal_url` and `initial_master_password` once in
the customer creation response. Keep this response out of logs.

### Operator API

Use a superuser session with CSRF protection and JSON request bodies.
Lists support `?q=` and `?page=` with 25 results per page.

| Path under `/api/v1/` | Methods |
| --- | --- |
| `customers/`, `plans/` | GET, POST |
| `customers/{id}/`, `plans/{id}/` | GET, PATCH |
| `customers/{id}/devices/` | POST with `name` |
| `customers/{id}/actions/` | POST with `action` set to `enable`, `disable`, `reset`, or `extend` with integer `days` |
| `customers/{id}/devices/{device_id}/actions/` | POST with `action` set to `enable` or `disable` |

For example, create a customer with `{"username":"alex","openvpn":true}`.
Use `apply_plan` with a plan UUID to copy a plan. Customer details include
devices and contact information. List results omit contact fields and notes.

## Schema and sequencing

The accounts.0001 migration creates PanelUser with Django's
unique username, password hash, active and privilege flags, groups and
permissions. The customers migrations add plans, customers, devices, audit records, counters and usage history.
No VPN password or customer authorization is inferred from panel credentials.

The overview reads service status through a systemd-activated local Unix
socket. Only the panel account can request the fixed status operation.
The agent runs without root privileges and cannot change VPN settings.
Running means systemd reports an active unit. It does not establish that a
client can connect. Inactive includes services that have never been installed.
Operators can also use `GET /api/v1/services/` with a panel session. The API
returns a service-state map or HTTP 503 when the agent is unavailable.
Refresh the overview to check again. If the agent is unavailable, the page
keeps the installation summary and displays a warning.

Next add validated configuration changes with atomic application and rollback.
Before protocol integration, review separate migrations for these boundaries.

* Node owns Endpoint bindings. Enforce unique node, address, transport and
  port combinations and check wildcard overlaps at runtime. AccessPoint
  references Endpoint and supplies public host, port, transport, path type
  and TLS identity. Allow one enabled default per endpoint and transport.
* Customer has a unique VPN username, optional portal link, ownership scope
  and optional plan. Enforce owner and customer scope in shared services.
  Device belongs to Customer. Keep protocol credentials separate.
* Record directional byte deltas by usage period, device and counter
  generation. Test reset and reconnect semantics before enforcing limits.

## Initial inspection

Ubuntu 26.04.1 LTS x86_64, KVM, kernel 7.0.0-56-generic, matching headers,
built-in TUN and device present, modules enabled. Python 3.14.4, Git 2.53.0,
956 MiB RAM, no swap and 16 GiB free at inspection. Measure memory under
load before selecting worker counts. IPv4 and IPv6 default routes exist.
Only SSH on TCP 22 was publicly bound. DNS and time listeners were local.
UFW inactive, nftables ruleset empty. External filtering and reachability
remain unknown. Recheck bindings before deployment.

Development tests used locally extracted Ubuntu PostgreSQL 18.7 binaries,
a private socket, peer authentication and TCP disabled. See the upstream
[Django Python matrix](https://docs.djangoproject.com/en/6.0/faq/install/),
[database requirements](https://docs.djangoproject.com/en/6.0/ref/databases/)
and [DRF compatibility](https://www.django-rest-framework.org/#requirements).

## Protocol readiness

* [AmneziaWG module](https://github.com/amnezia-vpn/amneziawg-linux-kernel-module)
  absent. DKMS is available. No AmneziaWG or TrustTunnel candidate appeared
  in configured apt sources. Verify kernel source requirements, build and
  load on this kernel before relying on support. The [tools manual](https://github.com/amnezia-vpn/amneziawg-tools/blob/master/src/man/wg.8)
  describes peer removal, transfer counters and handshake timestamps.
  Use selected fields to avoid dumping secrets. Handshakes indicate recency.
* OpenVPN apt candidate 2.7.0-1ubuntu1.4. Test [dual authentication](https://openvpn.net/community-docs/using-alternative-authentication-methods/)
  with local certificate ownership checks, [CRL verification](https://openvpn.net/community-docs/revoking-certificates/)
  and [management](https://openvpn.net/community-docs/management-interface/)
  BYTECOUNT_CLI and client-kill. Check active disconnection separately
  from rejection on reconnect.
* TrustTunnel [v1.3.1 metrics](https://github.com/TrustTunnel/TrustTunnel/blob/v1.3.1/METRICS.md)
  document opt-in per_client_metrics for per-user sessions and directional
  bytes. Keep metrics private. Verify Linux binary compatibility, TLS exports,
  [credential updates](https://github.com/TrustTunnel/TrustTunnel/blob/v1.3.1/CONFIGURATION.md),
  counter lifetimes and active revocation latency with two real clients.
  Selective disconnect and disruption to other users remain unverified.

Isolated tests used the upstream AmneziaWG Go implementation with virtual test devices and the official TrustTunnel Linux client and endpoint. Require denial on failed auth
dependencies and measure existing session enforcement during outages.
