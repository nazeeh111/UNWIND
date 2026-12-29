"""Additional functional coverage for costs, ambiguity and refusal to guess."""

from __future__ import annotations

import itertools
import unittest
from functools import cache

from unwind.alignment import one_answer
from unwind.causal import op, ref, var
from unwind.planner import binary
from unwind.recourse import project


class Tradeoffs(unittest.TestCase):
    def test_independent_inputs_tied_costs_and_short_horizon(self):
        # Either of two permitted changes can make the first uncertain number
        # fixed. The second change may instead cover the other uncertainty.
        # Prices are in deliberately unsorted order and need not be distinct.
        histories = tuple(itertools.product((False, True), repeat=2))
        costs = ({"none": 0, "both": 7, "left": 2}, {"none": 0, "right": 3, "left": 2})
        names = ["first", "second"]
        levers = [
            {"event": k, "options": [{"value": x, "cost": price} for x, price in m.items() if price]}
            for k, m in zip(names, costs, strict=True)
        ]

        def switched(name, which):
            return op("eq", ref(name), which)

        def computed(choice, key):
            return op(
                "if",
                ref("root"),
                op(
                    "if",
                    switched("first", "both"),
                    1,
                    op(
                        "if",
                        switched("first", choice),
                        1,
                        op("if", switched("second", choice), 1, op("if", var(key), 1, 0)),
                    ),
                ),
                0,
            )

        trace = {
            "schema": "unwind.trace/1",
            "variables": {k: binary(k + "?", "Yes", "No") for k in ["A", "B", "noise1", "noise2"]},
            "events": [
                {"id": "root", "slot": "new", "observed": False},
                *[{"id": k, "slot": k, "observed": "none"} for k in names],
                {"id": "xa", "slot": "a", "observed": 0, "expr": computed("left", "A")},
                {"id": "xb", "slot": "b", "observed": 0, "expr": computed("right", "B")},
            ],
        }

        # Explicitly simulate every policy without using the planner's regions.
        @cache
        def best(rows, available, cap):
            prices = []
            for first_control, second_control in itertools.product(*costs):
                outcomes = {
                    (
                        a or first_control in ("left", "both") or second_control == "left",
                        b or first_control == "both" or second_control == "right",
                    )
                    for a, b in rows
                }
                if len(outcomes) == 1:
                    prices.append(costs[0][first_control] + costs[1][second_control])
            if cap:
                for i in available:
                    rest = tuple(j for j in available if j != i)
                    prices.append(
                        max(
                            best(tuple(w for w in rows if w[i] == v), rest, cap - 1)
                            for v in {w[i] for w in rows}
                        )
                    )
            return min(prices)

        for unavailable in [(), ("A",), ("B",), ("A", "B")]:
            for cap in range(3):
                spec = {
                    "schema": "unwind.flex/1",
                    "questions": cap,
                    "levers": levers,
                    "unavailable": list(unavailable),
                }
                answer = project(trace, {"root": True}, spec)
                available = tuple(i for i, k in enumerate(("A", "B")) if k not in unavailable)
                self.assertEqual(answer["population"], "16")
                self.assertEqual(answer["decisionRows"], 4)
                self.assertEqual(answer["frontier"][-1]["maxCost"], best(histories, available, cap))
                self.assertEqual(answer["frontier"][0]["maxCost"], 5)
                self.assertTrue(all(x["questions"] <= cap for x in answer["frontier"]))
        self.assertEqual(best(histories, (0, 1), 1), 2)
        self.assertEqual(best(histories, (0, 1), 2), 0)

    def test_tied_rows_missing_values_and_question_limits(self):
        graph = [(0, 1), (0, 1), (2, 3), (2, 3)]
        initial = [None, None, 2, 3]
        r = one_answer(graph, initial)
        self.assertEqual(r["row"], 0)
        self.assertEqual((r["minimum"], r["maximum"]), (2, 2))
        self.assertEqual(one_answer(graph, initial, [0, 1])["row"], 2)
        self.assertIsNone(one_answer(graph, initial, range(4)))
        self.assertIsNone(one_answer([tuple(range(24))] * 24, list(range(24))))

    def test_hidden_multiplicity_counts_include_unaffected_choices(self):
        trace = {
            "schema": "unwind.trace/1",
            "variables": {k: binary("Select", "Yes", "No") for k in ["a", "b", "c"]},
            "events": [
                {"id": "start", "slot": "root", "observed": False},
                {
                    "id": "bill",
                    "slot": "total",
                    "observed": 9,
                    "expr": op("if", ref("start"), op("if", var("a"), 10, 8), 9),
                },
            ],
        }
        spec = {"schema": "unwind.flex/1", "levers": [], "limits": [{"event": "bill", "atMost": 9}]}
        r = project(trace, {"start": True}, spec)
        rows = list(itertools.product((True, False), repeat=3))
        self.assertEqual(r["rowsWithoutRemedy"], 1)
        self.assertEqual(r["worldsWithoutRemedy"], sum(a for a, _, _ in rows))
        self.assertFalse(r["frontier"])
