"""Stdlib-only resume text extraction (PDF, DOCX, TXT, MD, RTF) and heuristic parsing.

AI parsing via :mod:`app.services.ai` is strictly optional and only merges
conservatively when a provider is configured.  All extracted facts remain
unverified (``verified=False``) until the user explicitly verifies them.
"""
from __future__ import annotations

import base64
import io
import logging
import re
import xml.etree.ElementTree as ET
import zipfile
import zlib
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from app.services import ai, keywords

log = logging.getLogger(__name__)

# ── Date helpers ────────────────────────────────────────────────────────────
_MONTHS = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}
_SEASONS = {"spring": 3, "summer": 6, "fall": 9, "autumn": 9, "winter": 1}

_PRESENT_RE = r"(?:present|current|now|ongoing|today|date)"
_SINGLE_DATE_PAT = (
    r"(?:(?:"
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
    r"aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?|"
    r"spring|summer|fall|autumn|winter)\.?\s+['’]?\d{2,4}"
    r")|(?:\d{1,2}/\d{4})|(?:\d{4}-\d{1,2}(?:-\d{1,2})?)|(?:\b(?:19|20)\d{2}\b))"
)
_DATE_RANGE_RE = re.compile(
    rf"(?P<start>{_SINGLE_DATE_PAT})\s*(?:[-–—~]|to)\s*(?P<end>{_PRESENT_RE}|{_SINGLE_DATE_PAT})",
    re.I,
)
_SINGLE_DATE_RE = re.compile(_SINGLE_DATE_PAT, re.I)


def _normalize_year(y_str: str) -> Optional[int]:
    y_str = y_str.lstrip("'’")
    try:
        y = int(y_str)
    except ValueError:
        return None
    if y < 100:
        return 2000 + y if y <= 35 else 1900 + y
    if 1950 <= y <= 2099:
        return y
    return None


def parse_single_date(raw: str) -> Optional[str]:
    s = (raw or "").strip().rstrip(".,;")
    if not s:
        return None
    if re.fullmatch(_PRESENT_RE, s, re.I):
        return None
    # YYYY-MM or YYYY-MM-DD
    m = re.fullmatch(r"((?:19|20)\d{2})-(\d{1,2})(?:-(\d{1,2}))?", s)
    if m:
        yr, mo = int(m.group(1)), int(m.group(2))
        if 1 <= mo <= 12:
            return f"{yr:04d}-{mo:02d}-01"
    # MM/YYYY
    m = re.fullmatch(r"(\d{1,2})/((?:19|20)\d{2})", s)
    if m:
        mo, yr = int(m.group(1)), int(m.group(2))
        if 1 <= mo <= 12:
            return f"{yr:04d}-{mo:02d}-01"
    # Month YYYY or Season YYYY
    m = re.fullmatch(r"([A-Za-z]+)\.?\s+(['’]?\d{2,4})", s)
    if m:
        tok = m.group(1).lower()
        yr = _normalize_year(m.group(2))
        mo = _MONTHS.get(tok) or _SEASONS.get(tok)
        if yr and mo:
            return f"{yr:04d}-{mo:02d}-01"
    # YYYY only
    m = re.fullmatch(r"((?:19|20)\d{2})", s)
    if m:
        return f"{int(m.group(1)):04d}-01-01"
    return None


def parse_date_range(text: str) -> Tuple[Optional[str], Optional[str], bool, Optional[Tuple[int, int]]]:
    """Return ``(start_iso, end_iso, is_current, span)`` for the first date range found."""
    m = _DATE_RANGE_RE.search(text or "")
    if not m:
        return None, None, False, None
    start_raw, end_raw = m.group("start"), m.group("end")
    start_iso = parse_single_date(start_raw)
    if not start_iso:
        return None, None, False, None
    if re.fullmatch(_PRESENT_RE, end_raw.strip(), re.I):
        return start_iso, None, True, m.span()
    end_iso = parse_single_date(end_raw)
    return start_iso, end_iso, False, m.span()


# ── PDF extraction (stdlib only) ────────────────────────────────────────────
_PDF_OBJ_RE = re.compile(rb"(?:^|[\r\n\s])(\d+)\s+(\d+)\s+obj\b(.*?)endobj\b", re.S)
_STREAM_KW_RE = re.compile(rb"stream(?:\r\n|\n|\r)")
_REF_RE = re.compile(rb"(\d+)\s+\d+\s+R")


def _parse_pdf_objects(data: bytes) -> Dict[int, Tuple[bytes, Optional[bytes]]]:
    objs: Dict[int, Tuple[bytes, Optional[bytes]]] = {}
    for m in _PDF_OBJ_RE.finditer(data):
        obj_num = int(m.group(1))
        body = m.group(3)
        sm = _STREAM_KW_RE.search(body)
        if sm:
            dict_part = body[: sm.start()]
            s_start = sm.end()
            stream_data = _extract_stream_bytes(dict_part, body, s_start)
            objs[obj_num] = (dict_part, stream_data)
        else:
            objs[obj_num] = (body, None)
    return objs


def _extract_stream_bytes(dict_part: bytes, body: bytes, s_start: int) -> bytes:
    lm = re.search(rb"/Length\s+(\d+)(?!\s+\d+\s+R)", dict_part)
    if lm:
        length = int(lm.group(1))
        candidate = body[s_start : s_start + length]
        tail = body[s_start + length : s_start + length + 16]
        if len(candidate) == length and b"endstream" in tail:
            return candidate
    end_pos = body.rfind(b"endstream")
    if end_pos == -1 or end_pos < s_start:
        return b""
    raw = body[s_start:end_pos]
    if raw.endswith(b"\r\n"):
        raw = raw[:-2]
    elif raw.endswith((b"\n", b"\r")):
        raw = raw[:-1]
    return raw


def _decode_pdf_stream(dict_part: bytes, raw: bytes) -> bytes:
    if not raw:
        return b""
    filters: List[bytes] = []
    fm_arr = re.search(rb"/Filter\s*\[([^\]]*)\]", dict_part)
    if fm_arr:
        filters = re.findall(rb"/([A-Za-z0-9]+)", fm_arr.group(1))
    else:
        fm = re.search(rb"/Filter\s*/([A-Za-z0-9]+)", dict_part)
        if fm:
            filters = [fm.group(1)]
    out = raw
    for flt in filters:
        if flt in (b"FlateDecode", b"Fl"):
            try:
                out = zlib.decompress(out)
            except zlib.error:
                try:
                    out = zlib.decompress(out, -zlib.MAX_WBITS)
                except zlib.error:
                    try:
                        # Strip occasional trailing garbage
                        out = zlib.decompress(out.strip())
                    except zlib.error:
                        return b""
        elif flt in (b"ASCIIHexDecode", b"AHx"):
            cleaned = re.sub(rb"[^0-9A-Fa-f]", b"", out.split(b">", 1)[0])
            if len(cleaned) % 2:
                cleaned += b"0"
            try:
                out = bytes.fromhex(cleaned.decode("ascii"))
            except ValueError:
                return b""
        elif flt in (b"ASCII85Decode", b"A85"):
            try:
                src = out.split(b"~>", 1)[0]
                out = base64.a85decode(src, adobe=False)
            except Exception:
                return b""
        else:
            # Unsupported filter (e.g. DCTDecode image)
            return b""
    return out


def _hex_to_bytes(hex_bytes: bytes) -> bytes:
    cleaned = re.sub(rb"[^0-9A-Fa-f]", b"", hex_bytes)
    if len(cleaned) % 2:
        cleaned += b"0"
    try:
        return bytes.fromhex(cleaned.decode("ascii"))
    except ValueError:
        return b""


def _decode_cmap_target(raw: bytes) -> str:
    if not raw:
        return ""
    if len(raw) >= 2 and len(raw) % 2 == 0:
        try:
            return raw.decode("utf-16-be")
        except UnicodeDecodeError:
            pass
    try:
        return raw.decode("latin-1")
    except Exception:
        return ""


