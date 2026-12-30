"""Amend a completed order decision in place, preserving subsequent work.

A new transaction replaces the decision's consequences, never the historical
record. Later writes are checked at every recorded version, not just at the
endpoints. A rewritten or ambiguous amount stops the operation before approval.
"""

from __future__ import annotations

import re
from collections import defaultdict
from fractions import Fraction

from . import Stop, require
from .causal import edges, same
from .journal import seal, slot
from .quotation import format_span, nearest
from .sheets import number
from .transplant import guard_claims, substitute, token_number, transport, words

MAX_REVISIONS = 8


def transaction(journal, identifier):
    commit = next(
        (s for s in journal.snapshots if s.get("id") == identifier and s["kind"] == "commit"), None
    )
    require(commit, "This receipt is unavailable in this history.")
    prepare = journal.log[commit["seq"] - 2]
    require(
        prepare["kind"] == "prepare"
        and prepare["id"] == identifier
        and commit["parent"] == seal(prepare)
        and seal(prepare["plan"]) == commit["approval"] == prepare["approval"]
        and prepare["after"] == commit["files"],
        "The source receipt no longer verifies.",
    )
    return prepare, commit


def decision(plan):
    return plan.get("decision") or plan.get("reversal", {}).get("order")


def restored(plan):
    """An immediate, byte-exact reversal can itself serve as a fresh price boundary."""
    d = decision(plan)
    if not d or d["depth"] + 1 >= MAX_REVISIONS:
        return None
    return {
        **details(plan),
        "depth": d["depth"] + 1,
        "policy": d["previousPolicy"],
        "result": d["previous"],
        "previousPolicy": d["policy"],
        "previous": d["result"],
        "preserve": d["preserve"],
        "links": [{k: x[k] for k in ("path", "field", "roles")} for x in d["links"]],
    }


def details(plan):
    """Public values sufficient for a new, read-only comparison."""
    if d := decision(plan):
        return {
            k: d[k] for k in ("policy", "modes", "rateBps", "currency", "fixedCents", "result", "depth")
        }
    q = plan.get("quote")
    if not q or q.get("inverse"):
        return None
    return {
        "policy": q["policy"],
        "modes": sorted(q["possibilities"].keys() | q.get("otherTerms", {}).keys()),
        "rateBps": q["rateBps"],
        "currency": q["currency"],
        "fixedCents": q["saved"][-1]["discount"],
        "result": q["result"],
        "depth": 0,
    }


def latest(journal):
    """Only the most recent order can be revised. A restored order has a new receipt."""
    active = None
    for item in journal.log:
        if item["kind"] != "commit":
            continue
        previous = journal.log[item["seq"] - 2]["plan"]
        rev = previous.get("reversal")
        if previous.get("quote") or decision(previous):
            info = details(previous)
            active = (item["id"], info) if info and info["depth"] < MAX_REVISIONS else None
        elif rev and active and rev["id"] == active[0]:
            active = None
    return active


def baseline(plan):
    """Map roles in the original pricing evidence to the approved post-repair field."""
    if d := decision(plan):
        return {(item["path"], item["field"]): item["roles"] for item in d["links"]}
    quote = plan["quote"]
    named = {e["id"]: e for e in plan["proof"]["model"]["events"]}
    heads = plan["proof"]["projection"]["heads"]
    by_addr = defaultdict(list)
    for item in quote["links"]:
        name = item["path"]
        if name not in quote["included"]:
            continue
        field, start, end, _ = item["spans"][-1]
        observed = named[heads[slot(name, field)]]["observed"]
        i = token_number(observed, start, end)
        by_addr[name, field].append({"index": i, "role": item["role"]})
    return {addr: sorted(items, key=lambda a: a["index"]) for addr, items in by_addr.items()}


