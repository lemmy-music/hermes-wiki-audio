"""Poll loop: claim queued renders, synthesise segments, store them in PocketBase.

Run as ``python -m wiki_audio.worker`` (endless loop) or with ``--once`` to
drain the current queue and exit (used by tests / the E2E run).
"""

from __future__ import annotations

import argparse
import hashlib
import logging
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from . import chunking, clean, config, pb, tts, wiki

log = logging.getLogger("wiki_audio.worker")


class PermanentError(Exception):
    """A failure that retrying cannot fix (e.g. unknown voice preset)."""


@dataclass
class SegmentPlan:
    idx: int
    section_idx: int
    heading: str
    text: str
    text_hash: str


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _now() -> datetime:
    return datetime.now(timezone.utc)


def _pb_date(dt: datetime) -> str:
    """PocketBase date format: 'YYYY-MM-DD HH:MM:SS.mmmZ' (UTC)."""
    utc = dt.astimezone(timezone.utc)
    return utc.strftime("%Y-%m-%d %H:%M:%S.") + f"{utc.microsecond // 1000:03d}Z"


def text_hash(heading: str, text: str) -> str:
    return hashlib.sha256(f"{heading}\n{text}".encode("utf-8")).hexdigest()


def plan_segments(
    sections: list[wiki.Section], lang: str, max_chars: int | None = None
) -> list[SegmentPlan]:
    """Normalise every section and split it into TTS chunks (global idx)."""
    limit = max_chars or config.CHUNK_CHARS
    plan: list[SegmentPlan] = []
    idx = 0
    for section in sections:
        paragraphs = [p for p in section.text.split("\n\n") if p.strip()]
        normalised = [clean.normalize(p, lang) for p in paragraphs]
        chunks = chunking.chunk_paragraphs([p for p in normalised if p], limit)
        for chunk in chunks:
            plan.append(
                SegmentPlan(
                    idx=idx,
                    section_idx=section.idx,
                    heading=section.heading,
                    text=chunk,
                    text_hash=text_hash(section.heading, chunk),
                )
            )
            idx += 1
    return plan


# --------------------------------------------------------------------------- #
# job handling
# --------------------------------------------------------------------------- #
def claim(client: pb.PBClient, render: dict) -> dict:
    """Lease a queued render: status fetching, attempts+1, lease_until +10min."""
    attempts = int(render.get("attempts") or 0) + 1
    return client.update(
        "wiki_renders",
        render["id"],
        {
            "status": "fetching",
            "attempts": attempts,
            "lease_until": _pb_date(_now() + timedelta(minutes=config.LEASE_MINUTES)),
            "error": "",
        },
    )


