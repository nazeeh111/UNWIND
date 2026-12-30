#!/usr/bin/env python3
"""Read-only UNWIND receipt checker. Standalone Python 3.10+, no project imports.

Needs a receipt exported with document bytes. Optionally pin the separately
saved digest. Never opens a path named by the receipt or evaluates source code.
"""

from __future__ import annotations

import argparse
import base64
import csv
import datetime
import hashlib
import io
import itertools
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from collections import defaultdict
from fractions import Fraction
from pathlib import Path

UNKNOWN = object()
SEP = "\x1f"


def check(condition, why):
    if not condition:
        raise ValueError(why)


def hash_bytes(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(obj):
    return json.dumps(
        obj, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")
    ).encode("utf8")


def stamp(obj):
    return hash_bytes(canonical(obj))


def unique(items):
    d = dict(items)
    check(len(d) == len(items), "duplicate JSON key")
    return d


def same(a, b):
    return type(a) is type(b) and a == b


def bounded(a):
    if type(a) is int and abs(a) >= 2**53 or type(a) is str and len(a) > 131072:
        return UNKNOWN
    return a


def transplant(before, after, corrected):
    if same(before, corrected):
        return after
    if same(before, after):
        return corrected
    if any(type(x) is not str for x in (before, after, corrected)):
        return UNKNOWN
    words = re.findall(r"\w+", before)
    if len(words) < 2 or not set(words).intersection(re.findall(r"\w+", corrected)):
        return UNKNOWN
    at = after.find(before)
    if at < 0 or after.find(before, at + 1) >= 0:
        return UNKNOWN
    left, right = after[:at], after[at + len(before) :]
    if left and left[-1].isalnum() and before[0].isalnum():
        return UNKNOWN
    if right and right[0].isalnum() and before[-1].isalnum():
        return UNKNOWN
    return left + corrected + right


def exact(v):
    check(type(v) in (int, str) and re.fullmatch(r"-?\d{1,15}(?:\.\d{1,8})?", str(v)), "bad decimal")
    return Fraction(v)


def nearest_cent(x):
    units, remainder = divmod(abs(x.numerator) * 100, x.denominator)
    return Fraction((units + (2 * remainder >= x.denominator)) * (-1 if x < 0 else 1), 100)


def decimal_value(x):
    check(abs(x) < 10**15, "number out of bounds")
    if x.denominator == 1:
        return int(x)
    scaled = abs(x) * (10**8)
    check(scaled.denominator == 1, "too many decimal places")
    units, fraction = divmod(int(scaled), 10**8)
    s = ("-" if x < 0 else "") + f"{units}.{fraction:08d}".rstrip("0")
    check(len(s.lstrip("-0.").replace(".", "")) <= 15, "too many significant digits")
    return s


def interpret(expr, reads, choices):
    if not isinstance(expr, dict):
        check(type(expr) in (int, bool, str, type(None)) and bounded(expr) is not UNKNOWN, "bad scalar")
        return expr
    if set(expr) == {"ref"}:
        return reads[expr["ref"]]
    if set(expr) == {"var"}:
        return choices[expr["var"]]
    check(set(expr) == {"op", "args"} and isinstance(expr["args"], list), "bad expression")
    name = expr["op"]
    if name == "opaque":
        check(
            len(expr["args"]) == 3
            and all(type(v) in (type(None), bool, int, str) for v in expr["args"][1:]),
            "opaque evidence must be literal",
        )
    fields = [interpret(x, reads, choices) for x in expr["args"]]
    if name == "if":
        test, yes, no = fields
        return yes if test is True else no if test is False else UNKNOWN
    if any(x is UNKNOWN for x in fields):
        return UNKNOWN
    if name == "eq":
        return same(*fields)
    if name == "opaque":
        x, observed, recorded = fields
        return recorded if same(x, observed) else UNKNOWN
    if name == "splice":
        return bounded(transplant(*fields))
    if name in ("sheetAdd", "sheetMultiply", "sheetRound", "sheetDivide"):
        try:
            x, y = map(exact, fields)
            if name == "sheetDivide":
                return decimal_value(x / y) if y != 0 else UNKNOWN
            if name == "sheetRound":
                return decimal_value(nearest_cent(x)) if y == 2 else UNKNOWN
            return decimal_value(x + y if name == "sheetAdd" else x * y)
        except ValueError:
            return UNKNOWN
    if name in ("times", "plus", "atleast", "ceildiv"):
        x, y = fields
        if type(x) is not int or type(y) is not int:
            return UNKNOWN
        if name == "plus":
            return bounded(x + y)
        if name == "times":
            return bounded(x * y)
        if name == "atleast":
            return x >= y
        return bounded((x + y - 1) // y) if y > 0 else UNKNOWN
    if name == "text":
        (v,) = fields
        return str(v) if type(v) in (int, str) else UNKNOWN
    if name == "date":
        source, delta, iso = fields
        if type(source) is not str or type(delta) is not int or type(iso) is not bool:
            return UNKNOWN
        if not re.fullmatch(r"(?:\d{8}|\d{4}-\d{2}-\d{2})", source):
            return UNKNOWN
        try:
            digits = source.replace("-", "")
            value = datetime.date(int(digits[:4]), int(digits[4:6]), int(digits[6:]))
            return (value + datetime.timedelta(days=delta)).strftime("%Y-%m-%d" if iso else "%Y%m%d")
        except (ValueError, OverflowError):
            return UNKNOWN
    if name == "shift":
        value, days = fields
        if type(value) is not str or type(days) is not int:
            return UNKNOWN
        fmt = {8: "%Y%m%d", 10: "%Y-%m-%d", 15: "%Y%m%dT%H%M%S", 16: "%Y%m%dT%H%M%SZ"}.get(len(value))
        if not fmt:
            return UNKNOWN
        try:
            original = datetime.datetime.strptime(value, fmt)
            if original.strftime(fmt) == value:
                return (original + datetime.timedelta(days=days)).strftime(fmt)
        except (OverflowError, ValueError):
            pass
        return UNKNOWN
    check(name in ("replace", "concat", "number", "contains"), "unknown operation")
    if any(type(v) is not str for v in fields):
        return UNKNOWN
    if name == "number":
        (v,) = fields
        return bounded(int(v)) if re.fullmatch("-?[0-9]{1,16}", v) else UNKNOWN
    if name == "concat":
        return bounded("".join(fields))
    if name == "contains":
        return fields[1] in fields[0]
    text, old, new = fields
    return bounded(text.replace(old, new)) if old and text.count(old) == 1 else UNKNOWN


def replay(model, interventions, answers):
    """Enumerate all unpinned finite choices. No decision diagram or planner calls."""
    check(model["schema"] == "unwind.trace/1", "unknown trace")
    variables = model.get("variables", {})
    check(answers.keys() <= variables.keys(), "unknown answer")
    ranges = []
    for k, v in variables.items():
        opts = v["options"]
        if k in answers:
            check(type(answers[k]) is int and 0 <= answers[k] < len(opts), "invalid answer")
            ranges.append([answers[k]])
        else:
            ranges.append(range(len(opts)))
    n = math.prod(map(len, ranges))
    events = model["events"]
    check(
        n <= 1_000_000 and n * len(events) <= 5_000_000,
        "receipt exceeds this checker's independent enumeration limit",
    )
    real = {}
    heads = {}
    for e in events:
        key = e["id"]
        check(key not in real, "duplicate version")
        if e.get("slot") is not None:
            check(e["slot"] == e["path"] + SEP + e["field"], "field/slot disagreement")
            check(e.get("previous") == heads.get(e["slot"]), "version link mismatch")
            heads[e["slot"]] = key
        real[key] = e["observed"]
    check(interventions and interventions.keys() <= real.keys(), "unknown intervention")
    valid = 0
    post = None
    affected, always = set(), set(real)
    reports = {}
    for effect in model.get("external", []):
        check(
            "comparison" not in effect and set(effect["reads"]) <= real.keys(),
            "invalid external evidence",
        )
        if "report" in effect:
            check(effect["report"] in effect["reads"], "unread report")
            reports[effect["report"]] = None
    possible = defaultdict(set)
    for assignments in itertools.product(*ranges):
        env = {
            k: variables[k]["options"][ix]["value"]
            for k, ix in zip(variables, assignments, strict=True)
        }
        actual, alternative = {}, {}
        for e in events:
            key = e["id"]
            recipe = e.get("expr", e["observed"])
            if "contract" in e:
                contract = e["contract"]
                check(
                    same(interpret(contract["expr"], actual, env), contract["expected"]),
                    "contract mismatch",
                )
            original = interpret(recipe, actual, env)
            if not same(original, e["observed"]):
                break
            actual[key] = original
            alternative[key] = interpret(interventions.get(key, recipe), alternative, env)
        else:
            valid += 1
            for name in reports:
                current = alternative[name]
                if valid == 1:
                    reports[name] = current
                elif not same(reports[name], current):
                    reports[name] = UNKNOWN
            for k, ix in zip(variables, assignments, strict=True):
                possible[k].add(ix)
            diff = {k for k, x in alternative.items() if not same(x, actual[k])}
            affected.update(diff)
            always.intersection_update(diff)
            state = {s: alternative[k] for s, k in heads.items()}
            check(all(v is not UNKNOWN for v in state.values()), "indeterminate present")
            if post is not None:
                check(canonical(state) == canonical(post), "multiple possible presents")
            post = state
    check(valid, "no history fits observations and answers")
    changes = {s: (real[k], post[s]) for s, k in heads.items() if not same(real[k], post[s])}
    affected_map = {k: "definite" if k in always else "possible" for k in affected}
    effects = []
    for e in model.get("external", []):
        hits = [k for k in e["reads"] if k in affected]
        if hits or not e["reads"]:
            entry = {**e, "affectedReads": hits}
            if "report" in e:
                name = e["report"]
                value = reports[name]
                entry["comparison"] = {
                    "recorded": real[name],
                    "certain": value is not UNKNOWN,
                    "recalculated": None if value is UNKNOWN else value,
                }
            effects.append(entry)
    forced = {
        k: next(iter(opts)) for k, opts in possible.items() if len(opts) == 1 and k not in answers
    }
    return valid, changes, heads, post, real, affected_map, effects, forced


def sheet_values(root, ns, overrides=None, subset=None, focus=None):
    """Evaluate the worksheet independently with rational numbers."""
    values = {}
    pending = {}
    for cell in root.iter(ns + "c"):
        name = cell.attrib.get("r", "")
        if subset is not None and name not in subset:
            continue
        f = cell.find(ns + "f")
        v = cell.find(ns + "v")
        if f is not None:
            check(
                name not in pending and v is not None and f.text and len(f.text) <= 300,
                "unsupported formula evidence",
            )
            pending[name] = (f.text.upper().strip(), v.text)
        elif (
            v is not None
            and cell.get("t", "n") == "n"
            and v.text
            and re.fullmatch(r"-?\d{1,15}(?:\.\d{1,8})?", v.text)
        ):
            check(name not in values, "duplicate number")
            values[name] = exact(overrides[name] if overrides and name in overrides else v.text)

    def atom(token):
        token = token.strip()
        if re.fullmatch(r"[0-9]{1,15}(?:\.[0-9]{1,4})?", token):
            return exact(token)
        check(re.fullmatch(r"[A-Z]{1,3}[1-9]\d{0,6}", token), "unsupported cell address")
        return values[token]

    def formula(raw):
        s = raw.replace("$", "")
        rounding = re.fullmatch(r"ROUNDUP\(\s*([A-Z]+[0-9]+)\s*/\s*(\d+)\s*,\s*0\s*\)", s)
        if rounding:
            n, k = atom(rounding[1]), int(rounding[2])
            check(k > 0 and n.denominator == 1, "bad divisor or operand")
            whole, remainder = divmod(abs(int(n)), k)
            return Fraction((whole + bool(remainder)) * (-1 if n < 0 else 1))
        series = re.fullmatch(r"SUM\(\s*([A-Z]+)(\d+)\s*:\s*([A-Z]+)(\d+)\s*\)", s)
        if series:
            low, high = int(series[2]), int(series[4])
            check(series[1] == series[3] and 0 <= high - low < 128, "unsupported range")
            return sum(atom(series[1] + str(i)) for i in range(low, high + 1))
        money = re.fullmatch(r"ROUND\((.+),\s*2\s*\)", s)
        if money:
            return nearest_cent(formula(money[1]))
        # Divide at the rightmost operator of the lowest precedence outside parentheses.
        for ops in ("+-", "*/"):
            depth = 0
            for i in range(len(s) - 1, -1, -1):
                c = s[i]
                depth += (c == ")") - (c == "(")
                if depth == 0 and c in ops:
                    left, right = formula(s[:i].strip()), formula(s[i + 1 :].strip())
                    if c == "/":
                        check(right != 0, "division by zero")
                        return left / right
                    return left + right if c == "+" else left - right if c == "-" else left * right
        if s.endswith("%"):
            return formula(s[:-1].strip()) / 100
        if s.startswith("(") and s.endswith(")"):
            return formula(s[1:-1].strip())
        return atom(s)

    while pending:
        before = len(pending)
        for key, (text, saved) in list(pending.items()):
            try:
                computed = formula(text)
            except KeyError:
                continue
            check(
                (abs(computed) < 10**15 if focus is None else computed.numerator.bit_length() <= 256)
                and (overrides or not saved or exact(saved) == computed),
                "incorrect worksheet result",
            )
            values[key] = computed
            del pending[key]
        check(len(pending) < before, "unresolved worksheet input or circular formula")
    if focus is not None:
        return values[focus]
    return {k: decimal_value(v) for k, v in values.items()}


def office(raw, ext, updates, caches=None):
    values = {}
    content = {}
    with zipfile.ZipFile(io.BytesIO(raw)) as f:
        names = f.namelist()
        check(len(names) == len(set(names)) <= 1500, "bad Office archive")
        check(sum(i.file_size for i in f.infolist()) <= 24 * 1024 * 1024, "Office archive too large")
        for name in names:
            body = f.read(name)
            if not (
                ext == ".docx"
                and name == "word/document.xml"
                or ext == ".xlsx"
                and re.fullmatch(r"xl/worksheets/sheet[0-9]+\.xml", name)
            ):
                content[name] = hash_bytes(body)
                continue
            check(b"<!DOCTYPE" not in body and b"\x00" not in body, "unsupported XML")
            root = ET.fromstring(body)

            def visit(key, el, number=False):
                if key not in updates:
                    return
                check(key not in values, "ambiguous XML address")
                values[key] = int(el.text) if number else el.text
                el.text = "UNWIND_FIELD"

            if ext == ".docx":
                ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
                texts = (x for x in root.iter(ns + "t") if x.text)
                for n, el in enumerate(texts, 1):
                    visit("Text " + str(n), el)
            else:
                ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
                numbers = sheet_values(root, ns)
                for cell in root.iter(ns + "c"):
                    key = Path(name).stem + "!" + cell.attrib.get("r", "")
                    if caches is not None and cell.find(ns + "f") is not None:
                        el = cell.find(ns + "v")
                        check(key not in caches, "duplicate stored result")
                        caches[key] = (
                            cell.find(ns + "f").text,
                            decimal_value(exact(el.text)) if el.text else None,
                        )
                    if key in updates:
                        typ = cell.attrib.get("t", "n")
                        check(typ in ("inlineStr", "n"), "unsupported cell type")
                        el = cell.find(ns + "v" if typ == "n" else ns + "is/" + ns + "t")
                        check(el is not None, "missing cell text")
                        if typ == "n":
                            check(key not in values, "repeated worksheet key")
                            values[key] = numbers[cell.attrib["r"]]
                            el.text = "UNWIND_FIELD"
                        else:
                            visit(key, el)
            content[name] = hash_bytes(ET.tostring(root))
    return values, content


def extract(raw, name, updates):
    """Read addressed values and normalize them out to compare the entire remaining document."""
    ext = Path(name).suffix.lower()
    if ext in (".docx", ".xlsx"):
        return office(raw, ext, updates)
    text = raw.decode("utf-8-sig")
    values = {}
    mask = "UNWIND_FIELD"

    def take(key, v):
        if key not in updates:
            return v
        check(key not in values, "ambiguous field")
        values[key] = v
        return mask

    if ext == ".json":

        def visit(item, key=""):
            if isinstance(item, dict):
                return {
                    k: visit(v, key + "/" + k.replace("~", "~0").replace("/", "~1"))
                    for k, v in item.items()
                }
            if isinstance(item, list):
                return [visit(v, f"{key}/{i}") for i, v in enumerate(item)]
            return take(key or "(value)", item)

        data = visit(json.loads(text, object_pairs_hook=unique))
        return values, data
    if ext == ".csv":
        rows = list(csv.reader(io.StringIO(text, newline=""), strict=True))
        header = next(r for r in rows if r)
        body = [r for r in rows[rows.index(header) + 1 :] if r]
        column, ids = csv_ids(header, body)
        for name, row in zip(ids, body, strict=True):
            for i in range(len(row)):
                if i != column:
                    row[i] = take(name + " / " + header[i], row[i])
        return values, rows
    if ext == ".ics":
        items = re.sub(r"\r?\n[ \t]", "", text).splitlines()
        pos = 0
        while pos < len(items):
            if items[pos].upper() != "BEGIN:VEVENT":
                pos += 1
                continue
            end = next(j for j in range(pos + 1, len(items)) if items[j].upper() == "END:VEVENT")
            uid = next(x.split(":", 1)[1] for x in items[pos:end] if x.upper().startswith("UID:"))
            layer = 0
            for j in range(pos + 1, end):
                prefix, _, data = items[j].partition(":")
                key = prefix.split(";")[0].upper()
                if key == "BEGIN":
                    layer += 1
                if key == "END":
                    layer -= 1
                address = uid + "/" + key
                if layer or address not in updates:
                    continue
                data = re.sub(r"\\([nN\\;,])", lambda m: "\n" if m[1].lower() == "n" else m[1], data)
                items[j] = prefix + ":" + take(address, data)
            pos = end + 1
        return values, items
    lines = text.splitlines(keepends=True)
    if ext == ".eml":
        sep = next(i for i, line in enumerate(lines) if not line.rstrip("\r\n"))
        local_copy(lines[:sep])
    else:
        check(ext in (".txt", ".md"), "unknown document")
    for i, line in enumerate(lines):
        body = line.rstrip("\r\n")
        prefix = ""
        if ext == ".eml":
            if i < sep and body.lower().startswith("subject:"):
                key = "Subject"
                prefix = body[: len(body) - len(body.split(":", 1)[1].lstrip())]
            elif i > sep:
                key = "Body " + str(i - sep)
            else:
                continue
        else:
            key = f"Line {i + 1}"
            m = re.match(r"^(?:[-*]\s+)?([^:#\n]{1,60}):[ \t]+", body)
            if m and m[1].strip() in updates:
                key = m[1].strip()
                prefix = m[0]
        lines[i] = prefix + take(key, body[len(prefix) :]) + line[len(body) :]
    return values, lines


def csv_ids(header, data):
    for column, name in enumerate(header):
        if name.casefold() not in (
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
        ):
            continue
        ids = [r[column] for r in data]
        if all(ids) and len(ids) == len(set(ids)):
            return column, ids
    return -1, [f"Record {i + 1}" for i in range(len(data))]


def alignment_check(receipt, changes, objects):
    """Reconstruct the evidence graph directly from the two CSVs.

    Check a single matching, then compute reachability by repeated searches.
    A move to another row's partner is possible iff the owner can get back.
    Compute write eligibility by following the old owners one chain at a time.
    """
    p = receipt["prepare"]["plan"]
    a = p["alignment"]
    req = p["request"]
    target, index, column, anchors = (req[k] for k in ("target", "index", "column", "anchors"))
    check(target != index and index not in p["writes"], "index was changed")

    def csv_data(name, key_name):
        key = p["files"][name]
        raw = base64.b64decode(objects[key], validate=True)
        check(hash_bytes(raw) == key and len(raw) <= 8 * 1024 * 1024, "bad matching evidence")
        rows = [
            r for r in csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True) if r
        ]
        header, *lines = rows
        check(
            len(set(header)) == len(header) and all(len(r) == len(header) for r in lines),
            "ambiguous input",
        )
        pos = header.index(req.get(key_name, header[0]))
        byname = unique([(r[pos], dict(zip(header, r, strict=True))) for r in lines])
        check(all(byname), "missing identifier")
        return header, byname, csv_ids(header, lines)[1]

    h1, left, labels = csv_data(target, "ownerKey")
    h2, right, _ = csv_data(index, "indexKey")
    owner_key = req.get("ownerKey", h1[0])
    index_key = req.get("indexKey", h2[0])
    amap = req.get("anchorMap", {k: k for k in anchors})
    check(
        (a["ownerKey"], a["indexKey"], a["anchorMap"]) == (owner_key, index_key, amap),
        "unconfirmed columns",
    )
    check(
        set(anchors) == set(amap)
        and len(set(amap.values())) == len(anchors)
        and set(anchors) <= set(h1) - {column}
        and set(amap.values()) <= set(h2) - {index_key},
        "invalid clues",
    )
    people, values = list(left), sorted(right)
    n = len(people)
    check(
        0 < n == len(values) <= 512 and column in h1 and column != owner_key and anchors,
        "bad assignment dimensions",
    )
    check(
        a["owners"] == people
        and a["values"] == values
        and a["anchors"] == anchors
        and a["target"] == target
        and a["index"] == index
        and a["column"] == column,
        "different repair scope",
    )
    binding = {k: v for k, v in p["answers"].items() if k.startswith("bind.")}
    check(
        a["answers"] == binding and binding.keys() <= {f"bind.{i}" for i in range(n)}, "unknown answer"
    )
    match = a["assignment"]
    check(sorted(match) == list(range(n)), "not a bijection")
    owner = {v: i for i, v in enumerate(match)}
    eligible = []
    for i, row in enumerate(people):
        allowed = set()
        for v, val in enumerate(values):
            if not all(
                not left[row][f] or not right[val][amap[f]] or left[row][f] == right[val][amap[f]]
                for f in anchors
            ):
                continue
            if binding.get(f"bind.{i}", v) == v:
                allowed.add(owner[v])
        check(i in allowed, "an observation disagrees with the proposed matching")
        eligible.append(allowed)
    walks = []
    for i in range(n):
        found = {i}
        todo = [i]
        while todo:
            v = todo.pop()
            todo.extend(eligible[v] - found)
            found.update(eligible[v])
        walks.append(found)
    choices = [[j for j in own if i in walks[j]] for i, own in enumerate(eligible)]
    forced = {i: values[match[i]] for i in range(n) if len(choices[i]) == 1}
    current = [left[k][column] for k in people]
    old_owner = unique([(v, i) for i, v in enumerate(current) if v])
    check(
        old_owner.keys() <= right.keys() and a["original"] == current,
        "values outside stated population",
    )

    def free(row):
        seen = set()
        while row not in seen:
            if row not in forced:
                return False
            seen.add(row)
            row = old_owner.get(forced[row])
            if row is None:
                return True
        return True

    releasable = {i: v for i, v in forced.items() if current[i] != v and free(i)}
    check(len(releasable) == a["released"] and len(forced) == a["known"], "wrong safe subset")
    check(req.get("partial") or len(forced) == n, "unresolved assignments")
    check(len(a["rows"]) == n, "missing rows")
    for i, r in enumerate(a["rows"]):
        state = (
            "open"
            if i not in forced
            else "same"
            if current[i] == forced[i]
            else "change"
            if i in releasable
            else "held"
        )
        check(
            r["id"] == i
            and r["name"] == people[i]
            and r["value"] == forced.get(i)
            and r["status"] == state
            and r["possibilities"] == len(choices[i]),
            "wrong projected owner",
        )
    expected = {
        target + SEP + labels[i] + " / " + column: (current[i], v) for i, v in releasable.items()
    }
    observed = {
        k: v for k, v in changes.items() if k.startswith(target + SEP) and k.endswith(" / " + column)
    }
    check(expected == observed, "incorrect assignment write set")
    omitted = [
        {"path": item["path"], "field": item["field"]} for item in a["links"] if not item["include"]
    ]
    check(
        omitted == a["deferred"] and a["follow"] == bool(req.get("follow")),
        "wrongly reported skipped changes",
    )
    check(
        all(c["path"] + SEP + c["field"] not in changes for c in omitted + a["unpaired"]),
        "unapproved linked edit",
    )
    if not req.get("follow"):
        check(not any(item["include"] for item in a["links"]), "off-scope copy")
    if req.get("follow"):
        for item in a["links"]:
            i = item["row"]
            key = item["path"] + SEP + item["field"]
            identifier = hash_bytes(key.encode())
            check(
                identifier == item["id"]
                and item["include"] == (identifier not in req.get("exclude", [])),
                "inconsistent reference approval",
            )
            if not item["include"]:
                check(key not in changes, "a deferred edit was made")
                continue
            check(
                i in releasable
                and item["before"] == item["prefix"] + current[i] + item["suffix"]
                and item["after"] == item["prefix"] + releasable[i] + item["suffix"]
                and changes[key] == (item["before"], item["after"]),
                "wrong linked replacement",
            )
    return {
        "rows": n,
        "unique": len(forced),
        "safe_writes": len(releasable),
        "undecided": n - len(forced),
    }


def check_offer(receipt, model, edit, changes):
    """Check a prospective proposal without the UNWIND planner or binder."""
    plan = receipt["prepare"]["plan"]
    report = plan["proposal"]
    packet = plan["request"]["packet"]
    check(
        packet["schema"] == "unwind.proposal/1"
        and packet["key"] == report["key"]
        and packet["actor"] == report["actor"]
        and not plan["answers"],
        "proposal identity",
    )
    byid = {e["id"]: e for e in model["events"]}
    past, now = {}, {}
    missing = set()
    for e in model["events"]:
        slot = e.get("slot")
        if slot is None or e["id"] in edit:
            continue
        now[slot] = e
        if e["seq"] <= report["observedSeq"]:
            past[slot] = e
        elif e["observed"] is None:
            missing.add(slot)
    old = {e["id"]: e["observed"] for e in past.values() if e["observed"] is not None}
    fresh = {k: now[byid[k]["slot"]] for k in old}
    values = {k: e["observed"] for k, e in fresh.items()}

    def references(expr):
        if type(expr) is not dict:
            return set()
        if "ref" in expr:
            return {expr["ref"]}
        return set().union(*(references(x) for x in expr["args"]))

    def bind(expr):
        if type(expr) is not dict:
            return expr
        if "ref" in expr:
            return {"ref": fresh[expr["ref"]]["id"]}
        return {"op": expr["op"], "args": [bind(x) for x in expr["args"]]}

    held = set()
    needed = set()
    rows = []
    destinations = set()
    check(len(packet["writes"]) == len(report["rows"]), "missing proposal edits")
    for i, (w, row) in enumerate(zip(packet["writes"], report["rows"], strict=True)):
        k = w["target"]
        test = w.get("when", True)
        group = w.get("group", "together")
        check(k in old and k not in destinations, "unobserved or repeated target")
        destinations.add(k)
        check(
            row["target"] == k
            and row["group"] == group
            and row["id"] == "unwind.offer." + str(i)
            and row["current"] == fresh[k]["id"]
            and same(row["before"], values[k])
            and row["path"] + SEP + row["field"] == byid[k]["slot"],
            "different proposal destination",
        )
        reads = references(w["expr"]) | references(test)
        needed.update(reads | {k})
        check(
            interpret(test, old, {}) is True
            and same(w["proposed"], interpret(w["expr"], old, {}))
            and same(w["proposed"], row["offered"])
            and type(w["proposed"]) is type(old[k]),
            "agent calculation at observation time",
        )
        value = interpret(w["expr"], values, {})
        stale = sorted(x for x in reads if fresh[x]["id"] != x)
        check(stale == row["readChanges"], "source changes differ")
        if (
            fresh[k]["id"] != k
            or interpret(test, values, {}) is not True
            or type(value) is not type(old[k])
            or any(values[r] is None or byid[r]["slot"] in missing for r in reads)
        ):
            held.add(group)
        rows.append((k, test, group, value, w, row))
    deferred = set(plan["request"].get("defer", []))
    check(
        not report["pending"] and set(report["held"]) == held and held <= deferred,
        "unsettled proposal groups",
    )
    active = {}
    for k, test, group, value, w, row in rows:
        check(row["deferred"] == (group in deferred), "wrong group decision")
        addr = byid[k]["slot"]
        if group in held:
            check(row["after"] is None and row["status"] == "held", "a group must wait together")
        else:
            check(same(row["after"], value) and row["status"] != "held", "wrong rebound proposal")
        equal = same(value, values[k])
        tracked = bool(references(w["expr"]) | references(test))
        if group in deferred or (equal and not tracked):
            check(addr not in changes, "unapproved assistant write")
            continue
        if equal:
            check(row["status"] == "link" and addr not in changes, "unreported new calculation")
        alias = row["id"]
        expected = bind(w["expr"])
        if test is not True:
            expected = {
                "op": "if",
                "args": [bind(test), expected, {"op": "opaque", "args": [False, True, w["proposed"]]}],
            }
        check(
            byid[alias]["previous"] == k
            and byid[alias]["slot"] == addr
            and same(byid[alias]["observed"], old[k])
            and canonical(expected) == canonical(edit[alias])
            and (equal or canonical(changes[addr]) == canonical([values[k], value])),
            "wrong prospective calculation",
        )
        active[alias] = k
    check(
        active.keys() == edit.keys()
        and {byid[k]["slot"] for k in active if byid[k]["slot"] in changes} == changes.keys(),
        "different prospective write set",
    )
    check({x["id"] for x in report["sources"]} == needed, "source scope")
    for x in report["sources"]:
        k = x["id"]
        name, field = x["path"], x["field"]
        check(
            byid[k]["slot"] == name + SEP + field
            and x["current"] == fresh[k]["id"]
            and same(x["before"], old[k])
            and same(x["now"], values[k])
            and x["currentHash"] == plan["files"].get(name),
            "input witness mismatch",
        )
        for digest, value in ((x["originalHash"], old[k]), (x["currentHash"], values[k])):
            if value is None:
                continue
            raw = base64.b64decode(receipt["objects"][digest], validate=True)
            check(len(raw) <= 8 * 1024 * 1024 and hash_bytes(raw) == digest, "assistant source bytes")
            actual, _ = extract(raw, name, {field: value})
            check(same(actual[field], value), "assistant source value")
    committed = receipt["commit"]["lineage"]
    check(
        len(committed) == len(active)
        and {e["slot"] for e in committed} == {byid[k]["slot"] for k in active},
        "incomplete prospective links",
    )
    for item in committed:
        key = next(a for a in active if byid[a]["slot"] == item["slot"])
        check(
            item["previous"] == active[key]
            and bool(item.get("sameValue")) == (item["slot"] not in changes),
            "wrong target version in prospective calculation",
        )
        check(
            canonical(item["expr"]) == canonical(edit[key]),
            "future calculation differs from rebound expression",
        )
    return active


def dependencies(raw):
    text = raw.upper().replace("$", "").strip()
    cells = set(re.findall(r"[A-Z]{1,3}[1-9][0-9]{0,6}", text))
    series = re.fullmatch(r"SUM\(\s*([A-Z]+)(\d+)\s*:\s*([A-Z]+)(\d+)\s*\)", text)
    if series:
        start, end = int(series[2]), int(series[4])
        check(series[1] == series[3] and start <= end < start + 128, "bad range")
        cells.update(series[1] + str(i) for i in range(start, end + 1))
    return cells


def dependency_closure(formulas, cell):
    reached = set()
    queue = [cell]
    while queue:
        key = queue.pop()
        if key in formulas:
            for ref in dependencies(formulas[key]) - reached:
                reached.add(ref)
                queue.append(ref)
    return reached


def sheet_xml(receipt, path, sheet):
    check(re.fullmatch(r"sheet[0-9]+", sheet), "invalid worksheet")
    key = receipt["prepare"]["before"][path]
    raw = base64.b64decode(receipt["objects"][key], validate=True)
    check(hash_bytes(raw) == key and len(raw) <= 8 * 1024 * 1024, "wrong input evidence")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        xml = z.read("xl/worksheets/" + sheet + ".xml")
    check(b"<!DOCTYPE" not in xml and b"\x00" not in xml, "unsupported input XML")
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    book = ET.fromstring(xml)
    formulas = {
        c.get("r"): c.findtext(ns + "f") for c in book.iter(ns + "c") if c.find(ns + "f") is not None
    }
    return book, ns, formulas


def verify_input_set(book, ns, target, codes, original, choices, upstream, changes, line, info):
    """Independently delimit all one-cell solutions on the physical worksheet.

    Evaluate the sheet's actual formula text with fractions and bisect each
    allowed literal. Exclude a choice if it changes a separate formula result.
    """
    import bisect

    qty = target.split("!")[1]
    sheet = target.split("!")[0] + "!"
    cone = dependency_closure(codes, qty)
    active = cone | {qty}
    check(len(active) <= 96 and len(cone - codes.keys()) <= 32, "inverse proof too large")
    literals = {sheet + x for x in cone - codes.keys()}
    check(literals == upstream.keys(), "unreported worksheet input")
    for key in active & codes.keys():
        expr = codes[key].upper().replace("$", "")
        check(
            ("-" not in expr and "/" not in expr and "." not in expr and "%" not in expr)
            or re.fullmatch(r"ROUNDUP\(\s*[A-Z]{1,3}[0-9]+\s*/\s*[1-9]\d*\s*,\s*0\s*\)", expr),
            "non-monotonic inverse expression",
        )
    fixed = {
        p["spans"][-1][0]
        for p in info["links"]
        if p["path"] == info["inverse"]["path"] and p["role"] != "quantity"
    }
    requested = info["quantity"]
    range_size = 1000000
    edits = {
        addr[len(line + sheet) :]: pair[1]
        for addr, pair in changes.items()
        if addr.startswith(line + sheet)
    }
    unchanged = {
        label: v for label, v in edits.items() if label not in codes and sheet + label not in literals
    }
    valid = []
    for field in sorted(literals - fixed):
        col = field.split("!")[1]
        check(type(original[col]) is int and 1 <= original[col] <= range_size, "bad input domain")

        def output(n, changed=col):
            return sheet_values(book, ns, {changed: n}, active, qty)

        # Count positions below and at the requested value independently.
        domain = range(1, range_size + 1)
        lo = bisect.bisect_left(domain, requested, key=output) + 1
        hi = bisect.bisect_right(domain, requested, key=output)
        check(hi - lo < 12, "unreported packing alternatives")
        for value in range(lo, hi + 1):
            derived = sheet_values(book, ns, {**unchanged, col: value})
            if all(same(derived[k], edits.get(k, original[k])) for k in codes):
                valid.append((field, value, lo, hi))
    check(
        valid == [(s["field"], s["after"], s["low"], s["high"]) for s in choices],
        "missing or invalid packing alternatives",
    )


def check_reversal(receipt):
    """Check a direct byte restoration separately from a later selective reversal."""
    before = receipt["prepare"]
    plan = before["plan"]
    source = receipt.get("sourceRecovery")
    if plan["request"].get("kind") != "reverse":
        check(not source and "reversal" not in plan, "unexpected prior recovery")
        return set(), {}
    check(source and "reversal" in plan, "missing prior recovery evidence")
    original = source["prepare"]
    event = source["commit"]
    prior = plan["reversal"]
    check(
        original["kind"] == "prepare"
        and event["kind"] == "commit"
        and original["id"] == event["id"] == plan["request"]["id"] == prior["id"]
        and stamp(event) == prior["digest"]
        and event["parent"] == stamp(original)
        and original["approval"] == event["approval"] == stamp(original["plan"])
        and original["after"] == event["files"]
        and original["before"] == original["plan"]["files"]
        and original["plan"]["folder"] == plan["folder"]
        and event["seq"] < before["seq"],
        "invalid connection to original recovery",
    )
    check(
        original["stages"].keys() == original["plan"]["writes"].keys()
        and original["after"] == {**original["before"], **original["plan"]["writes"]},
        "inconsistent original file manifest",
    )
    exact = {
        name
        for name in original["stages"]
        if before["before"].get(name) == original["after"][name]
        and before["after"].get(name) == original["before"][name]
    }
    direct = plan["head"] == prior["digest"]
    if direct:
        check(
            before["before"] == original["after"] and before["after"] == original["before"],
            "direct reversal differs from the original bytes",
        )
    check(prior["direct"] is direct, "incorrect reversal scope")
    return exact, {
        "reversal": {
            "source": prior["id"],
            "direct": direct,
            "files_restored_byte_for_byte": len(exact),
        }
    }


def verify_inputs(receipt, info, changes, answers):
    """Test every advertised input choice against the actual saved worksheet."""
    inverse = info["inverse"]
    path = inverse["path"]
    target = inverse["field"]
    sheet, address = target.split("!")
    check(
        re.fullmatch(r"sheet[0-9]+", sheet) and inverse["target"] == info["quantity"],
        "wrong quantity target",
    )
    book, ns, codes = sheet_xml(receipt, path, sheet)
    cells = {x.get("r"): x for x in book.iter(ns + "c")}
    original = sheet_values(book, ns)
    check(
        cells[address].findtext(ns + "f") == inverse["formula"]
        and original[address] == inverse["before"] == info["saved"][-1]["quantity"],
        "quantity formula differs",
    )
    options = inverse["options"]
    check(
        1 <= len(options) <= 12 and len(options) == len({(o["field"], o["after"]) for o in options}),
        "invalid input choices",
    )
    selected = inverse["selected"]
    check(
        type(selected) is int
        and 0 <= selected < len(options)
        and (selected == 0 if len(options) == 1 else answers.get("quote.inputs") == selected),
        "packing choice not authorized",
    )
    used = {item["field"]: item["value"] for item in inverse["inputs"]}
    for field, value in used.items():
        tab, col = field.split("!")
        check(
            tab == sheet and original[col] == value and cells[col].find(ns + "f") is None,
            "input is not a literal from this sheet",
        )
    line = path + SEP
    verify_input_set(book, ns, target, codes, original, options, used, changes, line, info)
    for i, option in enumerate(options):
        k = option["field"]
        col = k.split("!")[1]
        check(
            option["before"] == used[k]
            and option["before"] != option["after"]
            and 1 <= option["low"] <= option["after"] <= option["high"] <= 1000000,
            "inconsistent quantity option",
        )
        for n in set(option[x] for x in ("low", "high", "after")):
            derived = sheet_values(book, ns, {col: n})
            check(
                derived[address] == inverse["target"],
                "alternate packing does not reach the requested quantity",
            )
        if i == selected:
            check(
                changes[line + k] == (option["before"], option["after"]),
                "different packing input edited",
            )
        elif k != options[selected]["field"]:
            check(line + k not in changes, "more than one quantity input changed")
    chosen = options[selected]
    check({k for k in used if line + k in changes} == {chosen["field"]}, "unexpected input change")
    check(changes[line + target] == (inverse["before"], inverse["target"]), "incorrect resulting count")
    return line + chosen["field"]


def local_copy(lines):
    headers = {}
    for line in lines:
        name, colon, word = line.partition(":")
        key = name.lower()
        check(colon and key not in headers, "ambiguous mail header")
        headers[key] = word.strip().lower()
    check(
        headers.get("content-type", "text/plain").split(";")[0].strip() == "text/plain"
        and headers.get("content-transfer-encoding", "7bit") in {"7bit", "8bit"}
        and "received" not in headers
        and "dkim-signature" not in headers,
        "delivered or unsupported mail format",
    )
    if headers.get("x-unsent") == "1":
        return False
    check(
        headers.get("to")
        and headers.get("subject")
        and headers.keys()
        <= {"to", "subject", "content-type", "content-transfer-encoding", "mime-version"},
        "unmarked message has unsupported headers",
    )
    return True


def quote_check(receipt, changes, heads, model):
    """Read the saved copies independently. Recompute terms and every numeric substitution."""
    plan = receipt["prepare"]["plan"]
    info, request = plan["quote"], plan["request"]
    rows, sources = info["saved"], info["sources"]
    check(len(rows) == len(sources) and 2 <= len(rows) <= 40, "missing quote revision")
    check(
        all(a["seq"] < b["seq"] for a, b in zip(sources, sources[1:], strict=False)),
        "quote revision order",
    )
    check(len({r["quantity"] for r in rows}) > 1, "no quantity transition")
    check(rows[-1]["quantity"] == request["wrong"], "wrong quantity source")
    check(info["quantity"] == request["quantity"], "different requested quantity")
    last = rows[-1]
    policy = info["policy"]
    if "agreement" in request:
        stated = request["agreement"]
        check(
            stated["policy"] == policy
            and stated["value"] == (info["rateBps"] if policy == "rate" else last["discount"])
            and stated["symbol"] == ("" if policy == "rate" else info["currency"]),
            "unhonored discount instruction",
        )
    if len(info["possibilities"]) > 1:
        check(plan["answers"].keys() == {"quote.terms"}, "pricing decision omitted")
    ranked = info["ranking"]
    answers = plan["answers"]
    check(
        all(
            (
                not a.get("settlesInputs", True),
                not a["settlesPrice"],
                -a["moneyFields"],
                -a["spreadCents"],
                -a["fields"],
                a["key"],
            )
            <= (
                not b.get("settlesInputs", True),
                not b["settlesPrice"],
                -b["moneyFields"],
                -b["spreadCents"],
                -b["fields"],
                b["key"],
            )
            for a, b in zip(ranked, ranked[1:], strict=False)
        ),
        "question rank",
    )
    if ranked:
        key = ranked[0]["key"]
        check(
            answers.keys() == {key}
            and type(answers[key]) is int
            and answers[key] in range(len(ranked[0]["options"])),
            "missing quote choice",
        )
        if key == "quote.terms":
            check(policy == ("fixed", "rate")[answers[key]], "different discount choice")
    else:
        check(not answers, "unexpected quote answer")

    def reconcile(row):
        check(
            set(row) == {"quantity", "unit", "gross", "discount", "fee", "total"}
            and all(type(v) is int and 0 <= v < 2**53 for v in row.values()),
            "invalid quote units",
        )
        check(
            row["quantity"]
            and row["unit"]
            and row["quantity"] * row["unit"] == row["gross"]
            and row["gross"] - row["discount"] + row["fee"] == row["total"],
            "quote arithmetic",
        )

    for r in rows:
        reconcile(r)
    other = info.get("otherTerms", {})
    if other:
        check(
            not info.get("inverse")
            and (request.get("keepPercentage") or "agreement" in request)
            and not (other.keys() & info["possibilities"].keys())
            and set(info["possibilities"]) == {policy},
            "undisclosed additional pricing terms",
        )
    for mode, r in {**other, **info["possibilities"]}.items():
        check(
            mode in ("fixed", "rate")
            and r["quantity"] == request["quantity"]
            and r["unit"] == last["unit"]
            and r["fee"] == last["fee"],
            "quote inputs",
        )
        if mode == "fixed":
            check(last["discount"] == r["discount"], "lost fixed discount")
        else:
            rate = info["rateBps"]
            check(type(rate) is int and 0 <= rate < 10000, "invalid rate")
            for sample in (last, r):
                check(
                    nearest_cent(Fraction(sample["gross"] * rate, 1000000)) * 100 == sample["discount"],
                    "lost discount rate",
                )
        check(
            r["total"] == r["gross"] - r["discount"] + r["fee"]
            and r["gross"] == r["quantity"] * r["unit"],
            "incorrect quote alternative",
        )
    result = info["result"]
    check(result == info["possibilities"][policy], "unannounced pricing decision")
    reconcile(result)
    check(result["discount"] <= result["gross"], "negative net price")

    # Group reads to parse each version of each document once.
    needed = defaultdict(set)
    for link in info["links"]:
        spans = link["spans"]
        check(len(spans) == len(rows) and spans[-1], "missing quote span")
        for i, part in enumerate(spans):
            if part:
                needed[i, link["path"]].add(part[0])
    extracted = {}
    order = {}
    for (i, path), fields in sorted(needed.items()):
        key = sources[i]["files"][path]
        observed = sources[i]["observations"][path]
        check(order.get(path, -1) < observed["version"], "crossed saved versions")
        order[path] = observed["version"]
        if observed["file"] != path:
            check(
                plan["files"][observed["file"]] == key and observed["file"] not in plan["writes"],
                "older revision changed",
            )
        if i == len(rows) - 1:
            check(key == plan["files"][path], "incorrect live version")
        data = base64.b64decode(receipt["objects"][key], validate=True)
        check(len(data) <= 8 * 1024 * 1024 and hash_bytes(data) == key, "bad saved revision")
        extracted[i, path] = extract(data, path, fields)[0]
        check(extracted[i, path].keys() == fields, "missing quote witness")

    if request.get("keepPercentage"):
        check(policy == "rate", "missed instruction to keep the rate")
    check(info.get("uncertain", []) == request.get("uncertain", []), "unreported uncertainty")
    included = set(info["included"])
    single = set(info.get("onlyCurrent", []))
    check(
        single == {s["path"] for s in info["streams"] if s["observations"] == 1},
        "single-copy evidence not declared",
    )
    projections = defaultdict(list)
    supported = defaultdict(set)
    source_found = False
    for link in info["links"]:
        path, role = link["path"], link["role"]
        supported[path].add(role)
        manual = link.get("confirmed")
        if manual:
            check(
                manual.startswith("quote.mention.")
                and role == "quantity"
                and answers.get(manual) == 0
                and not any(link["spans"][:-1]),
                "unconfirmed later count",
            )
        for i, span in enumerate(link["spans"]):
            row = rows[i]
            if span is None:
                check(
                    manual
                    or path in single
                    or role in ("rate", "discount")
                    and row["discount"] == 0
                    or path in info["drafts"]
                    and path not in sources[i]["files"],
                    "unsupported gap",
                )
                continue
            field, start, end, word = span
            text = str(extracted[i, path][field])
            check(
                0 <= start < end <= len(text)
                and text[start:end] == word
                and re.fullmatch(r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,4})?", word)
                and not text[max(0, start - 1) : start].isdigit()
                and not text[end : end + 1].isdigit(),
                "incorrect number in saved revision",
            )
            if role == "quantity" and not manual:
                context = (field + " " + text[:start]).lower().strip()
                check(
                    not re.search(
                        r"(?:\b(?:room|desk|gate|street|dock|floor|booth|id|reference|ref|code|studio|suite|serial|phone|batch)\s*[:#=.-]*|[a-z]+[-#])$",
                        context,
                    )
                    and not re.match(r"\s*(?:hours?|days?|months?|weeks?|%)\b", text[end:], re.I),
                    "identifier or duration cannot stand in for the order quantity",
                )
            amount = exact(word.replace(",", ""))
            if role == "rate":
                options = {amount / 100}
                if amount < 1 and not text[end:].lstrip().startswith("%"):
                    options.add(amount)
                check(
                    any(nearest_cent(row["gross"] * x / 100) * 100 == row["discount"] for x in options),
                    "rate is inconsistent with the saved quote",
                )
            else:
                check(
                    amount * (1 if role == "quantity" else 100) == row[role], "unsupported quoted value"
                )
        address = path + SEP + field
        if role == "quantity" and heads[address] == request["event"] and path in included:
            source_found = True
        if path not in included:
            continue
        if role == "rate":
            if policy == "rate":
                continue
            base = 1 if amount < 1 and not text[end:].lstrip().startswith("%") else 100
            expected = Fraction(result["discount"] * base, result["gross"])
            if expected != amount:
                v = str(decimal_value(expected))
                digits = len(word.partition(".")[2])
                if digits:
                    whole, _, suffix = v.partition(".")
                    v = whole + "." + suffix.ljust(digits, "0")
                if path.lower().endswith(".xlsx"):
                    v = str(decimal_value(expected))
                projections[address].append((start, end, v))
            continue
        if result[role] == last[role]:
            continue
        next_value = result[role]
        value = f"{next_value:,}" if role == "quantity" else f"{next_value // 100:,}"
        if "," not in word:
            value = value.replace(",", "")
        if role != "quantity":
            digits = f"{next_value % 100:02d}".rstrip("0")
            digits = digits.ljust(len(word.partition(".")[2]), "0")
            if len(digits) == 1 and re.search(r"([$£€]|\bUSD|\bGBP|\bEUR)\s*$", text[:start], re.I):
                digits += "0"
            value += "." + digits if digits else ""
        projections[address].append((start, end, value))
    check(
        source_found
        and any("total" in s for s in supported.values())
        and any(
            path.lower().endswith(".xlsx") and "quantity" in s and s & {"gross", "total"}
            for path, s in supported.items()
        ),
        "missing quantity or pricing witness",
    )
    check(
        all(path in included or path in info["drafts"] for path in supported),
        "non-draft quote source unexpectedly omitted",
    )
    if ranked and ranked[0]["key"].startswith("quote.draft."):
        drafts = info["drafts"]
        index = int(ranked[0]["key"].split(".")[-1])
        check((drafts[index] in included) == (answers[ranked[0]["key"]] == 0), "different draft choice")
    named = {e["id"]: e for e in model["events"]}
    for address, edits in projections.items():
        check(address in changes, "missing quoted field")
        old, new = changes[address]
        path, field = address.split(SEP, 1)
        check(same(old, extracted[len(rows) - 1, path][field]), "quote source disagrees")
        written = ""
        pos = 0
        for start, end, v in sorted(edits):
            check(start >= pos, "overlapping number substitutions")
            written += str(old)[pos:start] + v
            pos = end
        written += str(old)[pos:]
        if path.lower().endswith(".xlsx") and str(old).replace(".", "", 1).isdigit():
            check(
                same(decimal_value(exact(written)), new), "workbook number differs from the projection"
            )
        else:
            check(written == str(new), "wording outside a quoted number changed")
    for name in single:
        check(
            sum(
                1
                for x in info["links"]
                if x["path"] == name and x["role"] == "quantity" and not x.get("confirmed")
            )
            == 1,
            "ambiguous single-copy order quantity",
        )
        check(
            all(name not in src["files"] for src in sources[:-1])
            and {"quantity", "unit", "total"} <= supported[name]
            and supported[name] & {"rate", "discount"},
            "insufficient present-only evidence",
        )
        if name not in info["drafts"]:
            check("gross" in supported[name], "missing workbook subtotal")
            for part in info["links"]:
                if part["path"] == name and part["role"] in ("gross", "total"):
                    check(
                        named[heads[name + SEP + part["spans"][-1][0]]].get("formula"),
                        "single-copy workbook evidence lacks formulas",
                    )
        else:

            def identifiers(filename):
                words = [
                    str(e["observed"])
                    for e in model["events"]
                    if e.get("path") == filename and heads.get(e.get("slot")) == e["id"]
                ]
                return {
                    v.upper()
                    for text in words
                    for v in re.findall(r"\b[A-Za-z]{1,10}[-#]\d{2,12}\b", text)
                }

            check(
                identifiers(name) & identifiers(named[request["event"]]["path"]),
                "single draft lacks a common reference",
            )
    other = changes.keys() - projections.keys()
    inspected = {}
    computed = []
    for item in info["links"]:
        name = item["path"]
        if not name.lower().endswith(".xlsx"):
            continue
        sheet, cell = item["spans"][-1][0].split("!")
        if (name, sheet) not in inspected:
            inspected[name, sheet] = sheet_xml(receipt, name, sheet)[2]
        if item["role"] == "quantity" and cell in inspected[name, sheet]:
            computed.append((name, sheet + "!" + cell))
    check(
        computed
        == ([(info["inverse"]["path"], info["inverse"]["field"])] if "inverse" in info else []),
        "missing or unexpected inverse evidence",
    )
    if "inverse" in info:
        selected_input = verify_inputs(receipt, info, changes, answers)
        check(selected_input in other, "packing input not reported")
        other.remove(selected_input)
    for address in other:
        name, key = address.split(SEP)
        check(name.lower().endswith(".xlsx") and "!" in key, "extra change outside quote")
        sheet, cell = key.split("!")
        codes = inspected.get((name, sheet), {})
        check(
            cell in codes and codes[cell] == named[heads[address]].get("formula"),
            "extra change is not a real formula",
        )
        parents = dependency_closure(codes, cell)
        check(
            any(name + SEP + sheet + "!" + k in changes for k in parents - codes.keys()),
            "extra change has no changed formula input",
        )
    check(
        not any(address.split(SEP)[0] not in included for address in changes), "changed held document"
    )
    return {
        "saved_revisions": len(rows),
        "policy": policy,
        "total_cents": result["total"],
        "witnesses": len(info["links"]),
        "questions_answered": len(answers),
    }


