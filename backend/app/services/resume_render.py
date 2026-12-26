"""Hand-written ATS-safe resume & cover letter renderers (PDF 1.4, DOCX, TXT, MD, JSON).

Uses only Python stdlib (no reportlab / python-docx / LibreOffice required).
PDFs use Type1 Helvetica & Helvetica-Bold with WinAnsi encoding and accurate
glyph width tables for clean wrapping, multi-page pagination, and selectable text.
"""
from __future__ import annotations

import io
import json
import zipfile
import zlib
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape as xml_escape

from app.core.errors import AppError

# ── Standard AFM glyph widths (1/1000 em) for Helvetica & Helvetica-Bold ────
_HELVETICA_WIDTHS: Dict[int, int] = {
    32: 278, 33: 278, 34: 355, 35: 556, 36: 556, 37: 889, 38: 667, 39: 191,
    40: 333, 41: 333, 42: 389, 43: 584, 44: 278, 45: 333, 46: 278, 47: 278,
    48: 556, 49: 556, 50: 556, 51: 556, 52: 556, 53: 556, 54: 556, 55: 556,
    56: 556, 57: 556, 58: 278, 59: 278, 60: 584, 61: 584, 62: 584, 63: 556,
    64: 1015, 65: 667, 66: 667, 67: 722, 68: 722, 69: 667, 70: 611, 71: 778,
    72: 722, 73: 278, 74: 500, 75: 667, 76: 556, 77: 833, 78: 722, 79: 778,
    80: 667, 81: 778, 82: 722, 83: 667, 84: 611, 85: 722, 86: 667, 87: 944,
    88: 667, 89: 667, 90: 611, 91: 278, 92: 278, 93: 278, 94: 469, 95: 556,
    96: 333, 97: 556, 98: 556, 99: 500, 100: 556, 101: 556, 102: 278, 103: 556,
    104: 556, 105: 222, 106: 222, 107: 500, 108: 222, 109: 833, 110: 556, 111: 556,
    112: 556, 113: 556, 114: 333, 115: 500, 116: 278, 117: 556, 118: 500, 119: 722,
    120: 500, 121: 500, 122: 500, 123: 334, 124: 260, 125: 334, 126: 584,
    # WinAnsi punctuation
    0x85: 1000, 0x91: 222, 0x92: 222, 0x93: 333, 0x94: 333,
    0x95: 350, 0x96: 556, 0x97: 1000, 0xB7: 278,
}

_HELVETICA_BOLD_WIDTHS: Dict[int, int] = {
    32: 278, 33: 333, 34: 474, 35: 556, 36: 556, 37: 889, 38: 722, 39: 238,
    40: 333, 41: 333, 42: 389, 43: 584, 44: 278, 45: 333, 46: 278, 47: 278,
    48: 556, 49: 556, 50: 556, 51: 556, 52: 556, 53: 556, 54: 556, 55: 556,
    56: 556, 57: 556, 58: 333, 59: 333, 60: 584, 61: 584, 62: 584, 63: 611,
    64: 975, 65: 722, 66: 722, 67: 722, 68: 722, 69: 667, 70: 611, 71: 778,
    72: 722, 73: 278, 74: 556, 75: 722, 76: 611, 77: 833, 78: 722, 79: 778,
    80: 667, 81: 778, 82: 722, 83: 667, 84: 611, 85: 722, 86: 667, 87: 944,
    88: 667, 89: 667, 90: 611, 91: 333, 92: 278, 93: 333, 94: 584, 95: 556,
    96: 333, 97: 556, 98: 611, 99: 556, 100: 611, 101: 556, 102: 333, 103: 611,
    104: 611, 105: 278, 106: 278, 107: 556, 108: 278, 109: 889, 110: 611, 111: 611,
    112: 611, 113: 611, 114: 389, 115: 556, 116: 333, 117: 611, 118: 556, 119: 778,
    120: 556, 121: 556, 122: 500, 123: 389, 124: 280, 125: 389, 126: 584,
    0x85: 1000, 0x91: 278, 0x92: 278, 0x93: 500, 0x94: 500,
    0x95: 350, 0x96: 556, 0x97: 1000, 0xB7: 278,
}

_UNICODE_FALLBACKS = {
    "\u2010": "-", "\u2011": "-", "\u2012": "-",
    "\u2212": "-", "\u25aa": "\u2022", "\u25e6": "\u2022", "\u25b8": "\u2022",
    "\u2023": "\u2022", "\u2192": "->", "\u2190": "<-", "\u00a0": " ",
    "\u200b": "", "\u200c": "", "\u200d": "", "\ufeff": "",
}

DEFAULT_ORDER = ["summary", "skills", "experience", "projects", "education", "certifications"]


def _to_winansi_bytes(text: str) -> bytes:
    cleaned = "".join(_UNICODE_FALLBACKS.get(ch, ch) for ch in (text or ""))
    out = bytearray()
    for ch in cleaned:
        try:
            out.extend(ch.encode("cp1252"))
        except UnicodeEncodeError:
            out.append(ord("?"))
    return bytes(out)


