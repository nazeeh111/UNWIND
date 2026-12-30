"""Narrow file adapters. Patch addressed text spans and verify a second parse."""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import re
import zipfile
from dataclasses import dataclass
from html import escape
from pathlib import PurePosixPath
from xml.parsers import expat

from . import Stop, require
from .causal import same, scalar

SUPPORTED = {".md", ".txt", ".json", ".csv", ".ics", ".eml", ".docx", ".xlsx"}
MAX_FILE = 8 * 1024 * 1024
MAX_FIELDS = 6000
OFFICE = {".docx", ".xlsx"}


def suffix(path):
    return PurePosixPath(path).suffix.lower()


def clean(value):
    require(
        isinstance(value, str) and not re.search(r"[\r\n\x00-\x08\x0b-\x1f\x7f]", value),
        "This field needs a single line of plain text.",
    )
    return value


def encode_line(value):
    return clean(value)


@dataclass
class Span:
    start: int
    end: int
    value: object
    encode: object = encode_line


class Part:
    def __init__(self, data):
        self.data = data
        self.spans = {}
        self.formulas = {}
        self.numbers = set()

    def add(self, key, start, end, value, encode=encode_line):
        require(0 <= start <= end <= len(self.data), "Invalid document boundary.")
        require(key not in self.spans, "Two fields have the same address.")
        require(scalar(value) and len(key) <= 480, "Field too large to inspect.")
        require(len(self.spans) < MAX_FIELDS, "Too many fields in this file.")
        self.spans[key] = Span(start, end, value, encode)

    def render(self, changes, populate=(), reference=None):
        chunks, at = [], 0
        for key, span in sorted(self.spans.items(), key=lambda e: e[1].start):
            if key not in changes or (key not in populate and same(span.value, changes[key])):
                continue
            require(at <= span.start, "Overlapping changes.")
            value = span.encode(changes[key])
            if type(self.data) is bytes:
                value = value.encode("utf-8")
            if reference and key in self.numbers and key in reference.numbers:
                old = reference.spans[key]
                # Preserve a returning numeric literal's decimal spelling, e.g. 119.70.
                # Never copy an element, formula, format or neighboring field.
                if same(old.value, changes[key]):
                    raw = reference.data[old.start : old.end]
                    if re.fullmatch(rb"-?\d{1,15}(?:\.\d{1,8})?", raw):
                        value = raw
            chunks.extend((self.data[at : span.start], value))
            at = span.end
        chunks.append(self.data[at:])
        return self.data[:0].join(chunks)


class Document:
    def __init__(self, name, raw, parts, bom=b""):
        self.name, self.raw, self.parts, self.bom = name, raw, parts, bom
        self.local_message = any(getattr(p, "local_message", False) for p in parts.values())
        self.fields = {}
        self.formulas = {}
        self.numbers = set()
        self.empty_results = set()
        for part in parts.values():
            self.formulas.update(part.formulas)
            self.numbers.update(part.numbers)
            self.empty_results.update(
                k for k in part.formulas if part.spans[k].start == part.spans[k].end
            )
            for key, span in part.spans.items():
                require(key not in self.fields, "Unclear field identity.")
                self.fields[key] = span.value
        require(
            0 < len(self.fields) <= MAX_FIELDS, f"No supported fields or too many fields in {name}."
        )

    def patch(self, changes, *, reference=None):
        require(
            changes.keys() <= self.fields.keys() and all(scalar(v) for v in changes.values()),
            "The requested field is missing or its new value is too large.",
        )
        if all(same(self.fields[k], v) for k, v in changes.items()):
            return self.raw
        populate = set()
        if self.formulas:
            from .causal import edges
            from .sheets import order

            # Populate only empty caches on the transitive path from a
            # changed input. Leave unrelated empty result slots untouched.
            reached = {k for k, v in changes.items() if not same(self.fields[k], v)}
            for key in order(self.formulas):
                if edges(self.formulas[key]["expr"]) & reached:
                    reached.add(key)
            populate = reached & self.empty_results
            changes = {**{k: self.fields[k] for k in populate}, **changes}
        if "" in self.parts:
            data = self.bom + self.parts[""].render(changes).encode("utf-8")
        else:
            output = io.BytesIO()
            with zipfile.ZipFile(io.BytesIO(self.raw)) as src, zipfile.ZipFile(output, "w") as dst:
                dst.comment = src.comment
                for item in src.infolist():
                    p = self.parts.get(item.filename)
                    sample = reference.parts.get(item.filename) if reference else None
                    data = p.render(changes, populate, sample) if p else src.read(item)
                    dst.writestr(item, data)
            data = output.getvalue()
        parsed = parse(self.name, data)
        require(parsed.formulas == self.formulas, "A worksheet rule would change.")
        require(not parsed.empty_results & populate, "A worksheet cache is incomplete.")
        after = parsed.fields
        expected = {**self.fields, **changes}
        require(
            after.keys() == expected.keys() and all(same(after[k], v) for k, v in expected.items()),
            f"Readback failed for {self.name}. The proposed change was held.",
        )
        return data


