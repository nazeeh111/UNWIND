"""Generate finite causal programs and independently search the resulting games.

The reference uses ordinary Python tables and set partitions. It shares no
graph evaluation, bit masks, candidate generators or optimizer with UNWIND.
"""

from __future__ import annotations

import json
import random
import sys
from functools import cache
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from unwind.recourse import project


def oracle(worlds, outcomes, questions):
    @cache
    def best(rows, cap):
        prices = []
        for action, values in enumerate(outcomes):
            answers = {values[w] for w in rows}
            if None not in answers and len(answers) == 1:
                prices.append(action)
        if cap:
            for i in questions:
                choices = {w[i] for w in rows}
                if len(choices) < 2:
                    continue
                worst = max(best(tuple(w for w in rows if w[i] == value), cap - 1) for value in choices)
                prices.append(worst)
        return min(prices, default=float("inf"))

    result = []
    for k in range(len(questions) + 1):
        cost = best(worlds, k)
        if cost < float("inf") and (not result or cost < result[-1][1]):
            result.append((k, cost))
    best.cache_clear()
    return result


def branch(key, a, b):
    return {"op": "if", "args": [{"ref": key}, a, b]}


def leaf(tables, keys, i=0, prefix=()):
    if i == len(keys):
        return tables[prefix]
    return {
        "op": "if",
        "args": [
            {"var": keys[i]},
            leaf(tables, keys, i + 1, prefix + (1,)),
            leaf(tables, keys, i + 1, prefix + (0,)),
        ],
    }


def run(seed):
    rng = random.Random(8813 + seed)
    n = rng.randint(1, 4)
    options = rng.randint(2, 5)
    keys = [f"u{i}" for i in range(n)]
    questions = [i for i in range(n) if rng.random() > 0.15]
    full = list(product((0, 1), repeat=n))
    survivors = tuple(w for w in full if rng.random() > 0.22) or (full[0],)
    facts = {w: w in survivors for w in full}
    table = []
    for choice in range(options):
        if choice == options - 1 and seed % 2 == 0:
            # A more expensive common resolution.
            table.append({w: 1 for w in full})
        else:
            raw = {w: rng.randrange(4) for w in full}
            table.append(raw)
    limit = rng.choice([1, 2, 3])
    dual = seed % 4 != 0
    # In some games a second visible effect separates apparently identical orders.
    parity = {w: bool(sum(w) % 2) for w in full} if dual else {w: False for w in full}
    independent = [
        {w: (values[w], False if i else parity[w]) if values[w] <= limit else None for w in survivors}
        for i, values in enumerate(table)
    ]
    answer = oracle(survivors, independent, questions)

    def test(i):
        return {"op": "eq", "args": [{"ref": "control"}, i]}

    leaves = [leaf(values, keys) for values in table]
    expr = leaves[-1]
    for i in reversed(range(options - 1)):
        expr = {"op": "if", "args": [test(i), leaves[i], expr]}
    history = {
        "schema": "unwind.trace/1",
        "events": [
            {"id": "cause", "slot": "root", "observed": False},
            {"id": "control", "slot": "permits", "observed": 0},
            {"id": "evidence", "slot": None, "expr": leaf(facts, keys), "observed": True},
            {"id": "order", "slot": "receipt", "expr": branch("cause", expr, 9), "observed": 9},
            {
                "id": "note",
                "slot": "note",
                "expr": branch(
                    "cause", {"op": "if", "args": [test(0), leaf(parity, keys), False]}, True
                ),
                "observed": True,
            },
        ],
        "variables": {
            k: {
                "question": "Which condition?",
                "options": [{"label": "No", "value": False}, {"label": "Yes", "value": True}],
            }
            for k in keys
        },
    }
    spec = {
        "schema": "unwind.flex/1",
        "levers": [
            {"event": "control", "options": [{"value": v, "cost": v} for v in range(1, options)]}
        ],
        "limits": [{"event": "order", "atMost": limit}],
        "unavailable": [k for i, k in enumerate(keys) if i not in questions],
        "questions": n,
    }
    report = project(history, {"cause": True}, spec)
    front = report["frontier"]
    assert int(report["population"]) == len(survivors), (seed, "lost observations")
    actual = [(p["questions"], p["maxCost"]) for p in front]
    assert actual == answer, (seed, actual, answer)
    visits = 0
    for point in front:
        used = set()
        for w in survivors:
            node = point["tree"]
            asked = []
            while "key" in node:
                q = keys.index(node["key"])
                assert q in questions and q not in asked
                asked.append(q)
                node = next(r["next"] for r in node["branches"] if r["index"] == w[q])
            action = node["action"]
            effect = independent[action][w]
            assert effect is not None
            changes = node["changes"]
            assert changes["cause"] is True and changes.get("control", 0) == action
            assert changes["order"] == effect[0] and changes.get("note", True) == effect[1]
            assert len(asked) <= point["questions"] and action <= point["maxCost"]
            visits += 1
            used.add(action)
        assert max(used) == point["maxCost"]
    return {
        "worlds": len(survivors),
        "action_world_pairs": len(survivors) * options,
        "pareto_points": len(front),
        "policy_paths": visits,
        "no_guarantee": int(not front),
        "unavailable_answers": int(n != len(questions)),
        "costly_zero_question_plan": int(
            bool(front and not front[0]["questions"] and front[0]["maxCost"])
        ),
        "multiple_nondominated_options": int(len(front) > 1),
        "positive_cost_question_plans": int(any("key" in p["tree"] and p["maxCost"] for p in front)),
    }


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 1200
    summary = {"generator_seed": 8813, "cases": n}
    for i in range(n):
        for name, count in run(i).items():
            summary[name] = summary.get(name, 0) + count
    summary["mismatches"] = 0
    print(json.dumps(summary, indent=2))
    (ROOT / "evidence/flex-oracle.json").write_text(json.dumps(summary, indent=2) + "\n")
