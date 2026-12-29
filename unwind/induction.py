"""Bounded optional calculations from uninstrumented saved copies.

Train on earlier aligned observations. Check the last pair separately. Every
link has an explicit 'keep' choice, even with perfect fit.
"""

from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict

from .causal import op, ref, var


def integer(value):
    if type(value) is int and abs(value) < 10**9:
        return value
    if type(value) is str and re.fullmatch(r"(?:0|-?[1-9]\d{0,8})", value):
        return int(value)
    return None


def token(value):
    if integer(value) is not None:
        return ("", integer(value), "")
    if type(value) is str:
        m = re.fullmatch(r"([^\d]{0,120})(0|[1-9]\d{0,8})([^\d]{0,120})", value)
        if m and not re.search(r"[\w.,-]$", m[1]) and not re.match(r"[\w]", m[3]):
            return m[1], int(m[2]), m[3]
    return None


def date_part(value):
    if type(value) is not str:
        return None
    m = re.fullmatch(r"([^\d]{0,120})(\d{4}-\d{2}-\d{2}|\d{8})(T\d{6}Z?|[^\d]{0,120})", value)
    if not m:
        return None
    try:
        date = dt.date.fromisoformat(
            m[2] if "-" in m[2] else m[2][:4] + "-" + m[2][4:6] + "-" + m[2][6:]
        )
    except ValueError:
        return None
    return m[1], date, m[3], "-" in m[2]


def numeric_rules(pairs, new, source):
    if len(pairs) < 3 or len({x for x, y in pairs[:-1]}) < 2:
        return []
    x0, y0 = pairs[0]
    x1, y1 = next((x, y) for x, y in pairs[:-1] if x != x0)
    found = []
    if (y1 - y0) % (x1 - x0) == 0:
        rate = (y1 - y0) // (x1 - x0)
        intercept = y0 - rate * x0
        if (
            0 < abs(rate) <= 100000
            and abs(intercept) < 10**9
            and (rate, intercept) != (1, 0)
            and all(rate * x + intercept == y for x, y in pairs)
        ):
            expression = op("times", source, rate)
            if intercept:
                expression = op("plus", expression, intercept)
            label = f"multiply by {rate}"
            if intercept:
                label += f" and {'add' if intercept > 0 else 'subtract'} {abs(intercept)}"
            found.append((expression, rate * new + intercept, label))
    if min(x for x, y in pairs) > 0 and min(y for x, y in pairs) > 0 and new > 0:
        for capacity in range(2, 33):
            if all((x + capacity - 1) // capacity == y for x, y in pairs):
                found.append(
                    (
                        op("ceildiv", source, capacity),
                        (new + capacity - 1) // capacity,
                        f"round up to groups of {capacity}",
                    )
                )
    return found if 0 < len(found) <= 9 else []


def pattern_links(events, root, by_id):
    src = by_id[root["id"]]
    if "expr" in src or src.get("previous") is None:
        return {}
    source = src["slot"]
    earlier = [e for e in events if e.get("slot") == source and e["seq"] <= src["seq"]]
    if len(earlier) < 2:
        return {}
    pairs_by_slot = defaultdict(list)
    # Every source transition in the window must match a saved target write.
    # An intervening rewrite invalidates this family of explanations.
    wanted = {e["seq"]: e["observed"] for e in earlier}
    first = min(wanted)
    invalid = set()
    for e in events:
        if not e.get("slot") or e["slot"] == source or not first <= e["seq"] <= src["seq"]:
            continue
        if "expr" in e or e["seq"] not in wanted or e["observed"] is None:
            invalid.add(e["slot"])
        else:
            pairs_by_slot[e["slot"]].append((wanted[e["seq"]], e))
    numeric = integer(root["after"])
    day = date_part(root["after"])
    if numeric is None and not day:
        return {}
    links = {}
    for slot, records in pairs_by_slot.items():
        if slot in invalid or len(records) != len(wanted):
            continue
        e = records[-1][1]
        candidates = []
        if numeric is not None and not day:
            entries = [(integer(s), token(t["observed"])) for s, t in records]
            if (
                any(x is None or y is None for x, y in entries)
                or len({(y[0], y[2]) for x, y in entries}) != 1
            ):
                continue
            left, _, right = entries[-1][1]
            source_expr = (
                ref(src["id"]) if type(src["observed"]) is int else op("number", ref(src["id"]))
            )
            samples = [(x, y[1]) for x, y in entries]
            for expr, predicted, label in numeric_rules(samples, numeric, source_expr):
                if type(e["observed"]) is str:
                    expr = op("text", expr)
                    if left or right:
                        expr = op("concat", left, expr, right)
                    predicted = left + str(predicted) + right
                candidates.append((expr, predicted, label))
        if day:
            entries = [(date_part(s), date_part(t["observed"])) for s, t in records]
            if any(not x or not y or x[0] or x[2] for x, y in entries) or day[0] or day[2]:
                continue
            offsets = {(y[1] - x[1]).days for x, y in entries}
            if len(offsets) != 1 or len({(y[0], y[2], y[3]) for x, y in entries}) != 1:
                continue
            delta = next(iter(offsets))
            if abs(delta) > 366:
                continue
            prefix, _, suffix, hyphens = entries[-1][1]
            try:
                predicted = (day[1] + dt.timedelta(days=delta)).isoformat()
            except OverflowError:
                continue
            if not hyphens:
                predicted = predicted.replace("-", "")
            expr = op("date", ref(src["id"]), delta, hyphens)
            if prefix or suffix:
                expr = op("concat", prefix, expr, suffix)
            label = (
                "use the same day"
                if delta == 0
                else f"keep {abs(delta)} day{'s' if abs(delta) != 1 else ''} {'earlier' if delta < 0 else 'later'}"
            )
            candidates.append((expr, prefix + predicted + suffix, label))
        if not candidates or all(alt == e["observed"] for _, alt, _ in candidates):
            continue
        key = "pattern." + e["id"]
        prompt = f"Should {e['path']} · {e['field']} follow {src['field']}?"
        options = [{"value": 0, "label": f"Keep {str(e['observed'])[:90]}"}]
        expression = e["observed"]
        for n, (expr, v, label) in enumerate(candidates, 1):
            options.append({"value": n, "label": f"Use {str(v)[:90]} · {label}"})
            expression = op("if", op("eq", var(key), n), expr, expression)
        evidence = [{"source": x, "target": t["observed"], "seq": t["seq"]} for x, t in records]
        links[e["id"]] = (
            key,
            {"question": prompt, "options": options, "examples": evidence},
            expression,
            f"Possible pattern across {len(records)} saved moments. Requires your choice.",
        )
    return links
