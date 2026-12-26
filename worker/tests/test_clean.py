"""Tests for text normalisation (TTS input)."""

from __future__ import annotations

import re

import pytest

from wiki_audio.clean import normalize, number_to_german, strip_wiki_refs


# --------------------------------------------------------------------------- #
# whitespace / character clean-up
# --------------------------------------------------------------------------- #
def test_nbsp_and_whitespace_collapse():
    assert normalize("Kaffee\xa0ist\teinen   Versuch wert") == "Kaffee ist einen Versuch wert"


def test_soft_hyphen_removed():
    assert normalize("Kaf\xadfee") == "Kaffee"


def test_leading_trailing_whitespace_stripped():
    assert normalize("  Kaffee  \n") == "Kaffee"


def test_empty_input():
    assert normalize("") == ""


# --------------------------------------------------------------------------- #
# footnote markers
# --------------------------------------------------------------------------- #
def test_numeric_refs_removed():
    assert normalize("Kaffee[1] ist ein Getränk[12].") == "Kaffee ist ein Getränk."


def test_named_refs_removed():
    assert normalize("Kaffee[Anm. 1] ist beliebt[Anm.2].") == "Kaffee ist beliebt."
    assert normalize("Kaffee[siehe] ist beliebt.") == "Kaffee ist beliebt."


def test_strip_wiki_refs_direct():
    assert strip_wiki_refs("Wort[3] und [Anm. 12] Ende") == "Wort und  Ende"


# --------------------------------------------------------------------------- #
# IPA
# --------------------------------------------------------------------------- #
def test_ipa_in_parentheses_removed():
    assert normalize("Kaffee ([ˈkafeː]) ist ein Getränk.") == "Kaffee ist ein Getränk."


def test_ipa_with_slashes_removed():
    assert normalize("Kaffee (Aussprache: /ˈkafeː/) ist ein Getränk.") == "Kaffee ist ein Getränk."


def test_standalone_ipa_slash_removed():
    assert normalize("Kaffee /ˈkafeː/ ist ein Getränk.") == "Kaffee ist ein Getränk."


def test_plain_slashes_are_kept():
    # "und/oder" has no digits and must survive; fractions become words.
    assert normalize("Kaffee und/oder Tee") == "Kaffee und/oder Tee"
    assert normalize("Kaffee und/oder Tee, 1/3 Wasser") == "Kaffee und/oder Tee, ein Drittel Wasser"


# --------------------------------------------------------------------------- #
# abbreviations (German)
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("z. B. Kaffee", "zum Beispiel Kaffee"),
        ("z.B. Kaffee", "zum Beispiel Kaffee"),
        ("d. h. Tee", "das heißt Tee"),
        ("bzw. Kaffee", "beziehungsweise Kaffee"),
        ("ca. 5 Tassen", "circa fünf Tassen"),
        ("usw. und so fort", "und so weiter und so fort"),
        ("vgl. Kapitel", "vergleiche Kapitel"),
        ("er wurde 1900 geb.", "er wurde neunzehnhundert geboren"),
        ("er starb 1950 gest.", "er starb neunzehnhundertfünfzig gestorben"),
        ("im 18. Jh. üblich", "im achtzehnten Jahrhundert üblich"),
        ("5 Mio. Menschen", "fünf Millionen Menschen"),
        ("2 Mrd. Euro", "zwei Milliarden Euro"),
        ("Nr. 5", "Nummer fünf"),
        ("Dr. Meier", "Doktor Meier"),
        ("ggü. dem Vorjahr", "gegenüber dem Vorjahr"),
        ("insb. Arabica", "insbesondere Arabica"),
        ("u. a. Arabica", "unter anderem Arabica"),
        ("u.a. Arabica", "unter anderem Arabica"),
    ],
)
def test_german_abbreviations(source: str, expected: str):
    assert normalize(source, "de") == expected


def test_abbreviations_not_expanded_for_other_languages():
    assert normalize("z. B. coffee, ca. 5 cups", "en") == "z. B. coffee, ca. 5 cups"


def test_abbreviation_needs_word_boundary():
    # "und h." must not become "und das heißt"
    assert normalize("und h. Meier", "de") == "und h. Meier"


