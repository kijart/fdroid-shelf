#!/usr/bin/env bash
# Usage: tests/e2e.sh manual|github|signer|restore
# Tests IMAGE, or an image built from the working tree when it is not set.
# DOCKER sets the command to use: DOCKER=podman tests/e2e.sh manual
# The containers are removed at the end; the temporary folder is left for inspection.
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
docker=${DOCKER:-docker}
scenario=${1:?usage: tests/e2e.sh manual|github|signer|restore}
work=$(mktemp -d)
apks=$root/.cache/apks
calculator=https://github.com/FossifyOrg/Calculator/releases/download

KEYSTORE_PASS=$(openssl rand -hex 16)
WEB_PORT=$((20000 + RANDOM % 20000))
PUID=$(id -u)
PGID=$(id -g)
REPO_URL=http://127.0.0.1:$WEB_PORT/fdroid/repo
export KEYSTORE_PASS WEB_PORT PUID PGID REPO_URL BIND_ADDRESS=127.0.0.1

compose() {
  "$docker" compose --project-name "fdroid-shelf-e2e-$WEB_PORT" --project-directory "$work" \
    --file "$root/compose.yaml" --file "$work/image.yaml" "$@"
}

finish() {
  local code=$?
  [ "$code" -eq 0 ] || compose logs || true
  compose down --timeout 5 >/dev/null 2>&1 || true
  echo "Temporary folder: $work"
  exit "$code"
}
trap finish EXIT

fail() {
  echo "FAIL: $*" >&2
  exit 1
}

