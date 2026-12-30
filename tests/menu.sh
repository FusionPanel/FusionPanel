#!/usr/bin/env bash
# Run only the menu in a disposable tree. Never execute a real provisioner.
set -euo pipefail
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
mkdir "$tmp/config" "$tmp/deploy" "$tmp/bin"
cp -R fusionpanel "$tmp/"
cp deploy/{terminal.sh,web.sh,setup.sh,protocols.py,ownership.py} "$tmp/deploy/"
sed -i "s|/etc/fusionpanel|$tmp/config|g" "$tmp/deploy/protocols.py"
sed -e '/^if (( EUID/d' -e "s|^settings=.*|settings=$tmp/config|;s|^active=.*|active=$tmp/current|" deploy/fusionpanel > "$tmp/deploy/fusionpanel"
printf '#!/bin/bash\nexit 0\n' > "$tmp/bin/nft"
cp "$tmp/bin/nft" "$tmp/bin/ufw"
cp "$tmp/bin/nft" "$tmp/bin/ss"
chmod +x "$tmp/bin/"*
export PATH="$tmp/bin:$PATH"
cat > "$tmp/deploy/provision.sh" <<'MOCK'
set -eu
echo test.example > config/domain
echo 8443 > config/port
echo development > config/channel
ln -s "$PWD" current
MOCK
menu() { bash "$tmp/deploy/fusionpanel" --source 0123456789 development; }
menu <<< 0 > "$tmp/screen"
grep -q 'Install FusionPanel' "$tmp/screen"
grep -q 'Check system requirements' "$tmp/screen"
if grep -Eq 'Install OpenVPN|Password|Panel address \(' "$tmp/screen"; then exit 1; fi
menu <<< $'1\n\n0' > "$tmp/screen"
grep -q 'https://test.example:8443/' "$tmp/screen"
grep -q 'Install OpenVPN' "$tmp/screen"
grep -q 'Install AmneziaWG' "$tmp/screen"
grep -q 'Install TrustTunnel' "$tmp/screen"
echo "Menu checks passed"
