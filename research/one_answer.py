"""Independent one-answer benchmark. Enumerate all worlds and all forced writes."""

from __future__ import annotations

import itertools
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from unwind.alignment import one_answer


def brute(worlds, current):
    certain = [i for i in range(len(current)) if len({w[i] for w in worlds}) == 1]
    eligible = [i for i in certain if current[i] != worlds[0][i]]
    # Count known-correct unchanged cells too, even with an empty write set.
    for length in reversed(range(len(eligible) + 1)):
        for chosen in itertools.combinations(eligible, length):
            live = [worlds[0][i] if i in chosen else x for i, x in enumerate(current)]
            assigned = [v for v in live if v is not None]
            if len(assigned) == len(set(assigned)):
                return len(certain) - len(eligible) + length
    raise AssertionError("Even the empty set failed.")


def evaluate(worlds, current):
    domains = [sorted({w[i] for w in worlds}) for i in range(len(current))]
    proposal = one_answer(domains, current)
    assert proposal
    base = brute(worlds, current)
    assert proposal["before"] == base
    outcomes = {
        i: {v: brute([w for w in worlds if w[i] == v], current) - base for v in support}
        for i, support in enumerate(domains)
        if len(support) > 1
    }
    floor = {i: min(d.values()) for i, d in outcomes.items()}
    assert floor == {s["row"]: s["minimum"] for s in proposal["scores"]}
    best = proposal["row"]
    assert floor[best] == max(floor.values())
    assert outcomes[best] == {b["index"]: b["settled"] - base for b in proposal["branches"]}
    # At most one truthful question. Ties in baselines use the input order.
    first = min(floor)
    largest = max(floor, key=lambda i: len(domains[i]))
    balanced = min(floor, key=lambda i: max(sum(w[i] == v for w in worlds) for v in domains[i]))
    choices = {
        "first": first,
        "most_choices": largest,
        "smallest_worst_partition": balanced,
        "guaranteed_release": best,
    }
    scores = {k: floor[i] for k, i in choices.items()}
    return scores, dict(
        current=current,
        domains=domains,
        base=base,
        choices=choices,
        floors=floor,
        possible_gains=outcomes,
        worlds=len(worlds),
    )


def main(count=2000):
    rng = random.Random(398211)
    perms = {n: list(itertools.permutations(range(n))) for n in range(3, 8)}
    totals = {}
    gains = {}
    cases = options = alternatives = 0
    difference = -1
    example = None
    for i in range(count):
        n = 3 + i % 5
        density = rng.uniform(0.10, 0.70)
        seed = rng.choice(perms[n])
        graph = [{v for v in range(n) if v == seed[k] or rng.random() < density} for k in range(n)]
        worlds = [p for p in perms[n] if all(v in graph[k] for k, v in enumerate(p))]
        if len(worlds) < 2:
            continue
        current = list(rng.choice(perms[n]))
        if i % 4 == 0:
            current[rng.randrange(n)] = None
        scores, sample = evaluate(worlds, current)
        cases += 1
        alternatives += len(worlds)
        options += sum(len(d) for d in sample["possible_gains"].values())
        best = scores["guaranteed_release"]
        for k, v in scores.items():
            totals[k] = totals.get(k, 0) + v
            gains[k] = gains.get(k, 0) + int(best > v)
        gap = best - max(v for k, v in scores.items() if k != "guaranteed_release")
        if gap > difference:
            example = sample
            difference = gap
    report = {
        "seed": 398211,
        "generated": count,
        "ambiguous": cases,
        "valid_arrangements": alternatives,
        "individual_answers_checked": options,
        "measure": "Minimum additional rows correct and collision-free for any one answer",
        "sum_of_guarantees": totals,
        "strict_improvements_over": gains,
        "highest_improvement_over_all_baselines": difference,
        "example": example,
        "mismatches": 0,
    }
    (ROOT / "evidence/one-answer.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
