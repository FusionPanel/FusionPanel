#!/usr/bin/env bash
# Test the standalone bootstrap without root, GitHub or any system changes.
set -eu
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
sed -e 's/if (( EUID != 0 )); then/if false; then/' \
    -e "s|/etc/fusionpanel/channel|$tmp/channel|g" install.sh > "$tmp/install.sh"
cd "$tmp"
export PATH="$tmp:$PATH" fixture="$tmp"
mkdir -p repo/deploy
# shellcheck disable=SC2016
echo 'echo "$1 $2" > "$fixture/result"' > repo/deploy/provision.sh
tar czf repo.tar.gz repo
cat > curl <<'MOCK'
#!/usr/bin/env bash
set -eu
while (( $# )); do
    case $1 in
        -o) shift; output=$1 ;;
        https:*) url=$1 ;;
    esac
    shift
done
case $url in
    */releases/latest) echo '{"tag_name":"v1.0.0"}' > "$output"; echo "$status" ;;
    */FusionPanel) echo '{}' > "$output" ;;
    */commits/main) echo '{"sha":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}' ;;
    */commits/v1.0.0) echo '{"sha":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}' ;;
    */tarball/*) cp repo.tar.gz "$output" ;;
    *) exit 1 ;;
esac
MOCK
chmod +x curl
export status=404
if bash install.sh <<< n; then exit 1; fi
[[ ! -f result ]]
bash install.sh <<< y
grep -qx 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa development' result
rm result
echo stable > channel
if bash install.sh <<< y; then exit 1; fi
[[ ! -f result ]]
status=200
bash install.sh
grep -qx 'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb stable' result
echo "Standalone bootstrap checks passed"
