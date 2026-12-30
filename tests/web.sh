#!/usr/bin/env bash
# Test preflight decisions without modifying the host.
set -eu
cd "$(dirname "$0")/.."
source deploy/web.sh
hostname() { echo panel.test; }
getent() { [[ $2 == panel.test ]]; }
ss() { return 0; }
ufw() { echo "Status: $state"; }
nft() { printf '%s' "$mock_rules"; }
# Exercise the prompt only when a saved domain is absent.
if [[ ! -r /etc/fusionpanel/domain ]]; then
    read_domain <<< $'PANEL.TEST\ny\n'
    [[ $domain == panel.test ]]
    if read_domain <<< 'panel.test;bad'; then exit 1; fi
fi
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
