"""Synthetic C0 REST fixtures; no network, credentials or repository data."""

import json
from hashlib import sha256
from urllib.error import URLError
from urllib.request import Request

import pytest

from robotelier.cli import main

BASE = "https://c0.example.invalid"
SPACE = "831a9642-c7be-4744-bf49-0ca1c836151f"
SOURCE = "9ef6f8e1-fd59-42be-8f33-e596ed21b02c"
VERSION = "24169293-ec4e-4e56-92bb-cc4f4951d22e"
TEXT = "Synthetic research: an imaginary robot named Café.\n"
KEY = "robotelier:synthetic:1"


@pytest.mark.parametrize(
    ("post", "read", "status"),
    [
        (202, 200, "verified"),
        (403, None, "denied"),
        (409, None, "conflict"),
        (410, None, "superseded"),
        (503, None, "write_unknown"),
        ("bad_receipt", None, "write_unknown"),
        (None, None, "write_unknown"),
        (202, 403, "denied"),
        (202, 410, "superseded"),
        (202, 404, "readback_unverified"),
        (202, "different", "readback_mismatch"),
        (202, "incomplete", "readback_unverified"),
    ],
)
def test_ingest_cli(monkeypatch, capsys, tmp_path, post, read, status):
    from robotelier import c0

    calls = []

    def send(request: Request):
        calls.append(request)
        if request.get_method() == "POST":
            if post is None:
                raise URLError("synthetic timeout with a secret that must not be printed")
            if post == "bad_receipt":
                return 202, b'{"id":"not-a-version"}'
            return post, json.dumps({"id": VERSION, "source_id": SOURCE}).encode()
        code = read if isinstance(read, int) else 200
        body = "Different synthetic text" if read == "different" else TEXT
        if read == "incomplete":
            body = None
        return code, json.dumps({"body": body, "state": "incomplete"} if body is None else {"body": body}).encode()

    monkeypatch.setattr(c0, "send", send)
    monkeypatch.setenv("ROBOTELIER_C0_TOKEN", "synthetic-token")
    text_file = tmp_path / "synthetic.md"
    text_file.write_bytes(TEXT.encode())
    args = ["--endpoint", BASE, "--space-id", SPACE, "--text-file", str(text_file)]
    result = main(["c0", "ingest", *args, "--title", "Synthetic note", "--idempotency-key", KEY])
    output = capsys.readouterr().out
    receipt = json.loads(output)
    assert result == (0 if status == "verified" else 2)
    assert receipt["status"] == status
    assert receipt["idempotency_key"] == KEY
    assert receipt["text_sha256"] == sha256(TEXT.encode()).hexdigest()
    assert "secret" not in output and TEXT.strip() not in output and "synthetic-token" not in output
    assert len(calls) == (1 if read is None else 2)
    assert calls[0].full_url == f"{BASE}/api/v1/sources/ingest-text?space_id={SPACE}"
    assert calls[0].get_method() == "POST"
    assert calls[0].headers["Authorization"] == "Bearer synthetic-token"
    assert json.loads(calls[0].data) == {
        "idempotency_key": KEY,
        "title": "Synthetic note",
        "body": TEXT,
        "media_type": "text/markdown",
    }
    if read is not None:
        assert receipt["version_id"] == VERSION
        assert receipt["source_id"] == SOURCE
        assert calls[1].get_method() == "GET"
        assert calls[1].full_url == f"{BASE}/api/v1/source-versions/{VERSION}/full-document?space_id={SPACE}"


def test_readback_cli_is_read_only(monkeypatch, capsys, tmp_path):
    from robotelier import c0

    def send(request: Request):
        assert request.get_method() == "GET"
        assert request.full_url == f"{BASE}/api/v1/source-versions/{VERSION}/full-document?space_id={SPACE}"
        return 200, json.dumps({"body": TEXT}).encode()

    monkeypatch.setattr(c0, "send", send)
    monkeypatch.setenv("ROBOTELIER_C0_TOKEN", "synthetic-token")
    text_file = tmp_path / "synthetic.md"
    text_file.write_bytes(TEXT.encode())
    assert (
        main(
            [
                "c0",
                "readback",
                "--endpoint",
                BASE,
                "--space-id",
                SPACE,
                "--version-id",
                VERSION,
                "--text-file",
                str(text_file),
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["status"] == "verified"


@pytest.mark.parametrize("problem", ["endpoint", "space", "token", "size", "agent"])
def test_invalid_scope_or_input_never_calls_transport(monkeypatch, capsys, tmp_path, problem):
    from robotelier import c0

    def send(request: Request):
        pytest.fail("invalid input reached the transport")

    monkeypatch.setattr(c0, "send", send)
    monkeypatch.setenv("ROBOTELIER_C0_TOKEN", "" if problem == "token" else "synthetic-token")
    if problem == "agent":
        monkeypatch.setenv("ROBOTELIER_AUDIT_OPERATION_ID", "synthetic-agent")
    text_file = tmp_path / "synthetic.md"
    text_file.write_bytes(b"a" * 131_073 if problem == "size" else TEXT.encode())
    assert (
        main(
            [
                "c0",
                "ingest",
                "--endpoint",
                f"{BASE}?not-allowed" if problem == "endpoint" else BASE,
                "--space-id",
                "Shared" if problem == "space" else SPACE,
                "--text-file",
                str(text_file),
                "--title",
                "Synthetic note",
                "--idempotency-key",
                KEY,
            ]
        )
        == 2
    )
    assert json.loads(capsys.readouterr().out)["status"] == "blocked"