def lines(text):
    pos = 0
    for i, raw in enumerate(text.splitlines(keepends=True), 1):
        line = raw.rstrip("\r\n")
        yield i, pos, line
        pos += len(raw)


def plain(text):
    p = Part(text)
    # Named lines survive reordering. Unlabelled lines retain their address.
    labels = {}
    for _i, _start, line in lines(text):
        m = re.match(r"^(?:[-*]\s+)?([^:#\n]{1,60}):[ \t]+", line)
        if m and m[1].strip():
            label = m[1].strip()
            labels[label] = labels.get(label, 0) + 1
    for i, start, line in lines(text):
        m = re.match(r"^(?:[-*]\s+)?([^:#\n]{1,60}):[ \t]+", line)
        if m and labels.get(m[1].strip()) == 1 and not re.fullmatch(r"Line \d+", m[1].strip()):
            p.add(m[1].strip(), start + m.end(), start + len(line), line[m.end() :])
        elif line:
            p.add(f"Line {i}", start, start + len(line), line)
    return p


def draft(text):
    p = Part(text)
    sep = re.search(r"\r?\n\r?\n", text)
    require(sep, "A draft must have headers and a body.")
    headers = {}
    for _i, start, line in lines(text[: sep.start()]):
        k, _, value = line.partition(":")
        k = k.lower()
        require(k and not k[0].isspace() and k not in headers, "Unsupported mail headers.")
        headers[k] = value.strip().lower()
        if k == "subject" and "=?" not in value:
            p.add("Subject", start + len(line) - len(value.lstrip()), start + len(line), value.lstrip())
    # A local composition exported by a text editor may only have To and
    # Subject. Its delivery status is unknown. Mark every write for separate
    # disclosure and refuse any sender, date, transport or status header.
    p.local_message = "x-unsent" not in headers
    if p.local_message:
        require(
            headers.get("to")
            and headers.get("subject")
            and headers.keys()
            <= {"to", "subject", "mime-version", "content-type", "content-transfer-encoding"},
            "Choose a plain draft with a local composition header.",
        )
    require(
        (headers.get("x-unsent") == "1" or p.local_message)
        and headers.get("content-type", "text/plain").split(";")[0].strip() == "text/plain"
        and headers.get("content-transfer-encoding", "8bit") in ("8bit", "7bit")
        and "received" not in headers
        and "dkim-signature" not in headers,
        "Only plain, unsent .eml drafts can change.",
    )
    for i, start, line in lines(text[sep.end() :]):
        if line:
            p.add(f"Body {i}", sep.end() + start, sep.end() + start + len(line), line)
    return p


def ical_date(v):
    clean(v)
    for fmt in ("%Y%m%d", "%Y%m%dT%H%M%SZ", "%Y%m%dT%H%M%S"):
        try:
            if dt.datetime.strptime(v, fmt).strftime(fmt) == v:
                return v
        except ValueError:
            pass
    raise Stop("Check the calendar date and time.")


