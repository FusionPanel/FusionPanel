#!/usr/bin/env bash
# Test preflight decisions without modifying the host.
set -eu
cd "$(dirname "$0")/.."
source deploy/web.sh
source deploy/terminal.sh
source deploy/setup.sh
getent() { [[ $2 == panel.test ]]; }
ss() { return 0; }
ufw() { echo "Status: $state"; }
nft() { printf '%s' "$mock_rules"; }
server_ipv4() { echo 192.0.2.1; }
read_domain <<< ""
[[ $domain == 192.0.2.1 ]]
read_domain <<< $'panel.test;bad\nPANEL.TEST'
[[ $domain == panel.test ]]
read_admin <<< $'operator\nshort\nTest-phrase-only\nTest-phrase-only'
[[ $admin_name == operator && $admin_secret == Test-phrase-only ]]
state=inactive
mock_rules=''
web_preflight
[[ $firewall == open ]]
mock_rules='table inet other {}'
if (web_preflight); then exit 1; fi
state=active
web_preflight
[[ $firewall == ufw ]]
echo "Web preflight checks passed"
old_port=443
read_port <<< $'80\n70000\n8443'
[[ $panel_port == 8443 ]]
release=$PWD
cert_dir=/tmp/test-only
domain=panel.test
site=$(render_site https)
grep -q 'https://panel.test:8443' <<< "$site"
grep -q 'listen 8443 ssl' <<< "$site"
panel_port=443
site=$(render_site https)
grep -Fq "https://panel.test\$request_uri" <<< "$site"
if grep -q 'https://panel.test:443' <<< "$site"; then exit 1; fi
echo "HTTPS port checks passed"
