from tests.test_engine import Local
from unwind.examples import DOC, FLOWERS, MEMORY, MONEY, PLAN
from unwind.planner import apply_plan, preview, receipt
from verify_receipt import verify


class Continuity(Local):
    def test_edit_a_recovery_again(self):
        with self.open_sample("dinner") as j:
            root = {"event": j.read(PLAN, "Guests")}
            answers = {"flowers": 0}
            first = apply_plan(j, root, answers, preview(j, root, answers)["approval"])
            self.assertTrue(verify(receipt(j, first["id"], True))["checked"])
            self.assertEqual(j.verify_current()[MEMORY].fields["/parking"], "Side entrance")
            # The original change did not affect parking, but the next one does.
            next_edit = {"kind": "fix", "event": j.read(PLAN, "Guests"), "value": "12"}
            p = preview(j, next_edit)
            self.assertIsNone(p["question"])
            self.assertTrue(p["ready"])
            second = apply_plan(j, next_edit, {}, p["approval"])
            docs = j.verify_current()
            self.assertEqual(docs[MEMORY].fields["/parking"], "Street")
            self.assertEqual(docs[MONEY].fields["sheet1!B6"], 12 * 28 + 100 + 2 * 15 + 96)
            self.assertEqual(docs[FLOWERS].fields["Vases / Quantity"], "2")
            self.assertIn(
                "A candlelit dinner for 12 in the Garden room. Come hungry!", docs[DOC].fields.values()
            )
            self.assertTrue(verify(receipt(j, second["id"], True))["checked"])

    def test_reverse_keeps_relationships(self):
        with self.open_sample("dinner") as j:
            q = {"event": j.read(PLAN, "Guests")}
            a = {"flowers": 1}
            first = apply_plan(j, q, a, preview(j, q, a)["approval"])
            reverse = {"kind": "reverse", "id": first["id"]}
            apply_plan(j, reverse, {}, preview(j, reverse)["approval"])
            q = {"kind": "fix", "event": j.read(PLAN, "Guests"), "value": "18"}
            p = preview(j, q)
            self.assertEqual(p["question"]["key"], "flowers")
            self.assertEqual(len(preview(j, q, {"flowers": 0})["changes"]), 14)

    def test_ai_rule_remains_corrective(self):
        with self.open_sample("seating") as j:
            q = {"event": j.read(PLAN, "Guests")}
            q["honor"] = [c["id"] for c in preview(j, q)["conflicts"]]
            d = apply_plan(j, q, {}, preview(j, q)["approval"])
            self.assertEqual(verify(receipt(j, d["id"], True))["files"], 6)
            self.assertEqual(j.verify_current()["Rentals.json"].fields["/lanterns"], 6)
            self.assertEqual(j.verify_current()["Rentals.json"].fields["/finish"], "Matte black")
            q = {"kind": "fix", "event": j.read(PLAN, "Guests"), "value": "81"}
            p = preview(j, q)
            self.assertEqual(next(c["after"] for c in p["changes"] if c["field"] == "/tables"), 11)
            self.assertEqual(next(c["after"] for c in p["changes"] if c["field"] == "/lanterns"), 22)
