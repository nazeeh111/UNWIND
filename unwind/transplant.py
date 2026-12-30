"""Transport a decision through a later edit without picking a convenient diff.

Compare explicit single-total assertions by their named role and value.
For ordinary prose a selected token must land at the same position in every
maximum-cardinality common subsequence and pass a separate context test.
"""

from __future__ import annotations

import re
from collections import Counter

from . import Stop, require

TOKEN = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?|[^\W\d_]+|[^\s]", re.UNICODE)
LIMIT = 512


def consensus(left, right, needed):
    """For each selected original position, return its forced match or None.

    A common subsequence that omits row i crosses a cut in the other string.
    A match through (i,j) has one more token than its two flanking rectangles.
    Prefix rows are saved for requested positions only.
    """
    require(len(left) <= LIMIT and len(right) <= LIMIT, "This field is too long to align safely.")
    require(all(0 <= i < len(left) for i in needed), "Missing source token.")
    if left == right:
        return {i: i for i in needed}
    width = len(right)
    pref = {}
    previous = [0] * (width + 1)
    for i, value in enumerate(left):
        if i in needed:
            pref[i] = previous
        row = [0]
        for j, peer in enumerate(right):
            row.append(previous[j] + 1 if value == peer else max(previous[j + 1], row[-1]))
        previous = row
    best = previous[-1]
    fixed = {}
    after = [0] * (width + 1)
    for i in reversed(range(len(left))):
        if i in needed:
            before = pref[i]
            fixed[i] = None
            if max(x + y for x, y in zip(before, after, strict=True)) < best:
                support = [
                    j
                    for j, other in enumerate(right)
                    if other == left[i] and before[j] + 1 + after[j + 1] == best
                ]
                if len(support) == 1:
                    fixed[i] = support[0]
        row = [0] * (width + 1)
        for j in reversed(range(width)):
            row[j] = after[j + 1] + 1 if right[j] == left[i] else max(row[j + 1], after[j])
        after = row
    return fixed


def words(text):
    return list(TOKEN.finditer(str(text)))


def token_number(text, start, end):
    result = [i for i, m in enumerate(words(text)) if m.span() == (start, end)]
    require(len(result) == 1, "The number no longer has a clear boundary.")
    return result[0]


# A narrow second proof for a sentence whose subject and amount exchanged
# places. Compare the unique operands of a typed equality. Word order
# alone should not let an incidental article decide the fate of a total.
PRICE_NAME = (
    r"(?:(?:the|our|your) )?(?:(?:net|final|agreed|quoted) (?:total|price|amount|cost)"
    r"|(?:order |grand )?total(?: price| cost| amount| due)?|(?:amount|balance) due)"
)
PREFACE = r"^(?:for (?:[a-z]+(?:['’]s)? ){0,3}(?:records|reference|review|clarity), )"
CAVEATS = frozenset(
    "not never no old previous originally prior former formerly cancelled canceled rejected "
    "obsolete outdated historical pending possible tentative estimated estimate deposit advance "
    "unconfirmed maybe might instead excluding refunded refund credit surcharge".split()
)


def total_statement(text, tokens, index, products):
    token = tokens[index]
    if sum(t[0][0].isdigit() for t in tokens) != 1:
        return None
    before = text[: token.start()].lower()
    after = text[token.end() :].lower()
    symbol = re.search(r"([$£€])\s*$", before)
    if not symbol or "#" in text:
        return None
    sentence = " ".join((before[: symbol.start()] + "#" + after).split()).removesuffix(".")
    sentence = re.sub(PREFACE, "", sentence)
    result = re.fullmatch(
        rf"(?:{PRICE_NAME} (?:is |equals |comes to )?#|# (?:is|equals) {PRICE_NAME})"
        r"(?: for (?:the )?([a-z]+(?: [a-z]+){0,3}))?",
        sentence,
    )
    if result and (not result[1] or result[1] in products):
        return symbol[1]
    return None


def commercial_facts(value, products):
    """Count financial and product claims even when the older sentence survives.

    A forced match alone cannot disprove a correction appended elsewhere.
    Sign and currency are part of an amount, including accounting parentheses.
    """
    if not isinstance(value, str):
        return []
    text = value.casefold()
    result = []
    for token in words(text):
        if not token[0][0].isdigit():
            continue
        prefix = text[max(0, token.start() - 88) : token.start()].rstrip()
        tail = text[token.end() : token.end() + 96].lstrip()
        money = re.search(r"([$£€]|\b(?:usd|gbp|eur))\s*([+\-−–—]?)$", prefix)
        if money:
            kind = money[1]
            sign = money[2] or prefix[: money.start()].rstrip()[-1:]
        else:
            sign = prefix[-1:]
            if re.match(r"%|(?:percent|per cent)\b", tail):
                kind = "%"
            elif any(re.match(re.escape(noun) + r"\b", tail) for noun in products):
                kind = "product"
            elif re.search(
                r"\b(?:qty|quantity|saving[s]?|discount|balance|total|subtotal|rebate|price|amount|cost)"
                r"(?:\s+(?:due|is|of|now|should|be|to|was|equals|at)){0,4}\s*[:=]?$",
                prefix,
            ):
                kind = "label"
            else:
                continue
        result.append((kind, token[0], sign if sign in {"+", "-", "−", "–", "—", "("} else ""))
    return sorted(result)


