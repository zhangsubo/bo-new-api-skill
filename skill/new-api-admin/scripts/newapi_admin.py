#!/usr/bin/env python3
"""new-api Admin API CLI — read-only by default.

Talks to the new-api dashboard/Admin API (QuantumNous/new-api).
Every endpoint used here was verified against upstream source at commit
04dfcbb7128982d78b63a2ecb15f6d20c7305f44 (image tag v1.0.0-rc.52).

Credentials come from the environment ONLY (never argv, never a literal):
    NEW_API_BASE_URL   base URL, no trailing slash, no /api suffix
    NEW_API_TOKEN      PAT (nap_*) or dashboard JWT
    NEW_API_USER_ID    optional, sent as the legacy New-Api-User header
    NEW_API_TIMEOUT    optional seconds, default 30
    NEW_API_PAGE_SIZE  optional default page size, default 100

Standard library only. No third-party dependencies.

Exit codes:
    0  success (envelope success == true)
    1  API returned success == false
    2  usage / configuration error
    3  transport error (DNS, connect, timeout, TLS)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

EXIT_OK = 0
EXIT_API_ERROR = 1
EXIT_USAGE = 2
EXIT_TRANSPORT = 3

DEFAULT_TIMEOUT = 30
DEFAULT_PAGE_SIZE = 100

# Log type constants, from upstream model/log.go
LOG_TYPE_UNKNOWN = 0
LOG_TYPE_CONSUME = 2
LOG_TYPE_MANAGE = 3


class ConfigError(Exception):
    """Missing or unusable environment configuration."""


class TransportError(Exception):
    """The request never produced a usable HTTP response."""


class ApiError(Exception):
    """The server answered, but the envelope reported success == false."""

    def __init__(self, message: str, code: str = "", payload: object = None) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.payload = payload


def load_config() -> tuple[str, str, str, int, int]:
    """Read credentials from the environment. Raises ConfigError if unusable."""
    base_url = (os.environ.get("NEW_API_BASE_URL") or "").strip()
    token = (os.environ.get("NEW_API_TOKEN") or "").strip()

    if not base_url:
        raise ConfigError(
            "NEW_API_BASE_URL is not set. Export it, e.g. "
            "export NEW_API_BASE_URL='https://new-api.example.com'"
        )
    if not token:
        raise ConfigError(
            "NEW_API_TOKEN is not set. Export a PAT (nap_*) or a dashboard JWT."
        )

    base_url = base_url.rstrip("/")
    if base_url.endswith("/api"):
        base_url = base_url[: -len("/api")]

    user_id = (os.environ.get("NEW_API_USER_ID") or "").strip()

    try:
        timeout = int(os.environ.get("NEW_API_TIMEOUT") or DEFAULT_TIMEOUT)
    except ValueError:
        timeout = DEFAULT_TIMEOUT
    if timeout <= 0:
        timeout = DEFAULT_TIMEOUT

    try:
        page_size = int(os.environ.get("NEW_API_PAGE_SIZE") or DEFAULT_PAGE_SIZE)
    except ValueError:
        page_size = DEFAULT_PAGE_SIZE
    if page_size <= 0:
        page_size = DEFAULT_PAGE_SIZE

    return base_url, token, user_id, timeout, page_size


class NewApiClient:
    """Minimal read-only client for the new-api dashboard API."""

    def __init__(
        self,
        base_url: str,
        token: str,
        user_id: str = "",
        timeout: int = DEFAULT_TIMEOUT,
    ) -> None:
        self.base_url = base_url
        self.token = token
        self.user_id = user_id
        self.timeout = timeout

    def request(
        self,
        method: str,
        path: str,
        query: dict[str, object] | None = None,
    ) -> dict:
        """Issue one request and return the parsed envelope.

        Raises TransportError on network failure, ApiError when the envelope
        reports success == false.
        """
        url = f"{self.base_url}{path}"
        clean_query = {
            k: v for k, v in (query or {}).items() if v is not None and v != ""
        }
        if clean_query:
            url = f"{url}?{urllib.parse.urlencode(clean_query, doseq=True)}"

        headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/json",
            "User-Agent": "bo-new-api-skill/0.1.0",
        }
        if self.user_id:
            # Deprecated upstream; kept only for older deployments.
            headers["New-Api-User"] = self.user_id

        req = urllib.request.Request(url, headers=headers, method=method)

        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                status = resp.getcode()
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise self._http_error_to_api_error(exc.code, body) from exc
        except urllib.error.URLError as exc:
            raise TransportError(f"request to {url} failed: {exc.reason}") from exc
        except (TimeoutError, OSError) as exc:
            raise TransportError(f"request to {url} failed: {exc}") from exc

        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise TransportError(
                f"non-JSON response from {url} (HTTP {status}): {raw[:400]}"
            ) from exc

        if not isinstance(payload, dict):
            raise TransportError(f"unexpected response shape from {url}: {type(payload).__name__}")

        # new-api signals business failure in the envelope, often with HTTP 200.
        if payload.get("success") is not True:
            message = str(payload.get("message") or "request failed")
            code = str(payload.get("code") or "")
            raise ApiError(message, code, payload)

        return payload

    @staticmethod
    def _http_error_to_api_error(status: int, body: str) -> ApiError:
        """Map a non-2xx response into ApiError, keeping envelope detail."""
        code = ""
        message = f"HTTP {status}"
        try:
            parsed = json.loads(body)
            if isinstance(parsed, dict):
                message = str(parsed.get("message") or message)
                code = str(parsed.get("code") or "")
        except json.JSONDecodeError:
            snippet = body.strip()[:300]
            if snippet:
                message = f"HTTP {status}: {snippet}"
        return ApiError(message, code, {"http_status": status, "body": body[:2000]})


# --------------------------------------------------------------------------
# Output helpers
# --------------------------------------------------------------------------


def emit(data: object, as_json: bool = True) -> None:
    """Print a result. JSON by default; a compact table otherwise."""
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=False))
        return
    if isinstance(data, dict):
        rows = data.get("items")
        if isinstance(rows, list):
            print(f"total={data.get('total')} page={data.get('page')} page_size={data.get('page_size')}")
            for row in rows:
                if isinstance(row, dict):
                    cells = " | ".join(f"{k}={v}" for k, v in row.items() if v is not None)
                    print(cells)
                else:
                    print(row)
        else:
            for key, value in data.items():
                print(f"{key} = {value}")
    elif isinstance(data, list):
        for row in data:
            if isinstance(row, dict):
                print(" | ".join(f"{k}={v}" for k, v in row.items() if v is not None))
            else:
                print(row)
    else:
        print(data)


def unwrap(payload: dict) -> object:
    """Return the envelope's data field."""
    return payload.get("data")


