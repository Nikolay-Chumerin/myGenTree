"""GEDCOM-style date handling.

Dates are stored verbatim as strings. This module only *interprets* them for
display, sorting and validation; it never rewrites the stored value.

Supported grammar (GEDCOM 5.5.1 DATE_VALUE subset, case-insensitive):
    [ABT|CAL|EST|BEF|AFT] <date>
    BET <date> AND <date>
    FROM <date> [TO <date>] | TO <date>
    <date> := [[day] month] year[/yy] [B.C.] | YYYY-MM[-DD] (ISO 8601)
    (<text>) free-text date phrase
"""

import calendar
import re
from dataclasses import dataclass, field

MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
MONTH_NAMES = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]

# key in the ``words`` table selecting the numeric YYYY-MM-DD form instead of "12 March 1980"
FORMAT_KEY = "date_format"

QUALIFIERS = {"ABT": "about", "CAL": "calculated", "EST": "estimated", "BEF": "before", "AFT": "after"}

_DATE_RE = re.compile(
    r"^(?:(?P<day>\d{1,2})\s+)?(?:(?P<month>[A-Z]{3})\s+)?(?P<year>\d{1,4})(?:/(?P<alt>\d{2}))?(?P<bc>\s+B\.?C\.?)?$"
)

_ISO_RE = re.compile(r"(?<![\w-])(\d{4})-(\d{1,2})(?:-(\d{1,2}))?(?![\w-])")


@dataclass
class SimpleDate:
    year: int
    month: int | None = None
    day: int | None = None
    bc: bool = False

    def sort_key(self):
        y = -self.year if self.bc else self.year
        return (y, self.month or 0, self.day or 0)

    def display(self, words=None):
        """Human-readable form; ``words`` optionally maps English month/qualifier words to another language."""
        w = words or {}
        if w.get(FORMAT_KEY) == "iso":
            text = f"{self.year:04d}" + (f"-{self.month:02d}" if self.month else "") + (f"-{self.day:02d}" if self.day else "")
            return f"{text} {w.get('BC', 'BC')}" if self.bc else text
        parts = []
        if self.day:
            parts.append(str(self.day))
        if self.month:
            name = MONTH_NAMES[self.month - 1]
            parts.append(w.get(name, name))
        parts.append(str(self.year))
        if self.bc:
            parts.append(w.get("BC", "BC"))
        return " ".join(parts)


@dataclass
class ParsedDate:
    original: str
    kind: str  # exact|about|calculated|estimated|before|after|between|from|to|from_to|phrase|empty|invalid
    dates: list = field(default_factory=list)

    @property
    def valid(self):
        return self.kind not in ("invalid",)

    def sort_key(self):
        if not self.dates:
            return (10**6, 0, 0)
        return min(d.sort_key() for d in self.dates)

    def year(self):
        return self.dates[0].year if self.dates else None

    def display(self, words=None):
        if self.kind == "empty":
            return ""
        if self.kind in ("phrase", "invalid"):
            return self.original
        w = words or {}
        d = [x.display(words) for x in self.dates]
        if self.kind == "exact":
            return d[0]
        if self.kind == "between":
            return f"{w.get('between', 'between')} {d[0]} {w.get('and', 'and')} {d[1]}"
        if self.kind == "from_to":
            return f"{w.get('from', 'from')} {d[0]} {w.get('to', 'to')} {d[1]}"
        return f"{w.get(self.kind, self.kind)} {d[0]}"


def _parse_iso(text):
    m = _ISO_RE.fullmatch(text)
    if not m:
        return None
    year, month = int(m.group(1)), int(m.group(2))
    day = int(m.group(3)) if m.group(3) else None
    if not 1 <= month <= 12 or (day is not None and not 1 <= day <= calendar.monthrange(year or 4, month)[1]):
        return None
    return SimpleDate(year, month, day)


def _parse_simple(text):
    iso = _parse_iso(text.strip())
    if iso:
        return iso
    m = _DATE_RE.match(text.strip().upper())
    if not m:
        return None
    month = None
    if m.group("month"):
        if m.group("month") not in MONTHS:
            return None
        month = MONTHS.index(m.group("month")) + 1
    day = int(m.group("day")) if m.group("day") else None
    if day is not None and (month is None or not 1 <= day <= 31):
        return None
    return SimpleDate(int(m.group("year")), month, day, bool(m.group("bc")))


def parse_date(value):
    text = (value or "").strip()
    if not text:
        return ParsedDate(text, "empty")
    upper = text.upper()
    if upper.startswith("(") and upper.endswith(")"):
        return ParsedDate(text, "phrase")
    m = re.match(r"^BET\s+(.+?)\s+AND\s+(.+)$", upper)
    if m:
        a, b = _parse_simple(m.group(1)), _parse_simple(m.group(2))
        return ParsedDate(text, "between", [a, b]) if a and b else ParsedDate(text, "invalid")
    m = re.match(r"^FROM\s+(.+?)\s+TO\s+(.+)$", upper)
    if m:
        a, b = _parse_simple(m.group(1)), _parse_simple(m.group(2))
        return ParsedDate(text, "from_to", [a, b]) if a and b else ParsedDate(text, "invalid")
    for prefix, kind in (("FROM", "from"), ("TO", "to"), *QUALIFIERS.items()):
        if upper.startswith(prefix + " "):
            d = _parse_simple(upper[len(prefix):])
            return ParsedDate(text, kind, [d]) if d else ParsedDate(text, "invalid")
    d = _parse_simple(upper)
    return ParsedDate(text, "exact", [d]) if d else ParsedDate(text, "invalid")


def to_gedcom(value):
    """GEDCOM form of a stored date: ISO parts such as ``1977-07-29`` become ``29 JUL 1977``."""
    if parse_date(value).kind in ("invalid", "phrase"):
        return value

    def gedcom(m):
        d = _parse_iso(m.group(0))
        return " ".join(str(x) for x in (d.day, MONTHS[d.month - 1], d.year) if x)

    return _ISO_RE.sub(gedcom, value)


def display_date(value, words=None):
    return parse_date(value).display(words)
