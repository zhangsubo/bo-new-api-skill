"""Opt-in loader checks. Use temporary homes and never start a model turn."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
from queue import Queue
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
NAME = "new-api-admin"
MANIFEST = ROOT / "skills" / NAME / "SKILL.md"


class LoaderTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name).resolve()
        self.project = home / "test project"
        self.project.mkdir()
        self.env = {"HOME": str(home), "PATH": os.environ["PATH"], "TERM": "dumb",
                    "CODEX_HOME": str(home / ".codex"), "HERMES_HOME": str(home / ".hermes"),
                    "OPENCODE_DISABLE_AUTOUPDATE": "1", "OPENCODE_DISABLE_MODELS_FETCH": "1"}
        self.command("git", "init", "-q")

    def command(self, *args):
        return subprocess.run(args, cwd=self.project, env=self.env, check=True,
                              stdout=subprocess.PIPE, text=True, timeout=20).stdout

    def install(self, agent, user=False):
        scope = ["--user"] if user else ["--project", str(self.project)]
        self.command(sys.executable, ROOT / "scripts/install_skill.py", *scope, agent)

    @contextmanager
    def server(self, *args):
        # Both servers need to stay alive until asynchronous discovery finishes.
        with subprocess.Popen(args, cwd=self.project, env=self.env, text=True,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT) as proc:
            lines = Queue()

            def read():
                for line in proc.stdout:
                    lines.put(line)
                lines.put(None)

            reader = threading.Thread(target=read, daemon=True)
            reader.start()
            try:
                yield proc.stdin, iter(lambda: lines.get(timeout=15), None)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                reader.join(timeout=2)


class Codex(LoaderTest):
    def test_user(self):
        self.check_discovery(user=True)

    def test_project(self):
        self.check_discovery(user=False)

    def check_discovery(self, user):
        Path(self.env["CODEX_HOME"]).mkdir()
        self.install("codex", user)
        with self.server("codex", "app-server") as (stream, lines):
            def request(message):
                stream.write(json.dumps(message) + "\n")
                stream.flush()
                if "id" in message:
                    for line in lines:
                        if line.startswith("{"):
                            reply = json.loads(line)
                            if reply.get("id") == message["id"]:
                                return reply["result"]
                    self.fail("Codex exited before replying")

            request({"id": 1, "method": "initialize", "params": {
                "clientInfo": {"name": "skill_test", "version": "1.0"},
                "capabilities": {"experimentalApi": True}}})
            request({"method": "initialized"})
            result = request({"id": 2, "method": "skills/list", "params": {
                "cwds": [str(self.project)], "forceReload": True}})
            self.assertTrue(any(s["name"] == NAME and s["enabled"] and Path(s["path"]).samefile(MANIFEST)
                                for s in result["data"][0]["skills"]))


class OpenCode(LoaderTest):
    def test_user(self):
        self.check_discovery(user=True)

    def test_project(self):
        self.check_discovery(user=False)

    def check_discovery(self, user):
        self.install("opencode", user)
        self.env["OPENCODE_PASSWORD"] = self.env["OPENCODE_SERVER_PASSWORD"] = secrets.token_urlsafe(32)
        with self.server("opencode", "serve", "--hostname", "127.0.0.1", "--port", "0") as (_, lines):
            for line in lines:
                match = re.search(r"server listening on (http://127\.0\.0\.1:\d+)", line)
                if match:
                    break
            else:
                self.fail("OpenCode did not start")
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                result = self.command("opencode", "api", "--server", match[1], "skill.list")
                for skill in json.loads(result)["data"]:
                    if skill["name"] == NAME:
                        self.assertTrue(Path(skill["path"]).samefile(MANIFEST))
                        return
                time.sleep(0.25)
            self.fail("OpenCode did not discover the skill")


class Hermes(LoaderTest):
    def test_discovery(self):
        self.install("hermes", user=True)
        lib = Path(os.environ.get("HERMES_LIB", "/usr/local/lib/hermes-agent")).expanduser().resolve()
        self.assertTrue((lib / "tools/skills_tool.py").is_file(), "Set HERMES_LIB to the Hermes checkout")
        self.env["PYTHONPATH"] = str(lib)
        python = next((lib / d / "bin/python3" for d in ("venv", ".venv")
                       if (lib / d / "bin/python3").is_file()), sys.executable)
        self.command(python, "-B", "-c", """
import json, pathlib, sys
from tools.skills_tool import find_all_skills, skill_view
name, manifest = sys.argv[1:]
assert any(s["name"] == name for s in find_all_skills())
view = json.loads(skill_view(name))
assert view["success"] and "scripts/newapi_admin.py" in view["content"]
assert (pathlib.Path(view["skill_dir"]) / "SKILL.md").samefile(manifest)
assert json.loads(skill_view(name, file_path="references/endpoints.md"))["success"]
""", NAME, MANIFEST)


if __name__ == "__main__":
    unittest.main(verbosity=2)