# --------------------------------------------------------------------------
# Subcommand implementations
# --------------------------------------------------------------------------


def cmd_status(client: NewApiClient, args: argparse.Namespace) -> object:
    return unwrap(client.request("GET", "/api/status"))


def cmd_channels(client: NewApiClient, args: argparse.Namespace) -> object:
    if args.id:
        return unwrap(client.request("GET", f"/api/channel/{args.id}"))

    query: dict[str, object] = {
        "p": args.page,
        "page_size": args.page_size,
        "sort_by": args.sort_by,
        "sort_order": args.sort_order,
        "group": args.group,
        "status": args.status,
        "type": args.type,
    }
    if args.tag_mode:
        query["tag_mode"] = "true"
    return unwrap(client.request("GET", "/api/channel/", query))


def cmd_channel_search(client: NewApiClient, args: argparse.Namespace) -> object:
    query: dict[str, object] = {
        "p": args.page,
        "page_size": args.page_size,
        "keyword": args.keyword,
        "group": args.group,
        "model": args.model,
        "status": args.status,
    }
    return unwrap(client.request("GET", "/api/channel/search", query))


def cmd_users(client: NewApiClient, args: argparse.Namespace) -> object:
    if args.id:
        return unwrap(client.request("GET", f"/api/user/{args.id}"))

    query: dict[str, object] = {
        "p": args.page,
        "page_size": args.page_size,
        "sort_by": args.sort_by,
        "sort_order": args.sort_order,
    }
    if args.keyword:
        return unwrap(
            client.request("GET", "/api/user/search", {**query, "keyword": args.keyword})
        )
    return unwrap(client.request("GET", "/api/user/", query))


def cmd_tokens(client: NewApiClient, args: argparse.Namespace) -> object:
    if args.id:
        return unwrap(client.request("GET", f"/api/token/{args.id}"))
    query: dict[str, object] = {
        "p": args.page,
        "page_size": args.page_size,
        "keyword": args.keyword,
    }
    return unwrap(client.request("GET", "/api/token/search" if args.keyword else "/api/token/", query))


