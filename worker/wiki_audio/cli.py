"""Command line helpers.

    python -m wiki_audio.cli sections <url> [--lang de]
    python -m wiki_audio.cli render  <url> --preset schnell --out /tmp/spike
    python -m wiki_audio.cli enqueue <url> [--preset qualitaet] [--priority 0]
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
