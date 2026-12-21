#!/usr/bin/env bash
# Offline checks. --strict also requires Hermes' installation policy.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
SKILL_DIR="skills/new-api-admin"
PY="${PYTHON:-python3}"
strict=0
if [[ "${1:-}" == --strict ]]; then strict=1; shift; fi
if [[ $# != 0 ]]; then echo 'Usage: scripts/validate_skill.sh [--strict]' >&2; exit 2; fi
[[ -f scripts/guard_scan.py ]] || { echo 'FAIL: missing Guard adapter' >&2; exit 1; }

# Validation needs a real parser. Never reinterpret malformed YAML as plain text.
yaml_py="$PY"
if ! "$PY" -B -c 'import yaml' 2>/dev/null; then
    if [[ -x /usr/bin/python3 ]] && /usr/bin/python3 -B -c 'import yaml' 2>/dev/null; then
        yaml_py=/usr/bin/python3
    else
        echo 'FAIL: validation requires PyYAML. Set PYTHON to an interpreter with PyYAML.' >&2
        exit 1
    fi
fi

"$yaml_py" -B - "$SKILL_DIR" <<'PYEOF'
from pathlib import Path
import re
import sys
import yaml

skill = Path(sys.argv[1])
content = (skill / "SKILL.md").read_text(encoding="utf-8")
match = re.fullmatch(r"---\n(.*?)\n---[ \t]*\n(.+)", content, re.S)
if not match or not match[2].strip() or len(content) > 100000:
    sys.exit("FAIL: invalid skill frontmatter delimiters, body or length")
try:
    meta = yaml.safe_load(match[1])
except yaml.YAMLError:
    sys.exit("FAIL: malformed YAML frontmatter")
if (not isinstance(meta, dict) or meta.get("name") != skill.name or len(skill.name) > 64
        or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", skill.name)):
    sys.exit("FAIL: invalid or mismatched skill name")
# Use the shared subset accepted by Codex quick_validate and Agent Skills.
allowed = {"name", "description", "license", "metadata", "allowed-tools"}
if set(meta) - allowed:
    sys.exit("FAIL: unsupported Agent Skills frontmatter field")
desc = meta.get("description")
if not isinstance(desc, str) or not desc.strip() or len(desc) > 1024:
    sys.exit("FAIL: invalid skill description")
for key in ("license", "allowed-tools"):
    if key in meta and (not isinstance(meta[key], str) or not meta[key].strip()):
        sys.exit("FAIL: invalid " + key)
metadata = meta.get("metadata", {})
if not isinstance(metadata, dict) or not all(isinstance(k, str) and isinstance(v, str)
                                             for k, v in metadata.items()):
    sys.exit("FAIL: metadata must map strings to strings")
if re.search(r"\$\{?[A-Z_]*SKILL_DIR\b", match[2]):
    sys.exit("FAIL: use paths relative to SKILL.md instead of host variables")
for name in ("authentication", "endpoints", "envelope"):
    path = "references/" + name + ".md"
    if not (skill / path).is_file() or path not in match[2]:
        sys.exit("FAIL: missing or unlinked reference " + name)
print("OK: portable Agent Skills frontmatter and references")
PYEOF

"$PY" -B - <<'PYEOF'
from pathlib import Path
import os
import re
import subprocess
import sys

# Only read tracked working-tree files. Never include a match in diagnostics.
patterns = {
    "PAT": re.compile(rb"nap_[A-Za-z0-9_-]{16,}"),
    "API key": re.compile(rb"sk-[A-Za-z0-9_-]{20,}"),
    "Bearer": re.compile(rb"Bearer\s+[A-Za-z0-9_.-]{24,}", re.I),
}
files = subprocess.check_output(["git", "ls-files", "-z"]).split(b"\0")
failed = False
for raw in filter(None, files):
    path = Path(os.fsdecode(raw))
    if path.is_symlink() or not path.exists():
        continue
    if (path.name == ".env" or path.name.startswith(".env.")) and path.name != ".env.example":
        print(f"FAIL: tracked environment file {path!s}", file=sys.stderr)
        failed = True
        continue
    with path.open("rb") as fp:
        for number, line in enumerate(fp, 1):
            for kind, pattern in patterns.items():
                if pattern.search(line):
                    print(f"FAIL: {path!s}:{number} ({kind})", file=sys.stderr)
                    failed = True
if failed:
    sys.exit(1)
print("OK: tracked-file credential scan")
PYEOF

"$PY" -B "$SKILL_DIR/scripts/newapi_admin.py" --help >/dev/null
"$PY" -B -m unittest discover -s tests -p 'test_*.py'
guard_rc=0
"$PY" -B scripts/guard_scan.py "$SKILL_DIR" || guard_rc=$?
case "$guard_rc" in
    0) echo 'All checks passed, including Hermes Guard.' ;;
    2) if [[ "$strict" == 1 ]]; then echo 'FAIL: --strict requires Hermes Guard.' >&2; exit 1; fi
       echo 'Partial validation only. Hermes Guard was not run.' ;;
    *) echo 'FAIL: Hermes Guard failed.' >&2; exit 1 ;;
esac
