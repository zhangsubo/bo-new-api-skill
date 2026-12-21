#!/usr/bin/env python3
"""Link this checkout's new-api-admin skill into selected local agent directories."""

import argparse
import os
from pathlib import Path


SKILL = Path(__file__).resolve().parents[1] / "skills" / "new-api-admin"
AGENTS = ("codex", "opencode", "antigravity", "claude-code", "hermes")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--user", action="store_true", help="install for the current user")
    scope.add_argument("--project", type=Path, help="install in an existing project directory")
    parser.add_argument("--dry-run", action="store_true", help="check paths without writing")
    parser.add_argument("agents", choices=AGENTS, nargs="+")
    args = parser.parse_args()

    if not (SKILL / "SKILL.md").is_file() or not (SKILL / "scripts/newapi_admin.py").is_file():
        parser.error(f"incomplete skill at {SKILL}")
    root = args.project.expanduser().resolve() if args.project else Path.home()
    if not root.is_dir():
        parser.error(f"directory does not exist: {root}")
    if args.project and "hermes" in args.agents:
        parser.error("use --user for Hermes")

    # Codex, OpenCode and Antigravity discover the same directory.
    folders = {"claude-code": root / ".claude"}
    if "hermes" in args.agents:
        hermes_home = os.environ.get("HERMES_HOME")
        folders["hermes"] = Path(hermes_home).expanduser() if hermes_home else root / ".hermes"
        if not folders["hermes"].is_absolute():
            parser.error("HERMES_HOME must be an absolute path")
    targets = {folders.get(agent, root / ".agents") / "skills" / SKILL.name
               for agent in args.agents}

    # Check all destinations before making changes, including dangling links.
    pending = {}
    for target in sorted(targets):
        for parent in (target.parent.parent, target.parent):
            if (parent.exists() or parent.is_symlink()) and not parent.is_dir():
                parser.error(f"not a directory: {parent}")
        directory = target.parent.resolve()
        if args.project and not directory.is_relative_to(root):
            parser.error(f"skills directory points outside the project: {target.parent}")
        if target.is_symlink() and target.exists() and target.samefile(SKILL):
            print(f"Already linked: {target}")
        elif target.is_symlink() or target.exists():
            parser.error(f"refusing to replace {target}")
        else:
            pending[directory] = target
    for target in pending.values():
        if not args.dry_run:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.symlink_to(SKILL, target_is_directory=True)
        print(f"{'Would link' if args.dry_run else 'Linked'}: {target} -> {SKILL}")


if __name__ == "__main__":
    try:
        main()
    except OSError as exc:
        raise SystemExit(f"Installation failed: {exc}")
