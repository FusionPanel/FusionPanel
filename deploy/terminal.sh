#!/usr/bin/env bash
# Shared by setup and the installed management menu.
# Keep colors optional for redirected output, basic terminals and NO_COLOR.
accent='' violet='' bright='' muted='' green='' red='' gold='' blue='' reset=''
width=68
if [[ -t 1 ]]; then
    cols=$(tput cols 2>/dev/null || echo 80)
    if [[ $cols =~ ^[0-9]+$ ]] && (( cols > 0 && cols < 73 )); then width=$((cols-5)); fi
fi
if [[ -t 1 && ${TERM:-dumb} != dumb && -z ${NO_COLOR:-} ]]; then
    reset=$'\033[0m' bright=$'\033[1m' muted=$'\033[2m'
    accent=$'\033[1;96m' blue=$'\033[94m' violet=$'\033[1;95m'
    green=$'\033[92m' red=$'\033[91m' gold=$'\033[93m'
    if [[ $TERM == *256color* || ${COLORTERM:-} == truecolor ]]; then
        accent=$'\033[38;5;51m' blue=$'\033[38;5;75m' violet=$'\033[38;5;213m'
        green=$'\033[38;5;48m' red=$'\033[38;5;203m' gold=$'\033[38;5;221m'
    fi
