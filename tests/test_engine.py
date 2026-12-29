import base64
import json
import os
import sqlite3
import stat
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import verify_receipt as independent
from unwind import Stop
from unwind.causal import BAD, op, ref, solve, splice, var
from unwind.documents import parse
from unwind.examples import DOC, EMAIL, FLOWERS, MEMORY, MONEY, PLAN, create_demo, edits
from unwind.journal import Journal, digest, seal, slot
from unwind.planner import apply_plan, binary, catalog, make_plan, preview, receipt

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / ".work"
WORK.mkdir(exist_ok=True)


class Local(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(dir=WORK, prefix="checks-"))

    def tearDown(self):
        for path in sorted(self.base.rglob("*"), key=lambda p: -len(p.parts)):
            if path.is_file() or path.is_symlink():
                path.unlink()
            elif path.is_dir():
                try:
                    path.rmdir()
                except PermissionError:
                    pass
        try:
            self.base.rmdir()
        except PermissionError:
            pass

    def simple(self):
        folder = self.base / "files"
        folder.mkdir()
        initial = folder / "plan.md"
        initial.write_text("Venue: West Hall\nNote: hire a musician\n")
        other = folder / "tasks.json"
        other.write_text('{"room": "West Hall", "staff": 3}\n')
        history = self.base / "ledger"
        with Journal(history, folder, create=True) as j:
            j.capture("Initial")
            edits(folder, "plan.md", {"Venue": "East Hall"})
            j.capture("Wrong venue")
            key = j.read("plan.md", "Venue")
            edits(folder, "tasks.json", {"/room": "East Hall"})
            j.capture("Update setup", "Agent", expressions={slot("tasks.json", "/room"): ref(key)})
            edits(folder, "tasks.json", {"/staff": 4})
            j.capture("Another volunteer")
        return folder, history, {"event": key}

    def open_sample(self, kind):
        return Journal(create_demo(self.base / kind, kind))


