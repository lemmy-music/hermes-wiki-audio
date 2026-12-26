#!/usr/bin/env python3
"""Zeigt den PocketBase-Zustand (Renders + Schema-Regeln) - read-only."""
import json, pathlib, sys, urllib.request

sys.path.insert(0, "/root/wiki-audio/tools")
from pb_admin import post, get, PB, email, password

tok = post("/api/collections/_superusers/auth-with-password", {"identity": email, "password": password})["token"]

which = sys.argv[1] if len(sys.argv) > 1 else "all"

if which in ("all", "schema"):
    for name in ("wiki_renders", "wiki_segments", "wiki_articles"):
        c = get(f"/api/collections/{name}", tok)
        print(f"{name}: list={c['listRule']!r} view={c['viewRule']!r} create={c['createRule']!r} "
              f"update={c['updateRule']!r} delete={c['deleteRule']!r}")
    c = get("/api/collections/wiki_segments", tok)
    for f in c["fields"]:
        if f["name"] == "render":
            print("  wiki_segments.render cascadeDelete =", f.get("cascadeDelete"))

if which in ("all", "renders"):
    j = get("/api/collections/wiki_renders/records?perPage=100&expand=article&sort=-updated", tok)
    print("totalItems", j["totalItems"])
    for r in j["items"]:
        art = (r.get("expand") or {}).get("article") or {}
        print(f"  {r['id']}  {r['status']:9} {r['voice']:9} rev={r['revision']} title={art.get('title')!r} err={(r.get('error') or '')[:70]!r}")

if which in ("count",):
    j = get("/api/collections/wiki_renders/records?perPage=1", tok)
    print("renders totalItems", j["totalItems"])
