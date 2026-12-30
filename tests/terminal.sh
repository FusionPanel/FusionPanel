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

# Simulate pip messages on a real terminal. Metadata is not a package download.
cat > "$tmp/download.sh" <<'MOCK'
set -eu
source deploy/terminal.sh
install_log=$1
start_progress
progress "Downloading panel software" "Retry." packages
echo "  Downloading first.whl.metadata (1 kB)"
echo "Downloading first.whl (1 MB)"
echo "Downloading second.whl (2 MB)"
sleep 1.6
echo "Installing collected packages: first, second"
sleep 1.6
complete_step
MOCK
TERM=xterm LANG=C.UTF-8 script -qec "bash '$tmp/download.sh' '$tmp/download.log'" /dev/null > "$tmp/screen"
grep -q 'Downloading file 2' "$tmp/screen"
grep -q 'Installing panel software' "$tmp/screen"
if grep -Eq 'first.whl|Downloading file 3|Installing collected' "$tmp/screen"; then exit 1; fi
echo "Live download checks passed"

cat > "$tmp/software.sh" <<'MOCK'
set -eu
source deploy/terminal.sh
install_log=$1
start_progress
progress "Installing required software" "Retry." software
echo 'dlstatus:1:33.7500:Retrieving private-package'
sleep 1.6
echo 'pmstatus:private-package:62.4000:Unpacking private-package'
sleep 1.6
echo 'pmstatus:dpkg-exec:100.0000:Running dpkg'
sleep 1.6
complete_step
MOCK
TERM=xterm LANG=C.UTF-8 script -qec "bash '$tmp/software.sh' '$tmp/software.log'" /dev/null > "$tmp/screen"
grep -q 'Downloading software 33%' "$tmp/screen"
grep -q 'Installing software 62%' "$tmp/screen"
grep -q 'Finishing setup' "$tmp/screen"
grep -q '✓  Installing required software' "$tmp/screen"
if grep -Eq 'private-package|dpkg|pmstatus|dlstatus' "$tmp/screen"; then exit 1; fi
echo "Required software progress checks passed"

TERM=xterm NO_COLOR='' script -qec \
    "bash -c 'source deploy/terminal.sh; notice Important'" /dev/null > "$tmp/notice"
grep -Fq $'\033[1mImportant' "$tmp/notice"
echo "Notice brightness checks passed"
