"""Integration tests against the live PocketBase / LocalAI services.

Skipped by default; run with::

    RUN_INTEGRATION=1 pytest tests/test_integration.py -v

These are smoke tests only - the real end-to-end run is done via the CLI
(``wiki_audio.cli enqueue`` + ``wiki_audio.worker --once``).
"""

from __future__ import annotations

import os

import pytest

from wiki_audio import config, pb, tts, wiki

RUN_INTEGRATION = os.environ.get("RUN_INTEGRATION") == "1"
integration = pytest.mark.skipif(
    not RUN_INTEGRATION, reason="set RUN_INTEGRATION=1 to run live service tests"
)


@integration
def test_pb_admin_login_and_collections():
    with pb.PBClient() as client:
        token = client.token()
        assert token
        for collection in ("wiki_articles", "wiki_renders", "wiki_segments"):
            items = client.list(collection, per_page=1)
            assert isinstance(items, list)


@integration
def test_pb_unknown_collection_raises():
    with pb.PBClient() as client:
        with pytest.raises(pb.PBError):
            client.list("does_not_exist", per_page=1)


@integration
def test_localai_synthesize_short_text():
    preset = config.PRESETS["schnell"]
    audio = tts.synthesize(
        preset["model"], preset.get("voice"), "Kaffee ist ein Getränk.", "de"
    )
    assert audio[:3] == b"ID3" or audio[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2")
    assert len(audio) > 1000
    duration = tts.probe_duration(audio)
    assert 0.3 < duration < 30


@integration
def test_wikipedia_resolve_live():
    info = wiki.resolve("Kaffee", "de")
    assert info.page_id == 3948175
    assert info.title == "Kaffee"
    assert info.revid > 0
    assert info.url.endswith("/wiki/Kaffee")


@integration
def test_wikipedia_resolve_missing_page():
    with pytest.raises(wiki.NotFoundError):
        wiki.resolve("Dieser Artikel existiert ganz sicher nicht 12345xyz", "de")