def _parse_tounicode_cmap(cmap_bytes: bytes) -> Dict[bytes, str]:
    mapping: Dict[bytes, str] = {}
    for block in re.finditer(rb"beginbfchar\s*(.*?)\s*endbfchar", cmap_bytes, re.S):
        pairs = re.findall(rb"<([0-9A-Fa-f\s]+)>\s*<([0-9A-Fa-f\s]+)>", block.group(1))
        for src_h, dst_h in pairs:
            src_b = _hex_to_bytes(src_h)
            dst_s = _decode_cmap_target(_hex_to_bytes(dst_h))
            if src_b:
                mapping[src_b] = dst_s
    for block in re.finditer(rb"beginbfrange\s*(.*?)\s*endbfrange", cmap_bytes, re.S):
        body = block.group(1)
        # Form 1: <start> <end> <dst_start>
        for m in re.finditer(rb"<([0-9A-Fa-f\s]+)>\s*<([0-9A-Fa-f\s]+)>\s*<([0-9A-Fa-f\s]+)>", body):
            start_b = _hex_to_bytes(m.group(1))
            end_b = _hex_to_bytes(m.group(2))
            dst_b = _hex_to_bytes(m.group(3))
            if not (start_b and end_b and dst_b) or len(start_b) != len(end_b):
                continue
            width = len(start_b)
            s_val = int.from_bytes(start_b, "big")
            e_val = int.from_bytes(end_b, "big")
            if e_val - s_val > 4096:
                continue
            dst_int = int.from_bytes(dst_b, "big")
            dst_width = len(dst_b)
            for offset in range(e_val - s_val + 1):
                src_key = (s_val + offset).to_bytes(width, "big")
                try:
                    cur_dst = (dst_int + offset).to_bytes(dst_width, "big")
                except OverflowError:
                    break
                mapping[src_key] = _decode_cmap_target(cur_dst)
        # Form 2: <start> <end> [<d1> <d2> ...]
        for m in re.finditer(rb"<([0-9A-Fa-f\s]+)>\s*<([0-9A-Fa-f\s]+)>\s*\[(.*?)\]", body, re.S):
            start_b = _hex_to_bytes(m.group(1))
            end_b = _hex_to_bytes(m.group(2))
            arr = re.findall(rb"<([0-9A-Fa-f\s]+)>", m.group(3))
            if not (start_b and end_b) or len(start_b) != len(end_b):
                continue
            width = len(start_b)
            s_val = int.from_bytes(start_b, "big")
            for idx, dh in enumerate(arr):
                if s_val + idx > int.from_bytes(end_b, "big"):
                    break
                src_key = (s_val + idx).to_bytes(width, "big")
                mapping[src_key] = _decode_cmap_target(_hex_to_bytes(dh))
    return mapping


def _decode_pdf_bytes_with_cmap(raw: bytes, cmap: Optional[Dict[bytes, str]]) -> str:
    if not raw:
        return ""
    if cmap:
        key_lens = sorted({len(k) for k in cmap}, reverse=True)
        out: List[str] = []
        i = 0
        n = len(raw)
        while i < n:
            matched = False
            for kl in key_lens:
                chunk = raw[i : i + kl]
                if len(chunk) == kl and chunk in cmap:
                    out.append(cmap[chunk])
                    i += kl
                    matched = True
                    break
            if not matched:
                if raw[i : i + 2].startswith(b"\x00") and i + 1 < n:
                    out.append(chr(raw[i + 1]))
                    i += 2
                else:
                    out.append(bytes([raw[i]]).decode("cp1252", "replace"))
                    i += 1
        return "".join(out)
    if raw.startswith(b"\xfe\xff"):
        return raw[2:].decode("utf-16-be", "replace")
    try:
        return raw.decode("cp1252")
    except UnicodeDecodeError:
        return raw.decode("latin-1", "replace")


def _read_pdf_literal_string(buf: bytes, pos: int) -> Tuple[bytes, int]:
    """Read a PDF literal string starting right after ``(``."""
    out = bytearray()
    depth = 1
    n = len(buf)
    while pos < n and depth > 0:
        b = buf[pos]
        if b == ord("\\"):
            pos += 1
            if pos >= n:
                break
            esc = buf[pos]
            if esc == ord("n"):
                out.append(0x0A)
            elif esc == ord("r"):
                out.append(0x0D)
            elif esc == ord("t"):
                out.append(0x09)
            elif esc == ord("b"):
                out.append(0x08)
            elif esc == ord("f"):
                out.append(0x0C)
            elif esc in (ord("("), ord(")"), ord("\\")):
                out.append(esc)
            elif esc in (0x0A, 0x0D):
                if esc == 0x0D and pos + 1 < n and buf[pos + 1] == 0x0A:
                    pos += 1
            elif ord("0") <= esc <= ord("7"):
                oct_digits = bytes([esc])
                for _ in range(2):
                    if pos + 1 < n and ord("0") <= buf[pos + 1] <= ord("7"):
                        pos += 1
                        oct_digits += bytes([buf[pos]])
                    else:
                        break
                out.append(int(oct_digits, 8) & 0xFF)
            else:
                out.append(esc)
            pos += 1
        elif b == ord("("):
            depth += 1
            out.append(b)
            pos += 1
        elif b == ord(")"):
            depth -= 1
            if depth > 0:
                out.append(b)
            pos += 1
        else:
            out.append(b)
            pos += 1
    return bytes(out), pos


def _tokenize_pdf_content(buf: bytes) -> List[Tuple[str, Any]]:
    tokens: List[Tuple[str, Any]] = []
    i = 0
    n = len(buf)
    ws = b" \t\r\n\f\x00"
    delims = b"()<>[]{}/%"
    while i < n:
        b = buf[i]
        if b in ws:
            i += 1
            continue
        if b == ord("%"):
            while i < n and buf[i] not in (0x0A, 0x0D):
                i += 1
            continue
        if b == ord("("):
            s, i = _read_pdf_literal_string(buf, i + 1)
            tokens.append(("str", s))
            continue
        if b == ord("<"):
            if i + 1 < n and buf[i + 1] == ord("<"):
                tokens.append(("dict_open", b"<<"))
                i += 2
                continue
            end = buf.find(b">", i + 1)
            if end == -1:
                break
            tokens.append(("hex", _hex_to_bytes(buf[i + 1 : end])))
            i = end + 1
            continue
        if b == ord(">") and i + 1 < n and buf[i + 1] == ord(">"):
            tokens.append(("dict_close", b">>"))
            i += 2
            continue
        if b == ord("["):
            tokens.append(("arr_open", b"["))
            i += 1
            continue
        if b == ord("]"):
            tokens.append(("arr_close", b"]"))
            i += 1
            continue
        if b == ord("/"):
            j = i + 1
            while j < n and buf[j] not in ws and buf[j] not in delims:
                j += 1
            tokens.append(("name", buf[i + 1 : j].decode("latin-1")))
            i = j
            continue
        j = i
        while j < n and buf[j] not in ws and buf[j] not in delims:
            j += 1
        word = buf[i:j].decode("latin-1")
        i = j if j > i else i + 1
        try:
            tokens.append(("num", float(word)))
        except ValueError:
            tokens.append(("op", word))
    return tokens


def _extract_text_from_content_stream(
    content: bytes, font_cmaps: Dict[str, Dict[bytes, str]], fallback_cmap: Optional[Dict[bytes, str]]
) -> str:
    tokens = _tokenize_pdf_content(content)
    pieces: List[str] = []
    operands: List[Tuple[str, Any]] = []
    in_array = False
    array_items: List[Tuple[str, Any]] = []
    active_font: Optional[str] = None
    active_cmap: Optional[Dict[bytes, str]] = fallback_cmap
    in_text = False
    last_y: Optional[float] = None
    last_x: Optional[float] = None
    cur_y: Optional[float] = None
    cur_x: Optional[float] = None
    font_size: float = 10.0

    def _emit_newline() -> None:
        if pieces and not pieces[-1].endswith("\n"):
            pieces.append("\n")

    def _emit_space() -> None:
        if pieces and not pieces[-1].endswith((" ", "\n", "\t")):
            pieces.append(" ")

    def _decode_tok(tok: Tuple[str, Any]) -> str:
        if tok[0] in ("str", "hex"):
            return _decode_pdf_bytes_with_cmap(tok[1], active_cmap)
        return ""

    for kind, val in tokens:
        if kind == "arr_open":
            in_array = True
            array_items = []
            continue
        if kind == "arr_close":
            in_array = False
            operands.append(("arr", array_items))
            continue
        if in_array:
            array_items.append((kind, val))
            continue
        if kind != "op":
            operands.append((kind, val))
            continue

        op = val
        if op == "BT":
            in_text = True
            last_y = cur_y = None
            last_x = cur_x = None
        elif op == "ET":
            if in_text:
                _emit_newline()
            in_text = False
            last_y = cur_y = None
            last_x = cur_x = None
        elif op == "Tf" and len(operands) >= 2:
            fname = operands[-2][1] if operands[-2][0] == "name" else None
            if operands[-1][0] == "num" and operands[-1][1] > 0:
                font_size = float(operands[-1][1])
            if fname:
                active_font = fname
                active_cmap = font_cmaps.get(fname) or fallback_cmap
        elif op == "Tm" and len(operands) >= 6:
            try:
                new_x = float(operands[-2][1])
                new_y = float(operands[-1][1])
                if last_y is not None and abs(new_y - last_y) > max(2.0, font_size * 0.25):
                    _emit_newline()
                elif last_x is not None and (new_x - last_x) > max(4.0, font_size * 0.35):
                    _emit_space()
                cur_x = last_x = new_x
                cur_y = last_y = new_y
            except (TypeError, ValueError):
                pass
        elif op in ("Td", "TD") and len(operands) >= 2:
            try:
                tx = float(operands[-2][1])
                ty = float(operands[-1][1])
                if abs(ty) > 1.5:
                    _emit_newline()
                    cur_y = (cur_y or 0.0) + ty
                    last_y = cur_y
                    cur_x = (cur_x or 0.0) + tx
                    last_x = cur_x
                elif tx > max(2.5, font_size * 0.2):
                    _emit_space()
                    cur_x = (cur_x or 0.0) + tx
                    last_x = cur_x
            except (TypeError, ValueError):
                pass
        elif op == "T*":
            _emit_newline()
        elif op == "Tj" and operands:
            txt = _decode_tok(operands[-1])
            if txt:
                pieces.append(txt)
        elif op == "TJ" and operands and operands[-1][0] == "arr":
            for item in operands[-1][1]:
                if item[0] in ("str", "hex"):
                    pieces.append(_decode_pdf_bytes_with_cmap(item[1], active_cmap))
                elif item[0] == "num" and float(item[1]) < -120:
                    _emit_space()
        elif op == "'" and operands:
            _emit_newline()
            txt = _decode_tok(operands[-1])
            if txt:
                pieces.append(txt)
        elif op == '"' and operands:
            _emit_newline()
            txt = _decode_tok(operands[-1])
            if txt:
                pieces.append(txt)
        operands.clear()
        _ = active_font
    return "".join(pieces)


