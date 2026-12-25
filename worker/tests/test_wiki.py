"""Tests for Wikipedia target parsing and HTML section extraction.

Uses the stored Kaffee fixture (worker/tests/fixtures/kaffee.html), so no
network access is needed.  Live API calls are covered in test_integration.py.
"""

from __future__ import annotations

import re

import pytest

from wiki_audio import clean, wiki


# --------------------------------------------------------------------------- #
# parse_target
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("target", "lang", "expected"),
    [
        ("https://de.wikipedia.org/wiki/Kaffee", None, ("de", "Kaffee")),
        ("http://de.wikipedia.org/wiki/Kaffee", None, ("de", "Kaffee")),
        ("https://en.wikipedia.org/wiki/Coffee", None, ("en", "Coffee")),
        ("https://de.wikipedia.org/wiki/Kaffee_(Getr%C3%A4nk)", None, ("de", "Kaffee (Getränk)")),
        ("https://de.wikipedia.org/wiki/Kaffee_(Getränk)", None, ("de", "Kaffee (Getränk)")),
        ("https://de.wikipedia.org/wiki/Baden-W%C3%BCrttemberg", None, ("de", "Baden-Württemberg")),
        ("https://de.wikipedia.org/w/index.php?title=Kaffee", None, ("de", "Kaffee")),
        ("https://de.wikipedia.org/w/index.php?title=Kaffee&action=raw", None, ("de", "Kaffee")),
        ("de:Kaffee", None, ("de", "Kaffee")),
        ("en:Coffee", None, ("en", "Coffee")),
        ("de:Kaffee", "de", ("de", "Kaffee")),
        ("Kaffee", None, ("de", "Kaffee")),
        ("Kaffee", "fr", ("fr", "Kaffee")),
        ("  Kaffee  ", None, ("de", "Kaffee")),
    ],
)
def test_parse_target(target, lang, expected):
    assert wiki.parse_target(target, lang) == expected


def test_parse_target_empty_raises():
    with pytest.raises(wiki.WikiError):
        wiki.parse_target("")


# --------------------------------------------------------------------------- #
# extract_sections with the stored Kaffee HTML
# --------------------------------------------------------------------------- #
@pytest.fixture(scope="module")
def sections(kaffee_html):
    return wiki.extract_sections(kaffee_html, max_chars=0)


def test_sections_found(sections):
    assert len(sections) > 10
    assert sum(len(s.text) for s in sections) > 20000


def test_first_section_is_intro(sections):
    first = sections[0]
    assert first.idx == 0
    assert first.heading == "Einleitung"
    assert first.level == 0
    assert "Kaffee" in first.text


def test_idx_is_sequential(sections):
    assert [s.idx for s in sections] == list(range(len(sections)))


def test_levels_are_0_2_or_3(sections):
    assert {s.level for s in sections} <= {0, 2, 3}
    assert {s.level for s in sections} == {0, 2, 3}


def test_expected_headings_present(sections):
    headings = [s.heading for s in sections]
    assert "Geschichte" in headings
    assert "Anbau" in headings
    assert "Handel" in headings


def test_short_sections_dropped(sections):
    assert all(len(s.text) >= 80 for s in sections)


def test_appendix_sections_skipped(sections):
    headings = {s.heading.lower() for s in sections}
    for appendix in ("einzelnachweise", "literatur", "weblinks", "siehe auch",
                     "belege", "anmerkungen", "quellen"):
        assert appendix not in headings


def test_appendix_content_not_included(sections):
    text = "\n".join(s.text for s in sections)
    # "Einzelnachweise" list items look like "↑ a b ..." and are dropped.
    assert "Hochspringen" not in text
    assert "^ a b" not in text


def test_toc_removed(sections):
    headings = [s.heading.lower() for s in sections]
    assert "inhaltsverzeichnis" not in headings
    # The TOC is a compact list of all section numbers; make sure the "1.1"
    # style entries are gone from the beginning of the text.
    first_text = sections[0].text
    assert "Ursprungslegenden" not in first_text


def test_tables_and_infoboxes_removed(sections):
    text = "\n".join(s.text for s in sections)
    assert "Nährwert" not in text  # infobox/Kaffee table label


def test_no_wiki_edit_or_ref_artifacts(sections):
    text = "\n".join(s.text for s in sections)
    assert "[Bearbeiten]" not in text
    assert re.search(r"\[\d+\]", text) is None      # no footnote numbers
    assert re.search(r"\[Anm\.?\s*\d+\]", text) is None
    assert "↑" not in text


