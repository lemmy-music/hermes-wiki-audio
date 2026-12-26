"""Text normalisation: turn Wikipedia prose into text that a TTS engine reads well.

All rules are deterministic and regex based (no external deps) so they can be
unit-tested.  German-specific rules (abbreviations, units, spelled-out years)
only apply when the article language is German.
"""

from __future__ import annotations

import re

__all__ = [
    "normalize",
    "number_to_german",
    "number_to_german_ordinal",
    "strip_wiki_refs",
    "looks_german",
]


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


# Scales above one thousand.  (value, singular with article, plural)
_SCALES: tuple[tuple[int, str, str], ...] = (
    (10**15, "Billiarde", "Billiarden"),
    (10**12, "Billion", "Billionen"),
    (10**9, "Milliarde", "Milliarden"),
    (10**6, "Million", "Millionen"),
)
_MAX_SPELLED = 10**18


def _below_thousand(n: int) -> str:
    """German words for 0..999 (``einhunderteins``, ``zweihundertdreiunddreißig``)."""
    if n == 0:
        return "null"
    hundreds, rest = divmod(n, 100)
    word = ""
    if hundreds:
        word = ("ein" if hundreds == 1 else _ONES[hundreds]) + "hundert"
    if rest:
        word += _two_digit(rest)
    return word


def number_to_german(n: int, *, year: bool = True) -> str:
    """Spell out any non-negative integer in German (cardinal).

    Years 1100..2099 use the year style Germans read them in:
    1999 -> neunzehnhundertneunundneunzig, 2005 -> zweitausendfünf,
    1984 -> neunzehnhundertvierundachtzig.  Everything else uses cardinal
    words: 4507 -> viertausendfünfhundertsieben,
    1466431 -> eine Million vierhundertsechsundsechzigtausendvierhunderteinunddreißig.
    With ``year=False`` even 1100..2099 stay cardinal (used for numbers that
    are written with separators, e.g. ``1.500,5``).
    """
    if n < 0:
        return "minus " + number_to_german(-n, year=year)
    if year and 1100 <= n <= 1999:
        hundreds, rest = divmod(n, 100)
        word = _ONES[hundreds] + "hundert"
        return word + (_two_digit(rest) if rest else "")
    if year and 2000 <= n <= 2099:
        rest = n - 2000
        return "zweitausend" + (_two_digit(rest) if rest else "")
    if n < 1000:
        return _below_thousand(n)
    if n >= _MAX_SPELLED:
        return str(n)

    chunks: list[str] = []
    remaining = n
    for scale, singular, plural in _SCALES:
        if remaining >= scale:
            count, remaining = divmod(remaining, scale)
            if count == 1:
                chunks.append("eine " + singular)
            else:
                chunks.append(number_to_german(count, year=False) + " " + plural)
    if remaining:
        # Thousands and the rest are glued into one word:
        # 4507 -> viertausendfünfhundertsieben.
        thousands, rest = divmod(remaining, 1000)
        word = ""
        if thousands:
            word += ("" if thousands == 1 else number_to_german(thousands, year=False)) + "tausend"
        if rest:
            word += _below_thousand(rest)
        chunks.append(word)
    return " ".join(chunks)


# Ordinal words ("im 18. Jahrhundert" -> "im achtzehnten Jahrhundert").
_ORDINAL_ENDINGS = (
    ("eins", "erste"),
    ("drei", "dritte"),
    ("sieben", "siebte"),
    ("acht", "achte"),
)


def number_to_german_ordinal(n: int, dative: bool = False) -> str:
    """Spell out an ordinal number (``18`` -> ``achtzehnte`` / ``achtzehnten``)."""
    card = number_to_german(n)
    word = None
    for ending, repl in _ORDINAL_ENDINGS:
        if card.endswith(ending):
            word = card[: -len(ending)] + repl
            break
    if word is None:
        word = card + ("te" if n < 20 else "ste")
    return word + ("n" if dative else "")


# Words that may precede an ordinal ("am 3.", "des 20.", "die 2.").
_ORDINAL_LEFT_RE = re.compile(
    r"(?:^|[\s(\[–—-])(?:"
    r"am|im|in|vom|zum|zur|beim|seit|nach|vor|um|bis|ab|gegen|über|unter|zwischen|"
    r"an|auf|aus|bei|mit|von|zu|für|durch|deren|dessen|"
    r"der|die|das|den|dem|des|einem|einen|einer|eine|eines|ein|kein\w*"
    r")\s+$",
    re.I,
)
# Subset that triggers the dative "-en" ending ("im 18." -> "achtzehnten").
_DATIVE_LEFT_RE = re.compile(
    r"(?:^|[\s(\[–—-])(?:"
    r"am|im|in|vom|zum|zur|beim|seit|nach|vor|von|mit|bei|zu|aus|an|auf|über|"
    r"unter|zwischen|dem|des|der|den|einem|einen|einer|eines|um|bis|ab|gegen|"
    r"für|durch"
    r")\s+$",
    re.I,
)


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

