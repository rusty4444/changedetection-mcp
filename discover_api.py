#!/usr/bin/env python3
"""Discover available API endpoints on the running changedetection instance."""
import os
import sys

import httpx

# Read the instance and key from the environment; never commit a real API key.
_api_key = os.environ.get("CHANGEDETECTION_API_KEY")
if not _api_key:
    sys.exit("Set CHANGEDETECTION_API_KEY (and optionally CHANGEDETECTION_BASE_URL) first.")

h = {"x-api-key": _api_key, "Content-Type": "application/json"}
base = os.environ.get("CHANGEDETECTION_BASE_URL", "http://localhost:5000").rstrip("/") + "/api/v1"
# This probe PUTs and DELETEs the watch you name, so pass a throwaway one.
if len(sys.argv) != 2:
    sys.exit("Usage: discover_api.py <uuid-of-a-throwaway-watch>")
first_uuid = sys.argv[1]

paths = [
    ("GET", "/watch"),
    ("POST", "/watch", {"url": "http://example.com/test"}),
    ("GET", f"/watch/{first_uuid}"),
    ("PUT", f"/watch/{first_uuid}", {"paused": True}),
    ("DELETE", f"/watch/{first_uuid}"),
    ("GET", f"/watch/{first_uuid}/history"),
    ("GET", f"/watch/{first_uuid}/difference/latest/previous"),
    ("GET", "/systeminfo"),
    ("GET", "/search?q=test"),
    ("GET", "/tags"),
    ("POST", "/tags", {"title": "Test"}),
    ("GET", "/tag"),
    ("POST", "/tag", {"title": "Test"}),
]

for verb, path, *rest in paths:
    body = rest[0] if rest else None
    url = f"{base}{path}"
    try:
        if verb == "GET":
            r = httpx.get(url, headers=h, timeout=5)
        elif verb == "POST":
            r = httpx.post(url, headers=h, json=body, timeout=5)
        elif verb == "PUT":
            r = httpx.put(url, headers=h, json=body, timeout=5)
        elif verb == "DELETE":
            r = httpx.delete(url, headers=h, timeout=5)

        s = r.status_code
        if s == 200 and verb == "GET":
            data = r.json()
            if isinstance(data, dict):
                print(f"  [200] GET {path} ({len(data)} root keys)")
                sample_keys = list(data.keys())[:5]
                for k in sample_keys:
                    v = data[k]
                    if isinstance(v, dict):
                        print(f"     {k}: dict ({len(v)} sub-keys)")
                        sub = list(v.keys())[:8]
                        print(f"       keys: {sub}")
                    else:
                        print(f"     {k}: {type(v).__name__} = {str(v)[:60]}")
            elif isinstance(data, list):
                print(f"  [200] GET {path} ({len(data)} items)")
                if data:
                    print(f"     first item: {str(data[0])[:120]}")
        elif s in (200, 201) and verb == "POST":
            data = r.json()
            print(f"  [201] POST {path} -> uuid: {str(data.get('uuid','?'))[:12]}")
        elif s in (200, 201):
            data = r.json()
            print(f"  [201] POST {path} -> {str(data)[:100]}")
        elif s in (200, 201):
            print(f"  [OK] {verb} {path}")
        else:
            print(f"  [{s}] {verb} {path}: {r.text[:100]}")
    except Exception as e:
        print(f"  [ERR] {verb} {path}: {e}")