fi
rule() {
    local line
    printf -v line '%*s' "$1" ''
    printf '%s' "${line// /─}"
}
banner() {
    local row
    printf '\n'
    if [[ -t 1 && $width -ge 66 && ${LC_ALL:-${LC_CTYPE:-${LANG:-}}} == *[Uu][Tt][Ff]* ]]; then
        printf '  %s╭%s╮%s\n' "$blue" "$(rule "$width")" "$reset"
        while IFS= read -r row; do
            printf '  %s│ %s%s%s%s%s%s%s%s%*s%s│%s\n' "$blue" \
                "$accent" "${row:0:18}" "$blue" "${row:18:18}" \
                "$violet" "${row:36:18}" "$gold" "${row:54}" \
                "$((width-1-${#row}))" '' "$blue" "$reset"
        done <<'LOGO'
█████ █   █  ████   ███  ███  █   █ ████   ███  █   █ █████ █
█     █   █ █        █  █   █ ██  █ █   █ █   █ ██  █ █     █
████  █   █  ███     █  █   █ █ █ █ ████  █████ █ █ █ ████  █
█     █   █     █    █  █   █ █  ██ █     █   █ █  ██ █     █
█      ███  ████    ███  ███  █   █ █     █   █ █   █ █████ █████
LOGO
        printf '  %s╰%s╯%s\n' "$blue" "$(rule "$width")" "$reset"
        printf '    %sVPN management%s  ·  %s%s%s\n' "$bright" "$reset" "$violet" "$1" "$reset"
    else
        printf '  %s◢%s◤  %sFusion%sPanel%s   %s%s%s\n' "$accent" "$violet" "$blue" "$accent" "$reset" "$violet" "$1" "$reset"
    fi
}
section() {
    local tail=$((width-${#1}-3))
    printf '\n  %s╭─ %s%s%s%s' "$blue" "$bright" "$accent" "$1" "$reset"
    if (( tail > 0 )); then printf ' %s%s╮%s' "$blue" "$(rule "$tail")" "$reset"; fi
    printf '\n'
}
detail() {
    local value=$bright
    if [[ $2 == https://* ]]; then value=$accent; fi
    if (( ${#2} + 18 > width + 4 )); then
        printf '  %s│%s  %s%s%s\n     %s%s%s\n' "$blue" "$reset" "$violet" "$1" "$reset" "$value" "$2" "$reset"
        return
    fi
    printf '  %s│%s  %s%-12s%s %s%s%s\n' "$blue" "$reset" "$violet" "$1" "$reset" "$value" "$2" "$reset"
}
notice() {
    local line
    while IFS= read -r line; do
        printf '  %s│%s  %s%s%s\n' "$blue" "$reset" "$bright" "$line" "$reset"
    done < <(fold -s -w "$((width>10 ? width-1 : 10))" <<< "$1")
}
option() { printf '  %s│%s  %s[%s]%s  %s\n' "$blue" "$reset" "$gold" "$1" "$reset" "$2"; }
problem() { printf '\n  %s✗%s  %s\n\n' "$red" "$reset" "$1" >&2; }
ask() {
    printf '\n  %s│%s  %s%s%s %s›%s ' "$blue" "$reset" "$bright" "$1" "$reset" "$gold" "$reset"
    if [[ ${3:-} == hidden ]]; then
        IFS= read -rs "$2" || return 1
        printf '\n'
    else
        IFS= read -r "$2"
    fi
}
confirm() {
    local reply=''
    ask "Are you sure? [y/N]" reply || return 1
    [[ ${reply,,} == y || ${reply,,} == yes ]]
}

system_summary() {
    section "Your server"
    detail System "${PRETTY_NAME:-Linux}  ·  $(uname -m)"
    detail Resources "$(nproc) vCPU  ·  $(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo) MiB RAM"
    detail Storage "$(df -h --output=avail / | awk 'NR==2 {print $1}') free"
}

# From here on, only FusionPanel status lines go to the terminal (fd 3).
# OS tools run in the foreground so Ctrl+C still reaches them.
start_progress() {
    exec 3>&1 4>&2 >>"${install_log:?}" 2>&1
    spinner_pid=''
    trap finish_progress EXIT
}
stop_spinner() {
    if [[ -n $spinner_pid ]]; then
        kill "$spinner_pid" 2>/dev/null || true
        wait "$spinner_pid" 2>/dev/null || true
        spinner_pid=''
        printf '\r\033[K' >&3
    fi
}
complete_step() {
    stop_spinner
    if [[ -n ${current_step:-} ]]; then
        printf '  %s✓%s  %s\n\n' "$green" "$reset" "$current_step" >&3
        current_step=''
    fi
}
# Only display our own labels. Never copy package output to the terminal.
software_status() {
    awk -F: '
        /^--- / { label="Checking required software"; percent="" }
        /^(dlstatus|pmstatus):/ && $3 ~ /^[0-9]+([.][0-9]+)?$/ && $3 <= 100 {
            label=($1 == "dlstatus" ? "Downloading software" : "Installing software")
            percent=" " int($3) "%"
            if ($1 == "pmstatus" && $3 >= 100) {
                label="Finishing setup"
                percent=""
            }
        }
        END { print label percent }
    ' "$install_log"
}
package_status() {
    awk '
        /^--- / { files=0; installing=0 }
        /^[[:space:]]*Downloading .*\.whl([[:space:]]|$)/ { files++ }
        /^Installing collected packages:/ { installing=1 }
        END {
            if (installing) print "Installing panel software"
            else if (files) print "Downloading file " files
            else print "Downloading panel software"
        }
    ' "$install_log"
}
progress() {
    complete_step
    local started=$SECONDS mode=${3:-}
    current_step=$1
    failure_hint=$2
    printf '\n--- %s ---\n' "$current_step"
    if [[ -t 3 && ${TERM:-dumb} != dumb ]]; then
        (
            frames='⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏'
            if [[ ${LANG:-} != *UTF* ]]; then frames='.-oO'; fi
            status=$current_step
            ticks=0
            while kill -0 "$$" 2>/dev/null; do
                if (( ticks % 5 == 0 )); then
                    case $mode in
                        packages) status=$(package_status) ;;
                        software) status=$(software_status) ;;
                    esac
                fi
                printf '\r\033[K  %s%s%s  %s  %s%ss%s' "$gold" "${frames:ticks%${#frames}:1}" "$reset" \
                    "$status" "$muted" "$((SECONDS-started))" "$reset" >&3
                sleep .15
                ticks=$((ticks+1))
            done
        ) &
        spinner_pid=$!
    else
        printf '     %s...\n' "$current_step" >&3
    fi
}
# shellcheck disable=SC2329
finish_progress() {
    local rc=$?
    stop_spinner
    exec 1>&3 2>&4 3>&- 4>&-
    if (( rc )); then
        if [[ -n ${rollback_site:-} ]]; then
            if [[ -f $rollback_site.prev ]]; then mv "$rollback_site.prev" "$rollback_site"; else rm -f "$rollback_site"; fi
            if [[ -f /etc/fusionpanel/web.env.prev ]]; then
                cp /etc/fusionpanel/web.env.prev /etc/fusionpanel/web.env
                systemctl restart fusionpanel || problem "Panel restart failed."
            fi
            if ! nginx -t || ! systemctl reload nginx; then problem "Check the web server configuration."; fi
        fi
        problem "Could not finish setup. ${failure_hint:-Please retry.}"
        detail Diagnostics "$install_log"
    fi
}