def test_no_ipa_leftovers(sections):
    # IPA survives in the raw section text, the TTS normaliser removes it.
    raw = "\n".join(s.text for s in sections)
    assert "ˈ" in raw  # sanity: the fixture really contains IPA
    normalised = clean.normalize(raw, "de")
    assert "ˈ" not in normalised
    assert "ː" not in normalised


def test_section_text_paragraphs_joined_with_blank_line(sections):
    multi = [s for s in sections if "\n\n" in s.text]
    assert multi, "expected at least one multi-paragraph section"
    for section in multi[:5]:
        for paragraph in section.text.split("\n\n"):
            assert paragraph.strip() == paragraph
            assert paragraph


def test_punctuation_has_no_extra_spaces(sections):
    text = "\n".join(s.text for s in sections)
    assert " ," not in text
    assert " ." not in text
    assert "  " not in text
    assert "( " not in text
    assert " )" not in text


def test_too_long_raises(kaffee_html):
    with pytest.raises(wiki.TooLongError):
        wiki.extract_sections(kaffee_html, max_chars=1000)


def test_length_limit_just_above_total_passes(kaffee_html):
    total = sum(len(s.text) for s in wiki.extract_sections(kaffee_html, max_chars=0))
    result = wiki.extract_sections(kaffee_html, max_chars=total + 1)
    assert sum(len(s.text) for s in result) == total


# --------------------------------------------------------------------------- #
# extract_sections with a tiny synthetic HTML document
# --------------------------------------------------------------------------- #
MINI_HTML = """
<html><body><div class="mw-parser-output">
  <table class="infobox"><tr><td>Infoboxtabelle</td></tr></table>
  <p>Einleitungstext über ein Thema, das hier ausreichend lang beschrieben wird, damit
     der Abschnitt nicht schon an der Mindestlänge scheitert.<sup class="reference">[1]</sup></p>
  <div class="toc"><ul><li>Inhaltsverzeichnis-Eintrag</li></ul></div>
  <h2><span class="mw-headline">Geschichte</span></h2>
  <p>Der erste Absatz der Geschichte ist lang genug für die Aufnahme in den Text.</p>
  <table><tr><td>Tabellentext der Geschichte</td></tr></table>
  <p>Der zweite Absatz der Geschichte ist ebenfalls lang genug für den Text hier
     und enthält hoffentlich mehr als achtzig Zeichen.</p>
  <h3><span class="mw-headline">Unterabschnitt</span></h3>
  <p>Ein Unterabschnitt mit ausreichend viel Text, damit er nicht wegen zu geringer
     Länge verworfen wird.</p>
  <h2><span class="mw-headline">Literatur</span></h2>
  <p>Ein Literaturagestell mit hinreichend vielen Zeichen, das aber übersprungen wird.</p>
  <h2><span class="mw-headline">Siehe auch</span></h2>
  <p>Ein Siehe-auch-Absatz mit hinreichend vielen Zeichen, der ebenfalls entfällt.</p>
  <h2><span class="mw-headline">Zu kurz</span></h2>
  <p>Kurz.</p>
</div></body></html>
"""


def test_mini_document_structure():
    result = wiki.extract_sections(MINI_HTML, max_chars=0)
    assert [s.heading for s in result] == ["Einleitung", "Geschichte", "Unterabschnitt"]
    assert [s.level for s in result] == [0, 2, 3]
    assert [s.idx for s in result] == [0, 1, 2]
    assert "Infoboxtabelle" not in result[0].text
    assert "Inhaltsverzeichnis-Eintrag" not in result[0].text
    assert "[1]" not in result[0].text
    assert "Tabellentext" not in result[1].text
    assert "Literaturagestell" not in "\n".join(s.text for s in result)
    assert "Siehe-auch-Absatz" not in "\n".join(s.text for s in result)


def test_mini_document_paragraphs():
    result = wiki.extract_sections(MINI_HTML, max_chars=0)
    assert result[1].text.count("\n\n") == 1  # two paragraphs
    assert result[1].text.startswith("Der erste Absatz")


def test_list_items_are_extracted():
    html = (
        '<div class="mw-parser-output"><p>Einleitung mit ausreichend viel Text, damit '
        "der Abschnitt nicht wegen zu geringer Länge verworfen wird.</p>"
        "<h2>Sorten</h2><ul>"
        "<li>Arabica, die wichtigste Sorte.</li>"
        "<li>Robusta, die zweitwichtigste Sorte, mit mehr Koffein und härterem Geschmack.</li>"
        "</ul></div>"
    )
    result = wiki.extract_sections(html, max_chars=0)
    assert len(result) == 2
    assert "Arabica, die wichtigste Sorte." in result[1].text
    assert "Robusta, die zweitwichtigste Sorte" in result[1].text
