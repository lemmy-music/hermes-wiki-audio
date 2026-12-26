"""Tests for per-chapter re-synthesis (wiki_rerenders) — no real TTS / PB."""

from __future__ import annotations

import re

import pytest

from wiki_audio import tts, worker

RENDER = {"id": "rend1", "article": "art1", "voice": "schnell", "status": "ready", "error": "",
          "duration_sec": 100}
ARTICLE = {"id": "art1", "lang": "de", "title": "Kaffee", "page_id": 1}


def seg(idx, section_idx, text, duration):
    return {"id": f"s{idx}", "render": "rend1", "idx": idx, "section_idx": section_idx,
            "heading": f"Kapitel {section_idx}", "text": text, "text_hash": f"h{idx}",
            "audio": f"000_old{idx}.mp3", "duration_sec": duration, "chars": len(text),
            "suspect": False, "synth_attempts": 1}


SEGMENTS = [
    seg(0, 0, "Einleitung.", 10.0),
    seg(1, 1, "Erster Absatz.", 20.0),
    seg(2, 1, "Zweiter Absatz.", 30.0),
    seg(3, 2, "Drittes Kapitel.", 40.0),
]


class FakePB:
    """Minimal stand-in for pb.PBClient."""

    def __init__(self, segments=None, tasks=()):
        self.render = dict(RENDER)
        self.article = dict(ARTICLE)
        self.segments = [dict(s) for s in (segments if segments is not None else SEGMENTS)]
        self.tasks = [dict(t) for t in tasks]
        self.uploads: list[dict] = []
        self.updates: list[tuple] = []
        self.lists: list[tuple] = []

    def get(self, collection, record_id):
        if collection == "wiki_renders":
            return dict(self.render)
        if collection == "wiki_articles":
            return dict(self.article)
        raise AssertionError(f"unexpected get {collection}")

    def list(self, collection, filter=None, sort=None, per_page=50, page=1, fields=None):
        self.lists.append((collection, filter, sort, page))
        rows: list[dict]
        if collection == "wiki_segments":
            rows = [dict(s) for s in self.segments]
            m = re.search(r"section_idx=(\d+)", filter or "")
            if m:
                rows = [r for r in rows if int(r["section_idx"]) == int(m.group(1))]
            rows.sort(key=lambda r: int(r.get("idx") or 0))
        elif collection == "wiki_rerenders":
            rows = [dict(t) for t in self.tasks]
            if (filter or "") == 'status="queued"':
                rows = [r for r in rows if r["status"] == "queued"]
            rows.sort(key=lambda r: r.get("created", 0))
        elif collection == "wiki_renders":
            rows = []
            if (filter or "").startswith('status="queued"'):
                return []
        else:
            raise AssertionError(f"unexpected list {collection}")
        start = (page - 1) * per_page
        return rows[start:start + per_page]

    def update(self, collection, record_id, data):
        self.updates.append((collection, record_id, dict(data)))
        if collection == "wiki_rerenders":
            for t in self.tasks:
                if t["id"] == record_id:
                    t.update(data)
        elif collection == "wiki_renders":
            self.render.update(data)
        return {}

    def upload(self, collection, record_id, field, filename, content, mime="audio/mpeg", data=None):
        self.uploads.append({"collection": collection, "id": record_id, "field": field,
                             "filename": filename, "content": content, "mime": mime,
                             "data": dict(data or {})})
        assert field == "audio" and collection == "wiki_segments"
        for s in self.segments:
            if s["id"] == record_id:
                s.update(data or {})
                s["audio"] = filename
        return {}


@pytest.fixture
def fake_synth(monkeypatch):
    """Replace synthesize_guarded: duration = 0.05 s per char, records calls."""
    calls: list[dict] = []

    def _synth(model, voice, text, lang=None, idx=None, **kw):
        calls.append({"model": model, "voice": voice, "text": text, "lang": lang, "idx": idx})
        if text == "BOOM":
            raise tts.TTSError("LocalAI 500: boom")
        return tts.SynthResult(
            audio=b"ID3" + b"\x00" * 100,
            duration=round(0.05 * len(text), 3),
            chars=len(text),
            attempts=1,
            suspect=False,
        )

    monkeypatch.setattr(tts, "synthesize_guarded", _synth)
    return calls


def test_section_segments_filter_and_sort():
    client = FakePB()
    result = worker.section_segments(client, "rend1", 1)
    assert [s["idx"] for s in result] == [1, 2]
    collection, filter_, sort, _page = client.lists[0]
    assert collection == "wiki_segments"
    assert filter_ == 'render="rend1" && section_idx=1'
    assert sort == "idx"