def _extract_dict_font_cmaps(dict_part: bytes, objs: Dict[int, Tuple[bytes, Optional[bytes]]]) -> Dict[str, Dict[bytes, str]]:
    font_cmaps: Dict[str, Dict[bytes, str]] = {}
    font_dict_bytes = b""
    inline = re.search(rb"/Font\s*<<(.*?)>>", dict_part, re.S)
    if inline:
        font_dict_bytes = inline.group(1)
    else:
        fref = re.search(rb"/Font\s+(\d+)\s+\d+\s+R", dict_part)
        if fref:
            fo = objs.get(int(fref.group(1)))
            if fo:
                font_dict_bytes = fo[0]
    if not font_dict_bytes:
        return font_cmaps
    for m in re.finditer(rb"/([A-Za-z0-9._+-]+)\s+(\d+)\s+\d+\s+R", font_dict_bytes):
        fname = m.group(1).decode("latin-1")
        fobj = objs.get(int(m.group(2)))
        if not fobj:
            continue
        tu_ref = re.search(rb"/ToUnicode\s+(\d+)\s+\d+\s+R", fobj[0])
        if tu_ref:
            tu_obj = objs.get(int(tu_ref.group(1)))
            if tu_obj and tu_obj[1]:
                decoded = _decode_pdf_stream(tu_obj[0], tu_obj[1])
                if decoded:
                    cmap = _parse_tounicode_cmap(decoded)
                    if cmap:
                        font_cmaps[fname] = cmap
    return font_cmaps


def _collect_page_objs(objs: Dict[int, Tuple[bytes, Optional[bytes]]]) -> List[int]:
    pages_root = None
    for obj_id, (d, _) in objs.items():
        if re.search(rb"/Type\s*/Catalog\b", d):
            pref = re.search(rb"/Pages\s+(\d+)\s+\d+\s+R", d)
            if pref:
                pages_root = int(pref.group(1))
                break
    if pages_root is None:
        return []
    ordered: List[int] = []
    visited = set()

    def walk(oid: int) -> None:
        if oid in visited or oid not in objs:
            return
        visited.add(oid)
        d, _ = objs[oid]
        if re.search(rb"/Type\s*/Page\b(?!s)", d):
            ordered.append(oid)
            return
        kids_m = re.search(rb"/Kids\s*\[([^\]]*)\]", d)
        if kids_m:
            for ref in _REF_RE.findall(kids_m.group(1)):
                walk(int(ref))

    walk(pages_root)
    return ordered


def _extract_pdf_text(content: bytes) -> Tuple[str, List[str]]:
    warnings: List[str] = []
    objs = _parse_pdf_objects(content)

    # Collect all ToUnicode CMaps globally as fallback
    global_cmap: Dict[bytes, str] = {}
    for d, s in objs.values():
        if s and b"begincmap" in _decode_pdf_stream(d, s)[:400]:
            cmap = _parse_tounicode_cmap(_decode_pdf_stream(d, s))
            for k, v in cmap.items():
                global_cmap.setdefault(k, v)

    extracted_pages: List[str] = []
    page_ids = _collect_page_objs(objs)
    used_stream_ids = set()

    if page_ids:
        for pid in page_ids:
            pd, _ = objs[pid]
            res_dict = pd
            res_ref = re.search(rb"/Resources\s+(\d+)\s+\d+\s+R", pd)
            if res_ref and int(res_ref.group(1)) in objs:
                res_dict = objs[int(res_ref.group(1))][0]
            else:
                res_inline = re.search(rb"/Resources\s*<<(.*?)>>\s*(?:/[A-Z]|>>)", pd, re.S)
                if res_inline:
                    res_dict = res_inline.group(1)
            font_cmaps = _extract_dict_font_cmaps(res_dict, objs)
            content_ids: List[int] = []
            cm_arr = re.search(rb"/Contents\s*\[([^\]]*)\]", pd)
            if cm_arr:
                content_ids = [int(r) for r in _REF_RE.findall(cm_arr.group(1))]
            else:
                cm_ref = re.search(rb"/Contents\s+(\d+)\s+\d+\s+R", pd)
                if cm_ref:
                    content_ids = [int(cm_ref.group(1))]
            page_buf: List[str] = []
            for cid in content_ids:
                cobj = objs.get(cid)
                if not cobj or not cobj[1]:
                    continue
                used_stream_ids.add(cid)
                dec = _decode_pdf_stream(cobj[0], cobj[1])
                if dec and (b"BT" in dec or b"Tj" in dec or b"TJ" in dec):
                    txt = _extract_text_from_content_stream(dec, font_cmaps, global_cmap or None)
                    if txt.strip():
                        page_buf.append(txt)
            if page_buf:
                extracted_pages.append("\n".join(page_buf))

    # Fallback: scan any remaining streams (or raw stream/endstream when obj parsing missed)
    if not extracted_pages:
        fallback_cmaps = {}
        for oid, (d, s) in sorted(objs.items()):
            if oid in used_stream_ids or not s:
                continue
            if re.search(rb"/Subtype\s*/Image\b", d) or re.search(rb"/FontFile\d*\b", d) or re.search(rb"/Type\s*/Metadata\b", d):
                continue
            dec = _decode_pdf_stream(d, s)
            if not dec or b"begincmap" in dec[:400]:
                continue
            if b"BT" in dec and (b"Tj" in dec or b"TJ" in dec or b"'" in dec or b'"' in dec):
                txt = _extract_text_from_content_stream(dec, fallback_cmaps, global_cmap or None)
                if txt.strip():
                    extracted_pages.append(txt)

    if not extracted_pages:
        # Raw stream/endstream scan as last resort
        pos = 0
        while True:
            sm = _STREAM_KW_RE.search(content, pos)
            if not sm:
                break
            end = content.find(b"endstream", sm.end())
            if end == -1:
                break
            raw = content[sm.end() : end]
            if raw.endswith(b"\r\n"):
                raw = raw[:-2]
            elif raw.endswith((b"\n", b"\r")):
                raw = raw[:-1]
            dict_hint = content[max(0, sm.start() - 300) : sm.start()]
            dec = _decode_pdf_stream(dict_hint, raw) if b"/Filter" in dict_hint else raw
            if b"begincmap" in dec[:400]:
                global_cmap.update(_parse_tounicode_cmap(dec))
            elif b"BT" in dec and (b"Tj" in dec or b"TJ" in dec):
                txt = _extract_text_from_content_stream(dec, {}, global_cmap or None)
                if txt.strip():
                    extracted_pages.append(txt)
            pos = end + 9

    text = "\n\n".join(extracted_pages)
    text = _clean_text(text)
    if len(text.strip()) < 20:
        warnings.append("Little or no selectable text could be extracted from this PDF. If it is a scanned image, please upload a text-based PDF, DOCX, or paste your resume text.")
    return text, warnings


