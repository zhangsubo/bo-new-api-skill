#!/usr/bin/env python3
"""Loopback-only fixtures for the read-only CLI. Never use real credentials."""

from __future__ import annotations

import argparse
import json
import re
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

# These rows intentionally include fields that must not appear in CLI output.
PRIVATE_MARKER = "private-review-field"
CHANNELS = [
    {"id": 1, "name": "openai-main", "group": "default", "models": "gpt-4o", "type": 1,
     "status": 1, "tag": "primary", "header_override": json.dumps({"custom": PRIVATE_MARKER})},
    {"id": 2, "name": "backup", "group": "default", "models": "gpt-4o-mini", "type": 1,
     "status": 2, "tag": "primary", "param_override": PRIVATE_MARKER},
]
USERS = [
    {"id": 1, "username": "root", "role": 100, "setting": PRIVATE_MARKER},
    {"id": 2, "username": "alice", "role": 1, "status": 1, "quota": 123, "email": PRIVATE_MARKER},
]
TOKENS = [{"id": 1, "user_id": 1, "name": "default", "status": 1, "key": PRIVATE_MARKER}]
LOGS = [
    {"id": 99, "type": 2, "username": "alice", "model_name": "gpt-4o", "token_name": "default",
     "channel": 1, "quota": 100, "request_id": "req1", "other": PRIVATE_MARKER, "content": PRIVATE_MARKER},
    {"id": 98, "type": 3, "username": "root", "content": PRIVATE_MARKER},
]
LISTS = {
    "/api/channel/": CHANNELS, "/api/channel/search": CHANNELS,
    "/api/user/": USERS, "/api/user/search": USERS,
    "/api/token/": TOKENS, "/api/token/search": TOKENS,
    "/api/log/": LOGS,
    "/api/models/": [{"id": 1, "model_name": "gpt-4o", "vendor_id": 1}],
    "/api/vendors/": [{"id": 1, "name": "vendor"}],
    "/api/audit/self": [{"id": 1, "action": "login", "success": True, "ip": PRIVATE_MARKER}],
}
SINGLE = {
    "/api/status": {"version": "v1.0.0-rc.52", "system_name": "mock", "server_address": PRIVATE_MARKER},
    "/api/group/": ["default", "vip"],
    "/api/option/": [{"key": "SystemName", "value": "mock"}, {"key": "ModelRatio", "value": '{"demo":2}'},
                     {"key": "PrivateSetting", "value": PRIVATE_MARKER}],
    "/api/log/stat": {"quota": 100, "rpm": 1, "tpm": 30},
    "/api/authz/catalog": {
        "resources": [{"resource": "channel", "actions": [{"action": "read"}]}],
        "roles": [{"key": "admin", "grants": {"channel": {"read": True}}}],
    },
}


def page(path: str, query: dict[str, str]) -> dict:
    rows = LISTS[path]
    keyword = query.get("keyword", "").lower()
    if keyword:
        rows = [row for row in rows if keyword in row.get("username", row.get("name", "")).lower()]
    for key in ("group", "username", "model_name", "token_name", "request_id", "channel"):
        if key in query:
            rows = [row for row in rows if str(row.get(key)) == query[key]]
    if query.get("model"):
        rows = [row for row in rows if query["model"] in row["models"]]
    if query.get("type") not in (None, "0"):
        rows = [row for row in rows if str(row["type"]) == query["type"]]
    if query.get("status") in ("0", "1"):
        rows = [row for row in rows if (row["status"] == 1) == (query["status"] == "1")]

    number, size = int(query.get("p", 1)), min(100, int(query.get("page_size", 100)))
    offset = (number - 1) * size
    result = {"total": len(rows), "page": number, "page_size": size, "items": rows[offset:offset + size]}
    if path.startswith("/api/channel/"):
        result["type_counts"] = {"1": len(rows)}
        if path.endswith("/search"):
            del result["page"], result["page_size"]
        elif query.get("tag_mode") == "true":
            tags = list(dict.fromkeys(row["tag"] for row in rows))
            result["total"] = len(tags)
            result["items"] = [row for row in rows if row["tag"] in tags[offset:offset + size]]
    return result


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass  # Never log headers or query strings.

    def _send(self, payload, status=200):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _error(self, status, code):
        self._send({"success": False, "code": code, "message": PRIVATE_MARKER}, status)

    def do_GET(self):
        url = urlsplit(self.path)
        path = url.path
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        if path != "/api/status":
            auth = self.headers.get("Authorization", "")
            if not auth.startswith("Bearer "):
                return self._error(401, "AUTH_TOKEN_EXPIRED")
            token = auth[7:]
            # Simulate credential classes and selected denials, not cryptographic validation.
            if not token.startswith("nap_") and not re.fullmatch(r"[\w-]+\.[\w-]+\.[\w-]+", token):
                return self._error(401, "ACCESS_TOKEN_LEGACY_RETIRED")
            if token.endswith("_role_denied"):
                return self._error(403, "AUTH_INSUFFICIENT_PRIVILEGE")
            if token.endswith("_scope_denied") or (
                path == "/api/option/" and token.startswith("nap_") and "option:read" not in token
            ):
                return self._error(403, "ACCESS_TOKEN_SCOPE_DENIED")

        if path in SINGLE:
            data = SINGLE[path]
        elif path in LISTS:
            data = page(path, query)
        else:
            match = re.fullmatch(r"(/api/(?:channel|user|token)/)(\d+)", path)
            if not match:
                return self._error(404, "NOT_FOUND")
            data = next((row for row in LISTS[match[1]] if row["id"] == int(match[2])), None)
            if data is None:
                return self._error(200, "ITEM_NOT_FOUND")
        self._send({"success": True, "message": "", "data": data})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("port", type=int, nargs="?", default=18899)
    with HTTPServer(("127.0.0.1", parser.parse_args().port), Handler) as server:
        print(f"mock new-api on 127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
