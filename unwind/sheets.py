"""A non-executable subset of Excel formulas with bounded decimal arithmetic.

References stay within a worksheet. Formula text never changes. The writable
spans of formula cells are solely their result caches. Unknown or contradictory
workbooks stop at intake.
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, localcontext
from graphlib import CycleError, TopologicalSorter

from . import Stop, require
from .causal import calculate, edges, op, ref

ADDRESS = r"\$?([A-Z]{1,3})\$?([1-9][0-9]{0,6})"


def address(text):
    match = re.fullmatch(ADDRESS, text)
    require(match, "Expected a same-sheet cell reference.")
    chars, row = match.groups()
    col = 0
    for c in chars:
        col = col * 26 + ord(c) - 64
    require(col <= 16384 and int(row) <= 1048576, "Cell outside the worksheet.")
    return chars, int(row)


def number(value):
    """Use integers or short canonical decimal strings throughout the JSON protocol."""
    require(
        type(value) in (str, int, Decimal)
        and re.fullmatch(r"-?[0-9]{1,15}(?:\.[0-9]{1,8})?", str(value)),
        "Use a plain worksheet number with at most eight decimal places.",
    )
    x = Decimal(value)
    if x == x.to_integral_value():
        return int(x)
    s = format(x, "f").rstrip("0")
    require(len(s.lstrip("-0.").replace(".", "")) <= 15, "Too many significant digits.")
    return s


def arithmetic(name, args):
    """No binary floating point or implicit worksheet text conversions."""
    with localcontext() as ctx:
        ctx.prec = 40
        x, y = (Decimal(number(n)) for n in args)
        if name == "sheetAdd":
            result = x + y
        elif name == "sheetMultiply":
            result = x * y
        elif name == "sheetDivide":
            require(y != 0, "The worksheet divides by zero.")
            result = x / y
            require(result * y == x, "Only exact division is supported.")
        else:
            require(name == "sheetRound" and y == 2, "Only ROUND to two places is supported.")
            result = x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        s = format(result, "f")
        return number(s.rstrip("0").rstrip(".") if "." in s else s)


def parse_formula(text, sheet):
    """Translate operations to the same scalar algebra used by agents."""
    require(
        type(text) is str and 1 <= len(text) <= 300 and text.isascii(),
        "Use a short, ordinary worksheet formula.",
    )
    f = text.strip().upper()

    def cell(label):
        c, r = address(label)
        return ref(f"{sheet}!{c}{r}")

    def atom(token):
        word = token.strip()
        if re.fullmatch(r"[0-9]{1,15}(?:\.[0-9]{1,4})?", word):
            return number(word)
        return cell(word)

    match = re.fullmatch(r"ROUNDUP\(\s*(" + ADDRESS + r")\s*/\s*([1-9]\d{0,6})\s*,\s*0\s*\)", f)
    if match:
        n = cell(match[1])
        k = int(match[4])
        # ROUNDUP rounds away from zero, including negative values.
        return op(
            "if",
            op("atleast", n, 0),
            op("ceildiv", n, k),
            op("times", -1, op("ceildiv", op("times", -1, n), k)),
        )
    match = re.fullmatch(r"SUM\(\s*(" + ADDRESS + r")\s*:\s*(" + ADDRESS + r")\s*\)", f)
    if match:
        c1, x = address(match[1])
        c2, y = address(match[4])
        require(c1 == c2 and x <= y < x + 128, "SUM needs one column and at most 128 contiguous cells.")
        items = [cell(c1 + str(i)) for i in range(x, y + 1)]
        while len(items) > 1:
            items = [
                op("sheetAdd", items[i], items[i + 1]) if i + 1 < len(items) else items[i]
                for i in range(0, len(items), 2)
            ]
        return items[0]
    rounded = re.fullmatch(r"ROUND\((.+),\s*2\s*\)", f)
    if rounded:
        f = rounded[1]
    stream = re.findall(r"\$?[A-Z]{1,3}\$?[0-9]+|[0-9]+(?:\.[0-9]+)?|[^\s]", f)
    require(0 < len(stream) <= 42, "Formula is too large.")
    pos = 0

    def accept(token):
        nonlocal pos
        if pos < len(stream) and stream[pos] == token:
            pos += 1
            return True
        return False

    def factor():
        nonlocal pos
        if accept("("):
            result = expression()
            require(accept(")"), "Incomplete worksheet parentheses.")
        else:
            require(pos < len(stream), "Missing operand.")
            result = atom(stream[pos])
            pos += 1
        if accept("%"):
            result = op("sheetMultiply", result, "0.01")
        return result

    def term():
        result = factor()
        while pos < len(stream) and stream[pos] in ("*", "/"):
            if accept("*"):
                result = op("sheetMultiply", result, factor())
            else:
                accept("/")
                result = op("sheetDivide", result, factor())
        return result

    def expression():
        result = term()
        while pos < len(stream) and stream[pos] in ("+", "-"):
            negative = accept("-")
            if not negative:
                accept("+")
            right = term()
            if negative:
                right = op("sheetMultiply", -1, right)
            result = op("sheetAdd", result, right)
        return result

    result = expression()
    require(pos == len(stream), "Unsupported worksheet calculation.")
    return op("sheetRound", result, 2) if rounded else result


def bind(expr, identifiers):
    if type(expr) is not dict:
        return expr
    if "ref" in expr:
        return ref(identifiers[expr["ref"]])
    return op(expr["op"], *(bind(t, identifiers) for t in expr["args"]))


def order(formulas):
    requires = {k: sorted(edges(e["expr"]) & formulas.keys()) for k, e in formulas.items()}
    try:
        return list(TopologicalSorter(requires).static_order())
    except CycleError as ex:
        raise Stop("Circular worksheet formulas are outside this repair.") from ex


def compute(expr, values):
    if type(expr) is not dict:
        return expr
    if "ref" in expr:
        v = values.get(expr["ref"])
    else:
        v = calculate(expr["op"], [compute(x, values) for x in expr["args"]])
    if expr.get("op") == "atleast" and type(v) is bool:
        return v
    return number(v)


def finish(part, formulas, caches):
    require(formulas.keys() == caches.keys(), "Every formula needs an explicit result slot.")
    require(len(formulas) <= 1200, "Too many formulas in one worksheet.")
    part.formulas = formulas
    if not formulas:
        return
    values = {k: s.value for k, s in part.spans.items()}
    for k in order(formulas):
        rule = formulas[k]
        require(
            edges(rule["expr"]) <= part.numbers | formulas.keys(),
            "A worksheet calculation requires numeric cells.",
        )
        predicted = compute(rule["expr"], values)
        start, end, text, encode = caches[k]
        require(
            not text or number(text) == predicted,
            f"Saved result for {k} disagrees with the formula. Recalculate it first.",
        )
        values[k] = predicted
        part.add(k, start, end, predicted, encode)


def describe(j, docs, files, expressions, actor, facts):
    """Bind formulas to input versions at every saved workbook revision."""
    from .journal import slot

    formulas = {}
    heads = j.heads()
    for path, doc in docs.items():
        if not doc.formulas:
            continue
        # Even when an output is unchanged, reading a new input version must
        # advance the calculation. Do not create copies on unrelated captures.
        if (
            files[path] == j.current.get(path)
            and not any(k.startswith(path + "\x1f") for k in expressions)
            and all(
                heads.get(slot(path, k), {}).get("formula") == rule["text"]
                for k, rule in doc.formulas.items()
            )
        ):
            continue
        for key, rule in doc.formulas.items():
            name = slot(path, key)
            require(name not in expressions, "A workbook formula already supplies the calculation.")
            formulas[name] = rule
            expressions[name] = doc.fields[key]
    events = j.describe(docs, actor, expressions, facts)
    numeric = {slot(path, field) for path, doc in docs.items() for field in doc.numbers}
    for event in events:
        if event.get("slot") in numeric:
            event["sheetNumber"] = True
    if not formulas:
        return events
    versions = {s: e["id"] for s, e in j.heads().items()}
    versions.update({e["slot"]: e["id"] for e in events if e.get("slot")})
    rows = {e["slot"]: e for e in events if e.get("slot") in formulas}
    result = [e for e in events if e.get("slot") not in formulas]
    for path, doc in docs.items():
        for key in order(doc.formulas):
            name = slot(path, key)
            if name not in rows:
                continue
            event = rows[name]
            rule = formulas[name]
            event["formula"] = rule["text"]
            event["expr"] = bind(
                rule["expr"], {k: versions[slot(path, k)] for k in edges(rule["expr"])}
            )
            result.append(event)
    return result
