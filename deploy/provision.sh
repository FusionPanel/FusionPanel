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
# shellcheck source=deploy/setup.sh
source "$source_dir/deploy/setup.sh"
pg() { runuser -u postgres -- "$@"; }
admins=0
if [[ -f /etc/fusionpanel/domain ]]; then
    banner "Update"
else
    banner "Setup"
fi
system_summary
if command -v psql >/dev/null; then
    if [[ $(pg psql -XAt -d postgres -c "SELECT 1 FROM pg_database WHERE datname='fusionpanel'" 2>/dev/null) == 1 ]] &&
       [[ $(pg psql -XAt -d fusionpanel -c "SELECT to_regclass('accounts_paneluser')" 2>/dev/null) == accounts_paneluser ]]; then
        admins=$(pg psql -XAt -d fusionpanel -c "SELECT count(*) FROM accounts_paneluser WHERE is_superuser AND is_active")
    elif [[ -f /etc/fusionpanel/domain ]]; then
        problem "Cannot reach the existing accounts. Check the database and retry."
        exit 1
    fi
fi
collect_setup "${3:-}"
section "Setting up FusionPanel"
install -d -m 0700 /var/log/fusionpanel
install_log=$(mktemp /var/log/fusionpanel/setup.XXXXXXXX)
start_progress
ownership() { python3 -I "$source_dir/deploy/ownership.py" "$@"; }
ownership init
progress "Preparing the server" "Check the server's internet connection and free space."
packages=(python3-venv postgresql curl nginx certbot openssl)
if ! dpkg-query -W -f='${db:Status-Status}\n' "${packages[@]}" 2>/dev/null | grep -cx installed | grep -qx "${#packages[@]}"; then
    progress "Updating the software list" "Check the internet connection and try again."
    apt-get update
    progress "Installing required software" "Check available disk space and try again." software
    if ! dpkg-query -W -f='${Status}' nginx 2>/dev/null | grep -q 'install ok installed'; then
        install -d -m 0755 /var/lib/fusionpanel
        touch /var/lib/fusionpanel/managed-nginx
    fi
    ownership install "${packages[@]}"
fi
progress "Setting up panel files" "Check available disk space and try again."
base=/opt/fusionpanel
config=/etc/fusionpanel/panel.env
unit=/etc/systemd/system/fusionpanel.service
install -d -m 0755 "$base/releases"
install -d -m 0700 /etc/fusionpanel /var/backups/fusionpanel
if ! id fusionpanel >/dev/null 2>&1; then
    useradd --system --user-group --home-dir /nonexistent --shell /usr/sbin/nologin fusionpanel
    ownership record users "$(id -u fusionpanel)"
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
if [[ ! -f $release/.ready || ${3:-} == repair ]]; then
    install -d -m 0755 "$release"
    if [[ ! $source_dir -ef $release ]]; then cp -R "$source_dir/." "$release/"; fi
    progress "Setting up Python" "Check available disk space and try again."
    python3 -m venv "$release/.venv"
    progress "Downloading panel software" "Check your internet connection and retry." packages
    "$release/.venv/bin/python" -u -m pip install --no-cache-dir --disable-pip-version-check --progress-bar off --only-binary=:all: -r "$release/requirements.txt"
    progress "Checking panel software" "Please retry setup."
    "$release/.venv/bin/python" -m pip check
    touch "$release/.ready"
fi
progress "Preparing your data" "Check the database service before trying again."
systemctl enable --now postgresql
if [[ $(pg psql -XAtc "SELECT 1 FROM pg_roles WHERE rolname='fusionpanel'") != 1 ]]; then
    pg createuser --no-superuser --no-createdb --no-createrole fusionpanel
    ownership record roles "$(pg psql -XAtc "SELECT oid FROM pg_roles WHERE rolname='fusionpanel'")"
fi
if [[ $(pg psql -XAtc "SELECT 1 FROM pg_database WHERE datname='fusionpanel'") != 1 ]]; then
    pg createdb -O fusionpanel fusionpanel
fi
manage() {
    systemd-run --quiet --wait --pipe --collect --uid=fusionpanel \
        --property=EnvironmentFile="$config" --working-directory="$release" \
        "$release/.venv/bin/python" manage.py "$@"
}
manage check
manage makemigrations --check --dry-run
if ! manage migrate --check; then
    backup=/var/backups/fusionpanel/$(date -u +%Y%m%dT%H%M%SZ)
    install -d -m 0700 "$backup"
    ownership record snapshots "${backup##*/}"
    cp "$config" "$backup/"
    pg pg_dump -Fc fusionpanel > "$backup/database.dump"
    detail Backup "$backup"
    manage migrate --noinput
