#!/usr/bin/env bash
set -euo pipefail
revision=${1:?Missing Git revision}
channel=${2:?Missing release channel}
[[ $channel == stable || $channel == development ]]
[[ $revision =~ ^[0-9a-f]{40}$ && $EUID == 0 ]]
source_dir=$(cd "$(dirname "$0")/.." && pwd)
umask 022
cd /
. /etc/os-release
if [[ $ID != ubuntu || $VERSION_ID != 26.04 ]]; then
    echo "This installer currently supports Ubuntu 26.04." >&2
    exit 1
fi
exec 9>/run/fusionpanel-install.lock
flock -n 9 || { echo "Another installation is running." >&2; exit 1; }

# shellcheck source=deploy/web.sh
source "$source_dir/deploy/web.sh"
# shellcheck source=deploy/terminal.sh
source "$source_dir/deploy/terminal.sh"
started=$SECONDS
install -d -m 0700 /var/log/fusionpanel
install_log=$(mktemp /var/log/fusionpanel/setup.XXXXXXXX)
current_step=Setup
# shellcheck disable=SC2329 # EXIT trap
finish() {
    local rc=$?
    if (( rc )); then
        problem "Setup stopped during $current_step."
        printf '  Diagnostics   %s\n' "$install_log" >&2
    fi
}
trap finish EXIT
if [[ -f /etc/fusionpanel/domain ]]; then banner "Update"; else banner "Setup"; fi
detail Build "$channel  ·  ${revision:0:8}"
detail Log "$install_log"
step 1 "Server and domain"
web_preflight
read_domain
done_line "Domain resolved  ·  $domain"
step 2 "Ubuntu packages"
packages=(python3-venv postgresql curl nginx certbot openssl)
if ! dpkg-query -W -f='${db:Status-Status}\n' "${packages[@]}" 2>/dev/null | grep -cx installed | grep -qx "${#packages[@]}"; then
    run_task "Refresh package list" apt-get update
    run_task "Install system packages" env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "${packages[@]}"
else
    done_line "Required packages already installed"
fi
step 3 "Application files"
base=/opt/fusionpanel
config=/etc/fusionpanel/panel.env
unit=/etc/systemd/system/fusionpanel.service
install -d -m 0755 "$base/releases"
install -d -m 0700 /etc/fusionpanel /var/backups/fusionpanel
if ! id fusionpanel >/dev/null 2>&1; then
    useradd --system --user-group --home-dir /nonexistent --shell /usr/sbin/nologin fusionpanel
elif [[ $(getent passwd fusionpanel | cut -d: -f7) != /usr/sbin/nologin ]]; then
    echo "Existing fusionpanel account is not a service account." >&2
    exit 1
fi
if [[ ! -e $config ]]; then
    (umask 077
     python3 -c 'import secrets; print("FUSION_SECRET_KEY=" + secrets.token_urlsafe(64))' > "$config.new"
     mv "$config.new" "$config")
fi

release=$base/releases/$revision
if [[ ! -f $release/.ready ]]; then
    install -d -m 0755 "$release"
    cp -R "$source_dir/." "$release/"
    run_task "Prepare Python environment" python3 -m venv "$release/.venv"
    run_task "Download and install dependencies" "$release/.venv/bin/python" -m pip install --disable-pip-version-check --only-binary=:all: -r "$release/requirements.txt"
    run_task "Check dependencies" "$release/.venv/bin/python" -m pip check
    touch "$release/.ready"
else
    done_line "Release already prepared"
fi
step 4 "Database"
run_task "Start PostgreSQL" systemctl enable --now postgresql
pg() { runuser -u postgres -- "$@"; }
if [[ $(pg psql -XAtc "SELECT 1 FROM pg_roles WHERE rolname='fusionpanel'") != 1 ]]; then
    pg createuser --no-superuser --no-createdb --no-createrole fusionpanel
fi
if [[ $(pg psql -XAtc "SELECT 1 FROM pg_database WHERE datname='fusionpanel'") != 1 ]]; then
    pg createdb -O fusionpanel fusionpanel
fi
manage() {
    systemd-run --quiet --wait --pipe --collect --uid=fusionpanel \
        --property=EnvironmentFile="$config" --working-directory="$release" \
        "$release/.venv/bin/python" manage.py "$@"
}
run_task "Check configuration" manage check
run_task "Check schema" manage makemigrations --check --dry-run
if ! manage migrate --check; then
    backup=/var/backups/fusionpanel/$(date -u +%Y%m%dT%H%M%SZ)
    install -d -m 0700 "$backup"
    cp "$config" "$backup/"
    pg pg_dump -Fc fusionpanel > "$backup/database.dump"
    detail Backup "$backup"
    run_task "Apply migrations" manage migrate --noinput
fi
manage migrate --check
done_line "Database is up to date"

step 5 "Administrator"
admins=$(pg psql -XAt -d fusionpanel -c "SELECT count(*) FROM accounts_paneluser WHERE is_superuser AND is_active")
if [[ $admins == 0 ]]; then
    notice "Create your sign-in. Passwords stay hidden as you type."
    systemd-run --quiet --wait --pty --collect --uid=fusionpanel \
        --property=EnvironmentFile="$config" --working-directory="$release" \
        "$release/.venv/bin/python" manage.py createsuperuser
    done_line "Administrator created"
else
    done_line "Existing administrator retained"
fi
step 6 "Panel service"

activate() {
    printf 'FUSION_DOMAIN=%s\nFUSION_REVISION=%s\nFUSION_CHANNEL=%s\n' \
        "$domain" "${1##*/}" "$channel" > /etc/fusionpanel/web.env
    ln -sfn "$1" "$base/current.new"
    mv -Tf "$base/current.new" "$base/current"
    install -m 0644 "$1/deploy/fusionpanel.service" "$unit"
    run_task "Load service configuration" systemctl daemon-reload
    run_task "Enable automatic startup" systemctl enable fusionpanel
    run_task "Start FusionPanel" systemctl restart fusionpanel
}
previous=$(readlink "$base/current" || true)
if [[ $previous != "$release" ]] ||
    ! grep -Fxq "FUSION_DOMAIN=$domain" /etc/fusionpanel/web.env ||
    ! systemctl is-active --quiet fusionpanel; then
    activate "$release"
fi
for _ in {1..20}; do
    if [[ $(curl -s --max-time 2 --unix-socket /run/fusionpanel/web.sock -o /dev/null -w '%{http_code}' http://localhost/api/v1/) == 403 ]]; then
        echo "$channel" > /etc/fusionpanel/channel
        done_line "API authentication check passed"
        step 7 "HTTPS and browser access"
        enable_web
        banner "Ready  ·  $((SECONDS-started))s"
        detail Browser "https://$domain/"
        detail Terminal "fusionpanel"
        printf '\n'
        exit 0
    fi
    sleep 1
done
echo "API check failed. Inspect journalctl -u fusionpanel." >&2
if [[ -n $previous && $previous != "$release" ]]; then
    echo "Restoring previous application release. Database migrations remain applied." >&2
    activate "$previous"
fi
exit 1