def process_render(client: pb.PBClient, render: dict) -> dict:
    """Fetch the article, chunk it, synthesise missing segments, mark ready."""
    rid = render["id"]
    voice_name = render.get("voice") or config.DEFAULT_VOICE
    preset = config.PRESETS.get(voice_name)
    if not preset:
        raise PermanentError(f"unknown voice: {voice_name}")

    article_rec = client.get("wiki_articles", render["article"])
    lang = article_rec["lang"]
    page_id = int(article_rec["page_id"])

    # Resolve by page id (never guess from the title): fresh revid + url.
    info = wiki.resolve_by_page_id(lang, page_id)
    html, revid = wiki.fetch_html(lang, page_id)
    revid = revid or info.revid

    # Keep the article record in sync (title can change via moves/redirects).
    if article_rec.get("title") != info.title or article_rec.get("url") != info.url:
        client.update(
            "wiki_articles",
            article_rec["id"],
            {"title": info.title, "url": info.url},
        )

    client.update(
        "wiki_renders",
        rid,
        {"revision": revid, "status": "rendering", "error": ""},
    )
    log.info("render %s: %s (%s, page %s, rev %s)", rid, info.title, lang, page_id, revid)

    sections = wiki.extract_sections(html, max_chars=config.MAX_CHARS)
    if not sections:
        raise PermanentError("no narratable sections found")
    plan = plan_segments(sections, lang)
    total_chars = sum(len(seg.text) for seg in plan)
    log.info(
        "render %s: %d sections, %d segments, %d chars", rid, len(sections), len(plan), total_chars
    )

    started = time.time()
    done = 0
    done_chars = 0
    duration_sum = 0.0
    for seg in plan:
        existing = client.first("wiki_segments", f'render="{rid}" && idx={seg.idx}')
        if (
            existing
            and existing.get("text_hash") == seg.text_hash
            and existing.get("audio")
            and not existing.get("suspect")
        ):
            # Resume: identical text, audio stored and not flagged as a derail.
            done += 1
            done_chars += int(existing.get("chars") or len(seg.text))
            duration_sum += float(existing.get("duration_sec") or 0.0)
            log.info("[%s %d/%d] segment %d unchanged, skipping", rid[:6], done, len(plan), seg.idx)
            continue

        seg_started = time.time()
        synth = tts.synthesize_guarded(
            model=preset["model"],
            voice=preset.get("voice"),
            text=seg.text,
            lang=lang,
            idx=seg.idx,
        )
        audio, duration = synth.audio, synth.duration
        fields = {
            "render": rid,
            "idx": seg.idx,
            "section_idx": seg.section_idx,
            "heading": seg.heading,
            "text": seg.text,
            "text_hash": seg.text_hash,
            "duration_sec": round(duration, 3),
            "chars": len(seg.text),
            "suspect": synth.suspect,
            "synth_attempts": synth.attempts,
        }
        filename = f"{seg.idx:03d}.mp3"
        if existing:
            client.upload("wiki_segments", existing["id"], "audio", filename, audio, "audio/mpeg", data=fields)
        else:
            client.create_with_file("wiki_segments", fields, "audio", filename, audio, "audio/mpeg")

        done += 1
        done_chars += len(seg.text)
        duration_sum += duration
        log.info(
            "[%s %d/%d] segment %d (%d chars) -> %.1fs audio (ratio %.3f, %d attempt(s)%s) in %.1fs",
            rid[:6], done, len(plan), seg.idx, len(seg.text), duration, synth.ratio,
            synth.attempts, ", SUSPECT" if synth.suspect else "", time.time() - seg_started,
        )

        if done % max(config.PROGRESS_EVERY, 1) == 0:
            client.update(
                "wiki_renders",
                rid,
                {"segment_count": done, "duration_sec": round(duration_sum, 1)},
            )

    client.update(
        "wiki_renders",
        rid,
        {
            "status": "ready",
            "section_count": len(sections),
            "segment_count": done,
            "chars": done_chars,
            "duration_sec": round(duration_sum),
            "error": "",
            "lease_until": "",
        },
    )
    elapsed = time.time() - started
    log.info(
        "render %s ready: %d segments, %d chars, %.0fs audio, synthesised in %.0fs",
        rid, done, done_chars, duration_sum, elapsed,
    )
    return {
        "render_id": rid,
        "segments": done,
        "chars": done_chars,
        "duration_sec": round(duration_sum),
        "synthesis_sec": round(elapsed),
    }


def handle_job(client: pb.PBClient, render: dict) -> None:
    rid = render["id"]
    try:
        leased = claim(client, render)
    except pb.PBError as exc:
        log.error("could not lease render %s: %s", rid, exc)
        return

    try:
        process_render(client, leased)
    except PermanentError as exc:
        log.error("render %s failed permanently: %s", rid, exc)
        _safe_update(
            client, rid, {"status": "failed", "error": str(exc)[:500], "lease_until": ""}
        )
    except Exception as exc:  # noqa: BLE001 - worker must never die on one job
        attempts = int(leased.get("attempts") or 1)
        status = "queued" if attempts < config.MAX_ATTEMPTS else "failed"
        log.exception("render %s failed (attempt %d/%d)", rid, attempts, config.MAX_ATTEMPTS)
        # Re-queued jobs wait RETRY_DELAY before the poller picks them up again,
        # so a broken backend does not burn all attempts within seconds.
        lease = (
            _pb_date(_now() + timedelta(seconds=config.RETRY_DELAY))
            if status == "queued"
            else ""
        )
        _safe_update(
            client,
            rid,
            {
                "status": status,
                "error": f"{type(exc).__name__}: {exc}"[:500],
                "lease_until": lease,
            },
        )


def _safe_update(client: pb.PBClient, render_id: str, data: dict) -> None:
    try:
        client.update("wiki_renders", render_id, data)
    except pb.PBError as exc:
        log.error("could not update render %s: %s", render_id, exc)


