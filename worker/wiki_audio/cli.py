"""Command line helpers.

    python -m wiki_audio.cli sections <url> [--lang de]
    python -m wiki_audio.cli render  <url> --preset schnell --out /tmp/spike
    python -m wiki_audio.cli enqueue <url> [--preset qualitaet] [--priority 0]
    python -m wiki_audio.cli repair  <render_id> [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path

from . import config, pb, tts, wiki, worker


def cmd_sections(args: argparse.Namespace) -> int:
    lang, title = wiki.parse_target(args.target, args.lang)
    info = wiki.resolve(title, lang)
    html, revid = wiki.fetch_html(lang, info.page_id)
    sections = wiki.extract_sections(html, max_chars=0)  # 0 disables the length guard
    total = sum(len(s.text) for s in sections)
    print(f"{info.title} — {lang}:{info.page_id} rev {revid}")
    print(f"{info.url}")
    print(f"{len(sections)} sections, {total} chars")
    print()
    for section in sections:
        indent = "  " * max(section.level - 2, 0)
        paragraphs = len(section.text.split("\n\n"))
        print(
            f"[{section.idx:03d}] {'h%d' % section.level if section.level else 'intro'} "
            f"{indent}{section.heading} ({len(section.text)} chars, {paragraphs} paras)"
        )
    return 0


def cmd_render(args: argparse.Namespace) -> int:
    """Synthesise locally into a directory, without touching PocketBase."""
    preset = config.PRESETS.get(args.preset)
    if not preset:
        print(f"unknown preset {args.preset!r}; known: {', '.join(config.PRESETS)}", file=sys.stderr)
        return 2

    lang, title = wiki.parse_target(args.target, args.lang)
    info = wiki.resolve(title, lang)
    html, revid = wiki.fetch_html(lang, info.page_id)
    sections = wiki.extract_sections(html, max_chars=0)
    if args.section is not None:
        sections = [s for s in sections if s.idx == args.section]
        if not sections:
            print(f"section {args.section} not found", file=sys.stderr)
            return 2

    plan = worker.plan_segments(sections, lang, args.max_chars)
    if args.max_segments:
        plan = plan[: args.max_segments]

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"{info.title} ({lang}:{info.page_id}, rev {revid}) -> {out_dir}")
    print(f"preset {args.preset} ({preset['model']}), {len(plan)} segments")

    report: dict = {
        "target": args.target,
        "lang": lang,
        "page_id": info.page_id,
        "title": info.title,
        "revid": revid,
        "url": info.url,
        "preset": args.preset,
        "model": preset["model"],
        "voice": preset.get("voice"),
        "segments": [],
    }
    started = time.time()
    total_duration = 0.0
    for seg in plan:
        seg_started = time.time()
        audio = tts.synthesize(preset["model"], preset.get("voice"), seg.text, lang)
        duration = tts.probe_duration(audio)
        filename = f"{seg.idx:03d}.mp3"
        (out_dir / filename).write_bytes(audio)
        total_duration += duration
        entry = {
            "idx": seg.idx,
            "section_idx": seg.section_idx,
            "heading": seg.heading,
            "chars": len(seg.text),
            "bytes": len(audio),
            "duration_sec": round(duration, 2),
            "synthesis_sec": round(time.time() - seg_started, 1),
            "file": filename,
            "text": seg.text,
        }
        report["segments"].append(entry)
        print(
            f"[{seg.idx:03d}] {len(seg.text):4d} chars -> {filename} "
            f"({duration:.1f}s audio, {entry['synthesis_sec']}s synth)"
        )

    report["segment_count"] = len(report["segments"])
    report["chars"] = sum(s["chars"] for s in report["segments"])
    report["duration_sec"] = round(total_duration, 2)
    report["synthesis_sec"] = round(time.time() - started, 1)
    (out_dir / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        f"done: {report['segment_count']} segments, {report['chars']} chars, "
        f"{report['duration_sec']}s audio in {report['synthesis_sec']}s"
    )
    return 0


def cmd_enqueue(args: argparse.Namespace) -> int:
    """Create (or report) wiki_articles + wiki_renders for a target."""
    if args.preset not in config.PRESETS:
        print(f"unknown preset {args.preset!r}; known: {', '.join(config.PRESETS)}", file=sys.stderr)
        return 2

    lang, title = wiki.parse_target(args.target, args.lang)
    info = wiki.resolve(title, lang)

    with pb.PBClient() as client:
        article = client.first(
            "wiki_articles",
            f'lang="{pb.quote_filter_value(lang)}" && page_id={info.page_id}',
        )
        if article is None:
            article = client.create(
                "wiki_articles",
                {"lang": lang, "page_id": info.page_id, "title": info.title, "url": info.url},
            )
            print(f"created wiki_articles {article['id']}")
        else:
            print(f"existing wiki_articles {article['id']}")

        render = client.first(
            "wiki_renders",
            f'article="{article["id"]}" && revision={info.revid} '
            f'&& voice="{pb.quote_filter_value(args.preset)}"',
        )
        created = False
        if render is None:
            render = client.create(
                "wiki_renders",
                {
                    "article": article["id"],
                    "revision": info.revid,
                    "voice": args.preset,
                    "status": "queued",
                    "priority": args.priority,
                    "attempts": 0,
                },
            )
            created = True
            print(f"created wiki_renders {render['id']}")
        else:
            print(f"existing wiki_renders {render['id']} (status={render.get('status')})")

    print(f"article_id={article['id']}")
    print(f"render_id={render['id']}")
    print(f"created={'yes' if created else 'no'} status={render.get('status')} "
          f"title={info.title!r} revid={info.revid}")
    return 0


def _list_segments(client: pb.PBClient, render_id: str) -> list[dict]:
    """All segments of a render, sorted by idx (paginated, 500 per page)."""
    segments: list[dict] = []
    page = 1
    while True:
        items = client.list(
            "wiki_segments",
            filter=f'render="{pb.quote_filter_value(render_id)}"',
            sort="idx",
            per_page=500,
            page=page,
        )
        segments.extend(items)
        if len(items) < 500:
            return segments
        page += 1


def _seg_chars(seg: dict) -> int:
    return int(seg.get("chars") or len(seg.get("text") or ""))


def _seg_duration(seg: dict) -> float:
    return float(seg.get("duration_sec") or 0.0)


def needs_repair(seg: dict) -> bool:
    """A segment needs re-synthesis if it is flagged or still looks derailed."""
    return bool(seg.get("suspect")) or tts.is_suspicious(_seg_duration(seg), _seg_chars(seg))


def cmd_repair(args: argparse.Namespace) -> int:
    """Re-synthesise derailed segments of an existing render in place."""
    with pb.PBClient() as client:
        try:
            render = client.get("wiki_renders", args.render_id)
        except pb.PBError as exc:
            print(f"render {args.render_id}: {exc}", file=sys.stderr)
            return 2

        voice = render.get("voice") or config.DEFAULT_VOICE
        preset = config.PRESETS.get(voice)
        if not preset:
            print(f"unknown voice preset {voice!r}", file=sys.stderr)
            return 2

        article = client.get("wiki_articles", render["article"])
        lang = article.get("lang") or "de"
        segments = _list_segments(client, args.render_id)
        if not segments:
            print(f"render {args.render_id} has no segments", file=sys.stderr)
            return 1

        broken = [seg for seg in segments if needs_repair(seg)]
        print(
            f"render {args.render_id} ({article.get('title')}): {len(segments)} segments, "
            f"voice={voice}, {len(broken)} verdächtig"
        )
        if not broken:
            print("nichts zu tun (alle Segmente unverdächtig)")
            return 0

        total_before = sum(_seg_duration(s) for s in segments)
        print(f"{'idx':>4} {'chars':>5} {'alt s':>8} {'ratio':>6} | {'neu s':>8} {'ratio':>6} {'try':>3}")
        if args.dry_run:
            for seg in broken:
                print(
                    f"{int(seg.get('idx') or 0):4d} {_seg_chars(seg):5d} "
                    f"{_seg_duration(seg):8.2f} {_seg_duration(seg) / max(_seg_chars(seg), 1):6.3f} | "
                    f"{'-':>8} {'-':>6} {'-':>3}"
                )
            print(f"dry-run: {len(broken)} Segmente würden neu synthetisiert "
                  f"(Summe bleibt {total_before:.1f}s)")
            return 0

        new_durations: dict[str, float] = {}
        for seg in broken:
            idx = int(seg.get("idx") or 0)
            old_duration = _seg_duration(seg)
            chars = _seg_chars(seg)
            synth = tts.synthesize_guarded(
                model=preset["model"],
                voice=preset.get("voice"),
                text=seg["text"],
                lang=lang,
                idx=idx,
            )
            fields = {
                "duration_sec": round(synth.duration, 3),
                "chars": len(seg["text"]),
                "suspect": synth.suspect,
                "synth_attempts": synth.attempts,
            }
            client.upload(
                "wiki_segments",
                seg["id"],
                "audio",
                f"{idx:03d}.mp3",
                synth.audio,
                "audio/mpeg",
                data=fields,
            )
            new_durations[seg["id"]] = synth.duration
            print(
                f"{idx:4d} {chars:5d} {old_duration:8.2f} {old_duration / max(chars, 1):6.3f} | "
                f"{synth.duration:8.2f} {synth.ratio:6.3f} {synth.attempts:3d}"
                f"{'  SUSPECT' if synth.suspect else ''}"
            )

        total_after = sum(new_durations.get(s["id"], _seg_duration(s)) for s in segments)
        total_chars = sum(_seg_chars(s) for s in segments)
        client.update(
            "wiki_renders",
            args.render_id,
            {
                "segment_count": len(segments),
                "chars": total_chars,
                "duration_sec": round(total_after),
                "error": "",
            },
        )
        print(
            f"Summe duration_sec: {total_before:.1f} -> {total_after:.1f} "
            f"({len(broken)} Segmente neu synthetisiert, {len(segments)} gesamt)"
        )
    return 0


def cmd_resynth(args: argparse.Namespace) -> int:
    """Re-synthesise one chapter (all segments of a section_idx) in place."""
    with pb.PBClient() as client:
        try:
            render = client.get("wiki_renders", args.render_id)
        except pb.PBError as exc:
            print(f"render {args.render_id}: {exc}", file=sys.stderr)
            return 2

        try:
            result = worker.resynth_section(
                client, render, args.section, dry_run=args.dry_run
            )
        except worker.PermanentError as exc:
            print(f"resynth {args.render_id} section {args.section}: {exc}", file=sys.stderr)
            return 1

        segments = result["segments"]
        print(
            f"render {args.render_id} (voice={render.get('voice')}), "
            f"section {args.section}: {len(segments)} Segmente"
        )
        print(f"{'idx':>4} {'chars':>5} {'alt s':>8} {'ratio':>6} | {'neu s':>8} {'ratio':>6} {'try':>3}")
        for seg in segments:
            chars = max(seg["chars"], 1)
            old = seg["old_duration"]
            if args.dry_run:
                print(
                    f"{seg['idx']:4d} {seg['chars']:5d} {old:8.2f} {old / chars:6.3f} | "
                    f"{'-':>8} {'-':>6} {'-':>3}"
                )
            else:
                print(
                    f"{seg['idx']:4d} {seg['chars']:5d} {old:8.2f} {old / chars:6.3f} | "
                    f"{seg['new_duration']:8.2f} {seg['ratio'] or 0.0:6.3f} "
                    f"{seg['attempts'] or 0:3d}{'  SUSPECT' if seg['suspect'] else ''}"
                )
        if args.dry_run:
            print(f"dry-run: {len(segments)} Segmente würden neu synthetisiert")
        else:
            print(
                f"fertig: {len(segments)} Segmente in {result['synthesis_sec']}s, "
                f"render.duration_sec={result['render_duration_sec']}"
            )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="wiki_audio.cli", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p_sections = sub.add_parser("sections", help="print sections of an article")
    p_sections.add_argument("target")
    p_sections.add_argument("--lang", default=None)
    p_sections.set_defaults(func=cmd_sections)

    p_render = sub.add_parser("render", help="synthesise locally (no PocketBase)")
    p_render.add_argument("target")
    p_render.add_argument("--preset", default=config.DEFAULT_VOICE, choices=sorted(config.PRESETS))
    p_render.add_argument("--out", default="/tmp/spike")
    p_render.add_argument("--lang", default=None)
    p_render.add_argument("--max-chars", type=int, default=config.CHUNK_CHARS)
    p_render.add_argument("--max-segments", type=int, default=None)
    p_render.add_argument("--section", type=int, default=None, help="only this section idx")
    p_render.set_defaults(func=cmd_render)

    p_enq = sub.add_parser("enqueue", help="create wiki_articles/wiki_renders rows")
    p_enq.add_argument("target")
    p_enq.add_argument("--preset", default=config.DEFAULT_VOICE, choices=sorted(config.PRESETS))
    p_enq.add_argument("--priority", type=int, default=0)
    p_enq.add_argument("--lang", default=None)
    p_enq.set_defaults(func=cmd_enqueue)
    p_rep = sub.add_parser("repair", help="re-synthesise derailed segments of a render")
    p_rep.add_argument("render_id")
    p_rep.add_argument("--dry-run", action="store_true", help="only list suspicious segments")
    p_rep.set_defaults(func=cmd_repair)
    p_res = sub.add_parser("resynth", help="re-synthesise one chapter (section_idx) in place")
    p_res.add_argument("render_id")
    p_res.add_argument("--section", type=int, required=True, help="section_idx of the chapter")
    p_res.add_argument("--dry-run", action="store_true", help="only list the segments")
    p_res.set_defaults(func=cmd_resynth)
    return parser


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
