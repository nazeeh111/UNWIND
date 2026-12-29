"""Independent finite oracle for questions and counterfactual projections."""

from __future__ import annotations

import collections
import itertools
import json
import random
import sys
import time
from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from unwind.causal import op, ref, solve, var
from unwind.planner import binary


def generate(seed):
    rng = random.Random(seed)
    n = rng.randint(2, 6)
    dims = [rng.choice((2, 2, 2, 3)) for _ in range(n)]
    keys = [f"x{i}" for i in range(n)]
    variables = {
        k: {
            "question": f"Which source for {k}?",
            "options": [{"value": v, "label": f"Source {v}"} for v in range(dims[i])],
        }
        for i, k in enumerate(keys)
    }
    hidden = tuple(rng.randrange(d) for d in dims)
    constraints = []
    events = [{"id": "root", "slot": "source", "observed": 0}]
    for i in range(rng.randint(0, n)):
        a, b = rng.sample(range(n), 2)
        mode = rng.choice(["equal", "sum", "atleast"])
        threshold = rng.randint(0, 2)
        if mode == "equal":

            def fn(x, a=a, b=b):
                return x[a] == x[b]

            recipe = op("eq", var(keys[a]), var(keys[b]))
        elif mode == "sum":

            def fn(x, a=a, b=b):
                return x[a] + x[b]

            recipe = op("plus", var(keys[a]), var(keys[b]))
        else:

            def fn(x, a=a, t=threshold):
                return x[a] >= t

            recipe = op("atleast", var(keys[a]), threshold)
        constraints.append((fn, fn(hidden)))
        events.append({"id": f"fact{i}", "expr": recipe, "observed": fn(hidden)})
    # A second, independently interpreted representation. Tables of functions
    # below never call the engine's scalar evaluator or traverse its expressions.
    effects = [lambda x: 1]
    identifiers = ["root"]
    visible = {"source": 0}
    factual = {"source": 0}
    for i in range(rng.randint(2, 9)):
        k = rng.randrange(n)
        t = rng.randrange(dims[k])
        a = rng.randrange(len(effects))
        b = rng.randrange(len(effects))
        group = "field" + str(rng.randrange(4))
        kind = rng.randrange(7)
        value = rng.randint(1, 3)
        lhs, rhs = effects[a], effects[b]
        left, right = ref(identifiers[a]), ref(identifiers[b])
        if kind == 0:
            expr = op("if", op("eq", var(keys[k]), t), left, right)

            def fn(x, a=lhs, b=rhs, k=k, t=t):
                return a(x) if x[k] == t else b(x)
        elif kind == 1:
            expr = op("times", left, var(keys[k]))

            def fn(x, a=lhs, k=k):
                return a(x) * x[k]
        elif kind == 2:
            expr = op("if", op("eq", var(keys[k]), t), left, 0)

            def fn(x, a=lhs, k=k, t=t):
                return a(x) if x[k] == t else 0
        elif kind == 3:
            expr = op("if", op("atleast", left, value), right, 0)

            def fn(x, a=lhs, b=rhs, t=value):
                return b(x) if a(x) >= t else 0
        elif kind == 4:
            expr = op("plus", left, right)

            def fn(x, a=lhs, b=rhs):
                return a(x) + b(x)
        elif kind == 5:
            expr = 0

            def fn(x):
                return 0
        else:
            expr = op("times", ref("root"), var(keys[k]))

            def fn(x, k=k):
                return x[k]

        name = f"v{i}"
        effects.append(fn)
        identifiers.append(name)
        visible[group] = len(effects) - 1
        factual[group] = 0
        events.append({"id": name, "slot": group, "observed": 0, "expr": expr})

    def oracle(x):
        return tuple(effects[j](x) for j in visible.values())

    def allowed(x):
        return all(fn(x) == v for fn, v in constraints)

    worlds = {x: oracle(x) for x in itertools.product(*(range(k) for k in dims)) if allowed(x)}
    trace = {"schema": "unwind.trace/1", "variables": variables, "events": events}
    return trace, keys, worlds, hidden, list(visible)


