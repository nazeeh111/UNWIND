"""Compare input intervals with exhaustive independent integer enumeration."""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from unwind.sheets import parse_formula
from unwind.targets import interval_solutions


def run():
    rng = random.Random(12617)
    limit = 120
    trials = 1600
    stats = {
        "seed": 12617,
        "cases": trials,
        "domain": [1, limit],
        "substitutions": 0,
        "no_solution": 0,
        "multiple_editable_inputs": 0,
        "nontrivial_intervals": 0,
        "nearest_edits": 0,
        "mismatches": 0,
    }
    for i in range(trials):
        a, b, c, k = (rng.randint(1, 15) for _ in range(4))
        recipes = [
            (["A1*B1"], lambda x, y: x * y),
            (["A1+B1"], lambda x, y: x + y),
            (["A1*B1", f"ROUNDUP(C1/{k},0)"], lambda x, y, k=k: (x * y + k - 1) // k),
            ([f"A1*{c}", "C1+B1"], lambda x, y, c=c: x * c + y),
            (["A1+B1", "C1*C1"], lambda x, y: (x + y) ** 2),
            (["A1*B1", "C1+A1"], lambda x, y: x * y + x),
            ([f"ROUNDUP(A1/{k},0)", "C1*B1"], lambda x, y, k=k: ((x + k - 1) // k) * y),
            (["A1*B1", "C1+A1", "C2*B1"], lambda x, y: (x * y + x) * y),
        ]
        steps, reference = recipes[i % len(recipes)]
        target = f"order!C{len(steps)}"
        formulas = {
            f"order!C{n}": {"expr": parse_formula(rule, "order"), "text": rule}
            for n, rule in enumerate(steps, 1)
        }
        desired = rng.randrange(1, limit + 1)
        if desired == reference(a, b):
            desired = desired % limit + 1
        current = {"order!A1": a, "order!B1": b, target: reference(a, b)}
        inputs, choices = interval_solutions(formulas, current, target, desired, limit)
        expected = {}
        for key in ("order!A1", "order!B1"):
            legal = [
                x
                for x in range(1, limit + 1)
                if (reference(x, b) if key == "order!A1" else reference(a, x)) == desired
            ]
            stats["substitutions"] += limit
            if legal:
                assert legal == list(range(legal[0], legal[-1] + 1))
                expected[key] = (legal[0], legal[-1], min(legal, key=lambda n: abs(n - current[key])))
                stats["nontrivial_intervals"] += len(legal) > 1
        assert inputs == ["order!A1", "order!B1"]
        actual = {s["field"]: (s["low"], s["high"], s["after"]) for s in choices}
        assert actual == expected, (i, steps, current, desired, expected, actual)
        stats["nearest_edits"] += len(choices)
        stats["no_solution"] += not choices
        stats["multiple_editable_inputs"] += len(choices) > 1
    return stats


if __name__ == "__main__":
    body = json.dumps(run(), indent=2) + "\n"
    (ROOT / "evidence/inverse-oracle.json").write_text(body)
    print(body)
