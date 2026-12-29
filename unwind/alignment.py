"""Recover a scrambled column without a snapshot, and find a safe partial write.

Each row must own exactly one value in a separate index. A blank piece of
matching evidence says nothing. The suspected column is never used as proof.
"""

from __future__ import annotations

import collections
import csv
import io
import math
from functools import cache
from pathlib import Path

from . import Stop, require
from .documents import csv_layout, suffix
from .journal import digest, slot


def raw_table(doc):
    check = csv.reader(io.StringIO(doc.raw.decode("utf-8-sig"), newline=""), strict=True)
    header, *rows = [r for r in check if r]
    require(len(set(header)) == len(header) and all(header), "Use distinct named columns.")
    require(
        1 <= len(rows) <= 512 and all(len(r) == len(header) for r in rows),
        "Column repair expects 1 to 512 rows of equal width.",
    )
    return header, rows


def table(doc, key=None):
    header, rows = raw_table(doc)
    key = header[0] if key is None else key
    require(key in header, "Choose a valid column as the key.")
    pos = header.index(key)
    data = {row[pos]: dict(zip(header, row, strict=True)) for row in rows}
    require(
        len(data) == len(rows) and all(data), f"Each {key} must be unique and nonempty in {doc.name}."
    )
    return header, data


def inventory(docs):
    out = []
    for name, doc in docs.items():
        if suffix(name) != ".csv":
            continue
        try:
            header, rows = raw_table(doc)
        except Stop:
            continue
        stable, labels = csv_layout(header, rows)
        keys = [
            k
            for j, k in enumerate(header)
            if all(row[j] for row in rows) and len({row[j] for row in rows}) == len(rows)
        ]
        writable = [
            k
            for i, k in enumerate(header)
            if i != stable and all(label + " / " + k in doc.fields for label in labels)
        ]
        out.append(
            {
                "name": name,
                "header": header,
                "keys": keys,
                "writable": writable,
                "sample": [v[:64] for v in rows[0]],
                "records": len(rows),
            }
        )
    return out


def discover(docs, query=""):
    tables = {}
    for path, doc in docs.items():
        if suffix(path) == ".csv":
            try:
                tables[path] = table(doc)
            except Stop:
                continue
    candidates = []
    for name, (header, rows) in tables.items():
        for source, (index, keys) in tables.items():
            if name == source or len(rows) != len(keys):
                continue
            column = index[0]
            if column not in header[1:]:
                continue
            columns = [k for k in header if k != column and k in index[1:]]
            if not columns:
                continue
            score = sum(s.casefold() in query.casefold() for s in (column, Path(name).stem))
            candidates.append(
                (
                    score,
                    {
                        "kind": "align",
                        "target": name,
                        "column": column,
                        "index": source,
                        "anchors": columns[:16],
                        "follow": True,
                    },
                )
            )
    return [c for score, c in sorted(candidates, key=lambda pair: -pair[0])]


def match(graph):
    """Bipartite augmenting paths, returning a Hall witness on infeasibility."""
    rows = {}
    owners = {}
    for start in range(len(graph)):
        queue = collections.deque([start])
        people = {start}
        from_row = {}
        free = None
        while queue and free is None:
            i = queue.popleft()
            for v in graph[i]:
                if v in from_row:
                    continue
                from_row[v] = i
                if v not in owners:
                    free = v
                    break
                if owners[v] not in people:
                    people.add(owners[v])
                    queue.append(owners[v])
        if free is None:
            return None, {"rows": sorted(people), "values": sorted(from_row)}
        while free is not None:
            i = from_row[free]
            owners[free] = i
            free, rows[i] = rows.get(i), free
    return tuple(rows[i] for i in range(len(graph))), None