def cmd_logs(client: NewApiClient, args: argparse.Namespace) -> object:
    query: dict[str, object] = {
        "p": args.page,
        "page_size": args.page_size,
        "type": args.type,
        "username": args.username,
        "model_name": args.model_name,
        "token_name": args.token_name,
        "group": args.group,
        "channel": args.channel,
        "request_id": args.request_id,
        "start_timestamp": args.start_timestamp,
        "end_timestamp": args.end_timestamp,
    }
    return unwrap(client.request("GET", "/api/log/", query))


def cmd_log_stats(client: NewApiClient, args: argparse.Namespace) -> object:
    query: dict[str, object] = {
        "type": args.type,
        "start_timestamp": args.start_timestamp,
        "end_timestamp": args.end_timestamp,
    }
    return unwrap(client.request("GET", "/api/log/stat", query))


def cmd_options(client: NewApiClient, args: argparse.Namespace) -> object:
    return unwrap(client.request("GET", "/api/option/"))


def cmd_groups(client: NewApiClient, args: argparse.Namespace) -> object:
    return unwrap(client.request("GET", "/api/group/"))


def cmd_models(client: NewApiClient, args: argparse.Namespace) -> object:
    query: dict[str, object] = {"p": args.page, "page_size": args.page_size}
    return unwrap(client.request("GET", "/api/models/", query))


def cmd_vendors(client: NewApiClient, args: argparse.Namespace) -> object:
    query: dict[str, object] = {"p": args.page, "page_size": args.page_size}
    return unwrap(client.request("GET", "/api/vendors/", query))


def cmd_audit(client: NewApiClient, args: argparse.Namespace) -> object:
    query: dict[str, object] = {"p": args.page, "page_size": args.page_size}
    return unwrap(client.request("GET", "/api/audit/self", query))


def cmd_permissions(client: NewApiClient, args: argparse.Namespace) -> object:
    return unwrap(client.request("GET", "/api/authz/catalog"))


def cmd_raw_get(client: NewApiClient, args: argparse.Namespace) -> object:
    """Escape hatch: GET any dashboard path. Still read-only."""
    path = args.path if args.path.startswith("/") else f"/{args.path}"
    query = {}
    for item in args.query or []:
        if "=" not in item:
            raise ConfigError(f"--query expects key=value, got {item!r}")
        key, value = item.split("=", 1)
        query[key] = value
    return unwrap(client.request("GET", path, query))


# --------------------------------------------------------------------------
# Argument parsing
# --------------------------------------------------------------------------


def add_pagination(parser: argparse.ArgumentParser, page_size: int) -> None:
    # default=None so the env-provided page size can be applied later, while an
    # explicit --page-size still wins.
    parser.add_argument("--page", "-p", type=int, default=1, help="page number, 1-based (query param 'p')")
    parser.add_argument(
        "--page-size",
        type=int,
        default=None,
        help=f"items per page (query param 'page_size'), default {page_size}",
    )


