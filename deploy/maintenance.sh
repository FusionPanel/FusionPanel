#!/usr/bin/env bash
set -euo pipefail
# shellcheck source=deploy/terminal.sh
source "$(dirname "$0")/terminal.sh"
# shellcheck source=deploy/web.sh
source "$(dirname "$0")/web.sh"
cd /
umask 077
backup_root=/var/backups/fusionpanel
exec 9>/run/fusionpanel-install.lock
flock -n 9 || { problem "Setup is already running."; exit 1; }

backup() {
    mkdir -p "$backup_root"
    snapshot=$(mktemp -d "$backup_root/panel-$(date -u +%Y%m%d-%H%M%S)-XXXX")
    runuser -u postgres -- pg_dump -Fc fusionpanel > "$snapshot/database.dump"
    pg_restore --file=/dev/null "$snapshot/database.dump"
    tar -C /etc -czf "$snapshot/settings.tar.gz" fusionpanel
    printf '\n  Backup saved in %s\n\n' "$snapshot"
}

uninstall() {
    if compgen -G '/etc/fusionpanel/services/*/settings.json' >/dev/null; then
        problem "Remove your VPN services first. Use options 1, 2 or 3."
        return 1
    fi
    confirm || { notice "Cancelled."; return 0; }

    # Check the application schema and owner before stopping anything.
    local owned site=/etc/nginx/conf.d/fusionpanel.conf
    owned=$(runuser -u postgres -- psql -XAt -d fusionpanel -c "
        SELECT 1 FROM pg_database
        WHERE datname = current_database() AND pg_get_userbyid(datdba) = 'fusionpanel'
          AND to_regclass('public.accounts_paneluser') IS NOT NULL")
    if [[ $owned != 1 || ! -f /etc/fusionpanel/panel.env || ! -f $site ]]; then
        problem "Could not verify the installation. Nothing was deleted."
        return 1
    fi

    printf '\n  Removing FusionPanel…\n'
    mv "$site" "$site.removing"
    if ! nginx -t -q || ! systemctl reload nginx || ! systemctl stop fusionpanel ||
       ! runuser -u fusionpanel -- dropdb --maintenance-db=postgres fusionpanel; then
        mv "$site.removing" "$site"
        systemctl reload nginx
        systemctl start fusionpanel
        problem "Could not remove FusionPanel. The database was kept."
        return 1
    fi
    if [[ -f /var/lib/fusionpanel/managed-nginx ]] && default_nginx_only; then
        systemctl disable --now --quiet nginx
    fi
    rm -f -- /var/lib/fusionpanel/managed-nginx
    rmdir /var/lib/fusionpanel/acme /var/lib/fusionpanel 2>/dev/null || true
    systemctl disable --quiet fusionpanel
    rm -f -- "$site.removing" "$site.prev" /etc/nginx/fusionpanel-proxy.conf \
        /etc/systemd/system/fusionpanel.service /usr/local/bin/fusionpanel \
        /etc/letsencrypt/renewal-hooks/deploy/fusionpanel
    systemctl daemon-reload
    rm -rf --one-file-system -- /opt/fusionpanel /etc/fusionpanel
    printf '\n  FusionPanel removed.\n\n'
}

if [[ $1 == 99 ]]; then
    uninstall
    exit 0
fi
section "Backup and restore"
option 1 "Create a backup"
option 2 "Restore the database"
option 0 Back
choice=''
ask "Select an option" choice
case "$choice" in
    1) backup ;;
    2)
        shopt -s nullglob
        dumps=("$backup_root"/panel-*/database.dump)
        if (( ${#dumps[@]} == 0 )); then notice "No backups yet."; exit 0; fi
        section "Choose a backup"
        for i in "${!dumps[@]}"; do
            option "$((i+1))" "$(date -r "${dumps[i]}" '+%Y-%m-%d  %H:%M:%S')"
        done
        option 0 Back
        number=''
        ask "Backup number" number
        [[ $number =~ ^[1-9][0-9]{0,4}$ ]] && (( number <= ${#dumps[@]} )) || exit 0
        dump=${dumps[number-1]}
        printf '\n  This replaces your panel data. Your settings stay the same.\n'
        confirm || { notice "Cancelled."; exit 0; }
        pg_restore --file=/dev/null "$dump"
        systemctl stop fusionpanel
        trap 'systemctl start fusionpanel' EXIT
        backup
        runuser -u postgres -- pg_restore --single-transaction --clean --if-exists --no-owner \
            --role=fusionpanel --dbname=fusionpanel < "$dump"
        printf '\n  Database restored.\n\n'
        ;;
esac