def exact_support(graph, matching):
    """Contract matched edges. Another edge is allowed iff it is on a cycle."""
    inverse = {v: i for i, v in enumerate(matching)}
    outgoing = [[inverse[v] for v in domain] for domain in graph]
    reverse = [[] for _ in graph]
    for i, targets in enumerate(outgoing):
        for j in targets:
            reverse[j].append(i)
    seen = set()
    order = []
    for i in range(len(graph)):
        if i in seen:
            continue
        todo = [(i, False)]
        while todo:
            v, done = todo.pop()
            if done:
                order.append(v)
            elif v not in seen:
                seen.add(v)
                todo.append((v, True))
                todo.extend((u, False) for u in outgoing[v] if u not in seen)
    groups = []
    ids = {}
    for i in reversed(order):
        if i in ids:
            continue
        todo = [i]
        component = []
        while todo:
            v = todo.pop()
            if v in ids:
                continue
            ids[v] = len(groups)
            component.append(v)
            todo.extend(reverse[v])
        groups.append(sorted(component))
    possible = [tuple(v for v in domain if ids[i] == ids[inverse[v]]) for i, domain in enumerate(graph)]
    return possible, sorted(groups)


def releasable(support, current):
    """Greatest subset of unanimous corrections that introduces no collision."""
    holders = {v: i for i, v in enumerate(current) if v is not None}
    fixes = {
        i: domain[0] for i, domain in enumerate(support) if len(domain) == 1 and current[i] != domain[0]
    }
    active = set(fixes)
    held = {}
    while True:
        bad = {
            i: holders[fixes[i]]
            for i in sorted(active)
            if fixes[i] in holders and holders[fixes[i]] not in active
        }
        if not bad:
            return sorted(active), held
        held.update(bad)
        active.difference_update(bad)


def schedules(rows, support, limit=400):
    """Bounded enumeration for the *question policy*, independent from certainty."""
    if len(rows) > 18:
        return None
    out = []
    seen = 0
    assigned = {}

    def visit(remaining, used):
        nonlocal seen
        seen += 1
        if seen > 16000 or len(out) > limit:
            return
        if not remaining:
            out.append(tuple(assigned[i] for i in rows))
            return
        pick = min(remaining, key=lambda i: (len(set(support[i]) - used), i))
        for v in support[pick]:
            if v not in used:
                assigned[pick] = v
                visit(remaining - {pick}, used | {v})
                if seen > 16000 or len(out) > limit:
                    return

    visit(set(rows), set())
    return out if seen <= 16000 and len(out) <= limit else None


class PolicyLimit(Exception):
    pass


def decision(component, support):
    """The user can identify one row per question. Minimize worst-case visits."""
    n = len(component)
    if all(len(support[i]) == n for i in component):
        return n - 1, component[0], math.factorial(n), "all permutations"
    hypotheses = schedules(component, support)
    if hypotheses:
        splits = []
        for col, i in enumerate(component):
            masks = collections.defaultdict(int)
            for j, row in enumerate(hypotheses):
                masks[row[col]] |= 1 << j
            splits.append((i, tuple(masks.values())))
        visits = 0

        @cache
        def visit(group):
            nonlocal visits
            if group.bit_count() <= 1:
                return 0, -1
            visits += 1
            if visits > 18000:
                raise PolicyLimit()
            best = (n + 1, -1)
            for row, masks in splits:
                branches = [group & m for m in masks if group & m]
                if len(branches) < 2:
                    continue
                worst = 1
                for branch in sorted(branches, key=int.bit_count, reverse=True):
                    worst = max(worst, 1 + visit(branch)[0])
                    if worst >= best[0]:
                        break
                best = min(best, (worst, row))
                if best[0] == 1:
                    break
            return best

        try:
            depth, pick = visit((1 << len(hypotheses)) - 1)
            return depth, pick, len(hypotheses), "minimax"
        except PolicyLimit:
            pass
        finally:
            visit.cache_clear()
    count = None
    if hypotheses:
        count = len(hypotheses)
    elif n <= 16:
        # Count by a subset DP even when enumerating all complete assignments
        # would exceed the decision policy budget.
        counts = {0: 1}
        positions = {v: i for i, v in enumerate(sorted(set().union(*(support[i] for i in component))))}
        for row in sorted(component, key=lambda r: len(support[r])):
            nxt = collections.defaultdict(int)
            for mask, multiplicity in counts.items():
                for v in support[row]:
                    bit = 1 << positions[v]
                    if not mask & bit:
                        nxt[mask | bit] += multiplicity
            counts = nxt
        count = counts[(1 << n) - 1]
    return None, max(component, key=lambda i: len(support[i])), count, "coverage"