def guard_claims(old, live, products):
    """An old fact surviving is insufficient if a competing figure was added."""
    previous = Counter(commercial_facts(old, products))
    current = Counter(commercial_facts(live, products))
    if current == previous:
        return

    def describe(facts):
        kind, amount, sign = next(iter(facts))
        symbol = kind if kind not in ("label", "product", "%") else ""
        return sign + symbol + amount[:36] + ("%" if kind == "%" else "") + (")" if sign == "(" else "")

    lost = previous - current
    added = current - previous
    if lost and added:
        raise Stop(f"A later edit changed {describe(lost)} to {describe(added)}.")
    if added:
        raise Stop(f"A later edit also mentions {describe(added)}. Check which value applies.")
    raise Stop(f"A later edit removed {describe(lost)} or changed its meaning.")


def transport(old, live, indexes, *, total=False, products=()):
    """Follow numeric anchors through one later save of the same field."""
    source = words(old)
    current = words(live)
    require(
        all(0 <= i < len(source) and source[i][0][0].isdigit() for i in indexes),
        "A saved number is missing.",
    )
    if old == live and type(old) is type(live):
        return {i: i for i in indexes}
    require(type(old) is type(live) is str, "A later edit changed a number.")
    guard_claims(old, live, products)
    a = [t[0].casefold() for t in source]
    b = [t[0].casefold() for t in current]
    require(
        [w for w in a if w in CAVEATS] == [w for w in b if w in CAVEATS],
        "The wording may change the meaning of this number.",
    )

    if total and len(indexes) == 1:
        i = next(iter(indexes))
        currency = total_statement(old, source, i, products)
        numeric = [j for j, t in enumerate(b) if t[0].isdigit()]
        now = total_statement(live, current, numeric[0], products) if len(numeric) == 1 else None
        if currency or now:
            require(
                currency == now and a[i] == b[numeric[0]],
                "The total may refer to a different item or agreement.",
            )
            return {i: numeric[0]}

    # A preserved span and its immediate context must survive in every best
    # alignment. At field boundaries require the same type of boundary.
    def context(i):
        # Preserve up to two words on either side, looking past a currency
        # mark. A clause boundary ends the window. A prefix can change the
        # capitalization of a previously sentence-initial word.
        for direction in (-1, 1):
            count = 0
            k = i + direction
            while 0 <= k < len(a) and count < 2:
                if a[k].isalnum():
                    yield k
                    count += 1
                elif a[k] not in ("$", "£", "€", "%"):
                    break
                k += direction

    required = set(indexes) | {k for i in indexes for k in context(i)}
    positions = consensus(a, b, required)
    for i in indexes:
        j = positions[i]
        require(j is not None, "A later edit changed, removed or duplicated a required number.")
        require(
            all(positions[k] == j + k - i for k in context(i)),
            "The phrase describing a price or count changed.",
        )
        for delta in (-1, 1):
            x, y = i + delta, j + delta
            if 0 <= x < len(a):
                require(
                    0 <= y < len(b) and a[x] == b[y] and (not a[x].isalnum() or positions[x] == y),
                    "The words next to a price or count changed.",
                )
                lo, hi = sorted((i, x))
                gap = old[source[lo].end() : source[hi].start()]
                now = live[current[lo - i + j].end() : current[hi - i + j].start()]
                require(gap == now, "The boundary of a number changed.")
            else:
                require(not 0 <= y < len(b), "A later edit changed a number at the edge of this field.")
    return {i: positions[i] for i in indexes}


def substitute(text, changes):
    """Apply indexed substitutions in place. All other characters survive."""
    tokens = words(text)
    chunks = []
    pos = 0
    for i, replacement in sorted(changes.items()):
        start, end = tokens[i].span()
        require(
            re.fullmatch(r"\d+(?:,\d{3})*(?:\.\d+)?", replacement), "Check the proposed numeric value."
        )
        chunks.extend([text[pos:start], replacement])
        pos = end
    chunks.append(text[pos:])
    result = "".join(chunks)
    require(
        [m[0] for m in words(result)] == [changes.get(i, m[0]) for i, m in enumerate(tokens)],
        "A proposed number would merge with its neighbor.",
    )
    return result
