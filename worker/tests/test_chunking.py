"""Tests for chunking text into TTS-sized segments."""

from __future__ import annotations

import pytest

from wiki_audio import chunking, worker

MAX = 700


SENTENCE = "Dies ist ein vollständiger Satz mit ausreichend vielen Wörtern, "


def _sentences(count: int, tail: str = ".") -> str:
    return " ".join(f"{SENTENCE}{i}{tail}" for i in range(count))


# --------------------------------------------------------------------------- #
# split_sentences
# --------------------------------------------------------------------------- #
def test_split_sentences_simple():
    text = "Erster Satz. Zweiter Satz! Dritter Satz?"
    assert chunking.split_sentences(text) == [
        "Erster Satz.",
        "Zweiter Satz!",
        "Dritter Satz?",
    ]


def test_split_sentences_keeps_abbreviations():
    text = "Siehe Nr. 5 auf Seite 3. Danach geht es weiter."
    assert chunking.split_sentences(text) == [
        "Siehe Nr. 5 auf Seite 3.",
        "Danach geht es weiter.",
    ]


def test_split_sentences_does_not_split_ellipsis():
    text = "Und dann ... kam er. Ende."
    assert chunking.split_sentences(text) == ["Und dann ... kam er.", "Ende."]


def test_split_sentences_empty():
    assert chunking.split_sentences("   ") == []


def test_split_sentences_does_not_split_german_date():
    """A day-month date must never be torn apart ("... am 5. Januar 1946")."""
    text = (
        "Die Verhandlungen mündeten in der Anerkennung der Unabhängigkeit "
        "durch die Republik China am 5. Januar 1946 mündeten. "
        "Am 16. Oktober 1949 erkannte auch die Volksrepublik China die Mongolei an."
    )
    sentences = chunking.split_sentences(text)
    assert len(sentences) == 2
    assert sentences[0].endswith("am 5. Januar 1946 mündeten.")
    assert sentences[1].startswith("Am 16. Oktober 1949")
    assert all(not s.endswith(" 5.") for s in sentences)


@pytest.mark.parametrize(
    "text",
    [
        "Am 1. Mai 1990 war es soweit.",
        "Der 3. Oktober ist ein Feiertag.",
        "Das Treffen war am 21. Juni.",
        "On 4. July 1776 the declaration was signed.",
    ],
)
def test_split_sentences_keeps_dates_together(text):
    assert chunking.split_sentences(text) == [text]


def test_split_sentences_keeps_non_month_dates_together():
    """1-digit day followed by more text: not a sentence boundary."""
    text = "Der Vertrag vom 5. und 6. August wurde unterschrieben."
    assert chunking.split_sentences(text) == [text]


@pytest.mark.parametrize(
    "text",
    [
        "Das waren 3.5 Millionen.",
        "Der Wert liegt bei 12.75 Prozent der Bevölkerung.",
        "Es waren 3. 5 Millionen im Umlauf.",
    ],
)
def test_split_sentences_never_splits_decimals(text):
    assert chunking.split_sentences(text) == [text]


@pytest.mark.parametrize(
    "text",
    [
        "Das ist z. B. so.",
        "Wir gehen, d. h. wir fahren.",
        "Einige, u. a. auch er, kamen.",
        "Siehe vgl. Abs. 3 und Art. 5.",
        "Ca. 5 km sind es bis St. Gallen.",
        "Prof. Dr. Meier hielt den Vortrag.",
        "Die Auflage betrug 2 Mio. Stück bzw. 3 Mrd. Euro.",
        "Das 19. Jh. war bewegend, usw. und so fort.",
        "Die Nr. 5 ist die letzte, etc. und Schluss.",
    ],
)
def test_split_sentences_keeps_abbreviation_forms(text):
    assert chunking.split_sentences(text) == [text]


def test_split_sentences_keeps_abbreviation_then_normal_sentence_end():
    text = "Das ist z. B. so. Und weiter geht es."
    assert chunking.split_sentences(text) == ["Das ist z. B. so.", "Und weiter geht es."]


