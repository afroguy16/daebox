"""Unit tests for tools/agent_inbox_tool.py."""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import urllib.error
from pathlib import Path
from typing import Any

import pytest

_TOOL_PATH = Path(__file__).resolve().parents[2] / "tools" / "agent_inbox_tool.py"
_SPEC = importlib.util.spec_from_file_location("agent_inbox_tool", _TOOL_PATH)
assert _SPEC and _SPEC.loader
cli = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(cli)


class _FakeResponse:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._data = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._data

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *args: Any) -> None:
        return None


def test_load_token_from_env_file_or_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("DAEBOX_TOKEN", "DAEBOX_TOKEN_FILE", "AGENT_INBOX_TOKEN", "AGENT_INBOX_TOKEN_FILE"):
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(RuntimeError):
        cli._load_token()

    tok_file = tmp_path / "tok.txt"
    tok_file.write_text("  agbox_file_tok  \n", encoding="utf-8")
    monkeypatch.setenv("AGENT_INBOX_TOKEN_FILE", str(tok_file))
    assert cli._load_token() == "agbox_file_tok"

    monkeypatch.setenv("AGENT_INBOX_TOKEN", "agbox_env_tok")
    assert cli._load_token() == "agbox_env_tok"

    monkeypatch.setenv("DAEBOX_TOKEN", "agbox_daebox_tok")
    assert cli._load_token() == "agbox_daebox_tok"


def test_call_success_and_http_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_INBOX_TOKEN", "agbox_tok")
    captured: dict[str, Any] = {}

    def fake_urlopen(req: Any, timeout: int = 15) -> _FakeResponse:
        captured["url"] = req.full_url
        captured["method"] = req.get_method()
        captured["auth"] = req.get_header("Authorization")
        return _FakeResponse({"mailbox": "akpan", "count": 0, "messages": []})

    monkeypatch.setattr(cli.urllib.request, "urlopen", fake_urlopen)
    res = cli._call("https://inbox.example.com/", "/api/messages", {"q": "verify", "unread_only": ""})
    assert res == {"mailbox": "akpan", "count": 0, "messages": []}
    assert captured["url"] == "https://inbox.example.com/api/messages?q=verify"
    assert captured["method"] == "GET"
    assert captured["auth"] == "Bearer agbox_tok"

    def fake_http_error(req: Any, timeout: int = 15) -> Any:
        raise urllib.error.HTTPError(
            req.full_url, 404, "Not Found", hdrs=None, fp=io.BytesIO(b'{"detail":"No matching messages"}')  # type: ignore[arg-type]
        )

    monkeypatch.setattr(cli.urllib.request, "urlopen", fake_http_error)
    err = cli._call("https://inbox.example.com", "/api/messages/latest")
    assert err["status"] == "error"
    assert err["http_status"] == 404


def test_main_actions_list_latest_consume_and_wait(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("AGENT_INBOX_TOKEN", "agbox_tok")
    calls: list[tuple[str, str]] = []

    def fake_call(base_url: str, path: str, params: dict | None = None, method: str = "GET") -> dict:
        calls.append((method, path))
        if path == "/api/messages":
            return {"mailbox": "akpan", "count": 1, "messages": [{"id": 7}]}
        if path == "/api/messages/latest":
            if len([c for c in calls if c[1] == "/api/messages/latest"]) == 1 and "--wait-poll" in base_url:
                return {"status": "error", "http_status": 404, "error": "none"}
            return {"mailbox": "akpan", "message": {"id": 9, "otps": ["123456"]}}
        if path.endswith("/consume"):
            return {"status": "consumed", "message": {"id": 9}}
        return {"status": "error", "http_status": 500}

    monkeypatch.setattr(cli, "_call", fake_call)
    monkeypatch.setattr(cli.time, "sleep", lambda _: None)

    # list
    monkeypatch.setattr(sys, "argv", ["agent_inbox_tool.py", "list", "--url", "https://x.test"])
    assert cli.main() == 0
    assert json.loads(capsys.readouterr().out)["count"] == 1

    # latest --consume
    calls.clear()
    monkeypatch.setattr(sys, "argv", ["agent_inbox_tool.py", "latest", "--url", "https://x.test", "--consume"])
    assert cli.main() == 0
    assert calls == [("GET", "/api/messages/latest"), ("POST", "/api/messages/9/consume")]
    capsys.readouterr()

    # consume missing --id -> error exit 1
    monkeypatch.setattr(sys, "argv", ["agent_inbox_tool.py", "consume", "--url", "https://x.test"])
    assert cli.main() == 1
    assert json.loads(capsys.readouterr().out)["status"] == "error"

    # wait: 404 once then succeeds and consumes
    calls.clear()
    monkeypatch.setattr(
        sys, "argv", ["agent_inbox_tool.py", "wait", "--url", "https://x.test/--wait-poll", "--timeout", "5", "--consume"]
    )
    assert cli.main() == 0
    assert calls == [
        ("GET", "/api/messages/latest"),
        ("GET", "/api/messages/latest"),
        ("POST", "/api/messages/9/consume"),
    ]
    capsys.readouterr()


def test_wait_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "_call", lambda *a, **kw: {"status": "error", "http_status": 404, "error": "none"})
    monkeypatch.setattr(cli.time, "sleep", lambda _: None)
    ticks = iter([0.0, 2.0])
    monkeypatch.setattr(cli.time, "monotonic", lambda: next(ticks))

    args = cli.argparse.Namespace(
        url="https://x.test", alias="", query="", sender="", unread_only=False, since=None, timeout=1, poll_interval=0.5, consume=False
    )
    res = cli._wait_for_message(args)
    assert res["status"] == "timeout"