def build_parser(page_size: int) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="newapi_admin.py",
        description="Read-only CLI for the new-api dashboard/Admin API.",
        epilog="Credentials are read from the environment only (NEW_API_BASE_URL, NEW_API_TOKEN).",
    )
    parser.add_argument(
        "--table",
        action="store_true",
        help="print a compact table instead of JSON",
    )
    # Same flag on every subcommand, so both `cli --table status` and
    # `cli status --table` work. SUPPRESS keeps the subparser from
    # overwriting the main parser's value when the flag is not repeated.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--table",
        action="store_true",
        default=argparse.SUPPRESS,
        help="print a compact table instead of JSON",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("status", parents=[common], help="instance status/version (no auth required)")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("channels", parents=[common], help="list channels, or one channel with --id")
    add_pagination(p, page_size)
    p.add_argument("--id", type=int, help="single channel id")
    p.add_argument("--sort-by", default="", help="sort column, e.g. id, name, created_time")
    p.add_argument("--sort-order", default="", help="asc or desc")
    p.add_argument("--group", default="", help="filter by group")
    p.add_argument("--status", type=int, default=None, help="-1 all, 1 enabled, 0 disabled")
    p.add_argument("--type", type=int, default=None, help="filter by channel type id")
    p.add_argument("--tag-mode", action="store_true", help="group results by tag")
    p.set_defaults(func=cmd_channels)

    p = sub.add_parser("channel-search", parents=[common], help="search channels by keyword/model")
    add_pagination(p, page_size)
    p.add_argument("--keyword", default="", help="search keyword")
    p.add_argument("--group", default="", help="filter by group")
    p.add_argument("--model", default="", help="filter by model")
    p.add_argument("--status", type=int, default=None, help="-1 all, 1 enabled, 0 disabled")
    p.set_defaults(func=cmd_channel_search)

    p = sub.add_parser("users", parents=[common], help="list users, or one user with --id")
    add_pagination(p, page_size)
    p.add_argument("--id", type=int, help="single user id")
    p.add_argument("--keyword", default="", help="search keyword (uses /api/user/search)")
    p.add_argument("--sort-by", default="", help="sort column, e.g. id, username, quota")
    p.add_argument("--sort-order", default="", help="asc or desc")
    p.set_defaults(func=cmd_users)

    p = sub.add_parser("tokens", parents=[common], help="list API tokens (key material is never returned)")
    add_pagination(p, page_size)
    p.add_argument("--id", type=int, help="single token id")
    p.add_argument("--keyword", default="", help="search keyword")
    p.set_defaults(func=cmd_tokens)

    p = sub.add_parser("logs", parents=[common], help="list logs")
    add_pagination(p, page_size)
    p.add_argument(
        "--type",
        type=int,
        default=LOG_TYPE_UNKNOWN,
        help=f"log type: 0 all, {LOG_TYPE_CONSUME} consume, {LOG_TYPE_MANAGE} manage",
    )
    p.add_argument("--username", default="", help="filter by username (admin only)")
    p.add_argument("--model-name", default="", help="filter by model name")
    p.add_argument("--token-name", default="", help="filter by token name")
    p.add_argument("--group", default="", help="filter by group")
    p.add_argument("--channel", type=int, default=None, help="filter by channel id (admin only)")
    p.add_argument("--request-id", default="", help="filter by request id")
    p.add_argument("--start-timestamp", type=int, default=None, help="unix seconds, inclusive")
    p.add_argument("--end-timestamp", type=int, default=None, help="unix seconds, inclusive")
    p.set_defaults(func=cmd_logs)

    p = sub.add_parser("log-stats", parents=[common], help="aggregated log statistics")
    p.add_argument("--type", type=int, default=LOG_TYPE_UNKNOWN, help="0 all, 2 consume, 3 manage")
    p.add_argument("--start-timestamp", type=int, default=None, help="unix seconds")
    p.add_argument("--end-timestamp", type=int, default=None, help="unix seconds")
    p.set_defaults(func=cmd_log_stats)

    p = sub.add_parser("options", parents=[common], help="system options (root only)")
    p.set_defaults(func=cmd_options)

    p = sub.add_parser("groups", parents=[common], help="list groups")
    p.set_defaults(func=cmd_groups)

    p = sub.add_parser("models", parents=[common], help="model metadata")
    add_pagination(p, page_size)
    p.set_defaults(func=cmd_models)

    p = sub.add_parser("vendors", parents=[common], help="vendor metadata")
    add_pagination(p, page_size)
    p.set_defaults(func=cmd_vendors)

    p = sub.add_parser("audit", parents=[common], help="own audit log")
    add_pagination(p, page_size)
    p.set_defaults(func=cmd_audit)

    p = sub.add_parser("permissions", parents=[common], help="scope catalog grantable to this account")
    p.set_defaults(func=cmd_permissions)

    p = sub.add_parser("get", parents=[common], help="raw GET against any dashboard path (read-only)")
    p.add_argument("path", help="e.g. /api/channel/")
    p.add_argument("--query", action="append", help="key=value (repeatable)")
    p.set_defaults(func=cmd_raw_get)

    return parser


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)

    # Parse args BEFORE reading the environment so --help and argument errors
    # work without any credentials configured.
    parser = build_parser(DEFAULT_PAGE_SIZE)
    args = parser.parse_args(argv)

    try:
        base_url, token, user_id, timeout, page_size = load_config()
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE

    # An explicit --page-size wins over the environment default.
    if getattr(args, "page_size", None) is None:
        args.page_size = page_size

    client = NewApiClient(base_url, token, user_id, timeout)

    try:
        result = args.func(client, args)
    except ApiError as exc:
        print(
            json.dumps(
                {"success": False, "error": exc.message, "code": exc.code},
                ensure_ascii=False,
                indent=2,
            ),
            file=sys.stderr,
        )
        return EXIT_API_ERROR
    except TransportError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_TRANSPORT
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE

    emit(result, as_json=not args.table)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