def settled(support, current):
    """Rows that will have their one evidence-supported value after safe writes."""
    allowed, _ = releasable(support, current)
    return len(allowed) + sum(len(d) == 1 and d[0] == v for d, v in zip(support, current, strict=True))


def one_answer(support, current, omit=()):
    """Maximize the worst number settled with one answer, including held rows.

    Values can be held across different matching components. Recompute the
    release set globally after each answer. Never count a forced but unsafe row.
    """
    candidates = [i for i, d in enumerate(support) if len(d) > 1 and i not in omit]
    edges = sum(len(support[i]) for i in candidates)
    if (
        not candidates
        or edges > 512
        or len(support) * edges > 48_000
        or sum(map(len, support)) * edges > 210_000
    ):
        return None
    base = settled(support, current)
    scores = []
    for i in candidates:
        branches = []
        for v in support[i]:
            graph = list(support)
            graph[i] = (v,)
            assignment, _ = match(graph)
            require(assignment is not None, "Inconsistent supported answer.")
            conditioned, _ = exact_support(graph, assignment)
            amount = settled(conditioned, current)
            require(amount >= base, "An answer would invalidate an earlier certain result.")
            branches.append({"index": v, "settled": amount})
        gains = [b["settled"] - base for b in branches]
        scores.append({"row": i, "minimum": min(gains), "maximum": max(gains), "branches": branches})
    best = max(scores, key=lambda e: (e["minimum"], e["maximum"], -len(e["branches"]), -e["row"]))
    return {
        **best,
        "before": base,
        "compared": len(scores),
        "responses": edges,
        "scores": [{k: v for k, v in score.items() if k != "branches"} for score in scores],
    }


def bounded_token(value, needle):
    if not needle or needle not in value or value.count(needle) != 1:
        return False
    pos = value.index(needle)
    right = pos + len(needle)
    return not (
        (pos and (value[pos - 1].isalnum() or value[pos - 1] in "_@+.-"))
        or (right < len(value) and (value[right].isalnum() or value[right] in "_@+-"))
        or (value[right : right + 1] == "." and right + 1 < len(value) and value[right + 1].isalnum())
    )


