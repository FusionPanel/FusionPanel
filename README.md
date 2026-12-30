# FusionPanel

Development foundation for the [approved specification](FusionPanel-SPEC.md).
No production deployment or VPN control is enabled.

## Local development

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
python manage.py runserver 127.0.0.1:8000
```

The generated key lasts for this shell. Keep a stable private key outside
the checkout for persistent sessions. No initial accounts are seeded.
GET /api/v1/ returns 403 anonymously and version metadata for an authenticated
session. Login UI, scoped tokens and application actions are pending.
POST /i18n/setlang/ accepts en and fa through Django's CSRF-protected view.

## Schema and sequencing

The only application table in accounts.0001 is PanelUser with Django's
unique username, password hash, active and privilege flags, groups and
permissions. Apply it before adding any foreign keys to settings.AUTH_USER_MODEL.
No VPN password or customer authorization is inferred from panel credentials.

Next implement a typed Unix socket agent with peer checks, rejected unknown
operations, atomic validation and failure tests. Before protocol integration,
review separate migrations for these boundaries.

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

No VPN runtime tests have been performed. Require denial on failed auth
dependencies and measure existing session enforcement during outages.