# --------------------------------------------------------------------------- #
# per-chapter re-synthesis (wiki_rerenders)
# --------------------------------------------------------------------------- #
def list_all_segments(client: pb.PBClient, filter: str, sort: str = "idx") -> list[dict]:
    """Every segment matching ``filter`` (paginated, 500 per page)."""
    segments: list[dict] = []
    page = 1
    while True:
        items = client.list("wiki_segments", filter=filter, sort=sort, per_page=500, page=page)
        segments.extend(items)
        if len(items) < 500:
            return segments
        page += 1


def section_segments(client: pb.PBClient, render_id: str, section_idx: int) -> list[dict]:
    """Segments of one chapter (section_idx), ordered by idx."""
    return list_all_segments(
        client,
        f'render="{pb.quote_filter_value(render_id)}" && section_idx={int(section_idx)}',
    )


def render_duration_sum(client: pb.PBClient, render_id: str) -> float:
    segments = list_all_segments(
        client, f'render="{pb.quote_filter_value(render_id)}"'
    )
    return sum(float(seg.get("duration_sec") or 0.0) for seg in segments)


def resynth_section(
    client: pb.PBClient,
    render: dict,
    section_idx: int,
    *,
    dry_run: bool = False,
) -> dict:
    """Re-synthesise every segment of one chapter in place.

    Texts, ``idx``, ``section_idx``, ``heading`` and ``text_hash`` stay
    untouched; only the audio file and the metrics are replaced.  After all
    segments succeeded the render's ``duration_sec`` is recomputed from the
    sum of all its segments.

    Raises ``PermanentError`` when the voice preset is unknown or the chapter
    has no segments, and re-raises TTS errors (already updated segments stay).
    """
    rid = render["id"]
    voice_name = render.get("voice") or config.DEFAULT_VOICE
    preset = config.PRESETS.get(voice_name)
    if not preset:
        raise PermanentError(f"unknown voice: {voice_name}")

    article = render.get("article")
    if isinstance(article, str):
        article = client.get("wiki_articles", article)
    lang = (article or {}).get("lang") or "de"

    segments = section_segments(client, rid, section_idx)
    if not segments:
        raise PermanentError(f"no segments for section {section_idx}")

    log.info(
        "rerender %s section %d: %d segments (voice=%s, lang=%s)",
        rid, section_idx, len(segments), voice_name, lang,
    )
    started = time.time()
    results: list[dict] = []
    for seg in segments:
        idx = int(seg.get("idx") or 0)
        chars = len(seg.get("text") or "")
        old_duration = float(seg.get("duration_sec") or 0.0)
        entry = {
            "idx": idx,
            "chars": chars,
            "old_duration": old_duration,
            "new_duration": None,
            "ratio": None,
            "attempts": None,
            "suspect": False,
        }
        if dry_run:
            results.append(entry)
            continue

        seg_started = time.time()
        synth = tts.synthesize_guarded(
            model=preset["model"],
            voice=preset.get("voice"),
            text=seg["text"],
            lang=lang,
            idx=idx,
        )
        fields = {
            "duration_sec": round(synth.duration, 3),
            "chars": chars,
            "suspect": synth.suspect,
            "synth_attempts": synth.attempts,
        }
        client.upload(
            "wiki_segments", seg["id"], "audio", f"{idx:03d}.mp3",
            synth.audio, "audio/mpeg", data=fields,
        )
        entry.update(
            new_duration=synth.duration,
            ratio=synth.ratio,
            attempts=synth.attempts,
            suspect=bool(synth.suspect),
        )
        results.append(entry)
        log.info(
            "rerender %s section %d: segment %d (%d chars) %.1fs -> %.1fs audio "
            "(ratio %.3f, %d attempt(s)%s) in %.1fs",
            rid, section_idx, idx, chars, old_duration, synth.duration, synth.ratio,
            synth.attempts, ", SUSPECT" if synth.suspect else "", time.time() - seg_started,
        )

    total = None
    if not dry_run:
        total = render_duration_sum(client, rid)
        client.update(
            "wiki_renders",
            rid,
            {"duration_sec": round(total, 1), "error": ""},
        )
        log.info(
            "rerender %s section %d done: %d segments, render duration %.1fs in %.1fs",
            rid, section_idx, len(results), total, time.time() - started,
        )
    return {
        "render_id": rid,
        "section_idx": section_idx,
        "segments": results,
        "render_duration_sec": round(total, 1) if total is not None else None,
        "synthesis_sec": round(time.time() - started, 1),
    }


