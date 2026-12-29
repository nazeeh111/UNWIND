import csv
import io

from tests.test_engine import Local
from unwind import Stop
from unwind.alignment import discover
from unwind.journal import Journal
from unwind.planner import apply_plan, preview, receipt
from verify_receipt import verify


class Matching(Local):
    def test_maximal_safe_partial(self):
        with self.open_sample("roster") as j:
            self.assertEqual(len(j.snapshots), 1)
            req = discover(j.verify_current())[0]
            orig = j.current
            p = preview(j, req)
            a = p["alignment"]
            self.assertEqual((a["known"], a["released"], a["unresolved"], a["held"]), (6, 5, 2, 1))
            self.assertEqual(p["question"]["worst"], 1)
            self.assertIsNone(p["approval"])
            self.assertIn("Dion Shah", [r["name"] for r in a["rows"] if r["status"] == "held"])
            self.assertTrue(any(r["local"] > 1 and r["possibilities"] == 1 for r in a["rows"]))
            req["partial"] = True
            p = preview(j, req)
            self.assertTrue(p["ready"])
            r = apply_plan(j, req, {}, p["approval"])
            report = verify(receipt(j, r["id"], True), r and j.head)
            self.assertEqual(report["alignment"]["safe_writes"], 5)
            self.assertEqual(report["alignment"]["undecided"], 2)
            self.assertEqual(j.current["Bus pass log.csv"], orig["Bus pass log.csv"])
            self.assertEqual(j.current["Scratchpad.txt"], orig["Scratchpad.txt"])
            rows = list(csv.DictReader(io.StringIO((j.folder.path / "Volunteers.csv").read_text())))
            self.assertEqual(len({x["Email"] for x in rows}), 8)
            self.assertEqual(rows[3]["Email"], "dune@example.test")
            self.assertEqual(rows[-1]["Email"], "grove@example.test")
            self.assertEqual(rows[1]["New duty"], "Bring the projector")
            req["partial"] = False
            pending = preview(j, req)
            self.assertEqual(pending["question"]["worst"], 1)
            answers = {pending["question"]["key"]: 5}
            p = preview(j, req, answers)
            r = apply_plan(j, req, answers, p["approval"])
            self.assertEqual(verify(receipt(j, r["id"], True))["alignment"]["safe_writes"], 3)
            self.assertEqual(
                j.verify_current()["Volunteers.csv"].fields["Eli Glass / Email"], "fox@example.test"
            )

    def test_unauthorized_swap_and_stale_clue(self):
        with self.open_sample("roster") as j:
            req = discover(j.verify_current())[0]
            key = preview(j, req)["question"]["key"]
            with self.assertRaises(Stop):
                preview(j, req, {key: 1})
            p = preview(j, req, {key: 5})
            with self.assertRaises(Stop):
                apply_plan(j, req, {key: 3}, p["approval"])
            log = j.folder.path / "Bus pass log.csv"
            log.write_bytes(log.read_bytes().replace(b"West,Gold", b"West,Orange", 1))
            with self.assertRaises(Stop):
                apply_plan(j, req, {key: 5}, p["approval"])
            j.capture("Correct a route")
            p = preview(j, req)
            self.assertFalse(p["ready"])
            bad = p["alignment"]["conflict"]
            self.assertLess(len(bad["values"]), len(bad["rows"]))
            self.assertFalse(j.pending)

    def test_full_reversal_for_both_choices(self):
        for option in (3, 5):
            root = self.base / str(option)
            from unwind.examples import create_demo

            with Journal(create_demo(root, "roster")) as j:
                orig = j.current.copy()
                req = discover(j.verify_current())[0]
                p = preview(j, req)
                ans = {p["question"]["key"]: option}
                p = preview(j, req, ans)
                self.assertTrue(p["ready"])
                self.assertEqual(len(p["writes"]), 6)
                r = apply_plan(j, req, ans, p["approval"])
                result = verify(receipt(j, r["id"], True))
                self.assertEqual(result["alignment"]["unique"], 8)
                self.assertEqual(j.current["Scratchpad.txt"], orig["Scratchpad.txt"])
                back = {"kind": "reverse", "id": r["id"]}
                result = apply_plan(j, back, {}, preview(j, back)["approval"])
                self.assertTrue(verify(receipt(j, result["id"], True))["checked"])
                self.assertEqual(j.current, orig)

    def test_roster_only(self):
        with self.open_sample("roster") as j:
            req = {**discover(j.verify_current())[0], "follow": False, "partial": True}
            p = preview(j, req)
            self.assertEqual(set(p["writes"]), {"Volunteers.csv"})
            self.assertEqual(len(p["changes"]), 5)

    def test_declined_recorded_link_does_not_reappear(self):
        from unwind.causal import ref
        from unwind.journal import slot

        folder = self.base / "current"
        folder.mkdir()
        (folder / "Roster.csv").write_text("Person,Code,Row\nNia,A93,2\nBen,B81,1\n")
        (folder / "History.csv").write_text("Code,Row\nA93,1\nB81,2\n")
        (folder / "Log.txt").write_text("Nia: before\n")
        with Journal(self.base / "store", folder, create=True) as j:
            j.capture("The only record of a mixup")
            (folder / "Log.txt").write_text("Nia: A93\n")
            j.capture(
                "Historical log",
                "Logger",
                expressions={slot("Log.txt", "Nia"): ref(j.read("Roster.csv", "Nia / Code"))},
            )
            req = {**discover(j.verify_current())[0], "follow": False}
            p = preview(j, req)
            self.assertTrue(p["ready"])
            self.assertEqual([v["path"] for v in p["protected"]], ["Log.txt"])
            self.assertEqual(set(p["writes"]), {"Roster.csv"})
            d = apply_plan(j, req, {}, p["approval"])
            self.assertTrue(verify(receipt(j, d["id"], True))["checked"])
            self.assertIn("A93", (folder / "Log.txt").read_text())