# ── DOCX extraction (stdlib zipfile + xml) ──────────────────────────────────
def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _extract_docx_paragraph(elem: ET.Element) -> str:
    parts: List[str] = []
    for node in elem.iter():
        t = _local_tag(node.tag)
        if t == "t" and node.text:
            parts.append(node.text)
        elif t == "tab":
            parts.append("\t")
        elif t in ("br", "cr"):
            parts.append("\n")
    return "".join(parts)


def _extract_docx_xml_blocks(xml_bytes: bytes) -> List[str]:
    root = ET.fromstring(xml_bytes)
    lines: List[str] = []
    body = None
    for child in root:
        if _local_tag(child.tag) == "body":
            body = child
            break
    container = body if body is not None else root
    for child in container:
        tag = _local_tag(child.tag)
        if tag == "p":
            txt = _extract_docx_paragraph(child)
            if txt.strip():
                lines.append(txt.rstrip())
        elif tag == "tbl":
            for tr in child:
                if _local_tag(tr.tag) != "tr":
                    continue
                cells: List[str] = []
                for tc in tr:
                    if _local_tag(tc.tag) != "tc":
                        continue
                    cell_parts = [
                        _extract_docx_paragraph(p).strip()
                        for p in tc
                        if _local_tag(p.tag) == "p"
                    ]
                    cell_txt = " ".join(c for c in cell_parts if c)
                    if cell_txt:
                        cells.append(cell_txt)
                if cells:
                    lines.append(" | ".join(cells))
    return lines


def _extract_docx_text(content: bytes) -> Tuple[str, List[str]]:
    warnings: List[str] = []
    try:
        zf = zipfile.ZipFile(io.BytesIO(content))
    except zipfile.BadZipFile:
        return "", ["The uploaded file is not a valid DOCX archive."]
    with zf:
        names = set(zf.namelist())
        if "word/document.xml" not in names:
            return "", ["DOCX archive is missing word/document.xml."]
        lines: List[str] = []
        for hdr in sorted(n for n in names if re.fullmatch(r"word/header\d*\.xml", n)):
            try:
                lines.extend(_extract_docx_xml_blocks(zf.read(hdr)))
            except ET.ParseError:
                continue
        try:
            lines.extend(_extract_docx_xml_blocks(zf.read("word/document.xml")))
        except ET.ParseError:
            warnings.append("Failed to parse DOCX document XML cleanly.")
    text = _clean_text("\n".join(lines))
    if not text.strip():
        warnings.append("No text found inside the DOCX file.")
    return text, warnings


# ── RTF & plain text extraction ─────────────────────────────────────────────
def _extract_rtf_text(content: bytes) -> Tuple[str, List[str]]:
    raw = content.decode("cp1252", "replace")
    skip_dests = {"fonttbl", "colortbl", "stylesheet", "info", "pict", "object", "datastore", "themedata", "colorschememapping"}
    out: List[str] = []
    stack: List[Tuple[bool, int]] = []  # (skip, uc_skip)
    skip = False
    uc_skip = 1
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if ch == "{":
            stack.append((skip, uc_skip))
            i += 1
        elif ch == "}":
            if stack:
                skip, uc_skip = stack.pop()
            i += 1
        elif ch == "\\":
            i += 1
            if i >= n:
                break
            nxt = raw[i]
            if nxt in ("\\", "{", "}"):
                if not skip:
                    out.append(nxt)
                i += 1
            elif nxt == "*":
                skip = True
                i += 1
            elif nxt == "'":
                hx = raw[i + 1 : i + 3]
                if not skip and len(hx) == 2:
                    try:
                        out.append(bytes.fromhex(hx).decode("cp1252", "replace"))
                    except ValueError:
                        pass
                i += 3
            elif nxt in ("\n", "\r"):
                if not skip:
                    out.append("\n")
                i += 1
            elif nxt == "~":
                if not skip:
                    out.append(" ")
                i += 1
            elif nxt.isalpha():
                j = i
                while j < n and raw[j].isalpha():
                    j += 1
                word = raw[i:j]
                k = j
                if k < n and raw[k] == "-":
                    k += 1
                while k < n and raw[k].isdigit():
                    k += 1
                param = raw[j:k]
                i = k
                if i < n and raw[i] == " ":
                    i += 1
                if word in skip_dests:
                    skip = True
                elif word == "uc" and param:
                    try:
                        uc_skip = max(0, int(param))
                    except ValueError:
                        pass
                elif word == "u" and param:
                    try:
                        code = int(param)
                        if code < 0:
                            code += 65536
                        if not skip:
                            out.append(chr(code))
                        # Skip replacement chars
                        i += uc_skip
                    except ValueError:
                        pass
                elif not skip:
                    if word in ("par", "line", "pard", "sect", "row"):
                        out.append("\n")
                    elif word == "tab":
                        out.append("\t")
                    elif word == "cell":
                        out.append(" | ")
                    elif word in ("endash",):
                        out.append("–")
                    elif word in ("emdash",):
                        out.append("—")
                    elif word in ("bullet",):
                        out.append("•")
                    elif word in ("lquote", "rquote"):
                        out.append("'")
                    elif word in ("ldblquote", "rdblquote"):
                        out.append('"')
            else:
                i += 1
        elif ch in ("\r", "\n"):
            i += 1
        else:
            if not skip:
                out.append(ch)
            i += 1
    return _clean_text("".join(out)), []


def _decode_plain_bytes(content: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return content.decode(enc)
        except UnicodeDecodeError:
            continue
    return content.decode("utf-8", "replace")


def _clean_text(text: str) -> str:
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_text(content: bytes, filename: str, content_type: str = "") -> Tuple[str, List[str]]:
    """Extract plain text and warnings from PDF, DOCX, TXT, MD, or RTF bytes."""
    if not content:
        return "", ["Uploaded file is empty."]
    name = (filename or "").lower()
    ctype = (content_type or "").lower()
    if name.endswith(".pdf") or ctype == "application/pdf" or content[:5] == b"%PDF-":
        return _extract_pdf_text(content)
    if (
        name.endswith(".docx")
        or ctype == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        or (content[:2] == b"PK" and not name.endswith((".txt", ".md", ".rtf")))
    ):
        return _extract_docx_text(content)
    if name.endswith(".rtf") or ctype == "application/rtf" or content[:5] == b"{\\rtf":
        return _extract_rtf_text(content)
    return _clean_text(_decode_plain_bytes(content)), []


# ── Heuristic parser ────────────────────────────────────────────────────────
_SECTION_ALIASES: Dict[str, Tuple[str, ...]] = {
    "summary": (
        "summary", "professional summary", "executive summary", "career summary",
        "profile", "about", "about me", "objective", "career objective", "overview",
    ),
    "experience": (
        "experience", "work experience", "professional experience", "employment",
        "employment history", "work history", "career history", "relevant experience",
        "positions held",
    ),
    "education": (
        "education", "academic background", "academics", "qualifications",
        "education & training", "academic history",
    ),
    "skills": (
        "skills", "technical skills", "core skills", "key skills", "competencies",
        "core competencies", "technologies", "tech stack", "technical stack",
        "skills & tools", "tools & technologies", "skills and technologies",
        "areas of expertise",
    ),
    "projects": (
        "projects", "selected projects", "personal projects", "notable projects",
        "key projects", "open source", "open-source projects", "side projects",
    ),
    "certifications": (
        "certifications", "certificates", "licenses", "licenses & certifications",
        "licenses and certifications", "credentials", "awards & certifications",
        "certifications & awards",
    ),
    "languages": (
        "languages", "spoken languages", "language proficiency",
    ),
}
_HEADER_TO_SECTION: Dict[str, str] = {
    alias: sec for sec, aliases in _SECTION_ALIASES.items() for alias in aliases
}

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+\d{1,3}[\s.\-]?)?(?:\(\d{2,5}\)|\d{2,5})(?:[\s.\-]\d{2,6}){1,3}(?:\s*(?:x|ext\.?)\s*\d+)?(?!\d)"
)
_LINKEDIN_RE = re.compile(r"(?:https?://)?(?:www\.)?linkedin\.com/in/[A-Za-z0-9_\-%/]+", re.I)
_GITHUB_RE = re.compile(r"(?:https?://)?(?:www\.)?github\.com/[A-Za-z0-9_\-]+", re.I)
_URL_RE = re.compile(r"(?:https?://[^\s|,;)>]+|(?:www\.)[A-Za-z0-9\-]+\.[A-Za-z]{2,}[^\s|,;)>]*)")
_BARE_DOMAIN_RE = re.compile(
    r"(?<![@\w./\-])(?:[A-Za-z0-9](?:[A-Za-z0-9\-]{0,61}[A-Za-z0-9])?\.)+"
    r"(?:com|dev|io|net|org|app|co|me|ai|tech|xyz|info|uk|de|ca|au|bd|in|eu|software|cloud|site|online|pro|design|studio|blog)"
    r"(?:/[^\s|,;)>]*)?(?![\w@])",
    re.I,
)
_BULLET_RE = re.compile(r"^\s*(?:[•·▪◦▸‣*\-–—+]|\d+[.)])\s+(.*)$")
_STANDALONE_BULLET_RE = re.compile(r"^[•·▪◦▸‣*\-–—]$")
_STANDALONE_SEP_RE = re.compile(r"^[|·•]+$")
_PAGE_FOOTER_RE = re.compile(r"^page\s+\d+(?:\s*(?:of|/)\s*\d+)?$", re.I)
_DEGREE_RE = re.compile(
    r"\b(?:b\.?\s?s\.?|b\.?\s?sc\.?|b\.?\s?a\.?|b\.?\s?b\.?\s?a\.?|b\.?\s?com\.?|b\.?\s?c\.?\s?a\.?|"
    r"b\.?\s?eng\.?|b\.?\s?tech\.?|m\.?\s?s\.?|m\.?\s?sc\.?|m\.?\s?a\.?|m\.?\s?eng\.?|m\.?\s?tech\.?|"
    r"m\.?\s?b\.?\s?a\.?|m\.?\s?c\.?\s?a\.?|m\.?\s?com\.?|ll\.?\s?[bm]\.?|j\.?\s?d\.?|m\.?\s?d\.?|"
    r"h\.?\s?s\.?\s?c\.?|s\.?\s?s\.?\s?c\.?|ph\.?\s?d\.?|doctorate|bachelor(?:'s)?|master(?:'s)?|"
    r"associate(?:'s)?|diploma|ged)\b",
    re.I,
)
_EDU_STATUS_RE = re.compile(
    r"^(?:currently\s+pursuing|pursuing|in\s+progress|ongoing|"
    r"expected(?:\s+(?:graduation\s+)?(?:[a-z]+\.?\s+)?\d{4})?|present|graduating(?:\s+\d{4})?)$",
    re.I,
)
_INSTITUTION_RE = re.compile(r"\b(?:university|college|institute|school|academy|polytechnic|bootcamp)\b", re.I)
_GPA_RE = re.compile(r"\b(?:c?gpa|grade|score)\s*[:\-]?\s*([0-4]\.\d{1,2}(?:\s*/\s*(?:4\.0|5\.0|10\.0))?|[A-F][+-]?|First\s+Class|\d{2,3}%)", re.I)
_GROUP_CAT_HINTS = {
    "language": "language", "programming": "language",
    "framework": "framework", "librar": "framework",
    "backend": "framework", "frontend": "framework", "mobile": "framework",
    "api": "technical",
    "database": "database", "data store": "database", "messaging": "database", "storage": "database",
    "cloud": "cloud", "devops": "cloud", "infrastructure": "cloud", "system": "cloud",
    "tool": "tool", "platform": "tool", "ai": "tool",
    "soft": "soft", "interpersonal": "soft", "leadership": "soft",
    "domain": "domain", "methodolog": "domain", "method": "domain",
}