def calendar(text):
    p = Part(text)
    logical = []
    for _i, start, line in lines(text):
        if line.startswith((" ", "\t")) and logical:
            logical[-1][1] += line[1:]
            logical[-1][2] = start + len(line)
        else:
            logical.append([start, line, start + len(line)])
    require(
        logical
        and logical[0][1].upper() == "BEGIN:VCALENDAR"
        and logical[-1][1].upper() == "END:VCALENDAR",
        "Invalid calendar file.",
    )
    event = None
    all_events = []
    nested = 0
    for start, line, stop in logical:
        prop, _, v = line.partition(":")
        k = prop.split(";")[0].upper()
        if k == "METHOD":
            raise Stop("A calendar invitation is outside the local file scope.")
        if line.upper() == "BEGIN:VEVENT":
            require(event is None, "Nested calendar event.")
            event = {}
        elif line.upper() == "END:VEVENT":
            require(event and "UID" in event, "Calendar event has no unique identifier.")
            all_events.append(event)
            event = None
        elif event is not None:
            if k == "BEGIN":
                nested += 1
            elif k == "END":
                nested -= 1
            elif not nested:
                require(
                    k not in {"RRULE", "EXDATE", "RECURRENCE-ID", "RDATE", "ATTENDEE", "ORGANIZER"},
                    "Shared or recurring calendar events need review in Calendar.",
                )
                if k in {"UID", "SUMMARY", "DESCRIPTION", "LOCATION", "DTSTART", "DTEND"}:
                    require(
                        k not in event and text[start : start + len(prop) + 1] == prop + ":",
                        "Ambiguous calendar property.",
                    )
                    event[k] = (start + len(prop) + 1, stop, v)
    require(event is None and nested == 0, "Incomplete calendar event.")
    for ev in all_events:
        uid = ev["UID"][2]
        require(uid and len(uid) < 250, "Calendar UID missing.")
        times = []
        for k, (start, stop, raw) in ev.items():
            if k == "UID":
                continue
            prefix = text[text.rfind("\n", 0, start) + 1 : start]
            if k in {"DTSTART", "DTEND"}:
                ical_date(raw)
                times.append((k, raw, prefix))

                def encode(value, old=raw):
                    require(len(clean(value)) == len(old), "The calendar date type changed.")
                    return ical_date(value)

                value = raw
            else:
                value = re.sub(r"\\([\\,;nN])", lambda m: "\n" if m[1] in "nN" else m[1], raw)

                def encode(value, lead=prefix):
                    require(
                        type(value) is str and "\r" not in value and "\x00" not in value,
                        "Invalid calendar text.",
                    )
                    value = (
                        value.replace("\\", "\\\\")
                        .replace("\n", "\\n")
                        .replace(";", "\\;")
                        .replace(",", "\\,")
                    )
                    out, width = [], len(lead.encode())
                    for c in value:
                        size = len(c.encode())
                        if size + width > 75:
                            out.append("\r\n ")
                            width = 1
                        out.append(c)
                        width += size
                    return "".join(out)

            p.add(f"{uid}/{k}", start, stop, value, encode)
        if len(times) == 2:
            (_, end, ep), (_, begin, bp) = sorted(times)
            require(
                ep[5:] == bp[7:] and len(end) == len(begin) and begin < end,
                "The calendar start and end need a matching time zone and a positive duration.",
            )
    return p


def csv_field(value, quoted=False):
    clean(value)
    require(not value.lstrip().startswith(("=", "+", "-", "@")), "A CSV formula cannot be inserted.")
    if quoted or any(c in value for c in '",'):
        return '"' + value.replace('"', '""') + '"'
    return value


def csv_layout(header, rows):
    """Use a conventional, unique identifier when present, else position.

    This address is for splicing only. Evidence matching always uses the
    distinct owner and value keys the user confirms, never the row position.
    """
    names = {
        "name",
        "person",
        "item",
        "id",
        "member",
        "volunteer",
        "record id",
        "person id",
        "guest",
        "full name",
    }
    index = next(
        (
            i
            for i, k in enumerate(header)
            if k.casefold() in names
            and all(row[i] for row in rows)
            and len({row[i] for row in rows}) == len(rows)
        ),
        None,
    )
    keys = [row[index] if index is not None else "Record " + str(i + 1) for i, row in enumerate(rows)]
    return index, keys


