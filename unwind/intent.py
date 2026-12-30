"""Local suggestions from ordinary descriptions. Language never grants authority."""

from __future__ import annotations

import re
import unicodedata

from .causal import same
from .planner import catalog, terms

UNITS = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()


def normalize(text):
    text = unicodedata.normalize("NFC", text).translate(str.maketrans({"’": "'", "“": '"', "”": '"'}))

    def decimal(match):
        whole = match.group(0).lower().replace("-", " ").split()
        if whole[0] in UNITS:
            return str(UNITS.index(whole[0]))
        return str(20 + 10 * TENS.index(whole[0]) + (UNITS.index(whole[1]) if len(whole) > 1 else 0))

    pat = (
        r"\b(?:(?:"
        + "|".join(TENS)
        + r")(?:[- ](?:"
        + "|".join(UNITS[1:10])
        + r"))?|"
        + "|".join(UNITS)
        + r")\b"
    )
    return '"'.join(
        piece if i % 2 else re.sub(pat, decimal, piece, flags=re.I)
        for i, piece in enumerate(text.split('"'))
    )


def split(text):
    parts = re.split(
        r"\b(?:but\s+)?(?:keep|preserve|leave|don't change|do not change|don't touch)\s+",
        text,
        flags=re.I,
    )
    query = parts[0].rstrip(" ,-")
    clauses = []
    for part in parts[1:]:
        for c in re.split(r"\s+and\s+|[,;]|\s+&\s+", part, flags=re.I):
            c = re.sub(r"\s+(unchanged|alone|as is|intact|untouched)$", "", c.strip(" .!"), flags=re.I)
            if c:
                clauses.append(c)
    return query, clauses


def literal_pair(text):
    item = r'("[^"]{1,150}"|[-\w.+]+@[\w.-]+\.\w+|\d{4}-\d\d-\d\d|\d{1,12})(?!\w)'
    connector = (
        r"(?:instead of|rather than|should (?:have been|be)|was meant to be|"
        r"was supposed to be|back to|but (?:i |we )?meant|when (?:i |we )?meant)"
    )
    for pattern in (
        r"(?<!\w)" + item + r"(?:\s+\w+){0,3}?\s*,?\s*" + connector + r"\s+" + item,
        r"\b(?:replace|correct|switch|change|update|fix)\s+"
        + item
        + r"\s+(?:to|with|back to)\s+"
        + item,
    ):
        match = re.search(pattern, text, re.I)
        if match:
            old, new = [s.strip('"') for s in match.groups()]
            if old != new:
                return old, new
    return None


def resolve_locks(journal, clauses, exclude):
    candidates = [
        e
        for e in journal.heads().values()
        if e["id"] != exclude and not e.get("formula") and e["observed"] is not None
    ]
    pinned = []
    unclear = []
    for phrase in clauses:
        tokens = terms(phrase) - {
            "all",
            "latest",
            "new",
            "original",
            "current",
            "still",
            "existing",
            "those",
            "later",
        }
        numbers = set(re.findall(r"\b\d+\b", phrase))
        scored = []
        for e in candidates:
            words = terms(e["field"])
            filewords = terms(e["path"])
            actual = terms(str(e["observed"]))
            if numbers and not numbers <= actual:
                continue
            if not tokens or not tokens <= words | filewords | actual:
                continue
            score = 6 * len(tokens & words) + 4 * len(tokens & actual) + len(tokens & filewords)
            scored.append((score, e))
        if not scored:
            unclear.append(phrase)
            continue
        best = max(score for score, e in scored)
        winners = [e for score, e in scored if score == best]
        if len(winners) != 1:
            unclear.append(phrase)
            continue
        key = winners[0]["id"]
        if key not in pinned:
            pinned.append(key)
    return pinned, unclear


