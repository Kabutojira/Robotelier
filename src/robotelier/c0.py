"""Selected-space C0 REST boundary for one reviewed research text at a time."""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import stat
from hashlib import sha256
from http.client import HTTPException
from pathlib import Path
from types import FrameType
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import UUID

from robotelier.utils import ContractError

MAX_TEXT_BYTES = 131_072
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
REQUEST_SECONDS = 10
READ_STATUS: dict[int | None, str] = {401: "denied", 403: "denied", 410: "superseded"}
WRITE_STATUS = READ_STATUS | {409: "conflict", 422: "rejected"}


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req: Request, fp: object, code: int, msg: str, headers: object, newurl: str) -> None:
        return None


def _timeout(signum: int, frame: FrameType | None) -> None:
    raise TimeoutError("C0 request deadline exceeded")


def send(request: Request) -> tuple[int, bytes]:
    """One direct request with no redirect, proxy, or retry; Linux CLI main thread only."""
    previous = signal.signal(signal.SIGALRM, _timeout)
    try:
        signal.setitimer(signal.ITIMER_REAL, REQUEST_SECONDS)
        try:
            with build_opener(ProxyHandler({}), _NoRedirect()).open(request, timeout=REQUEST_SECONDS) as response:
                status: int = response.code
                body: bytes = response.read(MAX_RESPONSE_BYTES + 1)
                if len(body) > MAX_RESPONSE_BYTES:
                    raise OSError("C0 response exceeds limit")
                return status, body
        except HTTPError as exc:
            exc.close()
            return exc.code, b""
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def _uuid(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("not a UUID string")
    if str(UUID(value)) != value:
        raise ValueError("not a canonical UUID")
    return value


def _endpoint(value: str) -> str:
    # Permit the HTTPS instance base or a legacy installation prefix, not a route or bearer-bearing URL.
    if not re.fullmatch(r"https://(?:[A-Za-z0-9.-]+|\[[0-9A-Fa-f:]+\])(?::[0-9]+)?(?:/[A-Za-z0-9._~-]+)*/?", value):
        raise ContractError("C0 endpoint must be an explicit HTTPS base URL without credentials, query or fragment")
    try:
        parts = urlsplit(value)
        if not parts.hostname or parts.port == 0 or {".", ".."}.intersection(parts.path.split("/")):
            raise ValueError
    except ValueError:
        raise ContractError("invalid C0 endpoint") from None
    return value.rstrip("/")


def _text(path: Path) -> tuple[str, str]:
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ContractError("C0 text input must be a regular file")
            raw = stream.read(MAX_TEXT_BYTES + 1)
        text = raw.decode("utf-8")
    except (OSError, UnicodeError):
        raise ContractError("could not read C0 text input as UTF-8") from None
    if len(raw) > MAX_TEXT_BYTES or not text.strip() or "\0" in text or "\r" in text or text.startswith("\ufeff"):
        raise ContractError("C0 input must be nonempty UTF-8/LF text without NUL or BOM, at most 131072 bytes")
    return text, sha256(raw).hexdigest()


def _json_object(body: bytes) -> dict[str, object]:
    data = json.loads(body)
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object")
    return data


def _call(
    endpoint: str, space: str, token: str, route: str, payload: dict[str, str] | None = None
) -> tuple[int | None, bytes]:
    data = json.dumps(payload).encode("ascii") if payload is not None else None
    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {token}",
        "Cache-Control": "no-cache, no-store",
    }
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = Request(f"{endpoint}/api/v1/{route}?space_id={space}", data=data, headers=headers)
    try:
        return send(request)
    except (OSError, HTTPException):
        # Do not log transport exceptions, URLs, credentials or provider bodies.
        return None, b""


def execute(args: argparse.Namespace) -> dict[str, object]:
    endpoint = _endpoint(args.endpoint)
    try:
        space = _uuid(args.space_id)
        version_id = _uuid(args.version_id) if args.action == "readback" else None
    except ValueError:
        raise ContractError("C0 space and version IDs must be canonical UUIDs") from None
    token = os.environ.get("ROBOTELIER_C0_TOKEN", "")
    if not re.fullmatch(r"[!-~]{1,8192}", token):
        raise ContractError("ROBOTELIER_C0_TOKEN must supply one bearer token noninteractively")
    text, digest = _text(args.text_file)
    receipt: dict[str, object] = {"space_id": space, "text_sha256": digest}
    if args.action == "ingest":
        title, key = args.title, args.idempotency_key
        if not title.strip() or len(title) > 160 or not title.isprintable():
            raise ContractError("C0 title must have 1-160 printable characters")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,95}", key):
            raise ContractError("C0 idempotency key must be 1-96 safe ASCII characters")
        receipt["idempotency_key"] = key
        http, raw = _call(
            endpoint,
            space,
            token,
            "sources/ingest-text",
            {
                "idempotency_key": key,
                "title": title,
                "body": text,
                "media_type": args.media_type,
            },
        )
        if http != 202:
            return dict(receipt, status=WRITE_STATUS.get(http, "write_unknown"), phase="write", http_status=http)
        try:
            accepted = _json_object(raw)
            version_id = _uuid(accepted.get("id"))
            receipt["source_id"] = _uuid(accepted.get("source_id"))
        except (ValueError, RecursionError):
            return dict(receipt, status="write_unknown", phase="write", http_status=http)
    assert version_id is not None
    receipt["version_id"] = version_id
    http, raw = _call(endpoint, space, token, f"source-versions/{version_id}/full-document")
    status = READ_STATUS.get(http, "readback_unverified")
    if http == 200:
        try:
            document = _json_object(raw)
            body = document.get("body") if document.get("state") != "incomplete" else None
        except (ValueError, RecursionError):
            body = None
        if isinstance(body, str):
            status = "verified" if body == text else "readback_mismatch"
    return dict(receipt, status=status, phase="readback", http_status=http)
