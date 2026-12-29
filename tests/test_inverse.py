"""Exercise the inverse goal through the actual worksheet, journal and verifier."""

from __future__ import annotations

from copy import deepcopy

from tests.test_engine import Local
from unwind import Stop
from unwind.documents import parse
from unwind.examples import create_demo
from unwind.intent import quote_request
from unwind.journal import Journal, seal
from unwind.planner import apply_plan, preview, receipt
from unwind.sheets import parse_formula
from unwind.targets import interval_solutions
from verify_receipt import verify


class Inverse(Local):
    def test_contrast_distinguishes_equal_final_prices(self):
        for option, expected in [(0, [6, 12]), (1, [8, 9])]:
            with (
                self.subTest(option=option),
                Journal(create_demo(self.base / f"test-{option}", "packing")) as j,
            ):
                old = j.current
                req = quote_request(j, "We ordered 72 prints, not 96. Keep the negotiated percentage.")[
                    "request"
                ]
                undecided = preview(j, req)
                self.assertFalse(undecided["ready"])
                self.assertEqual(
                    {e["field"] for e in undecided["alternatives"]}, {"sheet1!B1", "sheet1!B2"}
                )
                self.assertEqual(undecided["quote"]["inverse"]["selected"], None)
                self.assertEqual(undecided["quote"]["result"]["total"], 115200)
                self.assertIn("Dispatch.eml", undecided["quote"]["onlyCurrent"])
                self.assertIn("Packing.xlsx", undecided["quote"]["onlyCurrent"])
                self.assertTrue(any(t["field"] == "sheet1!B9" for t in undecided["quote"]["held"]))
                ans = {"quote.inputs": option}
                p = preview(j, req, ans)
                self.assertTrue(p["ready"])
                with self.assertRaises(Stop):
                    apply_plan(j, req, {"quote.inputs": 1 - option}, p["approval"])
                done = apply_plan(j, req, ans, p["approval"])
                docs = j.verify_current()
                book = docs["Packing.xlsx"]
                self.assertEqual(len(book.formulas), 4)
                self.assertEqual(
                    [book.fields[f"sheet1!B{i}"] for i in range(1, 11)],
                    expected + [72, 20, 1440, 20, 288, 1152, 96, 96],
                )
                self.assertIn(b"Studio 96.", docs["Dispatch.eml"].raw)
                self.assertIn(b"72 art prints", docs["Dispatch.eml"].raw)
                proof = receipt(j, done["id"], True)
                self.assertTrue(verify(proof, j.head)["checked"])
                for mutate in ("wrong_action", "wrong_alternative", "missing_source"):
                    tampered = deepcopy(proof)
                    prep = tampered["prepare"]
                    info = prep["plan"]["quote"]
                    if mutate == "wrong_action":
                        info["inverse"]["selected"] = 1 - option
                    elif mutate == "wrong_alternative":
                        info["inverse"]["options"][1 - option]["after"] += 2
                    else:
                        del info["onlyCurrent"][0]
                    prep["approval"] = tampered["commit"]["approval"] = seal(prep["plan"])
                    tampered["commit"]["parent"] = seal(prep)
                    tampered["digest"] = seal(tampered["commit"])
                    with self.assertRaises(ValueError):
                        verify(tampered)
                reverse = {"kind": "reverse", "id": done["id"]}
                result = apply_plan(j, reverse, {}, preview(j, reverse)["approval"])
                self.assertTrue(verify(receipt(j, result["id"], True))["checked"])
                self.assertEqual(j.current, old)

    def test_rounding_repeated_input_and_no_solution(self):
        def invert(formula, x, y, target):
            data = {"s!B1": x, "s!B2": y}
            return interval_solutions(
                {"s!B2": {"expr": parse_formula(formula, "s")}}, data, "s!B2", target
            )[1]

        self.assertEqual(
            invert("ROUNDUP(B1/6,0)", 31, 6, 3),
            [{"field": "s!B1", "before": 31, "after": 18, "low": 13, "high": 18}],
        )
        self.assertEqual(invert("B1*B1", 5, 25, 81)[0]["after"], 9)
        self.assertEqual(invert("B1*B1", 5, 25, 82), [])
        with self.assertRaises(Stop):
            invert("100-B1", 10, 90, 80)

    def test_delivery_status_is_never_inferred_from_a_bare_eml(self):
        headers = b"To: mail@example.test\r\nSubject: A local copy\r\n"
        msg = b"\r\nA note about 72 mugs.\r\n"
        self.assertTrue(parse("message.eml", headers + msg).local_message)
        self.assertFalse(parse("message.eml", headers + b"X-Unsent: 1\r\n" + msg).local_message)
        for line in [
            b"Date: Friday",
            b"Received: sample",
            b"From: me@example.test",
            b"Message-ID: 12",
            b"X-Unsent: 0",
            b"DKIM-Signature: sample",
            b"Content-Type: text/html",
            b"Status: R",
            b"Content-Transfer-Encoding: base64",
        ]:
            with self.subTest(line=line), self.assertRaises(Stop):
                parse("message.eml", headers + line + b"\r\n" + msg)
