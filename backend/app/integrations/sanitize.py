"""Allowlist HTML sanitizer and HTML→text conversion (stdlib ``html.parser`` only).

Job descriptions come from third parties and are rendered in the SPA, so they
are reduced to a small, safe subset of formatting tags.  Everything else
(scripts, styles, iframes, forms, event handlers, inline styles, unknown tags)
is dropped; text content of non-dangerous unknown tags is kept.
"""
from __future__ import annotations

import html
import re
from html.parser import HTMLParser
from typing import List, Optional, Tuple

ALLOWED_TAGS = {
    "p", "br", "ul", "ol", "li", "strong", "b", "em", "i", "h1", "h2", "h3", "h4",
    "a", "code", "pre", "blockquote",
}
VOID_TAGS = {"br"}
# Tags whose entire content is discarded.
DROP_CONTENT_TAGS = {"script", "style", "iframe", "object", "embed", "noscript", "template", "svg", "math", "head", "title", "form", "select", "textarea", "button"}
# Map common presentational tags onto allowed equivalents.
TAG_ALIASES = {"h5": "h4", "h6": "h4", "div": "p", "section": "p", "article": "p", "tr": "p", "dt": "strong", "dd": "p", "u": "em", "mark": "strong"}
BLOCK_TAGS = {"p", "div", "section", "article", "ul", "ol", "li", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "blockquote", "tr", "table", "header", "footer", "dd", "dt", "hr"}
SAFE_SCHEMES = ("http://", "https://", "mailto:")


def _safe_href(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    v = html.unescape(value).strip()
    # Remove control chars / whitespace that browsers ignore inside schemes (e.g. "java\tscript:").
    compact = re.sub(r"[\x00-\x20]+", "", v).lower()
    if not compact.startswith(SAFE_SCHEMES):
        return None
    return v.replace('"', "%22")


class _Sanitizer(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: List[str] = []
        self.stack: List[str] = []
        self.drop_depth = 0

    # -- helpers -----------------------------------------------------------
    def _map(self, tag: str) -> Optional[str]:
        tag = tag.lower()
        tag = TAG_ALIASES.get(tag, tag)
        return tag if tag in ALLOWED_TAGS else None

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t in DROP_CONTENT_TAGS:
            self.drop_depth += 1
            return
        if self.drop_depth:
            return
        mapped = self._map(t)
        if not mapped:
            if t in ("hr",):
                self.out.append("<br>")
            return
        if mapped in VOID_TAGS:
            self.out.append("<br>")
            return
        if mapped == "a":
            href = _safe_href(dict(attrs).get("href"))
            if href:
                self.out.append(f'<a href="{html.escape(href, quote=True)}" rel="noopener nofollow" target="_blank">')
            else:
                self.out.append("<a>")
        else:
            self.out.append(f"<{mapped}>")
        self.stack.append(mapped)

    def handle_startendtag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if self.drop_depth or t in DROP_CONTENT_TAGS:
            return
        if t in ("br", "hr"):
            self.out.append("<br>")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in DROP_CONTENT_TAGS:
            if self.drop_depth:
                self.drop_depth -= 1
            return
        if self.drop_depth:
            return
        mapped = self._map(t)
        if not mapped or mapped in VOID_TAGS or mapped not in self.stack:
            return
        # Close any tags opened after this one (repairs mis-nesting).
        while self.stack:
            top = self.stack.pop()
            self.out.append(f"</{top}>")
            if top == mapped:
                break

    def handle_data(self, data: str) -> None:
        if self.drop_depth:
            return
        self.out.append(html.escape(data, quote=False))

    def result(self) -> str:
        while self.stack:
            self.out.append(f"</{self.stack.pop()}>")
        text = "".join(self.out)
        text = re.sub(r"<(p|li|strong|em|b|i|h[1-4])>\s*</\1>", "", text)  # empty elements
        text = re.sub(r"(<br>\s*){3,}", "<br><br>", text)
        return text.strip()


def sanitize_html(raw: Optional[str], max_length: int = 200_000) -> str:
    """Return safe HTML containing only allowlisted tags/attributes."""
    if not raw:
        return ""
    raw = str(raw)[: max_length * 2]
    parser = _Sanitizer()
    try:
        parser.feed(raw)
        parser.close()
    except Exception:  # noqa: BLE001 — malformed markup: fall back to escaped text
        return "<p>" + html.escape(html_to_text(raw)) + "</p>"
    return parser.result()[:max_length]


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: List[str] = []
        self.drop_depth = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        t = tag.lower()
        if t in DROP_CONTENT_TAGS:
            self.drop_depth += 1
            return
        if t == "br":
            self.parts.append("\n")
        elif t == "li":
            self.parts.append("\n• ")
        elif t in BLOCK_TAGS:
            self.parts.append("\n\n")

    def handle_startendtag(self, tag: str, attrs) -> None:
        if tag.lower() in ("br", "hr"):
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in DROP_CONTENT_TAGS:
            self.drop_depth = max(0, self.drop_depth - 1)
            return
        if t in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.drop_depth:
            self.parts.append(data)


def html_to_text(raw: Optional[str]) -> str:
    """Readable plain text from HTML (paragraphs and bullets preserved)."""
    if not raw:
        return ""
    raw = str(raw)
    if "<" not in raw and "&" not in raw:
        text = raw
    else:
        ex = _TextExtractor()
        try:
            ex.feed(raw)
            ex.close()
            text = "".join(ex.parts)
        except Exception:  # noqa: BLE001
            text = re.sub(r"<[^>]+>", " ", raw)
            text = html.unescape(text)
    text = text.replace("\r", "").replace("\xa0", " ")
    text = re.sub(r"[ \t\f\v]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def text_to_html(text: Optional[str]) -> str:
    """Escape plain text into simple paragraphs (for sources that only provide text)."""
    if not text:
        return ""
    paras = [p.strip() for p in re.split(r"\n{2,}", str(text)) if p.strip()]
    return "".join("<p>" + html.escape(p).replace("\n", "<br>") + "</p>" for p in paras)


def looks_like_html(value: Optional[str]) -> bool:
    return bool(value) and bool(re.search(r"<(p|div|br|ul|li|strong|b|h\d|span|a)\b", str(value), re.I))


def truncate(text: Optional[str], length: int = 400) -> str:
    if not text:
        return ""
    t = str(text)
    if len(t) <= length:
        return t
    cut = t[:length].rsplit(" ", 1)[0]
    return cut.rstrip(" ,.;:-") + "…"