def split_words(text):
    # Whitespace belongs to the surrounding unedited slices, never to a number.
    return list(re.finditer(r"\d+(?:,\d{3})*(?:\.\d+)?|[^\W\d_]+|[^\s]", str(text)))


def required_positions(a, b, positions):
    """Independent shortest edit graph. Count paths through a diagonal edge.

    All shortest paths through one specific diagonal, including all interleavings
    of insertions/deletions, means that exact token pair is compulsory.
    """
    if a == b:
        return {i: i for i in positions}
    check(len(a) <= 512 and len(b) <= 512, "alignment exceeds limits")

    def distances(x, y, keep):
        length = list(range(len(y) + 1))
        count = [1] * len(length)
        rows = {}
        for i, token in enumerate(x):
            if i in keep:
                rows[i] = length, count
            d = [i + 1]
            c = [1]
            for k, other in enumerate(y):
                candidates = [(length[k + 1] + 1, count[k + 1]), (d[-1] + 1, c[-1])]
                if token == other:
                    candidates.append((length[k], count[k]))
                best = min(pair[0] for pair in candidates)
                d.append(best)
                c.append(sum(n for cost, n in candidates if cost == best))
            length, count = d, c
        return length[-1], count[-1], rows

    distance, ways, forward = distances(a, b, positions)
    _, _, reverse = distances(a[::-1], b[::-1], {len(a) - i - 1 for i in positions})
    result = {}
    for i in positions:
        left, lc = forward[i]
        right, rc = reverse[len(a) - i - 1]
        for j in range(len(b)):
            k = len(b) - 1 - j
            if a[i] == b[j] and left[j] + right[k] == distance and lc[j] * rc[k] == ways:
                result[i] = j
    return result


