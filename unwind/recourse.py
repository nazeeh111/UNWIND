"""A small, exact planner for repairs when some answers may be unavailable.

Each possible history can admit several approved adjustments. Two histories can
share a leaf only if one adjustment produces the *same concrete edits* in both
and meets every limit in both. No history is discarded for failing a goal.
"""

from __future__ import annotations

import itertools
import math
import re
from collections import defaultdict
from functools import cache

from . import require
from .causal import components, edges, evaluate_trace, same, scalar

MAX_COST = 10**9
MAX_ACTIONS = 48
MAX_ROWS = 512
MAX_VISITS = 32000


def numeric(value):
    if type(value) is int:
        return value
    if type(value) is str and re.fullmatch(r"-?(?:0|[1-9]\d{0,11})", value):
        return int(value)
    return None


def accepts(rule, value):
    if "equals" in rule:
        return same(value, rule["equals"])
    x = numeric(value)
    if x is None:
        return False
    if "atMost" in rule:
        return x <= rule["atMost"]
    return x >= rule["atLeast"]


def check_limits(limits, live):
    require(type(limits) is list and len(limits) <= 16, "Use a small list of explicit limits.")
    for rule in limits:
        require(
            isinstance(rule, dict)
            and rule.get("event") in live
            and len(rule) == 2
            and len(rule.keys() & {"equals", "atMost", "atLeast"}) == 1,
            "Each limit needs one current field and one comparison.",
        )
        name = next(k for k in rule if k != "event")
        require(
            scalar(rule[name]) and (name == "equals" or type(rule[name]) is int),
            "Enter a whole number for a spending or quantity limit.",
        )


def adjustments(levers, live, interventions):
    """Expand only expressly offered changes. Every control also offers no edit."""
    require(type(levers) is list and len(levers) <= 8, "Choose up to eight flexible inputs.")
    ranges = []
    seen = set(interventions)
    for control in levers:
        key = control["event"]
        require(
            key in live
            and key not in seen
            and "expr" not in live[key]
            and live[key]["observed"] is not None,
            "Choose an independent, current input once.",
        )
        old = live[key]["observed"]
        seen.add(key)
        values = [(key, old, 0)]
        for entry in control["options"]:
            amount, price = entry["value"], entry["cost"]
            require(
                type(amount) is type(old)
                and scalar(amount)
                and type(price) is int
                and 0 < price <= MAX_COST,
                "Each adjustment needs a matching value type and positive integer cost.",
            )
            require(not any(same(amount, v) for _, v, _ in values), "Repeated adjustment.")
            values.append((key, amount, price))
        ranges.append(values)
        require(math.prod(map(len, ranges)) <= MAX_ACTIONS, "Too many combinations of adjustments.")
    actions = []
    for setting in itertools.product(*ranges):
        changes = {k: v for k, v, price in setting if price}
        actions.append({"adjust": changes, "cost": sum(price for k, v, price in setting)})
    return sorted(actions, key=lambda a: (a["cost"], len(a["adjust"])))


