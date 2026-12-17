#!/usr/bin/env bash
# Online, read-only backup of an Afterglow data directory.
#
# Usage:
#   bash scripts/backup.sh [DATA_DIR] [OUTPUT_DIR]
# Defaults: ./data ./backups
#
# Produces:
#   OUTPUT_DIR/afterglow-backup-YYYYMMDD-HHMMSS.tar.gz
#   OUTPUT_DIR/afterglow-backup-YYYYMMDD-HHMMSS.tar.gz.sha256
#
# The service does not need to be stopped. The SQLite database is read
# through SQLite's online backup API/command, then originals and published
# variants are copied into a staging directory and archived. Source data
# is only read, never modified or deleted.
set -euo pipefail

DATA_DIR="${1:-./data}"
OUT_DIR="${2:-./backups}"
DB_PATH="$DATA_DIR/afterglow.db"

if [ ! -d "$DATA_DIR" ]; then
  echo "backup: data directory not found: $DATA_DIR" >&2
  exit 1
fi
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

mkdir -p "$TMP_DIR/events"

# 1) Consistent SQLite online backup. Prefer sqlite3 .backup; fall back to
#    Python's sqlite3 backup API when the CLI is unavailable.
if command -v sqlite3 >/dev/null 2>&1; then
  backup_target="$TMP_DIR/afterglow.db"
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
  "$PYTHON_BIN" - "$DB_PATH" "$TMP_DIR/afterglow.db" <<'PY'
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

# 2) Copy originals and published variants without touching the source.
if [ -d "$DATA_DIR/events" ]; then
  cp -a "$DATA_DIR/events/." "$TMP_DIR/events/"
fi

# 3) Build a timestamped archive; avoid overwriting within the same second.
stamp="$(date -u +%Y%m%d-%H%M%S)"
base="afterglow-backup-$stamp"
suffix=1
while [ -e "$OUT_DIR/$base.tar.gz" ]; do
  base="afterglow-backup-$stamp-$suffix"
  suffix=$((suffix + 1))
done
archive="$OUT_DIR/$base.tar.gz"
staged_archive="$TMP_DIR/$base.tar.gz"
tar -czf "$staged_archive" -C "$TMP_DIR" afterglow.db events
mv "$staged_archive" "$archive"

# 4) Checksum (basename inside checksum file so it survives moving the pair).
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