def product_labels(model, commit, roles):
    names = set()
    for addr, positions in roles.items():
        source = successor_list(model, commit, addr)[0]["observed"]
        if not isinstance(source, str):
            continue
        for i, r in positions.items():
            if r != "quantity":
                continue
            suffix = source[split_words(source)[i].end() :].lower()
            matched = re.match(
                r"\s+([a-z]+(?: [a-z]+){0,3}?)\s+(?:at|for|come|comes|cost|costs|each)\b", suffix
            )
            if matched:
                label = matched[1]
                while label:
                    names.add(label)
                    label = label.partition(" ")[2]
    return names


def statement_symbol(text, tokens, n, products):
    """Read a single price assertion by reducing either orientation to its label."""
    if [i for i, t in enumerate(tokens) if t[0][0].isdigit()] != [n] or "#" in text:
        return None
    prefix = text[: tokens[n].start()].rstrip()
    if not prefix or prefix[-1] not in "$£€":
        return None
    whole = prefix[:-1] + "#" + text[tokens[n].end() :]
    line = " ".join(whole.lower().split()).removesuffix(".")
    line = re.sub(r"^for (?:[a-z]+(?:['’]s)? ){0,3}(?:records|reference|review|clarity), ", "", line)
    label, sep, product = line.partition(" for ")
    if sep and product.removeprefix("the ") not in products:
        return None
    if label.startswith("# "):
        label = re.sub(r"^# (?:is|equals) ", "", label)
    else:
        label = re.sub(r" (?:is |equals |comes to )?#$", "", label)
    label = re.sub(r"^(?:the|your|our) ", "", label)
    labels = {
        a + " " + b
        for a in ("net", "final", "agreed", "quoted")
        for b in ("total", "price", "amount", "cost")
    }
    labels.update(
        pre + "total" + post
        for pre in ("", "order ", "grand ")
        for post in ("", " price", " cost", " amount", " due")
    )
    return prefix[-1] if label in labels | {"balance due", "amount due"} else None


