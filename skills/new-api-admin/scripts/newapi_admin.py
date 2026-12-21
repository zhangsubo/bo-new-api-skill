#!/usr/bin/env python3
"""new-api Admin API CLI — read-only.

Talks to the new-api dashboard/Admin API (QuantumNous/new-api).
Every endpoint used here was verified against upstream source at commit
04dfcbb7128982d78b63a2ecb15f6d20c7305f44 (image tag v1.0.0-rc.52).

Credentials come from the environment ONLY (never argv, never a literal):
    NEW_API_BASE_URL   base URL, no trailing slash, no /api suffix
    NEW_API_TOKEN      PAT (nap_*) or dashboard JWT, unused for status
    NEW_API_USER_ID    optional, sent as the legacy New-Api-User header
    NEW_API_TIMEOUT    optional seconds, default 30
    NEW_API_PAGE_SIZE  optional default page size, default 100

Standard library only. No third-party dependencies.

Exit codes:
    0  success (envelope success == true)
    1  HTTP or API failure
    2  usage / configuration error
    3  transport error (DNS, connect, timeout, TLS, invalid response)
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import re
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
    """Only expose stable identifiers, never a server-supplied error message."""

    def __init__(self, status: int, code: object = None) -> None:
        super().__init__(f"HTTP {status}: request failed")
        self.status = status
        self.code = code if isinstance(code, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{1,79}", code) else ""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """The target may be another origin or an operation disguised as a GET."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def positive_int(raw: str) -> int:
    value = int(raw)
    if value < 1:
        raise ValueError("expected a positive integer")
    return value


def load_config(anonymous: bool = False) -> tuple[str, str, str, int, int]:
    base_url = (os.environ.get("NEW_API_BASE_URL") or "").strip().rstrip("/")
    if not base_url:
        raise ConfigError("NEW_API_BASE_URL is not set")
    try:
        url = urllib.parse.urlsplit(base_url)
        if (
            url.scheme not in {"http", "https"} or not url.hostname or url.port == 0
            or url.username is not None or "?" in base_url or "#" in base_url
            or "\\" in base_url or not base_url.isascii() or not base_url.isprintable()
            or " " in base_url
        ):
            raise ValueError
    except ValueError:
        raise ConfigError("NEW_API_BASE_URL must be an HTTP(S) root URL without credentials or query") from None
    if base_url.endswith("/api"):
        base_url = base_url[:-4]

    token = user_id = ""
    if not anonymous:
        token = (os.environ.get("NEW_API_TOKEN") or "").strip()
        user_id = (os.environ.get("NEW_API_USER_ID") or "").strip()
        if not token or not token.isascii() or not token.isprintable() or " " in token:
            raise ConfigError("NEW_API_TOKEN is missing or invalid")
        if user_id and not re.fullmatch(r"[1-9][0-9]*", user_id):
            raise ConfigError("NEW_API_USER_ID must be a positive integer")

    try:
        timeout = positive_int(os.environ.get("NEW_API_TIMEOUT") or str(DEFAULT_TIMEOUT))
        page_size = positive_int(os.environ.get("NEW_API_PAGE_SIZE") or str(DEFAULT_PAGE_SIZE))
    except ValueError:
        raise ConfigError("NEW_API_TIMEOUT and NEW_API_PAGE_SIZE must be positive integers") from None
    return base_url, token, user_id, timeout, page_size


class NewApiClient:
    """Only the named command handlers below choose paths."""

    def __init__(self, base_url: str, token: str, user_id: str = "", timeout: int = DEFAULT_TIMEOUT) -> None:
        self.base_url = base_url
        self.token = token
        self.user_id = user_id
        self.timeout = timeout
        self.opener = urllib.request.build_opener(NoRedirect())

    def get(self, path: str, query: dict[str, object] | None = None) -> object:
        url = self.base_url + path
        params = {k: v for k, v in (query or {}).items() if v is not None and v != ""}
        if params:
            url += "?" + urllib.parse.urlencode(params)

        req = urllib.request.Request(url, headers={
            "Accept": "application/json", "User-Agent": "bo-new-api-skill/0.1.0",
        })
        if path != "/api/status":
            req.add_unredirected_header("Authorization", f"Bearer {self.token}")
            if self.user_id:
                req.add_unredirected_header("New-Api-User", self.user_id)

        try:
            try:
                with self.opener.open(req, timeout=self.timeout) as resp:
                    status = resp.getcode()
                    raw = resp.read()
            except urllib.error.HTTPError as exc:
                with exc:
                    status = exc.code
                    raw = exc.read(65536)
        except (OSError, http.client.HTTPException, ValueError, OverflowError):
            raise TransportError("HTTP request failed. Check connectivity, TLS and timeout.") from None

        try:
            payload = json.loads(raw)
        except (ValueError, RecursionError):
            payload = None
        if not 200 <= status < 300:
            raise ApiError(status, payload.get("code") if isinstance(payload, dict) else None)
        if not isinstance(payload, dict) or type(payload.get("success")) is not bool:
            raise TransportError(f"invalid API response (HTTP {status})")
        if not payload["success"]:
            raise ApiError(status, payload.get("code"))
        return payload.get("data")