def initial_files(journal, prepare):
    """Find the original decimal spellings without restoring an earlier workbook."""
    for _ in range(MAX_REVISIONS):
        plan = prepare["plan"]
        if plan.get("quote"):
            return prepare["before"]
        key = plan["decision"]["source"] if plan.get("decision") else plan["reversal"]["id"]
        prepare, _ = transaction(journal, key)
    raise Stop("The original order is outside the supported revision depth.")


def row_for(state, quantity, policy):
    require(type(quantity) is int and 1 <= quantity <= 1000000, "Choose a positive whole quantity.")
    require(policy in state["modes"], "That agreement was not supported by the earlier evidence.")
    row = state["result"]
    gross = quantity * row["unit"]
    discount = state["fixedCents"] if policy == "fixed" else nearest(gross * state["rateBps"], 10000)
    require(
        0 <= discount <= gross <= 10**12,
        "The saving would exceed the new subtotal or the amount is too large.",
    )
    return {
        **row,
        "quantity": quantity,
        "gross": gross,
        "discount": discount,
        "total": gross - discount + row["fee"],
    }


def correct(text, roles, prior, after, state, mode, numeric):
    """Construct a version preserving punctuation, currency, protected tokens and spelling."""
    tokens = words(text)
    changes = {}
    for entry in roles:
        i, r = entry["index"], entry["role"]
        require(0 <= i < len(tokens) and tokens[i][0][0].isdigit(), "A saved order number is missing.")
        match = tokens[i]
        value = Fraction(match[0].replace(",", ""))
        if r == "rate":
            scale = 1 if value < 1 and not str(text)[match.end() :].lstrip().startswith("%") else 100
            old = (
                Fraction(state["rateBps"] * scale, 10000)
                if state["policy"] == "rate"
                else Fraction(prior["discount"] * scale, prior["gross"])
            )
            require(value == old, "The negotiated percentage changed after approval.")
            new = (
                Fraction(state["rateBps"] * scale, 10000)
                if mode == "rate"
                else Fraction(after["discount"] * scale, after["gross"])
            )
            if old != new:
                place = max(len(match[0].partition(".")[2]), 0)
                digits = new * 10**8
                require(
                    digits.denominator == 1, "The current sheet cannot represent this exact percentage."
                )
                part = f"{int(digits) % 10**8:08d}".rstrip("0").ljust(place, "0")
                changes[i] = str(int(new)) + ("." + part if part else "")
        else:
            require(
                value * (1 if r == "quantity" else 100) == prior[r],
                "The amount differs from the last approved order.",
            )
            if prior[r] != after[r]:
                rendered = format_span(match[0], r, after[r])
                if (
                    re.search(r"(?:[$£€]|\bUSD|\bEUR|\bGBP)\s*$", str(text)[: match.start()], re.I)
                    and len(rendered.partition(".")[2]) == 1
                ):
                    rendered += "0"
                changes[i] = rendered
    if not changes:
        return text
    value = substitute(str(text), changes)
    if numeric:
        return number(value)
    if type(text) is int:
        require(value.isdigit(), "A whole-number field cannot store the new amount.")
        return int(value)
    return value


def versions(journal, commit):
    """The field at approval and all its successors, including overwritten intermediates."""
    paths = defaultdict(list)
    for e in journal.record()["events"]:
        if e.get("slot"):
            key = e["path"], e["field"]
            if e["seq"] <= commit["seq"]:
                paths[key] = [e]
            else:
                paths[key].append(e)
    return paths


def products_in(tracks, controls):
    """Item phrases that followed the approved quantity, including shorter suffixes."""
    names = set()
    for key, entries in controls.items():
        source = tracks[key][0]["observed"]
        if not isinstance(source, str):
            continue
        tokens = words(source)
        for role in entries:
            if role["role"] != "quantity":
                continue
            start = tokens[role["index"]].end()
            name = re.match(
                r"\s+([a-z]+(?: [a-z]+){0,3}?)\s+(?:at|for|come|comes|cost|costs|each)\b",
                source[start:].lower(),
            )
            if name:
                parts = name[1].split()
                names.update(" ".join(parts[n:]) for n in range(len(parts)))
    return names