def cited_amounts(text, products):
    if not isinstance(text, str):
        return []
    text = text.casefold()
    totals = []
    for token in split_words(text):
        if not token[0][0].isdigit():
            continue
        left = text[max(0, token.start() - 88) : token.start()].rstrip()
        right = text[token.end() : token.end() + 96].lstrip()
        marker = re.search(r"([$£€]|\b(?:usd|gbp|eur))\s*([+\-−–—]?)$", left)
        sign = left[-1:]
        if marker:
            sign = marker[2] or left[: marker.start()].rstrip()[-1:]
            role = marker[1]
        elif re.match(r"%|(?:percent|per cent)\b", right):
            role = "%"
        elif any(re.match(re.escape(item) + r"\b", right) for item in products):
            role = "product"
        elif re.search(
            r"\b(?:qty|quantity|saving[s]?|discount|balance|total|subtotal|rebate|price|amount|cost)"
            r"(?:\s+(?:due|is|of|now|should|be|to|was|equals|at)){0,4}\s*[:=]?$",
            left,
        ):
            role = "label"
        else:
            continue
        totals.append((role, token[0], sign if sign in ("-", "+", "(", "−", "–", "—") else ""))
    return sorted(totals)


def trace_positions(source, target, roles, products):
    if same(source, target):
        return roles
    check(type(source) is type(target) is str, "overlapping numeric edit")
    check(
        cited_amounts(source, products) == cited_amounts(target, products),
        "changed or competing order terms",
    )
    x, y = split_words(source), split_words(target)
    a, b = [i[0].casefold() for i in x], [i[0].casefold() for i in y]
    caution = set(
        (
            "not never no old previous originally prior former formerly cancelled canceled rejected "
            "obsolete outdated historical pending possible tentative estimated estimate deposit advance "
            "unconfirmed maybe might instead excluding refunded refund credit surcharge"
        ).split()
    )
    check(
        [w for w in a if w in caution] == [w for w in b if w in caution], "possible change of meaning"
    )
    if len(roles) == 1 and "total" in roles.values():
        i = next(iter(roles))
        source_unit = statement_symbol(source, x, i, products)
        outputs = {pos for pos, m in enumerate(y) if m[0][0].isdigit()}
        j = next(iter(outputs)) if len(outputs) == 1 else None
        final_unit = statement_symbol(target, y, j, products) if j is not None else None
        if source_unit or final_unit:
            check(source_unit == final_unit and x[i][0] == y[j][0], "changed named total")
            return {j: "total"}

    neighbors = defaultdict(list)
    for i in roles:
        for line in (range(i - 1, -1, -1), range(i + 1, len(a))):
            seen = 0
            for k in line:
                if a[k] in "$£€%":
                    continue
                if not a[k].isalnum():
                    break
                neighbors[i].append(k)
                seen += 1
                if seen == 2:
                    break
    match = required_positions(a, b, set(roles) | {k for group in neighbors.values() for k in group})
    out = {}
    for i, role in roles.items():
        check(i in match, "ambiguous rewritten order number")
        j = match[i]
        check(all(match.get(n) == j + n - i for n in neighbors[i]), "changed pricing phrase")
        for d in (-1, 1):
            k, neighbor = i + d, j + d
            if 0 <= k < len(a):
                check(
                    0 <= neighbor < len(b)
                    and a[k] == b[neighbor]
                    and (not a[k].isalnum() or match.get(k) == neighbor),
                    "the role of the number changed",
                )
                lo, hi = sorted((i, k))
                check(
                    source[x[lo].end() : x[hi].start()]
                    == target[y[lo + j - i].end() : y[hi + j - i].start()],
                    "the numeric boundary shifted",
                )
            else:
                check(not 0 <= neighbor < len(b), "new content adjacent to a number")
        out[j] = role
    return out


