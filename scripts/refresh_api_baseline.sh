#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# refresh_api_baseline.sh — fetch new-api upstream source for API baselining.
#
#   ./scripts/refresh_api_baseline.sh            # latest main
#   ./scripts/refresh_api_baseline.sh <commit>   # pin a specific commit
#
# Downloads the upstream tarball into a scratch directory and prints the
# commit + image version so docs/03-接口基线与刷新流程.md can be updated.
# Reads nothing from this repo's .env and contacts no new-api instance.
# ---------------------------------------------------------------------------
set -euo pipefail

REPO="QuantumNous/new-api"
DEFAULT_DIR="${NEWAPI_BASELINE_DIR:-/tmp/newapi-baseline}"
REF="${1:-main}"

echo "==> fetching ${REPO} @ ${REF} into ${DEFAULT_DIR}"

mkdir -p "${DEFAULT_DIR}"
TARBALL="$(mktemp -t newapi-XXXXXX.tar.gz)"
trap 'rm -f "${TARBALL}"' EXIT

if [[ "${REF}" =~ ^[0-9a-f]{40}$ ]]; then
    URL="https://codeload.github.com/${REPO}/tar.gz/${REF}"
else
    URL="https://codeload.github.com/${REPO}/tar.gz/${REF}"
fi

echo "    ${URL}"
curl -fsSL "${URL}" -o "${TARBALL}"

rm -rf "${DEFAULT_DIR}/src"
mkdir -p "${DEFAULT_DIR}/src"
tar xzf "${TARBALL}" -C "${DEFAULT_DIR}/src" --strip-components=1

# Resolve the concrete commit when a branch/tag was given.
COMMIT="${REF}"
if [[ ! "${REF}" =~ ^[0-9a-f]{40}$ ]]; then
    COMMIT="$(curl -fsSL "https://api.github.com/repos/${REPO}/commits/${REF}" \
        | grep -m1 '"sha"' | cut -d'"' -f4)"
fi

VERSION="$(cat "${DEFAULT_DIR}/src/VERSION" 2>/dev/null || echo 'unknown')"

cat <<EOF

==> baseline ready
    source dir : ${DEFAULT_DIR}/src
    commit     : ${COMMIT}
    VERSION    : ${VERSION}

Next:
    1. diff the old baseline against this tree:
         diff -ru <old-baseline-dir>/router ${DEFAULT_DIR}/src/router
    2. update skills/new-api-admin/references/{endpoints,authentication,envelope}.md
       (see docs/03-接口基线与刷新流程.md)
    3. ./scripts/validate_skill.sh
    4. git commit
EOF
