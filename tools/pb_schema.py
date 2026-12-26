#!/usr/bin/env python3
"""Legt die wiki_*-Collections in PocketBase an (idempotent)."""
import json, pathlib, sys
sys.path.insert(0, "/root/wiki-audio/tools")
from pb_admin import post, get, patch, PB, email, password

tok = post("/api/collections/_superusers/auth-with-password", {"identity": email, "password": password})["token"]


def exists(name):
    try:
        return get(f"/api/collections/{name}", tok)
    except Exception:
        return None


def text(name, required=False, max_=None):
    return {"name": name, "type": "text", "required": required, "system": False, "hidden": False,
            "presentable": False, "autogeneratePattern": "", "pattern": "", "min": 0, "max": max_ or 0}


def number(name, required=False, only_int=True):
    return {"name": name, "type": "number", "required": required, "system": False, "hidden": False,
            "presentable": False, "min": None, "max": None, "onlyInt": only_int}


def select(name, values, required=False):
    return {"name": name, "type": "select", "required": required, "system": False, "hidden": False,
            "presentable": False, "values": values, "maxSelect": 1, "minSelect": 0, "max": None}


def boolean(name, required=False):
    return {"name": name, "type": "bool", "required": required, "system": False, "hidden": False,
            "presentable": False}


def relation(name, coll_id, required=False):
    return {"name": name, "type": "relation", "required": required, "system": False, "hidden": False,
            "presentable": False, "collectionId": coll_id, "cascadeDelete": True, "minSelect": 0, "maxSelect": 1}


def file_field(name, max_mb=8):
    return {"name": name, "type": "file", "required": False, "system": False, "hidden": False,
            "presentable": False, "maxSelect": 1, "maxSize": max_mb * 1024 * 1024, "mimeTypes": ["audio/mpeg"]}


def date_field(name):
    return {"name": name, "type": "date", "required": False, "system": False, "hidden": False,
            "presentable": False, "min": "", "max": ""}


def autodate(name, on_create=True, on_update=False):
    return {"name": name, "type": "autodate", "onCreate": on_create, "onUpdate": on_update,
            "system": False, "hidden": False, "presentable": False}


def create(spec):
    body = {"type": "base", "system": False}
    body.update(spec)
    return post("/api/collections", body, tok)


def upsert(spec):
    cur = exists(spec["name"])
    if not cur:
        c = create(spec)
        print(f"+ {spec['name']} angelegt ({c['id']})")
        return c
    # Sync an existing collection: reuse the field ids so stored data survives
    # and only the changed attributes (required flags, new fields, indexes) move.
    ids = {f["name"]: f["id"] for f in cur.get("fields", [])}
    fields = []
    for field in spec["fields"]:
        field = dict(field)
        if field["name"] in ids:
            field["id"] = ids[field["name"]]
        fields.append(field)
    body = {
        "fields": fields,
        "indexes": spec.get("indexes", []),
        "listRule": spec.get("listRule"),
        "viewRule": spec.get("viewRule"),
        "createRule": spec.get("createRule"),
        "updateRule": spec.get("updateRule"),
        "deleteRule": spec.get("deleteRule"),
    }
    c = patch(f"/api/collections/{cur['id']}", body, tok)
    print(f"~ {spec['name']} aktualisiert ({cur['id']})")
    return c


articles = upsert({
    "name": "wiki_articles",
    "fields": [
        text("lang", required=True, max_=8),
        number("page_id", required=True),
        text("title", required=True, max_=300),
        text("url", max_=500),
        autodate("created"),
        autodate("updated", on_update=True),
    ],
    "indexes": ["CREATE UNIQUE INDEX `idx_wiki_articles_lang_page` ON `wiki_articles` (`lang`, `page_id`)"],
    "listRule": "", "viewRule": "", "createRule": "", "updateRule": None, "deleteRule": None,
})

renders = upsert({
    "name": "wiki_renders",
    "fields": [
        relation("article", articles["id"], required=True),
        number("revision"),
        text("voice", required=True, max_=30),
        select("status", ["queued", "fetching", "rendering", "ready", "failed"], required=True),
        text("error", max_=1000),
        number("section_count"),
        number("segment_count"),
        number("chars"),
        number("duration_sec", only_int=False),
        number("attempts"),
        number("priority"),
        date_field("lease_until"),
        autodate("created"),
        autodate("updated", on_update=True),
    ],
    "indexes": ["CREATE UNIQUE INDEX `idx_wiki_renders_unique` ON `wiki_renders` (`article`, `revision`, `voice`)",
                "CREATE INDEX `idx_wiki_renders_status` ON `wiki_renders` (`status`, `priority`)"],
    "listRule": "", "viewRule": "", "createRule": "", "updateRule": None,
    # Clients dürfen nur fehlgeschlagene Renders aufräumen (Status bleibt
    # serverseitig unveränderlich, weil updateRule None ist). Die Segmente
    # hängen per cascadeDelete am Render und werden mitgelöscht.
    "deleteRule": 'status = "failed"',
})

segments = upsert({
    "name": "wiki_segments",
    "fields": [
        relation("render", renders["id"], required=True),
        # Not "required": PocketBase treats the number 0 as blank, so a
        # required number field can never store idx=0 / section_idx=0.
        number("idx"),
        number("section_idx"),
        text("heading", max_=300),
        text("text", max_=20000),
        text("text_hash", max_=64),
        file_field("audio"),
        number("duration_sec", only_int=False),
        number("chars"),
        # TTS derail guard: suspect=true when the audio length looks wrong
        # (ratio > 0.11 or > 120 s, see worker/wiki_audio/tts.py);
        # synth_attempts counts the synthesis attempts needed for this text.
        boolean("suspect"),
        number("synth_attempts"),
        autodate("created"),
        autodate("updated", on_update=True),
    ],
    "indexes": ["CREATE UNIQUE INDEX `idx_wiki_segments_unique` ON `wiki_segments` (`render`, `idx`)"],
    "listRule": "", "viewRule": "", "createRule": None, "updateRule": None, "deleteRule": None,
})

# Per-chapter re-synthesis requests (in-place: texts, idx and section_idx stay).
# section_idx is deliberately NOT "required": PocketBase treats the number 0 as
# blank, and the intro section (idx 0) must be re-renderable as well.
rerenders = upsert({
    "name": "wiki_rerenders",
    "fields": [
        relation("render", renders["id"], required=True),
        number("section_idx"),
        select("status", ["queued", "running", "done", "failed"], required=True),
        text("error", max_=1000),
        autodate("created"),
        autodate("updated", on_update=True),
    ],
    "indexes": [
        "CREATE INDEX `idx_wiki_rerenders_queue` ON `wiki_rerenders` (`status`, `created`)",
        "CREATE INDEX `idx_wiki_rerenders_section` ON `wiki_rerenders` (`render`, `section_idx`, `status`)",
    ],
    # The app may list (poll), view and create requests; status/error are
    # worker-only (updateRule None), deleting is admin-only.
    "listRule": "", "viewRule": "", "createRule": "", "updateRule": None, "deleteRule": None,
})

out = {"wiki_articles": articles["id"], "wiki_renders": renders["id"],
       "wiki_segments": segments["id"], "wiki_rerenders": rerenders["id"]}
pathlib.Path("/root/wiki-audio/schema").mkdir(exist_ok=True)
pathlib.Path("/root/wiki-audio/schema/collections.json").write_text(json.dumps(out, indent=1))
print(json.dumps(out))