def check_step(old, event, roles, products):
    require(
        event["observed"] is not None and event.get("previous") == old["id"],
        "The original field disappeared or moved.",
    )
    require(
        old.get("formula") == event.get("formula"), "The worksheet rule has changed since this receipt."
    )
    if "expr" in event and not event.get("formula"):
        require(
            event.get("sameValue")
            and same(old["observed"], event["observed"])
            and not isinstance(event["expr"], dict),
            "A later calculation owns this field.",
        )
    mapping = transport(
        old["observed"],
        event["observed"],
        {entry["index"] for entry in roles},
        total=len(roles) == 1 and roles[0]["role"] == "total",
        products=products,
    )
    return [{"index": mapping[x["index"]], "role": x["role"]} for x in roles]


def order_labels(path, raw, fields):
    """A numeric cell or a separate Word run can keep its value and lose its role."""
    from .documents import parse, suffix
    from .quote_fields import book_labels, context

    doc = parse(path, raw)
    kind = suffix(path)
    if kind == ".docx":
        return {
            key: context(doc.fields, key, kind).casefold().strip()
            for key in fields
            if not re.search(r"[A-Za-z]", str(doc.fields.get(key, "")))
        }
    labels = book_labels(raw)
    labels.update(
        {
            key: value
            for key, value in doc.fields.items()
            if key not in doc.numbers and key not in doc.formulas and isinstance(value, str)
        }
    )
    active = {}
    for field in fields:
        sheet, cell = field.split("!")
        # Guard both common worksheet orientations. An empty spacer is allowed.
        col, row = re.fullmatch(r"([A-Z]+)(\d+)", cell).groups()
        if len(col) == 1:
            for n in range(ord(col) - 1, ord("A") - 1, -1):
                pos = f"{sheet}!{chr(n)}{row}"
                if pos in labels:
                    active[pos] = labels[pos].casefold().strip()
                    break
        for n in range(int(row) - 1, max(0, int(row) - 12), -1):
            pos = f"{sheet}!{col}{n}"
            if pos in labels:
                active[pos] = labels[pos].casefold().strip()
                break
    return active


def saved_copies(journal, commit, controls, products, additional=()):
    """Check new claims across linked documents and bind every intervening save."""
    documents = {path for path, _ in controls}
    copies = set()
    prior = {}
    for event in journal.record()["events"]:
        key = event["id"]
        value = event["observed"]
        prior[key] = value
        if event["seq"] <= commit["seq"] or not event.get("slot"):
            continue
        path = event["path"]
        if path in documents:
            old = prior.get(event.get("previous"))
            try:
                guard_claims(old, value, products)
            except Stop as exc:
                raise explanation(path, event["field"], exc) from exc
        if (path in documents or key in additional) and value is not None:
            copies.add((event["seq"], path))
    # Shared worksheet strings and changes to Office structure may have no
    # corresponding scalar event. Check saved files, including those versions.
    for path in documents:
        if not path.lower().endswith((".xlsx", ".docx")):
            continue
        fields = {field for p, field in controls if p == path}
        previous = commit["files"][path]
        labels = None
        for snapshot in journal.snapshots:
            if snapshot["seq"] <= commit["seq"]:
                continue
            key = snapshot["files"].get(path)
            require(key, f"{path} — An approved document disappeared.")
            if previous == key:
                continue
            if labels is None:
                labels = order_labels(path, journal.blob(previous), fields)
            require(
                order_labels(path, journal.blob(key), fields) == labels,
                f"{path} — A label next to an order value changed. Check what this field means.",
            )
            copies.add((snapshot["seq"], path))
            previous = key
    return [
        {
            "seq": seq,
            "path": path,
            "hash": journal.log[seq - 1]["files"][path],
            "origin": commit["files"][path],
        }
        for seq, path in sorted(copies)
    ]


