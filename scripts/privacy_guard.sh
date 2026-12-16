#!/usr/bin/env bash
# Privacy guard: fail if the repository leaks personal identifiers.
#
# Checks:
#   1. No email addresses in tracked files, except GitHub noreply
#      addresses and example.com placeholders.
#   2. No private key headers in tracked files.
#   3. Every commit author/committer email in history must be a
#      GitHub noreply address (users.noreply.github.com).
#
# Run locally before pushing, and in CI on every push / PR.
set -u

fail=0

# 1. Email addresses in tracked files (excluding this script, which
#    contains the pattern itself, and license files).
emails=$(git grep -InE '[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}' -- . \
  ':(exclude)scripts/privacy_guard.sh' \
  | grep -vE '@users\.noreply\.github\.com|@example\.com|@example\.org' || true)
if [ -n "$emails" ]; then
  echo "PRIVACY GUARD FAIL: email addresses found in tracked files:"
  echo "$emails"
  fail=1
fi

# 2. Private key headers.
keys=$(git grep -InE 'BEGIN [A-Z ]*PRIVATE KEY' -- . \
  ':(exclude)scripts/privacy_guard.sh' || true)
if [ -n "$keys" ]; then
  echo "PRIVACY GUARD FAIL: private key material found:"
  echo "$keys"
  fail=1
fi

# 3. Commit identities must all be GitHub noreply addresses.
bad_authors=$(git log --all --format='%ae %ce' \
  | tr ' ' '\n' | sort -u \
  | grep -vE '@users\.noreply\.github\.com$' || true)
if [ -n "$bad_authors" ]; then
  echo "PRIVACY GUARD FAIL: non-noreply commit identities in history:"
  echo "$bad_authors"
  fail=1
fi

if [ "$fail" -ne 0 ]; then
  exit 1
fi

echo "Privacy guard: OK"