# download <url> <sha256>: prints the path of the cached file
download() {
  local file=$apks/${1##*/}
  mkdir -p "$apks"
  if [ ! -f "$file" ]; then
    curl -fsSL -o "$file.part" "$1"
    mv "$file.part" "$file"
  fi
  echo "$2  $file" | shasum -a 256 -c - >/dev/null || fail "unexpected checksum: $file"
  echo "$file"
}

status() {
  curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$WEB_PORT$1" || true
}

wait_for_index() {
  for _ in $(seq 120); do
    [ "$(status /fdroid/repo/entry.jar)" = 200 ] && return
    sleep 1
  done
  fail "the index is not served"
}

# versions <package>: version codes in the served index, in order
versions() {
  curl -fsS "$REPO_URL/index-v2.json" | compose exec -T fdroid python3 -c '
import json, sys
versions = json.load(sys.stdin)["packages"][sys.argv[1]]["versions"].values()
print(*sorted(v["manifest"]["versionCode"] for v in versions))' "$1"
}

# metadata <package> <expression over app>
metadata() {
  curl -fsS "$REPO_URL/index-v2.json" | compose exec -T fdroid python3 -c '
import json, sys
app = json.load(sys.stdin)["packages"][sys.argv[1]]["metadata"]
print(eval(sys.argv[2]))' "$1" "$2"
}

fingerprint() {
  compose exec -T fdroid \
    keytool -list -keystore /data/fdroid/keystore.p12 -storepass:env KEYSTORE_PASS | grep SHA-256
}

expect() {
  [ "$2" = "$3" ] || fail "$1: expected '$3', got '$2'"
  echo "ok: $1"
}

old_calculator() {
  download "$calculator/1.3.0/calculator-9-foss-release.apk" \
    42cdad7933094fcdaa1bf6d30f0220e05c78dedbb97d31e72e3b706bd8a6d40e
}

new_calculator() {
  download "$calculator/1.4.0/calculator-10-foss-release.apk" \
    7c5443c22d6d62c67dfe80df33ea9161ff0fa440f92590bcb45d7008b57613ed
}

manual() {
  local old new key
  old=$(old_calculator)
  new=$(new_calculator)

  cp "$old" "$work/data/apks/"
  compose up --detach
  wait_for_index
  expect "first version" "$(versions org.fossify.math)" 9
  key=$(fingerprint)

  cp "$new" "$work/data/apks/"
  compose exec -T fdroid fdroid-shelf update
  expect "both versions" "$(versions org.fossify.math)" "9 10"
  expect "empty drop folder" "$(ls "$work/data/apks")" ""
  expect "private keystore" "$(status /fdroid/keystore.p12)" 404
  expect "private configuration" "$(status /fdroid/config.yml)" 404
  compose exec -T fdroid fdroid-shelf healthcheck || fail "healthcheck"

  compose down --timeout 5
  compose up --detach
  wait_for_index
  expect "same key after a new start" "$(fingerprint)" "$key"
}

github() {
  cat >"$work/config/apps.yaml" <<'YAML'
apps:
  fossify-notes:
    github: FossifyOrg/Notes
  newpipe:
    github: TeamNewPipe/NewPipe
    apk: 'NewPipe_v[\d.]+\.apk'
YAML
  compose up --detach
  wait_for_index
  compose exec -T fdroid fdroid-shelf update
  [ -n "$(versions org.fossify.notes)" ] || fail "Fossify Notes is not in the index"
  [ -n "$(versions org.schabi.newpipe)" ] || fail "NewPipe is not in the index"
  expect "icon" "$(metadata org.fossify.notes 'bool(app["icon"]["en-US"]["name"])')" True
  expect "description" "$(metadata org.fossify.notes 'bool(app["description"]["en-US"])')" True

  mkdir -p "$work/data/fdroid/metadata/org.fossify.notes/en-US"
  echo "By hand" >"$work/data/fdroid/metadata/org.fossify.notes/en-US/short_description.txt"
  compose exec -T fdroid fdroid-shelf update
  expect "text by hand first" "$(metadata org.fossify.notes 'app["summary"]["en-US"].strip()')" "By hand"
  expect "one APK per app" "$(find "$work/data/fdroid/repo" -name '*.apk' | wc -l | tr -d ' ')" 2
}

signer() {
  local old new
  old=$(old_calculator)
  new=$(new_calculator)
  cp "$old" "$work/data/apks/"
  compose up --detach
  wait_for_index
  compose exec -T fdroid fdroid-shelf update

  cp "$new" "$work/data/apks/calculator.tmp"
  compose exec -T fdroid sh -euc '
    keytool -genkeypair -keystore /tmp/other.p12 -storetype PKCS12 -storepass:env KEYSTORE_PASS \
      -alias other -dname CN=other -keyalg RSA -keysize 2048 2>/dev/null
    apksigner sign --ks /tmp/other.p12 --ks-pass env:KEYSTORE_PASS --out /tmp/resigned.apk \
      /data/apks/calculator.tmp
    mv /tmp/resigned.apk /data/apks/resigned.apk'
  if compose exec -T fdroid fdroid-shelf update; then
    fail "an APK with another signer was not reported"
  fi
  expect "only the known signer" "$(versions org.fossify.math)" 9
  expect "rejected APK" "$(find "$work/data/fdroid/rejected" -name 'manual_resigned_*.apk' | wc -l | tr -d ' ')" 1

  # Accept it, as docs/backup.md explains.
  local file=$work/data/fdroid/metadata/org.fossify.math.yml known new_key
  known=$(sed -n 's/^AllowedAPKSigningKeys: //p' "$file")
  new_key=$(compose exec -T fdroid sh -c 'apksigner verify --print-certs /data/fdroid/rejected/*.apk' |
    sed -n 's/.*certificate SHA-256 digest: //p')
  sed "s/^AllowedAPKSigningKeys:.*/AllowedAPKSigningKeys: [$known, $new_key]/" "$file" >"$work/new.yml"
  cp "$work/new.yml" "$file"
  mv "$work"/data/fdroid/rejected/*.apk "$work/data/apks/"
  compose exec -T fdroid fdroid-shelf update
  expect "accepted signer" "$(versions org.fossify.math)" "9 10"
}

restore() {
  local apk key output
  apk=$(old_calculator)
  cp "$apk" "$work/data/apks/"
  compose up --detach
  wait_for_index
  key=$(fingerprint)
  echo "KEYSTORE_PASS=$KEYSTORE_PASS" >"$work/.env"
  echo "apps: {}" >"$work/config/apps.yaml"
  (cd "$work" && "$root/scripts/backup.sh" "$work/backups")
  compose down --timeout 5

  # A new server with nothing but the backup.
  mkdir "$work/lost"
  mv "$work/data" "$work/config" "$work/.env" "$work/lost/"
  mkdir -p "$work/config" "$work/data/apks" "$work/data/fdroid/repo"
  tar -xzf "$work"/backups/fdroid-shelf-*.tar.gz -C "$work"
  expect "same password" "$(cat "$work/.env")" "KEYSTORE_PASS=$KEYSTORE_PASS"
  expect "same apps" "$(cat "$work/config/apps.yaml")" "apps: {}"
  expect "same metadata" "$(ls "$work/data/fdroid/metadata")" "$(ls "$work/lost/data/fdroid/metadata")"
  expect "private backup" "$(find "$work/backups" -name '*.tar.gz' -perm 600 | wc -l | tr -d ' ')" 1
  cp "$apk" "$work/data/apks/"
  compose up --detach
  wait_for_index
  expect "same key after restoring it" "$(fingerprint)" "$key"
  expect "same app" "$(versions org.fossify.math)" 9
  compose down --timeout 5

  mv "$work/data/fdroid/keystore.p12" "$work/removed.p12"
  if output=$(compose run --rm -T fdroid 2>&1); then
    fail "it started without the key of an existing index"
  fi
  [[ $output == *"keystore.p12 is missing"* ]] || fail "the missing key is not explained: $output"
  [ ! -e "$work/data/fdroid/keystore.p12" ] || fail "a new key was created"
  echo "ok: no start without the key"
}

if [ -z "${IMAGE:-}" ]; then
  IMAGE="fdroid-shelf:e2e"
  "$docker" build --quiet --tag "$IMAGE" "$root"
fi
if "$docker" run --rm --entrypoint false "$IMAGE"; then
  fail "$docker hides the exit codes of the commands; set DOCKER to another one"
fi
mkdir -p "$work/config" "$work/data/apks" "$work/data/fdroid/repo"
cat >"$work/image.yaml" <<YAML
services:
  fdroid:
    build: !reset null
    image: $IMAGE
YAML

case $scenario in
  manual | github | signer | restore) "$scenario" ;;
  *) fail "unknown scenario: $scenario" ;;
esac
echo "PASS: $scenario"