def explanation(path, field, exc):
    return Stop(f"{path} · {field} — {exc} Check this field before continuing.")


def build(j, request, answers, docs, ordinary):
    require(
        not answers
        and set(request) <= {"id", "kind", "quantity", "policy"}
        and ("quantity" in request or "policy" in request),
        "Choose the quantity or pricing agreement to change.",
    )
    key = request.get("id")
    prep, commit = transaction(j, key)
    current = latest(j)
    require(
        current and current[0] == key,
        "Open the latest active order receipt before making another correction.",
    )
    _, state = current
    mode = request.get("policy", state["policy"])
    prior = state["result"]
    row = row_for(state, request.get("quantity", prior["quantity"]), mode)
    require(row != prior, "The proposed order already matches the current decision.")
    fields = versions(j, commit)
    links = []
    items = []
    expected = {}
    changed_versions = set()
    previously_read = set()
    for e in j.record()["events"]:
        if e["seq"] <= commit["seq"]:
            previously_read.update(edges(e.get("expr")))
    controls = baseline(prep["plan"])
    products = products_in(fields, controls)
    for (path, field), roles in sorted(controls.items()):
        trail = fields[path, field]
        require(
            path in docs and field in docs[path].fields and trail and trail[0]["seq"] <= commit["seq"],
            "An order field is missing. Check the saved files.",
        )
        numeric = field in docs[path].numbers or field in docs[path].formulas
        paths = []
        try:
            for i, event in enumerate(trail):
                if i:
                    roles = check_step(trail[i - 1], event, roles, products)
                text = event["observed"]
                value = correct(text, roles, prior, row, state, mode, numeric)
                paths.append(event["id"])
                if not same(value, text) and not event.get("formula"):
                    require(
                        event["seq"] >= commit["seq"] or event["id"] not in previously_read,
                        "Changing this price would reach a calculation from before the recovery.",
                    )
                    items.append({"event": event["id"], "value": value})
                    changed_versions.add(event["id"])
            expected[path, field] = value
        except Stop as exc:
            raise explanation(path, field, exc) from exc
        links.append({"path": path, "field": field, "roles": roles, "versions": paths})
    require(items and len(items) <= 1000, "No independent writable inputs for this correction.")
    aliases = {
        x["versions"][-1]
        for x in links
        if any(r["role"] in ("quantity", "discount", "rate", "total", "gross") for r in x["roles"])
    }
    plan, writes = ordinary(
        j,
        {"kind": "fix", "items": items, "infer": False},
        {},
        aliases=aliases,
        numeric_sources=initial_files(j, prep),
    )
    updates = {(s["path"], s["field"]): s["after"] for s in plan["changes"]}
    origin = prep["plan"]
    preserve = (
        decision(origin)["preserve"]
        if decision(origin)
        else [{"path": x["path"], "field": x["field"]} for x in origin["protected"]]
    )
    for lock in preserve:
        require(
            (lock["path"], lock["field"]) not in updates,
            f"{lock['path']} · {lock['field']} — You asked to keep this value at the earlier approval.",
        )
    for (path, field), wanted in expected.items():
        if not same(updates.get((path, field), docs[path].fields[field]), wanted):
            raise Stop(f"{path} · {field} — The worksheet disagrees with the requested agreement.")
    for record in plan["changes"] + plan["steps"]:
        if record["id"] in changed_versions:
            record["reason"] = "Revised order decision, with later wording kept"
    require(
        not plan["question"] and not plan["alternatives"] and not plan["blocked"],
        "A later assistant used an uncertain rule. Settle that work before changing the decision.",
    )
    plan.update(
        request=request,
        label="Revise an order",
        decision={
            **state,
            "source": key,
            "digest": seal(commit),
            "depth": state["depth"] + 1,
            "previous": prior,
            "previousPolicy": state["policy"],
            "result": row,
            "policy": mode,
            "links": links,
            "preserve": preserve,
            "saves": saved_copies(j, commit, controls, products),
        },
    )
    return plan, writes


