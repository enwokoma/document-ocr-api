"""Where a proof-of-address document says someone lives, and when it was issued.

Bills and statements put labels, values and columns in too many arrangements
for line-by-line rules, so this module keeps each piece of text with its
position and reads the way a person does: the value beside or under a label,
or the address block under the customer's name.

It prefers saying nothing to guessing. An issuer's own address, a due date, or
two equally likely customers yield `None`, and the caller treats the document
as unreadable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from io import BytesIO
from typing import Any, Iterable, Optional, Sequence

import cv2
import numpy as np
import pdfplumber
import pypdfium2 as pdfium

from src.core.ocr_engine import clean_text, get_document_engine, get_image_from_stream, improve_image_quality

engine = get_document_engine()

# The address and date are on the first page; a cover page can push them to the second.
MAX_PAGES = 2
_RENDER_LONG_SIDE = 1800
# A scanned PDF may still carry a few stray characters of embedded text.
_MIN_EMBEDDED_CHARS = 40


@dataclass(frozen=True)
class Segment:
    """One run of text and its box, in page units with y growing downwards."""

    text: str
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def height(self) -> float:
        return max(self.y1 - self.y0, 1.0)

    def beside(self, other: "Segment") -> bool:
        """Whether both sit on the same row."""
        shared = min(self.y1, other.y1) - max(self.y0, other.y0)
        return shared >= 0.45 * min(self.height, other.height)

    def same_column(self, other: "Segment") -> bool:
        """Whether one sits above the other."""
        return min(self.x1, other.x1) > max(self.x0, other.x0)


# --- Reading pages -----------------------------------------------------------


def read_pages(stream: Any, *, is_pdf: bool) -> list[list[Segment]]:
    """Positioned text of the first pages, running OCR where a PDF has none."""
    if not is_pdf:
        image = get_image_from_stream(stream)
        return [] if image is None else [_ocr(image)]

    data = stream.read()
    try:
        with pdfplumber.open(BytesIO(data)) as pdf:
            pages = [_embedded(page) for page in pdf.pages[:MAX_PAGES]]
    except Exception:
        pages = []
    if pages and all(sum(len(s.text) for s in page) >= _MIN_EMBEDDED_CHARS for page in pages):
        return pages
    return _render(data, pages)


def _embedded(page: Any) -> list[Segment]:
    """Join a PDF page's words into runs, splitting where a column gap is."""
    runs: list[Segment] = []
    words = sorted(page.extract_words(), key=lambda w: (round(w["top"] / 3), w["x0"]))
    for word in words:
        this = Segment(word["text"], word["x0"], word["top"], word["x1"], word["bottom"])
        last = runs[-1] if runs else None
        if last and last.beside(this) and -1 <= this.x0 - last.x1 <= 0.9 * last.height:
            runs[-1] = Segment(f"{last.text} {this.text}", last.x0, min(last.y0, this.y0), this.x1, max(last.y1, this.y1))
        else:
            runs.append(this)
    return runs


def _render(data: bytes, embedded: list[list[Segment]]) -> list[list[Segment]]:
    """OCR the pages whose embedded text is missing."""
    try:
        pdf = pdfium.PdfDocument(data)
    except Exception:
        return embedded
    try:
        pages = []
        for index in range(min(len(pdf), MAX_PAGES)):
            known = embedded[index] if index < len(embedded) else []
            if sum(len(s.text) for s in known) >= _MIN_EMBEDDED_CHARS:
                pages.append(known)
                continue
            page = pdf[index]
            scale = min(4.0, _RENDER_LONG_SIDE / max(page.get_size()))
            pages.append(_ocr(cv2.cvtColor(np.array(page.render(scale=scale).to_pil().convert("RGB")), cv2.COLOR_RGB2BGR)))
        return pages
    finally:
        pdf.close()


def _ocr(image: Any) -> list[Segment]:
    segments = []
    for box in engine.read_text_from_image(improve_image_quality(image)):
        if box.box is None or not clean_text(box.text):
            continue
        xs, ys = [float(p[0]) for p in box.box], [float(p[1]) for p in box.box]
        segments.append(Segment(clean_text(box.text), min(xs), min(ys), max(xs), max(ys)))
    return segments


def as_text(segments: Sequence[Segment]) -> str:
    """The page as lines of text, for the field parsers that work on lines."""
    rows: list[list[Segment]] = []
    for segment in sorted(segments, key=lambda s: (s.y0 + s.y1) / 2):
        if rows and rows[-1][-1].beside(segment):
            rows[-1].append(segment)
        else:
            rows.append([segment])
    return "\n".join(" ".join(s.text for s in sorted(row, key=lambda s: s.x0)) for row in rows)


# --- Address -----------------------------------------------------------------

