#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
if (( EUID != 0 )); then
    if [[ -d .git && -f deploy/from-checkout.sh ]]; then
        exec bash deploy/from-checkout.sh
    fi
    exec sudo bash ./install.sh "$@"
fi

# Public bootstrap. A private development checkout uses the operator's SSH key.
channel=stable
if [[ -f /etc/fusionpanel/channel ]]; then
    channel=$(cat /etc/fusionpanel/channel)
fi
if [[ $# == 2 && $1 == --channel ]]; then
    channel=$2
elif (( $# )); then
    echo "Usage: install.sh [--channel stable|development]" >&2
    exit 1
fi
api=https://api.github.com/repos/FusionPanel/FusionPanel
fetch() { curl -fsSL --proto '=https' --proto-redir '=https' --retry 2 "$@"; }
case "$channel" in
    stable)
        tag=$(fetch "$api/releases/latest" | python3 -c 'import json,sys; print(json.load(sys.stdin)["tag_name"])')
        [[ $tag =~ ^v?[0-9]+\.[0-9]+\.[0-9]+$ ]] || exit 1
        ref="$tag" ;;
    development) ref=main ;;
    *) echo "Unknown channel" >&2; exit 1 ;;
esac
revision=$(fetch "$api/commits/$ref" | python3 -c 'import json,sys; print(json.load(sys.stdin)["sha"])')
[[ $revision =~ ^[0-9a-f]{40}$ ]] || exit 1
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
fetch "$api/tarball/$revision" -o "$stage/source.tar.gz"
mkdir "$stage/source"
tar -xzf "$stage/source.tar.gz" -C "$stage/source" --strip-components=1 --no-same-owner
bash "$stage/source/deploy/provision.sh" "$revision" "$channel"