# --------------------------------------------------------------------------- #
# units
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("Fläche 120 km²", "Fläche einhundertzwanzig Quadratkilometer"),
        ("Strecke 10 km", "Strecke zehn Kilometer"),
        ("Sack 60 kg", "Sack sechzig Kilogramm"),
        ("Wasser 90 °C", "Wasser neunzig Grad Celsius"),
        ("Wasser 90°C", "Wasser neunzig Grad Celsius"),
        ("Anteil 50 %", "Anteil fünfzig Prozent"),
        ("Anteil 50%", "Anteil fünfzig Prozent"),
    ],
)
def test_units(source: str, expected: str):
    assert normalize(source, "de") == expected


def test_km_not_replaced_inside_other_words():
    assert normalize("Kambodscha", "de") == "Kambodscha"


# --------------------------------------------------------------------------- #
# years
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("number", "spoken"),
    [
        (1100, "elfhundert"),
        (1120, "elfhundertzwanzig"),
        (1800, "achtzehnhundert"),
        (1984, "neunzehnhundertvierundachtzig"),
        (1999, "neunzehnhundertneunundneunzig"),
        (2000, "zweitausend"),
        (2005, "zweitausendfünf"),
        (2024, "zweitausendvierundzwanzig"),
        (2099, "zweitausendneunundneunzig"),
    ],
)
def test_number_to_german(number: int, spoken: str):
    assert number_to_german(number) == spoken


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("im Jahr 1999", "im Jahr neunzehnhundertneunundneunzig"),
        ("seit 2005", "seit zweitausendfünf"),
        ("1984 erschien", "neunzehnhundertvierundachtzig erschien"),
        ("um 1200", "um zwölfhundert"),
    ],
)
def test_years_spelled_out_in_german(source: str, expected: str):
    assert normalize(source, "de") == expected


def test_year_not_spelled_out_for_other_languages():
    assert normalize("in 1999", "en") == "in 1999"


def test_year_style_range_boundaries():
    # 1100..2099 use year style, everything outside uses cardinal words.
    assert normalize("1000 Einwohner", "de") == "tausend Einwohner"
    assert normalize("2100 Einwohner", "de") == "zweitausendeinhundert Einwohner"
    assert normalize("1099 Einwohner", "de") == "tausendneunundneunzig Einwohner"
    assert normalize("123456", "de") == (
        "einhundertdreiundzwanzigtausendvierhundertsechsundfünfzig"
    )


def test_decade_forms_spelled_out():
    # "1990er Jahre" must be read aloud, not left as digits.
    assert normalize("die 1990er Jahre", "de") == "die neunzehnhundertneunziger Jahre"
    assert normalize("die 1990ern", "de") == "die neunzehnhundertneunzigern"


# --------------------------------------------------------------------------- #
# dashes & punctuation
# --------------------------------------------------------------------------- #
def test_gedankenstrich_becomes_comma():
    assert normalize("Kaffee – oder Tee", "de") == "Kaffee, oder Tee"
    assert normalize("Kaffee — oder Tee", "de") == "Kaffee, oder Tee"


def test_hyphenated_compounds_survive():
    assert normalize("Baden-Württemberg", "de") == "Baden-Württemberg"
    assert normalize("E-Mail-Adresse", "de") == "E-Mail-Adresse"


def test_spaced_hyphen_becomes_comma():
    assert normalize("Kaffee - oder Tee", "de") == "Kaffee, oder Tee"


def test_no_double_spaces_after_replacement():
    result = normalize("Kaffee[1]  ([ˈkafeː])   ist  gut.", "de")
    assert "  " not in result
    assert result == "Kaffee ist gut."


def test_realistic_sentence():
    src = (
        "Kaffee (Aussprache: [ˈkafeː]) ist ein Getränk,[1] das aus gerösteten "
        "Bohnen hergestellt wird[Anm. 1] – z. B. als Espresso (ca. 30 ml) "
        "oder Filterkaffee (ca. 200 ml)."
    )
    assert normalize(src, "de") == (
        "Kaffee ist ein Getränk, das aus gerösteten Bohnen hergestellt wird, "
        "zum Beispiel als Espresso (circa dreißig ml) oder Filterkaffee (circa zweihundert ml)."
    )