def table(text):
    p = Part(text)
    pattern = re.compile(r'(?:"(?:[^"]|"")*"|[^",\r\n]*)(?=,|$)')
    header = None
    records = []
    for _i, start, line in lines(text):
        if not line:
            continue
        row = next(csv.reader([line], strict=True))
        require(2 <= len(row) <= 200, "Use a comma-separated table with a header and row names.")
        if header is None:
            header = row
            require(len(set(row)) == len(row) and all(row), "Each column needs a different name.")
            continue
        require(len(row) == len(header), "This table needs the same number of columns on each row.")
        records.append((row, start, line))
        require(len(records) <= MAX_FIELDS, "Too many CSV records.")
    require(header and records, "A table needs at least one record.")
    key_index, labels = csv_layout(header, [r[0] for r in records])
    for identifier, (row, start, line) in zip(labels, records, strict=True):
        pos = 0
        for j, value in enumerate(row):
            m = pattern.match(line, pos)
            require(m, "Multiline cells are outside the current CSV scope.")
            pos = m.end() + 1
            if j != key_index and not value.lstrip().startswith(("=", "+", "-", "@")):
                quoted = m[0].startswith('"')
                p.add(
                    identifier + " / " + header[j],
                    start + m.start(),
                    start + m.end(),
                    value,
                    lambda v, q=quoted: csv_field(v, q),
                )
    return p


def json_doc(text):
    p = Part(text)

    def pairs(items):
        require(len(items) == len(dict(items)), "Duplicate JSON keys.")
        return dict(items)

    data = json.loads(
        text,
        object_pairs_hook=pairs,
        parse_constant=lambda x: (_ for _ in ()).throw(Stop("Nonfinite JSON number.")),
    )
    decoder = json.JSONDecoder()

    def skip(i):
        while i < len(text) and text[i] in " \r\n\t":
            i += 1
        return i

    def visit(item, key, i, depth):
        require(depth < 48, "This JSON is too deeply nested.")
        i = skip(i)
        if type(item) in (dict, list):
            j = skip(i + 1)
            for k, child in item.items() if type(item) is dict else enumerate(item):
                if type(item) is dict:
                    _, j = decoder.raw_decode(text, j)
                    j = skip(j) + 1
                part = str(k).replace("~", "~0").replace("/", "~1")
                j = skip(visit(child, key + "/" + part, j, depth + 1))
                if text[j] == ",":
                    j = skip(j + 1)
            return j + 1
        _, end = decoder.raw_decode(text, i)
        if scalar(item) and item is not None:
            value_type = type(item)

            def encode(value, typ=value_type):
                require(type(value) is typ, "This JSON edit changes the field type.")
                return json.dumps(value, ensure_ascii=False)

            p.add(key or "(value)", i, end, item, encode)
        return end

    visit(data, "", 0, 0)
    return p


WORD = "http://schemas.openxmlformats.org/wordprocessingml/2006/main|"
SHEET = "http://schemas.openxmlformats.org/spreadsheetml/2006/main|"


