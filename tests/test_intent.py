import json

from tests.test_engine import Local
from unwind import Stop
from unwind.alignment import discover, inventory
from unwind.causal import ref
from unwind.examples import FLOWERS, MONEY, PLAN, edits
from unwind.intent import suggest
from unwind.journal import Journal, slot
from unwind.planner import apply_plan, preview, receipt
from verify_receipt import verify


class Intent(Local):
    def test_preserve_two_values_even_when_reason_is_unknown(self):
        with self.open_sample("dinner") as j:
            text = "I typed eighty-one guests instead of eighteen, but keep all eleven vases and the pistachio cake."
            proposal = suggest(j, text)
            self.assertFalse(proposal["unresolved"])
            req = proposal["request"]
            self.assertEqual(req["event"], j.read(PLAN, "Guests"))
            self.assertEqual(
                set(req["protect"]), {j.read(PLAN, "Cake"), j.read(FLOWERS, "Vases / Quantity")}
            )
            p = preview(j, req)
            self.assertTrue(p["ready"])
            self.assertIsNone(p["question"])
            self.assertEqual(p["worlds"], preview(j, {"event": req["event"]})["worlds"])
            orig = j.current
            done = apply_plan(j, req, {}, p["approval"])
            self.assertTrue(verify(receipt(j, done["id"], True))["checked"])
            self.assertEqual(j.verify_current()[MONEY].fields["sheet1!B6"], 865)
            back = {"kind": "reverse", "id": done["id"]}
            apply_plan(j, back, {}, preview(j, back)["approval"])
            self.assertEqual(j.current, orig)

    def test_unidentified_keep_request_cannot_authorize(self):
        with self.open_sample("dinner") as j:
            proposal = suggest(j, "I typed 81 guests instead of 18 but keep the subscription")
            self.assertIn("the subscription", proposal["unresolved"])
            p = preview(j, proposal["request"], {"flowers": 0})
            self.assertFalse(p["ready"])
            self.assertIsNone(p["approval"])

    def test_replace_historical_not_current_count(self):
        home = self.base / "test"
        home.mkdir()
        (home / "Plans.md").write_text("Attendance: 20\nRoom: Studio\n")
        (home / "Lunch.json").write_text('{"order":"20"}\n')
        with Journal(self.base / "ledger", home, create=True) as j:
            j.capture("Initial")
            edits(home, "Plans.md", {"Attendance": "81"})
            j.capture("Recorded attendance")
            key = j.read("Plans.md", "Attendance")
            edits(home, "Lunch.json", {"/order": "81"})
            j.capture("Lunch", "Ordering agent", expressions={slot("Lunch.json", "/order"): ref(key)})
            edits(home, "Plans.md", {"Attendance": "46"})
            j.capture("New count")
            req = suggest(j, "I entered 81 attendees but meant 45")["request"]
            self.assertEqual(req, {"kind": "fix", "event": key, "value": "45"})
            p = preview(j, req)
            self.assertFalse(p["roots"][0]["current"])
            self.assertEqual(p["roots"][0]["live"], "46")
            self.assertTrue(p["ready"])
            r = apply_plan(j, req, {}, p["approval"])
            self.assertEqual(verify(receipt(j, r["id"], True))["changes"], 1)
            self.assertIn("46", (home / "Plans.md").read_text())
            self.assertEqual(json.loads((home / "Lunch.json").read_bytes())["order"], "45")

    def test_mapping_and_explicit_link_selection(self):
        home = self.base / "test"
        home.mkdir()

        def write(n, s):
            return (home / n).write_bytes(s.encode())

        write(
            "Bad.csv",
            "Email,Group,Person,Route\r\na@example.test,T,Asha,1\r\nb@example.test,T,Brian,2\r\n",
        )
        write("Run.csv", "Batch,Run,Contact address\r\n9,2,a@example.test\r\n9,1,b@example.test\r\n")
        write("History.txt", "Asha: previously at a@example.test\n")
        write("Draft.eml", "Subject: Pickup\r\nX-Unsent: 1\r\n\r\nAsha at a@example.test\r\n")
        write("Scratch.txt", "Unattributed a@example.test\n")
        req = {
            "kind": "align",
            "target": "Bad.csv",
            "column": "Email",
            "ownerKey": "Person",
            "index": "Run.csv",
            "indexKey": "Contact address",
            "anchors": ["Route"],
            "anchorMap": {"Route": "Run"},
            "follow": True,
        }
        with Journal(self.base / "ledger", home, create=True) as j:
            j.capture("Only copy")
            docs = j.verify_current()
            self.assertEqual(len(inventory(docs)), 2)
            orig = j.current
            first = preview(j, req)
            self.assertEqual(len(first["alignment"]["links"]), 2)
            self.assertIn("Scratch.txt", [c["path"] for c in first["alignment"]["unpaired"]])
            req["exclude"] = [
                c["id"] for c in first["alignment"]["links"] if c["path"] == "History.txt"
            ]
            p = preview(j, req)
            self.assertEqual(set(p["writes"]), {"Bad.csv", "Draft.eml"})
            self.assertEqual(len(p["alignment"]["deferred"]), 1)
            with self.assertRaises(Stop):
                apply_plan(j, req, {}, first["approval"])
            r = apply_plan(j, req, {}, p["approval"])
            self.assertEqual(verify(receipt(j, r["id"], True))["changes"], 3)
            self.assertEqual(j.current["History.txt"], orig["History.txt"])
            self.assertIn("Asha at b@example.test", (home / "Draft.eml").read_text())
            back = {"kind": "reverse", "id": r["id"]}
            apply_plan(j, back, {}, preview(j, back)["approval"])
            self.assertEqual(j.current, orig)
            with self.assertRaises(Stop):
                preview(j, {**req, "indexKey": "Batch"})
            with self.assertRaises(Stop):
                preview(j, {**req, "ownerKey": "Group"})
            with self.assertRaises(Stop):
                preview(j, {**req, "anchors": ["Email"], "anchorMap": {"Email": "Run"}})

    def test_one_answer_with_no_clean_history(self):
        with self.open_sample("passes") as j:
            req = {**discover(j.verify_current())[0], "strategy": "one"}
            p = preview(j, req)
            self.assertEqual(p["question"]["key"], "bind.3")
            self.assertEqual(p["alignment"]["oneAnswer"]["minimum"], 5)
            self.assertEqual(p["alignment"]["released"], 0)
            self.assertEqual(p["alignment"]["held"], 2)
            p = preview(j, {**req, "skip": [3]})
            self.assertEqual(p["question"]["key"], "bind.5")
            p = preview(j, {**req, "skip": [2, 3, 4, 5, 6]})
            self.assertTrue(p["alignment"]["allDeferred"])
            self.assertFalse(p["ready"])
            for ans in (0, 1):
                p = preview(j, {**req, "partial": True}, {"bind.3": ans})
                self.assertTrue(p["ready"])
                self.assertEqual(p["alignment"]["known"], 5)
                self.assertEqual(p["alignment"]["held"], 0)
            r = apply_plan(j, p["request"], p["answers"], p["approval"])
            self.assertEqual(verify(receipt(j, r["id"], True))["alignment"]["undecided"], 2)
