import stat
import unittest

from tests.test_engine import Local
from unwind import Stop
from unwind.causal import BAD, op, ref, solve, splice
from unwind.journal import Journal
from unwind.planner import apply_plan, preview, receipt
from verify_receipt import UNKNOWN, interpret, transplant, verify


class Resume(Local):
    def interrupt(self, root, store, q, step):
        with Journal(store) as j:

            def die(where, name):
                if where == step:
                    raise InterruptedError

            with self.assertRaises(InterruptedError):
                apply_plan(j, q, {}, preview(j, q)["approval"], die)
            return j.inspect_pending()

    def test_corrupt_preimage(self):
        root, store, q = self.simple()
        with Journal(store) as j:
            original = (root / "plan.md").read_bytes()
            approval = preview(j, q)["approval"]
            j.db.execute("UPDATE objects SET body=x'ff' WHERE id=?", (j.current["plan.md"],))
            j.db.commit()
            with self.assertRaisesRegex(Stop, "Damaged"):
                apply_plan(j, q, {}, approval)
            self.assertFalse(j.pending)
            self.assertEqual((root / "plan.md").read_bytes(), original)

    def test_recheck_at_cleanup(self):
        root, store, q = self.simple()
        with Journal(store) as j:
            h = j.current["plan.md"]

            def mutate(where, name):
                if where == "swapped" and name == "tasks.json":
                    j.db.execute("UPDATE objects SET body=x'ee' WHERE id=?", (h,))
                    j.db.commit()

            with self.assertRaisesRegex(Stop, "Damaged"):
                apply_plan(j, q, {}, preview(j, q)["approval"], mutate)
            self.assertIn(b"East Hall", (root / j.pending["stages"]["plan.md"]).read_bytes())

    def test_tightened_permissions(self):
        root, store, q = self.simple()
        file = root / "plan.md"
        file.chmod(0o644)
        info = self.interrupt(root, store, q, "staged")
        file.chmod(0o600)
        with Journal(store) as j:
            with self.assertRaises(Stop):
                j.resolve(info["id"], "finish", info["choices"]["finish"]["approval"])
            fresh = j.inspect_pending()
            j.resolve(info["id"], "finish", fresh["choices"]["finish"]["approval"])
            self.assertEqual(stat.S_IMODE(file.stat().st_mode), 0o600)

    def test_reinspect_after_state_drift(self):
        root, store, q = self.simple()
        info = self.interrupt(root, store, q, "swapped")
        with Journal(store) as j:
            old = info["choices"]["reverse"]
            self.assertEqual(len(old["changes"]), 1)
            (root / "tasks.json").write_bytes(j.blob(j.pending["after"]["tasks.json"]))
            with self.assertRaises(Stop):
                j.resolve(info["id"], "reverse", old["approval"])
            new = j.inspect_pending()["choices"]["reverse"]
            self.assertEqual(len(new["changes"]), 2)
            j.resolve(info["id"], "reverse", new["approval"])
            self.assertIsNone(j.pending)
            j.verify_current()

    def test_stage_inspection_first(self):
        root, store, q = self.simple()
        info = self.interrupt(root, store, q, "swapped")
        with Journal(store) as j:
            bad = root / j.pending["stages"]["plan.md"]
            bad.write_bytes(b"Independent late edit")
            with self.assertRaises(Stop):
                j.resolve(info["id"], "finish", info["choices"]["finish"]["approval"])
            fresh = j.inspect_pending()
            self.assertEqual(fresh["files"]["tasks.json"], "before")
            self.assertEqual(list(fresh["choices"]), ["preserve"])
            kept = j.resolve(info["id"], "preserve", fresh["choices"]["preserve"]["approval"])
            self.assertEqual((root / kept["copies"]["plan.md"]).read_bytes(), b"Independent late edit")
            confirm = j.inspect_pending()["choices"]["finish"]["approval"]
            r = j.resolve(info["id"], "finish", confirm)
            self.assertTrue(verify(receipt(j, r["id"], True))["checked"])

    def test_intervening_edit_held(self):
        root, store, q = self.simple()
        info = self.interrupt(root, store, q, "swapped")
        with Journal(store) as j:
            path = root / "tasks.json"
            path.write_text('{"room":"Terrace","staff":42}')
            with self.assertRaises(Stop):
                j.resolve(info["id"], "finish", info["choices"]["finish"]["approval"])
            current = j.inspect_pending()
            self.assertEqual(set(current["choices"]), {"accept"})
            j.resolve(info["id"], "accept", current["choices"]["accept"]["approval"])
            self.assertFalse(j.pending)
            self.assertEqual(j.verify_current()["tasks.json"].fields["/staff"], 42)
            self.assertEqual(j.snapshots[-1]["interrupted"], info["id"])