def _pdf_escape(raw: bytes) -> bytes:
    out = bytearray()
    for b in raw:
        if b in (ord("\\"), ord("("), ord(")")):
            out.append(ord("\\"))
            out.append(b)
        elif b == 0x0A or b == 0x0D:
            out.append(0x20)
        else:
            out.append(b)
    return bytes(out)


def _text_width(text: str, size: float, bold: bool = False) -> float:
    table = _HELVETICA_BOLD_WIDTHS if bold else _HELVETICA_WIDTHS
    default = 580 if bold else 556
    raw = _to_winansi_bytes(text)
    return sum(table.get(b, default) for b in raw) * size / 1000.0


def _wrap_text(text: str, max_width: float, size: float, bold: bool = False) -> List[str]:
    text = (text or "").replace("\r", "")
    result: List[str] = []
    for para in text.split("\n"):
        words = para.split()
        if not words:
            result.append("")
            continue
        cur = words[0]
        for w in words[1:]:
            candidate = cur + " " + w
            if _text_width(candidate, size, bold) <= max_width:
                cur = candidate
            else:
                if _text_width(cur, size, bold) > max_width:
                    result.extend(_break_long_word(cur, max_width, size, bold))
                else:
                    result.append(cur)
                cur = w
        if _text_width(cur, size, bold) > max_width:
            result.extend(_break_long_word(cur, max_width, size, bold))
        else:
            result.append(cur)
    return result


def _break_long_word(word: str, max_width: float, size: float, bold: bool) -> List[str]:
    parts: List[str] = []
    buf = ""
    for ch in word:
        if buf and _text_width(buf + ch, size, bold) > max_width:
            parts.append(buf)
            buf = ch
        else:
            buf += ch
    if buf:
        parts.append(buf)
    return parts


# ── Template configs ────────────────────────────────────────────────────────
_TEMPLATES: Dict[str, Dict[str, Any]] = {
    "bunker": {
        "margin_x": 46.0,
        "margin_top": 46.0,
        "margin_bottom": 44.0,
        "name_size": 19.0,
        "headline_size": 10.5,
        "heading_size": 10.0,
        "body_size": 9.5,
        "small_size": 8.8,
        "leading": 13.0,
        "section_gap": 13.0,
        "accent": (0.05, 0.58, 0.53),  # teal-600
        "heading_color": (0.06, 0.09, 0.16),  # slate-900
        "center_header": False,
        "accent_bar": True,
    },
    "classic": {
        "margin_x": 54.0,
        "margin_top": 52.0,
        "margin_bottom": 50.0,
        "name_size": 20.0,
        "headline_size": 10.0,
        "heading_size": 10.5,
        "body_size": 9.8,
        "small_size": 9.0,
        "leading": 13.8,
        "section_gap": 14.0,
        "accent": (0.12, 0.12, 0.14),
        "heading_color": (0.08, 0.08, 0.10),
        "center_header": True,
        "accent_bar": False,
    },
    "compact": {
        "margin_x": 34.0,
        "margin_top": 32.0,
        "margin_bottom": 32.0,
        "name_size": 16.5,
        "headline_size": 9.2,
        "heading_size": 9.0,
        "body_size": 8.5,
        "small_size": 8.0,
        "leading": 11.2,
        "section_gap": 8.5,
        "accent": (0.15, 0.39, 0.92),  # blue-600
        "heading_color": (0.06, 0.09, 0.16),
        "center_header": False,
        "accent_bar": True,
    },
}


