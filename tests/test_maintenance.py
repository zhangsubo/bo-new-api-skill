"""Failure-path tests in disposable repositories. No external requests."""

import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
REVISION = "1" * 40


class IsolatedTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.env = {"PATH": os.environ["PATH"], "HOME": str(self.work), "PYTHON": sys.executable}

    def invoke(self, *args):
        return subprocess.run(args, cwd=self.work, env=self.env, text=True, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=20)


class InstallTests(IsolatedTest):
    def install(self, *args, success=True):
        result = self.invoke(sys.executable, ROOT / "scripts/install_skill.py", *args)
        self.assertEqual(result.returncode == 0, success, result.stdout)
        return result.stdout

    def test_shared_and_separate_directories(self):
        project = self.work / "project with spaces"
        project.mkdir()
        args = ("--project", str(project), "codex", "opencode", "antigravity", "claude-code")
        self.install("--dry-run", *args)
        self.assertEqual(list(project.iterdir()), [])
        for _ in range(2):
            self.install(*args)
        for folder in (".agents", ".claude"):
            link = project / folder / "skills/new-api-admin"
            self.assertTrue(link.is_symlink())
            self.assertTrue(link.samefile(ROOT / "skills/new-api-admin"))
        self.assertFalse((self.work / ".agents").exists())

    def test_user_scope_and_hermes_profile(self):
        self.install("--project", str(self.work), "codex", "hermes", success=False)
        self.assertFalse((self.work / ".agents").exists())
        self.env["HERMES_HOME"] = str(self.work / "custom profile")
        self.install("--user", "codex", "claude-code", "hermes")
        for folder in (".agents", ".claude", "custom profile"):
            self.assertTrue((self.work / folder / "skills/new-api-admin/SKILL.md").is_file())
        self.assertFalse((self.work / ".hermes").exists())

    def test_project_cannot_redirect_installation_to_user_directory(self):
        project = self.work / "project"
        project.mkdir()
        shared = self.work / ".agents"
        shared.mkdir()
        (project / ".agents").symlink_to(shared, target_is_directory=True)
        self.install("--project", str(project), "codex", success=False)
        self.assertFalse((shared / "skills").exists())

    def test_conflicting_directory_or_dangling_link_is_preserved(self):
        target = self.work / ".claude/skills/new-api-admin"
        target.mkdir(parents=True)
        for dangling in (False, True):
            if dangling:
                target.rmdir()
                target.symlink_to(self.work / "missing")
            output = self.install("--user", "codex", "claude-code", success=False)
            self.assertIn("refusing to replace", output)
            self.assertFalse((self.work / ".agents").exists())
            self.assertTrue(target.is_symlink() if dangling else target.is_dir())


class RefreshTests(IsolatedTest):
    def setUp(self):
        super().setUp()
        self.base = self.work / "baselines"
        self.old = self.base / "src" / "preserve"
        self.old.parent.mkdir(parents=True)
        self.old.write_text("previous")
        self.env.update(PATH=str(self.work) + os.pathsep + self.env["PATH"],
                        NEWAPI_BASELINE_DIR=str(self.base))
        stub = self.work / "curl"
        stub.write_text("""#!/bin/sh
set -eu
printf '%s\\n' "$*" >> requests
case "$*" in
  *api.github.com*) cat response ;;
  *codeload.github.com*) cp archive "$6" ;;
  *) exit 1 ;;
esac
""")
        stub.chmod(0o700)
        (self.work / "response").write_text(json.dumps({"sha": REVISION}))
        self.script = ROOT / "scripts/refresh_api_baseline.sh"

    def test_pin_then_extract_and_preserve_old_tree(self):
        with tarfile.open(self.work / "archive", "w:gz") as archive:
            for item in ("router/api-router.go", "router/channel-router.go",
                         "middleware/access_token_routes.go", "common/page_info.go"):
                info = tarfile.TarInfo(f"new-api-{REVISION}/{item}")
                info.size = 1
                archive.addfile(info, io.BytesIO(b"x"))
        result = self.invoke(self.script, "main")
        self.assertEqual(result.returncode, 0, result.stdout)
        requests = (self.work / "requests").read_text().splitlines()
        self.assertIn("commits/main", requests[0])
        self.assertIn("tar.gz/" + REVISION, requests[1])
        self.assertTrue((self.base / REVISION / "router/api-router.go").is_file())
        self.assertNotEqual(self.invoke(self.script, REVISION).returncode, 0)
        self.assertEqual(self.old.read_text(), "previous")

    def test_corrupt_archive_does_not_replace_anything(self):
        (self.work / "archive").write_bytes(b"invalid")
        self.assertNotEqual(self.invoke(self.script, REVISION).returncode, 0)
        self.assertEqual(self.old.read_text(), "previous")
        self.assertEqual(list(self.base.iterdir()), [self.old.parent])