def carry_back(j, commit, by_id):
    """A later rewrite of a changed sentence must also receive the reversed number edits."""
    prep = j.log[commit["seq"] - 2]
    plan = prep["plan"]
    if not (plan.get("quote") or decision(plan)):
        return [], {}
    if seal(commit) == j.head:
        return [], {"saves": []}
    tracks = versions(j, commit)
    extra = []
    controls = baseline(plan)
    products = products_in(tracks, controls)
    edited = {e["slot"]: e for e in commit["lineage"] if not e.get("sameValue")}
    for path, field in sorted(set(controls) | {(e["path"], e["field"]) for e in edited.values()}):
        trail = tracks[path, field]
        if len(trail) < 2:
            continue
        addr = slot(path, field)
        roles = controls.get((path, field), [])
        accepted = trail[0]["observed"]
        earlier = by_id[edited[addr]["previous"]]["observed"] if addr in edited else accepted
        before = words(accepted)
        restored = words(earlier)
        try:
            require(len(before) == len(restored), "The earlier wording changed.")
            diffs = {
                i: v[0] for i, (u, v) in enumerate(zip(before, restored, strict=True)) if u[0] != v[0]
            }
            require(
                all(before[k][0][0].isdigit() and restored[k][0][0].isdigit() for k in diffs),
                "The earlier change was not a numeric order update.",
            )
            if not roles:
                roles = [{"index": i, "role": "input"} for i in diffs]
            require(
                set(diffs) <= {r["index"] for r in roles}, "The changed spans differ from the order."
            )
            for index, event in enumerate(trail[1:], 1):
                source = trail[index - 1]
                moved = check_step(source, event, roles, products)
                pos = {r["index"]: s["index"] for r, s in zip(roles, moved, strict=True)}
                diffs = {pos[k]: v for k, v in diffs.items()}
                roles = moved
                if not diffs or event.get("formula"):
                    continue
                require(type(event["observed"]) is str, "A later input needs review.")
                result = substitute(event["observed"], diffs)
                extra.append({"event": event["id"], "value": result})

        except Stop as exc:
            raise explanation(path, field, exc) from exc
    moved = [item["event"] for item in extra]
    audit = {"saves": saved_copies(j, commit, controls, products, moved)}
    if moved:
        audit["transferred"] = moved
    return extra, audit


