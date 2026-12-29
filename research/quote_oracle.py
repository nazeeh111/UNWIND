"""Compare local quote decisions and revision positions with exhaustive enumeration."""

from __future__ import annotations

import itertools
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from unwind.quotation import consequence_scores
from unwind.quote_fields import placements


def brute_force(channels, questions):
    outputs = []
    for bits in itertools.product((0, 1), repeat=len(questions)):
        choices = dict(zip(questions, bits, strict=True))
        policy = choices.get("quote.terms", 0)
        values = tuple(
            old if choices.get(k, 0) else alternatives[policy] for k, _, old, alternatives in channels
        )
        outputs.append((choices, values))
    baseline = [set(v) for v in zip(*(y for _, y in outputs), strict=True)]
    scores = {}
    for question in questions:
        gains = []
        for answer in (0, 1):
            remaining = [values for choice, values in outputs if choice[question] == answer]
            settled = [
                i
                for i, poss in enumerate(baseline)
                if len(poss) > 1 and len({values[i] for values in remaining}) == 1
            ]
            prices = [baseline[i] for i in settled if channels[i][1]]
            spread = max((max(p) - min(p) for p in prices), default=0)
            gains.append((len(prices), spread, len(settled)))
        scores[question] = tuple(map(min, zip(*gains, strict=True)))
    return scores, len(outputs)


def run():
    rng = random.Random(284616)
    report = {
        "seed": 284616,
        "instances": 0,
        "joint_choices": 0,
        "question_scores": 0,
        "alignment_matrices": 0,
        "ordered_subsets": 0,
        "multiple_alignments": 0,
        "infeasible_alignments": 0,
        "mismatches": 0,
    }
    for height, width in ((1, 3), (2, 3), (3, 4), (4, 4)):
        options = list(itertools.combinations(range(width), height))
        for mask in itertools.product((False, True), repeat=height * width):
            allowed = [mask[i : i + width] for i in range(0, len(mask), width)]
            feasible = [p for p in options if all(allowed[i][k] for i, k in enumerate(p))]
            count, support = placements(allowed)
            assert count == len(feasible)
            assert support == [sorted({p[i] for p in feasible}) for i in range(height)]
            report["alignment_matrices"] += 1
            report["ordered_subsets"] += len(options)
            report["multiple_alignments"] += count > 1
            report["infeasible_alignments"] += not count
    for i in range(1800):
        prices = 1 + i % 2
        links = ["link." + str(k) for k in range(1 + rng.randrange(6))]
        questions = links + (["quote.terms"] if prices == 2 else [])
        channels = []
        for _ in range(rng.randrange(1, 24)):
            owner = rng.choice([None] * 2 + links)
            amounts = [rng.randrange(6) * 250 for _ in range(prices)]
            before = rng.randrange(6) * 250
            channels.append((owner, rng.choice((False, True)), before, tuple(amounts)))
        expected, count = brute_force(channels, questions)
        actual = consequence_scores(channels, questions)
        assert expected == actual, (channels, expected, actual)
        report["instances"] += 1
        report["joint_choices"] += count
        report["question_scores"] += len(actual)
    return report


if __name__ == "__main__":
    report = run()
    body = json.dumps(report, indent=2) + "\n"
    (ROOT / "evidence/quote-oracle.json").write_text(body)
    print(body)
