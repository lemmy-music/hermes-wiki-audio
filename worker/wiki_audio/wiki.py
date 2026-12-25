"""Wikipedia access: resolve a page, fetch parsed HTML, extract sections."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import unquote, urlparse, parse_qs

import httpx
from bs4 import BeautifulSoup

from . import config

USER_AGENT = "WikipediaAudioBot/0.1 (https://github.com/lemmy-music/hermes-wiki-audio)"
API_PATH = "/w/api.php"
HTTP_TIMEOUT = 60.0


class WikiError(Exception):
    """Base class for Wikipedia related failures."""


class NotFoundError(WikiError):
    """The page does not exist."""


class DisambiguationError(WikiError):
    """The page is a disambiguation page."""


class TooLongError(WikiError):
    """The article exceeds MAX_CHARS of speakable text."""


@dataclass
class Section:
    idx: int
    level: int          # 0 = intro (before first heading), 2 = h2, 3 = h3
    heading: str
    text: str


@dataclass
class Article:
    lang: str
    page_id: int
    title: str
    revid: int
    url: str
    sections: list[Section] = field(default_factory=list)

    @property
    def chars(self) -> int:
        return sum(len(s.text) for s in self.sections)


@dataclass
class PageInfo:
    lang: str
    page_id: int
    title: str
    revid: int
    url: str


# Elements that never contain narratable prose.
REMOVE_SELECTORS = [
    "table",
    ".infobox",
    ".navbox",
    ".vertical-navbox",
    "div.toc",
    "#toc",
    ".mw-editsection",
    "sup.reference",
    ".reference",
    ".reflist",
    "figure",
    "img",
    "style",
    "script",
    ".noprint",
    ".mw-kartographer-container",
    ".hatnote",
    ".metadata",
    ".thumb",
    ".gallery",
]

# Appendix headings (compared case-insensitively) whose content is skipped.
APPENDIX_HEADINGS = {
    "einzelnachweise",
    "einzelnachweis",
    "anmerkungen",
    "anmerkung",
    "belege",
    "literatur",
    "weblinks",
    "weblink",
    "siehe auch",
    "quellen",
    "references",
    "notes",
    "see also",
    "further reading",
    "external links",
    "footnotes",
}

MIN_SECTION_CHARS = 80


def _api(lang: str) -> str:
    return f"https://{lang}.wikipedia.org{API_PATH}"


def _http() -> httpx.Client:
    return httpx.Client(
        timeout=HTTP_TIMEOUT, headers={"User-Agent": USER_AGENT}
    )


def _get_json(url: str, params: dict) -> dict:
    with _http() as client:
        resp = client.get(url, params=params)
    if resp.status_code != 200:
        raise WikiError(f"HTTP {resp.status_code} from {url}: {resp.text[:200]}")
    try:
        return resp.json()
    except ValueError as exc:  # pragma: no cover - defensive
        raise WikiError(f"invalid JSON from {url}: {exc}") from exc


# --------------------------------------------------------------------------- #
# Target parsing
# --------------------------------------------------------------------------- #
_LANG_PREFIX_RE = re.compile(r"^([a-z]{2,3}(?:-[a-z]+)?):(.+)$", re.I)


def parse_target(target: str, lang: str | None = None) -> tuple[str, str]:
    """Turn a URL / ``de:Titel`` / bare title into ``(lang, title)``.

    Accepts:
      https://de.wikipedia.org/wiki/Kaffee
      https://de.wikipedia.org/wiki/Kaffee_(Getr%C3%A4nk)
      https://de.wikipedia.org/w/index.php?title=Kaffee
      de:Kaffee
      Kaffee  (requires ``lang``, defaults to ``de``)
    """
    target = (target or "").strip()
    if not target:
        raise WikiError("empty target")

    if target.startswith(("http://", "https://")):
        parsed = urlparse(target)
        host = (parsed.hostname or "").lower()
        host_lang = host.split(".")[0] if host.endswith("wikipedia.org") else ""
        found_lang = host_lang or (lang or "de")
        title = ""
        if parsed.path.startswith("/wiki/"):
            title = unquote(parsed.path[len("/wiki/"):])
        elif parsed.path.startswith("/w/index.php"):
            qs = parse_qs(parsed.query)
            title = unquote(qs.get("title", [""])[0])
        else:
            # Fallback: last non-empty path segment.
            segments = [s for s in parsed.path.split("/") if s]
            title = unquote(segments[-1]) if segments else ""
        title = title.replace("_", " ").strip()
        if not title:
            raise WikiError(f"cannot extract a title from {target!r}")
        return found_lang, title

    match = _LANG_PREFIX_RE.match(target)
    if match and not lang:
        return match.group(1).lower(), match.group(2).replace("_", " ").strip()
    if match and lang and match.group(1).lower() == lang.lower():
        return lang.lower(), match.group(2).replace("_", " ").strip()
    return (lang or "de").lower(), target.replace("_", " ").strip()


# --------------------------------------------------------------------------- #
# API calls
# --------------------------------------------------------------------------- #
def _info_from_pages(lang: str, pages: list[dict], title: str) -> PageInfo:
    if not pages:
        raise NotFoundError(f"page not found: {title}")
    page = pages[0]
    if page.get("missing") or "pageid" not in page:
        raise NotFoundError(f"page not found: {title}")
    props = page.get("pageprops") or {}
    if "disambiguation" in props:
        raise DisambiguationError(f"disambiguation page: {page.get('title', title)}")
    return PageInfo(
        lang=lang,
        page_id=int(page["pageid"]),
        title=page.get("title", title),
        revid=int(page.get("lastrevid", 0) or 0),
        url=page.get("fullurl", f"https://{lang}.wikipedia.org/wiki/{title.replace(' ', '_')}"),
    )


def resolve(title: str, lang: str = "de") -> PageInfo:
    """Resolve a title (following redirects) to page id / revision / url."""
    data = _get_json(
        _api(lang),
        {
            "action": "query",
            "format": "json",
            "formatversion": "2",
            "redirects": "1",
            "prop": "info|pageprops",
            "inprop": "url",
            "titles": title,
        },
    )
    pages = (data.get("query") or {}).get("pages") or []
    return _info_from_pages(lang, pages, title)


def resolve_by_page_id(lang: str, page_id: int) -> PageInfo:
    """Look up a page by numeric id (used by the worker, no title guessing)."""
    data = _get_json(
        _api(lang),
        {
            "action": "query",
            "format": "json",
            "formatversion": "2",
            "prop": "info|pageprops",
            "inprop": "url",
            "pageids": str(page_id),
        },
    )
    pages = (data.get("query") or {}).get("pages") or []
    return _info_from_pages(lang, pages, str(page_id))


def fetch_html(lang: str, page_id: int) -> tuple[str, int]:
    """Return ``(html, revid)`` for the current revision of ``page_id``."""
    data = _get_json(
        _api(lang),
        {
            "action": "parse",
            "format": "json",
            "formatversion": "2",
            "pageid": str(page_id),
            "prop": "text|revid",
            "disablelimitreport": "1",
        },
    )
    if "error" in data:
        err = data["error"]
        code = err.get("code", "")
        if code in ("missingtitle", "nosuchpageid"):
            raise NotFoundError(f"page {page_id} not found: {err.get('info', '')}")
        raise WikiError(f"parse failed: {code}: {err.get('info', '')}")
    parsed = data.get("parse") or {}
    html = parsed.get("text")
    if not html:
        raise WikiError(f"empty parse output for page {page_id}")
    return html, int(parsed.get("revid", 0) or 0)


# --------------------------------------------------------------------------- #
# HTML -> sections
# --------------------------------------------------------------------------- #
def _clean_heading(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


# get_text(" ") inserts spaces around inline tags; pull punctuation back in.
_SPACE_BEFORE_PUNCT = re.compile(r"\s+([,.;:!?)\]}])")
_SPACE_AFTER_OPEN = re.compile(r"([(\[{])\s+")
_SPACE_AFTER_OPEN_QUOTE = re.compile(r"([„«])\s+")
_SPACE_BEFORE_CLOSE_QUOTE = re.compile(r"\s+([“»])")


def _tidy(text: str) -> str:
    text = _SPACE_BEFORE_PUNCT.sub(r"\1", text)
    text = _SPACE_AFTER_OPEN.sub(r"\1", text)
    text = _SPACE_AFTER_OPEN_QUOTE.sub(r"\1", text)
    text = _SPACE_BEFORE_CLOSE_QUOTE.sub(r"\1", text)
    return re.sub(r"\s+", " ", text or "").strip()


def _norm_heading(heading: str) -> str:
    return re.sub(r"\s+", " ", heading).strip().strip(".").strip(":").strip().lower()


def _li_text(node) -> str:
    return _tidy(node.get_text(" ", strip=True))


def extract_sections(html: str, max_chars: int | None = None) -> list[Section]:
    """Split parsed article HTML into narratable sections.

    Headings h2/h3 start a new section; text before the first h2 becomes
    section 0 ("Einleitung").  Tables, infoboxes, figures and references are
    dropped, appendix sections are skipped, and sections shorter than
    ``MIN_SECTION_CHARS`` are discarded.
    """
    soup = BeautifulSoup(html, "lxml")
    root = soup.body or soup

    for selector in REMOVE_SELECTORS:
        for element in root.select(selector):
            element.decompose()

    raw: list[tuple[int, str, list[str]]] = []   # (level, heading, paragraphs)
    cur_level = 0
    cur_heading = "Einleitung"
    cur_paras: list[str] = []
    skip_section = False

    def flush() -> None:
        if cur_paras or cur_heading != "Einleitung":
            raw.append((cur_level, cur_heading, list(cur_paras)))
        cur_paras.clear()

    for node in root.descendants:
        name = getattr(node, "name", None)
        if name in ("h2", "h3") and node.find_parent(("h2", "h3")) is None:
            flush()
            heading = _tidy(node.get_text(" ", strip=True))
            cur_heading = heading or "Abschnitt"
            cur_level = 2 if name == "h2" else 3
            skip_section = _norm_heading(cur_heading) in APPENDIX_HEADINGS
            continue
        if name not in ("p", "li"):
            continue
        if skip_section:
            continue
        # Nested list items / paragraphs inside list items are already folded
        # into their parent <li> text.
        if node.find_parent("li") is not None:
            continue
        text = _li_text(node) if name == "li" else _tidy(node.get_text(" ", strip=True))
        if text:
            cur_paras.append(text)

    flush()

    sections: list[Section] = []
    idx = 0
    for level, heading, paras in raw:
        text = "\n\n".join(paras).strip()
        if len(text) < MIN_SECTION_CHARS:
            continue
        sections.append(Section(idx=idx, level=level, heading=heading, text=text))
        idx += 1

    limit = max_chars if max_chars is not None else config.MAX_CHARS
    total = sum(len(s.text) for s in sections)
    if limit and total > limit:
        raise TooLongError(
            f"article text too long: {total} chars > limit {limit}"
        )
    return sections


def fetch_article(target: str, lang: str | None = None) -> Article:
    """Convenience: resolve + fetch + extract in one call."""
    found_lang, title = parse_target(target, lang)
    info = resolve(title, found_lang)
    html, revid = fetch_html(found_lang, info.page_id)
    sections = extract_sections(html)
    return Article(
        lang=found_lang,
        page_id=info.page_id,
        title=info.title,
        revid=revid or info.revid,
        url=info.url,
        sections=sections,
    )
