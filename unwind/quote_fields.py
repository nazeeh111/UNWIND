"""Read number spans across matching copies. No operation log or filename template."""

from __future__ import annotations

import io
import re
import zipfile
from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction
from xml.etree import ElementTree as ET

from . import require
from .documents import suffix

TEXT = {".docx", ".md", ".txt", ".csv", ".json"}
BOOK = ".xlsx"
DRAFT = ".eml"
NUMBER = re.compile(
    r"(?<![\w./])(?<!\d[-,:])(?:[1-9]\d{0,2}(?:,\d{3})+|0|[1-9]\d{0,11})"
    r"(?:\.\d{1,4})?(?!\w|[.,:/-]\d)"
)
CURRENCY = re.compile(r"(?:[$£€]|\b(?:USD|GBP|EUR))\s*$", re.I)
QUANTITY = r"qty|quantity|quantities|units?|pcs|pieces?|count|copies|headcount|volume"
OFF = r"discount(?:ed)?|saving[s]?|rebate|reduction|credit|concession|markdown|deduction|off"
PRICE = r"price|rate|cost|unit price|unit cost|unit rate|each|per (?:item|unit|piece)|list price"
NET = r"net|total|balance|due|payable|final|grand total|after discount|quote|agreed|amount"
AVOID = (
    r"ref(?:erence)?|id|number|code|serial|invoice no|ticket|po|order no|suite|room|"
    r"bay|lot|dock|desk|door|building|warehouse|box no|route|floor|address|phone|postal|zip|"
    r"gate|table|booth|batch|rack|bin|page|expires?|lead time|valid|days?|hours?|weeks?|"
    r"budget|target|cap|limit|deposit|paid|previous|old|alternative|option|tentative|maybe|"
    r"unrelated|example|estimate only|spare[s]?|extra[s]?|backup|reserve[d]?|sample[s]?"
)
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def book_labels(raw):
    """Resolve simple shared strings for context only. Never write a shared string."""
    labels = {}
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if "xl/sharedStrings.xml" not in z.namelist():
            return labels

        def root(name):
            data = z.read(name)
            require(b"<!DOCTYPE" not in data and b"\x00" not in data, "Unsupported worksheet labels.")
            return ET.fromstring(data)

        shared = []
        for entry in root("xl/sharedStrings.xml").iter(NS + "si"):
            words = entry.findall(NS + "t")
            shared.append(words[0].text if len(words) == 1 else None)
        for name in z.namelist():
            match = re.fullmatch(r"xl/worksheets/(sheet\d+)\.xml", name)
            if not match:
                continue
            for cell in root(name).iter(NS + "c"):
                if cell.get("t") == "s":
                    idx = cell.findtext(NS + "v", "")
                    if idx.isdigit() and len(idx) < 8 and int(idx) < len(shared):
                        value = shared[int(idx)]
                        if value:
                            labels[match[1] + "!" + cell.get("r", "")] = value
    return labels


def context(fields, key, ext):
    if ext == BOOK:
        m = re.fullmatch(r"(sheet\d+!)([A-Z]{1,3})(\d+)", key)
        if not m:
            return ""
        sheet, col, row = m.groups()
        names = []
        if len(col) == 1:
            names += [sheet + chr(c) + row for c in range(ord(col) - 1, ord("A") - 1, -1)]
        names += [sheet + col + str(i) for i in range(int(row) - 1, max(0, int(row) - 12), -1)]
        for name in names:
            text = fields.get(name)
            if type(text) is str and len(text) < 80 and re.search(r"[a-zA-Z]", text):
                if semantic(text + " ", "", False) is not None:
                    return text + " "
        return ""
    if ext == ".docx":
        first = fields.get("Text " + str(int(key.split()[-1]) - 1), "")
        if first and len(first) < 90 and not NUMBER.search(first) and re.search(r"[:=£$€\s]$", first):
            return first + " "
        return ""
    return "" if re.fullmatch(r"(?:Line|Body) \d+|Subject", key) else key + " "