class _PDFDoc:
    """Minimal multi-page PDF 1.4 canvas using Helvetica (/F1) & Helvetica-Bold (/F2)."""

    PAGE_W = 612.0  # US Letter
    PAGE_H = 792.0

    def __init__(self, template: str = "bunker"):
        self.cfg = _TEMPLATES.get(template, _TEMPLATES["bunker"])
        self.pages: List[List[bytes]] = [[]]
        self.mx = float(self.cfg["margin_x"])
        self.mt = float(self.cfg["margin_top"])
        self.mb = float(self.cfg["margin_bottom"])
        self.content_w = self.PAGE_W - 2 * self.mx
        self.y = self.PAGE_H - self.mt

    @property
    def _ops(self) -> List[bytes]:
        return self.pages[-1]

    def new_page(self) -> None:
        self.pages.append([])
        self.y = self.PAGE_H - self.mt

    def ensure(self, height: float) -> None:
        if self.y - height < self.mb:
            self.new_page()

    def draw_text(
        self,
        text: str,
        x: float,
        y: float,
        size: float,
        *,
        bold: bool = False,
        color: Tuple[float, float, float] = (0.09, 0.11, 0.15),
    ) -> None:
        if not text:
            return
        font = b"/F2" if bold else b"/F1"
        r, g, b = color
        esc = _pdf_escape(_to_winansi_bytes(text))
        cmd = (
            f"BT {r:.3f} {g:.3f} {b:.3f} rg ".encode("ascii")
            + font
            + f" {size:.2f} Tf 1 0 0 1 {x:.2f} {y:.2f} Tm (".encode("ascii")
            + esc
            + b") Tj ET"
        )
        self._ops.append(cmd)

    def draw_line(
        self, x1: float, y1: float, x2: float, y2: float,
        width: float = 0.75, color: Tuple[float, float, float] = (0.78, 0.82, 0.86),
    ) -> None:
        r, g, b = color
        self._ops.append(
            f"q {r:.3f} {g:.3f} {b:.3f} RG {width:.2f} w {x1:.2f} {y1:.2f} m {x2:.2f} {y2:.2f} l S Q".encode("ascii")
        )

    def draw_rect(self, x: float, y: float, w: float, h: float, color: Tuple[float, float, float]) -> None:
        r, g, b = color
        self._ops.append(
            f"q {r:.3f} {g:.3f} {b:.3f} rg {x:.2f} {y:.2f} {w:.2f} {h:.2f} re f Q".encode("ascii")
        )

    def draw_wrapped(
        self,
        text: str,
        size: float,
        *,
        bold: bool = False,
        indent: float = 0.0,
        leading: Optional[float] = None,
        color: Tuple[float, float, float] = (0.12, 0.16, 0.22),
        bullet: bool = False,
    ) -> None:
        lead = leading or float(self.cfg["leading"])
        avail = max(60.0, self.content_w - indent)
        lines = _wrap_text(text, avail, size, bold)
        for idx, line in enumerate(lines):
            self.ensure(lead)
            if bullet and idx == 0:
                self.draw_text("\u2022", self.mx + indent - 9.0, self.y, size, bold=False, color=color)
            self.draw_text(line, self.mx + indent, self.y, size, bold=bold, color=color)
            self.y -= lead

    def draw_left_right(self, left: str, right: str, size: float, *, bold_left: bool = True) -> None:
        lead = float(self.cfg["leading"])
        self.ensure(lead)
        right_w = _text_width(right, max(size - 0.5, 7.5), False) if right else 0.0
        left_max = max(80.0, self.content_w - right_w - (12.0 if right else 0.0))
        left_lines = _wrap_text(left, left_max, size, bold_left)
        if right:
            self.draw_text(right, self.mx + self.content_w - right_w, self.y, max(size - 0.5, 7.5), color=(0.35, 0.40, 0.48))
        for ln in left_lines:
            self.ensure(lead)
            self.draw_text(ln, self.mx, self.y, size, bold=bold_left, color=(0.06, 0.09, 0.16))
            self.y -= lead

    def draw_section_heading(self, title: str) -> None:
        self.y -= float(self.cfg["section_gap"]) * 0.65
        h_size = float(self.cfg["heading_size"])
        self.ensure(h_size + 28.0)
        self.draw_text(title.upper(), self.mx, self.y, h_size, bold=True, color=self.cfg["heading_color"])
        self.y -= 4.0
        self.draw_line(self.mx, self.y, self.mx + self.content_w, self.y, width=0.9, color=self.cfg["accent"])
        self.y -= float(self.cfg["leading"]) * 0.85

    def build_bytes(self) -> bytes:
        # Object IDs: 1 Catalog, 2 Pages, 3 Font F1, 4 Font F2, then (Page, Content) pairs
        objects: List[bytes] = []
        page_ids: List[int] = []
        for idx in range(len(self.pages)):
            page_ids.append(5 + idx * 2)

        kids = " ".join(f"{pid} 0 R" for pid in page_ids)
        objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
        objects.append(f"<< /Type /Pages /Kids [ {kids} ] /Count {len(page_ids)} >>".encode("ascii"))
        objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
        objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")

        for idx, ops in enumerate(self.pages):
            pid = 5 + idx * 2
            cid = pid + 1
            stream_body = b"\n".join(ops)
            page_obj = (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {self.PAGE_W:.0f} {self.PAGE_H:.0f}] "
                f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {cid} 0 R >>"
            ).encode("ascii")
            # Keep content streams readable and compressed via FlateDecode for compact ATS PDFs
            compressed = zlib.compress(stream_body)
            content_obj = (
                f"<< /Length {len(compressed)} /Filter /FlateDecode >>\nstream\n".encode("ascii")
                + compressed
                + b"\nendstream"
            )
            objects.append(page_obj)
            objects.append(content_obj)

        buf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets: List[int] = [0]
        for i, obj in enumerate(objects, start=1):
            offsets.append(len(buf))
            buf.extend(f"{i} 0 obj\n".encode("ascii"))
            buf.extend(obj)
            buf.extend(b"\nendobj\n")
        xref_pos = len(buf)
        buf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
        buf.extend(b"0000000000 65535 f \n")
        for off in offsets[1:]:
            buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
        buf.extend(
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
        )
        return bytes(buf)


def _active_sections(content: Dict[str, Any]) -> List[str]:
    order = content.get("sections_order") or DEFAULT_ORDER
    hidden = set(content.get("hidden_sections") or [])
    seen = set()
    result: List[str] = []
    for s in list(order) + DEFAULT_ORDER:
        if s in seen or s in hidden or s not in DEFAULT_ORDER:
            continue
        seen.add(s)
        result.append(s)
    return result


def _format_date_span(start: Any, end: Any, current: bool = False) -> str:
    s = str(start or "").strip()
    e = "Present" if current else str(end or "").strip()
    if s and e:
        return f"{s} \u2013 {e}"
    return s or e


def _contact_parts(basics: Dict[str, Any]) -> List[str]:
    parts = [
        basics.get("email"),
        basics.get("phone"),
        basics.get("location"),
        basics.get("linkedin"),
        basics.get("github"),
        basics.get("website"),
    ]
    return [str(p).strip() for p in parts if p and str(p).strip()]


