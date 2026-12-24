"""Important family dates (births, deaths, weddings…) of a (sub)tree as plain text, Markdown or CSV.

Pure Python: labels are translated by the ``t`` callable passed in.
"""

import csv
import io
from dataclasses import dataclass

from . import model
from .dates import parse_date
from .report import scope_title, select_people

FORMATS = {  # format -> (file extension, MIME type)
    "txt": ("txt", "text/plain; charset=utf-8"),
    "md": ("md", "text/markdown; charset=utf-8"),
    "csv": ("csv", "text/csv; charset=utf-8"),
}
EVENT_TYPES = ("BIRT", "DEAT", "BURI", "CHR", "ENGA", "MARR", "DIV")
DEFAULT_EVENT_TYPES = ("BIRT", "DEAT", "MARR")
ORDERS = ("chronological", "calendar")  # calendar: by month and day, for birthdays and anniversaries


@dataclass
class DateRow:
    date: str
    event: str
    people: str
    place: str
    sort_key: tuple


@dataclass
class DateList:
    title: str
    subtitle: str
    rows: list


def collect(tree, scope, focus_id=None, types=DEFAULT_EVENT_TYPES, order="chronological",
            t=None, native=False, words=None):
    """Dated events of the given types for everyone in ``scope``; a family event is listed once,
    under both partners' names, when at least one partner is in scope. Undated events are skipped."""
    t = t or (lambda text, **kw: text.format(**kw) if kw else text)
    people = tree["people"]
    selected = select_people(tree, scope, focus_id)

    def name_of(pid):
        return model.display_name(people[pid], native, words)

    def rows_for(events, who):
        for ev in events:
            if ev["type"] in types and ev["date"].strip():
                parsed = parse_date(ev["date"])
                yield DateRow(parsed.display(words), t(model.EVENT_LABELS[ev["type"]]), who, ev["place"],
                              _sort_key(parsed, order))

    rows = []
    for pid in selected:
        rows += rows_for(people[pid]["events"], name_of(pid))
    for fam in tree["families"].values():
        partners = [p for p in fam["partners"] if p in people]
        if any(p in selected for p in partners):
            rows += rows_for(fam["events"], " & ".join(name_of(p) for p in partners))
    rows.sort(key=lambda r: (r.sort_key, r.people))
    title = scope_title(scope, name_of(focus_id) if focus_id else "", t)
    return DateList(t("Important dates"), title, rows)


def _sort_key(parsed, order):
    key = parsed.sort_key()
    if order == "calendar":
        first = parsed.dates[0] if parsed.dates else None
        return (first.month or 13 if first else 13, first.day or 32 if first else 32, key)
    return key


def render(dates, fmt, t=None):
    t = t or (lambda text, **kw: text.format(**kw) if kw else text)
    headers = [t("Date"), t("Event"), t("People"), t("Place")]
    return {"txt": _text, "md": _markdown, "csv": _csv}[fmt](dates, headers)


def _text(dates, headers):
    width = max([len(r.date) for r in dates.rows] + [len(headers[0])])
    out = [dates.title, "=" * len(dates.title), dates.subtitle, ""]
    for r in dates.rows:
        out.append(f"{r.date:<{width}}  {r.event}: {r.people}" + (f" — {r.place}" if r.place else ""))
    return "\n".join(out) + "\n"


def _md_cell(text):
    return text.replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ")


def _markdown(dates, headers):
    out = [f"# {_md_cell(dates.title)}", "", f"_{_md_cell(dates.subtitle)}_", "",
           "| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    for r in dates.rows:
        out.append("| " + " | ".join(_md_cell(x) for x in (r.date, r.event, r.people, r.place)) + " |")
    return "\n".join(out) + "\n"


def _csv(dates, headers):
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(headers)
    writer.writerows([r.date, r.event, r.people, r.place] for r in dates.rows)
    return "\ufeff" + buf.getvalue()  # BOM: spreadsheet programs then read the file as UTF-8
