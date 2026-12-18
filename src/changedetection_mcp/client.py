"""API client for ChangeDetection.io REST API."""

from __future__ import annotations

import json
import os
import re
import uuid as _uuid
from datetime import datetime
from typing import Any

import httpx

_BASE_URL: str | None = None
_API_KEY: str | None = None


def configure(base_url: str, api_key: str) -> None:
    """Set credentials from caller-provided values (env vars are fallback)."""
    global _BASE_URL, _API_KEY
    _BASE_URL = base_url.rstrip("/")
    _API_KEY = api_key


def _get_base_url() -> str:
    url = _BASE_URL or os.environ.get("CHANGEDETECTION_BASE_URL", "http://localhost:5000")
    return url.rstrip("/") + "/api/v1"


def _get_api_key() -> str:
    return _API_KEY or os.environ.get("CHANGEDETECTION_API_KEY", "")


def _headers() -> dict[str, str]:
    return {
        "x-api-key": _get_api_key(),
        "Content-Type": "application/json",
    }


_SNAPSHOT_REF_RE = re.compile(r"^(?:latest|previous|\d{1,20}(?:\.\d{1,9})?)$")


def normalise_watch_uuid(uuid: str) -> str:
    """Return the canonical lower-case form of a watch UUID.

    The UUID is placed straight into the request path, so anything that is not
    a UUID ("../tag/<id>", "<uuid>?x=1", "<uuid>/history") would reach a
    different endpoint than the tool intends.  Reject it before any request.
    """
    try:
        return str(_uuid.UUID(str(uuid).strip()))
    except (ValueError, AttributeError, TypeError):
        raise ValueError(f"Invalid watch UUID: {uuid!r}") from None


def _snapshot_ref(timestamp: str) -> str:
    """Validate a snapshot timestamp or the 'latest'/'previous' shortcut."""
    value = str(timestamp).strip()
    if not _SNAPSHOT_REF_RE.match(value):
        raise ValueError(
            f"Invalid snapshot timestamp: {timestamp!r} "
            "(use a timestamp from get_watch_history, 'latest' or 'previous')"
        )
    return value


# ── Watches ──────────────────────────────────────────────────────────


def _watches_to_list(data: Any) -> list[dict[str, Any]]:
    """Normalise a watch collection to a list, preserving each watch's UUID.

    The /watch and /search endpoints return a dict keyed by UUID, and the
    watch bodies carry no "uuid" field of their own — so the key is the only
    place the UUID exists.  Fold it in rather than dropping it, otherwise
    every uuid-taking tool becomes unreachable from list/search output.
    """
    if isinstance(data, dict):
        return [{"uuid": uuid, **watch} for uuid, watch in data.items()]
    return data


def list_watches(tag: str | None = None) -> list[dict[str, Any]]:
    """Return all watches as a list.  Optionally filter by tag."""
    params: dict[str, str] = {}
    if tag:
        params["tag"] = tag
    r = httpx.get(f"{_get_base_url()}/watch", headers=_headers(), params=params, timeout=15)
    r.raise_for_status()
    return _watches_to_list(r.json())


def get_watch(uuid: str) -> dict[str, Any]:
    """Return a single watch's full config + state."""
    uuid = normalise_watch_uuid(uuid)
    r = httpx.get(f"{_get_base_url()}/watch/{uuid}", headers=_headers(), timeout=15)
    r.raise_for_status()
    return r.json()


def create_watch(url: str, **kwargs: Any) -> dict[str, Any]:
    """Create a new watch.  Returns the created watch dict."""
    body: dict[str, Any] = {"url": url}
    body.update(kwargs)
    r = httpx.post(f"{_get_base_url()}/watch", headers=_headers(), json=body, timeout=15)
    r.raise_for_status()
    return r.json()


def update_watch(uuid: str, **kwargs: Any) -> dict[str, Any]:
    """Update a watch.  Supports partial updates (only keys you provide change)."""
    uuid = normalise_watch_uuid(uuid)
    body = {k: v for k, v in kwargs.items() if v is not None}
    r = httpx.put(f"{_get_base_url()}/watch/{uuid}", headers=_headers(), json=body, timeout=15)
    r.raise_for_status()
    # PUT returns "OK" or {"ok": True} on success; get_watch for fresh detail
    return get_watch(uuid)


def delete_watch(uuid: str) -> dict[str, Any]:
    """Delete a watch and all its history."""
    uuid = normalise_watch_uuid(uuid)
    r = httpx.delete(f"{_get_base_url()}/watch/{uuid}", headers=_headers(), timeout=15)
    r.raise_for_status()
    # DELETE returns 204 No Content (empty body)
    return {"uuid": uuid, "deleted": True}


def recheck_watch(uuid: str) -> dict[str, Any]:
    """Trigger an immediate recheck and return updated watch."""
    uuid = normalise_watch_uuid(uuid)
    r = httpx.get(
        f"{_get_base_url()}/watch/{uuid}",
        headers=_headers(),
        params={"recheck": "1"},
        timeout=30,
    )
    r.raise_for_status()
    # recheck param returns ["OK"] (JSON array), not watch dict — fetch real data
    return get_watch(uuid)


