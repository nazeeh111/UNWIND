"""Reconstruct a single-line quote from saved revisions, without a recorded workflow.

Fit arithmetic to all the versions, then project the live terms. A price or a
copy that merely happens to match today is not a reason to rewrite it.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction

from . import Stop, require, targets
from .documents import suffix
from .quote_fields import BOOK, TEXT, histories

MONEY = ("unit", "gross", "fee", "discount", "total")
CHANGING = ("quantity", "gross", "discount", "total")
TITLE = {
    "input": "Chosen input to the workbook quantity",
    "quantity": "Tracked the quantity across saved copies",
    "gross": "Quantity × current unit price",
    "rate": "Equivalent percentage of the fixed saving",
    "discount": "Same negotiated percentage on the corrected subtotal",
    "total": "Recalculated with today’s terms",
}


def integer(x):
    return None if x is None or x.denominator != 1 else int(x)


def nearest(n, d):
    return (2 * n + d) // (2 * d)


def cents(series):
    return tuple(integer(x * 100) if x is not None else None for x in series.values)


def money(n, symbol):
    return ("−" if n < 0 else "") + f"{symbol}{abs(n) // 100:,}.{abs(n) % 100:02d}"


def percent(bps):
    return f"{bps // 100}.{bps % 100:02d}".rstrip("0").rstrip(".") + "%"


def order_label(point):
    """A qualified count can measure staffing, inventory or another product."""
    if point.role != "quantity":
        return False
    label = re.sub(r"[\s:=*#\-–—]+$", "", point.label.lower()).strip()
    return bool(
        re.fullmatch(
            r"(?:(?:quoted|order|ordered|requested|product|total|item|number of)\s+)?"
            r"(?:quantity|qty|units?|pcs|pieces?|count|copies|headcount|volume)",
            label,
        )
    )


def source_for(tracks, wrong, correct):
    candidates = []
    for series in tracks:
        x = series.now
        if series.draft or suffix(x.path) not in TEXT or x.role not in ("quantity", None) or x.symbol:
            continue
        counts = tuple(map(integer, series.values))
        if not all(v and 0 < v <= 10**6 for v in counts) or len(set(counts)) < 2:
            continue
        if wrong is not None and counts[-1] != wrong:
            continue
        if x.role is None and not re.match(r"\s+[A-Za-z]{2,}", x.tail):
            continue
        if x.role == "quantity" and not order_label(x):
            continue
        score = (order_label(x), bool(re.search(r"quot|estimate|offer", x.path, re.I)))
        candidates.append((score, counts, series))
    require(candidates, "I couldn’t trace the quoted quantity across these copies.")
    priority = max(a for a, _, _ in candidates)
    best = [(c, s) for a, c, s in candidates if a == priority]
    require(len(best) == 1, "Several quantity histories match. Separate the quotes.")
    amounts, source = best[0]
    if correct is None:
        previous = [n for n in amounts if n != amounts[-1]]
        require(len(set(previous)) == 1, "Give both quantities, for example “42 instead of 24”.")
        correct = previous[-1]
    require(
        type(correct) is int and 0 < correct <= 10**6 and correct != amounts[-1],
        "Enter a different positive whole quantity.",
    )
    return source, amounts, correct


@dataclass(frozen=True)
class Fit:
    quantity: tuple
    unit: tuple
    gross: tuple
    discount: tuple
    fee: tuple
    total: tuple
    rate: int | None
    fixed: bool

    def rows(self):
        return [
            dict(zip(("quantity", *MONEY), values, strict=True))
            for values in zip(self.quantity, *(getattr(self, role) for role in MONEY), strict=True)
        ]

    def corrected(self, quantity, mode):
        current = self.rows()[-1]
        gross = quantity * current["unit"]
        cut = nearest(gross * self.rate, 10000) if mode == "rate" else current["discount"]
        return {
            **current,
            "quantity": quantity,
            "gross": gross,
            "discount": cut,
            "total": gross - cut + current["fee"],
        }


def rates(x):
    """Candidate rates in hundredths of a percent. An unmarked 0.1 may be a fraction."""
    v = x.value
    bps = {integer(v * 100)}
    if not x.tail.lstrip().startswith("%") and 0 < v < 1:
        bps.add(integer(v * 10000))
    return {b for b in bps if b is not None and 0 <= b < 10000}


def rate_fit(series, gross, cut):
    bps = None
    for point, g, d in zip(series.points, gross, cut, strict=True):
        if not point:
            if d:
                return None
            continue
        bps = {b for b in rates(point) if nearest(g * b, 10000) == d}
        if len(bps) != 1:
            return None
    return next(iter(bps)) if bps else None


def fit(tracks, quantities, main, docs, streams):
    """Enumerate terms, ruling out equations falsified by an earlier revision."""
    units, gross, total, fees = set(), set(), set(), set()
    terms = []
    zero = (0,) * len(quantities)
    for s in tracks:
        x, v = s.now, cents(s)
        if streams[x.path]["observations"] == 1:
            continue
        if x.role in ("discount", "rate") and not s.draft:
            terms.append(s)
        if s.draft or None in v or max(v) > 10**11:
            continue
        if x.role == "unit" and min(v) > 0:
            units.add(v)
        if x.role == "fee":
            fees.add(v)
        if x.role == "gross":
            gross.add(v)
        if x.role in ("total", "money") and len(set(v)) > 1:
            total.add(v)
    require(total, "No changing total can be traced through the saved versions.")
    if not fees:
        fees.add(zero)
    if not units:
        for g in gross:
            prices = tuple(integer(Fraction(y, q)) for y, q in zip(g, quantities, strict=True))
            if None not in prices and len(set(prices)) == 1 and prices[0] > 0:
                units.add(prices)
    require(units, "Include a unit price or a subtotal that consistently identifies it.")
    require(
        len(units) * len(total) * len(fees) <= 320 and len(terms) <= 32,
        "Too many pricing possibilities. Try the files for one item.",
    )
    fits = set()
    for u in units:
        g = tuple(q * price for q, price in zip(quantities, u, strict=True))
        if (gross and g not in gross) or max(g) > 10**11:
            continue
        for f in fees:
            for t in total:
                cuts = tuple(a + b - c for a, b, c in zip(g, f, t, strict=True))
                if any(d < 0 or d >= a for d, a in zip(cuts, g, strict=True)):
                    continue
                if not cuts[-1] and u[-1] >= u[0]:
                    continue
                # Independently varying the two factors is stronger evidence than one joint edit.
                if len(quantities) >= 3 and not any(
                    quantities[i] == quantities[i - 1] and (cuts[i] > cuts[i - 1] or u[i] < u[i - 1])
                    for i in range(1, len(quantities))
                ):
                    continue
                if not terms and (cuts[0] or len(quantities) < 3 or not gross):
                    continue
                fixed, explicit, mismatch = False, set(), False
                cash_input = False
                displayed_rate = False
                for term in terms:
                    x = term.now
                    rate = rate_fit(term, g, cuts)
                    amounts = tuple(0 if v is None else v for v in cents(term))
                    is_amount = x.role == "discount" and amounts == cuts
                    if is_amount and suffix(x.path) == BOOK and x.field not in docs[x.path].formulas:
                        cash_input = True
                    if x.role == "rate" and x.field in docs[x.path].formulas:
                        displayed_rate = True
                    if is_amount and re.search(r"\b(flat|fixed|one.time|lump sum)\b", x.label, re.I):
                        fixed = True
                    if rate is not None and (x.role == "rate" or not is_amount) and not x.symbol:
                        explicit.add(rate)
                    elif not is_amount:
                        mismatch = True
                if mismatch or len(explicit) > 1 or (fixed and explicit):
                    continue
                implied = integer(Fraction(cuts[-1] * 10000, g[-1]))
                bps = next(iter(explicit)) if explicit else implied
                if not cuts[-1]:
                    fixed, bps = True, None
                if not fixed and bps is None and not explicit:
                    # A rounded saving can hide many different rates.
                    continue
                candidate = Fit(
                    quantities,
                    u,
                    g,
                    cuts,
                    f,
                    t,
                    None if fixed else bps,
                    not explicit or (cash_input and displayed_rate),
                )
                links = bindings(tracks, candidate, main, docs, streams)
                books = {
                    s.now.path
                    for s, r in links
                    if suffix(s.now.path) == BOOK and r in ("total", "gross")
                }
                if any(s.now.path in books and r == "quantity" for s, r in links):
                    fits.add(candidate)
    require(
        len(fits) == 1,
        "The revisions do not identify one consistent quantity, price and total. Check the versions and terms.",
    )
    return next(iter(fits))


def follows(series, actual, expected):
    if actual == expected:
        return True
    # Only draft copies may skip a price stage. They need at least two distinct observations.
    return (
        series.draft
        and len(set(actual) - {None}) >= 2
        and all(a is None or a == v for a, v in zip(actual, expected, strict=True))
    )


def current_links(tracks, model, main, docs, streams):
    """Anchor a *single surviving copy* only with evidence inside the documents.

    One workbook needs a calculation from quantity and unit price to subtotal
    and then to total. A lone draft needs a common order ID and at least three
    different price facts, in addition to the quantity. There is no backfill.
    """
    from .causal import edges

    def references(doc):
        return {
            s.upper()
            for v in doc.fields.values()
            if isinstance(v, str)
            for s in re.findall(r"\b[A-Za-z]{1,10}[-#]\d{2,12}\b", v)
        }

    def derived(doc, key):
        ancestors = set()
        waiting = [key]
        while waiting:
            current = waiting.pop()
            if current in doc.formulas:
                for field in edges(doc.formulas[current]["expr"]) - ancestors:
                    ancestors.add(field)
                    waiting.append(field)
        return ancestors

    today = model.rows()[-1]
    output = {}
    for name, stream in streams.items():
        if stream["observations"] != 1 or name == main.now.path:
            continue
        book = suffix(name) == BOOK
        doc = docs[name]
        if not book and (not stream["draft"] or not references(docs[main.now.path]) & references(doc)):
            continue
        amounts = defaultdict(list)
        for s in tracks:
            x = s.now
            if x.path != name or x.role == "excluded":
                continue
            role = x.role
            if role in (None, "quantity") and not x.symbol and x.value == today["quantity"]:
                if (
                    role == "quantity"
                    or x.field in doc.formulas
                    or not book
                    and re.match(r"\s+[A-Za-z]{2,}", x.tail)
                ):
                    amounts["quantity"].append(s)
            elif role in ("rate", "discount") and not x.symbol and model.rate in rates(x):
                amounts["rate"].append(s)
            elif role in MONEY and x.value * 100 == today[role]:
                amounts[role].append(s)
            elif role == "money":
                options = [r for r in ("gross", "total", "discount") if x.value * 100 == today[r]]
                if len(options) == 1:
                    amounts[options[0]].append(s)
        if not (
            len(amounts["quantity"]) == 1
            and amounts["unit"]
            and amounts["total"]
            and (amounts["discount"] or amounts["rate"])
        ):
            continue
        q = amounts["quantity"][0].now
        if book:
            if len(amounts["gross"]) != 1 or len(amounts["total"]) != 1:
                continue
            gross = amounts["gross"][0].now.field
            net = amounts["total"][0].now.field
            predecessors = derived(doc, gross)
            if q.field not in predecessors or not any(
                u.now.field in predecessors for u in amounts["unit"]
            ):
                continue
            if gross not in derived(doc, net):
                continue
        for role, series in amounts.items():
            for s in series:
                output[s.now.location] = role
    return output


def bindings(tracks, model, main, docs, streams):
    from .causal import edges

    # Equal trajectories in different columns need a label or formula connection.
    # In prose, require order context or corroboration of the product phrase.
    result = []
    single = current_links(tracks, model, main, docs, streams)
    drivers = defaultdict(set)
    products = defaultdict(set)
    quoted = defaultdict(set)
    unit_lines = defaultdict(set)
    for series in tracks:
        x = series.now
        if (
            suffix(x.path) == BOOK
            and x.field in docs[x.path].formulas
            and cents(series) in (model.gross, model.total)
        ):
            for key in edges(docs[x.path].formulas[x.field]["expr"]):
                drivers[x.path].add(key)
        if x.role == "unit" and cents(series) == model.unit:
            unit_lines[x.path].add(x.field)
        if series.draft and x.role != "excluded":
            if x.role in ("money", "gross", "total") and cents(series) in (model.gross, model.total):
                quoted[x.path].add(x.field)

    def phrase(point):
        return tuple(
            re.findall(
                r"[a-z]+",
                re.split(
                    r"\b(?:for|at|come|cost|is|from|to|are|and|with|total)\b|[,.!?]", point.tail.lower()
                )[0],
            )[:3]
        )

    # A draft can state count and unit price together, then give the total
    # on another line. Require the quote's product phrase on both unit lines.
    source = main.now

    def unit_line(x):
        return (
            source.field in unit_lines[source.path]
            and x.field in unit_lines[x.path]
            and quoted[x.path]
            and phrase(x) == phrase(source)
            and not re.search(
                r"\b(stock|already|inventory|other|spare|pending|damage[d]?|returned?|reserve[d]?)\b",
                x.label + " " + x.tail,
                re.I,
            )
        )

    for series in tracks:
        x = series.now
        if (
            series.draft
            and (x.field in quoted[x.path] or unit_line(x))
            and follows(series, series.values, model.quantity)
            and phrase(x)
        ):
            products[x.path].add(phrase(x))
    explicit = defaultdict(set)
    for s in tracks:
        if order_label(s.now) and s.values == model.quantity:
            explicit[s.now.path].add(s.now.field)

    for series in tracks:
        x = series.now
        role = x.role
        if streams[x.path]["observations"] == 1:
            if x.location in single:
                result.append((series, single[x.location]))
            continue
        if role == "excluded":
            continue
        values = cents(series)
        if (
            follows(series, series.values, model.quantity)
            and not x.symbol
            and role in ("quantity", None)
        ):
            sheet = suffix(x.path) == BOOK
            named = order_label(x) and (series.draft or sheet) and len(explicit[x.path]) == 1
            if (
                named
                or series == main
                or sheet
                and x.field in drivers[x.path]
                or (
                    series.draft
                    and re.match(r"\s+[a-zA-Z]{2,}", x.tail)
                    and (
                        phrase(x) in products[x.path]
                        or re.search(
                            r"\b(order|quoted|supply|supply of|sourcing|buy|deliver|ship)\b",
                            x.label,
                            re.I,
                        )
                    )
                    and not re.search(
                        r"\b(more|extra|possible|pending|about|hold|check|also)\b", x.label, re.I
                    )
                )
            ):
                result.append((series, "quantity"))
        elif (
            role in ("rate", "discount")
            and not x.symbol
            and rate_fit(series, model.gross, model.discount) is not None
            and (role == "rate" or values != model.discount)
        ):
            result.append((series, "rate"))
        elif role == "money" or role is None and x.field in docs[x.path].formulas:
            possible = [k for k in ("gross", "total") if follows(series, values, getattr(model, k))]
            if len(possible) == 1:
                result.append((series, possible[0]))
        elif role in MONEY and (
            follows(series, values, getattr(model, role))
            or (role == "discount" and tuple(0 if v is None else v for v in values) == model.discount)
        ):
            result.append((series, role))
    return result


def format_span(before, role, value):
    if role == "quantity":
        return f"{value:,}" if "," in before else str(value)
    units = f"{value // 100:,}" if "," in before else str(value // 100)
    places = len(before.partition(".")[2])
    fraction = f"{value % 100:02d}"
    digits = max(places, len(fraction.rstrip("0")))
    return units + ("." + fraction.ljust(digits, "0")[:digits] if digits else "")


def describe(journal, wrong, correct, clauses=()):
    docs = journal.verify_current()
    series, rows, _ = histories(journal, docs, wrong)
    src, quantities, correct = source_for(series, wrong, correct)
    point = src.now
    key = journal.read(point.path, point.field)
    request = {"kind": "quote", "event": key, "wrong": quantities[-1], "quantity": correct}
    remaining = []
    for part in clauses:
        if re.fullmatch(
            r"(?:the )?(?:discount|concession|rebate) (?:we |i )?(?:agreed|negotiated)(?: later| afterward| afterwards)?",
            part,
            re.I,
        ):
            continue
        if re.fullmatch(
            r"(?:(?:the|our|agreed|negotiated|current|same|existing|latest|later)\s+)*(?:percentage|percentage discount|discount rate)",
            part,
            re.I,
        ):
            request["keepPercentage"] = True
            continue
        named = re.fullmatch(
            r"(?:the |our )?(?:negotiated |agreed |fixed |flat )?(?:discount (?:of |at )?)?"
            r"([$£€]?)(\d{1,8}(?:\.\d{1,2})?)(%)?(?: off| discount| reduction| rebate)?",
            part,
            re.I,
        )
        if named and (named[1] or named[3]) and not (named[1] and named[3]):
            choice = {
                "policy": "rate" if named[3] else "fixed",
                "value": int(Fraction(named[2]) * 100),
                "symbol": named[1],
            }
            require(request.get("agreement", choice) == choice, "Give one intended discount.")
            request["agreement"] = choice
        else:
            remaining.append(part)
    unknown = [
        c
        for c in remaining
        if not re.fullmatch(
            r"(?:(?:the|our|my|new|later|negotiated|agreed|existing|current|final|original|last|same|latest|revised)\s+)*(?:discount|rebate|deal|terms|unit price|price break|concession)",
            c,
            re.I,
        )
    ]
    if unknown:
        from .intent import resolve_locks

        locks, unclear = resolve_locks(journal, unknown, key)
        if locks:
            request["protect"] = locks
        if unclear:
            request["unresolved"] = unclear
    old = docs[point.path].fields[point.field]
    replacement = format_span(point.text, "quantity", correct)
    after = str(old)[: point.start] + replacement + str(old)[point.end :]
    return {
        "request": request,
        "after": after,
        "keep": [
            {k: e[k] for k in ("path", "field")} | {"value": e["observed"]}
            for e in journal.heads().values()
            if e["id"] in request.get("protect", [])
        ],
        "unresolved": request.get("unresolved", []),
        "alternatives": 0,
        "source": {
            "path": point.path,
            "field": point.field,
            "observed": old,
            "id": key,
            "current": True,
            "label": f"{len(rows)} price stages",
            "actor": "Inferred from files",
        },
    }


def eligibility(tracks, model, source, docs, streams):
    """Keep a matching number on hold unless its surrounding document belongs to this order."""
    linked = bindings(tracks, model, source, docs, streams)
    roles = defaultdict(set)
    for s, role in linked:
        roles[s.now.path].add(role)
    cohort = {source.now.path}
    for path, seen in roles.items():
        if suffix(path) == BOOK and "quantity" in seen and seen & {"total", "gross"}:
            cohort.add(path)
        if any(s.now.path == path and s.draft for s in tracks) and seen & {
            "quantity",
            "total",
            "gross",
        }:
            cohort.add(path)
    explained = {s.now.location for s, _ in linked}
    stopped = set()
    for s in tracks:
        x = s.now
        if x.path not in cohort or x.location in explained:
            continue
        prior_quantity = [q for q, v in zip(model.quantity[:-1], s.values[:-1], strict=True) if v == q]
        quantity_conflict = (
            x.value != model.quantity[-1]
            and not x.symbol
            and x.role in ("quantity", None)
            and (
                order_label(x)
                or s.draft
                and re.match(r"\s+[a-zA-Z]{2,}", x.tail)
                and len(set(prior_quantity)) >= 2
            )
        )
        if quantity_conflict and s.draft:
            stopped.add(x.path)
            continue
        if quantity_conflict:
            raise Stop(f"Check the conflicting quantity in {x.path} · {x.field} first.")
        if x.role in (*MONEY, "rate") or (
            x.role == "money"
            and any(v in (model.gross[i], model.total[i]) for i, v in enumerate(cents(s)[:-1]) if v)
        ):
            if s.draft:
                stopped.add(x.path)
                continue
            raise Stop(
                f"The price in {x.path} · {x.field} disagrees with the other versions. Check the original documents."
            )
    cohort -= stopped
    links = [(s, role) for s, role in linked if s.now.path in cohort]
    for role in ("quantity", "total"):
        require(any(r == role for _, r in links), "The saved amounts belong to different documents.")
    known = {s.now.location for s, role in links}
    held = [
        {
            "path": p,
            "field": "Entire draft",
            "status": "uncertain",
            "why": "Its amount or quantity differs from this order. Review the draft separately.",
        }
        for p in sorted(stopped)
    ]
    for s in tracks:
        x = s.now
        if x.location in known or x.path in stopped:
            continue
        if x.value != model.quantity[-1] and not (
            x.role in (None, "money", "total", "gross", "discount", "rate")
            and x.path in cohort
            and x.value * 100 in (model.gross[-1], model.total[-1], model.discount[-1])
        ):
            continue
        classification, why = "uncertain", "A matching number alone cannot establish a copy."
        if s.values[0] == x.value and len(set(s.values)) == 1:
            classification, why = "unchanged", "Already present before the quantity changed."
        elif x.role == "excluded":
            why = "Its wording suggests another purpose."
        elif s.values == model.quantity:
            why = "It moved with the quantity, but there is no matching order context."
        held.append(
            {
                "path": x.path,
                "field": x.field,
                "text": x.text,
                "offset": x.start,
                "context": (x.label + x.text + x.tail).strip(),
                "status": classification,
                "why": why,
            }
        )
    require(len(held) <= 160 and len(links) <= 160, "Choose a smaller set of quote files.")
    return links, roles, held


def field_edits(docs, links, row, include, mode):
    """Splice individual numeric spans in the current wording, never an older sentence."""
    by_field = defaultdict(list)
    for s, role in links:
        x = s.now
        if x.path not in include:
            continue
        if role == "rate":
            if mode == "rate":
                continue
            scale = 1 if (0 < x.value < 1 and not x.tail.lstrip().startswith("%")) else 100
            ratio = Fraction(row["discount"] * scale, row["gross"])
            if ratio != x.value:
                places = len(x.text.partition(".")[2])
                fixed = ratio * 10**8
                require(fixed.denominator == 1, "The new percentage cannot be displayed exactly.")
                digits = str(int(fixed) % 10**8).zfill(8).rstrip("0").ljust(places, "0")
                value = str(int(ratio)) + (("." + digits) if digits else "")
                by_field[(x.path, x.field)].append((x.start, x.end, value, role))
            continue
        if role not in CHANGING:
            continue
        value = row[role]
        original = value if role == "quantity" else Fraction(value, 100)
        if original != x.value:
            replacement = format_span(x.text, role, value)
            if x.symbol and "." in replacement and len(replacement.split(".")[1]) == 1:
                replacement += "0"
            by_field[(x.path, x.field)].append((x.start, x.end, replacement, role))
    changes = {}
    for (name, field), parts in by_field.items():
        old = docs[name].fields[field]
        text = str(old)
        for start, end, after, _ in sorted(parts, reverse=True):
            text = text[:start] + after + text[end:]
        if field in docs[name].numbers or field in docs[name].formulas:
            from .sheets import number

            text = number(text)
        elif type(old) is int:
            require(text.isdigit(), "The new value does not fit this whole number.")
            text = int(text)
        roles = sorted({role for _, _, _, role in parts})
        changes[(name, field)] = (text, roles)
    return changes


def consequence_scores(channels, keys):
    """Each number depends on at most one link choice and the shared pricing policy.

    Intersect both possible answers with that small local truth table. This is
    exact for an independent product of link choices. A repeated price in
    three files has three displays but one financial range, never their sum.
    """
    report = {}
    for key in keys:
        gains = [[0, 0, 0], [0, 0, 0]]
        for link, monetary, before, possible in channels:
            if key not in ("quote.terms", link):
                continue
            all_values = set(possible)
            if link:
                all_values.add(before)
            if len(all_values) == 1:
                continue
            for answer in range(2):
                if key == "quote.terms":
                    remains = {possible[answer]}
                    if link:
                        remains.add(before)
                else:
                    remains = set(possible) if answer == 0 else {before}
                if len(remains) == 1:
                    if monetary:
                        gains[answer][0] += 1
                        gains[answer][1] = max(gains[answer][1], max(all_values) - min(all_values))
                    gains[answer][2] += 1
        report[key] = tuple(min(a, b) for a, b in zip(*gains, strict=True))
    return report


def rank(model, links, roles, held, modes, qty, symbol, tracks, inverse, streams):
    drafts = sorted({s.now.path for s, r in links if s.draft})
    strong = {
        d
        for d in drafts
        if {"quantity", "total"} <= roles[d]
        and all(all(s.points) for s, r in links if s.now.path == d and r in ("quantity", "total"))
    }
    strong.update(p for p in drafts if streams[p]["observations"] == 1)
    optional = sorted(set(drafts) - strong if len(modes) > 1 or inverse else set(drafts))
    rows = {mode: model.corrected(qty, mode) for mode in modes}
    prompts = {}
    if len(modes) > 1:
        fixed, rate = rows["fixed"], rows["rate"]
        prompts["quote.terms"] = (
            "How was the discount agreed?",
            [
                f"Keep {money(model.discount[-1], symbol)} off · total {money(fixed['total'], symbol)}",
                f"Keep {percent(model.rate)} off · total {money(rate['total'], symbol)}",
            ],
        )
    channels = []
    ask = {}
    for i, path in enumerate(optional):
        ask[path] = key = f"quote.draft.{i}"
        prompts[key] = (
            f"Should {path} follow this quote?",
            ["Update the unsent draft too", "Leave the whole draft as it is"],
        )
    for s, r in links:
        if r in CHANGING:
            channels.append(
                (
                    ask.get(s.now.path),
                    r != "quantity",
                    getattr(model, r)[-1],
                    tuple(v[r] for v in rows.values()),
                )
            )

    # A later count in ordinary wording can merit a separate question. An
    # address, identifier or earlier constant is never a candidate.
    held_at = {(a["path"], a["field"], a["offset"]): a for a in held if "offset" in a}
    included = {s.now.path for s, r in links} - set(optional)
    additional = {}
    for s in tracks:
        x = s.now
        item = held_at.get(x.location)
        if (
            not item
            or item["status"] != "uncertain"
            or x.path not in included
            or x.role is not None
            or x.symbol
            or x.value != model.quantity[-1]
            or not re.match(r"\s+[A-Za-z]{2,}", x.tail)
            or any(p is not None for p in s.points[:-1])
            or len(additional) >= 12
        ):
            continue
        k = f"quote.mention.{len(additional)}"
        additional[k] = s
        item["candidate"] = k
        prompts[k] = (
            f"Should “{item['context'][:110]}” use the order quantity?",
            [f"Also change this count to {qty}", f"Keep {x.text} here"],
        )
        channels.append((k, False, model.quantity[-1], tuple(qty for mode in modes)))
    scores = consequence_scores(channels, prompts)
    candidates = []
    for key, (name, options) in prompts.items():
        prices, spread, count = scores[key]
        # A decision leaving the main price unsettled cannot yield an executable quote.
        complete = len(modes) == 1 or key == "quote.terms"
        candidates.append(
            {
                "key": key,
                "question": name,
                "options": [{"index": i, "label": s} for i, s in enumerate(options)],
                "moneyFields": prices,
                "fields": count,
                "spreadCents": spread,
                "settlesPrice": complete,
                "method": "impact",
                "worst": 1,
            }
        )
    candidates.sort(
        key=lambda c: (
            not c["settlesPrice"],
            -c["moneyFields"],
            -c["spreadCents"],
            -c["fields"],
            c["key"],
        )
    )
    if inverse and len(inverse["options"]) > 1:
        require(
            len(modes) == 1,
            "Both packing and price terms are unclear. State the discount in the description first.",
        )
        for row in candidates:
            row["settlesInputs"] = False
        candidates.insert(0, targets.question(inverse))
    selected = candidates[0] if candidates else None
    return selected, candidates, set(optional), additional


def build(journal, request, answers, docs, ordinary):
    require(
        set(request)
        <= {
            "kind",
            "event",
            "wrong",
            "quantity",
            "protect",
            "unresolved",
            "agreement",
            "keepPercentage",
            "uncertain",
        },
        "Unsupported option for a quote correction.",
    )
    require(
        type(request.get("wrong")) is int and type(request.get("quantity")) is int,
        "Check the quantity before continuing.",
    )
    tracks, stages, streams = histories(journal, docs, request["wrong"])
    source, quantities, quantity = source_for(tracks, request["wrong"], request["quantity"])
    identifier = journal.read(source.now.path, source.now.field)
    require(request["event"] == identifier, "The source changed. Select the quantity again.")
    model = fit(tracks, quantities, source, docs, streams)
    links, roles, held = eligibility(tracks, model, source, docs, streams)
    inverse = targets.invert(docs, links, quantity)
    currencies = {
        {"USD": "$", "EUR": "€", "GBP": "£"}.get(x.symbol, x.symbol)
        for s, r in links
        for x in s.points
        if x and x.symbol
    }
    require(len(currencies) <= 1, "These currencies differ. Separate the quotes before continuing.")
    symbol = next(iter(currencies), "")
    modes = (["fixed"] if model.fixed else []) + (["rate"] if model.rate is not None else [])
    if len(modes) == 2 and model.corrected(quantity, "rate") == model.corrected(quantity, "fixed"):
        modes = ["fixed"]
    require(
        max(quantity * model.unit[-1], *model.total) <= 10**12,
        "This amount falls outside the quote comparison.",
    )
    paths = {s.now.path for s, r in links}
    # A formula can refute a pricing hypothesis even when the cached amounts agree.
    # Check formulas without applying or running a workbook.
    from .sheets import compute, order

    valid = []
    solutions = {}
    for mode in modes:
        updates = field_edits(docs, links, model.corrected(quantity, mode), paths, mode)
        compatible = []
        # The owner may choose a cause only when every resulting workbook agrees.
        for choice in inverse["options"] if inverse else [None]:
            agrees = True
            for name in sorted(paths):
                doc = docs[name]
                if not doc.formulas:
                    continue
                values = dict(doc.fields)
                values.update(
                    {k: v for (p, k), (v, r) in updates.items() if p == name and k not in doc.formulas}
                )
                if choice and name == inverse["path"]:
                    values[choice["field"]] = choice["after"]
                for k in order(doc.formulas):
                    values[k] = compute(doc.formulas[k]["expr"], values)
                for s, _role in links:
                    if s.now.path == name and s.now.field in doc.formulas:
                        field = s.now.field
                        expected = updates.get((name, field), (doc.fields[field], None))[0]
                        if expected != values[field]:
                            agrees = False
                if choice and name == inverse["path"]:
                    for k in doc.formulas:
                        if values[k] != doc.fields[k] and (name, k) not in updates:
                            agrees = False
            if agrees:
                compatible.append(choice)
        if compatible:
            valid.append(mode)
            solutions[mode] = compatible
    require(valid, "The workbook disagrees with the inferred price. Review its formulas.")
    # Remember the compatible alternatives *before* applying an explicit
    # instruction. A later, separately approved correction can change it.
    compatible_terms = {k: model.corrected(quantity, k) for k in valid}
    if request.get("keepPercentage"):
        require(
            "rate" in valid,
            "The agreement’s percentage is unavailable. Check the unit price and discount.",
        )
        valid = ["rate"]
    agreement = request.get("agreement")
    if agreement is not None:
        require(
            type(agreement) is dict
            and agreement.get("policy") in valid
            and type(agreement.get("value")) is int
            and (
                agreement["value"] == model.rate and agreement.get("symbol") == ""
                if agreement["policy"] == "rate"
                else agreement["value"] == model.discount[-1] and agreement.get("symbol") == symbol
            ),
            "The stated discount doesn’t fit the saved prices. Check the agreement before continuing.",
        )
        valid = [agreement["policy"]]
    if inverse:
        require(
            len(valid) == 1 or solutions[valid[0]] == solutions[valid[1]],
            "The packing choices depend on the price agreement. Describe the discount first.",
        )
        inverse["options"] = solutions[valid[0]]
    question, choices, optional, additional = rank(
        model, links, roles, held, valid, quantity, symbol, tracks, inverse, streams
    )
    require(
        type(answers) is dict
        and (
            not answers
            or question
            and answers.keys() == {question["key"]}
            and type(answers[question["key"]]) is int
            and answers[question["key"]] in range(len(question["options"]))
        ),
        "Choose one displayed answer for this quote.",
    )
    key = question["key"] if question else ""

    def resolved(answer, links, held):
        selected = valid[answer] if key == "quote.terms" else valid[0]
        require(len(valid) == 1 or key == "quote.terms", "A pricing ambiguity remains.")
        include = paths - optional
        manual = None
        if key in additional and answer == 0:
            manual = additional[key]
            links.append((manual, "quantity"))
            held = [item for item in held if item.get("candidate") != key]
        if key.startswith("quote.draft.") and answer == 0:
            include.add(sorted(optional)[int(key.split(".")[-1])])
        for path in sorted(paths - include):
            held.append(
                {
                    "path": path,
                    "field": "Entire draft",
                    "status": "uncertain",
                    "why": "This draft needs its own confirmation. None of its fields will change.",
                }
            )
        row = model.corrected(quantity, selected)
        desired = field_edits(docs, links, row, include, selected)
        if inverse:
            pick = answer if key == "quote.inputs" else 0
            chosen = inverse["options"][pick]
            desired[inverse["path"], chosen["field"]] = (chosen["after"], ["input"])
        items = [
            {"event": journal.read(p, k), "value": v}
            for (p, k), (v, rs) in sorted(desired.items())
            if k not in docs[p].formulas
        ]
        require(items, "No direct input could be corrected.")
        raw = {"kind": "fix", "items": items, "infer": False}
        for k in ("protect", "unresolved"):
            if k in request:
                raw[k] = request[k]
        aliases = {
            journal.read(s.now.path, s.now.field)
            for s, role in links
            if s.now.path in include and role in ("discount", "rate") and not inverse
        }
        plan, writes = ordinary(journal, raw, {}, aliases=aliases)
        actual = {(c["path"], c["field"]): c["after"] for c in plan["changes"]}
        if row["total"] < 0 or row["discount"] > row["gross"]:
            plan["errors"].append(
                "This amount would exceed the corrected subtotal. Check the agreement."
            )
        if any(actual.get(addr) != v for addr, (v, rs) in desired.items()):
            plan["errors"].append("A formula prevented one of the proposed changes.")
        for p, k in actual.keys() - desired.keys():
            if k not in docs[p].formulas:
                plan["errors"].append("An unexpected dependency would change another field.")
        if plan["errors"]:
            plan["ready"] = False
        for item in plan["changes"] + plan["steps"]:
            addr = item["path"], item["field"]
            if addr in desired and item["field"] not in docs[item["path"]].formulas:
                item["reason"] = " · ".join(TITLE[r] for r in desired[addr][1])
                if manual and addr == manual.now.location[:2]:
                    item["reason"] = "You confirmed that the later count belongs to this order."
        samples = model.rows()
        info = {
            "drafts": sorted({s.now.path for s, r in links if s.draft}),
            "saved": samples,
            "quantity": quantity,
            "currency": symbol,
            "rateBps": model.rate,
            "policy": selected,
            "possibilities": {k: compatible_terms[k] for k in valid},
            "otherTerms": {}
            if inverse
            else {k: v for k, v in compatible_terms.items() if k not in valid},
            "result": row,
            "ranking": choices,
            "included": sorted(include),
            "held": held,
            "streams": [streams[p] for p in sorted(paths)],
            "sources": [
                {
                    "seq": snap["seq"],
                    "files": {p: snap["files"][p] for p in sorted(paths) if p in snap["files"]},
                    "observations": {
                        p: snap["observations"][p] for p in sorted(paths) if p in snap["files"]
                    },
                }
                for snap in stages
            ],
            "links": [
                s.witness(role) | ({"confirmed": key} if s == manual else {}) for s, role in links
            ],
        }
        if inverse:
            info["inverse"] = {**inverse, "selected": pick}
        info["onlyCurrent"] = [p for p in sorted(paths) if streams[p]["observations"] == 1]
        info["uncertain"] = request.get("uncertain", [])
        plan.update(
            request=request,
            answers=({key: answer} if question else {}),
            quote=info,
            label="Correct the quoted quantity",
        )
        plan["proof"]["modelAnswers"] = {}
        # Also show unchanged controls and negotiated inputs that existed before the mistaken edit.
        unchanged = {
            (entry["path"], entry["field"]): entry
            for entry in plan["kept"]
            if entry["path"] in paths or entry["path"] in {t["path"] for t in held}
        }
        for track, role in links:
            name, field = track.now.path, track.now.field
            if (name, field) not in actual and role in ("rate", "unit", "discount", "fee"):
                unchanged[name, field] = {
                    "path": name,
                    "field": field,
                    "actor": "Saved version",
                    "value": docs[name].fields[field],
                    "why": "Preserve the latest pricing terms.",
                }
        for item in held:
            name, field = item["path"], item["field"]
            if (name, field) not in actual and field in docs[name].fields:
                unchanged[name, field] = {
                    "path": name,
                    "field": field,
                    "actor": "Saved version",
                    "value": docs[name].fields[field],
                    "why": item["why"],
                }
        plan["kept"] = [unchanged[k] for k in sorted(unchanged)]
        return plan, writes

    if answers or not question:
        return resolved(answers.get(key), links, held)

    # Two actual patch previews share the file analysis. No approval, document
    # hash or price-dependent edit from either branch escapes as settled.
    options = [resolved(i, links.copy(), held.copy())[0] for i in range(len(question["options"]))]
    plan = options[0 if key == "quote.terms" else 1]
    by_address = [{c["id"]: c for c in opt["changes"]} for opt in options]
    metadata = {k: v for branch in by_address for k, v in branch.items()}
    plan["changes"], plan["alternatives"] = [], []
    for addr, item in sorted(metadata.items()):
        values = [mix.get(addr, {}).get("after", item["before"]) for mix in by_address]
        if all(v == values[0] for v in values):
            plan["changes"].append(item)
        else:
            plan["alternatives"].append(
                {k: v for k, v in item.items() if k != "after"}
                | {"options": [{"value": v, "blocked": False} for v in values]}
            )
    shared = {c["id"] for c in plan["changes"]}
    pending = {(c["path"], c["field"]) for c in plan["alternatives"]}
    plan.update(
        question=question,
        answers={},
        ready=False,
        writes={},
        cacheUpdates=[],
        errors=[],
        roots=[r for r in plan["roots"] if r["id"] in shared],
        steps=[s for s in plan["steps"] if s["id"] in shared],
        kept=[v for v in plan["kept"] if (v["path"], v["field"]) not in pending],
    )
    if key == "quote.terms":
        plan["quote"].update(policy=None, result=None)
    if key == "quote.inputs":
        plan["quote"]["inverse"]["selected"] = None
    for hidden in ("proof", "lineage", "introduced"):
        plan.pop(hidden, None)
    return plan, {}