_ADDRESS_LABEL = re.compile(
    r"^(?:(?:service|property|customer|installation|supply|billing|residential|contact|mailing|home|premises?)(?:'s)?\s*)?"
    r"address(?:\s*line\s*1)?\s*[:.\-]*\s*(?P<value>.*)$|^premises?\s*[:.\-]+\s*(?P<premises>.*)$",
    re.IGNORECASE,
)
# OCR often drops spaces, so the longer words count even when glued to others.
_STREET = re.compile(
    r"\b(?:str|st|rd|cl|ave|cres|way|dr|lane|plot|plt|blk|flat|gra)\b"
    r"|street|road|close|avenue|crescent|way\b|drive|estate|block|house|layout|quarters|zone|phase|boulevard|junction",
    re.IGNORECASE,
)
_ADDRESS_START = re.compile(r"^(?:no\.?\s*)?\d|^(?:plot|plt|flat|house|block|blk|suite|apartment|apt)(?![a-z])", re.IGNORECASE)
_ISSUER = re.compile(
    r"\b(?:bank|plc|limited|ltd|microfinance|corporation|company|authority|electric\w*|distribution|head\s*office"
    r"|headquarters|branch|registered|licen[sc]ed|customer\s*care)\b",
    re.IGNORECASE,
)
_NOT_A_NAME = re.compile(
    r"\b(?:statement|account|details|bill|invoice|receipt|summary|customer|page|date|period|balance|service|transaction"
    r"|successful|payment|token|meter|currency|type|savings|current)\b",
    re.IGNORECASE,
)
_LABEL_LIKE = re.compile(r"^[A-Za-z][A-Za-z .()/'&]{1,32}:")
_OTHER_LABEL = re.compile(
    r"^(?:customer|account|meter|token|unit|amount|transaction|payment|purchase|provider|biller|status|date|bill|invoice"
    r"|due|issue|phone|tel|mobile|e-?mail|currency|opening|closing|balance|total|tariff|previous|current|arrears|period"
    r"|statement|reference|receipt|beneficiary|business\s*unit|feeder|session|print|page|share|report|bvn|nuban|branch)\b",
    re.IGNORECASE,
)
_MONEY = re.compile(r"\d[\d,]*\.\d{2}\b|\b(?:NGN|kWh)\b|₦", re.IGNORECASE)


def find_address(segments: Sequence[Segment]) -> Optional[str]:
    """The customer's address: labelled, else the block under their name."""
    return _labelled_address(segments) or _address_under_name(segments)


def _labelled_address(segments: Sequence[Segment]) -> Optional[str]:
    for label in _reading_order(segments):
        match = _ADDRESS_LABEL.match(label.text)
        if not match:
            continue
        inline = (match.group("value") or match.group("premises") or "").strip()
        if inline:
            lines = [inline, *_continuation(label, segments)]
        else:
            first = _value_for(label, segments)
            if first is None or not _could_be_address_line(first):
                continue
            beside = first.beside(label)
            lines = [first.text, *_continuation(first, segments, label=label if beside else None)]
        address = _join(lines)
        if len(address) >= 6:
            return address
    return None


def _address_under_name(segments: Sequence[Segment]) -> Optional[str]:
    found: dict[str, None] = {}
    for start in segments:
        if not (_ADDRESS_START.match(start.text) and _STREET.search(start.text) and _could_be_address_line(start)):
            continue
        above = _neighbour(start, segments, below=False)
        if above is None or not _is_name(above.text):
            continue
        found[_join([start.text, *_continuation(start, segments)])] = None
    return next(iter(found)) if len(found) == 1 else None


def _is_name(text: str) -> bool:
    # "Mr.AdaSample" is still two words and a title.
    text = re.sub(r"(?<=[a-z.])(?=[A-Z])", " ", text)
    words = text.replace(",", " ").split()
    if len(words) == 1:
        # A name read without its spaces: capitals only, and no heading hidden in it.
        glued = re.sub(r"\\b", "", f"{_ISSUER.pattern}|{_NOT_A_NAME.pattern}")
        return bool(re.fullmatch(r"[A-Z]{7,40}", text)) and not re.search(glued, text, re.IGNORECASE)
    return (
        2 <= len(words) <= 6
        and all(re.fullmatch(r"[A-Za-z][A-Za-z.'\-]*", word) for word in words)
        and not _ISSUER.search(text)
        and not _NOT_A_NAME.search(text)
    )


def _continuation(start: Segment, segments: Sequence[Segment], *, label: Optional[Segment] = None) -> list[str]:
    """The lines that carry on an address, at most three."""
    lines: list[str] = []
    current = start
    while len(lines) < 3:
        below = _neighbour(current, segments, below=True)
        if below is None or not _could_be_address_line(below):
            break
        # A value beside its label ends where the label column's next row starts.
        if label and any(s.beside(below) and s.same_column(label) for s in segments if s is not below and s is not label):
            break
        lines.append(below.text)
        current = below
    return lines


def _could_be_address_line(segment: Segment) -> bool:
    text = segment.text
    return (
        bool(re.search(r"[A-Za-z]{3}", text))
        and len(text) <= 120
        and "@" not in text
        and not _LABEL_LIKE.match(text)
        and not _OTHER_LABEL.match(text)
        and not _MONEY.search(text)
        and not _dates(text)
    )


