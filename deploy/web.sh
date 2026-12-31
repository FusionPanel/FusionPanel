#!/usr/bin/env bash
# Only accept the unmodified Ubuntu default site, never a custom virtual host.
default_nginx_only() {
    local changes
    [[ /etc/nginx/sites-enabled/default -ef /etc/nginx/sites-available/default ]] || return 1
    changes=$(dpkg --verify nginx-common 2>&1) || return 1
    [[ -z $changes ]] || return 1
    nginx -T 2>/dev/null | awk '
        /^# configuration file / {
            if ($4 == "/etc/nginx/sites-enabled/default:") found=1
            else if ($4 != "/etc/nginx/nginx.conf:" && $4 != "/etc/nginx/mime.types:") other=1
        }
        END {exit !(found && !other)}'
}

# Earlier builds installed Nginx before the ownership marker was introduced.
legacy_panel_nginx() {
    [[ -d /var/lib/fusionpanel/acme && -f /etc/nginx/conf.d/fusionpanel.conf.prev &&
       ! -f /etc/nginx/conf.d/fusionpanel.conf && -r /var/log/apt/history.log ]] || return 1
    awk '
        /^Commandline:/ {panel=($0 == "Commandline: apt-get install -y --no-install-recommends python3-venv postgresql curl nginx certbot openssl")}
        /^Install: / && /[ ,]nginx:/ {ours=panel}
        END {exit !ours}' /var/log/apt/history.log
}

port_busy() {
    local listeners
    listeners=$(ss -H -lntp "sport = :$1") || return 0
    [[ -n $listeners ]] || return 1
    if grep -qv '"nginx",' <<< "$listeners"; then return 0; fi
    if [[ -f /etc/nginx/conf.d/fusionpanel.conf && ( $1 == 80 || $1 == "${old_port:-443}" ) ]]; then
        return 1
    fi
    if [[ $1 == 80 ]] && default_nginx_only; then return 1; fi
    return 0
}

web_preflight() {
    if port_busy 80 || port_busy "${panel_port:-443}"; then
        problem "Another service uses a required web port. No configuration changed."
        return 1
    fi
    check_firewall
}
check_firewall() {
    firewall=open
    if command -v ufw >/dev/null && LC_ALL=C ufw status | grep -q '^Status: active'; then
        firewall=ufw
    else
        local rules
        rules=$(nft list tables) || return 1
        if [[ -f /run/fusionpanel-ov-network/state ]]; then
            rules=$(sed '/^table inet fp_openvpn$/d' <<< "$rules")
        fi
        if [[ -n $rules ]]; then
            problem "Existing firewall policy needs review. No rules were changed."
            return 1
        fi
    fi
}

render_site() {
    local -a parts=("${release:?}/deploy/http.conf")
    if [[ $1 == https ]]; then parts+=("$release/deploy/https.conf"); fi
    local authority=${domain:?}
    if [[ $panel_port != 443 ]]; then authority+=":$panel_port"; fi
    sed "s/AUTHORITY/$authority/g;s/DOMAIN/$domain/g;s/PORT/$panel_port/g;s|CERTDIR|$cert_dir|g" "${parts[@]}"
}

reload_site() {
    render_site "$1" > "$site.new"
    mv "$site.new" "$site"
    nginx -t
    systemctl reload nginx
}

issue_certificate() {
    if [[ ${cert_mode:?} == ip ]]; then
        cert_dir=/etc/fusionpanel/ip-$domain
        install -d -m 0700 "$cert_dir"
        if [[ ! -s $cert_dir/fullchain.pem ]] || ! openssl x509 -in "$cert_dir/fullchain.pem" -checkend 86400 -noout; then
            openssl req -x509 -newkey rsa:3072 -nodes -days 365 -subj "/CN=$domain" \
                -addext "subjectAltName=IP:$domain" -keyout "$cert_dir/privkey.pem" -out "$cert_dir/fullchain.pem"
        fi
        return
    fi
    cert_dir=/etc/letsencrypt/live/fusionpanel
    if [[ ! -f $cert_dir/fullchain.pem ]] || ! openssl x509 -in "$cert_dir/fullchain.pem" -noout -checkhost "$domain" | grep -q 'does match certificate'; then
        cert_dir=/etc/letsencrypt/live/fusionpanel-$domain
        if [[ ! -e /etc/letsencrypt/renewal/fusionpanel-$domain.conf ]]; then
            ownership record certificates "fusionpanel-$domain"
        fi
        reload_site http
        certbot certonly --webroot -w /var/lib/fusionpanel/acme --non-interactive --agree-tos \
            --register-unsafely-without-email --keep-until-expiring --cert-name "fusionpanel-$domain" -d "$domain"
    fi
    install -d /etc/letsencrypt/renewal-hooks/deploy
    printf '#!/bin/sh\nnginx -t && systemctl reload nginx\n' > /etc/letsencrypt/renewal-hooks/deploy/fusionpanel
    chmod 0755 /etc/letsencrypt/renewal-hooks/deploy/fusionpanel
    systemctl enable --now certbot.timer
}

enable_web() {
    local site=/etc/nginx/conf.d/fusionpanel.conf
    local -a trust=()
    local previous_port=443
    if [[ -f /etc/fusionpanel/port ]]; then previous_port=$(cat /etc/fusionpanel/port); fi
    if legacy_panel_nginx && default_nginx_only; then
        touch /var/lib/fusionpanel/managed-nginx
    fi
    install -d -m 0755 /var/lib/fusionpanel/acme
    install -m 0644 "$release/deploy/proxy.conf" /etc/nginx/fusionpanel-proxy.conf
    systemctl enable --now nginx
    if [[ $firewall == ufw ]]; then
        ownership allow 80
        ownership allow "$panel_port"
    fi
    if [[ -f $site ]]; then cp "$site" "$site.prev"; else rm -f "$site.prev"; fi
    # shellcheck disable=SC2034 # read in the EXIT trap
    rollback_site=$site
    issue_certificate
    reload_site https
    progress "Checking browser access" "The sign-in page did not respond over HTTPS."
    if [[ ${cert_mode:?} == ip ]]; then trust=(--cacert "$cert_dir/fullchain.pem"); fi
    curl -fsS --retry 4 --retry-all-errors --max-time 8 "${trust[@]}" --noproxy '*' \
        --connect-to "$domain:$panel_port:127.0.0.1:$panel_port" "${panel_url:?}login/" | grep 'name="password"' >/dev/null
    if [[ $firewall == ufw && $previous_port != "$panel_port" ]]; then
        ownership close "$previous_port"
    fi
    echo "$domain" > /etc/fusionpanel/domain
    echo "$panel_port" > /etc/fusionpanel/port
    install -m 0755 "$release/deploy/fusionpanel" /usr/local/bin/fusionpanel
    unset rollback_site
}