# Any number: thousands dots ("1.466.431"), decimals ("72,7", rarely "3.5"),
# plain integers.  Never matches inside words ("CO2"), fractions ("1/3") or
# across a preceding separator, so "1.466.431" is one token, not three.
_NUM_RE = re.compile(
    r"(?<![\w.,/])"
    r"(?:"
    r"\d{1,3}(?:\.\d{3})+(?:,\d+)?"      # 1.466.431 / 1.234,5
    r"|\d+\.\d{1,2}(?!\d)"               # 3.5 (English-style decimal, rare)
    r"|\d+(?:,\d+)?"                     # 4507 / 72,7
    r")"
    r"(?!/)(?!\d)"
)
_DECADE_RE = re.compile(r"(ern|er)(?!\w)")

# Number pairs with a slash: "1720/1723" (range), "2021/22" (season),
# "70/30" (ratio), "1/3" (fraction).  Never "und/oder" (no digits).
_SLASH_PAIR_RE = re.compile(
    r"(?<![\w.,/])(\d+(?:,\d+)?)/(\d+(?:,\d+)?)(?![\w/])"
)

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


def _is_thousands(raw: str) -> bool:
    """True if ``raw`` uses dots as thousands separators (``1.466``, ``10.000``)."""
    return bool(re.fullmatch(r"\d{1,3}(?:\.\d{3})+", raw))


def _numbers_word(raw: str) -> str:
    """Spell out one number token, handling decimals and thousands dots."""
    if "," in raw:
        int_part, frac = raw.split(",", 1)
        return (
            number_to_german(int(int_part.replace(".", "")), year=False)
            + " Komma "
            + " ".join(_ONES[int(d)] for d in frac)
        )
    if "." in raw and not _is_thousands(raw):
        int_part, frac = raw.split(".", 1)
        return (
            number_to_german(int(int_part), year=False)
            + " Komma "
            + " ".join(_ONES[int(d)] for d in frac)
        )
    dotted = "." in raw
    return number_to_german(int(raw.replace(".", "")), year=not dotted)


def _fraction_word(denominator: int) -> str:
    """``3`` -> ``Drittel``, ``4`` -> ``Viertel``, ``8`` -> ``Achtel``."""
    if denominator == 2:
        return "halb"
    ordinal = number_to_german_ordinal(denominator)
    stem = ordinal[:-1] if ordinal.endswith("e") else ordinal
    return stem + "el"


def _spell_slash_pairs(text: str) -> str:
    """Spell out number pairs joined by a slash (ranges, ratios, fractions)."""
    def repl(match: re.Match[str]) -> str:
        left, right = match.group(1), match.group(2)
        if "," in left or "," in right:
            return match.group(0)
        a, b = int(left), int(right)
        if 1100 <= a <= 2099 and len(right) == 2:
            # "2021/22" -> "zweitausendeinundzwanzig bis zweitausendzweiundzwanzig"
            b = (a // 100) * 100 + b
            return number_to_german(a) + " bis " + number_to_german(b)
        if 1100 <= a <= 2099 and 1100 <= b <= 2099:
            return number_to_german(a) + " bis " + number_to_german(b)
        if 0 < a < b <= 20:
            # Proper fraction: "1/3" -> "ein Drittel", "3/4" -> "drei Viertel".
            word = "ein " if a == 1 else number_to_german(a) + " "
            return word + _fraction_word(b).capitalize()
        return number_to_german(a, year=False) + " zu " + number_to_german(b, year=False)

    return _SLASH_PAIR_RE.sub(repl, text)


def _spell_numbers(text: str) -> str:
    """Replace every German number token with words (years keep year style)."""
    text = _spell_slash_pairs(text)
    out: list[str] = []
    pos = 0
    for match in _NUM_RE.finditer(text):
        start, end = match.span()
        if start < pos:
            continue
        raw = match.group(0)
        out.append(text[pos:start])
        after = text[end:]
        # Decade forms: "1990er Jahre" -> "neunzehnhundertneunziger Jahre".
        decade = _DECADE_RE.match(after)
        if decade:
            out.append(number_to_german(int(raw)) + decade.group(1))
            pos = end + len(decade.group(1))
            continue
        # Ordinals/dates: "im 18. Jahrhundert" -> "im achtzehnten Jahrhundert".
        if raw.isdigit() and after.startswith(".") and _is_ordinal(text, start, end):
            dative = bool(_DATIVE_LEFT_RE.search(text[:start]))
            out.append(number_to_german_ordinal(int(raw), dative=dative))
            pos = end + 1
            continue
        out.append(_numbers_word(raw))
        pos = end
    out.append(text[pos:])
    return "".join(out)


def _is_ordinal(text: str, start: int, end: int) -> bool:
    """``18.`` counts as ordinal when a capitalised word follows the dot."""
    rest = text[end + 1:]
    if not re.match(r"\s+[A-ZÄÖÜ]", rest):
        return False
    return bool(_ORDINAL_LEFT_RE.search(text[:start]))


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
        # Abbreviations/units first, then every remaining number (years keep
        # their year style).  qwen3-tts garbles digit strings, so no digits
        # may survive here.
        text = _spell_numbers(text)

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
