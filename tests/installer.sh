#!/usr/bin/env bash
# Exercise revision selection in isolation. Never invoke real sudo.
set -euo pipefail
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
mkdir "$tmp/bin"
cat > "$tmp/bin/sudo" <<'MOCK'
#!/usr/bin/env bash
set -eu
[[ $1 == bash && $2 == */deploy/fusionpanel && $3 == --source ]]
[[ ! -e $(dirname "$2")/../.env ]]
echo "$4" > "$RESULT"
MOCK
chmod +x "$tmp/bin/sudo"
export PATH="$tmp/bin:$PATH" RESULT="$tmp/result"
git init -q --bare -b main "$tmp/remote"
git init -q -b main "$tmp/source"
cp -R install.sh deploy .gitignore "$tmp/source/"
cd "$tmp/source"
git remote add origin "$tmp/remote"
commit() { git -c user.name=Test -c user.email=test@localhost commit -qm test; }
reject() {
    if ./install.sh 2>/dev/null || [[ -e $RESULT ]]; then
        echo "Unexpected deployment" >&2
        exit 1
    fi
}
git add .
commit
reject
git push -q origin main
touch .env
./install.sh
[[ $(cat "$RESULT") == "$(git rev-parse HEAD)" ]]
rm "$RESULT"
touch change
reject
git add change
commit
reject
echo "Installer revision checks passed"
