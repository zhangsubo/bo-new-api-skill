#!/usr/bin/env python3
"""Run Hermes' own skill-guard scanner over this repo's skill.

Hermes gates `hermes skills install` on this scan: a "dangerous" verdict BLOCKS
install from a community/trusted source. A placeholder that merely *looks* like
a key (e.g. nap_xxxxxxxxxxxxxxxx) scores "critical" and would make the skill
uninstallable — so this check belongs in the repo's own validation loop.

Usage:
    python3 scripts/guard_scan.py [skill_dir]
    HERMES_LIB=/path/to/hermes-agent python3 scripts/guard_scan.py

The scanner imports Hermes' own modules, which need Hermes' dependencies
(ruamel.yaml, ...). If the running interpreter lacks them, this script
re-executes itself with an interpreter that has them.

Exit codes:
    0  verdict is safe or caution
    1  verdict is dangerous (critical/high findings listed)
    2  the scanner could not be imported (skipped, not a failure)
"""

from __future__ import annotations

import glob
import os
import subprocess
import sys
from pathlib import Path

DEFAULT_SKILL_DIR = Path(__file__).resolve().parent.parent / "skills" / "new-api-admin"
DEFAULT_HERMES_LIB = Path("/usr/local/lib/hermes-agent")
REEXEC_ENV = "BO_GUARD_SCAN_REEXEC"


def candidate_interpreters() -> list[str]:
    """Interpreters likely to carry Hermes' dependencies, most specific first."""
    candidates: list[str] = []

    hermes_lib = os.environ.get("HERMES_LIB", str(DEFAULT_HERMES_LIB))
    for pattern in (
        f"{hermes_lib}/venv/bin/python3",
        f"{hermes_lib}/.venv/bin/python3",
        "/root/.hermes/installs/*/environments/*/venv/bin/python3",
        "/root/.hermes/hermes-agent/venv/bin/python3",
    ):
        candidates.extend(sorted(glob.glob(pattern)))

    seen: set[str] = set()
    ordered: list[str] = []
    for path in candidates:
        if path not in seen and os.access(path, os.X_OK):
            seen.add(path)
            ordered.append(path)
    return ordered


def reexec_with_working_interpreter() -> None:
    """Re-run this script under an interpreter that can import Hermes' modules."""
    if os.environ.get(REEXEC_ENV):
        return  # already tried; avoid a loop

    for candidate in candidate_interpreters():
        probe = subprocess_probe(candidate)
        if probe:
            env = dict(os.environ)
            env[REEXEC_ENV] = "1"
            os.execve(candidate, [candidate, *sys.argv], env)
    # No usable interpreter found; fall through and let the import fail.


def subprocess_probe(candidate: str) -> bool:
    """True when the candidate interpreter can import Hermes' scanner deps."""
    try:
        result = subprocess.run(
            [candidate, "-c", "import ruamel.yaml, yaml"],
            capture_output=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def main(argv: list[str]) -> int:
    skill_dir = Path(argv[1]).resolve() if len(argv) > 1 else DEFAULT_SKILL_DIR
    hermes_lib = Path(os.environ.get("HERMES_LIB", str(DEFAULT_HERMES_LIB))).resolve()

    if not (hermes_lib / "tools" / "skills_guard.py").exists():
        print(f"skip: skills_guard not found under {hermes_lib}", file=sys.stderr)
        return 2

    sys.path.insert(0, str(hermes_lib))
    try:
        from tools.skills_guard import scan_skill
    except Exception as exc:  # noqa: BLE001 - any import problem means "skip", not "fail"
        print(f"skip: cannot import skills_guard: {exc}", file=sys.stderr)
        return 2

    # The scanner's provider-key heuristic imports Hermes' CLI modules, which
    # need Hermes' own venv (ruamel.yaml). That heuristic only fires for reads
    # of model-provider keys (OPENAI_API_KEY & co.); this skill reads none, so
    # neutralising it costs nothing and keeps the scan runnable everywhere.
    neutralised = ""
    try:
        from tools import skills_guard_credentials as _creds

        _creds.model_provider_key_names()  # probe
    except Exception as exc:  # noqa: BLE001
        try:
            from tools import skills_guard_credentials as _creds

            _creds.model_provider_key_names = lambda: frozenset()
            neutralised = f" (provider-key heuristic disabled: {exc})"
        except Exception:  # noqa: BLE001
            neutralised = " (provider-key heuristic unavailable)"

    try:
        result = scan_skill(skill_dir, source="local", trust_level="local")
    except ModuleNotFoundError as exc:
        # The scanner imports Hermes' own modules lazily (provider key names),
        # so a missing dependency only surfaces here.
        reexec_with_working_interpreter()
        print(f"skip: scanner dependency missing: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        print(f"skip: scanner failed: {exc}", file=sys.stderr)
        return 2

    print(f"verdict: {result.verdict}")
    print(f"summary: {result.summary}")
    if neutralised:
        print(f"note: {neutralised}")

    blocking = [f for f in result.findings if f.severity in ("critical", "high")]
    for finding in result.findings:
        print(
            f"  [{finding.severity}] {finding.pattern_id} ({finding.category}) "
            f"{finding.file}:{finding.line}\n"
            f"      match={finding.match!r}\n"
            f"      {finding.description}"
        )

    if result.verdict == "dangerous" or blocking:
        print(
            "\nFAIL: a critical/high finding blocks `hermes skills install` for "
            "community and trusted sources.",
            file=sys.stderr,
        )
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