def reference_roles(plan):
    links = defaultdict(dict)
    active = plan.get("decision") or plan.get("reversal", {}).get("order")
    if active:
        for link in active["links"]:
            addr = link["path"] + SEP + link["field"]
            links[addr] = {r["index"]: r["role"] for r in link["roles"]}
        return links
    q = plan["quote"]
    heads = plan["proof"]["projection"]["heads"]
    observed = {e["id"]: e["observed"] for e in plan["proof"]["model"]["events"]}
    for witness in q["links"]:
        name = witness["path"]
        if name not in q["included"]:
            continue
        field, first, last, word = witness["spans"][-1]
        addr = name + SEP + field
        source = observed[heads[addr]]
        indexes = [
            i for i, t in enumerate(split_words(source)) if t.span() == (first, last) and t[0] == word
        ]
        check(len(indexes) == 1 and indexes[0] not in links[addr], "missing original role")
        links[addr][indexes[0]] = witness["role"]
    return links


def successor_list(model, commit, addr):
    stages = [e for e in model["events"] if e.get("slot") == addr]
    old = [i for i, e in enumerate(stages) if e["seq"] <= commit["seq"]]
    check(old, "missing order origin")
    return stages[old[-1] :]


def price_number(row, role, policy, bps, scale):
    if role == "quantity":
        return Fraction(row["quantity"])
    if role == "rate":
        return scale * (
            Fraction(bps, 10000) if policy == "rate" else Fraction(row["discount"], row["gross"])
        )
    return Fraction(row[role], 100)


