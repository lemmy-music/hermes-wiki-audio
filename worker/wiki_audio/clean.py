"""Text normalisation: turn Wikipedia prose into text that a TTS engine reads well.

All rules are deterministic and regex based (no external deps) so they can be
unit-tested.  German-specific rules (abbreviations, units, spelled-out years)
only apply when the article language is German.
"""

from __future__ import annotations

import re

__all__ = ["normalize", "number_to_german", "strip_wiki_refs", "looks_german"]


# --------------------------------------------------------------------------- #
# German number words
# --------------------------------------------------------------------------- #
_ONES = {
    0: "null", 1: "eins", 2: "zwei", 3: "drei", 4: "vier", 5: "fünf", 6: "sechs",
    7: "sieben", 8: "acht", 9: "neun", 10: "zehn", 11: "elf", 12: "zwölf",
    13: "dreizehn", 14: "vierzehn", 15: "fünfzehn", 16: "sechzehn",
    17: "siebzehn", 18: "achtzehn", 19: "neunzehn",
}
_TENS = {
    2: "zwanzig", 3: "dreißig", 4: "vierzig", 5: "fünfzig", 6: "sechzig",
    7: "siebzig", 8: "achtzig", 9: "neunzig",
}


def _two_digit(n: int) -> str:
    """German words for 0..99 (``einundzwanzig``, not ``einsundzwanzig``)."""
    if n < 20:
        return _ONES[n]
    tens, ones = divmod(n, 10)
    if ones == 0:
        return _TENS[tens]
    unit = "ein" if ones == 1 else _ONES[ones]
    return f"{unit}und{_TENS[tens]}"


def number_to_german(n: int) -> str:
    """Spell out a year (or any number 1100..2099) the way Germans read it.

    1999 -> neunzehnhundertneunundneunzig, 2005 -> zweitausendfünf,
    1984 -> neunzehnhundertvierundachtzig.
    """
    if 1100 <= n <= 1999:
        hundreds, rest = divmod(n, 100)
        word = _ONES[hundreds] + "hundert"
        return word + (_two_digit(rest) if rest else "")
    if 2000 <= n <= 2099:
        rest = n - 2000
        return "zweitausend" + (_two_digit(rest) if rest else "")
    return str(n)


# --------------------------------------------------------------------------- #
# Regex building blocks
# --------------------------------------------------------------------------- #
# Characters typical for IPA transcriptions.
_IPA_CHARS = set("ˈˌːɡʃʒʦʧʀɐəɛɔɪʊœøɲʎβθχʁɹʔ")

_REF_RES = [
    re.compile(r"\[\d+\]"),                                  # [1]
    re.compile(r"\[(?:Anm|Anmerkung|Einzelnachweis)\.?\s*\d*\]", re.I),  # [Anm. 1]
    re.compile(r"\[(?:siehe|vgl\.?|Anm\.?)\]", re.I),        # [siehe]
    re.compile(r"\[Bearbeiten\]", re.I),
    re.compile(r"\[[^\[\]]*?[ˈˌː][^\[\]]*?\]"),              # [/IPA/] bracket form
]

# "(Aussprache: [ˈkafeː])" / "([ˈkafeː])"
_IPA_PAREN_BRACKET = re.compile(r"\([^()]*\[[^()]*\][^()]*\)")
# "(/ˈkafeː/)" / "(siehe /ˈkafeː/)"
_IPA_PAREN_SLASH = re.compile(r"\([^()]*/[^()]*/[^()]*\)")
# standalone /ˈkafeː/ – only removed when it really contains IPA symbols
_IPA_SLASH = re.compile(r"/[^/\s][^/]{0,80}/")

# Abbreviations (German). Longest / dotted forms first.
_ABBREV_DE: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bu\.\s?s\.\s?w\.(?:\s?u\.\s?ä\.)?"), "und so weiter"),
    (re.compile(r"\bz\.\s?B\.|\bz\.B\."), "zum Beispiel"),
    (re.compile(r"\bd\.\s?h\.|\bd\.h\."), "das heißt"),
    (re.compile(r"\bu\.\s?a\.|\bu\.a\."), "unter anderem"),
    (re.compile(r"\bbzw\.(?!\w)"), "beziehungsweise"),
    (re.compile(r"\bca\.(?!\w)"), "circa"),
    (re.compile(r"\busw\.(?!\w)"), "und so weiter"),
    (re.compile(r"\bvgl\.(?!\w)"), "vergleiche"),
    (re.compile(r"\bgeb\.(?!\w)"), "geboren"),
    (re.compile(r"\bgest\.(?!\w)"), "gestorben"),
    (re.compile(r"\bJh\.(?!\w)"), "Jahrhundert"),
    (re.compile(r"\bMio\.(?!\w)"), "Millionen"),
    (re.compile(r"\bMrd\.(?!\w)"), "Milliarden"),
    (re.compile(r"\bNr\.(?!\w)"), "Nummer"),
    (re.compile(r"\bDr\.(?!\w)"), "Doktor"),
    (re.compile(r"\bggü\.(?!\w)"), "gegenüber"),
    (re.compile(r"\binsb\.(?!\w)"), "insbesondere"),
    (re.compile(r"\bAbb\.(?!\w)"), "Abbildung"),
    (re.compile(r"\bS\.\s?(?=\d)"), "Seite "),
]

