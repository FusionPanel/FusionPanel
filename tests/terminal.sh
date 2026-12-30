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
