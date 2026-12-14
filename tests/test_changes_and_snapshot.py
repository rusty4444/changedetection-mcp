"""Tests for the /changes digest and single-snapshot tools."""

import asyncio

import httpx
from mcp.server.fastmcp import FastMCP

from changedetection_mcp import client, tools


class _FakeResponse:
    def __init__(self, text="", status_code=200):
        self.text = text
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            request = httpx.Request("GET", "http://cd.test/api/v1/changes")
            raise httpx.HTTPStatusError(
                f"{self.status_code} error", request=request,
                response=httpx.Response(self.status_code, request=request),
            )


def _capture(monkeypatch, text="ok", status_code=200):
    captured: dict = {}

    def fake_get(url, **kwargs):
        captured["url"] = url
        captured["params"] = kwargs.get("params", {})
        return _FakeResponse(text, status_code)

    monkeypatch.setattr(httpx, "get", fake_get)
    return captured


def _tool(name):
    mcp = FastMCP("test")
    tools.register_tools(mcp)
    return mcp._tool_manager.get_tool(name).fn


def test_get_changes_sends_period_and_tag(monkeypatch):
    captured = _capture(monkeypatch)

    client.get_changes("2026-10-01", "2026-11-01", tag="competitors", uuids=["a", "b"])

    assert captured["url"].endswith("/api/v1/changes")
    params = captured["params"]
    assert params["from"] == "2026-10-01"
    assert params["to"] == "2026-11-01"
    assert params["tag"] == "competitors"
    assert "uuids" not in params  # tag wins, as in the API
    assert params["format"] == "unified"
    assert params["mode"] == "net_change"


def test_get_changes_by_uuids_without_to(monkeypatch):
    captured = _capture(monkeypatch)

    client.get_changes("1767507456", uuids=["a", "b"], mode="each")

    params = captured["params"]
    assert params["uuids"] == "a,b"
    assert "to" not in params
    assert params["mode"] == "each"


def test_get_changes_tool_clamps_paging_and_rejects_bad_mode(monkeypatch):
    captured = _capture(monkeypatch, text="# 1 of 3 monitors changed")
    fn = _tool("get_changes")

    out = asyncio.run(fn(from_time="2026-10-01", limit=5000, offset=-3))
    assert out.startswith("# 1 of 3")
    assert captured["params"]["limit"] == "1000"
    assert captured["params"]["offset"] == "0"

    assert "mode must be" in asyncio.run(fn(from_time="2026-10-01", mode="all"))


def test_get_changes_tool_explains_missing_endpoint(monkeypatch):
    _capture(monkeypatch, status_code=404)
    out = asyncio.run(_tool("get_changes")(from_time="2026-10-01"))
    assert "too old for the /changes API" in out


def test_get_snapshot_defaults_to_latest_and_truncates(monkeypatch):
    big = "x" * (client.MAX_SNAPSHOT_CHARS + 10)
    captured = _capture(monkeypatch, text=big)

    out = asyncio.run(_tool("get_snapshot")(uuid="watch-1"))

    assert captured["url"].endswith("/watch/watch-1/history/latest")
    assert out.startswith("x" * 100)
    assert "Snapshot truncated" in out
    assert len(out) < len(big) + 200
