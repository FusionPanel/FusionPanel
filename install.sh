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
printf '\n  ///  FusionPanel   Release selection\n\n  Checking GitHub for updates...\n'
channel=auto
if [[ -f /etc/fusionpanel/channel ]]; then
    channel=$(cat /etc/fusionpanel/channel)
fi
if [[ $# == 2 && $1 == --channel ]]; then
    [[ $2 == stable || $2 == development ]] || exit 1
    channel=$2
elif (( $# )); then
    echo "Usage: install.sh [--channel stable|development]" >&2
    exit 1
fi
api=https://api.github.com/repos/FusionPanel/FusionPanel
fetch() { curl -fsSL --proto '=https' --proto-redir '=https' --retry 2 "$@"; }
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
if [[ $channel == auto || $channel == stable ]]; then
    status=$(curl -sSL --proto '=https' --proto-redir '=https' --retry 2 \
        -o "$stage/latest.json" -w '%{http_code}' "$api/releases/latest")
    case "$status" in
        200)
            channel=stable
            ref=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["tag_name"])' < "$stage/latest.json")
            [[ $ref =~ ^v?[0-9]+\.[0-9]+\.[0-9]+$ ]] || exit 1 ;;
        404)
            if [[ $channel == stable ]]; then
                echo "Stable release unavailable. Your channel was not changed." >&2
                exit 1
            fi
            # Distinguish an empty release history from an inaccessible repository.
            fetch "$api" -o "$stage/repository.json"
            printf '\n  No stable release yet. The development build is for testing.\n'
            read -rp "  Install the development build from main? [y/N] > " answer
            [[ $answer == [Yy] ]] || exit 1
            channel=development
            ref=main ;;
        *) echo "GitHub release lookup failed (HTTP $status)." >&2; exit 1 ;;
    esac
elif [[ $channel == development ]]; then
    ref=main
else
    echo "Unknown channel" >&2
    exit 1
fi
revision=$(fetch "$api/commits/$ref" | python3 -c 'import json,sys; print(json.load(sys.stdin)["sha"])')
[[ $revision =~ ^[0-9a-f]{40}$ ]] || exit 1
printf '  Downloading %s build %.8s...\n' "$channel" "$revision"
fetch "$api/tarball/$revision" -o "$stage/source.tar.gz"
mkdir "$stage/source"
tar -xzf "$stage/source.tar.gz" -C "$stage/source" --strip-components=1 --no-same-owner
bash "$stage/source/deploy/provision.sh" "$revision" "$channel"
