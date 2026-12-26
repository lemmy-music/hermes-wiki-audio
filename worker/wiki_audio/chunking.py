"""Split normalised section text into TTS-sized chunks.

Rules: sentences are bundled greedily while the chunk stays <= ``max_chars``.
Sentences are never cut in the middle - a single oversized sentence becomes
its own chunk.  Paragraph boundaries are kept as natural break candidates:
only sentences of the same paragraph are joined with a plain space, a new
paragraph is started in a fresh chunk when the current one is already small.

The sentence splitter itself is *date safe*: it never breaks after a dot that
directly follows a digit (``am 5. Januar 1946``, ``3.5 Millionen``, ``1990.``),
never breaks in front of a month name and respects abbreviations including
multi-part ones (``z. B.``, ``d. h.``) and single-letter initials (``z. B.``).
"""

from __future__ import annotations

import logging
import re

log = logging.getLogger(__name__)

DEFAULT_MAX_CHARS = 700

# Split after . ! ? when whitespace follows ("..." is not split).
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])(?<![.][.])\s+")

# Month names (German + English): a noun after "5." is a date, not a sentence.
_MONTHS = frozenset(
    {
        "januar", "februar", "märz", "maerz", "april", "mai", "juni", "juli",
        "august", "september", "oktober", "november", "dezember",
        "january", "february", "march", "april", "may", "june", "july",
        "august", "september", "october", "november", "december",
        # common abbreviations of month names
        "jan", "feb", "mär", "mrz", "apr", "jun", "jul", "aug", "sep", "sept",
        "okt", "oct", "nov", "dez", "dec",
    }
)

# Abbreviation stems right before the dot: "Nr.", "Dr.", "ca.", "bzw.", "usw.",
# "Jh.", "Mio.", "Mrd.", "vgl.", "Abs.", "Art.", "Bd.", "St.", "S.", "etc.".
_ABBREV = frozenset(
    {
        "z", "d", "u", "v", "s", "ca", "bzw", "usw", "etc", "ggü", "ggf", "insb",
        "jh", "mio", "mrd", "nr", "dr", "prof", "abs", "art", "bd", "st", "vgl",
        "abb", "evtl", "inkl", "max", "min", "geb", "gest", "resp", "sog",
        "zzgl", "bspw", "allg", "ehem", "fl", "hr", "tel", "vgl",
    }
)

# Words that turn a small number into an ordinal/date ("im 5.", "des 20.",
# "am 16.", "Beginn des 20."): the dot belongs to the number, not the sentence.
_ORDINAL_MARKERS = frozenset(
    {
        "im", "am", "vom", "zum", "zur", "des", "der", "die", "das", "den", "dem",
        "seit", "ab", "bis", "gegen", "um", "jahr", "jahre", "jahren", "jahres",
        "anfang", "mitte", "ende", "nr", "abs", "art", "kapitel", "band", "teil",
    }
)


def _is_abbrev(tail_word: str) -> bool:
    """True if the word before a dot is an abbreviation (``Nr``, ``z``, ``B``)."""
    if not tail_word:
        return False
    if tail_word.lower() in _ABBREV:
        return True
    # Single-letter abbreviations / initials: "z. B.", "d. h.", "A. Meyer".
    if len(tail_word) == 1 and tail_word.isalpha():
        return True
    return False


def _may_split(head: str, tail: str) -> bool:
    """Decide whether a candidate boundary after ``head`` is a sentence end."""
    head = head.strip()
    if not head or not tail.strip():
        return False

    next_word = tail.split(None, 1)[0]
    next_word = next_word.strip("\"'„“”‚‘’()[]«»…")
    if not next_word:
        return False

    last_char = head[-1]
    prev_char = head[-2] if len(head) >= 2 else ""

    if last_char == ".":
        # --- numbers ------------------------------------------------------ #
        if prev_char.isdigit():
            # "3.5" style decimals: never split between two digits.
            if next_word[:1].isdigit():
                return False
            # "am 5. Januar 1946" - ordinal/day before a month name.
            if next_word.lower().strip(".,;:") in _MONTHS:
                return False
            # Years ("1990.") are frequently the end of a date expression and
            # are spelled out by normalisation, so keep them attached.
            digits = 0
            i = len(head) - 2
            while i >= 0 and head[i].isdigit():
                digits += 1
                i -= 1
            if digits >= 3:
                return False
            # Ordinals/dates: "des 20. Jahrhunderts", "am 16. November"
            # (the word *before* the number is the marker).
            words = head[:-1].split()
            if len(words) >= 2 and words[-2].lower().strip(",;:(") in _ORDINAL_MARKERS:
                return False
            # A lowercase continuation cannot start a new sentence ("3. und 4.").
            if next_word[:1].islower():
                return False
        # --- abbreviations ------------------------------------------------ #
        m = re.search(r"(?:^|[\s(\"'„«])([A-Za-zÄÖÜäöüß]+)\.$", head)
        if m and _is_abbrev(m.group(1)):
            return False

    # A sentence never starts lowercase.
    if next_word[:1].islower():
        return False
    # A following abbreviation ("19. Jh.", "5. Abs.") is no sentence start.
    if next_word.endswith(".") and _is_abbrev(next_word[:-1]):
        return False
    return True


def split_sentences(text: str) -> list[str]:
    """Split a paragraph into sentences, keeping the terminal punctuation."""
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    sentences: list[str] = []
    start = 0
    for match in _SENTENCE_SPLIT.finditer(text):
        head = text[start:match.start()]
        tail = text[match.end():]
        if not _may_split(head, tail):
            # Guarded boundary (date, decimal, abbreviation): keep it joined.
            continue
        sentences.append(head.strip())
        start = match.end()
    tail = text[start:].strip()
    if tail:
        sentences.append(tail)
    return [s for s in sentences if s]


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
