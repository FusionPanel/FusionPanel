#!/usr/bin/env bash
# Sourced by provision.sh
read_domain() {
    if [[ -f /etc/fusionpanel/domain ]]; then
        domain=$(cat /etc/fusionpanel/domain)
    else
        local suggested
        suggested=$(hostname -f || true)
        printf "  Press Enter to use the suggested domain.\n"
        read -rp "  Domain [$suggested] > " domain
        domain=${domain:-$suggested}
    fi
    domain=${domain,,}
    if [[ ! $domain =~ ^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$ || ${#domain} -gt 253 ]]; then
        echo "Enter a DNS hostname without a scheme, path or port." >&2
        return 1
    fi
    if ! getent ahosts "$domain" >/dev/null; then
        echo "DNS lookup for $domain failed. Check its DNS record and try again." >&2
        return 1
    fi
    if [[ ! -f /etc/fusionpanel/domain ]]; then
        local answer
        printf "\n  Browser address   https://%s/\n  Required ports    80 and 443 (TCP)\n" "$domain"
        echo "  Let's Encrypt     https://letsencrypt.org/repository/"
        read -rp "  Accept the subscriber agreement and enable HTTPS? [y/N] > " answer
        [[ $answer == [Yy] ]] || exit 1
        read -rp "  Certificate email (optional) > " email
    fi
}

web_preflight() {
    if [[ ! -e /etc/nginx/conf.d/fusionpanel.conf ]] &&
        [[ -n $(ss -H -lnt '( sport = :80 or sport = :443 )') ]]; then
        echo "Another service uses port 80 or 443. No web configuration was changed." >&2
        exit 1
    fi
    firewall=open
    if command -v ufw >/dev/null && LC_ALL=C ufw status | grep -q '^Status: active'; then
        firewall=ufw
    else
        local rules
        rules=$(nft list ruleset)
        if [[ -n $rules ]]; then
            echo "An existing firewall policy needs review. No rules were changed." >&2
            exit 1
        fi
    fi
}

reload_site() {
    local site=/etc/nginx/conf.d/fusionpanel.conf
    local -a parts=("${release:?}/deploy/http.conf")
    if [[ $1 == https ]]; then parts+=("$release/deploy/https.conf"); fi
    if [[ -f $site ]]; then cp "$site" "$site.prev"; else rm -f "$site.prev"; fi
    sed "s/DOMAIN/$domain/g" "${parts[@]}" > "$site.new"
    mv "$site.new" "$site"
    if ! run_task "Validate Nginx" nginx -t || ! run_task "Reload Nginx" systemctl reload nginx; then
        if [[ -f $site.prev ]]; then mv "$site.prev" "$site"; else rm -f "$site"; fi
        echo "Nginx rejected the new configuration." >&2
        return 1
    fi
}

enable_web() {
    local cert=/etc/letsencrypt/live/fusionpanel/fullchain.pem
    install -d -m 0755 /var/lib/fusionpanel/acme
    install -m 0644 "$release/deploy/proxy.conf" /etc/nginx/fusionpanel-proxy.conf
    run_task "Start Nginx" systemctl enable --now nginx
    if [[ $firewall == ufw ]]; then
        ufw allow 80/tcp comment 'FusionPanel ACME'
        ufw allow 443/tcp comment 'FusionPanel HTTPS'
    fi
    if [[ ! -f $cert ]]; then
        reload_site http
        local -a contact=(--register-unsafely-without-email)
        if [[ -n ${email:-} ]]; then contact=(--email "$email"); fi
        if ! run_task "Request TLS certificate" certbot certonly --webroot -w /var/lib/fusionpanel/acme \
            --non-interactive --agree-tos "${contact[@]}" --cert-name fusionpanel -d "$domain"; then
            echo "Certificate request failed. Verify DNS (including IPv6) and port 80, then rerun the installer." >&2
            return 1
        fi
    fi
    LC_ALL=C openssl x509 -in "$cert" -noout -checkhost "$domain" | grep -q 'does match certificate'
    reload_site https
    install -d /etc/letsencrypt/renewal-hooks/deploy
    printf '#!/bin/sh\nnginx -t && systemctl reload nginx\n' > /etc/letsencrypt/renewal-hooks/deploy/fusionpanel
    chmod 0755 /etc/letsencrypt/renewal-hooks/deploy/fusionpanel
    run_task "Enable certificate renewal" systemctl enable --now certbot.timer
    notice "Checking the HTTPS login page…"
    curl -fsS --retry 4 --retry-all-errors --max-time 8 --resolve "$domain:443:127.0.0.1" \
        "https://$domain/login/" | grep 'name="password"' >/dev/null
    echo "$domain" > /etc/fusionpanel/domain
    install -m 0755 "$release/deploy/fusionpanel" /usr/local/bin/fusionpanel
    done_line "HTTPS login page verified"
}
