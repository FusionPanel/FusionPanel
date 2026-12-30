#!/usr/bin/env bash
set -euo pipefail
cd /
umask 077
backup_root=/var/backups/fusionpanel
mkdir -p "$backup_root"
exec 9>/run/fusionpanel-install.lock
flock -n 9 || { echo 'Another setup operation is running.'; exit 1; }
backup() {
    snapshot=$(mktemp -d "$backup_root/panel-$(date -u +%Y%m%d-%H%M%S)-XXXX")
    runuser -u postgres -- pg_dump -Fc fusionpanel > "$snapshot/database.dump"
    pg_restore --file=/dev/null "$snapshot/database.dump"
    tar -C /etc -czf "$snapshot/settings.tar.gz" fusionpanel
    echo "  Saved database and settings in $snapshot"
}
if [[ $1 == 99 ]]; then
    printf '  Remove the panel service and web address?\n  Database, certificates, system packages and backups will be kept.\n'
    if compgen -G '/etc/fusionpanel/services/*/settings.json' >/dev/null; then
        echo '  Uninstall each managed VPN service first.'
        exit 1
    fi
    read -rp "  Type UNINSTALL to continue > " choice
    [[ $choice == UNINSTALL ]] || exit 0
    backup
    systemctl disable --now fusionpanel
    mv /etc/nginx/conf.d/fusionpanel.conf "$snapshot/"
    if ! nginx -t || ! systemctl reload nginx; then
        mv "$snapshot/fusionpanel.conf" /etc/nginx/conf.d/
        systemctl enable --now fusionpanel
        exit 1
    fi
    mv /etc/systemd/system/fusionpanel.service "$snapshot/"
    systemctl daemon-reload
    mv /etc/fusionpanel "$snapshot/settings"
    mv /opt/fusionpanel "$snapshot/application"
    mv /usr/local/bin/fusionpanel "$snapshot/"
    echo '  Panel removed. Save the backup path above.'
    exit 0
fi
printf '  1. Back up database and panel settings\n  2. Restore panel database\n  0. Back\n'
read -rp '  Select an option > ' choice
case "$choice" in
    1) backup ;;
    2)
        shopt -s nullglob
        dumps=("$backup_root"/panel-*/database.dump)
        if (( ${#dumps[@]} == 0 )); then echo "  No snapshots yet."; exit 0; fi
        for i in "${!dumps[@]}"; do printf '  %d. %s\n' "$((i+1))" "${dumps[i]}"; done
        read -rp '  Choose snapshot number or 0 to cancel > ' number
        [[ $number =~ ^[1-9][0-9]{0,4}$ ]] && (( number <= ${#dumps[@]} )) || exit 0
        dump=${dumps[number-1]}
        read -rp '  Type RESTORE to replace the database and keep current settings > ' confirm
        [[ $confirm == RESTORE ]] || exit 0
        pg_restore --file=/dev/null "$dump"
        systemctl stop fusionpanel
        trap 'systemctl start fusionpanel' EXIT
        backup
        runuser -u postgres -- pg_restore --single-transaction --clean --if-exists --no-owner \
            --role=fusionpanel --dbname=fusionpanel < "$dump"
        echo '  Database restored.'
        ;;
esac
