#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source deploy/terminal.sh
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
install_log=$tmp/log
{
    banner Setup
    step 2 "Ubuntu packages"
    run_task "Install packages" echo "package noise"
    rc=0
    run_task "Download" bash -c 'echo "failure details" >&2; exit 17' || rc=$?
    [[ $rc == 17 ]]
} > "$tmp/output" 2>&1
grep -qF '[2/7]  Ubuntu packages' "$tmp/output"
grep -qF 'Download failed (exit 17)' "$tmp/output"
grep -q 'package noise' "$install_log"
grep -q 'failure details' "$install_log"
if grep -Eq 'package noise|failure details|OK  Download' "$tmp/output"; then exit 1; fi
echo "Terminal checks passed"