class ValidationTests(IsolatedTest):
    def setUp(self):
        super().setUp()
        # No real skill or Hermes installation is touched.
        skill = Path("skills/new-api-admin")
        for name in ("SKILL.md", "scripts/newapi_admin.py", "references/endpoints.md",
                     "references/authentication.md", "references/envelope.md"):
            target = self.work / skill / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / skill / name, target)
        (self.work / "scripts").mkdir()
        for name in ("validate_skill.sh", "guard_scan.py"):
            shutil.copy(ROOT / "scripts" / name, self.work / "scripts")
        (self.work / "tests").mkdir()
        (self.work / "tests/test_cli.py").write_text(
            "import unittest\n"
            "from pathlib import Path\n"
            "class Snapshot(unittest.TestCase):\n"
            "    def test_skill(self): self.assertTrue(Path('skills/new-api-admin/SKILL.md').is_file())\n"
        )
        self.guard = self.work / "hermes/tools/skills_guard.py"
        self.guard.parent.mkdir(parents=True)
        self.guard.with_name("__init__.py").touch()
        self.env["HERMES_LIB"] = str(self.work / "hermes")
        self.guard.write_text(
            "from types import SimpleNamespace\n"
            "def scan_skill(path, source):\n"
            "    assert source == 'community'\n"
            "    return SimpleNamespace(verdict='safe', findings=[])\n"
            "def should_allow_install(result): return True, ''\n"
        )
        self.invoke("git", "init", "-q")
        (self.work / ".gitignore").write_text("*.log\n")
        self.invoke("git", "add", ".gitignore", "skills", "scripts")

    def validate(self):
        # Keep the invoking interpreter's user site (PyYAML may be installed
        # there). Git and Hermes still use only the disposable fixtures.
        self.env.update(HOME=str(Path.home()), GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_CONFIG_NOSYSTEM="1", HERMES_HOME=str(self.work / "hermes-home"))
        return self.invoke("./scripts/validate_skill.sh", "--strict")

    def test_malformed_frontmatter_fails(self):
        doc = self.work / "skills/new-api-admin/SKILL.md"
        doc.write_text(doc.read_text().replace("metadata:", "metadata: [", 1))
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("malformed YAML", result.stdout)

    def test_nonportable_manifest_or_examples_fail(self):
        doc = self.work / "skills/new-api-admin/SKILL.md"
        original = doc.read_text()
        for old, new, error in (
            ("metadata:", "author: bo\nmetadata:", "unsupported Agent Skills"),
            ("metadata:", "compatibility: Python\nmetadata:", "unsupported Agent Skills"),
            ("metadata:", "metadata:\n  hermes: {tags: []}", "map strings to strings"),
            ("python3 scripts/", "python3 ${HERMES_SKILL_DIR}/scripts/", "host variables"),
        ):
            with self.subTest(error=error):
                doc.write_text(original.replace(old, new, 1))
                result = self.validate()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(error, result.stdout)

    def test_runtime_error_is_not_a_skip(self):
        with self.guard.open("a") as fp:
            fp.write("def scan_skill(path, source): raise RuntimeError('private diagnostic')\n")
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("RuntimeError", result.stdout)
        self.assertNotIn("private diagnostic", result.stdout)

    def test_blocked_guard_redacts_matched_content(self):
        self.guard.write_text(
            "from types import SimpleNamespace\n"
            "def scan_skill(path, source):\n"
            "    f = SimpleNamespace(pattern_id='pattern', severity='high', file='doc.md', "
            "line=4, match='private match')\n"
            "    return SimpleNamespace(verdict='caution', findings=[f])\n"
            "def should_allow_install(result): return False, 'private match'\n"
        )
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("doc.md:4", result.stdout)
        self.assertNotIn("private match", result.stdout)

    def test_ignored_files_and_redacted_diagnostics(self):
        # Synthetic text, deliberately not a valid credential.
        marker = "REDACTED" * 4
        ignored = self.work / "ignored.log"
        ignored.write_text("Bearer " + marker)
        result = self.validate()
        self.assertEqual(result.returncode, 0, result.stdout)
        tracked = self.work / "example.txt"
        ignored.rename(tracked)
        self.invoke("git", "add", "example.txt")
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("example.txt:1", result.stdout)
        self.assertNotIn(marker, result.stdout)