# Project fields before either formatter sees the response. In particular, channel
# overrides and log content can hold encoded JSON, headers and other credentials.
CHANNEL_FIELDS = "id name type status models group tag priority weight balance balance_updated_time used_quota auto_ban response_time test_time"
FIELDS = {
    "channels": CHANNEL_FIELDS,
    "channel-search": CHANNEL_FIELDS,
    "users": "id username display_name role status quota used_quota request_count group created_at last_login_at",
    "tokens": "id user_id name status created_time accessed_time expired_time remain_quota unlimited_quota used_quota group",
    "logs": "id type created_at user_id username token_name model_name channel channel_name group prompt_tokens completion_tokens quota request_id upstream_request_id use_time is_stream",
    "models": "id model_name vendor_id status sync_official created_time updated_time square_state",
    "vendors": "id name status created_time updated_time model_count",
    "audit": "id event_id user_id username actor_role created_at category action auth_method method status success request_id",
    "status": "version start_time system_name email_verification github_oauth discord_oauth linuxdo_oauth telegram_oauth turnstile_check theme",
    "log-stats": "quota rpm tpm",
}
RATIO_OPTIONS = {
    "ModelRatio", "ModelPrice", "CompletionRatio", "GroupRatio", "CacheRatio",
    "CacheCreationRatio", "ImageRatio", "AudioRatio", "AudioCompletionRatio",
}


def select_fields(row: dict, names: str) -> dict:
    return {k: row[k] for k in names.split()
            if k in row and isinstance(row[k], (str, int, float, bool, type(None)))}


def numeric_map(value: object) -> dict:
    if not isinstance(value, dict):
        return {}
    return {k: v for k, v in value.items() if type(v) in (float, int)}


def safe_options(rows: list) -> list:
    result = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("key"), str):
            continue
        key, value = row["key"], row.get("value")
        if key in RATIO_OPTIONS:
            if isinstance(value, str):
                try:
                    value = json.loads(value)
                except (ValueError, RecursionError):
                    continue
            value = numeric_map(value)
        elif key not in {"SystemName", "QuotaPerUnit", "DisplayInCurrencyEnabled"} or not isinstance(value, (str, int, float)):
            continue
        result.append({"key": key, "value": value})
    return result


def safe_catalog(data: dict) -> dict:
    resources = []
    for resource in data.get("resources", []):
        entry = select_fields(resource, "resource label_key")
        entry["actions"] = [select_fields(action, "action label_key") for action in resource.get("actions", [])]
        resources.append(entry)
    roles = []
    for role in data.get("roles", []):
        entry = select_fields(role, "key name built_in superuser")
        entry["grants"] = {
            resource: {action: flag for action, flag in grants.items() if isinstance(flag, bool)}
            for resource, grants in role.get("grants", {}).items() if isinstance(grants, dict)
        }
        roles.append(entry)
    return {"resources": resources, "roles": roles}


def select_output(command: str, data: object) -> object:
    if command == "options" and isinstance(data, list):
        return safe_options(data)
    if command == "groups" and isinstance(data, list):
        return [name for name in data if isinstance(name, str)]
    if not isinstance(data, dict):
        raise TransportError("unexpected response data")
    if command == "permissions":
        try:
            return safe_catalog(data)
        except (TypeError, AttributeError, KeyError):
            raise TransportError("unexpected permission catalog") from None
    if command not in FIELDS:
        raise TransportError("unexpected response data")
    fields = FIELDS[command]
    if "items" not in data:
        return select_fields(data, fields)
    page = select_fields(data, "total page page_size")
    items = data["items"]
    if items is not None and not isinstance(items, list):
        raise TransportError("unexpected paginated response")
    page["items"] = [select_fields(row, fields) for row in items or [] if isinstance(row, dict)]
    for key in ("type_counts", "vendor_counts"):
        if key in data:
            page[key] = numeric_map(data[key])
    return page


# Also protect against credentials accidentally embedded in otherwise public names.
CREDENTIAL = re.compile(r"(?i)bearer\s+\S+|nap_[\w-]+|sk-[a-z0-9_-]{12,}|eyJ[\w-]+\.[\w-]+\.[\w-]+")