def semantic(left, right, currency):
    """Only the nearby clause can name a value. Exclude identifiers even if they co-move."""
    prefix = re.split(r"[;\n|,!?]|\. ", left[-100:].lower())[-1].strip()
    suffix_text = right[:60].lower().lstrip()
    prefix = re.sub(r"[\s:$£€=()@#*.–—_-]+$", "", prefix)
    if re.search(r"\b(" + AVOID + r")\b(?:\s+\w+){0,2}$", prefix) or re.match(
        r"(?:days?|hours?|weeks?|months?|minutes?|years?|pm|am|% apr|spares?|extras?)\b", suffix_text
    ):
        return "excluded"
    if suffix_text.startswith("%") or re.search(
        r"(?:discount|rebate|reduction)\s*(?:rate|%|pct|percent)\)?$", prefix
    ):
        return "rate"
    if re.search(r"\b(sub[\s-]?total|before (?:discount|savings)|gross|extended|line total)\b", prefix):
        return "gross"
    if re.search(r"\b(shipping|delivery (?:charge|fee)|freight|postage|handling)\b", prefix):
        return "fee"
    if re.search(
        r"\b(after (?:the )?discount|discounted total|net|final|payable|due|grand total)\b", prefix
    ):
        return "total"
    if re.search(r"\b(" + OFF + r")\b", prefix) or re.match(
        r"(?:off|discount|rebate|reduction|credit)\b", suffix_text
    ):
        return "discount"
    if re.search(r"\b(" + NET + r")\b", prefix) and not re.search(r"\b(" + QUANTITY + r")$", prefix):
        return "total"
    if currency and re.search(r"\b(?:comes? to|for|will be|amounting to)$", prefix):
        return "money"
    if (
        currency
        and re.search(r"\w+\s+(?:cost|costs|price|priced at)$", prefix)
        and not re.search(r"\b(unit|each|list)\b", prefix)
    ):
        return "money"
    if re.search(r"\b(" + PRICE + r")\b", prefix) or re.match(
        r"(?:ea\.?|each|apiece|per\b|/unit)\b", suffix_text
    ):
        return "unit"
    if not currency and (
        re.search(r"\b(" + QUANTITY + r")\b", prefix)
        or re.match(r"(?:" + QUANTITY + r")\b", suffix_text)
    ):
        return "quantity"
    if currency:
        return "money"
    return None


@dataclass(frozen=True)
class Mention:
    path: str
    field: str
    start: int
    end: int
    text: str
    value: Fraction
    role: str | None
    label: str
    symbol: str
    tail: str

    @property
    def location(self):
        return self.path, self.field, self.start

    def evidence(self):
        return [self.field, self.start, self.end, self.text]


def mentions(name, fields, labels):
    ext = suffix(name)
    out = defaultdict(list)
    for field, v in fields.items():
        if type(v) not in (str, int) or len(str(v)) > 4096:
            continue
        text = str(v)
        found = list(NUMBER.finditer(text))
        if not found or len(found) > 40:
            continue
        prefix = context(labels, field, ext)
        for i, m in enumerate(found):
            left = text[found[i - 1].end() : m.start()] if i else prefix + text[: m.start()]
            right = text[m.end() : found[i + 1].start()] if i + 1 < len(found) else text[m.end() :]
            currency = CURRENCY.search(left)
            role = semantic(left, right, currency)
            symbol = currency[0].strip().upper() if currency else ""
            if left.endswith(("#", "-")) and role != "discount":
                role = "excluded"
            if (
                role == "rate"
                and right.lstrip().startswith("%")
                and re.search(r"\b(?:tax|vat|tip|interest|deposit)\b", left, re.I)
            ):
                role = "excluded"
            out[field].append(
                Mention(
                    name,
                    field,
                    m.start(),
                    m.end(),
                    m[0],
                    Fraction(m[0].replace(",", "")),
                    role,
                    left[-90:],
                    symbol,
                    right[:60],
                )
            )
    return out


@dataclass(frozen=True)
class Series:
    points: tuple[Mention | None, ...]
    draft: bool

    @property
    def now(self):
        return self.points[-1]

    @property
    def values(self):
        return tuple(x.value if x else None for x in self.points)

    def witness(self, role):
        return {
            "path": self.now.path,
            "role": role,
            "spans": [p.evidence() if p else None for p in self.points],
        }


@dataclass(frozen=True)
class Snapshot:
    """One observed file, named independently of other applications' revision numbers."""

    seq: int
    name: str
    digest: str
    fields: dict


def families(docs):
    """A loose version has an explicit suffix and an unnumbered live sibling.

    Do not use timestamps or assume that revision 3 of two files is simultaneous.
    Unrecognized names are never invented, moved, or normalized on disk.
    """
    versions = defaultdict(dict)
    for name in docs:
        m = re.fullmatch(r"(.+?)[ _.-]+(?:v|rev(?:ision)?|version)[ _.#-]*(\d{1,6})(\.\w+)", name, re.I)
        if not m:
            continue
        live = m[1] + m[3]
        if live in docs:
            group = versions[live]
            index = int(m[2])
            require(index not in group, f"Two different copies of {live} have the same version number.")
            group[index] = name
    return versions


