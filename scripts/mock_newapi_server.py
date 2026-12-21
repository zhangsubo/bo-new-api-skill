#!/usr/bin/env python3
"""Local mock of the new-api dashboard API, used to exercise newapi_admin.py.

Serves the real upstream envelope shape ({success, message, data}) on a
loopback port so the CLI can be verified without touching any real instance.
Not part of the skill; a repo-level test aid.
"""

from __future__ import annotations

import json
import re
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

PAGES = {
    "/api/channel/": {
        "items": [
            {
                "id": 1,
                "name": "openai-main",
                "type": 1,
                "status": 1,
                "models": "gpt-4o,gpt-4o-mini",
                "group": "default",
                "used_quota": 12345,
                "balance": 42.5,
                "priority": 10,
            }
        ],
        "total": 1,
        "page": 1,
        "page_size": 100,
        "type_counts": {"1": 1},
    },
    "/api/user/": {
        "items": [
            {
                "id": 1,
                "username": "root",
                "display_name": "Owner",
                "role": 100,
                "status": 1,
                "quota": 500000,
                "used_quota": 1234,
                "request_count": 42,
                "group": "default",
            }
        ],
        "total": 1,
        "page": 1,
        "page_size": 100,
    },
    "/api/log/": {
        "items": [
            {
                "id": 99,
                "type": 2,
                "created_at": 1730000000,
                "username": "root",
                "token_name": "default",
                "model_name": "gpt-4o",
                "channel": 1,
                "quota": 100,
                "prompt_tokens": 10,
                "completion_tokens": 20,
            }
        ],
        "total": 1,
        "page": 1,
        "page_size": 100,
    },
    "/api/status": {"version": "v1.0.0-rc.52", "start_time": 1730000000, "system_name": "mock"},
    "/api/group/": [{"name": "default"}, {"name": "vip"}],
    "/api/option/": [{"key": "SystemName", "value": "mock"}],
    "/api/authz/catalog": [{"resource": "channel", "actions": ["read", "write"]}],
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # silence stderr access log
        pass

    def _send(self, payload, status=200):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        raw_query = self.path.split("?", 1)[1] if "?" in self.path else ""

        # Echo endpoint: proves the CLI actually sends query parameters.
        if path == "/api/_echo":
            self._send({"success": True, "message": "", "data": {"query": raw_query, "path": path}})
            return

        # --- auth checks, mirroring upstream behaviour -----------------------
        auth = self.headers.get("Authorization", "")
        if path != "/api/status":
            if not auth.startswith("Bearer "):
                self._send(
                    {
                        "success": False,
                        "message": "Unauthorized, not logged in and no access token provided",
                        "code": "AUTH_TOKEN_EXPIRED",
                    },
                    401,
                )
                return
            token = auth.split(" ", 1)[1].strip()
            if not token.startswith("nap_"):
                self._send(
                    {
                        "success": False,
                        "message": "Legacy access tokens have been retired. Create a new access token in security settings",
                        "code": "ACCESS_TOKEN_LEGACY_RETIRED",
                    },
                    401,
                )
                return
            # scope simulation: /api/option/ needs option:read
            if path.startswith("/api/option") and "option:read" not in token:
                self._send(
                    {
                        "success": False,
                        "message": "Unauthorized, insufficient privileges",
                        "code": "AUTH_INSUFFICIENT_PRIVILEGE",
                    },
                    403,
                )
                return

        if path in PAGES:
            payload = PAGES[path]
            # Echo the received query so pagination/filters can be verified.
            if isinstance(payload, dict):
                payload = {**payload, "_request_query": raw_query}
            self._send({"success": True, "message": "", "data": payload})
            return

        m = re.match(r"^/api/channel/(\d+)$", path)
        if m:
            self._send(
                {
                    "success": True,
                    "message": "",
                    "data": {"id": int(m.group(1)), "name": "openai-main", "status": 1, "key": ""},
                }
            )
            return

        m = re.match(r"^/api/user/(\d+)$", path)
        if m:
            self._send(
                {
                    "success": True,
                    "message": "",
                    "data": {"id": int(m.group(1)), "username": "root", "role": 100},
                }
            )
            return

        self._send({"success": False, "message": f"no mock for {path}"}, 404)


def main() -> int:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 18899
    server = HTTPServer(("127.0.0.1", port), Handler)
    print(f"mock new-api on 127.0.0.1:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