def _render_resume_pdf(content: Dict[str, Any], template: str) -> bytes:
    doc = _PDFDoc(template)
    cfg = doc.cfg
    basics = content.get("basics") or {}
    name = str(basics.get("name") or "").strip()
    headline = str(basics.get("headline") or "").strip()
    contacts = _contact_parts(basics)

    if cfg["accent_bar"]:
        doc.draw_rect(0, doc.PAGE_H - 6.0, doc.PAGE_W, 6.0, cfg["accent"])

    if name:
        ns = float(cfg["name_size"])
        nx = doc.mx
        if cfg["center_header"]:
            nx = max(doc.mx, (doc.PAGE_W - _text_width(name, ns, True)) / 2.0)
        doc.draw_text(name, nx, doc.y, ns, bold=True, color=(0.06, 0.09, 0.16))
        doc.y -= ns + 2.5

    if headline:
        hs = float(cfg["headline_size"])
        hx = doc.mx
        if cfg["center_header"]:
            hx = max(doc.mx, (doc.PAGE_W - _text_width(headline, hs, False)) / 2.0)
        doc.draw_text(headline, hx, doc.y, hs, bold=False, color=cfg["accent"] if cfg["accent_bar"] else (0.30, 0.34, 0.40))
        doc.y -= hs + 3.0

    if contacts:
        cs = float(cfg["small_size"])
        contact_line = "  |  ".join(contacts)
        wrapped = _wrap_text(contact_line, doc.content_w, cs, False)
        for ln in wrapped:
            cx = doc.mx
            if cfg["center_header"]:
                cx = max(doc.mx, (doc.PAGE_W - _text_width(ln, cs, False)) / 2.0)
            doc.draw_text(ln, cx, doc.y, cs, color=(0.30, 0.35, 0.42))
            doc.y -= cs + 2.8

    doc.y -= 3.0
    doc.draw_line(doc.mx, doc.y, doc.mx + doc.content_w, doc.y, width=0.6, color=(0.82, 0.86, 0.90))
    doc.y -= 6.0

    bs = float(cfg["body_size"])
    lead = float(cfg["leading"])

    for sec in _active_sections(content):
        if sec == "summary":
            summary = str(content.get("summary") or "").strip()
            if summary:
                doc.draw_section_heading("Summary")
                doc.draw_wrapped(summary, bs, leading=lead)
                doc.y -= 3.0
        elif sec == "skills":
            groups = content.get("skills") or []
            non_empty = [g for g in groups if g.get("items")]
            if non_empty:
                doc.draw_section_heading("Skills")
                for g in non_empty:
                    label = str(g.get("group") or "Skills").strip()
                    items = ", ".join(str(i).strip() for i in g.get("items") or [] if str(i).strip())
                    if not items:
                        continue
                    doc.draw_wrapped(f"{label}: {items}", bs, leading=lead)
                doc.y -= 3.0
        elif sec == "experience":
            exps = content.get("experience") or []
            if exps:
                doc.draw_section_heading("Experience")
                for idx, e in enumerate(exps):
                    if idx > 0:
                        doc.y -= 4.5
                    title = str(e.get("title") or "").strip()
                    company = str(e.get("company") or "").strip()
                    loc = str(e.get("location") or "").strip()
                    span = _format_date_span(e.get("start"), e.get("end"), bool(e.get("current")))
                    left = " | ".join(p for p in (title, company, loc) if p)
                    doc.draw_left_right(left, span, bs + 0.3, bold_left=True)
                    for b in e.get("bullets") or []:
                        b_txt = str(b).strip()
                        if b_txt:
                            doc.draw_wrapped(b_txt, bs, indent=12.0, leading=lead, bullet=True)
                doc.y -= 3.0
        elif sec == "projects":
            projs = content.get("projects") or []
            if projs:
                doc.draw_section_heading("Projects")
                for idx, p in enumerate(projs):
                    if idx > 0:
                        doc.y -= 3.5
                    pname = str(p.get("name") or "").strip()
                    url = str(p.get("url") or "").strip()
                    doc.draw_left_right(pname, url, bs + 0.2, bold_left=True)
                    desc = str(p.get("description") or "").strip()
                    if desc:
                        doc.draw_wrapped(desc, bs, leading=lead)
                    for b in p.get("bullets") or []:
                        if str(b).strip():
                            doc.draw_wrapped(str(b).strip(), bs, indent=12.0, leading=lead, bullet=True)
                    techs = [str(t).strip() for t in (p.get("technologies") or []) if str(t).strip()]
                    if techs:
                        doc.draw_wrapped(
                            "Technologies: " + ", ".join(techs),
                            max(bs - 0.5, 7.8),
                            leading=lead * 0.92,
                            color=(0.30, 0.35, 0.42),
                        )
                doc.y -= 3.0
        elif sec == "education":
            edus = content.get("education") or []
            if edus:
                doc.draw_section_heading("Education")
                for idx, ed in enumerate(edus):
                    if idx > 0:
                        doc.y -= 3.0
                    deg = str(ed.get("degree") or "").strip()
                    fld = str(ed.get("field") or "").strip()
                    inst = str(ed.get("institution") or "").strip()
                    deg_full = f"{deg} in {fld}" if deg and fld else (deg or fld)
                    span = _format_date_span(ed.get("start"), ed.get("end"))
                    left = " | ".join(p for p in (deg_full, inst) if p)
                    doc.draw_left_right(left, span, bs + 0.2, bold_left=True)
                    grade = str(ed.get("grade") or "").strip()
                    if grade:
                        doc.draw_wrapped(f"Grade: {grade}", max(bs - 0.3, 8.0), leading=lead * 0.95, color=(0.30, 0.35, 0.42))
                doc.y -= 3.0
        elif sec == "certifications":
            certs = content.get("certifications") or []
            if certs:
                doc.draw_section_heading("Certifications")
                for c in certs:
                    cname = str(c.get("name") or "").strip()
                    issuer = str(c.get("issuer") or "").strip()
                    cdate = str(c.get("date") or "").strip()
                    left = " — ".join(p for p in (cname, issuer) if p)
                    doc.draw_left_right(left, cdate, bs, bold_left=False)
                doc.y -= 3.0

    return doc.build_bytes()