def streams(journal, docs):
    snaps = journal.snapshots
    require(1 <= len(snaps) <= 40, "Choose at most 40 saved versions, including today.")
    require(
        all(
            s["kind"] == "capture"
            and not s.get("variables")
            and all("expr" not in e or e.get("formula") for e in s["events"])
            for s in snaps
        ),
        "Use ordinary saved revisions for the quote comparison.",
    )
    paths = [n for n in sorted(docs) if suffix(n) in TEXT | {BOOK, DRAFT}]
    require(any(suffix(n) in TEXT for n in paths), "Choose a written quote with a quantity.")
    require(any(suffix(n) == BOOK for n in paths), "Include a readable workbook for this quote.")
    loose = families(paths)
    past = {n for group in loose.values() for n in group.values()}
    require(not (past & loose.keys()), "Use one version suffix per filename.")
    result = {}
    for path in paths:
        if path in past:
            continue
        observations = []
        if len(snaps) == 1:
            for seq, name in sorted(loose.get(path, {}).items()):
                observations.append(Snapshot(seq, name, journal.current[name], docs[name].fields))
            observations.append(Snapshot(1_000_000, path, journal.current[path], docs[path].fields))
        else:
            fields = {}
            for snap in snaps:
                for e in snap["events"]:
                    if e.get("path") == path:
                        fields[e["field"]] = e["observed"]
                if path in snap["files"]:
                    observations.append(Snapshot(snap["seq"], path, snap["files"][path], dict(fields)))
        require(len(observations) <= 40, "Select fewer saved revisions.")
        result[path] = observations
    return result, len(snaps) == 1


def local_tracks(path, versions, draft):
    """Pair only supported spans. Revisit the current wording when emitting any correction."""
    result = []

    def shape(x):
        # A stable phrase can move to a different line or run after a later insertion.
        prefix = re.findall(r"[a-z]+", x.label.lower())[-4:]
        postfix = re.findall(r"[a-z]+", x.tail.lower())[:4]
        return (tuple(prefix), tuple(postfix), x.role) if prefix or postfix else None

    by_role = []
    for frame in versions:
        index = defaultdict(list)
        for items in frame.values():
            for point in items:
                index[point.role].append(point)
                if shape(point):
                    index[shape(point)].append(point)
        by_role.append(index)
    for field, active in versions[-1].items():
        for pos, point in enumerate(active):
            track = []
            for frame, index in zip(versions[:-1], by_role[:-1], strict=True):
                row = frame.get(field, [])
                candidate = row[pos] if len(row) == len(active) else None
                if candidate and candidate.role != point.role and candidate.role and point.role:
                    candidate = None
                if not candidate and pos < len(row):
                    prior = row[pos]
                    if prior.role == point.role and (
                        prior.tail.split()[:1] == point.tail.split()[:1]
                        or prior.label.strip() == point.label.strip()
                    ):
                        candidate = prior
                peers = [x for x in row if x.role == point.role]
                if (
                    candidate is None
                    and len(peers) == 1
                    and sum(x.role == point.role for x in active) == 1
                ):
                    candidate = peers[0]
                if (
                    not candidate
                    and point.role in ("unit", "gross", "total", "discount", "rate", "quantity")
                    and len(index[point.role]) == len(by_role[-1][point.role]) == 1
                ):
                    candidate = index[point.role][0]
                signature = shape(point)
                if signature and len(index[signature]) == len(by_role[-1][signature]) == 1:
                    candidate = index[signature][0]
                track.append(candidate)
            result.append(Series((*track, point), bool(draft)))
    return result


def placements(allowed):
    """All stage positions supported by some complete, strictly increasing assignment.

    Prefix and suffix counts meet at a candidate stage. The product counts the
    placements that use it. No probability, time or filename similarity is used.
    """
    width = len(allowed[0])

    def prefixes(matrix):
        ways = [1] * width
        rows = []
        for row in matrix:
            counts = [n if ok else 0 for n, ok in zip(ways, row, strict=True)]
            rows.append(counts)
            prefix = 0
            for i, n in enumerate(counts):
                ways[i] = prefix
                prefix += n
        return rows

    forward = prefixes(allowed)
    backward = prefixes([row[::-1] for row in reversed(allowed)])
    support = [
        [i for i in range(width) if a[i] and b[-1 - i]]
        for a, b in zip(forward, reversed(backward), strict=True)
    ]
    return sum(forward[-1]), support


