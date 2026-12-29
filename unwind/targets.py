"""Inverse projection for a calculated quantity in a workbook.

The domain is a graph of nonnegative integer sums, products and whole-pack
rounding. A leaf can occur more than once. Each proposed edit changes one
literal cell, never a formula. There is no assumption of linearity.
"""

from __future__ import annotations

import re
from bisect import bisect_left

from . import require
from .causal import edges
from .quote_fields import book_labels
from .sheets import order

LIMIT = 1_000_000


def interval_solutions(formulas, fields, target, goal, limit=LIMIT):
    """Find every feasible interval for a single changed input by two monotone searches."""
    require(type(goal) is int and 1 <= goal <= limit <= LIMIT, "Enter a supported positive quantity.")
    require(target in formulas, "Choose a calculated quantity.")
    required = {target}
    steps = []
    for label in reversed(order(formulas)):
        if label in required:
            steps.append(label)
            required |= edges(formulas[label]["expr"])
    inputs = sorted(required - formulas.keys())
    require(0 < len(inputs) <= 32 and len(steps) <= 64, "Narrow the quantity calculation.")
    for k in inputs:
        require(
            type(fields.get(k)) is int and 0 < fields[k] <= LIMIT,
            "Packing inputs must be positive whole counts.",
        )

    def evaluate(expr, values):
        if type(expr) is int:
            require(0 <= expr <= LIMIT, "A count constant is outside the supported range.")
            return expr
        require(type(expr) is dict, "The quantity uses a fractional input.")
        if "ref" in expr:
            return values[expr["ref"]]
        name, args = expr["op"], expr["args"]
        if name == "if":
            # ROUNDUP(x/k,0) includes a sign test. All permitted ancestors are nonnegative.
            check, yes, _ = args
            require(
                isinstance(check, dict)
                and check.get("op") == "atleast"
                and isinstance(yes, dict)
                and yes.get("op") == "ceildiv"
                and check["args"] == [yes["args"][0], 0],
                "Unsupported conditional quantity.",
            )
            return evaluate(yes, values)
        require(
            name in ("sheetAdd", "plus", "sheetMultiply", "times", "ceildiv"),
            "Only positive sums, products and pack rounding can be inverted.",
        )
        a, b = (evaluate(x, values) for x in args)
        if name == "ceildiv":
            require(type(args[1]) is int and b > 0, "The pack size must be a fixed positive number.")
            return (a + b - 1) // b
        result = a + b if name in ("sheetAdd", "plus") else a * b
        require(result.bit_length() <= 256, "Quantity expression grows too large.")
        return result

    domain = range(1, limit + 1)
    solutions = []
    for cell in inputs:

        def value(n, selected=cell):
            values = {k: fields[k] for k in inputs}
            values[selected] = n
            for name in reversed(steps):
                values[name] = evaluate(formulas[name]["expr"], values)
            return values[target]

        current = fields[cell]
        require(value(current) == fields[target] != goal, "The current formula or correction changed.")
        lo = bisect_left(domain, goal, key=value) + 1
        hi = bisect_left(domain, goal + 1, key=value)
        if lo <= hi:
            recommended = max(lo, min(current, hi))
            require(
                recommended != current and value(recommended) == goal, "Check the calculated quantity."
            )
            solutions.append(
                {"field": cell, "before": current, "after": recommended, "low": lo, "high": hi}
            )
    return inputs, solutions


def input_label(fields, key):
    sheet, address = key.split("!")
    col, row = re.fullmatch(r"([A-Z]+)(\d+)", address).groups()
    labels = []
    if len(col) == 1 and col != "A":
        labels.append(f"{sheet}!{chr(ord(col) - 1)}{row}")
    if int(row) > 1:
        labels.append(f"{sheet}!{col}{int(row) - 1}")
    return next(
        (
            fields[k].strip()[:65]
            for k in labels
            if isinstance(fields.get(k), str) and re.search("[A-Za-z]", fields[k])
        ),
        address,
    )


def invert(docs, links, goal):
    calculated = [
        s.now for s, r in links if r == "quantity" and s.now.field in docs[s.now.path].formulas
    ]
    if not calculated:
        return None
    require(len(calculated) == 1, "Only one calculated quantity can be changed at a time.")
    x = calculated[0]
    doc = docs[x.path]
    inputs, options = interval_solutions(doc.formulas, doc.fields, x.field, goal)
    labels = {**book_labels(doc.raw), **doc.fields}
    names = {k: input_label(labels, k) for k in inputs}
    used = {s.now.field for s, r in links if s.now.path == x.path and r != "quantity"}
    options = [v for v in options if v["field"] not in used and v["field"] in doc.numbers]
    require(options, "No single input edit can produce this quantity. Check the packing instructions.")
    size = sum(v["high"] - v["low"] + 1 for v in options)
    require(
        size <= 12,
        f"There are {size} possible input values. Confirm the intended quantity in the workbook before continuing.",
    )
    # A nearest value is a distance estimate, never authorization to pick that value.
    options = [
        {**entry, "label": names[entry["field"]], "after": value}
        for entry in options
        for value in range(entry["low"], entry["high"] + 1)
    ]
    return {
        "path": x.path,
        "field": x.field,
        "label": input_label(labels, x.field),
        "formula": doc.formulas[x.field]["text"],
        "target": goal,
        "before": doc.fields[x.field],
        "inputs": [{"field": k, "label": names[k], "value": doc.fields[k]} for k in inputs],
        "options": options,
    }


def question(inverse):
    parts = inverse["inputs"]

    def label(choice):
        row = choice["field"]
        if len(parts) <= 3:
            return " · ".join(
                f"{part['label']} {choice['after'] if part['field'] == row else part['value']}"
                for part in parts
            )
        return f"Change {choice['label']} from {choice['before']} to {choice['after']}"

    return {
        "key": "quote.inputs",
        "question": f"How should the order reach {inverse['target']} {inverse['label'].lower()}?",
        "options": [
            {"index": i, "label": label(option)} for i, option in enumerate(inverse["options"])
        ],
        "fields": len({item["field"] for item in inverse["options"]}),
        "moneyFields": 0,
        "spreadCents": 0,
        "settlesPrice": True,
        "method": "inverse",
        "worst": 1,
    }
