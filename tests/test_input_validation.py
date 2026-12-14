"""Watch UUIDs and snapshot timestamps go into the request path, so they must
be validated before any request is made."""

import httpx
import pytest

from changedetection_mcp import client, tools

WATCH = "6b1f3c0e-2d4a-4e8b-9a7c-1f2e3d4c5b6a"


@pytest.fixture
def no_network(monkeypatch):
    calls = []

    def _record(method):
        def fake(url, **kwargs):
            calls.append((method, url))
            raise AssertionError(f"unexpected {method} {url}")
        return fake

    for method in ("get", "post", "put", "delete"):
        monkeypatch.setattr(httpx, method, _record(method))
    return calls


@pytest.fixture(autouse=True)
def _clean_state():
    tools._watch_action_budgets.clear()
    tools._tag_cache = None
    yield
    tools._watch_action_budgets.clear()
    tools._tag_cache = None


@pytest.mark.parametrize(
    "bad",
    ["../tag/" + WATCH, WATCH + "?recheck=1", WATCH + "/history", WATCH + "#x", "", "watch-1"],
)
@pytest.mark.parametrize(
    "call",
    [
        lambda u: client.get_watch(u),
        lambda u: client.update_watch(u, paused=True),
        lambda u: client.delete_watch(u),
        lambda u: client.recheck_watch(u),
        lambda u: client.get_watch_history(u),
        lambda u: client.get_snapshot_diff(u, "previous", "latest"),
    ],
)
def test_non_uuid_never_reaches_the_api(no_network, call, bad):
    with pytest.raises(ValueError, match="Invalid watch UUID"):
        call(bad)
    assert no_network == []


def test_uuid_is_canonicalised(monkeypatch):
    seen = []

    class Resp:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"url": "https://example.com"}

    monkeypatch.setattr(httpx, "get", lambda url, **kw: (seen.append(url), Resp())[1])
    client.get_watch("  " + WATCH.upper() + " ")
    assert seen[0].endswith("/watch/" + WATCH)


@pytest.mark.parametrize("bad", ["../../systeminfo", "latest?x=1", "1767507456/x", "", "-1"])
def test_bad_snapshot_reference_is_rejected(no_network, bad):
    with pytest.raises(ValueError, match="Invalid snapshot timestamp"):
        client.get_snapshot_diff(WATCH, bad, "latest")
    assert no_network == []


def test_fuse_cannot_be_dodged_by_case_or_whitespace():
    tools._arm_watch_action_limit(WATCH, 1)
    assert tools._consume_watch_action(WATCH.upper(), "update_watch") is None
    assert tools._consume_watch_action(" " + WATCH + " ", "delete_watch") is not None


def test_new_tag_resolves_after_create_tag_tool(monkeypatch):
    import asyncio

    from mcp.server.fastmcp import FastMCP

    tags = {"tags": []}
    monkeypatch.setattr(client, "list_tags", lambda: tags)

    def fake_create(title):
        tags["tags"].append({"title": title, "uuid": "tag-uuid-1"})
        return {"title": title}

    monkeypatch.setattr(client, "create_tag", fake_create)

    server = FastMCP("test")
    tools.register_tools(server)

    assert tools._resolve_tag_uuid("Shopping") is None  # builds the cache
    asyncio.run(server.call_tool("create_tag", {"title": "Shopping"}))
    assert tools._resolve_tag_uuid("shopping") == "tag-uuid-1"
