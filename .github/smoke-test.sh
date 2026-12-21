#!/bin/sh
# Check that an installed copy of trending-new works from end to end: it starts, fetches live
# pages with the certificates it brings along, records what it shows, and finds it again.
# It uses a history of its own.
#
# Usage: sh .github/smoke-test.sh path/to/trending-new
set -eu

tool=$1
XDG_DATA_HOME=$(mktemp -d "${TMPDIR:-/tmp}/trending-new.XXXXXX")
export XDG_DATA_HOME
trap 'rm -rf "$XDG_DATA_HOME"' EXIT

"$tool" --version

# GitHub can be out of reach for a moment, so a failed check is repeated.
attempt=1
until "$tool" --source github --limit 3; do
  if [ "$attempt" -eq 3 ]; then
    echo "No page could be fetched in $attempt attempts." >&2
    exit 1
  fi
  attempt=$((attempt + 1))
  sleep 30
done

"$tool" history
"$tool" history --json | grep '"identifier"'