def _join(lines: Iterable[str]) -> str:
    """One line of address, with numbers OCR glued to words set apart again."""
    text = clean_text(" ".join(lines))
    text = re.sub(r"(\d(?:st|nd|rd|th))(?=[a-z]{3})", r"\1 ", text, flags=re.IGNORECASE)
    text = re.sub(r"(\d)(?!(?:st|nd|rd|th)\b)(?=[a-z]{3})", r"\1 ", text, flags=re.IGNORECASE)
    text = re.sub(r"([a-z]{3}|\bno\.?)(?=\d)", r"\1 ", text, flags=re.IGNORECASE)
    return re.sub(r"\s*,[\s,]*", ", ", text).strip(" ,")


# --- Date --------------------------------------------------------------------

_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
_DATE = re.compile(
    r"(?<!\d)(?:(?P<y>20\d{2})[-/.](?P<m>\d{1,2})[-/.](?P<d>\d{1,2})"
    r"|(?P<d2>\d{1,2})[-/.](?P<m2>\d{1,2})[-/.](?P<y2>20\d{2}|\d{2}(?!\d))"
    rf"|(?P<d3>\d{{1,2}})(?:st|nd|rd|th)?[\s,./-]*(?P<m3>{_MONTH})[\s,./-]*(?P<y3>20\d{{2}}|\d{{2}}(?![\d:]))"
    rf")|\b(?P<m4>{_MONTH})[\s.]*(?P<d4>\d{{1,2}})(?:st|nd|rd|th)?[\s,]*(?P<y4>20\d{{2}})",
    re.IGNORECASE,
)
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
# Most telling first: when it was issued, when it was paid, the period it covers.
_ISSUED = re.compile(
    r"^(?:date\s*of\s*issue|(?:bill|billing|invoice|issued?|print(?:ed)?|generated|statement|receipt)\s*(?:date|on)"
    r"|date\s*(?:issued|printed|generated))",
    re.IGNORECASE,
)
_PAID = re.compile(r"^(?:(?:transaction|payment|vending|vend|purchase)\s*date|date)\b(?!\s*of\s*birth)", re.IGNORECASE)
_PERIOD = re.compile(
    r"^(?:for\s*)?(?:the\s*)?(?:statement\s*|billing\s*|time\s*|transaction\s*)?period(?:\s*of)?|^from\b", re.IGNORECASE
)
_PERIOD_END = re.compile(r"^(?:end\s*date|date\s*to|to\s*date|period\s*end|closing\s*date)", re.IGNORECASE)


def find_document_date(segments: Sequence[Segment]) -> Optional[str]:
    """When the document was issued, as an ISO date, from a label that says so."""
    for label, whole_range in ((_ISSUED, False), (_PAID, False), (_PERIOD_END, False), (_PERIOD, True)):
        for segment in _reading_order(segments):
            match = label.match(segment.text)
            if not match:
                continue
            found = _dates(segment.text[match.end() :])
            if not found:
                value = _value_for(segment, segments)
                found = _dates(value.text) if value and not _MONEY.search(value.text) else []
            if whole_range:
                if len(found) == 2:
                    return max(found).isoformat()
            elif len(found) == 1:
                return found[0].isoformat()
    return None


def _dates(text: str) -> list[date]:
    found = []
    for match in _DATE.finditer(text):
        part = match.groupdict()
        for suffix in ("", "2", "3", "4"):
            if part["y" + suffix] is None:
                continue
            year, month = int(part["y" + suffix]), part["m" + suffix]
            number = int(month) if month.isdigit() else _MONTHS.index(month[:3].lower()) + 1
            try:
                found.append(date(year if year >= 100 else 2000 + year, number, int(part["d" + suffix])))
            except ValueError:
                pass
    return found


# --- Geometry ----------------------------------------------------------------


def _reading_order(segments: Sequence[Segment]) -> list[Segment]:
    return sorted(segments, key=lambda s: (s.y0, s.x0))


def _value_for(label: Segment, segments: Sequence[Segment]) -> Optional[Segment]:
    """The nearest text to the right of a label, else directly under it."""
    right = [s for s in segments if s is not label and s.x0 >= label.x1 - label.height * 0.5 and s.beside(label)]
    return min(right, key=lambda s: s.x0) if right else _neighbour(label, segments, below=True)


def _neighbour(segment: Segment, segments: Sequence[Segment], *, below: bool) -> Optional[Segment]:
    """The closest line in the same column, if it is close enough to belong."""
    best, best_gap = None, 1.6 * segment.height
    for other in segments:
        if other is segment or not segment.same_column(other) or segment.beside(other):
            continue
        gap = other.y0 - segment.y1 if below else segment.y0 - other.y1
        if -0.6 * segment.height <= gap <= best_gap and (other.y0 > segment.y0) == below:
            best, best_gap = other, gap
    return best