def histories(journal, docs, wrong=None):
    """Shrink each file's independent run of repeated observations, then align.

    The ordering is local. Identical pricing values can survive hours of unrelated
    editing, across several different save points in the rest of the folder.
    """
    timelines, loose = streams(journal, docs)
    volume = 0
    tracks, slots, summaries, lengths = {}, {}, {}, {}
    for path, copies in timelines.items():
        draft = suffix(path) == DRAFT or (
            suffix(path) in {".txt", ".md"}
            and (
                re.search(r"\b(draft|email|reply|message|mail)\b", path.replace("_", " "), re.I)
                or re.search(rb"(?im)^(?:hi\b|dear\b|hello\b|subject:)", docs[path].raw[:1500])
            )
        )
        frames = []
        for snapshot in copies:
            fields = snapshot.fields
            labels = fields
            if suffix(path) == BOOK:
                labels = {**book_labels(journal.blob(snapshot.digest)), **fields}
            points = mentions(path, fields, labels)
            volume += sum(map(len, points.values()))
            require(volume <= 65000, "Narrow the selected revisions to this one quote.")
            frames.append(points)
        row = local_tracks(path, frames, draft)
        if not row:
            continue
        informative = [
            s
            for s in row
            if s.now.role not in (None, "excluded")
            or (
                s.now.role is None
                and (wrong is None or s.now.value == wrong)
                and len(set(s.values) - {None}) > 1
            )
        ]
        # Missing fields that first appeared in a rewrite are never an economic change by themselves.
        signals = [s for s in informative if all(s.points) or s.now.role in ("discount", "rate")]
        signature = [tuple(s.values[i] for s in signals) for i in range(len(copies))]
        kept = [i for i, v in enumerate(signature) if i + 1 == len(copies) or v != signature[i + 1]]
        tracks[path] = [Series(tuple(s.points[i] for i in kept), bool(draft)) for s in row]
        slots[path] = [copies[i] for i in kept]
        lengths[path] = len(kept)
        summaries[path] = {
            "path": path,
            "observations": len(copies),
            "stages": len(kept),
            "draft": bool(draft),
            "numbered": loose,
        }
    anchors = [
        p
        for p, t in tracks.items()
        if not t[0].draft
        and len(slots[p]) >= 2
        and any(s.now.role in ("total", "gross", "money") for s in t)
        and any(
            s.now.role in (None, "quantity")
            and len(set(s.values) - {None}) > 1
            and (wrong is None or s.now.value == wrong)
            for s in t
        )
    ]
    require(
        anchors, "Include saved quantities and totals, with matching names or earlier v1 and v2 files."
    )
    anchor = max(anchors, key=lambda p: (len(slots[p]), suffix(p) == BOOK))
    width = lengths[anchor]

    def profile(path):
        # Values that did not vary are never used to justify a correspondence.
        varying = [
            s for s in tracks[path] if s.now.role != "excluded" and len(set(s.values) - {None}) > 1
        ]
        return [{s.values[i] for s in varying if s.values[i] is not None} for i in range(lengths[path])]

    reference = profile(anchor)
    rows = [{"seq": i + 1, "files": {}, "observations": {}} for i in range(width)]
    result = []
    for path, local in tracks.items():
        snapshots = slots[path]
        length = len(snapshots)
        if length == width:
            count, support = 1, [[n] for n in range(width)]
        elif length < width:
            # Require an observed matching change at each archived point and the live endpoint.
            allowed = [
                [
                    (i == length - 1 and k == width - 1)
                    or (i < length - 1 and k < width - 1 and bool(v & common))
                    for k, common in enumerate(reference)
                ]
                for i, v in enumerate(profile(path))
            ]
            count, support = placements(allowed)
        else:
            count, support = 0, []
        summaries[path]["placements"] = str(count)
        if count != 1:
            # Do not pick one of several possible placements, even if it looks convenient.
            mapping = {width - 1: length - 1}
        else:
            mapping = {v[0]: i for i, v in enumerate(support)}
        for i, k in mapping.items():
            snap = snapshots[k]
            rows[i]["files"][path] = snap.digest
            rows[i]["observations"][path] = {"version": snap.seq, "file": snap.name}
        for s in local:
            result.append(
                Series(
                    tuple(s.points[mapping[i]] if i in mapping else None for i in range(width)), s.draft
                )
            )
    return result, rows, summaries
