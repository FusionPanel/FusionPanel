#!/usr/bin/env bash
# Shared by setup and the installed management menu.
accent='' violet='' bright='' muted='' green='' red='' reset=''
if [[ -t 1 && ${TERM:-dumb} != dumb && -z ${NO_COLOR:-} ]]; then
    accent=$'\033[1;96m' violet=$'\033[1;95m' bright=$'\033[1m'
    muted=$'\033[2m' green=$'\033[1;92m' red=$'\033[1;91m' reset=$'\033[0m'
fi
banner() {
    printf '\n  %s◢%s◤  %sFusion%sPanel%s   %s%s%s\n' "$accent" "$violet" "$bright" "$accent" "$reset" "$violet" "$1" "$reset"
}
section() { printf '\n  %s◆%s  %s%s%s\n' "$violet" "$reset" "$bright" "$1" "$reset"; }
detail() { printf '     %s%-12s%s %s\n' "$muted" "$1" "$reset" "$2"; }
notice() { printf '     %s%s%s\n' "$muted" "$1" "$reset"; }
problem() { printf '\n  %s!%s  %s\n' "$red" "$reset" "$1" >&2; }
ask() {
    printf '     %s%s%s %s›%s ' "$bright" "$1" "$reset" "$accent" "$reset"
    if [[ ${3:-} == hidden ]]; then
        IFS= read -rs "$2" || return 1
        printf '\n'
    else
        IFS= read -r "$2"
    fi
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
    started=$SECONDS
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
        printf '  %s✓%s  %s\n' "$green" "$reset" "$current_step" >&3
        current_step=''
    fi
}
progress() {
    complete_step
    current_step=$1
    failure_hint=$2
    printf '\n--- %s ---\n' "$current_step"
    if [[ -t 3 && ${TERM:-dumb} != dumb ]]; then
        (
            frames='⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏'
            if [[ ${LANG:-} != *UTF* ]]; then frames='.-oO'; fi
            ticks=0
            while kill -0 "$$" 2>/dev/null; do
                printf '\r  %s%s%s  %s  %s%ss%s' "$accent" "${frames:ticks%${#frames}:1}" "$reset" \
                    "$current_step" "$muted" "$((SECONDS-started))" "$reset" >&3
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
        problem "Could not finish setup. ${failure_hint:-Please retry.}"
        detail Diagnostics "$install_log"
    fi
}