def quote_request(journal, description):
    from .quotation import describe

    text = normalize(description[:600])
    parts = re.split(r"(?<=[.!?])\s+", text)
    uncertain = [
        line
        for line in parts
        if re.search(
            r"\b(?:might|maybe|possibly|tentative|unconfirmed|haven't confirmed|unsure|not sure)\b",
            line,
            re.I,
        )
    ]
    statements = [split(line) for line in parts if line not in uncertain]
    primary = " ".join(prefix for prefix, _ in statements)
    clauses = [c for _, values in statements for c in values]

    def proposed(old, new):
        offer = describe(journal, old, new, clauses)
        if uncertain:
            offer["request"]["uncertain"] = uncertain
        return offer

    pair = literal_pair(primary)
    # "changed from X to Y ... we need Z" describes the event before the remedy.
    target = re.search(
        r"\b(?:we (?:only )?|i (?:only )?)?(?:need|needed|want|wanted|meant|intended|correct (?:quantity|count) is)\s+(?:only\s+)?(\d{1,10})\b",
        primary,
        re.I,
    )
    if target:
        before = primary[: target.start()]
        event = re.findall(
            r"\b(?:to|typed|entered|put|quoted|used|was|is)\s+(\d{1,10})\b", before, re.I
        )
        if event and event[-1] != target[1]:
            pair = (event[-1], target[1])
    if not pair:
        swap = re.search(
            r"\b(?:from|was|entered|put|used|typed|quoted|quantity|qty)\s+(\d+)(?:\s+\w+){0,2}?\s*(?:→|->|\bto\b|\bnot\b|\bshould(?:'ve| have)? been\b)\s*(\d+)\b",
            primary,
            re.I,
        )
        if swap:
            pair = swap.groups()
    inverse = re.search(
        r"\b(?:need|should (?:be|have been)|meant|want|correct quantity is)\s+(\d+)(?:\s+[a-z]+){0,2}?\s*,?\s+not\s+(\d+)\b",
        primary,
        re.I,
    )
    if inverse:
        pair = (inverse[2], inverse[1])
    ordered = re.search(r"\b(?:ordered|requested|agreed (?:on|to)|needed)\s+(\d+)\b", primary, re.I)
    recorded = re.search(
        r"\b(?:entered|wrote|typed|quoted|recorded|listed|put)\s+(\d+)\b", primary, re.I
    )
    if ordered and recorded and ordered[1] != recorded[1]:
        pair = (recorded[1], ordered[1])
    elif ordered and (other := re.search(r"\bnot\s+(\d+)\b", primary[ordered.end() :], re.I)):
        pair = (other[1], ordered[1])
    if pair and all(s.isdigit() for s in pair):
        return proposed(int(pair[0]), int(pair[1]))
    from . import require

    require(not re.search(r"\d", primary), "State both quantities, for example “42 instead of 24”.")
    return proposed(None, None)


def suggest(journal, description):
    text = normalize(description[:600])
    query, clauses = split(text)
    pair = literal_pair(query)
    if any(s["kind"] == "commit" for s in journal.snapshots) and re.search(
        r"\b(?:order|ordered|quote|quantity|discount|saving|rebate|percentage|fixed|flat|negotiated|price)\b|"
        r"[$€£%]\s*(?:\d+(?:\.\d+)?\s*)?off\b|\bpercent\s+off\b",
        text,
        re.I,
    ):
        from .decisions import follow_up

        later = follow_up(journal, text, pair, clauses)
        if later:
            return later
    if (
        1 <= len(journal.snapshots) <= 40
        and any(s.lower().endswith(".xlsx") for s in journal.current)
        and (
            re.search(
                r"\b(?:quote|quotation|estimate|quantity|quantities|qty|discount|rebate|negotiated percentage|ordered)\b",
                text,
                re.I,
            )
            or pair
            and any(re.search(r"quot|estimate", n, re.I) for n in journal.current)
        )
        and any(n.lower().endswith((".md", ".txt", ".docx", ".csv", ".json")) for n in journal.current)
        and not any(
            s["kind"] == "commit"
            or s.get("variables")
            or any("expr" in e and not e.get("formula") for e in s["events"])
            for s in journal.snapshots
        )
    ):
        # A rejected agreement must not fall through to a less specific edit.
        return quote_request(journal, description)
    history = catalog(journal, query, 50) if query else []
    proposals = []
    if pair:
        wrong, correct = pair
        for record in history:
            if str(record["observed"]) == wrong and str(record["previous"]) == correct:
                proposals.append((record, {"kind": "undo", "event": record["id"]}, record["previous"]))
        if not proposals:
            for e in history + catalog(journal, query, 100, True):
                old = e["observed"]
                if str(old) == wrong:
                    if type(old) is int:
                        if not re.fullmatch(r"-?\d{1,15}", correct):
                            continue
                        value = int(correct)
                    elif type(old) is str:
                        value = correct
                    else:
                        continue
                elif (
                    type(old) is str
                    and old.count(wrong) == 1
                    and re.search(r"(?<!\w)" + re.escape(wrong) + r"(?!\w)", old)
                ):
                    value = old.replace(wrong, correct)
                else:
                    continue
                if not same(old, value) and all(x[0]["id"] != e["id"] for x in proposals):
                    proposals.append((e, {"kind": "fix", "event": e["id"], "value": value}, value))
    elif clauses and history:
        proposals.append(
            (history[0], {"kind": "undo", "event": history[0]["id"]}, history[0]["previous"])
        )
    if not proposals:
        return None
    source, request, new = proposals[0]
    keep, unclear = resolve_locks(journal, clauses, source["id"])
    if keep:
        request["protect"] = keep
    if unclear:
        request["unresolved"] = unclear
    byid = {e["id"]: e for e in journal.heads().values()}
    return {
        "request": request,
        "source": source,
        "after": new,
        "keep": [
            {"path": byid[k]["path"], "field": byid[k]["field"], "value": byid[k]["observed"]}
            for k in keep
        ],
        "unresolved": unclear,
        "alternatives": len(proposals) - 1,
    }