def policy(rows, regions, keys, turns):
    """Minimize worst intervention cost for every allowed number of questions.

    rows are tuples of answer indices. A region is a bit set of rows admitting
    one exact approved intervention and one exact resulting write set.
    """
    require(
        0 < len(rows) <= MAX_ROWS and 0 <= turns <= 12, "Question strategy exceeds its search budget."
    )
    groups = []
    for i in range(len(keys)):
        masks = defaultdict(int)
        for idx, row in enumerate(rows):
            masks[row[i]] |= 1 << idx
        if len(masks) > 1:
            groups.append((i, tuple(sorted(masks.items()))))
    costs = sorted(range(len(regions)), key=lambda i: (regions[i]["cost"], i))
    visits = 0
    checks = 0

    @cache
    def visit(mask, remaining):
        nonlocal visits, checks
        visits += 1
        require(visits <= MAX_VISITS, "Too many question paths. Reduce controls or questions.")
        best = None
        for rid in costs:
            checks += 1
            require(checks <= 4_000_000, "Too many alternatives to compare.")
            r = regions[rid]
            if not mask & ~r["mask"]:
                best = (r["cost"], 0, {"region": rid})
                break
        if not remaining or (best and best[0] == 0):
            return best
        for i, branches in groups:
            parts = [(v, mask & block) for v, block in branches if mask & block]
            if len(parts) < 2:
                continue
            worst = depth = 0
            children = []
            for option, subset in parts:
                result = visit(subset, remaining - 1)
                if result is None:
                    break
                price, size, choice = result
                worst, depth = max(worst, price), max(depth, size + 1)
                if best and (worst, depth) >= best[:2]:
                    break
                children.append({"index": option, "next": choice})
            else:
                best = (worst, depth, {"key": keys[i], "branches": children})
                if (worst, depth) == (0, 1):
                    break
        return best

    try:
        front = []
        all_worlds = (1 << len(rows)) - 1
        for k in range(min(turns, len(groups)) + 1):
            found = visit(all_worlds, k)
            if found and (not front or front[-1]["maxCost"] > found[0]):
                price, depth, tree = found
                front.append({"maxCost": price, "questions": depth, "tree": tree})
                if price == 0:
                    break
        return front, visits
    finally:
        visit.cache_clear()


def support_for(d, checks, outputs, known):
    """Retain proxy questions connected by observations, even for other actions."""
    memo = {}

    def restrict(node):
        if node not in memo:
            q = node
            for i in d.support([node]) & known.keys():
                q = d.restrict(q, i, known[i])
            memo[node] = q
        return memo[node]

    predicates = [restrict(a) for a in checks.values()]
    reduced = {k: restrict(a) for k, a in outputs.items()}
    scope = set()
    for part in components(d, predicates, reduced.values()):
        if part["outputs"]:
            scope.update(part["scope"])
    return reduced, predicates, scope