def redact(value: object, token: str) -> object:
    if isinstance(value, dict):
        return {redact(k, token): redact(v, token) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v, token) for v in value]
    if isinstance(value, str):
        if token and token in value:
            return "[redacted]"
        return CREDENTIAL.sub("[redacted]", "".join(c if c.isprintable() else " " for c in value))
    return value


def emit(data: object, as_json: bool = True) -> None:
    """Print a result. JSON by default; a compact table otherwise."""
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=False))
        return
    if isinstance(data, dict):
        rows = data.get("items")
        if isinstance(rows, list):
            print(" ".join(f"{key}={data[key]}" for key in ("total", "page", "page_size") if key in data))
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


# --------------------------------------------------------------------------
# Subcommand implementations
# --------------------------------------------------------------------------


def cmd_status(client: NewApiClient, args: argparse.Namespace) -> object:
    return client.get("/api/status")


def cmd_channels(client: NewApiClient, args: argparse.Namespace) -> object:
    if args.id:
        return client.get(f"/api/channel/{args.id}")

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
    return client.get("/api/channel/", query)


def cmd_channel_search(client: NewApiClient, args: argparse.Namespace) -> object:
    query: dict[str, object] = {
        "p": args.page,
        "page_size": args.page_size,
        "keyword": args.keyword,
        "group": args.group,
        "model": args.model,
        "status": args.status,
    }
    return client.get("/api/channel/search", query)


def cmd_users(client: NewApiClient, args: argparse.Namespace) -> object:
    if args.id:
        return client.get(f"/api/user/{args.id}")

    query: dict[str, object] = {
        "p": args.page,
        "page_size": args.page_size,
        "sort_by": args.sort_by,
        "sort_order": args.sort_order,
    }
    if args.keyword:
        return client.get("/api/user/search", {**query, "keyword": args.keyword})
    return client.get("/api/user/", query)


def cmd_tokens(client: NewApiClient, args: argparse.Namespace) -> object:
    if args.id:
        return client.get(f"/api/token/{args.id}")
    query: dict[str, object] = {
        "p": args.page,
        "page_size": args.page_size,
        "keyword": args.keyword,
    }
    return client.get("/api/token/search" if args.keyword else "/api/token/", query)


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
    return client.get("/api/log/", query)


def cmd_log_stats(client: NewApiClient, args: argparse.Namespace) -> object:
    query: dict[str, object] = {
        "type": args.type,
        "start_timestamp": args.start_timestamp,
        "end_timestamp": args.end_timestamp,
    }
    return client.get("/api/log/stat", query)


def cmd_options(client: NewApiClient, args: argparse.Namespace) -> object:
    return client.get("/api/option/")


def cmd_groups(client: NewApiClient, args: argparse.Namespace) -> object:
    return client.get("/api/group/")


def cmd_models(client: NewApiClient, args: argparse.Namespace) -> object:
    query: dict[str, object] = {"p": args.page, "page_size": args.page_size}
    return client.get("/api/models/", query)


def cmd_vendors(client: NewApiClient, args: argparse.Namespace) -> object:
    query: dict[str, object] = {"p": args.page, "page_size": args.page_size}
    return client.get("/api/vendors/", query)


def cmd_audit(client: NewApiClient, args: argparse.Namespace) -> object:
    query: dict[str, object] = {"p": args.page, "page_size": args.page_size}
    return client.get("/api/audit/self", query)


def cmd_permissions(client: NewApiClient, args: argparse.Namespace) -> object:
    return client.get("/api/authz/catalog")


class SafeParser(argparse.ArgumentParser):
    # Subparsers inherit this class, not the parent's allow_abbrev setting.
    def __init__(self, *args, **kwargs):
        super().__init__(*args, allow_abbrev=False, **kwargs)

    def error(self, message):
        # argparse may include an unknown option's value or the entire argv.
        self.exit(EXIT_USAGE, f"{self.prog}: invalid arguments; see --help\n")


def add_pagination(parser: argparse.ArgumentParser, page_size: int) -> None:
    # default=None so the env-provided page size can be applied later, while an
    # explicit --page-size still wins.
    parser.add_argument("--page", "-p", type=positive_int, default=1, help="page number, 1-based (query param 'p')")
    parser.add_argument(
        "--page-size",
        type=positive_int,
        default=None,
        help=f"items per page (query param 'page_size'), default {page_size}",
    )


