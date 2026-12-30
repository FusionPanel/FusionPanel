#!/usr/bin/env bash
# Gather input before package installation. Passwords are never exported.
server_ipv4() {
    ip -4 route get 192.0.2.1 2>/dev/null | awk '{for(i=1;i<NF;i++) if($i=="src"){print $(i+1);exit}}'
}

read_domain() {
    section "Panel setup"
    local address
    address=$(server_ipv4 || true)
    if [[ -n $address ]]; then
        notice "No panel address? Leave this blank and press Enter."
        notice "You’ll open the panel in your browser using $address."
        notice "Your browser will show a security warning because it can’t verify the panel’s certificate."
    fi
    while true; do
        ask "Panel address (example: panel.example.com)" domain || return 1
        domain=${domain,,}
        if [[ -z $domain ]]; then
            domain=$address
            if [[ -n $domain ]]; then
                break
            fi
            problem "Could not find the server’s IP address. Enter your panel address."
        elif [[ ! $domain =~ ^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$ || ${#domain} -gt 253 ]]; then
            problem "Enter only the address, like panel.example.com."
        elif ! getent ahosts "$domain" >/dev/null; then
            problem "Address not found. Check the spelling and try again."
        else
            break
        fi
    done
}

read_port() {
    local value=''
    while true; do
        ask "HTTPS port [$old_port]" value || return 1
        panel_port=${value:-$old_port}
        if [[ ! $panel_port =~ ^[1-9][0-9]{0,4}$ ]] || (( panel_port > 65535 || panel_port == 80 )); then
            problem "Use a port from 1 to 65535. Port 80 is reserved."
        elif port_busy "$panel_port"; then
            problem "Port $panel_port is already in use. Choose another."
        else
            break
        fi
    done
}

read_admin() {
    admin_name="" admin_secret=""
    local confirm
    section "Administrator"
    notice "Choose the username and password for your panel."
    while true; do
        ask "Username" admin_name || return 1
        [[ $admin_name =~ ^[[:alnum:]_][[:alnum:]_.@+-]{0,149}$ ]] && break
        problem "Start with a letter, number or underscore. Do not include spaces."
    done
    printf '\n'
    notice "Use at least 12 characters. Your password stays hidden."
    while true; do
        ask "Password" admin_secret hidden || return 1
        if (( ${#admin_secret} < 12 )) || [[ $admin_secret =~ ^[0-9]+$ || $admin_secret == "$admin_name" ]]; then
            problem "Choose a longer password with a mix of characters."
            continue
        fi
        ask "Confirm password" confirm hidden || return 1
        [[ $admin_secret == "$confirm" ]] && break
        problem "Passwords did not match. Try again."
    done
}

collect_setup() {
    local choice='' action=Install old_port=443
    unset admin_name admin_secret
    if [[ -f /etc/fusionpanel/domain ]]; then
        action=Update
        domain=$(cat /etc/fusionpanel/domain)
        if [[ -f /etc/fusionpanel/port ]]; then old_port=$(cat /etc/fusionpanel/port); fi
        panel_port=$old_port
    fi
    local mode=${1:-}
    if [[ $mode == settings || $mode == address || $mode == port ]]; then action=Change; fi
    while true; do
        if [[ $action != Update ]]; then
            if [[ $mode != port ]]; then read_domain; fi
            if [[ $mode != address ]]; then read_port; fi
        fi
        [[ $domain =~ ^[a-z0-9.-]+$ && $panel_port =~ ^[1-9][0-9]{0,4}$ ]] && (( panel_port <= 65535 )) || return 1
        cert_mode=dns
        if [[ $domain =~ ^[0-9.]+$ ]]; then cert_mode=ip; fi
        web_preflight
        panel_url="https://$domain"
        if [[ $panel_port != 443 ]]; then panel_url+=":$panel_port"; fi
        panel_url+=/
        if [[ ${admins:?} == 0 ]]; then read_admin; fi
        section "Review settings"
        detail Panel "$panel_url"
        if [[ -n ${admin_name:-} ]]; then detail Username "$admin_name"; fi
        detail Firewall Automatic
        if [[ $cert_mode == dns ]]; then
            detail Certificate "Let's Encrypt"
        else
            detail Certificate "Self-signed"
        fi
        if [[ ${channel:?} == development ]]; then notice "Development build for testing."; fi
        printf '\n'
        option 1 "$action FusionPanel"
        if [[ $action != Update ]]; then option 2 "Edit settings"; fi
        option 0 Cancel
        ask "Select an option" choice
        case $choice in
            1) return 0 ;;
            2) if [[ $action != Update ]]; then continue; fi ;;
            0|"") notice "Cancelled. No changes were made."; exit 0 ;;
        esac
        problem "Select one of the listed options."
    done
}
