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


def suggest(journal, description):
    text = normalize(description[:600])
    query, clauses = split(text)
    pair = literal_pair(query)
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
