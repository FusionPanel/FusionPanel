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
read_domain
web_preflight
packages=(python3-venv postgresql curl nginx certbot openssl)
if ! dpkg-query -W -f='${db:Status-Status}\n' "${packages[@]}" 2>/dev/null | grep -cx installed | grep -qx "${#packages[@]}"; then
    apt-get update
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "${packages[@]}"
fi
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
    python3 -m venv "$release/.venv"
    "$release/.venv/bin/python" -m pip install --disable-pip-version-check --only-binary=:all: -r "$release/requirements.txt"
    "$release/.venv/bin/python" -m pip check
    touch "$release/.ready"
fi
systemctl enable --now postgresql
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
manage check
manage makemigrations --check --dry-run
if ! manage migrate --check; then
    backup=/var/backups/fusionpanel/$(date -u +%Y%m%dT%H%M%SZ)
    install -d -m 0700 "$backup"
    cp "$config" "$backup/"
    pg pg_dump -Fc fusionpanel > "$backup/database.dump"
    echo "Pre-migration backup saved in $backup"
    manage migrate --noinput
fi
manage migrate --check

admins=$(pg psql -XAt -d fusionpanel -c "SELECT count(*) FROM accounts_paneluser WHERE is_superuser AND is_active")
if [[ $admins == 0 ]]; then
    echo "Create your first FusionPanel administrator."
    systemd-run --quiet --wait --pty --collect --uid=fusionpanel \
        --property=EnvironmentFile="$config" --working-directory="$release" \
        "$release/.venv/bin/python" manage.py createsuperuser
fi

activate() {
    printf 'FUSION_DOMAIN=%s\nFUSION_REVISION=%s\nFUSION_CHANNEL=%s\n' \
        "$domain" "${1##*/}" "$channel" > /etc/fusionpanel/web.env
    ln -sfn "$1" "$base/current.new"
    mv -Tf "$base/current.new" "$base/current"
    install -m 0644 "$1/deploy/fusionpanel.service" "$unit"
    systemctl daemon-reload
    systemctl enable fusionpanel
    systemctl restart fusionpanel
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
        echo "Verified FusionPanel $revision (anonymous API access denied)."
        enable_web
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
