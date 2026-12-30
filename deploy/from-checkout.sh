#!/usr/bin/env bash
# Run as the operator so Git uses the operator's existing authentication.
set -euo pipefail
cd -- "$(dirname -- "$0")/.."
if (( EUID == 0 )); then
    echo "Run ./install.sh as a regular user with sudo access." >&2
    exit 1
fi
git fetch --no-tags origin refs/heads/main
revision=$(git rev-parse --verify 'FETCH_HEAD^{commit}')
if [[ $(git rev-parse HEAD) != "$revision" || -n $(git status --porcelain) ]]; then
    echo "Use a clean checkout matching origin/main. Push changes or pull --ff-only first." >&2
    exit 1
fi
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
umask 022
git archive "$revision" | tar -x -C "$stage"
echo "Installing FusionPanel $revision"
sudo bash "$stage/deploy/provision.sh" "$revision" development
