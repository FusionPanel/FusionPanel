#!/usr/bin/env bash
# Gather input before package installation. Passwords are never exported.
read_domain() {
    section "Panel address"
    notice "Enter a domain that points to this server."
    notice "Example: panel.example.com"
    while true; do
        ask "Domain" domain || return 1
        domain=${domain,,}
        if [[ ! $domain =~ ^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$ || ${#domain} -gt 253 ]]; then
            problem "Enter the domain only, without https:// or a port."
        elif ! getent ahosts "$domain" >/dev/null; then
            problem "That domain could not be found. Check the spelling or DNS record."
        else
            break
        fi
    done
    while true; do
        ask "Certificate email (optional)" email || return 1
        [[ -z $email || $email =~ ^[^[:space:]@]+@[^[:space:]@]+\.[^[:space:]@]+$ ]] && break
        problem "Enter an email address or leave this blank."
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
    local answer action
    unset admin_name admin_secret email
    if [[ -f /etc/fusionpanel/domain ]]; then
        action=Update
        domain=$(cat /etc/fusionpanel/domain)
        [[ $domain =~ ^[a-z0-9.-]+$ ]] || { problem "Invalid saved domain."; return 1; }
    else
        action=Install
        read_domain
    fi
    if [[ ${admins:?} == 0 ]]; then read_admin; fi
    section "Ready to ${action,,}"
    detail Panel "https://$domain/"
    detail Sign-in "${admin_name:-Keep existing administrator}"
    if [[ $action == Install ]]; then
        notice "HTTPS requires ports 80 and 443."
        notice "Let's Encrypt terms: https://letsencrypt.org/repository/"
        ask "Accept the terms and install FusionPanel? [y/N]" answer
    else
        ask "Update FusionPanel? [y/N]" answer
    fi
    if [[ ! $answer =~ ^[Yy]([Ee][Ss])?$ ]]; then
        notice "Cancelled. No changes were made."
        exit 0
    fi
}
