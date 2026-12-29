"""Brute-force all action orders and compare winner tuples and corrected fields."""

from __future__ import annotations

import itertools
import json
import math
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from unwind import Stop
from unwind.causal import solve
from unwind.replicas import compile_packet


def projected(model, intervention, targets, answers=None):
    """Explore only the solver's public question tree, then read entire presents."""
    answers = answers or {}
    result = solve(model, intervention, answers)
    q = result["question"]
    if q:
        for option in q["options"]:
            yield from projected(model, intervention, targets, {**answers, q["key"]: option["index"]})
        return
    visible = {e["field"]: e["observed"] for e in model["events"] if e["slot"]}
    for outcome in result["outcomes"]:
        assert len(outcome["choices"]) == 1 and not outcome["choices"][0]["blocked"]
        visible[outcome["slot"].split("\x1f")[1]] = outcome["choices"][0]["value"]
    yield tuple(visible[k] for k in targets)


def check(seed):
    rng = random.Random(seed + 178)
    n = rng.randint(2, 7)
    actions = [
        {
            "id": "input",
            "actor": "author",
            "writes": [{"id": "root", "path": "a.md", "field": "start", "observed": 1}],
        }
    ]
    order = [f"a{k}" for k in range(n)]
    targets = [f"x{i}" for i in range(rng.randint(2, 6))]
    assertions = []
    dependencies = {("a0", "a1")}
    values = {}
    for i, k in enumerate(order):
        parents = [p for p in order[:i] if i > 1 and rng.random() < 0.13]
        dependencies.update((p, k) for p in parents)
        edits = {}
        for _j, f in enumerate(targets):
            if rng.random() < 0.48 or i == n - 1 and not any(t == f for a, t in values):
                coefficient = rng.randint(1, 6)
                actual = rng.choice((1, 1, 1, 2))
                values[k, f] = (actual, actual + coefficient)
                edits[f] = {
                    "id": k + "." + f,
                    "path": "a.md",
                    "field": f,
                    "observed": actual,
                    "expr": {
                        "op": "plus",
                        "args": [
                            actual - coefficient,
                            {
                                "op": "times",
                                "args": [{"ref": "feed" if i == 1 else "root"}, coefficient],
                            },
                        ],
                    },
                }
        # This is the only reason a0 precedes a1, regardless of random writes.
        if i in (0, 1):
            edits["link"] = {
                "id": "feed" if not i else "read",
                "path": "a.md",
                "field": "signal" + k,
                "observed": 1,
                "expr": {"ref": "root" if not i else "feed"},
            }
        actions.append(
            {"id": k, "after": ["input", *parents], "actor": k, "writes": list(edits.values())}
        )
    for f in targets:
        last = next(k for k in order[::-1] if (k, f) in values)
        assertions.append({"path": "a.md", "field": f, "observed": values[last, f][0]})
    rng.shuffle(actions)
    packet = {"schema": "unwind.replicas/1", "actions": actions, "present": assertions}
    distinct = set()
    states = set()
    permutations = 0
    for seq in itertools.permutations(order):
        index = {action: i for i, action in enumerate(seq)}
        if any(index[a] > index[b] for a, b in dependencies):
            continue
        winners = tuple(next(k for k in reversed(seq) if (k, f) in values) for f in targets)
        if all(
            values[k, f][0] == expected["observed"]
            for f, k, expected in zip(targets, winners, assertions, strict=True)
        ):
            permutations += 1
            distinct.add(winners)
            states.add(tuple(values[k, f][1] for k, f in zip(winners, targets, strict=True)))
    compiled = compile_packet(packet)
    fingerprint = {k + "." + f: 100 + order.index(k) for k, f in values}
    actual_winners = {
        tuple(order[v - 100] for v in row) for row in projected(compiled["model"], fingerprint, targets)
    }
    assert actual_winners == distinct, (seed, "joint winners", actual_winners ^ distinct)
    actual_vectors = set(projected(compiled["model"], {"root": 2}, targets))
    assert actual_vectors == states, (seed, "joint corrected outcomes", actual_vectors ^ states)
    result = solve(compiled["model"], {"root": 2})
    # Add the reverse edge. The read is now the only cause of a cycle.
    first = next(a for a in actions if a["id"] == "a0")
    first["after"].append("a1")
    try:
        compile_packet(packet)
    except Stop as exc:
        assert "Conflicting action order" in str(exc), (seed, exc)
    else:
        raise AssertionError((seed, "read-induced cycle accepted"))
    assert int(result["worlds"]) == len(distinct), (
        seed,
        "assignments",
        len(distinct),
        result["worlds"],
    )
    for i, field in enumerate(targets):
        outcome = next(x for x in result["outcomes"] if x["slot"] == "a.md\x1f" + field)
        assert {c["value"] for c in outcome["choices"]} == {r[i] for r in states}, (seed, field)
    if result["question"] and result["question"]["classes"] is not None:
        assert int(result["question"]["classes"]) == len(states), (seed, "classes")
    assert bool(result["question"]) == (len(states) > 1)
    return (
        math.factorial(n),
        permutations,
        len(distinct),
        len(states),
        compiled["summary"]["cyclic_prefixes"],
    )


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 500
    results = [check(seed) for seed in range(n)]
    data = {
        "seeds": [0, n - 1],
        "packets": n,
        "permutations_examined": sum(x[0] for x in results),
        "nonroot_read_edges": n,
        "injected_read_cycles_rejected": n,
        "joint_winner_sets_compared": n,
        "joint_corrected_sets_compared": n,
        "consistent_orders": sum(x[1] for x in results),
        "distinct_winner_tuples": sum(x[2] for x in results),
        "distinct_corrected_presents": sum(x[3] for x in results),
        "packets_with_rejected_cycles": sum(x[4] > 0 for x in results),
        "mismatches": 0,
    }
    print(json.dumps(data, indent=2))
    (ROOT / "evidence/order-oracle.json").write_text(json.dumps(data, indent=2) + "\n")