def linked(docs, target, index, rows):
    """A mention with conflicting owner evidence never qualifies as a named copy."""
    chosen, loose = [], []
    old_values = {r["old"]: r for r in rows if r["old"]}
    if not old_values:
        return chosen, loose
    for name, doc in docs.items():
        if name in (target, index):
            continue
        ext = suffix(name)
        siblings = collections.defaultdict(set)
        if ext == ".json":
            for key, content in doc.fields.items():
                group = key.rsplit("/", 1)[0]
                if group and isinstance(content, str):
                    siblings[group].add(content)
        for field, body in doc.fields.items():
            if type(body) is not str or not body:
                continue
            if body in old_values:
                matched = [old_values[body]]
            else:
                matched = [
                    row for old, row in old_values.items() if len(old) >= 3 and bounded_token(body, old)
                ]
            if not matched:
                continue
            group = field.rsplit("/", 1)[0]
            context = {field, body}
            if ext == ".json":
                context.update(
                    part.replace("~1", "/").replace("~0", "~") for part in field.split("/") if part
                )
                context.update(siblings[group])
            elif ext == ".csv":
                context.add(field.split(" / ", 1)[0])
            elif ext == ".ics":
                context.add(doc.fields.get(group + "/SUMMARY", ""))
            names = {
                r["name"]
                for r in rows
                if any(x == r["name"] or bounded_token(x, r["name"]) for x in context if x)
            }
            if len(matched) == 1 and names == {matched[0]["name"]}:
                row = matched[0]
                if row["status"] == "change":
                    old = row["old"]
                    at = body.index(old)
                    chosen.append(
                        {
                            "path": name,
                            "field": field,
                            "row": row["id"],
                            "before": body,
                            "id": digest(slot(name, field).encode()),
                            "after": body[:at] + row["value"] + body[at + len(old) :],
                            "prefix": body[:at],
                            "suffix": body[at + len(old) :],
                        }
                    )
                    continue
                if row["status"] == "same":
                    continue
            loose.append(
                {
                    "path": name,
                    "field": field,
                    "reason": "conflicting owners"
                    if len(names) > 1
                    else "waiting for a match"
                    if names
                    else "no paired name",
                }
            )
    return chosen, loose


