#!/usr/bin/env bash
# Online, read-only backup of Afterglow storage (T6 F-1 two directories).
#
# Usage:
#   bash scripts/backup.sh [CONFIG_DIR] [UPLOAD_DIR] [OUTPUT_DIR]
# Defaults: ./config ./data ./backups
#
# Backwards-compatible legacy single-dir invocation:
#   bash scripts/backup.sh ./data ./backups
# (interprets ./data as both config and upload root, e.g. DATA_DIR-only deploy).
#
# Produces:
#   OUTPUT_DIR/afterglow-backup-YYYYMMDD-HHMMSS.tar.gz
#   OUTPUT_DIR/afterglow-backup-YYYYMMDD-HHMMSS.tar.gz.sha256
#
# The archive always contains:
#   layout.txt          backup layout manifest
#   config/             SQLite online backup + config files (afterglow.env, ...)
#   data/               uploads tree (originals, variants, partial chunks)
# Source data is only read; the service stays running.
set -euo pipefail

if [ "$#" -ge 3 ]; then
  CONFIG_DIR="$1"
  UPLOAD_DIR="$2"
  OUT_DIR="$3"
elif [ "$#" -eq 2 ]; then
  CONFIG_DIR="$1"
  UPLOAD_DIR="$1"
  OUT_DIR="$2"
else
  CONFIG_DIR="${1:-./config}"
  UPLOAD_DIR="${2:-./data}"
  OUT_DIR="${3:-./backups}"
fi

if [ ! -d "$CONFIG_DIR" ]; then
  echo "backup: config directory not found: $CONFIG_DIR" >&2
  exit 1
fi
if [ ! -d "$UPLOAD_DIR" ]; then
  echo "backup: upload directory not found: $UPLOAD_DIR" >&2
  exit 1
fi
DB_PATH="$CONFIG_DIR/afterglow.db"
if [ ! -f "$DB_PATH" ]; then
  echo "backup: database not found: $DB_PATH" >&2
  exit 1
fi

mkdir -p "$OUT_DIR"
umask 077

TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/afterglow-backup.XXXXXX")"
cleanup() {
  rm -rf "$TMP_DIR"
}
trap cleanup EXIT

mkdir -p "$TMP_DIR/config" "$TMP_DIR/data"

# 1) Consistent SQLite online backup. Prefer sqlite3 .backup; fall back to
#    Python's sqlite3 backup API when the CLI is unavailable.
if command -v sqlite3 >/dev/null 2>&1; then
  backup_target="$TMP_DIR/config/afterglow.db"
  if command -v cygpath >/dev/null 2>&1; then
    backup_target="$(cygpath -m "$backup_target")"
  fi
  sqlite3 "$DB_PATH" ".timeout 5000" ".backup '$backup_target'"
else
  PYTHON_BIN=""
  if command -v python3 >/dev/null 2>&1; then
    PYTHON_BIN="python3"
  elif command -v python >/dev/null 2>&1; then
    PYTHON_BIN="python"
  else
    echo "backup: neither sqlite3 nor python is available" >&2
    exit 1
  fi
  "$PYTHON_BIN" - "$DB_PATH" "$TMP_DIR/config/afterglow.db" <<'PY'
import sqlite3
import sys

source = sqlite3.connect(sys.argv[1], timeout=10)
target = sqlite3.connect(sys.argv[2])
with target:
    source.backup(target)
target.close()
source.close()
PY
fi

# 2) Copy config files other than the live database/sidecars (afterglow.env...).
for path in "$CONFIG_DIR"/* "$CONFIG_DIR"/.[!.]* "$CONFIG_DIR"/..?*; do
  [ -e "$path" ] || continue
  [ -d "$path" ] && continue
  base="$(basename "$path")"
  case "$base" in
    afterglow.db|afterglow.db-wal|afterglow.db-shm|afterglow.db-journal) continue ;;
  esac
  cp -p "$path" "$TMP_DIR/config/$base"
done

# 3) Copy uploads tree without touching the source. For the old single-dir
#    layout data_dir == config_dir, exclude the DB files from data/ so the
#    config/ and data/ trees stay unambiguous in the archive.
for path in "$UPLOAD_DIR"/.??* "$UPLOAD_DIR"/*; do
  [ -e "$path" ] || continue
  base="$(basename "$path")"
  case "$base" in
    .|..|afterglow.db|afterglow.db-wal|afterglow.db-shm|afterglow.db-journal) continue ;;
  esac
  cp -a "$path" "$TMP_DIR/data/"
done

# 4) Layout manifest.
if [ "$(cd "$CONFIG_DIR" && pwd -P)" = "$(cd "$UPLOAD_DIR" && pwd -P)" ]; then
  LAYOUT="single-dir"
else
  LAYOUT="split-dir"
fi
cat > "$TMP_DIR/layout.txt" <<EOF
format=afterglow-backup-v2
layout=$LAYOUT
config_tree=config
upload_tree=data
created_at_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)
EOF

# 5) Build a timestamped archive; avoid overwriting within the same second.
stamp="$(date -u +%Y%m%d-%H%M%S)"
base="afterglow-backup-$stamp"
suffix=1
while [ -e "$OUT_DIR/$base.tar.gz" ]; do
  base="afterglow-backup-$stamp-$suffix"
  suffix=$((suffix + 1))
done
archive="$OUT_DIR/$base.tar.gz"
staged_archive="$TMP_DIR/$base.tar.gz"
tar -czf "$staged_archive" -C "$TMP_DIR" layout.txt config data
mv "$staged_archive" "$archive"

# 6) Checksum (basename inside checksum file so it survives moving the pair).
if command -v sha256sum >/dev/null 2>&1; then
  (cd "$OUT_DIR" && sha256sum "$base.tar.gz" > "$base.tar.gz.sha256")
elif command -v shasum >/dev/null 2>&1; then
  (cd "$OUT_DIR" && shasum -a 256 "$base.tar.gz" > "$base.tar.gz.sha256")
else
  echo "backup: no sha256sum or shasum tool available" >&2
  exit 1
fi
chmod 600 "$archive" "$archive.sha256"

printf 'Backup written:\n  %s\n  %s\n' "$archive" "$archive.sha256"