class Transactions(Local):
    def test_sealed_approval_and_reversal(self):
        folder, store, q = self.simple()
        with Journal(store) as j:
            before = j.current
            head = j.head
            p = preview(j, q)
            self.assertEqual(j.head, head)
            self.assertTrue(p["ready"])
            self.assertEqual(len(p["changes"]), 2)
            for approval in [None, p["approval"][:16], "f" * 64]:
                with self.assertRaises(Stop):
                    apply_plan(j, q, {}, approval)
            self.assertEqual(j.head, head)
            self.assertEqual(j.current, before)
            r = apply_plan(j, q, {}, p["approval"])
            self.assertEqual(
                json.loads((folder / "tasks.json").read_bytes()), {"staff": 4, "room": "West Hall"}
            )
            with self.assertRaises(Stop):
                apply_plan(j, q, {}, p["approval"])
            self.assertFalse(j.pending)
            self.assertTrue(independent.verify(receipt(j, r["id"], True), seal(r))["checked"])
        with Journal(store) as j:
            reverse = {"kind": "reverse", "id": r["id"]}
            undone = apply_plan(j, reverse, {}, preview(j, reverse)["approval"])
            self.assertEqual(j.current, before)
            self.assertTrue(independent.verify(receipt(j, undone["id"], True))["checked"])
            j.verify_current()

    def test_stale_preview_new_file_edit_and_history(self):
        folder, store, q = self.simple()
        with Journal(store) as j:
            p = preview(j, q)
            third = folder / "extra.md"
            third.write_text("Another document")
            with self.assertRaises(Stop):
                apply_plan(j, q, {}, p["approval"])
            third.unlink()
            edits(folder, "tasks.json", {"/staff": 99})
            with self.assertRaises(Stop):
                apply_plan(j, q, {}, p["approval"])
            self.assertFalse(j.pending)
            j.capture("Latest")
            with self.assertRaises(Stop):
                apply_plan(j, q, {}, p["approval"])
            self.assertEqual(json.loads((folder / "tasks.json").read_text())["staff"], 99)
            self.assertEqual(len(preview(j, q)["changes"]), 2)

    def test_reverse_after_another_edit(self):
        folder, store, q = self.simple()
        with Journal(store) as j:
            r = apply_plan(j, q, {}, preview(j, q)["approval"])
            edits(folder, "tasks.json", {"/staff": 24})
            edits(folder, "plan.md", {"Venue": "Garden"})
            j.capture("Made a new venue choice and booked more help")
            reverse = {"kind": "reverse", "id": r["id"]}
            p = preview(j, reverse)
            self.assertEqual([(c["path"], c["field"]) for c in p["changes"]], [("tasks.json", "/room")])
            apply_plan(j, reverse, {}, p["approval"])
            self.assertEqual(
                json.loads((folder / "tasks.json").read_bytes()), {"room": "East Hall", "staff": 24}
            )
            self.assertIn("Venue: Garden", (folder / "plan.md").read_text())

    def test_unknown_result(self):
        folder, store, q = self.simple()
        with Journal(store) as j:
            edits(folder, "plan.md", {"Note": "A nondeterministic suggestion"})
            j.capture(
                "Suggested a musician",
                "Agent",
                expressions={
                    slot("plan.md", "Note"): op(
                        "opaque", ref(q["event"]), "East Hall", "A nondeterministic suggestion"
                    )
                },
            )
            p = preview(j, q)
            self.assertIsNone(p["approval"])
            self.assertEqual(len(p["blocked"]), 1)
            key = p["blocked"][0]["id"]
            manual = {**q, "resolve": {key: "Ask the new hall"}}
            p = preview(j, manual)
            self.assertTrue(p["ready"])
            self.assertEqual(len(p["changes"]), 3)
            apply_plan(j, manual, {}, p["approval"])

    def test_invalid_claim_no_history_insert(self):
        _folder, store, _q = self.simple()
        with Journal(store) as j:
            head = j.head
            with self.assertRaisesRegex(Stop, "Conflicting"):
                j.capture("Incorrect calculation", expressions={slot("tasks.json", "/staff"): 16})
            self.assertEqual(head, j.head)
            self.assertIsNone(j.capture("Nothing new"))
            self.assertEqual(head, j.head)

    def test_tamper(self):
        _folder, store, _q = self.simple()
        with Journal(store) as j:
            j.db.execute("UPDATE objects SET body=x'11' WHERE id=?", (j.current["plan.md"],))
            j.db.commit()
            with self.assertRaisesRegex(Stop, "(?i)damaged"):
                j.verify()
        with closing(sqlite3.connect(store / "history.sqlite")) as db, db:
            db.execute("UPDATE events SET digest=? WHERE seq=2", ("f" * 64,))
        with self.assertRaisesRegex(Stop, "chain"):
            Journal(store)

    def test_guard_document_links(self):
        folder, store, q = self.simple()
        original = folder / "plan.md"
        target = self.base / "outside.md"
        target.write_bytes(original.read_bytes())
        with Journal(store) as j:
            p = preview(j, q)
            original.unlink()
            original.symlink_to(target)
            with self.assertRaises(Stop):
                apply_plan(j, q, {}, p["approval"])
            self.assertIn("East Hall", target.read_text())
            original.unlink()
            os.link(target, original)
            with self.assertRaises(Stop):
                apply_plan(j, q, {}, p["approval"])
            self.assertIn("East Hall", target.read_text())

    def test_changed_identity_blocks(self):
        _folder, store, _q = self.simple()
        with Journal(store) as j:
            record = j.log[0]
            self.assertEqual(j.folder.identity, record["identity"])
            with self.assertRaises(BlockingIOError):
                Journal(store)
        foreign = self.base / "other"
        foreign.mkdir()
        with self.assertRaises(Stop):
            Journal(store, foreign)

    def test_hidden_private_files_and_permissions(self):
        folder, store, q = self.simple()
        # Dotfiles are excluded even when their extension is normally supported.
        (folder / ".private.md").write_text("private")
        other = folder / "tasks.json"
        other.chmod(0o600)
        with Journal(store) as j:
            p = preview(j, q)
            self.assertEqual(p["fileCount"], 2)
            apply_plan(j, q, {}, p["approval"])
            self.assertEqual(stat.S_IMODE(other.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE((store / "history.sqlite").stat().st_mode), 0o600)
            self.assertEqual((folder / ".private.md").read_text(), "private")

    def test_mutation_between_writes_is_held(self):
        folder, store, q = self.simple()

        def edit(step, name):
            if step == "swapped" and name == "plan.md":
                edits(folder, "tasks.json", {"/staff": 19})

        with Journal(store) as j:
            with self.assertRaises(Stop):
                apply_plan(j, q, {}, preview(j, q)["approval"], edit)
            inspect = j.inspect_pending()
            self.assertEqual(inspect["files"], {"plan.md": "after", "tasks.json": "changed"})
            for action in ("finish", "reverse"):
                with self.assertRaises(Stop):
                    j.resolve(inspect["id"], action)
            self.assertEqual(json.loads((folder / "tasks.json").read_text())["staff"], 19)

    def test_resolve_stops_on_unknown_copy(self):
        folder, store, q = self.simple()

        def interrupt(step, name):
            if step == "staged":
                raise InterruptedError()

        with Journal(store) as j:
            with self.assertRaises(InterruptedError):
                apply_plan(j, q, {}, preview(j, q)["approval"], interrupt)
            path = folder / next(iter(j.pending["stages"].values()))
            path.write_bytes(b"Separate edit")
            with self.assertRaises(Stop):
                j.resolve(j.pending["id"], "finish")
            self.assertEqual(path.read_bytes(), b"Separate edit")

    def test_manual_repair_in_unrecorded_files(self):
        folder = self.base / "new"
        folder.mkdir()
        (folder / "grocery.md").write_text("Cakes: 31\n")
        (folder / "draft.txt").write_text("Please send 31 cakes.\n")
        (folder / "notes.json").write_text('{"wrong":"31", "unrelated": 310}')
        with Journal(self.base / "history", folder, create=True) as j:
            j.capture("Folder")
            q = {"kind": "fix", "event": j.read("grocery.md", "Cakes"), "value": "13"}
            p = preview(j, q)
            self.assertEqual(p["question"]["worst"], 2)
            answers = {}
            while p["question"]:
                k = p["question"]["key"]
                answers[k] = 0 if "draft.txt" in p["question"]["question"] else 1
                p = preview(j, q, answers)
            self.assertTrue(p["ready"])
            r = apply_plan(j, q, answers, p["approval"])
            self.assertEqual((folder / "draft.txt").read_text(), "Please send 13 cakes.\n")
            self.assertEqual(json.loads((folder / "notes.json").read_bytes())["wrong"], "31")
            self.assertTrue(independent.verify(receipt(j, r["id"], True))["checked"])


class Examples(Local):
    def test_dinner(self):
        with self.open_sample("dinner") as j:
            q = {"event": catalog(j, "Fix the attendance for Mom’s birthday")[0]["id"]}
            p = preview(j, q)
            self.assertEqual(
                (p["worlds"], p["question"]["worst"], p["question"]["classes"]), ("4", 1, 2)
            )
            self.assertEqual(p["forced"], {"rate": "28 dollars per guest"})
            self.assertEqual(p["external"][0]["status"], "sent")
            for i in (0, 1):
                plan, replacements = make_plan(j, q, {"flowers": i})
                self.assertEqual(len(plan["changes"]), 14 if i == 0 else 12)
                self.assertEqual(len(replacements), 7 if i == 0 else 6)
                money = parse(MONEY, replacements[MONEY]).fields
                self.assertEqual(money["sheet1!B6"], 18 * 28 + 100 + (3 if i == 0 else 11) * 15 + 96)
                self.assertIn(
                    "A candlelit dinner for 18 in the Garden room. Come hungry!",
                    parse(DOC, replacements[DOC]).fields.values(),
                )
                self.assertIn(
                    "One nut-free dessert, please.", parse(EMAIL, replacements[EMAIL]).fields.values()
                )
                self.assertEqual(
                    parse(MEMORY, replacements[MEMORY]).fields["/van"], "Sam is driving instead"
                )
                if i == 0:
                    self.assertEqual(
                        parse(FLOWERS, replacements[FLOWERS]).fields["Candles / Quantity"], "81"
                    )

    def test_moving(self):
        with self.open_sample("moving") as j:
            q = {"event": catalog(j, "key pickup")[0]["id"]}
            p = preview(j, q)
            self.assertEqual(p["external"][0]["status"], "unknown")
            self.assertIsNone(p["question"])
            result = apply_plan(j, q, {}, p["approval"])
            self.assertEqual(
                j.verify_current()["Tasks.json"].fields,
                {"/boxes": 27, "/van": "2027-05-20", "/clean": "2027-06-04"},
            )
            self.assertTrue(independent.verify(receipt(j, result["id"], True))["checked"])

    def test_agent_mistake_with_and_without_human_typo(self):
        with self.open_sample("seating") as j:
            q = {"event": j.read(PLAN, "Guests")}
            p = preview(j, q)
            conflict = p["conflicts"][0]
            self.assertEqual((conflict["actual"], conflict["expected"]), (8, 11))
            for i, tables in enumerate([3, 8]):
                answers = {p["question"]["key"]: i}
                plan, files = make_plan(j, q, answers)
                if plan["question"]:
                    answers[plan["question"]["key"]] = 0
                    plan, files = make_plan(j, q, answers)
                self.assertTrue(plan["ready"])
                self.assertEqual(parse(MEMORY, files[MEMORY]).fields["/tables"], tables)
            req = {"kind": "fix", "event": j.read(MEMORY, "/tables"), "value": 11}
            pending = preview(j, req)
            p, files = make_plan(j, req, {pending["question"]["key"]: 0})
            self.assertTrue(p["ready"])
            self.assertEqual(parse(MEMORY, files[MEMORY]).fields["/guests"], 81)
            self.assertEqual(parse(MONEY, files[MONEY]).fields["sheet1!B3"], 88)

    def test_forged_extra_edit_with_recomputed_hashes(self):
        with self.open_sample("dinner") as j:
            q = {"event": j.read(PLAN, "Guests")}
            a = {"flowers": 0}
            result = apply_plan(j, q, a, preview(j, q, a)["approval"])
            r = receipt(j, result["id"], True)
            pinned = r["digest"]
            self.assertTrue(independent.verify(r, pinned)["externally_pinned"])
            prep, done = r["prepare"], r["commit"]
            plan = prep["plan"]
            bad = base64.b64decode(r["objects"][plan["writes"][PLAN]]).replace(b"Pistachio", b"Almond")
            h = digest(bad)
            r["objects"][h] = base64.b64encode(bad).decode()
            done["files"][PLAN] = prep["after"][PLAN] = plan["writes"][PLAN] = h
            prep["approval"] = done["approval"] = seal(plan)
            done["parent"] = seal(prep)
            r["digest"] = seal(done)
            with self.assertRaisesRegex(ValueError, "digest"):
                independent.verify(r, pinned)
            with self.assertRaisesRegex(ValueError, "unannounced"):
                independent.verify(r)


class Models(unittest.TestCase):
    def test_inconsistent_claims(self):
        m = {
            "schema": "unwind.trace/1",
            "variables": {"x": binary("Which?", "A", "B")},
            "events": [
                {"id": "on", "observed": True, "expr": var("x")},
                {"id": "off", "observed": False, "expr": var("x")},
                {"id": "ignore", "observed": 4},
            ],
        }
        with self.assertRaisesRegex(Stop, "on, off"):
            solve(m, {"ignore": 1})

    def test_adaptive_second_question(self):
        variables = {i: binary(i + "?", "A", "B") for i in "abcd"}
        m = {
            "schema": "unwind.trace/1",
            "variables": variables,
            "events": [
                {"id": "source", "observed": False},
                {
                    "id": "human",
                    "slot": "s",
                    "observed": True,
                    "expr": op("if", ref("source"), op("if", var("b"), var("a"), var("c")), True),
                },
                {
                    "id": "later",
                    "slot": "z",
                    "observed": True,
                    "expr": op("if", ref("source"), var("d"), True),
                },
                {"id": "now", "slot": "z", "observed": False},
            ],
        }
        q = solve(m, {"source": True})["question"]
        self.assertEqual((q["worst"], q["key"], q["classes"]), (2, "b", 2))
        q = solve(m, {"source": True}, {"b": 1})["question"]
        self.assertEqual(q["key"], "c")
        self.assertIsNone(solve(m, {"source": True}, {"b": 1, "c": 1})["question"])

    def test_factorized_connector(self):
        varlist = {i: binary(i + "?", "A", "B") for i in "abcd"}
        m = {
            "schema": "unwind.trace/1",
            "variables": varlist,
            "events": [
                {"id": "a", "observed": False},
                {"id": "b", "observed": True, "expr": op("eq", var("a"), var("b"))},
                {"id": "c", "observed": True, "expr": op("eq", var("c"), var("d"))},
                {
                    "id": "out1",
                    "slot": "x",
                    "observed": 1,
                    "expr": op("if", ref("a"), op("if", var("b"), 2, 3), 1),
                },
                {
                    "id": "out2",
                    "slot": "y",
                    "observed": 1,
                    "expr": op("if", ref("a"), op("if", var("c"), 2, 3), 1),
                },
            ],
        }
        r = solve(m, {"a": True})
        self.assertEqual(
            (r["worlds"], r["question"]["components"], r["question"]["worst"]), ("4", 2, 2)
        )
        r = solve(m, {"a": True}, {"b": 0})
        self.assertEqual(r["forced"], {"a": 0})
        self.assertEqual(r["worlds"], "2")
        for outcome in r["outcomes"]:
            for choice in outcome["choices"]:
                full = {**choice["witness"], "b": 0}
                check = solve(m, {"a": True}, full)
                self.assertIn(outcome["id"], check["affected"])

    def test_suppressed_question_for_equivalent_scenarios(self):
        model = {
            "schema": "unwind.trace/1",
            "variables": {"x": binary("Which?", "Yes", "No")},
            "events": [
                {"id": "n", "observed": 10},
                {"id": "m", "observed": 10, "expr": op("if", var("x"), ref("n"), 10)},
                {"id": "s", "slot": "now", "observed": True, "expr": op("atleast", ref("m"), 3)},
            ],
        }
        r = solve(model, {"n": 8})
        self.assertEqual(r["outcomes"], [])
        self.assertIsNone(r["question"])
        self.assertEqual(r["worlds"], "2")
        self.assertEqual(r["affected"]["m"], "possible")

    def test_overlaps_rejected(self):
        self.assertIs(splice("old", "two old and old", "new"), BAD)
        self.assertIs(splice("red", "blue", "green"), BAD)
        self.assertEqual(splice("18 seats", "Bring 18 seats today", "81 seats"), "Bring 81 seats today")


if __name__ == "__main__":
    unittest.main()