class Boundaries(unittest.TestCase):
    def test_no_dynamic_opaque_input(self):
        formula = op("opaque", ref("guests"), ref("guests"), 7)
        trace = {
            "schema": "unwind.trace/1",
            "events": [
                {"id": "guests", "observed": 81},
                {"id": "n", "observed": 7, "expr": formula, "slot": "reply"},
            ],
        }
        with self.assertRaisesRegex(Stop, "opaque"):
            solve(trace, {"guests": 18})
        with self.assertRaisesRegex(ValueError, "opaque"):
            interpret(formula, {"guests": 18}, {})
        trace["events"][1]["expr"] = op("opaque", ref("guests"), 81, 7)
        self.assertTrue(solve(trace, {"guests": 18})["outcomes"][0]["choices"][0]["blocked"])

    def test_wrong_text_anchor(self):
        for old, later, new in [
            ("Guests: 81", "Guests: 42, candles: 81", "Guests: 18"),
            ("81", "Candles: 81", "18"),
            ("81 guests", "181 guests", "18 guests"),
            ("81 guests", "81 guests, 81 guests", "18 guests"),
        ]:
            self.assertIs(splice(old, later, new), BAD)
            self.assertIs(transplant(old, later, new), UNKNOWN)


class ReceiptChecks(Local):
    def test_preserved_claim_needs_actual_source(self):
        from unwind.journal import seal

        _root, store, q = self.simple()
        with Journal(store) as j:
            r = apply_plan(j, q, {}, preview(j, q)["approval"])
            data = receipt(j, r["id"], True)
            prep, done = data["prepare"], data["commit"]
            plan = prep["plan"]
            kept = next(x for x in plan["kept"] if x["field"] == "/staff")
            kept["value"] = 18
            next(e for e in reversed(plan["proof"]["model"]["events"]) if e.get("field") == "/staff")[
                "observed"
            ] = 18
            done["approval"] = prep["approval"] = seal(plan)
            done["parent"] = seal(prep)
            data["digest"] = seal(done)
            with self.assertRaisesRegex(ValueError, "preserved values differ"):
                verify(data)

    def test_decline_individual_copy_with_conflicting_json(self):
        from unwind.alignment import discover

        root = self.base / "files"
        root.mkdir()
        (root / "Roster.csv").write_text("Name,Code,Route\nAlice,A01,Red\nBob,B01,Blue\n")
        (root / "Index.csv").write_text("Code,Route\nA01,Blue\nB01,Red\n")
        (root / "Caution.json").write_text('{"record":{"owner":"Bob","backup":"Alice","code":"A01"}}')
        (root / "Notes.md").write_text("Quoted: Alice used A01 in a draft.\n")
        (root / "Update.md").write_text("Alice: A01\n")
        with Journal(self.base / "db", root, create=True) as j:
            j.capture("After")
            request = discover(j.verify_current())[0]
            p = preview(j, request)
            info = p["alignment"]
            self.assertEqual(len(info["links"]), 2)
            self.assertIn("Caution.json", [r["path"] for r in info["unpaired"]])
            request["exclude"] = [r["id"] for r in info["links"] if r["path"] == "Notes.md"]
            p = preview(j, request)
            self.assertEqual(len(p["alignment"]["deferred"]), 1)
            self.assertEqual(set(p["writes"]), {"Roster.csv", "Update.md"})
            r = apply_plan(j, request, {}, p["approval"])
            self.assertIn("A01", (root / "Notes.md").read_text())
            self.assertIn("B01", (root / "Update.md").read_text())
            verify(receipt(j, r["id"], True))
