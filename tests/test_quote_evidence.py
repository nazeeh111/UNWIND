"""A self-consistent receipt still needs physical evidence for material claims."""

from __future__ import annotations

from copy import deepcopy

from tests.test_engine import Local
from unwind import Stop
from unwind.examples import excel
from unwind.intent import quote_request
from unwind.journal import Journal, seal
from unwind.planner import apply_plan, preview, receipt
from verify_receipt import SEP, quote_check, verify


def reseal(packet):
    prepare = packet["prepare"]
    prepare["approval"] = packet["commit"]["approval"] = seal(prepare["plan"])
    packet["commit"]["parent"] = seal(prepare)
    packet["digest"] = seal(packet["commit"])


class Evidence(Local):
    def test_omitted_input_and_unrelated_reversal(self):
        with self.open_sample("packing") as j:
            request = quote_request(j, "We ordered 72 prints, not 96. Keep the negotiated percentage.")[
                "request"
            ]
            answers = {"quote.inputs": 1}
            p = preview(j, request, answers)
            output = apply_plan(j, request, answers, p["approval"])
            original = receipt(j, output["id"], True)
            self.assertTrue(verify(original, j.head)["checked"])
            packet = deepcopy(original)
            plan = packet["prepare"]["plan"]
            info = plan["quote"]
            info["inverse"]["options"] = info["inverse"]["options"][1:]
            info["inverse"]["selected"] = 0
            info["ranking"] = []
            plan["answers"] = {}
            reseal(packet)
            with self.assertRaisesRegex(ValueError, "packing alternatives"):
                verify(packet)
            reverse = {"kind": "reverse", "id": output["id"]}
            undone = apply_plan(j, reverse, {}, preview(j, reverse)["approval"])
            packet = receipt(j, undone["id"], True)
            result = verify(packet, j.head)
            self.assertEqual(result["reversal"]["files_restored_byte_for_byte"], 3)
            packet["prepare"]["plan"]["request"]["id"] = "mismatched"
            reseal(packet)
            with self.assertRaisesRegex(ValueError, "connection to original"):
                verify(packet)

    def test_unsupported_extra_literal_or_identifier(self):
        with self.open_sample("packing") as j:
            req = quote_request(j, "We ordered 72 prints, not 96. Keep the negotiated percentage.")[
                "request"
            ]
            ans = {"quote.inputs": 0}
            out = apply_plan(j, req, ans, preview(j, req, ans)["approval"])
            packet = receipt(j, out["id"], True)
            plan = packet["prepare"]["plan"]
            proof = plan["proof"]
            changes = {x["path"] + SEP + x["field"]: (x["before"], x["after"]) for x in plan["changes"]}
            heads = proof["projection"]["heads"]
            self.assertEqual(quote_check(packet, changes, heads, proof["model"])["total_cents"], 115200)
            # Isolate the evidence check, independent of the outer consistency checks.
            address = "Packing.xlsx" + SEP + "sheet1!B9"
            named = {e["id"]: e for e in proof["model"]["events"]}
            named[heads[address]]["formula"] = "B3"
            with self.assertRaisesRegex(ValueError, "not a real formula"):
                quote_check(packet, {**changes, address: (96, 72)}, heads, proof["model"])
            address = "Dispatch.eml" + SEP + "Body 2"
            text = named[heads[address]]["observed"]
            pos = text.index("96")
            plan["quote"]["links"].append(
                {
                    "path": "Dispatch.eml",
                    "role": "quantity",
                    "spans": [None, None, ["Body 2", pos, pos + 2, "96"]],
                }
            )
            with self.assertRaisesRegex(ValueError, "identifier or duration"):
                quote_check(
                    packet,
                    {**changes, address: (text, text.replace("96", "72"))},
                    heads,
                    proof["model"],
                )

    def test_plateau_requires_a_distinct_value_choice(self):
        folder = self.base / "boxes"
        folder.mkdir()
        with Journal(self.base / "private", folder, create=True) as j:
            for items, qty, credit in [(10, 2, 0), (31, 6, 0), (31, 6, 2)]:
                net = qty * 20 - credit
                (folder / "Quote.txt").write_text(
                    f"Quantity: {qty}\nUnit price: $20\nSubtotal: ${qty * 20}\n"
                    f"Fixed discount: ${credit}\nTotal: ${net}\n"
                )
                (folder / "Wrap.xlsx").write_bytes(
                    excel(
                        [
                            ("Products", items),
                            ("Quantity", ("ROUNDUP(B1/6,0)", qty)),
                            ("Unit price", 20),
                            ("Gross", ("B2*B3", qty * 20)),
                            ("Discount", credit),
                            ("Total", ("B4-B5", net)),
                        ]
                    )
                )
                j.capture("Saved files")
            earlier = j.current
            req = quote_request(j, "On the quote I entered 6 instead of 3")["request"]
            plan = preview(j, req)
            self.assertIsNone(plan["approval"])
            self.assertEqual(len(plan["question"]["options"]), 6)
            self.assertEqual(
                {o["after"] for o in plan["quote"]["inverse"]["options"]}, set(range(13, 19))
            )
            with self.assertRaises(Stop):
                apply_plan(j, req, {}, None)
            ans = {"quote.inputs": 1}
            p = preview(j, req, ans)
            done = apply_plan(j, req, ans, p["approval"])
            self.assertEqual(j.verify_current()["Wrap.xlsx"].fields["sheet1!B1"], 14)
            self.assertTrue(verify(receipt(j, done["id"], True))["checked"])
            reverse = {"kind": "reverse", "id": done["id"]}
            apply_plan(j, reverse, {}, preview(j, reverse)["approval"])
            self.assertEqual(j.current, earlier)
