"""Tests for text normalisation (TTS input)."""

from __future__ import annotations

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
    # "und/oder" and fractions must survive.
    assert normalize("Kaffee und/oder Tee, 1/3 Wasser") == "Kaffee und/oder Tee, 1/3 Wasser"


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
        ("ca. 5 Tassen", "circa 5 Tassen"),
        ("usw. und so fort", "und so weiter und so fort"),
        ("vgl. Kapitel", "vergleiche Kapitel"),
        ("er wurde 1900 geb.", "er wurde neunzehnhundert geboren"),
        ("er starb 1950 gest.", "er starb neunzehnhundertfünfzig gestorben"),
        ("im 18. Jh. üblich", "im 18. Jahrhundert üblich"),
        ("5 Mio. Menschen", "5 Millionen Menschen"),
        ("2 Mrd. Euro", "2 Milliarden Euro"),
        ("Nr. 5", "Nummer 5"),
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
        ("Fläche 120 km²", "Fläche 120 Quadratkilometer"),
        ("Strecke 10 km", "Strecke 10 Kilometer"),
        ("Sack 60 kg", "Sack 60 Kilogramm"),
        ("Wasser 90 °C", "Wasser 90 Grad Celsius"),
        ("Wasser 90°C", "Wasser 90 Grad Celsius"),
        ("Anteil 50 %", "Anteil 50 Prozent"),
        ("Anteil 50%", "Anteil 50 Prozent"),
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


def test_years_out_of_range_untouched():
    assert normalize("1000 Einwohner", "de") == "1000 Einwohner"
    assert normalize("2100 Einwohner", "de") == "2100 Einwohner"
    assert normalize("123456", "de") == "123456"


def test_decade_forms_untouched():
    # "1990er Jahre" must not become "neunzehnhundertneunziger Jahre"
    assert normalize("die 1990er Jahre", "de") == "die 1990er Jahre"
    assert normalize("die 1990ern", "de") == "die 1990ern"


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
        "zum Beispiel als Espresso (circa 30 ml) oder Filterkaffee (circa 200 ml)."
    )