def follow_up(journal, text, pair, clauses):
    """Parse only explicit replacements or supported terms from an active order."""
    active = latest(journal)
    if not active:
        return None
    identifier, state = active
    prior = state["result"]
    request = {"kind": "revise", "id": identifier}
    if re.search(
        r"\b(?:perhaps|maybe|might|possibly|unsure|unconfirmed|never|not sure|don't|do not|wasn't|was not|isn't|is not)\b",
        text,
        re.I,
    ):
        raise Stop("Confirm the quantity or discount on the latest order receipt.")
    quantities = set()
    if pair and all(item.isdigit() for item in pair):
        require(
            pair[0] == str(prior["quantity"]),
            "That count differs from the last approved quantity. Check the order receipt.",
        )
        quantities.add(int(pair[1]))
    for target in re.finditer(
        r"\b(?:ordered|needed|wanted|quantity (?:to|is|should be)|(?:we|i) (?:(?:now|only) )?(?:need|want|meant)|"
        r"order (?:for|to)|make (?:it|that))\s+(\d+)\b(?![.,]\d|\s*%|\s+(?:percent|off|discount|rebate|reduction)\b)",
        text,
        re.I,
    ):
        quantities.add(int(target[1]))
        contrary = re.match(r"(?:\s+[a-z]+){0,3}?\s*,?\s+not\s+(\d+)\b", text[target.end() :], re.I)
        if contrary:
            require(
                int(contrary[1]) == prior["quantity"],
                "The earlier count differs from the latest order. Confirm the quantity on the receipt.",
            )
    require(len(quantities) <= 1, "State one new quantity for the order.")
    if quantities:
        request["quantity"] = quantities.pop()

    modes = set()
    require(
        not re.search(r"\b(?:[0-9]+[.,]\d{3,}|[0-9]+\s*[-–]\s*[0-9]+)\b", text),
        "Give a whole quantity and use at most two decimals for the discount.",
    )
    for m in re.finditer(
        r"(?<![\w.,])([$€£]?)(\d{1,8}(?:\.\d{1,2})?)(?!\d|[.,]\d)"
        r"\s*(%|percent\b|off\b|flat\b|fixed\b|discount\b|rebate\b|reduction\b)?",
        text,
        re.I,
    ):
        left = text[: m.start()]
        if re.search(r"\b(?:not|instead of|rather than|from)\s*$", left, re.I):
            continue
        unit = (m[3] or "").lower()
        if not unit and not m[1]:
            require(
                m[2].isdecimal() and int(m[2]) in (prior["quantity"], request.get("quantity")),
                "A number in this description is unclear. State the quantity or the original discount.",
            )
            continue
        if m[1] and not unit:
            require(
                re.search(
                    r"\b(?:discount|rebate|reduction|saving)\s*(?:(?:of|was|at|is|exactly|should be)\s+)*$",
                    left,
                    re.I,
                ),
                "Say whether this is the agreed saving, for example “$63 off”.",
            )
        rate = unit in ("%", "percent")
        require(
            not (m[1] and rate) and (m[1] or rate or unit == "off"),
            "Give the discount as an amount with a currency symbol or as a percentage.",
        )
        require(not m[1] or m[1] == state["currency"], "The currency differs from the original order.")
        value = int(Fraction(m[2]) * 100)
        require(
            value == (state["rateBps"] if rate else state["fixedCents"]),
            "The stated discount differs from the original deal. Check the amount.",
        )
        modes.add("rate" if rate else "fixed")
    for label in re.finditer(
        r"\b(flat|fixed|percentage|percent) (?:amount|discount|saving|rebate)\b", text, re.I
    ):
        if not re.search(r"\b(?:not|instead of|rather than|from)\s*$", text[: label.start()], re.I):
            modes.add("fixed" if label[1].lower() in ("flat", "fixed") else "rate")
    require(len(modes) <= 1, "State one agreement for this order.")
    if modes:
        request["policy"] = modes.pop()
    if len(request) == 2:
        require(not pair, "Check the quantity and discount on your most recent order receipt.")
        return None
    for c in clauses:
        require(
            re.fullmatch(
                r"(?:(?:the|negotiated|current|original|same|agreed|earlier|later|fixed|flat|percentage)\s+)*"
                r"(?:(?:[$£€]?\d+(?:\.\d+)?%?\s*)?(?:discount|unit price|percentage|rebate|off|deal|terms)"
                r"|\d+(?:\.\d+)?%)",
                c,
                re.I,
            ),
            "Check what should stay fixed on the order receipt.",
        )
    if re.search(r"\bkeep (?:the )?(?:negotiated )?(?:percentage|discount rate)\b", text, re.I):
        require(request.get("policy", "rate") == "rate", "The instructions for the discount disagree.")
        request["policy"] = "rate"
    target = row_for(
        state, request.get("quantity", prior["quantity"]), request.get("policy", state["policy"])
    )
    require(target != prior, "The revised order is already current.")
    return {
        "request": request,
        "source": {
            "id": identifier,
            "path": "Last approved quote",
            "field": "Order total",
            "actor": "UNWIND",
            "label": "Earlier decision",
            "current": True,
            "observed": state["currency"] + f"{prior['total'] / 100:,.2f}",
        },
        "after": state["currency"] + f"{target['total'] / 100:,.2f}",
        "keep": [],
        "unresolved": [],
        "alternatives": 0,
    }
