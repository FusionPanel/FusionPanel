#!/usr/bin/env bash
# Shared by the installer and the installed management command.
accent='' bright='' muted='' green='' red='' reset=''
if [[ -t 1 && ${TERM:-dumb} != dumb && -z ${NO_COLOR:-} ]]; then
    accent=$'\033[1;96m' bright=$'\033[1m' muted=$'\033[90m'
    green=$'\033[92m' red=$'\033[91m' reset=$'\033[0m'
fi
banner() {
    printf '\n  %s///%s  %sFusionPanel%s   %s%s%s\n' "$accent" "$reset" "$bright" "$reset" "$muted" "$1" "$reset"
}
detail() { printf '  %s%-12s%s %s\n' "$muted" "$1" "$reset" "$2"; }
notice() { printf '  %s%s%s\n' "$muted" "$1" "$reset"; }
problem() { printf '\n  %s!%s  %s\n' "$red" "$reset" "$1" >&2; }
step() {
    current_step=$2
    printf '\n  %s[%s/7]%s  %s%s%s\n' "$accent" "$1" "$reset" "$bright" "$current_step" "$reset"
}
done_line() { printf '  %sOK%s  %s\n' "$green" "$reset" "$1"; }

# Only noninteractive commands belong here. Keep password and contact prompts
# on the controlling terminal, outside the diagnostic log.
run_task() {
    local label=$1 started=$SECONDS rc=0 pid ticks=0 frames="|/-\\"
    shift
    printf '\n--- %s ---\n' "$label" >> "${install_log:?}"
    printf '      %s ...' "$label"
    # Keep the actual work in the foreground so terminal interrupts reach it.
    (
        while kill -0 "$$" 2>/dev/null; do
            if [[ -t 1 && ${TERM:-dumb} != dumb ]]; then
                printf '\r      %s ... %ss %s' "$label" "$((SECONDS-started))" "${frames:ticks%4:1}"
            elif (( ticks > 0 && ticks % 120 == 0 )); then
                printf '\n      %s ... %ss' "$label" "$((SECONDS-started))"
            fi
            sleep .25
            ticks=$((ticks+1))
        done
    ) &
    pid=$!
    "$@" >> "$install_log" 2>&1 </dev/null || rc=$?
    kill "$pid" 2>/dev/null || true
    wait "$pid" 2>/dev/null || true
    if [[ -t 1 && ${TERM:-dumb} != dumb ]]; then printf '\r\033[K'; else printf '\n'; fi
    if (( rc )); then
        problem "$label failed (exit $rc)."
        return "$rc"
    fi
    done_line "$label  ·  $((SECONDS-started))s"
}