# Units (German). "km" is handled after "km²" so the superscript survives.
_UNITS_DE: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"km²"), "Quadratkilometer"),
    (re.compile(r"m²"), "Quadratmeter"),
    (re.compile(r"\bkm\b"), "Kilometer"),
    (re.compile(r"\bkg\b"), "Kilogramm"),
    (re.compile(r"°\s?C\b"), " Grad Celsius"),
    (re.compile(r"%"), " Prozent"),
]

# 1100..2099, but not decimals, not parts of longer numbers, not "1990er".
_YEAR_RE = re.compile(r"(?<![\d.,])(1[1-9]\d{2}|20\d{2})(?!\d)(?!\s?(?:er|ern)\b)")

_WS_RES = [
    (re.compile(r"[\u00a0\u2007\u202f\u2009\u200a]"), " "),   # nbsp & friends
    (re.compile(r"[\u2013\u2014]"), ", "),                    # – / — Gedankenstrich
    (re.compile(r"\s+-\s+"), ", "),                           # spaced hyphen used as dash
    (re.compile(r"[ \t]+"), " "),
]


def looks_german(lang: str | None) -> bool:
    return bool(lang) and str(lang).lower().split("-")[0] == "de"


def strip_wiki_refs(text: str) -> str:
    """Remove footnote markers like ``[1]``, ``[Anm. 1]`` or ``[siehe]``."""
    for rx in _REF_RES:
        text = rx.sub("", text)
    return text


def _strip_ipa(text: str) -> str:
    def keep(match: re.Match[str]) -> str:
        found = match.group(0)
        return "" if any(ch in _IPA_CHARS for ch in found) else found

    text = _IPA_PAREN_BRACKET.sub("", text)
    text = _IPA_PAREN_SLASH.sub(keep, text)
    text = _IPA_SLASH.sub(keep, text)
    return text


def _spell_years(text: str) -> str:
    def repl(match: re.Match[str]) -> str:
        return number_to_german(int(match.group(1)))

    return _YEAR_RE.sub(repl, text)


def normalize(text: str, lang: str = "de") -> str:
    """Normalise ``text`` for TTS output (single-line, no wiki markup)."""
    if not text:
        return ""

    # 1. Character/whitespace clean-up first: nbsp, soft hyphens, dashes.
    for rx, repl in _WS_RES:
        text = rx.sub(repl, text)
    text = text.replace("\u00ad", "")          # soft hyphen
    text = text.replace("\ufeff", "")

    # 2. Footnote markers and IPA clutter.
    text = strip_wiki_refs(text)
    text = _strip_ipa(text)

    # 3. German-specific expansions.
    if looks_german(lang):
        for rx, repl in _ABBREV_DE:
            text = rx.sub(repl, text)
        for rx, repl in _UNITS_DE:
            text = rx.sub(repl, text)
        text = _spell_years(text)

    # 4. Tidy up punctuation artefacts introduced by removals.
    text = re.sub(r"\(\s*\)", "", text)                # empty parens
    text = re.sub(r"\(\s*[^()]*?:\s*\)", "", text)     # "(Aussprache: )" after IPA removal
    text = re.sub(r"\(\s*[,;]\s*", "(", text)
    text = re.sub(r"\s*,\s*,+", ",", text)             # ", ,"
    text = re.sub(r",\s*([.!?;:])", r"\1", text)       # ", ." -> "."
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)       # " ." -> "."
    text = re.sub(r",\s*,", ",", text)
    text = re.sub(r"^\s*,\s*", "", text)               # leading dash remnant

    # 5. Collapse all whitespace to single spaces for TTS.
    text = re.sub(r"\s+", " ", text).strip()
    return text
