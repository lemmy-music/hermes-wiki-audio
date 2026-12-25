"""Split normalised section text into TTS-sized chunks.

Rules: sentences are bundled greedily while the chunk stays <= ``max_chars``.
Sentences are never cut in the middle - a single oversized sentence becomes
its own chunk.  Paragraph boundaries are kept as natural break candidates:
only sentences of the same paragraph are joined with a plain space, a new
paragraph is started in a fresh chunk when the current one is already small.
"""

from __future__ import annotations

import logging
import re

log = logging.getLogger(__name__)

DEFAULT_MAX_CHARS = 700

# Split after . ! ? when whitespace follows ("..." is not split).
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])(?<![.][.])\s+")

# Sentence tail that is really an abbreviation, e.g. "Nr. 5" or "Dr. Meier".
_ABBREV_TAIL = re.compile(
    r"(?:^|\s)(?:z|d|u|v|s|ca|bzw|usw|ggü|insb|Jh|Mio|Mrd|Nr|Dr|geb|gest|vgl|Abb|bzw|evtl|inkl|max|min)\.$"
)


def split_sentences(text: str) -> list[str]:
    """Split a paragraph into sentences, keeping the terminal punctuation."""
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    parts = _SENTENCE_SPLIT.split(text)
    sentences: list[str] = []
    for part in parts:
        part = part.strip()
        if not part:
            continue
        # Guard: never split right after a known abbreviation (e.g. "Nr. 5").
        if sentences and _ABBREV_TAIL.search(sentences[-1]):
            sentences[-1] = f"{sentences[-1]} {part}"
        else:
            sentences.append(part)
    return sentences


def _bundle(sentences: list[str], max_chars: int) -> list[str]:
    """Greedily join sentences into chunks of at most ``max_chars``."""
    chunks: list[str] = []
    current = ""
    for sentence in sentences:
        if len(sentence) > max_chars:
            # Oversized single sentence: emit on its own, never cut mid-sentence.
            log.warning("sentence of %d chars exceeds chunk limit %d", len(sentence), max_chars)
            if current:
                chunks.append(current)
                current = ""
            chunks.append(sentence)
            continue
        if not current:
            current = sentence
        elif len(current) + 1 + len(sentence) <= max_chars:
            current = f"{current} {sentence}"
        else:
            chunks.append(current)
            current = sentence
    if current:
        chunks.append(current)
    return chunks


def chunk_paragraph(paragraph: str, max_chars: int = DEFAULT_MAX_CHARS) -> list[str]:
    """Bundle the sentences of one paragraph into chunks <= ``max_chars``."""
    paragraph = re.sub(r"\s+", " ", paragraph).strip()
    if not paragraph:
        return []
    if len(paragraph) <= max_chars:
        return [paragraph]
    return _bundle(split_sentences(paragraph), max_chars)


def chunk_paragraphs(
    paragraphs: list[str], max_chars: int = DEFAULT_MAX_CHARS
) -> list[str]:
    """Chunk a section given as a list of (normalised) paragraphs.

    Sentences of consecutive paragraphs are bundled together, so short
    paragraphs do not produce tiny, expensive TTS requests.
    """
    sentences: list[str] = []
    for paragraph in paragraphs:
        sentences.extend(split_sentences(paragraph))
    if not sentences:
        return []
    return _bundle(sentences, max_chars)


def chunk_section_text(
    text: str, max_chars: int = DEFAULT_MAX_CHARS, lang: str = "de"
) -> list[str]:
    """Normalise a section's raw text (blank-line paragraphs) and chunk it."""
    from .clean import normalize

    paragraphs = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
    normalised = [normalize(p, lang) for p in paragraphs]
    return chunk_paragraphs([p for p in normalised if p], max_chars)