def _preprocess_lines(lines: List[str]) -> List[str]:
    """Strip PDF running footers/separators and re-attach standalone bullet glyphs."""
    raw = [ln.strip() for ln in lines]
    first_name = ""
    for s in raw:
        if s:
            if _looks_like_name(s):
                first_name = s
            break

    counts: Dict[str, int] = {}
    for s in raw:
        if s:
            counts[s] = counts.get(s, 0) + 1

    drop_indices = set()
    name_footer_re = re.compile(rf"^{re.escape(first_name)}\s*[-–—|]\s*.+$", re.I) if first_name else None
    for idx, s in enumerate(raw):
        if not s:
            continue
        if _PAGE_FOOTER_RE.match(s):
            drop_indices.add(idx)
            # Also drop an immediately preceding running footer line if repeated or "<Name> - <Title>".
            prev = idx - 1
            while prev >= 0 and not raw[prev]:
                prev -= 1
            if prev >= 0:
                ps = raw[prev]
                if counts.get(ps, 0) >= 2 or (name_footer_re and name_footer_re.match(ps)):
                    drop_indices.add(prev)

    cleaned: List[str] = []
    i = 0
    while i < len(raw):
        if i in drop_indices:
            i += 1
            continue
        s = raw[i]
        if not s:
            if cleaned and cleaned[-1] != "":
                cleaned.append("")
            i += 1
            continue
        if _STANDALONE_BULLET_RE.match(s):
            j = i + 1
            while j < len(raw) and (j in drop_indices or not raw[j]):
                j += 1
            if j < len(raw) and not _STANDALONE_SEP_RE.match(raw[j]) and not _match_section_header(raw[j]):
                cleaned.append(f"• {raw[j]}")
                i = j + 1
                continue
            i += 1
            continue
        if _STANDALONE_SEP_RE.match(s):
            i += 1
            continue
        cleaned.append(s)
        i += 1
    return cleaned


def _match_section_header(line: str, current_section: Optional[str] = None) -> Optional[str]:
    stripped = line.strip()
    if current_section == "skills" and stripped.endswith(":"):
        # Inside TECHNICAL SKILLS, sub-labels like "Languages:" are categories, not a new section.
        return None
    clean = re.sub(r"^[#*\-=_\s•·|]+|[#*\-=_\s:•·|]+$", "", stripped)
    if not clean or len(clean) > 48:
        return None
    low = re.sub(r"\s+", " ", clean.lower())
    return _HEADER_TO_SECTION.get(low)


def _norm_url(url: str) -> str:
    u = (url or "").strip().rstrip(".,;)")
    if not u:
        return ""
    if not re.match(r"^https?://", u, re.I):
        return "https://" + u
    return u


_NON_URL_TECH_NAMES = {
    "asp.net", "vb.net", "ado.net", "ml.net", "json.net", "blazor.net", "fsharp.net",
    "socket.io", "deno.dev", "next.dev", "bun.sh",
}


def _looks_like_bare_url(line: str) -> bool:
    s = line.strip()
    if not s or " " in s or "@" in s:
        return False
    if s.lower() in _NON_URL_TECH_NAMES:
        return False
    if re.match(r"^https?://\S+$", s, re.I) or re.match(r"^www\.\S+$", s, re.I):
        return True
    return bool(_BARE_DOMAIN_RE.fullmatch(s))


def _looks_like_name(line: str) -> bool:
    s = line.strip()
    if not s or len(s) > 60:
        return False
    if "@" in s or "http" in s.lower() or "www." in s.lower():
        return False
    if re.search(r"\d", s):
        return False
    words = s.split()
    if not (1 <= len(words) <= 5):
        return False
    return all(re.fullmatch(r"[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ'.\-]*", w) for w in words)


def _looks_like_location(part: str) -> bool:
    s = part.strip()
    if not s or len(s) > 75 or "@" in s or "http" in s.lower():
        return False
    # Strip trailing parenthetical such as "(Open to Remote)" or "(Hybrid)" before testing city/country.
    core = re.sub(r"\s*\([^)]{1,32}\)\s*$", "", s).strip()
    if re.search(r"\bremote\b", s, re.I) and len(s.split()) <= 6:
        return True
    if core and re.fullmatch(r"[A-Za-z][A-Za-z .'\-]+,\s*[A-Za-z]{2,}(?:\s+[A-Za-z]+)?", core):
        return True
    return False


def _empty_parsed() -> Dict[str, Any]:
    return {
        "full_name": "",
        "headline": "",
        "email": "",
        "phone": "",
        "location": "",
        "website": "",
        "linkedin_url": "",
        "github_url": "",
        "portfolio_url": "",
        "summary": "",
        "years_experience": None,
        "experiences": [],
        "educations": [],
        "skills": [],
        "projects": [],
        "certifications": [],
        "languages": [],
    }


def _split_sections(lines: List[str]) -> Tuple[List[str], Dict[str, List[str]]]:
    header_lines: List[str] = []
    sections: Dict[str, List[str]] = {}
    current: Optional[str] = None
    for raw in lines:
        line = raw.strip()
        if not line:
            if current is not None:
                sections[current].append("")
            continue
        sec = _match_section_header(line, current_section=current)
        if sec:
            current = sec
            sections.setdefault(sec, [])
            continue
        if current is None:
            header_lines.append(line)
        else:
            sections[current].append(line)
    return header_lines, sections