# ── Minimal valid OOXML DOCX writer ─────────────────────────────────────────
_CONTENT_TYPES_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
  <Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
</Types>"""

_RELS_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""

_DOC_RELS_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""

_STYLES_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:style w:type="paragraph" w:default="1" w:styleId="Normal">
    <w:name w:val="Normal"/>
    <w:rPr>
      <w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Calibri"/>
      <w:sz w:val="20"/>
      <w:color w:val="1F2937"/>
    </w:rPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="Heading1">
    <w:name w:val="heading 1"/>
    <w:rPr>
      <w:b/>
      <w:sz w:val="22"/>
      <w:color w:val="0F172A"/>
    </w:rPr>
  </w:style>
</w:styles>"""


def _w_p(
    text: str,
    *,
    bold: bool = False,
    size_half_pt: int = 20,
    color: str = "1F2937",
    align: str = "left",
    space_before: int = 0,
    space_after: int = 60,
    bottom_border: Optional[str] = None,
    indent_left: int = 0,
) -> str:
    esc = xml_escape(text or "")
    ppr = [f'<w:spacing w:before="{space_before}" w:after="{space_after}"/>']
    if align != "left":
        ppr.append(f'<w:jc w:val="{align}"/>')
    if indent_left:
        ppr.append(f'<w:ind w:left="{indent_left}"/>')
    if bottom_border:
        ppr.append(f'<w:pBdr><w:bottom w:val="single" w:sz="6" w:space="2" w:color="{bottom_border}"/></w:pBdr>')
    rpr = [f'<w:sz w:val="{size_half_pt}"/>', f'<w:color w:val="{color}"/>']
    if bold:
        rpr.append("<w:b/>")
    return (
        f'<w:p><w:pPr>{"".join(ppr)}</w:pPr>'
        f'<w:r><w:rPr>{"".join(rpr)}</w:rPr><w:t xml:space="preserve">{esc}</w:t></w:r></w:p>'
    )


def _pack_docx(paragraphs_xml: List[str], margin_twips: int = 900) -> bytes:
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f'<w:body>{"".join(paragraphs_xml)}'
        '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/>'
        f'<w:pgMar w:top="{margin_twips}" w:right="{margin_twips}" w:bottom="{margin_twips}" w:left="{margin_twips}"/>'
        "</w:sectPr></w:body></w:document>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", _CONTENT_TYPES_XML)
        zf.writestr("_rels/.rels", _RELS_XML)
        zf.writestr("word/_rels/document.xml.rels", _DOC_RELS_XML)
        zf.writestr("word/styles.xml", _STYLES_XML)
        zf.writestr("word/document.xml", doc_xml)
    return buf.getvalue()