def test_split_sentences_keeps_year_sentence_glued():
    """A dot after a year is a date, not a sentence end ("im Jahr 1990.")."""
    assert chunking.split_sentences("Das war im Jahr 1990. Danach kam der Umbruch.") == [
        "Das war im Jahr 1990. Danach kam der Umbruch."
    ]


@pytest.mark.parametrize(
    "text",
    [
        "Zu Beginn des 20. Jahrhunderts kam es zur Krise.",
        "Im 18. Jahrhundert änderte sich vieles.",
        "Am 16. November wurde der Vertrag verlängert.",
        "Das Kapitel 3. endet hier nicht.",
    ],
)
def test_split_sentences_keeps_ordinal_phrases_together(text):
    assert chunking.split_sentences(text) == [text]


def test_split_sentences_still_splits_normal_boundaries():
    text = "Am 5. Januar 1946 mündeten sie. Am 16. Oktober 1949 war es soweit. Ende!"
    assert chunking.split_sentences(text) == [
        "Am 5. Januar 1946 mündeten sie.",
        "Am 16. Oktober 1949 war es soweit.",
        "Ende!",
    ]


# --------------------------------------------------------------------------- #
# chunk_paragraph
# --------------------------------------------------------------------------- #
def test_short_text_is_single_chunk():
    text = "Ein kurzer Absatz."
    assert chunking.chunk_paragraph(text, MAX) == [text]


def test_every_chunk_within_limit():
    text = _sentences(30)
    chunks = chunking.chunk_paragraph(text, MAX)
    assert len(chunks) > 1
    assert all(len(c) <= MAX for c in chunks)


def test_chunks_never_split_sentences():
    text = _sentences(30)
    chunks = chunking.chunk_paragraph(text, MAX)
    for chunk in chunks:
        # every chunk starts with the shared sentence prefix and ends with a
        # sentence terminator -> no sentence was cut in the middle
        assert chunk.startswith("Dies ist ein vollständiger Satz")
        assert chunk[-1] in ".!?"


def test_chunks_reassemble_to_original():
    text = _sentences(30)
    chunks = chunking.chunk_paragraph(text, MAX)
    assert " ".join(chunks) == text


def test_chunks_are_greedily_filled():
    text = _sentences(30)
    chunks = chunking.chunk_paragraph(text, MAX)
    # all chunks except the last must be "full": adding the next sentence
    # would exceed the limit -> last sentence of a full chunk leaves < 1
    # sentence of room behind
    for chunk in chunks[:-1]:
        assert len(chunk) > MAX - len(SENTENCE) - 10


def test_oversized_sentence_stays_intact():
    huge = "Riesensatz " + ("sehr lang " * 90) + "Ende."
    assert len(huge) > MAX
    chunks = chunking.chunk_paragraph(f"{SENTENCE}1. {huge} {SENTENCE}2.", MAX)
    assert huge in chunks
    # the oversized sentence is not split anywhere
    assert all(huge not in c or c == huge for c in chunks)


def test_single_oversized_sentence_alone():
    huge = "Riesensatz " + ("sehr lang " * 90) + "Ende."
    assert chunking.chunk_paragraph(huge, MAX) == [huge]


def test_chunk_paragraph_empty():
    assert chunking.chunk_paragraph("   ", MAX) == []


def test_whitespace_normalised_in_chunks():
    chunks = chunking.chunk_paragraph("Ein   Satz.\n\nZweiter   Satz.", MAX)
    assert chunks == ["Ein Satz. Zweiter Satz."]


def test_small_limit_forces_splits():
    text = "Eins. Zwei. Drei. Vier."
    chunks = chunking.chunk_paragraph(text, 11)
    assert chunks == ["Eins. Zwei.", "Drei. Vier."]


# --------------------------------------------------------------------------- #
# chunk_paragraphs / chunk_section_text
# --------------------------------------------------------------------------- #
def test_chunk_paragraphs_bundles_between_paragraphs():
    paragraphs = ["Erster Absatz mit einem Satz.", "Zweiter Absatz mit einem Satz."]
    chunks = chunking.chunk_paragraphs(paragraphs, MAX)
    assert len(chunks) == 1
    assert "Erster Absatz" in chunks[0] and "Zweiter Absatz" in chunks[0]