def project(model, interventions, spec, answers=None):
    """Return a question versus flexibility frontier, or fail closed at a cap."""
    require(spec.get("schema") == "unwind.flex/1", "Use an unwind.flex/1 agreement.")
    events = {e["id"]: e for e in model["events"]}
    heads = {e["slot"]: e for e in model["events"] if e.get("slot") is not None}
    live = {e["id"]: e for e in heads.values()}
    limits = spec.get("limits", [])
    check_limits(limits, live)
    turns = spec.get("questions", 4)
    require(type(turns) is int and 0 <= turns <= 12, "Choose zero to twelve questions.")
    actions = adjustments(spec["levers"], live, interventions)
    require(len(actions) * len(events) <= 220_000, "Narrow the number of actions or events.")
    graphs = []
    scope = set()
    population = None
    for action in actions:
        settings = {**interventions, **action["adjust"]}
        d, real, alt, _, checks, changed, _, _, evidence = evaluate_trace(model, settings, answers)
        if population is None:
            population = evidence.count
            known = {}
            for i in range(d.n):
                feasible = [j for j in range(d.sizes[i]) if evidence.feasible(i, j)]
                if len(feasible) == 1:
                    known[i] = feasible[0]
        require(population == evidence.count, "The proposed control changed the factual evidence.")
        outputs = {k: alt[k] for k in live if k in changed}
        reduced, predicates, variables = support_for(d, checks, outputs, known)
        scope |= variables
        graphs.append((d, real, reduced, predicates))
        require(
            sum(len(record[0].level) for record in graphs) <= 350000,
            "The comparisons exceed the diagram budget.",
        )
    variables = sorted(scope)
    first, _, _, predicates = graphs[0]
    keys = [first.keys[i] for i in variables]
    unaskable = spec.get("unavailable", [])
    require(
        type(unaskable) is list and set(unaskable) <= set(first.keys), "Unknown unavailable answer."
    )
    ask = [i for i, k in enumerate(keys) if k not in unaskable]
    ranges = [range(first.sizes[i]) for i in variables]
    require(math.prod(map(len, ranges)) <= 8192, "Too many connected choices to compare exactly.")
    tests = [p for p in set(predicates) if first.support([p]) & scope]
    require(all(first.support([p]) <= scope for p in tests), "Question component is incomplete.")

    def follow(graph, node, assignment):
        while graph.level[node] < graph.n:
            node = graph.children[node][assignment[graph.level[node]]]
        return node

    assignments = []
    for values in itertools.product(*ranges):
        setting = dict(zip(variables, values, strict=True))
        if all(follow(first, p, setting) == first.true for p in tests):
            assignments.append(setting)
            require(len(assignments) <= MAX_ROWS, "Too many feasible decision rows. Narrow the scope.")
    require(
        assignments and len(assignments) * sum(len(q[2]) for q in graphs) <= 360_000,
        "Too many output comparisons for the exact flexibility search.",
    )
    regions = []
    examples = []
    covered = 0
    for idx, (d, real, outputs, _) in enumerate(graphs):
        outcomes = defaultdict(int)
        rejects = 0
        for pos, assignment in enumerate(assignments):
            row = {k: follow(d, node, assignment) for k, node in outputs.items()}
            if any(
                node == d.bad or (d.value[node] is None and node != real[k]) for k, node in row.items()
            ):
                rejects += 1
                continue
            if not all(
                accepts(rule, d.value[row.get(rule["event"], real[rule["event"]])]) for rule in limits
            ):
                rejects += 1
                continue
            signature = tuple((k, n) for k, n in row.items() if n != real[k])
            # A corrected historical input can have no surviving effects in
            # some histories. That is a valid terminal decision, with no write.
            outcomes[signature] |= 1 << pos
        for signature, mask in outcomes.items():
            covered |= mask
            regions.append({"mask": mask, "action": idx, "cost": actions[idx]["cost"]})
            examples.append({k: d.value[n] for k, n in signature})
        actions[idx].update(outcomes=len(outcomes), failed=rejects)
    rows = [tuple(setting[variables[i]] for i in ask) for setting in assignments]
    front, visits = policy(rows, regions, [keys[i] for i in ask], turns)

    def explain(tree):
        if "region" in tree:
            rid = tree["region"]
            return {
                "action": regions[rid]["action"],
                "changes": examples[rid],
                "validRows": regions[rid]["mask"].bit_count(),
            }
        return {
            "key": tree["key"],
            "question": model["variables"][tree["key"]]["question"],
            "branches": [{"index": b["index"], "next": explain(b["next"])} for b in tree["branches"]],
        }

    for item in front:
        item["tree"] = explain(item["tree"])
    # Removed components are independent of every action and every query
    # in this policy. Each row represents exactly the same multiplicity.
    multiplicity, remainder = divmod(population, len(rows))
    require(remainder == 0, "Feasible histories failed to factor.")
    missing = len(rows) - covered.bit_count()
    worlds = missing * multiplicity
    return {
        "schema": "unwind.options/1",
        "population": str(population),
        "decisionRows": len(rows),
        "rowsWithoutRemedy": missing,
        "worldsWithoutRemedy": worlds if worlds < 2**53 else str(worlds),
        "variables": keys,
        "actions": actions,
        "frontier": front,
        "subproblems": visits,
        "regions": len(regions),
    }


def available(data, interventions):
    """Numeric inputs with a recorded, potentially common causal descendant."""
    nodes = {e["id"]: e for e in data["events"]}
    current = {e["slot"]: e["id"] for e in data["events"] if e.get("slot")}
    reached = set(interventions)
    for k, e in nodes.items():
        if edges(e.get("expr")) & reached:
            reached.add(k)
    ancestors = set(reached)
    for k, e in reversed(list(nodes.items())):
        if k in ancestors:
            ancestors.update(edges(e.get("expr")))

    def row(k):
        return {key: nodes[k][key] for key in ("id", "path", "field", "observed")}

    return {
        "inputs": [
            row(k)
            for k in current.values()
            if k in ancestors - reached
            and "expr" not in nodes[k]
            and numeric(nodes[k]["observed"]) is not None
        ],
        "targets": [
            row(k)
            for k in current.values()
            if k in reached and numeric(nodes[k]["observed"]) is not None
        ],
    }