def verify_price_version(before, after, roles, info):
    x = split_words(before)
    y = split_words(after)
    check(len(x) == len(y), "unexpected change to later text")
    prior = info["previous"]
    updated = info["result"]
    cursor = 0
    for i, role in sorted(roles.items()):
        original = x[i][0]
        actual = y[i][0]
        amount = exact(original.replace(",", ""))
        scale = 1 if amount < 1 and not str(before)[x[i].end() :].lstrip().startswith("%") else 100
        check(
            amount == price_number(prior, role, info["previousPolicy"], info["rateBps"], scale)
            and exact(actual.replace(",", ""))
            == price_number(updated, role, info["policy"], info["rateBps"], scale),
            "incorrect revised price or quantity",
        )
        check(
            x[i].start() >= cursor and re.fullmatch(r"\d+(?:,\d{3})*(?:\.\d+)?", actual),
            "invalid number format",
        )
        cursor = x[i].end()

    # Mask only the recognized tokens. Everything else, including native text
    # whitespace, remains identical. The document checker verifies serialization.
    def mask(text, tokens):
        result = str(text)
        for n in sorted(roles, reverse=True):
            result = result[: tokens[n].start()] + "#" + result[tokens[n].end() :]
        return result

    check(mask(before, x) == mask(after, y), "later text was lost")