def test_chunk_paragraphs_respects_limit():
    paragraphs = [_sentences(3) for _ in range(10)]
    chunks = chunking.chunk_paragraphs(paragraphs, MAX)
    assert all(len(c) <= MAX for c in chunks)
    assert " ".join(chunks) == " ".join(paragraphs)


def test_chunk_paragraphs_empty():
    assert chunking.chunk_paragraphs([], MAX) == []
    assert chunking.chunk_paragraphs(["", "  "], MAX) == []


def test_chunk_section_text_normalises():
    text = "Kaffee z. B. 1999[1] (ca. 5 km²)."
    chunks = chunking.chunk_section_text(text, MAX, "de")
    assert chunks == ["Kaffee zum Beispiel neunzehnhundertneunundneunzig (circa fünf Quadratkilometer)."]


def test_chunk_section_text_multiple_paragraphs():
    text = "Absatz eins ist hier.\n\nAbsatz zwei ist hier."
    chunks = chunking.chunk_section_text(text, MAX, "de")
    assert len(chunks) == 1
    assert "Absatz eins" in chunks[0] and "Absatz zwei" in chunks[0]


def test_chunk_section_text_never_exceeds_limit_with_dates():
    """Long section full of dates: chunks stay <= CHUNK_CHARS, dates intact."""
    sentence = (
        "Die Verhandlungen zwischen den Regierungen mündeten am 5. Januar 1946 "
        "in der Anerkennung der Unabhängigkeit, am 16. Oktober 1949 folgte die "
        "Volksrepublik China mit einer eigenen Erklärung, und am 1. Mai 1950 "
        "wurde der Vertrag in Moskau unterzeichnet und ratifiziert."
    )
    text = " ".join([sentence] * 20)
    chunks = chunking.chunk_section_text(text, MAX, "de")
    assert len(chunks) > 1
    assert all(len(c) <= MAX for c in chunks)
    # no chunk may end in the middle of a date ("... am 5.")
    assert all(not c.rstrip().endswith(("5.", "16.", "1.")) for c in chunks)
    # every date phrase survived as one unit, nothing was lost
    joined = " ".join(chunks)
    assert joined.count("Januar") == 20 and joined.count("Oktober") == 20
    assert joined.count("Mai") == 20


# --------------------------------------------------------------------------- #
# plan_segments (worker level, incl. hashing and section indices)
# --------------------------------------------------------------------------- #
def test_plan_segments_indices_and_hashes():
    sections = [
        worker.wiki.Section(idx=0, level=0, heading="Einleitung", text="Erster Text."),
        worker.wiki.Section(idx=1, level=2, heading="Geschichte", text="Zweiter Text.\n\nDritter Text."),
    ]
    plan = worker.plan_segments(sections, "de", max_chars=MAX)
    assert [p.idx for p in plan] == [0, 1]  # both sections fit into one chunk
    assert [p.section_idx for p in plan] == [0, 1]
    assert plan[0].heading == "Einleitung"
    assert plan[0].text_hash == worker.text_hash("Einleitung", "Erster Text.")
    assert len(plan[0].text_hash) == 64


def test_plan_segments_global_idx_across_sections():
    long_text = _sentences(30)
    sections = [
        worker.wiki.Section(idx=0, level=0, heading="Einleitung", text=long_text),
        worker.wiki.Section(idx=1, level=2, heading="Geschichte", text=long_text),
    ]
    plan = worker.plan_segments(sections, "de", max_chars=MAX)
    assert [p.idx for p in plan] == list(range(len(plan)))
    assert plan[0].section_idx == 0
    assert plan[-1].section_idx == 1
    assert all(len(p.text) <= MAX for p in plan)
    # identical heading+text in different sections still yields valid hashes
    hashes = [p.text_hash for p in plan]
    assert len(set(hashes)) == len(hashes)


@pytest.mark.parametrize("bad", ["", "   "])
def test_plan_segments_skips_empty_section(bad):
    plan = worker.plan_segments([worker.wiki.Section(0, 0, "Einleitung", bad)], "de")
    assert plan == []