def compute(docs, spec, answers):
    target, index, column = spec["target"], spec["index"], spec["column"]
    require(
        target != index and all(k in docs and suffix(k) == ".csv" for k in (target, index)),
        "Choose a roster and a different CSV of supporting records.",
    )
    head, left = table(docs[target], spec.get("ownerKey"))
    refhead, right = table(docs[index], spec.get("indexKey"))
    owner_key = spec.get("ownerKey", head[0])
    index_key = spec.get("indexKey", refhead[0])
    _, records = raw_table(docs[target])
    _, labels = csv_layout(head, records)
    anchors = spec["anchors"]
    require(
        column in head and column != owner_key,
        "Choose a damaged column separate from the stable identifier.",
    )
    require(
        column == index_key or "indexKey" in spec, "Confirm which column supplies the missing values."
    )
    require(
        isinstance(anchors, list)
        and 1 <= len(anchors) <= 16
        and len(set(anchors)) == len(anchors)
        and set(anchors) <= set(head) - {column},
        "Choose trusted clues other than the damaged column.",
    )
    amap = spec.get("anchorMap", {k: k for k in anchors})
    require(
        isinstance(amap, dict)
        and set(amap) == set(anchors)
        and len(set(amap.values())) == len(anchors)
        and set(amap.values()) <= set(refhead) - {index_key},
        "Choose a different supporting column for each clue.",
    )
    people = list(left)
    values = sorted(right)
    require(len(people) == len(values), "The two files cover different numbers of records.")
    numbers = {v: i for i, v in enumerate(values)}
    current = [left[k][column] for k in people]
    require(
        all(v in numbers or not v for v in current)
        and len(set(current) - {""}) == sum(bool(v) for v in current),
        "Each existing value must occur once in the index and at most once in the roster. Blank cells are allowed.",
    )
    require(
        all((k + " / " + column) in docs[target].fields for k in labels),
        "A formula or unavailable field prevents column repair.",
    )
    require(
        all(len(v) <= 256 and not v.lstrip().startswith(("=", "+", "-", "@")) for v in values),
        "Unsafe or oversized candidate value in the index.",
    )
    initial = [numbers.get(v) for v in current]
    choices = {f"bind.{i}": i for i in range(len(people))}
    require(answers.keys() <= choices.keys(), "A prior identity question is no longer present.")
    graph = []
    work = 0
    for i, k in enumerate(people):
        domain = []
        for v in values:
            ok = True
            for c in anchors:
                a, b = left[k][c], right[v][amap[c]]
                if a and b and a != b:
                    ok = False
                    break
            if ok:
                domain.append(numbers[v])
        answer = answers.get(f"bind.{i}")
        if f"bind.{i}" in answers:
            require(
                type(answer) is int and answer in domain,
                "A selected identity contradicts the evidence.",
            )
            domain = [answer]
        graph.append(domain)
        work += len(domain)
    assignment, conflict = match(graph)
    report = {
        "target": target,
        "index": index,
        "column": column,
        "anchors": anchors,
        "ownerKey": owner_key,
        "indexKey": index_key,
        "anchorMap": amap,
        "values": values,
        "original": current,
        "owners": people,
        "candidateEdges": work,
        "answers": answers,
        "partial": bool(spec.get("partial")),
        "follow": bool(spec.get("follow")),
    }
    if conflict is not None:
        report["conflict"] = {
            "rows": [people[i] for i in conflict["rows"]],
            "values": [values[i] for i in conflict["values"]],
        }
        return report, [], None
    domains, groups = exact_support(graph, assignment)
    release, held = releasable(domains, initial)
    rows = []
    for i, who in enumerate(people):
        v = domains[i][0] if len(domains[i]) == 1 else None
        status = (
            "open" if v is None else "same" if v == initial[i] else "change" if i in release else "held"
        )
        rows.append(
            {
                "id": i,
                "name": who,
                "old": current[i],
                "value": None if v is None else values[v],
                "status": status,
                "possibilities": len(domains[i]),
                "local": len(graph[i]),
                "waitFor": people[held[i]] if i in held else None,
                "clues": {c: left[who][c] for c in anchors},
            }
        )
    components = [g for g in groups if len(g) > 1]
    decisions = [decision(g, domains) for g in components]
    total = math.prod(d[2] for d in decisions) if all(d[2] is not None for d in decisions) else None
    depth = sum(d[0] for d in decisions) if all(d[0] is not None for d in decisions) else None
    skipped = spec.get("skip", [])
    require(
        isinstance(skipped, list) and all(type(k) is int and 0 <= k < len(people) for k in skipped),
        "Unrecognized deferred identity.",
    )
    strategy = spec.get("strategy", "fewest")
    require(strategy in ("one", "fewest"), "Choose a supported question policy.")
    available = [i for c in components for i in c if i not in skipped]
    yield_policy = one_answer(domains, initial, skipped) if available else None
    report.update(oneAnswer=yield_policy, strategy=strategy, skip=skipped)
    question = None
    if available and not spec.get("partial"):
        group = max(range(len(components)), key=lambda x: len(components[x]))
        pick = decisions[group][1]
        method = "minimax" if depth is not None else "coverage"
        if (strategy == "one" or skipped) and yield_policy:
            pick = yield_policy["row"]
            method = "one-answer"
        elif pick in skipped:
            pick = max(available, key=lambda i: len(domains[i]))
            method = "coverage"
        group = next(g for g, rows_in in enumerate(components) if pick in rows_in)
        question = {
            "key": f"bind.{pick}",
            "question": f"Which {column.lower()} belongs to {people[pick]}?",
            "options": [{"index": v, "label": values[v]} for v in domains[pick]],
            "worst": depth if method == "minimax" and not skipped else None,
            "method": method,
            "classes": str(total) if total is not None else None,
            "component": [people[i] for i in components[group]],
        }
    if decisions and not available and not spec.get("partial"):
        report["allDeferred"] = True
    links, loose = linked(docs, target, index, rows)
    exclude = spec.get("exclude", [])
    require(
        isinstance(exclude, list) and all(isinstance(k, str) for k in exclude),
        "Invalid optional references.",
    )
    for link in links:
        link["include"] = bool(spec.get("follow")) and link["id"] not in exclude
    report["deferred"] = [{"path": c["path"], "field": c["field"]} for c in links if not c["include"]]
    report.update(
        rows=rows,
        initial=initial,
        assignment=list(assignment),
        groups=groups,
        supportEdges=sum(map(len, domains)),
        known=sum(len(d) == 1 for d in domains),
        held=len(held),
        released=len(release),
        unresolved=sum(map(len, components)),
        arrangements=str(total) if total is not None else None,
        depth=depth,
        links=links,
        unpaired=loose,
    )
    updates = [
        {"path": target, "field": labels[i] + " / " + column, "value": values[domains[i][0]], "row": i}
        for i in release
    ]
    if spec.get("follow"):
        updates.extend(
            {"path": c["path"], "field": c["field"], "value": c["after"], "row": c["row"]}
            for c in links
            if c["include"]
        )
    return report, updates, question


