#!/usr/bin/env python3
"""Run the real Hermes community installation policy. Exit 2 only if absent."""

from __future__ import annotations

import contextlib
import os
from pathlib import Path
import sys

DEFAULT_SKILL_DIR = Path(__file__).resolve().parents[1] / "skills" / "new-api-admin"


def main(argv: list[str]) -> int:
    skill_dir = Path(argv[1]).resolve() if len(argv) > 1 else DEFAULT_SKILL_DIR
    lib = Path(os.environ.get("HERMES_LIB", "/usr/local/lib/hermes-agent")).expanduser().resolve()
    if not (skill_dir / "SKILL.md").is_file():
        print("FAIL: no SKILL.md to scan", file=sys.stderr)
        return 1
    if not (lib / "tools" / "skills_guard.py").is_file():
        print("Hermes Guard unavailable. Set HERMES_LIB to the Hermes source directory.", file=sys.stderr)
        return 1 if "HERMES_LIB" in os.environ else 2

    # Use Hermes' interpreter when present. Never disable rules to accommodate
    # missing dependencies. Once a scanner is found, a broken scan must fail.
    for name in ("venv", ".venv"):
        candidate = lib / name / "bin" / "python3"
        if os.access(candidate, os.X_OK) and Path(sys.prefix) != candidate.parents[1]:
            if not os.environ.get("BO_GUARD_SCAN_REEXEC"):
                os.environ["BO_GUARD_SCAN_REEXEC"] = "1"
                os.execv(str(candidate), [str(candidate), "-B", *argv])
            break

    sys.path.insert(0, str(lib))
    try:
        # Third-party diagnostics and exception text can quote matched content.
        with open(os.devnull, "w") as sink, contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
            from tools.skills_guard import scan_skill, should_allow_install

            result = scan_skill(skill_dir, source="community")
            allowed, _ = should_allow_install(result)
        print(f"Hermes Guard: {result.verdict} ({len(result.findings)} findings)")
        for finding in result.findings:
            print(f"  [{finding.severity}] {finding.pattern_id} {finding.file}:{finding.line}")
    except Exception as exc:
        print(f"FAIL: Hermes Guard did not complete ({type(exc).__name__}). Check its environment.", file=sys.stderr)
        return 1
    if allowed is not True:
        print("FAIL: Hermes community installation policy did not allow the skill", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