def _find_phone(text: str) -> str:
    for m in _PHONE_RE.finditer(text):
        cand = m.group(0).strip()
        digits = re.sub(r"\D", "", cand)
        if not (7 <= len(digits) <= 15):
            continue
        if re.fullmatch(r"(?:19|20)\d{2}[\s.\-–—]+(?:19|20)\d{2}", cand):
            continue
        return cand
    return ""


def _parse_header(lines: List[str], parsed: Dict[str, Any]) -> None:
    scan_lines = [ln for ln in lines[:25] if ln.strip() and not _STANDALONE_SEP_RE.match(ln.strip())]
    joined = "\n".join(scan_lines)
    em = _EMAIL_RE.search(joined)
    if em:
        parsed["email"] = em.group(0).lower()
    phone = _find_phone(joined)
    if phone:
        parsed["phone"] = phone
    li = _LINKEDIN_RE.search(joined)
    if li:
        parsed["linkedin_url"] = _norm_url(li.group(0))
    gh = _GITHUB_RE.search(joined)
    if gh:
        parsed["github_url"] = _norm_url(gh.group(0))

    email_domains = {m.group(0).split("@", 1)[1].lower() for m in _EMAIL_RE.finditer(joined)}
    seen_urls = set()
    for regex in (_URL_RE, _BARE_DOMAIN_RE):
        for um in regex.finditer(joined):
            raw_u = um.group(0).strip().rstrip(".,;)")
            if "@" in raw_u:
                continue
            low_raw = raw_u.lower()
            if "linkedin.com" in low_raw or "github.com" in low_raw:
                continue
            if low_raw in email_domains or low_raw in _NON_URL_TECH_NAMES:
                continue
            if regex is _BARE_DOMAIN_RE and "/" not in raw_u and raw_u.isupper():
                continue
            u = _norm_url(raw_u)
            if u.lower() in seen_urls:
                continue
            seen_urls.add(u.lower())
            if not parsed["website"]:
                parsed["website"] = u
            elif not parsed["portfolio_url"]:
                parsed["portfolio_url"] = u

    for line in scan_lines:
        if not parsed["full_name"] and _looks_like_name(line):
            parsed["full_name"] = re.sub(r"\s+", " ", line).strip()
            continue
        parts = [p.strip() for p in re.split(r"[|•·]", line) if p.strip()]
        has_contact = bool(
            _EMAIL_RE.search(line)
            or _find_phone(line)
            or _LINKEDIN_RE.search(line)
            or _GITHUB_RE.search(line)
            or _URL_RE.search(line)
            or _looks_like_bare_url(line)
        )
        if has_contact:
            for p in parts:
                if not parsed["location"] and _looks_like_location(p):
                    parsed["location"] = p
            continue
        if parsed["full_name"] and not parsed["headline"]:
            if _looks_like_location(line):
                if not parsed["location"]:
                    parsed["location"] = line
            elif 2 <= len(line) <= 120:
                parsed["headline"] = line
        elif not parsed["location"] and _looks_like_location(line):
            parsed["location"] = line


def _split_title_company(line: str) -> Tuple[str, str, str]:
    """Best-effort split of a role line into ``(title, company, location)``."""
    s = line.strip(" |—–-,")
    loc = ""
    if " | " in s:
        parts = [p.strip() for p in s.split("|") if p.strip()]
        kept = []
        for p in parts:
            if not loc and _looks_like_location(p) and len(parts) >= 2:
                loc = p
            else:
                kept.append(p)
        if len(kept) >= 2:
            return kept[0], kept[1], loc
        if len(kept) == 1:
            return kept[0], "", loc
    m = re.match(r"^(.+?)\s+at\s+(.+)$", s, re.I)
    if m:
        return m.group(1).strip(), m.group(2).strip(), loc
    for sep in (" — ", " – ", " - ", " —", "— ", " –", "– "):
        if sep in s:
            left, right = s.split(sep, 1)
            right = right.strip()
            if " | " in right:
                rparts = [p.strip() for p in right.split("|") if p.strip()]
                right = rparts[0]
                if len(rparts) > 1 and _looks_like_location(rparts[1]):
                    loc = rparts[1]
            return left.strip(), right, loc
    if "," in s:
        parts = [p.strip() for p in s.split(",") if p.strip()]
        if len(parts) >= 2 and _looks_like_location(",".join(parts[-2:])):
            loc = ", ".join(parts[-2:])
            return parts[0], "", loc
    return s, "", loc


def _parse_experiences(lines: List[str]) -> List[Dict[str, Any]]:
    non_empty = [ln.strip() for ln in lines if ln.strip()]
    if not non_empty:
        return []
    entries: List[Dict[str, Any]] = []
    cur: Optional[Dict[str, Any]] = None
    prev_header_candidate: Optional[str] = None

    def _flush() -> None:
        nonlocal cur
        if cur:
            all_txt = " ".join([cur["title"], cur["company"], cur["description"], *cur["highlights"]])
            cur["technologies"] = keywords.extract_keywords(all_txt, limit=15)
            cur["highlights"] = [h for h in cur["highlights"] if h]
            cur["description"] = cur["description"].strip()
            if cur["company"] or cur["title"]:
                entries.append(cur)
        cur = None

    i = 0
    while i < len(non_empty):
        line = non_empty[i]
        bm = _BULLET_RE.match(line)
        if bm and not _DATE_RANGE_RE.search(bm.group(1)):
            if cur is None:
                cur = {
                    "company": prev_header_candidate or "",
                    "title": "",
                    "location": "",
                    "start_date": None,
                    "end_date": None,
                    "is_current": False,
                    "description": "",
                    "highlights": [],
                    "technologies": [],
                }
                prev_header_candidate = None
            cur["highlights"].append(bm.group(1).strip())
            i += 1
            continue

        start, end, is_cur, span = parse_date_range(line)
        if start and span:
            before = line[: span[0]].strip(" |—–-,()[]")
            after = line[span[1] :].strip(" |—–-,()[]")
            rem = " | ".join(p for p in (before, after) if p)

            new_title = new_company = new_loc = ""
            if prev_header_candidate and (not rem or _looks_like_location(rem)):
                new_title, new_company, new_loc = _split_title_company(prev_header_candidate)
                if rem and _looks_like_location(rem) and not new_loc:
                    new_loc = rem
                prev_header_candidate = None
            elif prev_header_candidate and cur is not None and not cur["highlights"] and not cur["description"] and not cur["start_date"]:
                new_title, new_company, new_loc = _split_title_company(prev_header_candidate)
                t2, c2, l2 = _split_title_company(rem)
                if not new_company:
                    new_company = t2
                if not new_loc:
                    new_loc = l2 or (c2 if _looks_like_location(c2) else "")
                prev_header_candidate = None
            else:
                if prev_header_candidate:
                    if cur and (cur["start_date"] or cur["highlights"]):
                        _flush()
                    if rem and not _looks_like_location(rem):
                        if any(sep in prev_header_candidate for sep in (" | ", " — ", " – ", " - ", " at ")):
                            new_title, new_company, new_loc = _split_title_company(prev_header_candidate)
                            if not new_loc and rem:
                                new_loc = rem
                        else:
                            new_title, new_company, new_loc = _split_title_company(rem)
                            if not new_company:
                                new_company = prev_header_candidate
                    else:
                        new_title, new_company, new_loc = _split_title_company(prev_header_candidate)
                        if rem and not new_loc:
                            new_loc = rem
                    prev_header_candidate = None
                else:
                    if rem:
                        new_title, new_company, new_loc = _split_title_company(rem)

            if cur is not None:
                _flush()
            cur = {
                "company": new_company,
                "title": new_title,
                "location": new_loc,
                "start_date": start,
                "end_date": end,
                "is_current": is_cur,
                "description": "",
                "highlights": [],
                "technologies": [],
            }
            i += 1
            continue

        if cur is None:
            if prev_header_candidate is not None:
                if i + 1 < len(non_empty) and parse_date_range(non_empty[i + 1])[0]:
                    t1, c1, l1 = _split_title_company(prev_header_candidate)
                    t2, c2, l2 = _split_title_company(line)
                    cur = {
                        "company": c1 or t2,
                        "title": t1,
                        "location": l1 or l2 or (c2 if _looks_like_location(c2) else ""),
                        "start_date": None,
                        "end_date": None,
                        "is_current": False,
                        "description": "",
                        "highlights": [],
                        "technologies": [],
                    }
                    prev_header_candidate = None
                else:
                    prev_header_candidate = f"{prev_header_candidate} | {line}"
            else:
                prev_header_candidate = line
        else:
            next_is_date = i + 1 < len(non_empty) and bool(parse_date_range(non_empty[i + 1])[0])
            looks_like_new_header = (
                not cur["highlights"]
                and len(line) < 70
                and not line.endswith(".")
            ) or (
                next_is_date and not line.endswith(".")
            )
            if next_is_date:
                prev_header_candidate = line
            elif not cur["company"] and looks_like_new_header:
                t2, c2, l2 = _split_title_company(line)
                cur["company"] = c2 or t2
                if l2 and not cur["location"]:
                    cur["location"] = l2
            elif not cur["location"] and not cur["highlights"] and _looks_like_location(line):
                cur["location"] = line
            elif cur["highlights"]:
                # Wrapped continuation of the current bullet highlight.
                cur["highlights"][-1] = (cur["highlights"][-1] + " " + line).strip()
            else:
                if line.endswith(".") or len(line) > 55:
                    cur["description"] = (cur["description"] + " " + line).strip()
                else:
                    prev_header_candidate = line
        i += 1

    _flush()
    return entries


