#!/usr/bin/env bash
# All paths and service/database commands are redirected into a disposable fixture.
set -euo pipefail
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
mkdir -p "$tmp"/{bin,run,etc/nginx/conf.d,etc/fusionpanel,opt/fusionpanel,var/backups/fusionpanel}
touch "$tmp"/{etc/nginx/conf.d/fusionpanel.conf,etc/fusionpanel/panel.env,var/backups/fusionpanel/prior}
cp deploy/terminal.sh "$tmp/"
# shellcheck disable=SC2016 # Evaluate shared in the fixture.
printf 'default_nginx_only() { [[ ${shared:-no} == no ]]; }\n' > "$tmp/web.sh"
mkdir -p "$tmp/var/lib/fusionpanel/acme"
touch "$tmp/var/lib/fusionpanel/managed-nginx"
sed -E "s#/(etc|opt|usr|var|run)/#$tmp/\1/#g" deploy/maintenance.sh > "$tmp/maintenance.sh"
export PATH="$tmp/bin:$PATH" calls="$tmp/calls"
cat > "$tmp/bin/stub" <<'MOCK'
#!/usr/bin/env bash
echo "$*" >> "$calls"
case "$*" in
    *psql*) echo "${owned:-1}" ;;
    *dropdb*) exit "${drop_rc:-0}" ;;
    *ownership.py*) exit "${cleanup_rc:-0}" ;;
    *pg_dump*) exit 42 ;;
esac
MOCK
chmod +x "$tmp/bin/stub"
for cmd in systemctl nginx runuser python3; do ln -s stub "$tmp/bin/$cmd"; done
for reply in '' n no UNINSTALL; do
    bash "$tmp/maintenance.sh" 99 <<< "$reply" > "$tmp/screen"
    grep -qF 'Are you sure? [y/N]' "$tmp/screen"
    if grep -Eq "No backup|This deletes|Uninstall FusionPanel" "$tmp/screen"; then exit 1; fi
    grep -q 'Cancelled' "$tmp/screen"
    [[ ! -e $calls ]]
done
if owned=0 bash "$tmp/maintenance.sh" 99 <<< y; then exit 1; fi
if grep -q dropdb "$calls"; then exit 1; fi
if drop_rc=1 bash "$tmp/maintenance.sh" 99 <<< y; then exit 1; fi
[[ -e $tmp/etc/nginx/conf.d/fusionpanel.conf && -e $tmp/etc/fusionpanel/panel.env ]]
grep -qx 'start fusionpanel' "$calls"
if cleanup_rc=1 bash "$tmp/maintenance.sh" 99 <<< Y; then exit 1; fi
[[ -f $tmp/var/lib/fusionpanel/uninstall-pending ]]
bash "$tmp/maintenance.sh" 99 <<< Y
[[ $(grep -c dropdb "$calls") == 2 ]]
grep -qx -- '-u fusionpanel -- dropdb --force --maintenance-db=postgres fusionpanel' "$calls"
if grep -q pg_dump "$calls"; then exit 1; fi
[[ ! -e $tmp/etc/fusionpanel && ! -e $tmp/opt/fusionpanel ]]
[[ $(ls "$tmp/var/backups/fusionpanel") == prior ]]
grep -qx 'disable --now --quiet nginx' "$calls"
[[ ! -e $tmp/var/lib/fusionpanel ]]
mkdir -p "$tmp/etc/fusionpanel" "$tmp/opt/fusionpanel" "$tmp/var/lib/fusionpanel"
touch "$tmp/etc/fusionpanel/panel.env" "$tmp/etc/nginx/conf.d/fusionpanel.conf" "$tmp/var/lib/fusionpanel/managed-nginx"
: > "$calls"
shared=yes bash "$tmp/maintenance.sh" 99 <<< y
if grep -q 'disable .*nginx' "$calls"; then exit 1; fi
grep -q 'protocols.py remove-managed' "$calls"
grep -q 'ownership.py cleanup shared' "$calls"
echo 'Uninstall checks passed'