def build(journal, request, answers, docs, ordinary):
    """Use matching for identity and the regular solver for declared descendants."""
    bind = {k: v for k, v in answers.items() if k.startswith("bind.")}
    other = {k: v for k, v in answers.items() if k not in bind}
    info, updates, question = compute(docs, request, bind)
    label = "Reattach " + request["column"] + " in " + request["target"]
    if not updates:
        return {
            "schema": "unwind.plan/1",
            "folder": journal.scope,
            "head": journal.head,
            "files": journal.current,
            "request": request,
            "answers": answers,
            "label": label,
            "roots": [],
            "ready": False,
            "writes": {},
            "changes": [],
            "kept": [],
            "steps": [],
            "blocked": [],
            "errors": [],
            "alternatives": [],
            "external": [],
            "question": question,
            "worlds": info.get("arrangements"),
            "forced": {},
            "skipped": journal.folder.skipped,
            "alignment": info,
            "conflicts": [],
        }, {}
    items = [{"event": journal.read(r["path"], r["field"]), "value": r["value"]} for r in updates]
    req = {"kind": "fix", "items": items, "infer": False}
    if request.get("resolve"):
        req["resolve"] = request["resolve"]
    p, replacements = ordinary(journal, req, other)
    # A named mention may also be a recorded reader of the damaged field.
    # Declining a suggestion must still protect it in that case.
    deferred = {(x["path"], x["field"]) for x in info["deferred"]}
    affected = {
        (x["path"], x["field"]) for group in ("changes", "alternatives", "blocked") for x in p[group]
    }
    guard = sorted(deferred & affected)
    if guard:
        req["protect"] = [journal.read(name, key) for name, key in guard]
        p, replacements = ordinary(journal, req, other)
    p.update(request=request, answers=answers, alignment=info, label=label)
    if any((c["path"], c["field"]) in deferred for c in p["changes"]):
        p["errors"].append("A calculation would update a declined copy. Review the dependency.")
        p["ready"] = False
    left_out = {(x["path"], x["field"]) for x in info["unpaired"]}
    if any((c["path"], c["field"]) in left_out for c in p["changes"]):
        p["errors"].append(
            "A recorded action would change an unmatched mention. Check its owner first."
        )
        p["ready"] = False
    if "proof" in p:
        p["proof"]["modelAnswers"] = other
    if question or info.get("allDeferred"):
        p.update(question=question, ready=False)
    if request["index"] in p["writes"]:
        p["errors"].append(
            "The calculation would modify the supporting record. Separate those edits first."
        )
        p["ready"] = False
    for c in p["changes"] + p["steps"]:
        if c["path"] == request["target"]:
            c["reason"] = (
                "Only one compatible owner" if c["id"] in {v["event"] for v in items} else c["reason"]
            )
        elif any(c["path"] == x["path"] and c["field"] == x["field"] for x in info["links"]):
            c["reason"] = "Name and misplaced value match"
    # An unconfirmed dependency cannot silently propagate through a partial fix.
    changed_rows = {r["field"] for r in updates if r["path"] == request["target"]}
    for c in p["changes"]:
        if (
            c["path"] == request["target"]
            and c["field"].endswith(" / " + request["column"])
            and c["field"] not in changed_rows
        ):
            p["errors"].append(
                "A calculation would change a held row. Review the remaining identities."
            )
            p["ready"] = False
    return p, replacements