def _parse_educations(lines: List[str]) -> List[Dict[str, Any]]:
    non_empty = [ln.strip() for ln in lines if ln.strip()]
    if not non_empty:
        return []
    entries: List[Dict[str, Any]] = []
    cur: Optional[Dict[str, Any]] = None

    def _flush() -> None:
        nonlocal cur
        if cur and (cur["institution"] or cur["degree"]):
            cur["description"] = cur["description"].strip()
            entries.append(cur)
        cur = None

    for line in non_empty:
        bm = _BULLET_RE.match(line)
        txt = bm.group(1).strip() if bm else line
        start, end, _, span = parse_date_range(txt)
        single_year = None
        if not start:
            ym = re.search(r"\b((?:19|20)\d{2})\b", txt)
            if ym:
                single_year = f"{ym.group(1)}-01-01"
        gpa_m = _GPA_RE.search(txt)
        grade = gpa_m.group(1).strip() if gpa_m else ""
        has_deg = bool(_DEGREE_RE.search(txt))
        has_inst = bool(_INSTITUTION_RE.search(txt))

        core = txt
        if span:
            core = (core[: span[0]] + " " + core[span[1] :]).strip(" |—–-,()")
        elif single_year:
            core = re.sub(r"\b(?:19|20)\d{2}\b", "", core).strip(" |—–-,()")
        if gpa_m:
            core = core.replace(gpa_m.group(0), "").strip(" |—–-,()")

        if has_deg or has_inst:
            if cur and (
                (has_inst and cur["institution"] and not (has_deg and not cur["degree"]))
                or (has_deg and cur["degree"] and not (has_inst and not cur["institution"]))
                or (has_inst and has_deg and (cur["institution"] or cur["degree"]))
            ):
                _flush()
            if cur is None:
                cur = {
                    "institution": "",
                    "degree": "",
                    "field_of_study": "",
                    "start_date": None,
                    "end_date": None,
                    "grade": "",
                    "description": "",
                }

            parts = [p.strip() for p in re.split(r"[|—–]", core) if p.strip()]
            for p in parts:
                if _DEGREE_RE.search(p) and not cur["degree"]:
                    fm = re.match(r"^(.+?)\s+(?:in|of)\s+(.+)$", p, re.I)
                    if fm and _DEGREE_RE.search(fm.group(1)):
                        cur["degree"] = fm.group(1).strip()
                        if not cur["field_of_study"]:
                            cur["field_of_study"] = fm.group(2).strip(" ,")
                    elif "," in p and _INSTITUTION_RE.search(p):
                        sub = [s.strip() for s in p.split(",") if s.strip()]
                        for sp in sub:
                            if _INSTITUTION_RE.search(sp) and not cur["institution"]:
                                cur["institution"] = sp
                            elif not cur["degree"]:
                                cur["degree"] = sp
                    else:
                        cur["degree"] = p
                elif _INSTITUTION_RE.search(p) and not cur["institution"]:
                    cur["institution"] = p
                elif not cur["institution"] and cur["degree"]:
                    cur["institution"] = p
                elif not cur["field_of_study"] and cur["degree"] and len(p) < 60:
                    cur["field_of_study"] = p
        elif cur is not None:
            if grade and not cur["grade"]:
                cur["grade"] = grade
            if core and _EDU_STATUS_RE.match(core):
                cur["description"] = (cur["description"] + " " + core).strip()
            elif core and _looks_like_location(core):
                pass
            elif not cur["institution"] and core and len(core) < 80:
                cur["institution"] = core

        if cur is not None:
            if start and not cur["start_date"]:
                cur["start_date"] = start
            if end and not cur["end_date"]:
                cur["end_date"] = end
            elif single_year and not cur["end_date"]:
                cur["end_date"] = single_year
            if grade and not cur["grade"]:
                cur["grade"] = grade

    _flush()
    return entries


def _guess_group_category(label: str) -> str:
    low = (label or "").lower()
    for needle, cat in _GROUP_CAT_HINTS.items():
        if needle in low:
            return cat
    return "technical"


def _parse_skills(lines: List[str], full_text: str) -> List[Dict[str, str]]:
    skills: List[Dict[str, str]] = []
    seen = set()

    def _add(name: str, fallback_cat: str = "technical") -> None:
        cleaned = name.lstrip(" •·▪◦-*:\t").rstrip(" •·▪◦-*:\t.")
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        if not cleaned or len(cleaned) > 56:
            return
        if cleaned.lower() in seen:
            return
        seen.add(cleaned.lower())
        cat = keywords.guess_category(cleaned, default=fallback_cat)
        skills.append({"name": cleaned, "category": cat})

    # Group lines under category labels so wrapped skill lines merge before splitting.
    groups: List[Tuple[str, bool, List[str]]] = []  # (fallback_cat, labeled, content_lines)
    active_cat = "technical"
    active_labeled = False
    buf: List[str] = []

    def _flush_group() -> None:
        nonlocal buf
        if buf:
            groups.append((active_cat, active_labeled, buf))
            buf = []

    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if ":" in line:
            label, rest = line.split(":", 1)
            if len(label.strip()) <= 40 and (not rest.strip() or not re.search(r"[,;|]", label)):
                _flush_group()
                active_cat = _guess_group_category(label)
                active_labeled = True
                if rest.strip():
                    buf.append(rest.strip())
                continue
        buf.append(line)
    _flush_group()

    for fallback, labeled, glines in groups:
        merged = ""
        for part in glines:
            if not merged:
                merged = part
            elif labeled or merged.endswith(("&", ",", "/", "-", "(")) or not re.search(r"[,;|•·]", part):
                merged = f"{merged} {part}"
            else:
                merged = f"{merged}, {part}"
        # Keep CI/CD, UI/UX, HTML/CSS intact when there are no spaces around slash.
        tokens = re.split(r"[,;|•·]|\s+/\s+", merged)
        for tok in tokens:
            _add(tok, fallback_cat=fallback)

    if not skills:
        for kw in keywords.extract_keywords(full_text, limit=30):
            _add(kw)
    return skills


def _parse_projects(lines: List[str]) -> List[Dict[str, Any]]:
    non_empty = [ln.strip() for ln in lines if ln.strip()]
    if not non_empty:
        return []
    projects: List[Dict[str, Any]] = []
    cur: Optional[Dict[str, Any]] = None
    in_bullet = False

    def _flush() -> None:
        nonlocal cur, in_bullet
        if cur and cur["name"]:
            if not cur["technologies"]:
                cur["technologies"] = keywords.extract_keywords(
                    " ".join([cur["name"], cur.get("role", ""), cur["description"]]), limit=12
                )
            cur["description"] = cur["description"].strip()
            projects.append(cur)
        cur = None
        in_bullet = False

    for idx, line in enumerate(non_empty):
        bm = _BULLET_RE.match(line)
        if bm and cur is not None:
            txt = bm.group(1).strip()
            cur["description"] = (cur["description"] + " " + txt).strip()
            in_bullet = True
            continue
        if re.match(r"^(?:tech(?:nologies)?|stack)\s*:", line, re.I) and cur is not None:
            rest = line.split(":", 1)[1]
            cur["technologies"] = [t.strip() for t in re.split(r"[,;|•·]", rest) if t.strip()]
            in_bullet = False
            continue
        if cur is not None and not cur["url"] and _looks_like_bare_url(line):
            cur["url"] = _norm_url(line)
            in_bullet = False
            continue

        nxt = non_empty[idx + 1] if idx + 1 < len(non_empty) else ""
        next_is_proj_meta = bool(nxt) and (
            _looks_like_bare_url(nxt)
            or bool(re.match(r"^(?:tech(?:nologies)?|stack)\s*:", nxt, re.I))
        )
        has_delim = (" | " in line or " — " in line or " – " in line)
        looks_like_cont = (
            in_bullet
            and not has_delim
            and not next_is_proj_meta
            and (line.endswith(".") or line[0].islower() or line[0] in ">),;")
        )
        starts_new = (
            cur is None
            or (has_delim and not looks_like_cont and not line.endswith("."))
            or (next_is_proj_meta and not looks_like_cont and not line.endswith("."))
            or (not in_bullet and not looks_like_cont and len(line) < 65 and not line.endswith(".") and cur is not None and bool(cur["description"]))
        )
        if starts_new:
            if cur is not None:
                _flush()
            um = _URL_RE.search(line)
            url = _norm_url(um.group(0)) if um else ""
            cleaned = line.replace(um.group(0), "").strip(" |—–-,()") if um else line
            parts = re.split(r"\s*[|—–]\s*", cleaned, maxsplit=1)
            name = parts[0].strip()
            role = parts[1].strip() if len(parts) > 1 else ""
            cur = {"name": name, "role": role, "url": url, "description": "", "technologies": []}
            in_bullet = False
            continue

        if cur is not None:
            cur["description"] = (cur["description"] + " " + line).strip()

    _flush()
    return projects