fi
manage migrate --check

if [[ $admins == 0 ]]; then
    progress "Creating your administrator account" "Check the username and choose a strong, unique password."
    printf '%s\n%s\n' "$admin_name" "$admin_secret" | manage bootstrap_admin
    unset admin_secret
fi
progress "Starting FusionPanel" "The panel did not start. Check the setup log before retrying."

activate() {
    printf 'FUSION_DOMAIN=%s\nFUSION_REVISION=%s\nFUSION_CHANNEL=%s\n' \
        "$domain" "${1##*/}" "$channel" > /etc/fusionpanel/web.env
    printf 'FUSION_SERVER_IPV4=%s\n' "$(server_ipv4 || true)" >> /etc/fusionpanel/web.env
    ln -sfn "$1" "$base/current.new"
    mv -Tf "$base/current.new" "$base/current"
    install -m 0644 "$1/deploy/fusionpanel.service" "$unit"
    if [[ -f $1/deploy/fusionpanel-agent.socket ]]; then
        install -m 0644 "$1"/deploy/fusionpanel-agent{.socket,@.service} /etc/systemd/system/
        systemctl daemon-reload
        systemctl enable --now fusionpanel-agent.socket
    else
        # Rollback to a release without the status agent.
        if [[ -f /etc/systemd/system/fusionpanel-agent.socket ]]; then
            systemctl disable --now fusionpanel-agent.socket
            rm -f /etc/systemd/system/fusionpanel-agent{.socket,@.service}
        fi
        systemctl daemon-reload
    fi
    if [[ -f $1/deploy/fusionpanel-issue.socket ]]; then
        install -m 0644 "$1"/deploy/fusionpanel-issue{.socket,@.service} \
            "$1"/deploy/fusionpanel-openvpn@.{socket,service} /etc/systemd/system/
        systemctl daemon-reload
        systemctl enable --now fusionpanel-issue.socket fusionpanel-openvpn@{tcp,udp}.socket
    elif [[ -f /etc/systemd/system/fusionpanel-issue.socket ]]; then
        systemctl disable --now fusionpanel-issue.socket fusionpanel-openvpn@{tcp,udp}.socket
        rm -f /etc/systemd/system/fusionpanel-issue{.socket,@.service} \
            /etc/systemd/system/fusionpanel-openvpn@.{socket,service}
        systemctl daemon-reload
    fi
    if [[ -f $1/deploy/fusionpanel-access.service ]]; then
        install -m 0644 "$1/deploy/fusionpanel-access.service" /etc/systemd/system/
        systemctl daemon-reload
        systemctl enable fusionpanel-access
        systemctl restart fusionpanel-access
    elif [[ -f /etc/systemd/system/fusionpanel-access.service ]]; then
        systemctl disable --now fusionpanel-access
        rm -f /etc/systemd/system/fusionpanel-access.service
        systemctl daemon-reload
    fi
    systemctl enable fusionpanel
    systemctl restart fusionpanel
}
previous=$(readlink "$base/current" || true)
if [[ -f /etc/fusionpanel/web.env ]]; then cp /etc/fusionpanel/web.env /etc/fusionpanel/web.env.prev; fi
if [[ $previous != "$release" || ${3:-} == repair ]] ||
    ! grep -Fxq "FUSION_DOMAIN=$domain" /etc/fusionpanel/web.env ||
    ! systemctl is-active --quiet fusionpanel; then
    activate "$release"
fi
for _ in {1..20}; do
    if [[ $(curl -s --max-time 2 --unix-socket /run/fusionpanel/web.sock -o /dev/null -w '%{http_code}' http://localhost/api/v1/) == 403 ]]; then
        progress "Securing your panel" "Check the panel address and ports 80 and $panel_port."
        enable_web
        echo "$channel" > /etc/fusionpanel/channel
        complete_step
        trap - EXIT
        finish_progress
        banner "Ready"
        if [[ -n ${admin_name:-} ]]; then detail Username "$admin_name"; fi
        detail Browser "$panel_url"
        if [[ $cert_mode == ip ]]; then
            notice "Self-signed certificate. Compare this SHA-256 fingerprint before signing in."
            openssl x509 -in "$cert_dir/fullchain.pem" -noout -fingerprint -sha256
        fi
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
