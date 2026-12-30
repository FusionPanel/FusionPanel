#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source deploy/terminal.sh
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
install_log=$tmp/log
(
    banner Setup
    system_summary
    start_progress
    progress "Preparing the server" "Please retry."
    echo "package noise"
    progress "Downloading" "Check your connection."
    echo "failure details" >&2
    exit 17
) > "$tmp/output" 2>&1 || rc=$?
[[ $rc == 17 ]]
grep -qF '✓  Preparing the server' "$tmp/output"
grep -qF 'Check your connection.' "$tmp/output"
grep -q 'package noise' "$install_log"
grep -q 'failure details' "$install_log"
if grep -Eq 'package noise|failure details|✓  Downloading' "$tmp/output"; then exit 1; fi
echo "Terminal checks passed"

# Exercise the real terminal branch, including the compact SSH layout.
for cols in 40 60 71 80; do
    TERM=xterm-256color LANG=C.UTF-8 NO_COLOR=1 script -qec \
        "stty cols $cols; bash -c 'source deploy/terminal.sh; banner Setup; section Server'" \
        /dev/null > "$tmp/banner"
    if grep -q $'\033' "$tmp/banner"; then exit 1; fi
    if (( cols < 71 )); then
        grep -q 'FusionPanel' "$tmp/banner"
    else
        grep -q '█████' "$tmp/banner"
    fi
    python3 -c 'import sys; assert all(len(line.rstrip()) < int(sys.argv[1]) for line in open(sys.argv[2]))' "$cols" "$tmp/banner"
done
echo "Terminal width checks passed"
