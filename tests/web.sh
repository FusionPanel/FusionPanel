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
read_domain <<< $'\npanel.test;bad\nPANEL.TEST\n\n'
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