def audit(seed):
    trace, keys, worlds, hidden, slots = generate(seed)

    @cache
    def optimal(S):
        if len({worlds[x] for x in S}) == 1:
            return 0
        return min(depth(S, k) for k in range(len(keys)) if len({x[k] for x in S}) > 1)

    def depth(S, k):
        groups = collections.defaultdict(list)
        for x in S:
            groups[x[k]].append(x)
        return 1 + max(optimal(tuple(group)) for group in groups.values())

    S = tuple(worlds)
    expected = optimal(S)
    asked = {}
    checks = 0
    while True:
        res = solve(trace, {"root": 1}, asked)
        assert int(res["worlds"]) == len(S), (seed, "worlds")
        determined = {
            k: S[0][i] for i, k in enumerate(keys) if k not in asked and len({x[i] for x in S}) == 1
        }
        assert determined == res["forced"], (seed, "forced")
        results = {out["slot"]: out for out in res["outcomes"]}
        for i, slot in enumerate(slots):
            truth = {worlds[x][i] for x in S}
            proposed = {opt["value"] for opt in results[slot]["choices"]} if slot in results else {0}
            assert proposed == truth, (seed, slot, truth, proposed)
            if slot in results:
                for opt in results[slot]["choices"]:
                    possible = [
                        x for x in S if all(x[keys.index(k)] == v for k, v in opt["witness"].items())
                    ]
                    assert possible and all(worlds[x][i] == opt["value"] for x in possible), (
                        seed,
                        "witness",
                    )
            checks += 1
        q = res["question"]
        if q is None:
            assert optimal(S) == 0 and len({worlds[x] for x in S}) == 1, (seed, "early stop")
            break
        index = keys.index(q["key"])
        assert {o["index"] for o in q["options"]} == {x[index] for x in S}, (seed, "options")
        assert q["key"] not in asked
        if q["method"] == "minimax":
            assert q["worst"] == optimal(S) == depth(S, index), (seed, "wrong depth")
            assert int(q["classes"]) == len({worlds[x] for x in S}), (seed, "wrong partition")
        else:
            raise AssertionError("unexpected fallback in oracle tests")
        asked[q["key"]] = hidden[index]
        S = tuple(x for x in S if x[index] == hidden[index])
    assert len(asked) <= expected
    return len(worlds), len(set(worlds.values())), expected, len(asked), checks, len(keys)


def scale(copies):
    """Each component is a multiplexer. Its third variable matters conditionally.
    The fourth variable is superseded. All four have no factual influence."""
    variables = {}
    events = [{"id": "base", "observed": False}]
    for k in range(copies):
        names = [f"c{k}.{j}" for j in range(4)]
        variables.update({n: binary(n + "?", "A", "B") for n in names})
        a, b, c, d = map(var, names)
        events.extend(
            [
                {
                    "id": f"old{k}",
                    "slot": f"out{k}",
                    "expr": op("if", ref("base"), d, True),
                    "observed": True,
                },
                {
                    "id": f"new{k}",
                    "slot": f"out{k}",
                    "expr": op("if", ref("base"), op("if", a, b, c), True),
                    "observed": True,
                },
            ]
        )
    model = {"schema": "unwind.trace/1", "variables": variables, "events": events}
    t = time.perf_counter()
    result = solve(model, {"base": True})
    elapsed = time.perf_counter() - t
    q = result["question"]
    assert int(result["worlds"]) == 16**copies and int(q["classes"]) == 2**copies
    assert q["worst"] == 2 * copies and q["components"] == copies
    assert q["key"].endswith(".0")
    return {
        "components": copies,
        "unresolved_inputs": 4 * copies,
        "possible_assignments": result["worlds"],
        "distinct_presents": str(q["classes"]),
        "worst_questions": q["worst"],
        "nodes": result["nodes"],
        "elapsed_ms": round(1000 * elapsed, 3),
    }


def main():
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 1200
    values = [audit(i) for i in range(count)]
    aggregate = {
        "seed_range": [0, count - 1],
        "traces": count,
        "consistent_assignments": sum(x[0] for x in values),
        "comparisons": sum(x[4] for x in values),
        "choice_dimensions": sum(x[-1] for x in values),
        "questions_on_sampled_branches": sum(x[3] for x in values),
        "cases_with_uncertain_history": sum(x[0] > 1 for x in values),
        "uncertain_histories_no_questions": sum(x[0] > 1 and x[1] == 1 for x in values),
        "cases_needing_questions": sum(x[1] > 1 for x in values),
        "minimax_depth_histogram": dict(sorted(collections.Counter(x[2] for x in values).items())),
        "factorized_cases": [scale(n) for n in [1, 4, 12, 24, 48]],
        "mismatches": 0,
    }
    report = json.dumps(aggregate, indent=2) + "\n"
    print(report)
    (ROOT / "evidence/oracle.json").write_text(report)


if __name__ == "__main__":
    main()
