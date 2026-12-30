#!/usr/bin/env bash
# Usage: scripts/backup.sh [folder]
# Run from the project folder. Saves the signing key and the configuration in one file; docs/backup.md explains it.
set -euo pipefail
umask 077

target=${1:-backups}
files=(.env data/fdroid/keystore.p12)
for file in "${files[@]}"; do
  [ -r "$file" ] || {
    echo "backup.sh: $file is missing or cannot be read; run it from the project folder" >&2
    exit 1
  }
done
for file in config/apps.yaml data/fdroid/metadata; do
  [ ! -e "$file" ] || files+=("$file")
done

mkdir -p "$target"
backup=$target/fdroid-shelf-$(date +%Y%m%d-%H%M%S).tar.gz
tar -czf "$backup.part" "${files[@]}"
mv "$backup.part" "$backup"
echo "$backup"
echo "It contains the signing key and its password: keep it private, and on another device."