def build_parser(page_size: int) -> argparse.ArgumentParser:
    parser = SafeParser(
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
    common = SafeParser(add_help=False)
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
    p.add_argument("--id", type=positive_int, help="single channel id")
    p.add_argument("--sort-by", default="", help="channel sort column",
                   choices=("id", "name", "priority", "balance", "response_time", "test_time"))
    p.add_argument("--sort-order", default="", choices=("asc", "desc"))
    p.add_argument("--group", default="", help="filter by group")
    p.add_argument("--status", type=int, choices=(-1, 0, 1), default=None, help="-1 all, 1 enabled, 0 disabled")
    p.add_argument("--type", type=int, default=None, help="filter by channel type id")
    p.add_argument("--tag-mode", action="store_true", help="paginate tags, return all channels in those tags")
    p.set_defaults(func=cmd_channels)

    p = sub.add_parser("channel-search", parents=[common], help="search channels by keyword/model")
    add_pagination(p, page_size)
    p.add_argument("--keyword", default="", help="search keyword")
    p.add_argument("--group", default="", help="filter by group")
    p.add_argument("--model", default="", help="filter by model")
    p.add_argument("--status", type=int, choices=(-1, 0, 1), default=None, help="-1 all, 1 enabled, 0 disabled")
    p.set_defaults(func=cmd_channel_search)

    p = sub.add_parser("users", parents=[common], help="list users, or one user with --id")
    add_pagination(p, page_size)
    target = p.add_mutually_exclusive_group()
    target.add_argument("--id", type=positive_int, help="single user id")
    target.add_argument("--keyword", default="", help="search keyword (uses /api/user/search)")
    p.add_argument("--sort-by", default="", help="user sort column",
                   choices=("id", "username", "quota", "group", "created_at", "last_login_at"))
    p.add_argument("--sort-order", default="", choices=("asc", "desc"))
    p.set_defaults(func=cmd_users)

    p = sub.add_parser("tokens", parents=[common], help="list the current account's API tokens only")
    add_pagination(p, page_size)
    target = p.add_mutually_exclusive_group()
    target.add_argument("--id", type=positive_int, help="single token id")
    target.add_argument("--keyword", default="", help="search keyword")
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
    p.add_argument("--channel", type=positive_int, default=None, help="filter by channel id (admin only)")
    p.add_argument("--request-id", default="", help="filter by request id")
    p.add_argument("--start-timestamp", type=int, default=None, help="unix seconds, inclusive")
    p.add_argument("--end-timestamp", type=int, default=None, help="unix seconds, inclusive")
    p.set_defaults(func=cmd_logs)

    p = sub.add_parser("log-stats", parents=[common], help="consumption quota for the range and RPM/TPM for the last 60 seconds")
    p.add_argument("--type", type=int, default=LOG_TYPE_CONSUME, choices=(LOG_TYPE_CONSUME,),
                   help="consumption only. The time range applies to quota, RPM/TPM cover the last 60 seconds")
    p.add_argument("--start-timestamp", type=int, default=None, help="unix seconds")
    p.add_argument("--end-timestamp", type=int, default=None, help="unix seconds")
    p.set_defaults(func=cmd_log_stats)

    p = sub.add_parser("options", parents=[common], help="selected pricing and system options (root only)")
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

    p = sub.add_parser("permissions", parents=[common], help="role permission schema, not personal PAT grants")
    p.set_defaults(func=cmd_permissions)

    return parser


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if any(arg.split("=", 1)[0] == "--token" for arg in argv):
        print("error: credentials must come from NEW_API_TOKEN", file=sys.stderr)
        return EXIT_USAGE
    args = build_parser(DEFAULT_PAGE_SIZE).parse_args(argv)

    try:
        base_url, token, user_id, timeout, page_size = load_config(anonymous=args.command == "status")
        if token and any(
            isinstance(value, str) and (value == token or (len(token) >= 12 and token in value))
            for key, value in vars(args).items() if key != "command"
        ):
            raise ConfigError("do not use the dashboard credential as a filter")
        if getattr(args, "page_size", None) is None:
            args.page_size = page_size
        if getattr(args, "id", None) and args.command == "channels" and (
            args.group or args.status is not None or args.type is not None or args.tag_mode
        ):
            raise ConfigError("--id cannot be combined with channel filters")
        client = NewApiClient(base_url, token, user_id, timeout)
        result = select_output(args.command, args.func(client, args))
    except ApiError as exc:
        error = {"success": False, "error": str(exc), "code": exc.code, "http_status": exc.status}
        print(json.dumps(redact(error, token), ensure_ascii=False), file=sys.stderr)
        return EXIT_API_ERROR
    except TransportError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_TRANSPORT
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE

    emit(redact(result, token), as_json=not args.table)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
