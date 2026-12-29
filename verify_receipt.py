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
            effects.append({**e, "affectedReads": hits})
    forced = {
        k: next(iter(opts)) for k, opts in possible.items() if len(opts) == 1 and k not in answers
    }
    return valid, changes, heads, post, real, affected_map, effects, forced


def sheet_values(root, ns):
    """Read direct integers, then repeatedly evaluate formulas with known inputs."""
    values = {}
    pending = {}
    for cell in root.iter(ns + "c"):
        name = cell.attrib.get("r", "")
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
            and re.fullmatch(r"-?\d{1,15}", v.text)
        ):
            check(name not in values, "duplicate number")
            values[name] = int(v.text)

    def atom(token):
        token = token.strip()
        if re.fullmatch(r"[0-9]{1,15}", token):
            return int(token)
        check(re.fullmatch(r"[A-Z]{1,3}[1-9]\d{0,6}", token), "unsupported cell address")
        return values[token]

    def formula(raw):
        s = raw.replace("$", "")
        rounding = re.fullmatch(r"ROUNDUP\(\s*([A-Z]+[0-9]+)\s*/\s*(\d+)\s*,\s*0\s*\)", s)
        if rounding:
            n, k = atom(rounding[1]), int(rounding[2])
            check(k > 0, "bad divisor")
            whole, remainder = divmod(abs(n), k)
            return (whole + bool(remainder)) * (-1 if n < 0 else 1)
        series = re.fullmatch(r"SUM\(\s*([A-Z]+)(\d+)\s*:\s*([A-Z]+)(\d+)\s*\)", s)
        if series:
            low, high = int(series[2]), int(series[4])
            check(series[1] == series[3] and 0 <= high - low < 128, "unsupported range")
            return sum(atom(series[1] + str(i)) for i in range(low, high + 1))
        # Evaluate by closing the pending multiplicative term on + or -.
        parts = re.split(r"([*+-])", s)
        total = 0
        partial = atom(parts[0])
        for i in range(1, len(parts), 2):
            n = atom(parts[i + 1])
            if parts[i] == "*":
                partial *= n
            else:
                total += partial
                partial = n if parts[i] == "+" else -n
        return total + partial

    while pending:
        before = len(pending)
        for key, (text, saved) in list(pending.items()):
            try:
                computed = formula(text)
            except KeyError:
                continue
            check(
                abs(computed) < 10**15 and (not saved or int(saved) == computed),
                "incorrect worksheet result",
            )
            values[key] = computed
            del pending[key]
        check(len(pending) < before, "unresolved worksheet input or circular formula")
    return values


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
                        caches[key] = (cell.find(ns + "f").text, int(el.text) if el.text else None)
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
        check(any(s.lower().strip() == "x-unsent: 1" for s in lines[:sep]), "not an unsent draft")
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


def verify(receipt, pin=None):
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
            if plan["request"].get("kind") != "reverse" and (
                name + SEP + key in changes or key in fills
            ):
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
