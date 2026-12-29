"""Compare matching, question depth and write safety with exhaustive independent oracles."""

from __future__ import annotations

import itertools
import json
import math
import random
import sys
import time
from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from unwind.alignment import decision, exact_support, match, releasable


def oracle(rows):
    @cache
    def depth(worlds):
        if len(worlds) <= 1:
            return 0
        options = []
        for i in range(len(worlds[0])):
            values = {w[i] for w in worlds}
            if len(values) > 1:
                options.append(1 + max(depth(tuple(v for v in worlds if v[i] == s)) for s in values))
        return min(options)

    try:
        return depth(tuple(rows))
    finally:
        depth.cache_clear()


def check(seed, graph, perms):
    n = len(graph)
    valid = [w for w in perms if all(w[i] in graph[i] for i in range(n))]
    found, conflict = match(graph)
    if not valid:
        assert conflict is not None, (seed, "false positive")
        neighbors = set().union(*(set(graph[i]) for i in conflict["rows"]))
        assert neighbors == set(conflict["values"]) and len(neighbors) < len(conflict["rows"]), (
            seed,
            "bad conflict",
        )
        return 0, 0, 0, 0, 0
    assert found in valid, (seed, "false negative")
    support, parts = exact_support(graph, found)
    possible = [sorted({w[i] for w in valid}) for i in range(n)]
    assert [list(s) for s in support] == possible, (seed, "wrong forced edges")
    solved = [decision(component, support) for component in parts if len(component) > 1]
    assert math.prod(s[2] for s in solved) == len(valid), (seed, "wrong factorized count")
    tests = 0
    if len(valid) <= 90:
        assert sum(s[0] for s in solved) == oracle(valid), (seed, "wrong depth")
        tests = 1
    rnd = random.Random(seed)
    current = rnd.sample(range(n), n)
    if seed % 3 == 0:
        current[seed % n] = None
    safe, held = releasable(support, current)
    certain = [i for i, row in enumerate(possible) if len(row) == 1 and current[i] != row[0]]
    families = 0
    # Enumerate all candidate write sets. No ownership graph, flow, or SCCs.
    feasible = []
    for mask in range(1 << len(certain)):
        families += 1
        picked = {row for b, row in enumerate(certain) if (mask >> b) & 1}
        trial = [valid[0][k] if k in picked else old for k, old in enumerate(current)]
        assigned = [a for a in trial if a is not None]
        if len(assigned) == len(set(assigned)):
            feasible.append(picked)
    assert set(safe) in feasible and all(s <= set(safe) for s in feasible), (
        seed,
        "unsafe or nonmaximal",
    )
    return 1, len(valid), families, tests, int(bool(held))


def main():
    seeds = 0
    total = [0] * 5
    sizes = {}
    for n in range(1, 8):
        permutations = list(itertools.permutations(range(n)))
        limit = 1 << (n * n) if n <= 3 else 250
        sizes[str(n)] = limit
        for j in range(limit):
            rnd = random.Random(seeds)
            if n <= 3:
                graph = [tuple(v for v in range(n) if j & (1 << (i * n + v))) for i in range(n)]
            else:
                density = rnd.uniform(0.1, 0.7)
                graph = [
                    tuple(v for v in range(n) if (seeds % 2 and i == v) or rnd.random() < density)
                    for i in range(n)
                ]
            row = check(seeds, graph, permutations)
            total = [a + b for a, b in zip(total, row, strict=True)]
            seeds += 1
    stress = []
    for n in [32, 128, 512]:
        # Billions of billion choices. Only the first half are identifiable,
        # yet they include a permutation cycle that can be safely committed.
        start = time.perf_counter()
        graph = [((i + 1) % (n // 2),) if i < n // 2 else tuple(range(n // 2, n)) for i in range(n)]
        found, _ = match(graph)
        supports, parts = exact_support(graph, found)
        safe, held = releasable(supports, list(range(n)))
        result = decision(parts[-1], supports)
        assert len(safe) == n // 2 and not held and result[0] == n // 2 - 1
        stress.append(
            {
                "rows": n,
                "safe_without_questions": len(safe),
                "ambiguous": n // 2,
                "number_of_possibilities": str(result[2]),
                "exact_worst_questions": result[0],
                "ms": round((time.perf_counter() - start) * 1000, 3),
            }
        )
    report = {
        "graphs_by_rows": sizes,
        "graphs": seeds,
        "feasible": total[0],
        "conflicts": seeds - total[0],
        "complete_assignments": total[1],
        "candidate_write_sets": total[2],
        "depth_comparisons": total[3],
        "cases_with_forced_changes_held": total[4],
        "stress": stress,
        "mismatches": 0,
    }
    (ROOT / "evidence/assignment-oracle.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "stress"}, indent=2))


if __name__ == "__main__":
    main()
