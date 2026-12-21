"""Exercise the installed CLI against loopback only. No live configuration."""

import json
import os
from pathlib import Path
import re
import runpy
import secrets
import shlex
import shutil
import socket
import subprocess
import sys
import threading
import unittest
from http.server import HTTPServer
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "skills/new-api-admin/scripts/newapi_admin.py"
MOCK = runpy.run_path(str(ROOT / "scripts/mock_newapi_server.py"))
PRIVATE = MOCK["PRIVATE_MARKER"]


class RecordingHandler(MOCK["Handler"]):
    def do_GET(self):
        self.server.seen.append((urlsplit(self.path), "Authorization" in self.headers,
                                 self.headers.get("New-Api-User")))
        if self.server.redirect:
            self.send_response(302)
            self.send_header("Location", self.server.redirect)
            self.end_headers()
        elif self.server.raw:
            status, body = self.server.raw
            self.send_response(status)
            self.end_headers()
            self.wfile.write(body)
        else:
            super().do_GET()


class CliTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = TemporaryDirectory()
        cls.servers = []
        for _ in range(2):
            server = HTTPServer(("127.0.0.1", 0), RecordingHandler)
            server.url = "http://127.0.0.1:%d" % server.server_port
            threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
            cls.servers.append(server)
        cls.server, cls.target = cls.servers

    @classmethod
    def tearDownClass(cls):
        for server in cls.servers:
            server.shutdown()
            server.server_close()
        cls.tmp.cleanup()

    def setUp(self):
        for server in self.servers:
            server.seen = []
            server.redirect = None
            server.raw = None
        self.env = {"NEW_API_BASE_URL": self.server.url, "NEW_API_USER_ID": "7",
                    "NEW_API_TOKEN": "nap_" + secrets.token_hex(12), "NO_PROXY": "*",
                    "PATH": os.defpath, "PYTHONIOENCODING": "utf-8"}

    def call(self, *args, rc=0, cli=CLI, cwd=None, **settings):
        env = dict(self.env, **settings)
        result = subprocess.run([sys.executable, "-B", str(cli), *args], env=env,
                                cwd=cwd or self.tmp.name, capture_output=True, text=True, timeout=10)
        output = result.stdout + result.stderr
        self.assertNotIn(PRIVATE, output)
        if env["NEW_API_TOKEN"]:
            self.assertNotIn(env["NEW_API_TOKEN"], output)
        self.assertNotIn("Traceback", output)
        self.assertEqual(result.returncode, rc, output)
        if rc:
            self.assertEqual(result.stdout, "")
            return result.stderr
        self.assertEqual(result.stderr, "")
        return result.stdout

    def test_portable_quickstart_in_standalone_copy(self):
        installed = Path(self.tmp.name) / "other project/.agents/skills/new-api-admin"
        shutil.copytree(CLI.parents[1], installed)
        text = (installed / "SKILL.md").read_text(encoding="utf-8")
        examples = [shlex.split(line) for line in re.findall(r"^python3 .+$", text, re.M)]
        self.assertEqual([row[2] for row in examples], ["status", "channels", "users", "logs"])
        for python, script, command, *args in examples:
            with self.subTest(command=command):
                self.assertEqual((python, script), ("python3", "scripts/newapi_admin.py"))
                # Execute only the known CLI, never evaluate Markdown as shell input.
                local = self.call(command, *args, cli=script, cwd=installed)
                absolute = self.call(command, *args, cli=installed / script)
                self.assertEqual(json.loads(local), json.loads(absolute))
        self.assertEqual(len(self.server.seen), 8)

    def test_anonymous_status_and_missing_credentials(self):
        for token in ("", self.env["NEW_API_TOKEN"]):
            data = json.loads(self.call("status", NEW_API_TOKEN=token))
            self.assertEqual(data["system_name"], "mock")
            self.assertEqual(self.server.seen[-1][1:], (False, None))
        self.call("users", rc=2, NEW_API_TOKEN="")
        self.assertEqual(len(self.server.seen), 2)

    def test_no_raw_get_or_abbreviated_credential_option(self):
        for path in ("/api/channel/test", "/api/channel/update_balance", "/api/log/export", "/api/user/"):
            self.call("get", path, rc=2)
        for args in (("logs", "--token", PRIVATE), ("logs", "--token=" + PRIVATE),
                     ("users", "--token", PRIVATE), ("--token", PRIVATE, "users"),
                     ("logs", "--token-n", PRIVATE), ("logs", "--unknown", PRIVATE)):
            self.call(*args, rc=2)
        self.call("logs", "--token-name", self.env["NEW_API_TOKEN"], rc=2)
        self.assertFalse(self.server.seen)

    def test_connection_refused_and_malformed_responses(self):
        # Reserve a loopback port without listening, so it cannot serve a request.
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            url = "http://127.0.0.1:%d" % sock.getsockname()[1]
            self.call("status", NEW_API_BASE_URL=url, rc=3)
        for body in (b"[]", b'{"success":1}', b'{"success":true,"data":{"items":"bad"}}'):
            self.server.raw = (200, body)
            self.call("users", rc=3)

    def test_redirects_are_never_followed(self):
        for location in (self.target.url + "/api/status", "/api/channel/test"):
            self.server.redirect = location
            self.server.seen.clear()
            self.assertEqual(json.loads(self.call("channels", rc=1))["http_status"], 302)
            self.assertEqual(len(self.server.seen), 1)
            self.assertFalse(self.target.seen)

    def test_invalid_inputs_stay_local(self):
        for name in ("channels", "users", "tokens"):
            for flag in ("--id", "--page", "--page-size"):
                for value in ("0", "-2"):
                    self.call(name, flag, value, rc=2)
        self.call("channels", "--id", "1", "--status", "1", rc=2)
        self.call("users", "--id", "1", "--keyword", "alice", rc=2)
        self.call("channels", "--sort-by", "created_time", rc=2)
        self.call("log-stats", "--type", "3", rc=2)
        self.call("users", rc=2, NEW_API_PAGE_SIZE="-1")
        for url in ("", "no-scheme", "file:///tmp", self.server.url + "?x=1", "https://account@example.invalid"):
            self.call("users", rc=2, NEW_API_BASE_URL=url)
        self.assertFalse(self.server.seen)

    def test_pagination_queries_and_table(self):
        page = json.loads(self.call("channels", "--page", "1", "--page-size", "20", NEW_API_PAGE_SIZE="1"))
        self.assertEqual(page["page_size"], 20)
        self.assertEqual(self.server.seen[-1][1:], (True, "7"))
        page = json.loads(self.call("channels", "--page", "2", NEW_API_PAGE_SIZE="1"))
        self.assertEqual(page["items"][0]["id"], 2)
        page = json.loads(self.call("channels", "--tag-mode", "--page-size", "1"))
        self.assertEqual((page["total"], len(page["items"])), (1, 2))
        self.assertIn("name=backup", self.call("--table", "channels", "--status", "0"))
        self.assertIn("id = 1", self.call("channels", "--id", "1", "--table"))
        self.call("users", "--keyword", "A & B/中文")
        self.assertEqual(parse_qs(self.server.seen[-1][0].query)["keyword"], ["A & B/中文"])
        self.call("logs", "--token-name", "default")
        self.assertEqual(parse_qs(self.server.seen[-1][0].query)["token_name"], ["default"])

    def test_mock_queries(self):
        cases = [
            (("users", "--keyword", "alice"), "username", "alice"),
            (("logs", "--type", "2", "--page-size", "10"), "type", 2),
            (("logs", "--type", "3"), "type", 3),
            (("channel-search", "--model", "mini"), "id", 2),
            (("tokens",), "user_id", 1),
            (("tokens", "--keyword", "default"), "id", 1),
            (("models",), "model_name", "gpt-4o"),
            (("vendors",), "name", "vendor"),
            (("audit",), "action", "login"),
        ]
        for args, key, value in cases:
            with self.subTest(args=args):
                rows = json.loads(self.call(*args))["items"]
                self.assertEqual([row[key] for row in rows], [value])
        for name in ("users", "tokens", "channels"):
            self.assertEqual(json.loads(self.call(name, "--id", "1"))["id"], 1)
        self.assertEqual(json.loads(self.call("groups")), ["default", "vip"])
        self.assertIn("roles", json.loads(self.call("permissions")))
        self.assertEqual(json.loads(self.call("log-stats"))["quota"], 100)
        self.assertEqual(parse_qs(self.server.seen[-1][0].query)["type"], ["2"])
        options = json.loads(self.call("options", NEW_API_TOKEN=self.env["NEW_API_TOKEN"] + "_option:read"))
        self.assertEqual(options[1]["value"], {"demo": 2})
        self.call("users", NEW_API_TOKEN=".".join(secrets.token_hex(3) for _ in range(3)))

    def test_http_and_business_errors(self):
        for token, cmd, status, code in (
            (self.env["NEW_API_TOKEN"], "options", 403, "ACCESS_TOKEN_SCOPE_DENIED"),
            (self.env["NEW_API_TOKEN"] + "_scope_denied", "channels", 403, "ACCESS_TOKEN_SCOPE_DENIED"),
            (self.env["NEW_API_TOKEN"] + "_role_denied", "users", 403, "AUTH_INSUFFICIENT_PRIVILEGE"),
            (secrets.token_hex(16), "logs", 401, "ACCESS_TOKEN_LEGACY_RETIRED"),
        ):
            error = json.loads(self.call(cmd, rc=1, NEW_API_TOKEN=token))
            self.assertEqual((error["http_status"], error["code"]), (status, code))
        error = json.loads(self.call("channels", "--id", "999", rc=1))
        self.assertEqual((error["success"], error["http_status"]), (False, 200))
        self.server.raw = (403, b'{"success":false,"code":"AUTH_SESSION_REQUIRED"}')
        self.assertEqual(json.loads(self.call("users", rc=1))["code"], "AUTH_SESSION_REQUIRED")

    def test_response_and_error_redaction(self):
        row = {"name": self.env["NEW_API_TOKEN"], "key": PRIVATE, "header_override": PRIVATE,
               "models": {"secret": PRIVATE}}
        self.server.raw = (200, json.dumps({"success": True, "data": row}).encode())
        for flags in ([], ["--table"]):
            self.assertIn("[redacted]", self.call("channels", "--id", "1", *flags))
        for status, rc in ((200, 3), (502, 1)):
            self.server.raw = (status, PRIVATE.encode())
            self.call("logs", "--username", PRIVATE, rc=rc)
        self.server.raw = (200, (json.dumps({"content": PRIVATE}) + '\n{"success":true}').encode())
        self.call("logs", rc=3)