def _safe_rerender_update(client: pb.PBClient, task_id: str, data: dict) -> None:
    try:
        client.update("wiki_rerenders", task_id, data)
    except pb.PBError as exc:
        log.error("could not update wiki_rerenders %s: %s", task_id, exc)


def handle_rerender(client: pb.PBClient, task: dict) -> None:
    """Run one queued wiki_rerenders request (queued -> running -> done/failed)."""
    tid = task["id"]
    section_idx = int(task.get("section_idx") or 0)
    _safe_rerender_update(client, tid, {"status": "running", "error": ""})
    try:
        render = client.get("wiki_renders", task["render"])
        resynth_section(client, render, section_idx)
    except PermanentError as exc:
        log.error("rerender %s (render %s, section %d) failed: %s",
                  tid, task.get("render"), section_idx, exc)
        _safe_rerender_update(client, tid, {"status": "failed", "error": str(exc)[:500]})
    except Exception as exc:  # noqa: BLE001 - worker must never die on one job
        log.exception("rerender %s (render %s, section %d) failed",
                      tid, task.get("render"), section_idx)
        _safe_rerender_update(
            client, tid, {"status": "failed", "error": f"{type(exc).__name__}: {exc}"[:1000]}
        )
    else:
        _safe_rerender_update(client, tid, {"status": "done", "error": ""})


def poll_rerenders(client: pb.PBClient, limit: int = 3) -> int:
    """Process queued wiki_rerenders requests; returns the number handled."""
    tasks = client.list("wiki_rerenders", filter='status="queued"', sort="created", per_page=limit)
    for task in tasks:
        handle_rerender(client, task)
    return len(tasks)


# --------------------------------------------------------------------------- #
# main loop
# --------------------------------------------------------------------------- #
def run(client: pb.PBClient, *, once: bool = False, limit: int = 3) -> int:
    """Process queued renders.  With ``once`` drain the queue and return."""
    processed = 0
    while True:
        try:
            # lease_until is empty for fresh jobs and in the future while a job
            # is leased or waiting for its retry backoff.
            now_iso = _pb_date(_now())
            jobs = client.list(
                "wiki_renders",
                filter=f'status="queued" && lease_until<="{now_iso}"',
                sort="-priority,created",
                per_page=limit,
            )
        except Exception:  # noqa: BLE001 - keep polling through PB hiccups
            log.exception("polling PocketBase failed")
            if once:
                raise
            time.sleep(max(config.POLL_INTERVAL, 1.0))
            continue

        if jobs:
            for job in jobs:
                handle_job(client, job)
                processed += 1

        # Per-chapter re-syntheses piggyback on the same poll loop.  They are
        # short and must feel immediate, so they are handled after the big
        # renders in every iteration (and also while the render queue is idle).
        tasks: list[dict] = []
        try:
            tasks = client.list(
                "wiki_rerenders", filter='status="queued"', sort="created", per_page=limit
            )
        except Exception:  # noqa: BLE001 - keep polling through PB hiccups
            log.exception("polling wiki_rerenders failed")
            if once:
                raise
        for task in tasks:
            handle_rerender(client, task)
            processed += 1

        if not jobs and not tasks:
            log.info("queue empty (%d jobs processed)", processed)
            if once:
                return processed
            time.sleep(max(config.POLL_INTERVAL, 0.1))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="wiki_audio.worker", description=__doc__)
    parser.add_argument("--once", action="store_true", help="drain the queue once and exit")
    parser.add_argument("--limit", type=int, default=3, help="jobs fetched per poll")
    parser.add_argument("--log-level", default="INFO")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )
    # httpx logs every single request at INFO - far too chatty for a poll loop.
    logging.getLogger("httpx").setLevel(logging.WARNING)

    with pb.PBClient() as client:
        log.info(
            "worker starting (poll=%.1fs, voice=%s, max_chars=%d, once=%s)",
            config.POLL_INTERVAL, config.DEFAULT_VOICE, config.MAX_CHARS, args.once,
        )
        try:
            run(client, once=args.once, limit=args.limit)
        except KeyboardInterrupt:
            log.info("interrupted, shutting down")
            return 130
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