def _render_resume_docx(content: Dict[str, Any], template: str) -> bytes:
    accent_hex = {"bunker": "0D9488", "classic": "1E293B", "compact": "2563EB"}.get(template, "0D9488")
    align = "center" if template == "classic" else "left"
    body_sz = 18 if template == "compact" else 20
    margin = 680 if template == "compact" else (1080 if template == "classic" else 900)

    ps: List[str] = []
    basics = content.get("basics") or {}
    if basics.get("name"):
        ps.append(_w_p(str(basics["name"]), bold=True, size_half_pt=38 if template != "compact" else 32, color="0F172A", align=align, space_after=40))
    if basics.get("headline"):
        ps.append(_w_p(str(basics["headline"]), size_half_pt=21, color=accent_hex, align=align, space_after=40))
    contacts = _contact_parts(basics)
    if contacts:
        ps.append(_w_p(" | ".join(contacts), size_half_pt=18, color="475569", align=align, space_after=120, bottom_border="CBD5E1"))

    for sec in _active_sections(content):
        if sec == "summary" and str(content.get("summary") or "").strip():
            ps.append(_w_p("SUMMARY", bold=True, size_half_pt=20, color="0F172A", space_before=160, space_after=60, bottom_border=accent_hex))
            ps.append(_w_p(str(content["summary"]).strip(), size_half_pt=body_sz, space_after=80))
        elif sec == "skills":
            non_empty = [g for g in (content.get("skills") or []) if g.get("items")]
            if non_empty:
                ps.append(_w_p("SKILLS", bold=True, size_half_pt=20, color="0F172A", space_before=160, space_after=60, bottom_border=accent_hex))
                for g in non_empty:
                    lbl = str(g.get("group") or "Skills").strip()
                    items = ", ".join(str(x).strip() for x in g.get("items") or [] if str(x).strip())
                    if items:
                        ps.append(_w_p(f"{lbl}: {items}", size_half_pt=body_sz, space_after=40))
        elif sec == "experience" and content.get("experience"):
            ps.append(_w_p("EXPERIENCE", bold=True, size_half_pt=20, color="0F172A", space_before=160, space_after=60, bottom_border=accent_hex))
            for e in content["experience"]:
                parts = [str(e.get(k) or "").strip() for k in ("title", "company", "location")]
                header = " | ".join(p for p in parts if p)
                span = _format_date_span(e.get("start"), e.get("end"), bool(e.get("current")))
                ps.append(_w_p(header, bold=True, size_half_pt=body_sz + 1, color="0F172A", space_before=80, space_after=20))
                if span:
                    ps.append(_w_p(span, size_half_pt=body_sz - 2, color="475569", space_after=40))
                for b in e.get("bullets") or []:
                    if str(b).strip():
                        ps.append(_w_p(f"\u2022 {str(b).strip()}", size_half_pt=body_sz, space_after=30, indent_left=260))
        elif sec == "projects" and content.get("projects"):
            ps.append(_w_p("PROJECTS", bold=True, size_half_pt=20, color="0F172A", space_before=160, space_after=60, bottom_border=accent_hex))
            for p in content["projects"]:
                line = " | ".join(x for x in (str(p.get("name") or "").strip(), str(p.get("url") or "").strip()) if x)
                ps.append(_w_p(line, bold=True, size_half_pt=body_sz + 1, color="0F172A", space_before=60, space_after=20))
                if str(p.get("description") or "").strip():
                    ps.append(_w_p(str(p["description"]).strip(), size_half_pt=body_sz, space_after=30))
                for b in p.get("bullets") or []:
                    if str(b).strip():
                        ps.append(_w_p(f"\u2022 {str(b).strip()}", size_half_pt=body_sz, space_after=30, indent_left=260))
                techs = [str(t).strip() for t in (p.get("technologies") or []) if str(t).strip()]
                if techs:
                    ps.append(_w_p("Technologies: " + ", ".join(techs), size_half_pt=body_sz - 2, color="475569", space_after=40))
        elif sec == "education" and content.get("education"):
            ps.append(_w_p("EDUCATION", bold=True, size_half_pt=20, color="0F172A", space_before=160, space_after=60, bottom_border=accent_hex))
            for ed in content["education"]:
                deg = str(ed.get("degree") or "").strip()
                fld = str(ed.get("field") or "").strip()
                deg_full = f"{deg} in {fld}" if deg and fld else (deg or fld)
                inst = str(ed.get("institution") or "").strip()
                header = " | ".join(p for p in (deg_full, inst) if p)
                span = _format_date_span(ed.get("start"), ed.get("end"))
                ps.append(_w_p(header, bold=True, size_half_pt=body_sz + 1, color="0F172A", space_before=60, space_after=20))
                sub = " | ".join(p for p in (span, f"Grade: {ed['grade']}" if ed.get("grade") else "") if p)
                if sub:
                    ps.append(_w_p(sub, size_half_pt=body_sz - 2, color="475569", space_after=40))
        elif sec == "certifications" and content.get("certifications"):
            ps.append(_w_p("CERTIFICATIONS", bold=True, size_half_pt=20, color="0F172A", space_before=160, space_after=60, bottom_border=accent_hex))
            for c in content["certifications"]:
                line = " — ".join(x for x in (str(c.get("name") or "").strip(), str(c.get("issuer") or "").strip()) if x)
                if c.get("date"):
                    line = f"{line} ({c['date']})"
                if line:
                    ps.append(_w_p(line, size_half_pt=body_sz, space_after=35))

    return _pack_docx(ps, margin_twips=margin)