# ── History & diffs ──────────────────────────────────────────────────


def get_watch_history(uuid: str) -> list[str]:
    """Return snapshot timestamps for a watch, oldest first.

    The API returns a dict of {timestamp: snapshot_path}; callers only want
    the timestamps, sorted chronologically so that slicing off the tail
    gives the most recent snapshots.
    """
    uuid = normalise_watch_uuid(uuid)
    r = httpx.get(f"{_get_base_url()}/watch/{uuid}/history", headers=_headers(), timeout=15)
    r.raise_for_status()
    data = r.json()
    if isinstance(data, dict):
        return sorted(data, key=_history_sort_key)
    return data


def _history_sort_key(timestamp: str) -> tuple[int, float, str]:
    """Sort epoch-second timestamps numerically, keeping non-numeric keys last."""
    try:
        return (0, float(timestamp), "")
    except (TypeError, ValueError):
        return (1, 0.0, str(timestamp))


def get_snapshot_diff(
    uuid: str,
    from_timestamp: str,
    to_timestamp: str,
    *,
    format: str = "text",
    no_markup: bool = False,
    changes_only: bool = True,
    ignore_whitespace: bool = True,
) -> str:
    """Get a human-readable diff between two snapshots.

    no_markup defaults to False despite the name: passing it as true makes
    the server wrap every line in @added_PLACEMARKER_OPEN/@removed_...
    sentinels, whereas false yields readable "(added) ..." prefixes.
    """
    uuid = normalise_watch_uuid(uuid)
    from_timestamp = _snapshot_ref(from_timestamp)
    to_timestamp = _snapshot_ref(to_timestamp)
    params = {
        "format": format,
        "no_markup": str(no_markup).lower(),
        "changesOnly": str(changes_only).lower(),
        "ignoreWhitespace": str(ignore_whitespace).lower(),
    }
    r = httpx.get(
        f"{_get_base_url()}/watch/{uuid}/difference/{from_timestamp}/{to_timestamp}",
        headers=_headers(),
        params=params,
        timeout=15,
    )
    r.raise_for_status()
    return r.text


MAX_SNAPSHOT_CHARS = 20_000


def get_snapshot(uuid: str, timestamp: str = "latest") -> str:
    """Return the stored text of one snapshot ('latest' or a history timestamp)."""
    r = httpx.get(
        f"{_get_base_url()}/watch/{uuid}/history/{timestamp}",
        headers=_headers(),
        timeout=15,
    )
    r.raise_for_status()
    return r.text


def get_changes(
    from_time: str,
    to_time: str | None = None,
    *,
    tag: str | None = None,
    uuids: list[str] | None = None,
    mode: str = "net_change",
    context: int = 1,
    max_lines_per_watch: int = 200,
    limit: int = 50,
    offset: int = 0,
) -> str:
    """Return every change across watches between two times as unified diffs.

    Wraps changedetection.io's /changes endpoint, which is built for digests
    and AI assistants ("what changed on these pages this month?").
    """
    params: dict[str, str] = {
        "from": str(from_time),
        "mode": mode,
        "context": str(context),
        "max_lines_per_watch": str(max_lines_per_watch),
        "limit": str(limit),
        "offset": str(offset),
        "format": "unified",
    }
    if to_time:
        params["to"] = str(to_time)
    if tag:
        params["tag"] = tag
    elif uuids:
        params["uuids"] = ",".join(uuids)
    r = httpx.get(f"{_get_base_url()}/changes", headers=_headers(), params=params, timeout=30)
    r.raise_for_status()
    return r.text


# ── Tags ─────────────────────────────────────────────────────────────


def list_tags() -> dict[str, Any]:
    """List all tags/groups."""
    r = httpx.get(f"{_get_base_url()}/tags", headers=_headers(), timeout=15)
    r.raise_for_status()
    return r.json()


def create_tag(title: str) -> dict[str, Any]:
    """Create a new tag/group."""
    r = httpx.post(f"{_get_base_url()}/tag", headers=_headers(), json={"title": title}, timeout=15)
    r.raise_for_status()
    return r.json()


# ── Search ───────────────────────────────────────────────────────────


def search_watches(query: str, tag: str | None = None, partial: bool = True) -> list[dict[str, Any]]:
    """Search watches by URL or title. Returns a list of watch dicts."""
    params: dict[str, str] = {"q": query}
    if tag:
        params["tag"] = tag
    if partial:
        params["partial"] = "1"
    r = httpx.get(f"{_get_base_url()}/search", headers=_headers(), params=params, timeout=15)
    r.raise_for_status()
    return _watches_to_list(r.json())


# ── System ───────────────────────────────────────────────────────────


def get_system_info() -> dict[str, Any]:
    """Return server health and stats."""
    r = httpx.get(f"{_get_base_url()}/systeminfo", headers=_headers(), timeout=10)
    r.raise_for_status()
    return r.json()