# --------------------------------------------------------------------------- #
# all numbers spelled out (qwen3-tts garbles digit strings)
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("number", "spoken"),
    [
        (0, "null"),
        (1, "eins"),
        (2, "zwei"),
        (11, "elf"),
        (21, "einundzwanzig"),
        (72, "zweiundsiebzig"),
        (100, "einhundert"),
        (101, "einhunderteins"),
        (233, "zweihundertdreiunddreißig"),
        (1000, "tausend"),
        (1001, "tausendeins"),
        (2100, "zweitausendeinhundert"),
        (2790, "zweitausendsiebenhundertneunzig"),
        (3485, "dreitausendvierhundertfünfundachtzig"),
        (4507, "viertausendfünfhundertsieben"),
        (10000, "zehntausend"),
        (79649, "neunundsiebzigtausendsechshundertneunundvierzig"),
        (1466431, "eine Million vierhundertsechsundsechzigtausendvierhunderteinunddreißig"),
        (2000000, "zwei Millionen"),
        (1000000000, "eine Milliarde"),
        (1000000000000, "eine Billion"),
    ],
)
def test_number_to_german_cardinals(number: int, spoken: str):
    assert number_to_german(number) == spoken


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("4507", "viertausendfünfhundertsieben"),
        ("3485", "dreitausendvierhundertfünfundachtzig"),
        ("79.649", "neunundsiebzigtausendsechshundertneunundvierzig"),
        ("1.466.431", "eine Million vierhundertsechsundsechzigtausendvierhunderteinunddreißig"),
        ("10.000", "zehntausend"),
        ("1.466.431 Menschen", "eine Million vierhundertsechsundsechzigtausendvierhunderteinunddreißig Menschen"),
        ("72,7", "zweiundsiebzig Komma sieben"),
        ("3,5", "drei Komma fünf"),
        ("2,8 Prozent", "zwei Komma acht Prozent"),
        ("2,5 Millionen", "zwei Komma fünf Millionen"),
        ("2,5 Millionen Menschen", "zwei Komma fünf Millionen Menschen"),
        ("Es sind 7,5.", "Es sind sieben Komma fünf."),
        ("(72,7)", "(zweiundsiebzig Komma sieben)"),
        ("7,5.", "sieben Komma fünf."),
        ("Anteil 72,7%", "Anteil zweiundsiebzig Komma sieben Prozent"),
        ("Es waren 4507, dann 79.649.", "Es waren viertausendfünfhundertsieben, dann neunundsiebzigtausendsechshundertneunundvierzig."),
        ("Die Zahl 72,7, und 3,5.", "Die Zahl zweiundsiebzig Komma sieben, und drei Komma fünf."),
    ],
)
def test_normalize_spells_out_all_numbers(source: str, expected: str):
    assert normalize(source, "de") == expected


def test_numbers_not_spelled_out_for_other_languages():
    assert normalize("4507 people, 72,7 percent", "en") == "4507 people, 72,7 percent"


def test_no_digits_left_after_normalize():
    src = (
        "Die Mongolei hat 3.485.000 Einwohner, davon 1.466.431 in der Hauptstadt. "
        "Die Fläche beträgt 1.564.116 km², 79.649 Menschen leben dort, "
        "das sind 72,7 Prozent, 2,8 Prozent mehr als 4507 Jahre zuvor."
    )
    out = normalize(src, "de")
    assert not re.search(r"\d", out), out


def test_number_spelling_is_idempotent():
    src = (
        "4507 und 1.466.431, 79.649, 72,7 Prozent, 3,5, am 26. Mai 2021, "
        "im 18. Jahrhundert, 2,5 Millionen, 1990er Jahre."
    )
    once = normalize(src, "de")
    assert normalize(once, "de") == once
    assert normalize(normalize(once, "de"), "de") == once


def test_fixture_text_has_no_digits(kaffee_html: str):
    from wiki_audio import wiki

    sections = wiki.extract_sections(kaffee_html, max_chars=0)
    text = " ".join(normalize(s.text, "de") for s in sections)
    assert len(text) > 1000
    assert not re.search(r"\d", text), re.findall(r".{0,30}\d+.{0,30}", text)[:5]
    assert normalize(text, "de") == text