def xmlpart(payload, member, is_word):
    p = Part(payload)
    parser = expat.ParserCreate(encoding="utf-8", namespace_separator="|")
    stack, values = [], []
    formulas, caches = {}, {}
    sheet = member.split("/")[-1][:-4]
    run = 0

    def deny(*args):
        raise Stop("Office file uses an unsupported XML feature.")

    parser.StartDoctypeDeclHandler = parser.ExternalEntityRefHandler = deny
    parser.StartCdataSectionHandler = deny

    def start(name, attrs):
        if name in (WORD + "del", WORD + "ins", WORD + "fldChar", WORD + "instrText"):
            raise Stop("Review tracked changes, fields or formulas in Office first.")
        if name == SHEET + "f":
            require(
                not attrs
                and stack
                and stack[-1][0] == SHEET + "c"
                and stack[-1][1].get("t", "n") == "n",
                "Shared, nonnumeric or array formulas are outside this repair.",
            )
        require(len(stack) < 90, "XML is nested too deeply.")
        stack.append((name, attrs, parser.CurrentByteIndex))
        values.clear()

    def end(name):
        nonlocal run
        tag, attrs, pos = stack.pop()
        if tag == SHEET + "f":
            from .sheets import address, parse_formula

            key = stack[-1][1].get("r", "")
            address(key)
            label = sheet + "!" + key
            require(label not in formulas and label not in p.spans, "Duplicate formula cell.")
            content = "".join(values)
            formulas[label] = {"expr": parse_formula(content, sheet), "text": content}
            return
        if tag not in (WORD + "t", SHEET + "t", SHEET + "v") or not stack:
            return
        at = payload.find(b">", pos) + 1
        stop = parser.CurrentByteIndex
        if at <= 0 or at > stop or (at == stop and tag != SHEET + "v") or payload[at - 2 : at] == b"/>":
            return
        value = "".join(values)
        require(b"<" not in payload[at:stop], "Embedded markup within an Office field.")

        def as_text(v):
            clean(v)
            require(
                v.strip() == v or attrs.get("http://www.w3.org/XML/1998/namespace|space") == "preserve",
                "Spaces at the edge of this run may be hidden.",
            )
            return escape(v)

        if is_word and tag == WORD + "t":
            run += 1
            p.add(f"Text {run}", at, stop, value, as_text)
        elif not is_word:
            cell = next((a for t, a, _ in reversed(stack) if t == SHEET + "c"), {})
            addr = cell.get("r", "")
            if not re.fullmatch("[A-Z]{1,3}[1-9][0-9]{0,6}", addr):
                return
            label = member.split("/")[-1][:-4] + "!" + addr
            if (
                tag == SHEET + "v"
                and cell.get("t", "n") == "n"
                and (label in formulas or re.fullmatch(r"-?\d{1,15}(?:\.\d{1,8})?", value))
            ):
                from .sheets import number

                def numeric(v):
                    return str(number(v))

                if label in formulas:
                    require(label not in caches, "Duplicate formula result.")
                    caches[label] = (at, stop, value, numeric)
                else:
                    p.numbers.add(label)
                    p.add(label, at, stop, number(value), numeric)
            if tag == SHEET + "t" and cell.get("t") == "inlineStr" and stack[-1][0] == SHEET + "is":
                p.add(label, at, stop, value, as_text)

    parser.StartElementHandler = start
    parser.CharacterDataHandler = values.append
    parser.EndElementHandler = end
    parser.Parse(payload, True)
    if not is_word:
        from .sheets import finish

        finish(p, formulas, caches)
    return p


def office(name, raw):
    parts = {}
    word = suffix(name) == ".docx"
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        members = z.infolist()
        names = [m.filename for m in members]
        require(
            len(names) <= 1500
            and len(set(names)) == len(names)
            and sum(m.file_size for m in members) <= 24 * 1024 * 1024
            and "[Content_Types].xml" in names,
            "Invalid or oversized Office archive.",
        )
        for m in members:
            path = m.filename
            require(
                m.compress_type in (0, 8)
                and not m.flag_bits & 1
                and not any(
                    x in path.lower() for x in ("vbaproject", "_xmlsignatures", "externallinks/")
                ),
                "Signed, macro-enabled, encrypted or linked Office file.",
            )
            if (word and path == "word/document.xml") or (
                not word and re.fullmatch(r"xl/worksheets/sheet\d+\.xml", path)
            ):
                parts[path] = xmlpart(z.read(path), path, word)
    return Document(name, raw, parts)


def parse(name, raw):
    ext = suffix(name)
    require(
        ext in SUPPORTED and len(raw) <= MAX_FILE, f"Unsupported type or oversized file. Check {name}."
    )
    try:
        if ext in OFFICE:
            return office(name, raw)
        text = raw.decode("utf-8-sig")
        require("\0" not in text, "This file contains binary data.")
        func = {
            ".txt": plain,
            ".md": plain,
            ".json": json_doc,
            ".csv": table,
            ".ics": calendar,
            ".eml": draft,
        }[ext]
        return Document(
            name, raw, {"": func(text)}, raw[:3] if raw.startswith(b"\xef\xbb\xbf") else b""
        )
    except Stop:
        raise
    except (
        UnicodeError,
        ValueError,
        KeyError,
        RecursionError,
        csv.Error,
        expat.ExpatError,
        zipfile.BadZipFile,
        RuntimeError,
        OverflowError,
    ) as err:
        raise Stop(f"Could not read {name} without losing information.") from err
