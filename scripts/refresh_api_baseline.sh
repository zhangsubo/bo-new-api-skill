#!/usr/bin/env bash
# Fetch an immutable source snapshot, without changing any previous baseline.
set -euo pipefail
umask 077

if [[ $# -gt 1 ]]; then echo 'Usage: refresh_api_baseline.sh [ref]' >&2; exit 2; fi
repo="QuantumNous/new-api"
base="${NEWAPI_BASELINE_DIR:-/tmp/newapi-baseline}"
ref="${1:-main}"
if [[ "$ref" =~ ^[0-9a-f]{40}$ ]]; then
    sha="$ref"
else
    # Parse the complete response before downloading. A moving branch can
    # otherwise give the archive and its displayed revision different SHAs.
    encoded="$(python3 -c 'import sys, urllib.parse; print(urllib.parse.quote(sys.argv[1], safe=""))' "$ref")"
    sha="$(curl -fsSL --max-time 30 "https://api.github.com/repos/$repo/commits/$encoded" |
        python3 -c 'import json, sys; print(json.load(sys.stdin)["sha"])')"
fi
if [[ ! "$sha" =~ ^[0-9a-f]{40}$ ]]; then echo 'Invalid upstream commit' >&2; exit 1; fi

mkdir -p -- "$base"
base="$(cd -- "$base" && pwd -P)"
dest="$base/$sha"
if [[ -e "$dest" || -L "$dest" ]]; then
    echo "Destination already exists. Preserving $dest" >&2
    exit 1
fi
scratch="$(mktemp -d "$base/.download.XXXXXXXX")"
trap 'rm -rf -- "$scratch"' EXIT
archive="$scratch/source.tar.gz"
curl -fsSL --max-time 180 "https://codeload.github.com/$repo/tar.gz/$sha" -o "$archive"
tar -xzf "$archive" -C "$scratch"
tree="$scratch/new-api-$sha"
for file in router/api-router.go router/channel-router.go middleware/access_token_routes.go common/page_info.go; do
    if [[ ! -s "$tree/$file" ]]; then echo "Invalid archive, missing $file" >&2; exit 1; fi
done
# rename on the same filesystem never moves a tree *inside* a racing target.
python3 - "$tree" "$dest" <<'PYEOF'
import os
import sys
source, dest = sys.argv[1:]
if os.path.lexists(dest):
    sys.exit("Refusing to overwrite an existing snapshot")
os.rename(source, dest)
PYEOF
printf 'commit: %s\nsource: %s\n' "$sha" "$dest"
echo 'Compare snapshots using git diff --no-index as described in docs/03.'
