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
screen=$(read_domain <<< "panel.test")
grep -Fq "Panel address (example: panel.example.com)" <<< "$screen"
grep -Fq "Leave this blank and press Enter" <<< "$screen"
grep -Fq "in your browser using 192.0.2.1" <<< "$screen"
grep -Fq "security warning" <<< "$screen"
if grep -qi domain <<< "$screen"; then exit 1; fi
read_domain <<< ""
[[ $domain == 192.0.2.1 ]]
read_domain <<< $'panel.test;bad\nPANEL.TEST'
[[ $domain == panel.test ]]
read_admin <<< $'operator\nshort\nTest-phrase-only\nTest-phrase-only'
[[ $admin_name == operator && $admin_secret == Test-phrase-only ]]
review=$(
    admins=0 channel=stable
    web_preflight() { :; }
    collect_setup <<< $'panel.test\n443\noperator\nTest-phrase-only\nTest-phrase-only\n1'
)
grep -Eq 'Username.*operator' <<< "$review"
if grep -Eq 'Sign-in|Continuing accepts|Test-phrase-only' <<< "$review"; then exit 1; fi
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

# Simulate a leftover default server, another owner and a custom Nginx site.
(
    # Run independently of any panel site on the test machine.
    # shellcheck source=deploy/web.sh
    source <(sed 's|/etc/nginx/conf.d/fusionpanel.conf|/dev/null/absent|g' deploy/web.sh)
    default_nginx_only() { [[ $stock == yes ]]; }
    ss() { echo "$listener"; }
    listener='LISTEN users:(("nginx",pid=12,fd=5))'
    stock=yes
    if port_busy 80; then exit 1; fi
    stock=no
    port_busy 80
    stock=yes
    listener='LISTEN users:(("apache2",pid=13,fd=6))'
    port_busy 80
    listener='LISTEN users:(("nginx",pid=12,fd=5))
LISTEN users:(("apache2",pid=13,fd=6))'
    port_busy 80
)
echo "HTTP listener checks passed"
