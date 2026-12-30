"""Every longest alignment of two short fields, checked by enumeration.

The reference enumerates subsets of positions. It never compares a cost, takes a
diff, counts paths, or shares any alignment implementation with either system.
"""

import itertools
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from unwind.transplant import consensus
from verify_receipt import required_positions


def every_alignment(a, b):
    for size in range(min(len(a), len(b)), -1, -1):
        paths = [
            dict(zip(x, y, strict=True))
            for x in itertools.combinations(range(len(a)), size)
            for y in itertools.combinations(range(len(b)), size)
            if all(a[i] == b[j] for i, j in zip(x, y, strict=True))
        ]
        if paths:
            return paths


def run(limit=5):
    counts = Counter()
    fields = [s for n in range(limit + 1) for s in itertools.product(("24", "box"), repeat=n)]
    for a, b in itertools.product(fields, repeat=2):
        aligned = every_alignment(a, b)
        counts["pairs"] += 1
        counts["alignments"] += len(aligned)
        counts["multiple_alignments"] += len(aligned) > 1
        selected = range(len(a))
        mandatory = {}
        for i, token in enumerate(a):
            counts["positions"] += 1
            targets = {path.get(i) for path in aligned}
            if len(targets) == 1 and None not in targets:
                mandatory[i] = targets.pop()
                counts["forced"] += 1
            elif targets == {None}:
                counts["never_matched"] += 1
            else:
                counts["ambiguous"] += 1
                # A perfectly good diff can still pick the wrong occurrence.
                counts["matched_in_some_but_not_all"] += None in targets
                counts["single_matching_token_yet_ambiguous"] += b.count(token) == 1
        got = consensus(a, b, selected)
        checked = required_positions(a, b, selected)
        assert got == {i: mandatory.get(i) for i in selected}, (a, b, got, mandatory)
        assert checked == mandatory, (a, b, checked, mandatory)
    return {
        "alphabet": ["24", "box"],
        "max_length": limit,
        **counts,
        "engine_disagreements": 0,
        "checker_disagreements": 0,
    }


if __name__ == "__main__":
    data = json.dumps(run(), indent=2) + "\n"
    (ROOT / "evidence/transport.json").write_text(data)
    print(data, end="")