def test_resynth_section_replaces_audio_in_place(fake_synth):
    client = FakePB()
    result = worker.resynth_section(client, dict(RENDER), 1)

    assert [c["idx"] for c in fake_synth] == [1, 2]
    assert fake_synth[0]["model"] == "vits-piper-de_DE-thorsten-sherpa"
    assert fake_synth[0]["lang"] == "de"

    # Only the audio + metrics are written; text/idx/section_idx/text_hash stay.
    assert [u["id"] for u in client.uploads] == ["s1", "s2"]
    assert [u["filename"] for u in client.uploads] == ["001.mp3", "002.mp3"]
    for upload, expected in zip(client.uploads, (0.05 * 14, 0.05 * 15)):
        assert set(upload["data"]) == {"duration_sec", "chars", "suspect", "synth_attempts"}
        assert upload["data"]["duration_sec"] == pytest.approx(expected, abs=1e-3)
        assert upload["data"]["chars"] == len(upload_text(upload["id"]))
        assert upload["data"]["suspect"] is False
        assert upload["data"]["synth_attempts"] == 1

    # Texts / hashes untouched in the records themselves.
    by_id = {s["id"]: s for s in client.segments}
    assert by_id["s1"]["text"] == "Erster Absatz."
    assert by_id["s1"]["idx"] == 1 and by_id["s1"]["section_idx"] == 1
    assert by_id["s1"]["text_hash"] == "h1"
    assert by_id["s2"]["section_idx"] == 1

    # render.duration_sec = sum over ALL segments of the render (3 unchanged + 2 new).
    render_updates = [d for c, _i, d in client.updates if c == "wiki_renders"]
    assert len(render_updates) == 1
    expected_total = 10.0 + 0.05 * 14 + 0.05 * 15 + 40.0   # 51.45 -> 51.5
    assert render_updates[0]["duration_sec"] == pytest.approx(expected_total, abs=0.1)
    assert render_updates[0]["error"] == ""

    assert result["section_idx"] == 1
    assert len(result["segments"]) == 2
    assert result["segments"][0]["old_duration"] == 20.0
    assert result["segments"][0]["new_duration"] == pytest.approx(0.7, abs=1e-3)
    assert result["render_duration_sec"] == pytest.approx(expected_total, abs=0.1)


def upload_text(record_id: str) -> str:
    return {"s1": "Erster Absatz.", "s2": "Zweiter Absatz."}[record_id]


def test_resynth_section_empty_section_is_permanent_error(fake_synth):
    client = FakePB()
    with pytest.raises(worker.PermanentError, match="no segments for section 7"):
        worker.resynth_section(client, dict(RENDER), 7)
    assert fake_synth == []
    assert client.uploads == []


def test_resynth_section_dry_run_writes_nothing(fake_synth):
    client = FakePB()
    result = worker.resynth_section(client, dict(RENDER), 1, dry_run=True)
    assert fake_synth == []
    assert client.uploads == []
    assert not [u for u in client.updates if u[0] == "wiki_renders"]
    assert [s["new_duration"] for s in result["segments"]] == [None, None]
    assert [s["old_duration"] for s in result["segments"]] == [20.0, 30.0]


def test_resynth_section_tts_error_keeps_first_segment(monkeypatch):
    client = FakePB(segments=[seg(1, 1, "Gut.", 20.0), seg(2, 1, "BOOM", 30.0),
                              seg(3, 1, "Nie erreicht.", 40.0)])

    def _synth(model, voice, text, lang=None, idx=None, **kw):
        if text == "BOOM":
            raise tts.TTSError("LocalAI 500: boom")
        return tts.SynthResult(audio=b"ID3", duration=1.5, chars=len(text), attempts=1,
                               suspect=False)

    monkeypatch.setattr(tts, "synthesize_guarded", _synth)
    with pytest.raises(tts.TTSError):
        worker.resynth_section(client, dict(RENDER), 1)

    # First segment was uploaded, the rest is untouched, render not updated.
    assert [u["id"] for u in client.uploads] == ["s1"]
    assert client.segments[1]["audio"] == "000_old2.mp3"
    assert client.segments[2]["audio"] == "000_old3.mp3"
    assert not [u for u in client.updates if u[0] == "wiki_renders"]


def test_handle_rerender_marks_done(fake_synth):
    task = {"id": "task1", "render": "rend1", "section_idx": 1, "status": "queued", "created": 1}
    client = FakePB(tasks=[task])
    worker.handle_rerender(client, dict(task))

    statuses = [d["status"] for c, _i, d in client.updates if c == "wiki_rerenders"]
    assert statuses == ["running", "done"]
    assert client.tasks[0]["status"] == "done"
    assert client.tasks[0]["error"] == ""
    assert len(client.uploads) == 2


def test_handle_rerender_marks_failed_on_missing_section(fake_synth):
    task = {"id": "task2", "render": "rend1", "section_idx": 9, "status": "queued", "created": 1}
    client = FakePB(tasks=[task])
    worker.handle_rerender(client, dict(task))

    assert client.tasks[0]["status"] == "failed"
    assert "no segments for section 9" in client.tasks[0]["error"]
    assert client.uploads == []


def test_handle_rerender_marks_failed_on_tts_error(monkeypatch):
    def _synth(model, voice, text, lang=None, idx=None, **kw):
        raise tts.TTSError("LocalAI 500: boom")

    monkeypatch.setattr(tts, "synthesize_guarded", _synth)
    task = {"id": "task3", "render": "rend1", "section_idx": 1, "status": "queued", "created": 1}
    client = FakePB(tasks=[task])
    worker.handle_rerender(client, dict(task))

    assert client.tasks[0]["status"] == "failed"
    assert "TTSError" in client.tasks[0]["error"] and "boom" in client.tasks[0]["error"]
    assert client.uploads == []


def test_run_drains_rerenders_in_once_mode(fake_synth):
    task = {"id": "t1", "render": "rend1", "section_idx": 2, "status": "queued", "created": 1}
    client = FakePB(tasks=[task])
    processed = worker.run(client, once=True)
    assert processed == 1
    assert client.tasks[0]["status"] == "done"
    assert [u["id"] for u in client.uploads] == ["s3"]
