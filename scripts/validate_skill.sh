#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# validate_skill.sh — structural self-check for the skill in this repo.
#
#   ./scripts/validate_skill.sh
#
# Verifies, without contacting any network service:
#   * SKILL.md exists, starts with YAML frontmatter, has name + description
#   * description length is within the Hermes limit (1024 chars)
#   * SKILL.md total length is within the Hermes limit (100000 chars)
#   * name is lowercase-hyphen form and <= 64 chars
#   * required subdirectories exist (scripts/, references/)
#   * the CLI script compiles and its --help works
#   * no credential-looking literal is committed
# ---------------------------------------------------------------------------
set -uo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SKILL_DIR="${REPO_ROOT}/skills/new-api-admin"
SKILL_MD="${SKILL_DIR}/SKILL.md"
PY="$(command -v python3 || true)"

fail=0
pass() { printf '  \033[32mok\033[0m   %s\n' "$1"; }
bad()  { printf '  \033[31mFAIL\033[0m %s\n' "$1"; fail=$((fail + 1)); }

echo "==> validating ${SKILL_DIR}"

[[ -f "${SKILL_MD}" ]] && pass "SKILL.md exists" || { bad "SKILL.md missing"; exit 1; }

if [[ -n "${PY}" ]]; then
  "${PY}" - "${SKILL_MD}" <<'PYEOF' || fail=$((fail + 1))
import re, sys, pathlib

content = pathlib.Path(sys.argv[1]).read_text(encoding="utf-8")
ok = True

def check(cond, msg):
    global ok
    print(("  \033[32mok\033[0m   " if cond else "  \033[31mFAIL\033[0m ") + msg)
    if not cond:
        ok = False

if not content.startswith("---"):
    check(False, "frontmatter starts at byte 0 with '---'")
    sys.exit(0 if ok else 1)

end = re.search(r"\n---\s*\n", content[3:])
check(end is not None, "frontmatter is closed")
if end is None:
    sys.exit(0 if ok else 1)

raw = content[3:end.start() + 3]
try:
    import yaml
    fm = yaml.safe_load(raw)
except Exception:
    fm = {}
    for line in raw.splitlines():
        if ":" in line and not line.startswith(" "):
            k, v = line.split(":", 1)
            fm[k.strip()] = v.strip().strip("'\"")

check(isinstance(fm, dict), "frontmatter parses as a YAML mapping")
check("name" in fm, "frontmatter has 'name'")
check("description" in fm, "frontmatter has 'description'")

name = str(fm.get("name", ""))
desc = str(fm.get("description", ""))
check(0 < len(name) <= 64, f"name length {len(name)} within 1..64")
check(bool(re.fullmatch(r"[a-z0-9][a-z0-9._-]*", name)), f"name '{name}' is lowercase/hyphen form")
check(len(desc) <= 1024, f"description length {len(desc)} within 1024")
check(len(content) <= 100000, f"SKILL.md length {len(content)} within 100000")
check(bool(content[end.end() + 3:].strip()), "SKILL.md has a body after the frontmatter")

sys.exit(0 if ok else 1)
PYEOF
else
  echo "  skip  python3 not available; skipped frontmatter checks"
fi

[[ -d "${SKILL_DIR}/scripts" ]]   && pass "scripts/ exists"   || bad "scripts/ missing"
[[ -d "${SKILL_DIR}/references" ]] && pass "references/ exists" || bad "references/ missing"

if [[ -n "${PY}" ]]; then
  "${PY}" -m py_compile "${SKILL_DIR}/scripts/newapi_admin.py" \
    && pass "newapi_admin.py compiles" || bad "newapi_admin.py does not compile"
  "${PY}" "${SKILL_DIR}/scripts/newapi_admin.py" --help >/dev/null 2>&1 \
    && pass "newapi_admin.py --help works" || bad "newapi_admin.py --help failed"
  "${PY}" -m py_compile "${REPO_ROOT}/scripts/mock_newapi_server.py" \
    && pass "mock_newapi_server.py compiles" || bad "mock_newapi_server.py does not compile"
else
  echo "  skip  python3 not available; skipped CLI checks"
fi

# --- secret scan: committed files must not carry credential-looking literals ---
echo "==> scanning tracked files for credential literals"
hits=0
while IFS= read -r file; do
  # nap_ followed by >=16 chars, or a sk- style key, or a bearer token literal.
  # Obvious placeholders (xxx runs, "example", "replace", "your", "placeholder")
  # are documentation, not secrets, and must not trip the scanner.
  if grep -qE 'nap_[A-Za-z0-9_-]{16,}|sk-[A-Za-z0-9]{20,}|Bearer [A-Za-z0-9_-]{24,}' "${file}" 2>/dev/null; then
    real_hits="$(grep -oE 'nap_[A-Za-z0-9_-]{16,}|sk-[A-Za-z0-9]{20,}|Bearer [A-Za-z0-9_-]{24,}' "${file}" \
      | grep -vE '(x{4,}|X{4,}|example|EXAMPLE|replace|REPLACE|your|YOUR|placeholder|PLACEHOLDER|redact|REDACT|mock|MOCK|dummy|DUMMY|fake|FAKE)' \
      | sort -u || true)"
    if [[ -n "${real_hits}" ]]; then
      echo "  \033[31mFAIL\033[0m credential-like literal in ${file}"
      echo "         ${real_hits}" | head -5
      hits=$((hits + 1))
    fi
  fi
done < <(find "${REPO_ROOT}" -type f \
    -not -path '*/.git/*' \
    -not -name '*.pyc' \
    -not -path '*/__pycache__/*')

if [[ "${hits}" -eq 0 ]]; then
  pass "no credential literals in tracked files"
else
  fail=$((fail + hits))
fi

# --- Hermes guard scan: the skill must pass the scan that gates `skills install` ---
# A "dangerous" verdict BLOCKS installation from a community/trusted source, so a
# placeholder that merely looks like a key (nap_xxxxxxxxxxxxxxxx) would make the
# skill uninstallable. Catch that here, not at publish time.
echo "==> running the Hermes skill guard scan"
guard_rc=0
"${PY}" "${REPO_ROOT}/scripts/guard_scan.py" "${SKILL_DIR}" || guard_rc=$?
case "${guard_rc}" in
  0) pass "Hermes guard verdict is safe/caution" ;;
  1) bad "Hermes guard verdict is dangerous (skill would be BLOCKED on install)" ;;
  2) echo "  skip  Hermes skills_guard unavailable; skipped guard scan" ;;
  *) bad "guard scan failed unexpectedly (exit ${guard_rc})" ;;
esac

echo
if [[ "${fail}" -eq 0 ]]; then
  echo "==> all checks passed"
  exit 0
fi
echo "==> ${fail} check(s) failed"
exit 1