# ── TXT & MD renderers ──────────────────────────────────────────────────────
def _render_resume_txt(content: Dict[str, Any]) -> str:
    lines: List[str] = []
    basics = content.get("basics") or {}
    if basics.get("name"):
        lines.append(str(basics["name"]).strip())
    if basics.get("headline"):
        lines.append(str(basics["headline"]).strip())
    contacts = _contact_parts(basics)
    if contacts:
        lines.append(" | ".join(contacts))
    lines.append("")

    for sec in _active_sections(content):
        if sec == "summary" and str(content.get("summary") or "").strip():
            lines += ["SUMMARY", str(content["summary"]).strip(), ""]
        elif sec == "skills":
            non_empty = [g for g in (content.get("skills") or []) if g.get("items")]
            if non_empty:
                lines.append("SKILLS")
                for g in non_empty:
                    lbl = str(g.get("group") or "Skills").strip()
                    items = ", ".join(str(x).strip() for x in g.get("items") or [] if str(x).strip())
                    if items:
                        lines.append(f"{lbl}: {items}")
                lines.append("")
        elif sec == "experience" and content.get("experience"):
            lines.append("EXPERIENCE")
            for e in content["experience"]:
                head = " | ".join(str(e.get(k) or "").strip() for k in ("title", "company", "location") if str(e.get(k) or "").strip())
                if head:
                    lines.append(head)
                span = _format_date_span(e.get("start"), e.get("end"), bool(e.get("current")))
                if span:
                    lines.append(span)
                for b in e.get("bullets") or []:
                    if str(b).strip():
                        lines.append(f"- {str(b).strip()}")
                lines.append("")
        elif sec == "projects" and content.get("projects"):
            lines.append("PROJECTS")
            for p in content["projects"]:
                head = " | ".join(x for x in (str(p.get("name") or "").strip(), str(p.get("url") or "").strip()) if x)
                if head:
                    lines.append(head)
                if str(p.get("description") or "").strip():
                    lines.append(str(p["description"]).strip())
                for b in p.get("bullets") or []:
                    if str(b).strip():
                        lines.append(f"- {str(b).strip()}")
                techs = [str(t).strip() for t in (p.get("technologies") or []) if str(t).strip()]
                if techs:
                    lines.append("Technologies: " + ", ".join(techs))
                lines.append("")
        elif sec == "education" and content.get("education"):
            lines.append("EDUCATION")
            for ed in content["education"]:
                deg = str(ed.get("degree") or "").strip()
                fld = str(ed.get("field") or "").strip()
                deg_full = f"{deg} in {fld}" if deg and fld else (deg or fld)
                inst = str(ed.get("institution") or "").strip()
                head = " | ".join(p for p in (deg_full, inst) if p)
                if head:
                    lines.append(head)
                span = _format_date_span(ed.get("start"), ed.get("end"))
                if span:
                    lines.append(span)
                if ed.get("grade"):
                    lines.append(f"Grade: {ed['grade']}")
                lines.append("")
        elif sec == "certifications" and content.get("certifications"):
            lines.append("CERTIFICATIONS")
            for c in content["certifications"]:
                head = " — ".join(x for x in (str(c.get("name") or "").strip(), str(c.get("issuer") or "").strip()) if x)
                if c.get("date"):
                    head = f"{head} | {c['date']}"
                if head:
                    lines.append(head)
            lines.append("")
    return "\n".join(lines).strip() + "\n"


def _render_resume_md(content: Dict[str, Any]) -> str:
    lines: List[str] = []
    basics = content.get("basics") or {}
    if basics.get("name"):
        lines.append(f"# {str(basics['name']).strip()}")
    if basics.get("headline"):
        lines.append(f"**{str(basics['headline']).strip()}**")
    contacts = _contact_parts(basics)
    if contacts:
        lines.append(" | ".join(contacts))
    lines.append("")

    for sec in _active_sections(content):
        if sec == "summary" and str(content.get("summary") or "").strip():
            lines += ["## Summary", str(content["summary"]).strip(), ""]
        elif sec == "skills":
            non_empty = [g for g in (content.get("skills") or []) if g.get("items")]
            if non_empty:
                lines.append("## Skills")
                for g in non_empty:
                    lbl = str(g.get("group") or "Skills").strip()
                    items = ", ".join(str(x).strip() for x in g.get("items") or [] if str(x).strip())
                    if items:
                        lines.append(f"- **{lbl}:** {items}")
                lines.append("")
        elif sec == "experience" and content.get("experience"):
            lines.append("## Experience")
            for e in content["experience"]:
                head = " — ".join(str(e.get(k) or "").strip() for k in ("title", "company") if str(e.get(k) or "").strip())
                lines.append(f"### {head or 'Role'}")
                meta = " | ".join(x for x in (str(e.get("location") or "").strip(), _format_date_span(e.get("start"), e.get("end"), bool(e.get("current")))) if x)
                if meta:
                    lines.append(f"*{meta}*")
                for b in e.get("bullets") or []:
                    if str(b).strip():
                        lines.append(f"- {str(b).strip()}")
                lines.append("")
        elif sec == "projects" and content.get("projects"):
            lines.append("## Projects")
            for p in content["projects"]:
                pname = str(p.get("name") or "").strip()
                url = str(p.get("url") or "").strip()
                lines.append(f"### {pname}" + (f" ({url})" if url else ""))
                if str(p.get("description") or "").strip():
                    lines.append(str(p["description"]).strip())
                for b in p.get("bullets") or []:
                    if str(b).strip():
                        lines.append(f"- {str(b).strip()}")
                techs = [str(t).strip() for t in (p.get("technologies") or []) if str(t).strip()]
                if techs:
                    lines.append(f"*Technologies:* {', '.join(techs)}")
                lines.append("")
        elif sec == "education" and content.get("education"):
            lines.append("## Education")
            for ed in content["education"]:
                deg = str(ed.get("degree") or "").strip()
                fld = str(ed.get("field") or "").strip()
                deg_full = f"{deg} in {fld}" if deg and fld else (deg or fld)
                inst = str(ed.get("institution") or "").strip()
                lines.append(f"### {' — '.join(p for p in (deg_full, inst) if p)}")
                meta = " | ".join(x for x in (_format_date_span(ed.get("start"), ed.get("end")), f"Grade: {ed['grade']}" if ed.get("grade") else "") if x)
                if meta:
                    lines.append(f"*{meta}*")
                lines.append("")
        elif sec == "certifications" and content.get("certifications"):
            lines.append("## Certifications")
            for c in content["certifications"]:
                head = " — ".join(x for x in (str(c.get("name") or "").strip(), str(c.get("issuer") or "").strip()) if x)
                if c.get("date"):
                    head = f"{head} ({c['date']})"
                lines.append(f"- {head}")
            lines.append("")
    return "\n".join(lines).strip() + "\n"