def _parse_certifications(lines: List[str]) -> List[Dict[str, Any]]:
    certs: List[Dict[str, Any]] = []
    for raw in lines:
        line = _BULLET_RE.sub(r"\1", raw.strip()).strip()
        if not line:
            continue
        issued = None
        dm = re.search(r"\b((?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+)?(?:19|20)\d{2})\b", line, re.I)
        if dm:
            issued = parse_single_date(dm.group(1))
            line = (line[: dm.start()] + line[dm.end() :]).strip(" |—–-,()")
        parts = [p.strip() for p in re.split(r"\s*(?:[|—–]|,\s+)\s*", line) if p.strip()]
        if not parts:
            continue
        certs.append({"name": parts[0], "issuer": parts[1] if len(parts) > 1 else "", "issued_date": issued})
    return certs


def _parse_languages(lines: List[str]) -> List[Dict[str, str]]:
    langs: List[Dict[str, str]] = []
    for raw in lines:
        line = _BULLET_RE.sub(r"\1", raw.strip()).strip()
        if not line:
            continue
        for item in re.split(r"[,;|•·]", line):
            s = item.strip()
            if not s:
                continue
            m = re.match(r"^([A-Za-zÀ-ÿ\s]+?)\s*(?:\(([^)]+)\)|[-–—:]\s*(.+))$", s)
            if m:
                langs.append({"name": m.group(1).strip(), "level": (m.group(2) or m.group(3) or "").strip()})
            else:
                langs.append({"name": s, "level": ""})
    return langs


def _estimate_years(text: str, experiences: List[Dict[str, Any]]) -> Optional[float]:
    m = re.search(r"\b(\d{1,2}(?:\.\d)?)\s*\+?\s*years?(?:\s+of)?\s+(?:professional\s+|software\s+|industry\s+)?experience\b", text, re.I)
    if m:
        try:
            yrs = float(m.group(1))
            if 0 < yrs <= 60:
                return yrs
        except ValueError:
            pass
    intervals: List[Tuple[int, int]] = []
    today = date.today()
    cur_m = today.year * 12 + today.month
    for exp in experiences:
        sd = exp.get("start_date")
        if not sd:
            continue
        try:
            sy, sm = int(sd[:4]), int(sd[5:7])
        except (ValueError, IndexError):
            continue
        s_idx = sy * 12 + sm
        if exp.get("is_current"):
            e_idx = cur_m
        elif exp.get("end_date"):
            ed = exp["end_date"]
            try:
                e_idx = int(ed[:4]) * 12 + int(ed[5:7])
            except (ValueError, IndexError):
                e_idx = s_idx
        else:
            continue
        if e_idx >= s_idx:
            intervals.append((s_idx, e_idx))
    if not intervals:
        return None
    intervals.sort()
    merged: List[List[int]] = [[intervals[0][0], intervals[0][1]]]
    for s, e in intervals[1:]:
        if s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    total_months = sum(max(1, e - s) for s, e in merged)
    return round(total_months / 12.0, 1)


def heuristic_parse(text: str) -> Dict[str, Any]:
    parsed = _empty_parsed()
    lines = _preprocess_lines(_clean_text(text).split("\n"))
    header_lines, sections = _split_sections(lines)
    _parse_header(header_lines, parsed)

    if sections.get("summary"):
        parsed["summary"] = " ".join(ln.strip() for ln in sections["summary"] if ln.strip())
    if sections.get("experience"):
        parsed["experiences"] = _parse_experiences(sections["experience"])
    if sections.get("education"):
        parsed["educations"] = _parse_educations(sections["education"])
    parsed["skills"] = _parse_skills(sections.get("skills") or [], text)
    if sections.get("projects"):
        parsed["projects"] = _parse_projects(sections["projects"])
    if sections.get("certifications"):
        parsed["certifications"] = _parse_certifications(sections["certifications"])
    if sections.get("languages"):
        parsed["languages"] = _parse_languages(sections["languages"])

    parsed["years_experience"] = _estimate_years(text, parsed["experiences"])
    return parsed


def _merge_ai_parsed(base: Dict[str, Any], ai_data: Any) -> Dict[str, Any]:
    if not isinstance(ai_data, dict):
        return base
    merged = dict(base)
    scalar_keys = (
        "full_name", "headline", "email", "phone", "location",
        "website", "linkedin_url", "github_url", "portfolio_url", "summary",
    )
    for k in scalar_keys:
        val = ai_data.get(k)
        if isinstance(val, str) and val.strip() and not (merged.get(k) or "").strip():
            merged[k] = val.strip()
    if merged.get("years_experience") is None and ai_data.get("years_experience") is not None:
        try:
            merged["years_experience"] = float(ai_data["years_experience"])
        except (TypeError, ValueError):
            pass
    list_keys = ("experiences", "educations", "skills", "projects", "certifications", "languages")
    for k in list_keys:
        if not merged.get(k) and isinstance(ai_data.get(k), list) and ai_data[k]:
            if k == "skills":
                cleaned = []
                for item in ai_data[k]:
                    if isinstance(item, dict) and item.get("name"):
                        nm = str(item["name"]).strip()
                        cleaned.append({"name": nm, "category": keywords.guess_category(nm)})
                    elif isinstance(item, str) and item.strip():
                        nm = item.strip()
                        cleaned.append({"name": nm, "category": keywords.guess_category(nm)})
                merged[k] = cleaned
            else:
                merged[k] = [x for x in ai_data[k] if isinstance(x, dict)]
    return merged


def parse_resume(
    content: Optional[bytes] = None,
    text: Optional[str] = None,
    filename: str = "resume.txt",
    content_type: str = "",
) -> Dict[str, Any]:
    """Extract and parse resume content into ``{text, parsed, warnings, engine}``."""
    warnings: List[str] = []
    if text is not None:
        extracted = _clean_text(text)
    elif content is not None:
        extracted, warnings = extract_text(content, filename, content_type)
    else:
        extracted = ""
        warnings.append("No resume file or text was provided.")

    parsed = heuristic_parse(extracted) if extracted else _empty_parsed()
    engine = "local"

    if extracted and ai.available():
        prompt = (
            "Extract structured facts from this resume as JSON matching the schema below. "
            "Use empty string/null/[] for missing data. Never invent anything.\n\n"
            'Schema: {"full_name":"","headline":"","email":"","phone":"","location":"",'
            '"website":"","linkedin_url":"","github_url":"","portfolio_url":"",'
            '"summary":"","years_experience":null,'
            '"experiences":[{"company":"","title":"","location":"","start_date":"YYYY-MM-01|null","end_date":null,"is_current":false,"description":"","highlights":[""],"technologies":[""]}],'
            '"educations":[{"institution":"","degree":"","field_of_study":"","start_date":null,"end_date":null,"grade":""}],'
            '"skills":[{"name":"","category":"technical"}],'
            '"projects":[{"name":"","url":"","description":"","technologies":[]}],'
            '"certifications":[{"name":"","issuer":"","issued_date":null}],'
            '"languages":[{"name":"","level":""}]}\n\n'
            f"Resume text:\n{extracted[:12000]}"
        )
        try:
            ai_data = ai.complete_json(prompt, max_tokens=2000, temperature=0.1)
            parsed = _merge_ai_parsed(parsed, ai_data)
            engine = "ai"
        except (ai.AIError, Exception) as exc:
            log.warning("AI resume parsing failed, using heuristic result: %s", exc)
            warnings.append("AI parsing unavailable; used deterministic local parser.")

    return {
        "text": extracted,
        "parsed": parsed,
        "warnings": warnings,
        "engine": engine,
    }