def office_labels(raw, path, addresses):
    """Read neighboring cell labels independently of numerical replay."""
    ext = Path(path).suffix.lower()
    with zipfile.ZipFile(io.BytesIO(raw)) as doc:
        check(sum(x.file_size for x in doc.infolist()) <= 24 * 1024 * 1024, "Office evidence too large")

        def xml(name):
            part = doc.read(name)
            check(b"<!DOCTYPE" not in part and b"\x00" not in part, "unsupported Office evidence")
            return ET.fromstring(part)

        if ext == ".docx":
            text = [
                x.text
                for x in xml("word/document.xml").iter(
                    "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t"
                )
                if x.text
            ]
            labels = {}
            for name in addresses:
                n = int(name.split()[1]) - 1
                if re.search(r"[A-Za-z]", text[n]):
                    continue
                prior = text[n - 1] if n else ""
                if (
                    prior
                    and len(prior) < 90
                    and not re.search(r"\d", prior)
                    and re.search(r"[:=£$€\s]$", prior)
                ):
                    labels[name] = prior.casefold().strip()
            return labels
        ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
        shared = []
        if "xl/sharedStrings.xml" in doc.namelist():
            for entry in xml("xl/sharedStrings.xml").iter(ns + "si"):
                runs = entry.findall(ns + "t")
                shared.append(runs[0].text if len(runs) == 1 else None)
        table = {}
        for name in doc.namelist():
            if not re.fullmatch(r"xl/worksheets/sheet\d+\.xml", name):
                continue
            for cell in xml(name).iter(ns + "c"):
                value = None
                if cell.get("t") == "s":
                    index = cell.findtext(ns + "v", "")
                    if index.isdigit() and len(index) < 8 and int(index) < len(shared):
                        value = shared[int(index)]
                elif cell.get("t") == "inlineStr":
                    value = cell.findtext(ns + "is/" + ns + "t")
                if value:
                    table[Path(name).stem + "!" + cell.get("r", "")] = value.casefold().strip()
        labels = {}
        for addr in addresses:
            sheet, col, row = re.fullmatch(r"(sheet\d+!)([A-Z]+)(\d+)", addr).groups()
            left = [
                sheet + c + row
                for c in reversed("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
                if len(col) == 1 and c < col
            ]
            above = [sheet + col + str(n) for n in range(int(row) - 1, max(0, int(row) - 12), -1)]
            for scan in (left, above):
                nearest = next((k for k in scan if k in table), None)
                if nearest:
                    labels[nearest] = table[nearest]
        return labels


def check_saved_copies(receipt, saves, model, source, roles, products, extra=()):
    """Include linked-document changes even when no number had to move there."""
    claims = defaultdict(dict)
    paths = {addr.split(SEP)[0] for addr in roles}
    existing = {}
    for e in model["events"]:
        if not e.get("slot"):
            continue
        path = e["path"]
        old = existing.get(e["slot"])
        value = e["observed"]
        existing[e["slot"]] = value
        if e["seq"] <= source["seq"]:
            continue
        if path in paths:
            check(
                cited_amounts(old, products) == cited_amounts(value, products),
                "competing claim in a later order document",
            )
        if (path in paths or e["id"] in extra) and value is not None:
            claims[e["seq"], path][e["field"]] = value
    ordered = [(row["seq"], row["path"]) for row in saves]
    check(
        ordered == sorted(set(ordered)) and claims.keys() <= set(ordered),
        "incomplete saved version evidence",
    )
    labels = {}
    latest = dict(source["files"])
    for row in saves:
        name = row["path"]
        office = name in paths and name.lower().endswith((".xlsx", ".docx"))
        check(
            source["seq"] < row["seq"] < receipt["prepare"]["seq"]
            and (office or (row["seq"], name) in claims),
            "invalid saved version",
        )
        origin = source["files"][name]
        check(row["origin"] == origin and origin in receipt["objects"], "missing original order file")
        latest[name] = row["hash"]
        key = row["hash"]
        fields = claims[row["seq"], row["path"]]
        check(key in receipt["objects"], "missing intermediate file")
        content = base64.b64decode(receipt["objects"][key], validate=True)
        check(
            len(content) <= 8 * 1024 * 1024
            and hash_bytes(content) == key
            and canonical(extract(content, row["path"], fields)[0]) == canonical(fields),
            "intermediate file disagrees with the saved wording",
        )
        if office:
            addresses = {addr.split(SEP)[1] for addr in roles if addr.split(SEP)[0] == name}
            if name not in labels:
                initial = base64.b64decode(receipt["objects"][origin], validate=True)
                check(
                    hash_bytes(initial) == origin and len(initial) <= 8 * 1024 * 1024,
                    "wrong original Office file",
                )
                labels[name] = office_labels(initial, name, addresses)
            check(office_labels(content, name, addresses) == labels[name], "changed order label")
    for path in paths:
        if path.lower().endswith((".xlsx", ".docx")):
            check(latest[path] == receipt["prepare"]["before"][path], "missing Office version")


def verify_decision(receipt, model, edits, heads, post, depth):
    plan = receipt["prepare"]["plan"]
    info = plan["decision"]
    req = plan["request"]
    check(depth < 8 and not plan["answers"], "too many successive order revisions")
    check(
        set(req) <= {"kind", "id", "quantity", "policy"} and ("quantity" in req or "policy" in req),
        "unreported order instruction",
    )
    source = receipt["priorDecision"]
    original = source["prepare"]["plan"]
    event = source["commit"]
    check(
        event["seq"] < receipt["prepare"]["seq"]
        and original["folder"] == plan["folder"]
        and info["source"] == req["id"] == event["id"]
        and info["digest"] == source["digest"],
        "not the stated decision",
    )
    verify(source, info["digest"], depth + 1)
    active = original.get("decision") or original.get("reversal", {}).get("order")
    if active:
        base = active
        fixed = base["fixedCents"]
        modes = base["modes"]
        count = base["depth"] + 1
    else:
        check(
            original["request"]["kind"] == "quote" and not original["quote"].get("inverse"),
            "missing prior order",
        )
        base = original["quote"]
        fixed = base["saved"][-1]["discount"]
        modes = sorted(base["possibilities"].keys() | base.get("otherTerms", {}).keys())
        count = 1
    previous = base["result"]
    mode = req.get("policy", base["policy"])
    row = info["result"]
    check(
        mode in modes
        and mode == info["policy"]
        and info["depth"] == count <= 8
        and info["previousPolicy"] == base["policy"]
        and info["previous"] == previous
        and info["modes"] == modes
        and info["fixedCents"] == fixed
        and info["currency"] == base["currency"]
        and info["rateBps"] == base["rateBps"],
        "revised terms disagree with the original receipt",
    )
    q = req.get("quantity", previous["quantity"])
    check(type(q) is int and 1 <= q <= 1000000, "invalid quantity")
    gross = q * previous["unit"]
    cut = (
        fixed
        if mode == "fixed"
        else int(nearest_cent(Fraction(gross * base["rateBps"], 1000000)) * 100)
    )
    check(
        row != previous
        and 0 <= cut <= gross <= 10**12
        and row
        == {
            **previous,
            "quantity": q,
            "gross": gross,
            "discount": cut,
            "total": gross - cut + previous["fee"],
        },
        "unexpected revised total",
    )
    preserve = (
        active["preserve"]
        if active
        else [{"path": x["path"], "field": x["field"]} for x in original["protected"]]
    )
    modified = {(x["path"], x["field"]) for x in plan["changes"]}
    check(
        info["preserve"] == preserve and not any((x["path"], x["field"]) in modified for x in preserve),
        "a protected order field was changed",
    )
    roles = reference_roles(original)
    links = {s["path"] + SEP + s["field"]: s for s in info["links"]}
    check(
        len(links) == len(info["links"]) and links.keys() == roles.keys(), "unreported order dependency"
    )
    # The graph at the earlier receipt must be a literal prefix of this one.
    prefix = [e for e in model["events"] if e["seq"] <= event["seq"]]
    past = original["proof"]["model"]["events"] + event["lineage"]
    check(canonical(prefix) == canonical(past), "prior version evidence changed")
    roots = set()
    witnessed = defaultdict(dict)
    products = product_labels(model, event, roles)
    for addr, positions in roles.items():
        entries = successor_list(model, event, addr)
        check([e["id"] for e in entries] == links[addr]["versions"], "incorrect survival history")
        for i, e in enumerate(entries):
            x = e["observed"]
            if i:
                prior = entries[i - 1]
                check(
                    e.get("previous") == prior["id"] and e["observed"] is not None,
                    "missing or disconnected order input",
                )
                if "expr" in e and not e.get("formula"):
                    check(
                        e.get("sameValue")
                        and same(e["observed"], prior["observed"])
                        and not isinstance(e["expr"], dict),
                        "later calculation owns this value",
                    )
                positions = trace_positions(prior["observed"], x, positions, products)
                check(prior.get("formula") == e.get("formula"), "changed formula")
            key = e["id"]
            if key in edits:
                check(not e.get("formula"), "attempt to replace a formula")
                roots.add(key)
                alternate = edits[key]
            else:
                alternate = post[addr] if key == heads[addr] else x
            if e.get("formula") and key != heads[addr]:
                continue
            verify_price_version(x, alternate, positions, info)
        check(
            links[addr]["roles"] == [{"index": i, "role": r} for i, r in sorted(positions.items())],
            "wrong final position",
        )
        path, field = addr.split(SEP)
        witnessed[path][field] = entries[-1]["observed"]
    check(roots == edits.keys(), "unrelated intervention in a revised order")
    check_saved_copies(receipt, info["saves"], model, event, roles, products)
    for path, fields in witnessed.items():
        key = plan["files"][path]
        data = base64.b64decode(receipt["objects"][key], validate=True)
        check(
            hash_bytes(data) == key and canonical(extract(data, path, fields)[0]) == canonical(fields),
            "missing live order evidence",
        )
    return {"depth": count, "policy": mode, "total_cents": row["total"]}


def verify_transfers(receipt, model, edits, depth):
    plan = receipt["prepare"]["plan"]
    source = receipt["sourceRecovery"]
    events = source["commit"]
    original = source["prepare"]["plan"]
    active = original.get("decision") or original.get("reversal", {}).get("order")
    if resumed := plan["reversal"].get("order"):
        check(active and plan["reversal"]["direct"] and depth < 8, "invalid order restoration")
        verify(source, plan["reversal"]["digest"], depth + 1)
        check(
            resumed["depth"] == active["depth"] + 1 < 8
            and resumed["policy"] == active["previousPolicy"]
            and resumed["result"] == active["previous"]
            and resumed["previousPolicy"] == active["policy"]
            and resumed["previous"] == active["result"]
            and all(
                resumed[k] == active[k]
                for k in ("currency", "modes", "fixedCents", "rateBps", "preserve")
            )
            and resumed["links"]
            == [{k: x[k] for k in ("path", "field", "roles")} for x in active["links"]],
            "reinstated terms differ from the prior order",
        )
    if not (original.get("quote") or active):
        return
    if not resumed and (active or not plan["reversal"]["direct"] or "saves" in plan["reversal"]):
        verify(source, plan["reversal"]["digest"], depth)
    prefix = [e for e in model["events"] if e["seq"] <= events["seq"]]
    check(
        canonical(prefix) == canonical(original["proof"]["model"]["events"] + events["lineage"]),
        "reversed order origin differs",
    )
    names = {e["id"]: e for e in model["events"]}
    roles = reference_roles(original)
    products = product_labels(model, events, roles)
    for addr, positions in roles.items():
        # A change in a quantity-only sentence can veto even a price-only reversal.
        versions = successor_list(model, events, addr)
        for previous, live in zip(versions, versions[1:], strict=False):
            check(
                live["observed"] is not None and previous.get("formula") == live.get("formula"),
                "missing field or changed worksheet rule in reversal",
            )
            if "expr" in live and not live.get("formula"):
                check(
                    live.get("sameValue")
                    and same(previous["observed"], live["observed"])
                    and not isinstance(live["expr"], dict),
                    "later calculation owns this field",
                )
            positions = trace_positions(previous["observed"], live["observed"], positions, products)
    expected = set()
    for row in events["lineage"]:
        if row.get("sameValue") or row.get("formula"):
            continue
        actual = row["observed"]
        restored = names[row["previous"]]["observed"]
        check(same(edits.get(row["id"]), restored), "incorrect original reversal")
        stages = successor_list(model, events, row["slot"])
        if len(stages) == 1:
            continue
        current = split_words(actual)
        prior = split_words(restored)
        check(len(current) == len(prior), "not a numeric order edit")
        patch = {n: y[0] for n, (x, y) in enumerate(zip(current, prior, strict=True)) if x[0] != y[0]}
        positions = roles.get(row["slot"]) or {n: "input" for n in patch}
        for newer in stages[1:]:
            after = newer["observed"]
            new_positions = trace_positions(actual, after, positions, products)
            move = dict(zip(sorted(positions), sorted(new_positions), strict=True))
            patch = {move[i]: v for i, v in patch.items()}
            actual = after
            positions = new_positions
            if not patch:
                continue
            tokens = split_words(after)
            written = after
            for i, v in sorted(patch.items(), reverse=True):
                written = written[: tokens[i].start()] + v + written[tokens[i].end() :]
            check(
                same(edits.get(newer["id"]), written), "reversed text does not preserve newer wording"
            )
            expected.add(newer["id"])
    recorded = plan["reversal"].get("transferred", [])
    check(
        expected == set(recorded) and len(recorded) == len(expected), "unreported transfer in reversal"
    )
    inputs = {
        row["id"] for row in events["lineage"] if not row.get("sameValue") and not row.get("formula")
    }
    check(edits.keys() == inputs | expected, "unrelated intervention in an order reversal")
    check_saved_copies(
        receipt, plan["reversal"].get("saves", []), model, events, roles, products, expected
    )


def verify(receipt, pin=None, depth=0):
    check(receipt["schema"] == "unwind.receipt/1", "wrong receipt format")
    before, done = receipt["prepare"], receipt["commit"]
    check(before["kind"] == "prepare" and done["kind"] == "commit", "incorrect phases")
    check(done["seq"] == before["seq"] + 1 and done["id"] == before["id"], "wrong transition")
    plan = before["plan"]
    check(
        plan["schema"] == "unwind.plan/1"
        and plan["ready"] is True
        and not any(plan[k] for k in ("question", "errors", "blocked", "alternatives")),
        "unresolved approval",
    )
    check(
        stamp(done) == receipt["digest"] and (pin is None or pin == receipt["digest"]),
        "receipt digest mismatch",
    )
    check(stamp(before) == done["parent"] and before["parent"] == plan["head"], "chain mismatch")
    check(stamp(plan) == before["approval"] == done["approval"], "plan commitment mismatch")
    check(
        before["before"] == plan["files"]
        and before["after"] == done["files"] == {**plan["files"], **plan["writes"]},
        "file manifests disagree",
    )
    check(
        plan["writes"].keys() == before["stages"].keys() <= plan["files"].keys(), "write scope mismatch"
    )
    proof = plan["proof"]
    model, edit, proj = proof["model"], proof["interventions"], proof["projection"]
    answers = plan["answers"]
    if plan["request"].get("kind") == "quote":
        check(proof["modelAnswers"] == {}, "unexpected recorded answer")
        answers = {}
    if plan["request"].get("kind") == "align":
        answers = {k: v for k, v in answers.items() if not k.startswith("bind.")}
        check(proof["modelAnswers"] == answers, "unreported model assumptions")
    count, changes, heads, post, real, affected, effects, forced = replay(model, edit, answers)
    check(
        str(count) == proj["worlds"] == plan["worlds"] and proj["question"] is None, "wrong world count"
    )
    check(
        heads == proj["heads"] and affected == proj["affected"] and forced == proj["forced"],
        "model projection mismatch",
    )
    check(
        canonical(effects) == canonical(plan["external"]) == canonical(proj["effects"]),
        "outside effects mismatch",
    )
    have = {e.get("report") for e in effects}
    previous_reports = [
        {"label": e["label"], "report": e["report"], "recorded": real[e["report"]]}
        for e in model.get("external", [])
        if "report" in e and e["report"] not in have
    ]
    check(plan.get("earlierReports", []) == previous_reports, "wrong prior report history")
    prospective = {}
    if plan["request"].get("kind") == "proposal":
        prospective = check_offer(receipt, model, edit, changes)
        check(
            {r["id"] for r in plan["roots"]} == prospective.keys()
            and all(
                same(real[r["id"]], r["before"])
                and same(post[r["path"] + SEP + r["field"]], r["after"])
                for r in plan["roots"]
            ),
            "prospective source change mismatch",
        )
    else:
        check(not plan.get("proposal"), "unexpected proposal")
        check(
            all(
                same(real[r["id"]], r["before"]) and same(edit[r["id"]], r["after"])
                for r in plan["roots"]
            ),
            "source change mismatch",
        )
    named = {e["id"]: e for e in model["events"]}
    check(not plan["request"].get("unresolved"), "unresolved preservation instruction")
    for key in plan["request"].get("honor", []):
        rule = named[key]["contract"]
        check(
            canonical(edit[key]) == canonical(rule["expr"]) and not same(rule["expected"], real[key]),
            "incorrect selected rule",
        )
    protected = plan.get("protected", [])
    if plan["request"].get("kind") == "align":
        declined = {(x["path"], x["field"]) for x in plan["alignment"]["deferred"]}
        check(all((s["path"], s["field"]) in declined for s in protected), "unreported declined copy")
    else:
        check(
            [p["id"] for p in protected] == plan["request"].get("protect", []),
            "unreported protected fields",
        )
    for item in protected:
        k = item["id"]
        addr = item["path"] + SEP + item["field"]
        check(
            heads[addr] == k
            and same(real[k], item["value"])
            and same(edit[k], real[k])
            and same(post[addr], real[k]),
            "protected value changed",
        )
    extra = plan.get("adjustments", [])
    check({s["id"] for s in extra} == set(plan["request"].get("adjust", {})), "unreported adjustment")
    for item in extra:
        k = item["id"]
        addr = item["path"] + SEP + item["field"]
        check(
            heads[addr] == k
            and "expr" not in named[k]
            and same(real[k], item["before"])
            and same(post[addr], item["after"])
            and same(edit[k], item["after"])
            and same(item["after"], plan["request"]["adjust"][k]),
            "different adjustment",
        )
    guards = plan.get("guards", [])
    check(
        canonical([g["test"] for g in guards]) == canonical(plan["request"].get("limits", [])),
        "limit mismatch",
    )
    for g in guards:
        addr = g["path"] + SEP + g["field"]
        k = heads[addr]
        rule = g["test"]
        check(
            rule["event"] == g["id"] == k
            and g["met"] is True
            and canonical(g["values"]) == canonical([post[addr]]),
            "claimed constraint changed",
        )
        v = post[addr]
        if "equals" in rule:
            check(same(v, rule["equals"]), "equality failed")
        else:
            if type(v) is str and re.fullmatch(r"-?(?:0|[1-9]\d{0,11})", v):
                v = int(v)
            check(
                type(v) is int and (v <= rule["atMost"] if "atMost" in rule else v >= rule["atLeast"]),
                "constraint failed",
            )
    expected = {}
    for c in plan["changes"]:
        address = c["path"] + SEP + c["field"]
        check(address not in expected and heads[address] == c["id"], "duplicate or obsolete address")
        expected[address] = (c["before"], c["after"])
    check(canonical(expected) == canonical(changes), "unreported change or wrong result")
    check(
        len(proj["outcomes"]) == len(expected)
        and {e["slot"] for e in proj["outcomes"]} == expected.keys(),
        "outcome count mismatch",
    )
    for e in proj["outcomes"]:
        key = e["slot"]
        check(
            len(e["choices"]) == 1
            and e["id"] == heads[key]
            and not e["choices"][0]["blocked"]
            and same(expected[key][0], e["before"])
            and same(expected[key][1], e["choices"][0]["value"]),
            "invalid outcome",
        )
    for k in plan["kept"]:
        address = k["path"] + SEP + k["field"]
        check(address not in changes and same(post[address], k["value"]), "preservation claim failed")
    check(
        len(done["events"]) == len(changes) and {e["slot"] for e in done["events"]} == changes.keys(),
        "commit event set mismatch",
    )
    for e in done["events"]:
        check(
            e["previous"] == prospective.get(heads[e["slot"]], heads[e["slot"]])
            and same(post[e["slot"]], e["observed"]),
            "commit does not match proposal",
        )
    grouped = defaultdict(dict)
    for key, pair in changes.items():
        path, field = key.split(SEP, 1)
        grouped[path][field] = pair
    check(grouped.keys() == plan["writes"].keys(), "changes do not cover the write set")
    check("objects" in receipt, "export with --bytes to verify document contents")
    claimed = defaultdict(dict)
    for claim in plan["kept"]:
        claimed[claim["path"]][claim["field"]] = claim["value"]
    for name, claims in claimed.items():
        key = plan["files"][name]
        check(key in receipt["objects"], "missing preservation evidence")
        content = base64.b64decode(receipt["objects"][key], validate=True)
        check(
            hash_bytes(content) == key and len(content) <= 8 * 1024 * 1024, "bad preservation document"
        )
        reader, _ = extract(content, name, claims)
        check(canonical(reader) == canonical(claims), "preserved values differ from original file")
    unmarked = []
    for name in sorted(grouped):
        if name.lower().endswith(".eml"):
            raw = base64.b64decode(receipt["objects"][plan["files"][name]], validate=True)
            lines = raw.decode("utf-8-sig").splitlines()
            if local_copy(lines[: lines.index("")]):
                unmarked.append(name)
    check(plan.get("localMessages", []) == unmarked, "delivery status is missing or wrong")
    exact_restorations, reverse_report = check_reversal(receipt)
    supplied = plan.get("cacheUpdates", [])
    verified = []
    for name, fields in sorted(grouped.items()):
        outlines = []
        cache_pair = [{}, {}]
        fills = {c["field"] for c in supplied if c["path"] == name}
        for extra in fills - fields.keys():
            # Values do not change when a rounded result stays constant.
            addr = name + SEP + extra
            fields[extra] = (post[addr], post[addr])
        for i, manifest in enumerate([plan["files"], plan["writes"]]):
            h = manifest[name]
            raw = base64.b64decode(receipt["objects"][h], validate=True)
            check(len(raw) <= 8 * 1024 * 1024 and hash_bytes(raw) == h, "file digest mismatch")
            if Path(name).suffix.lower() == ".xlsx":
                actual, remaining = office(raw, ".xlsx", fields, cache_pair[i])
            else:
                actual, remaining = extract(raw, name, fields)
            check(
                canonical(actual) == canonical({k: v[i] for k, v in fields.items()}),
                "document fields differ",
            )
            outlines.append(canonical(remaining))
        check(outlines[0] == outlines[1], "unannounced change elsewhere in document")
        old, new = cache_pair
        check(old.keys() == new.keys(), "worksheet formula addresses changed")
        for key in sorted(old):
            formula, prior = old[key]
            updated, now = new[key]
            check(formula == updated, "worksheet formula was replaced")
            if (prior is None) != (now is None):
                verified.append(
                    {"path": name, "field": key, "formula": formula, "before": prior, "after": now}
                )
            if name not in exact_restorations and (name + SEP + key in changes or key in fills):
                check(now is not None, "empty stored result after repair")
    check(canonical(verified) == canonical(supplied), "worksheet cache evidence mismatch")
    extras = (
        {
            "verified_proposal_writes": len(changes),
            "verified_equal_links": len(prospective) - len(changes),
        }
        if prospective
        else {}
    )
    if plan["request"].get("kind") == "align":
        extras["alignment"] = alignment_check(receipt, changes, receipt["objects"])
    if plan["request"].get("kind") == "quote":
        extras["quote"] = quote_check(receipt, changes, heads, model)
    if plan["request"].get("kind") == "revise":
        extras["decision"] = verify_decision(receipt, model, edit, heads, post, depth)
    else:
        check("priorDecision" not in receipt and "decision" not in plan, "unexpected prior decision")
    if "reversal" in plan:
        verify_transfers(receipt, model, edit, depth)
    extras.update(reverse_report)
    check("lineage" in plan and "lineage" in done, "missing version records")
    if "lineage" in plan:
        check(
            canonical(plan["lineage"]) == canonical(done["lineage"])
            and canonical(plan.get("introduced", {})) == canonical(done.get("variables", {})),
            "committed calculation records differ from the preview",
        )
        check(
            len({e["id"] for e in done["lineage"]}) == len(done["lineage"])
            and len({e["slot"] for e in done["lineage"]}) == len(done["lineage"]),
            "duplicate version records",
        )
        old_ids = set(real)
        for e in done["lineage"]:
            addr = e["slot"]
            previous = prospective.get(heads[addr], heads[addr])
            check(
                e["id"] not in old_ids
                and e["previous"] == previous
                and e["seq"] == done["seq"]
                and addr == e["path"] + SEP + e["field"]
                and same(e["observed"], post[addr])
                and (addr not in changes) == bool(e.get("sameValue")),
                "incorrect version binding",
            )
            old_ids.add(e["id"])
        change_log = {e["id"]: (e["slot"], e["observed"]) for e in done["events"]}
        check(
            {e["id"]: (e["slot"], e["observed"]) for e in done["lineage"] if not e.get("sameValue")}
            == change_log,
            "calculation record and committed changes differ",
        )
    return {
        "checked": True,
        "externally_pinned": pin is not None,
        **extras,
        "files": len(grouped),
        "changes": len(changes),
        "consistent_assignments": count,
        "outside_effects": len(effects),
        "digest": receipt["digest"],
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("receipt", type=Path)
    p.add_argument("--expect", help="receipt digest saved separately at approval time")
    args = p.parse_args()
    try:
        check(args.receipt.stat().st_size < 192 * 1024 * 1024, "receipt too large")
        result = verify(json.loads(args.receipt.read_bytes(), object_pairs_hook=unique), args.expect)
        print(json.dumps(result, indent=2))
    except Exception as err:
        print("UNVERIFIED.", str(err), file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