# ── Public API ──────────────────────────────────────────────────────────────
def render(content: Dict[str, Any], template: str = "bunker", fmt: str = "pdf") -> Tuple[bytes, str, str]:
    """Render a resume dict to ``(bytes, content_type, ext)``."""
    fmt_low = (fmt or "pdf").strip().lower().lstrip(".")
    tpl = (template or "bunker").strip().lower()
    if tpl not in _TEMPLATES:
        tpl = "bunker"
    if fmt_low == "pdf":
        return _render_resume_pdf(content, tpl), "application/pdf", "pdf"
    if fmt_low == "docx":
        return (
            _render_resume_docx(content, tpl),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "docx",
        )
    if fmt_low == "txt":
        return _render_resume_txt(content).encode("utf-8"), "text/plain; charset=utf-8", "txt"
    if fmt_low == "md":
        return _render_resume_md(content).encode("utf-8"), "text/markdown; charset=utf-8", "md"
    if fmt_low == "json":
        return json.dumps(content, indent=2, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", "json"
    raise AppError(f"Unsupported export format '{fmt}'. Choose pdf, docx, txt, md, or json.", code="unsupported_format")


def render_letter(
    title: str,
    body: str,
    sender_block: Optional[Dict[str, Any]] = None,
    fmt: str = "pdf",
) -> Tuple[bytes, str, str]:
    """Render a cover letter to ``(bytes, content_type, ext)``."""
    fmt_low = (fmt or "pdf").strip().lower().lstrip(".")
    sender = sender_block or {}
    sender_name = str(sender.get("name") or sender.get("full_name") or "").strip()
    sender_contacts = [
        str(sender.get(k) or "").strip()
        for k in ("email", "phone", "location", "linkedin", "linkedin_url")
        if str(sender.get(k) or "").strip()
    ]
    # Deduplicate linkedin if both keys present
    dedup_contacts: List[str] = []
    seen = set()
    for c in sender_contacts:
        if c.lower() not in seen:
            seen.add(c.lower())
            dedup_contacts.append(c)

    if fmt_low == "pdf":
        doc = _PDFDoc("bunker")
        doc.draw_rect(0, doc.PAGE_H - 6.0, doc.PAGE_W, 6.0, doc.cfg["accent"])
        if sender_name:
            doc.draw_text(sender_name, doc.mx, doc.y, 16.0, bold=True, color=(0.06, 0.09, 0.16))
            doc.y -= 19.0
        if dedup_contacts:
            doc.draw_wrapped("  |  ".join(dedup_contacts), 9.0, leading=12.5, color=(0.35, 0.40, 0.48))
            doc.y -= 4.0
        doc.draw_line(doc.mx, doc.y, doc.mx + doc.content_w, doc.y, width=0.8, color=doc.cfg["accent"])
        doc.y -= 20.0
        if title:
            doc.draw_wrapped(title, 11.5, bold=True, leading=15.0, color=(0.06, 0.09, 0.16))
            doc.y -= 10.0
        for para in (body or "").replace("\r\n", "\n").split("\n\n"):
            p = para.strip()
            if not p:
                continue
            doc.draw_wrapped(p, 10.0, leading=14.5)
            doc.y -= 9.0
        return doc.build_bytes(), "application/pdf", "pdf"

    if fmt_low == "docx":
        ps: List[str] = []
        if sender_name:
            ps.append(_w_p(sender_name, bold=True, size_half_pt=32, color="0F172A", space_after=40))
        if dedup_contacts:
            ps.append(_w_p(" | ".join(dedup_contacts), size_half_pt=18, color="475569", space_after=120, bottom_border="0D9488"))
        if title:
            ps.append(_w_p(title, bold=True, size_half_pt=22, color="0F172A", space_before=160, space_after=140))
        for para in (body or "").replace("\r\n", "\n").split("\n\n"):
            p = para.strip()
            if p:
                ps.append(_w_p(p, size_half_pt=21, space_after=140))
        return (
            _pack_docx(ps, margin_twips=1080),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "docx",
        )

    if fmt_low == "txt":
        parts: List[str] = []
        if sender_name:
            parts.append(sender_name)
        if dedup_contacts:
            parts.append(" | ".join(dedup_contacts))
        if parts:
            parts.append("")
        if title:
            parts.append(title)
            parts.append("")
        parts.append((body or "").strip())
        return ("\n".join(parts).strip() + "\n").encode("utf-8"), "text/plain; charset=utf-8", "txt"

    raise AppError(f"Unsupported cover letter export format '{fmt}'. Choose pdf, docx, or txt.", code="unsupported_format")
