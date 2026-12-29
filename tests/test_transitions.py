"""Sequences where an equal value can hide a different meaning."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from copy import deepcopy
from io import BytesIO
from zipfile import ZipFile

from tests.test_engine import Local
from tests.test_sheets import workbook
from unwind.agent import observe
from unwind.causal import op, ref
from unwind.journal import Journal, seal
from unwind.planner import apply_plan, binary, consider, preview, receipt
from unwind.recourse import project
from verify_receipt import verify


def proposal(j, writes):
    obs = observe(j)
    return {
        "kind": "proposal",
        "packet": {
            "schema": "unwind.proposal/1",
            "workspace": obs["workspace"],
            "head": obs["head"],
            "actor": "Coordinator",
            "key": "check.1",
            "writes": writes,
        },
    }


def execute(j, req):
    p = preview(j, req)
    assert p["ready"], (p["blocked"], p["errors"], p["question"])
    done = apply_plan(j, req, {}, p["approval"])
    data = receipt(j, done["id"], True)
    assert verify(data, j.head)["checked"]
    return done, data


def pasting(raw):
    out = BytesIO()
    with ZipFile(BytesIO(raw)) as a, ZipFile(out, "w") as b:
        for info in a.infolist():
            data = a.read(info)
            if info.filename.endswith("sheet1.xml"):
                assert b"<f>ROUNDUP" in data
                data = data.replace(b"<f>ROUNDUP(B2/8,0)</f>", b"")
            b.writestr(info, data)
    return out.getvalue()


def cache(raw, id):
    with ZipFile(BytesIO(raw)) as z:
        node = ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
        return node.find(".//{*}c[@r='" + id + "']/{*}v").text


class ChangesOfMeaning(Local):
    def test_formula_pasted_as_a_number(self):
        home = self.base / "books"
        home.mkdir()
        file = home / "List.xlsx"
        file.write_bytes(workbook())
        with Journal(self.base / "db", home, create=True) as j:
            j.capture("Original")
            r, _ = execute(
                j, {"kind": "fix", "event": j.read(file.name, "sheet1!B2"), "value": 18, "infer": False}
            )
            old = j.read(file.name, "sheet1!B3")
            file.write_bytes(pasting(file.read_bytes()))
            j.capture("Freeze the number of tables")
            self.assertNotEqual(old, j.read(file.name, "sheet1!B3"))
            execute(j, {"kind": "reverse", "id": r["id"]})
            data = j.verify_current()[file.name]
            self.assertEqual(data.fields["sheet1!B2"], 81)
            self.assertEqual(data.fields["sheet1!B3"], 3)
            self.assertEqual(data.fields["sheet1!B5"], 45)
            self.assertNotIn("sheet1!B3", data.formulas)

    def test_same_rounded_result_stays_live(self):
        home = self.base / "books"
        home.mkdir()
        file = home / "List.xlsx"
        raw = workbook()
        file.write_bytes(raw)
        with Journal(self.base / "db", home, create=True) as j:
            j.capture("First")
            r, _ = execute(
                j, {"kind": "fix", "event": j.read(file.name, "sheet1!B2"), "value": 82, "infer": False}
            )
            self.assertEqual(cache(file.read_bytes(), "B3"), "11")
            execute(j, {"kind": "reverse", "id": r["id"]})
            self.assertEqual(file.read_bytes(), raw)
            execute(
                j, {"kind": "fix", "event": j.read(file.name, "sheet1!B2"), "value": 18, "infer": False}
            )
            self.assertEqual(cache(file.read_bytes(), "B3"), "3")

    def test_reverse_restores_earlier_reader(self):
        _, store, _ = self.simple()
        with Journal(store) as j:
            req = proposal(
                j, [{"target": j.read("plan.md", "Venue"), "expr": "New Hall", "proposed": "New Hall"}]
            )
            r, _ = execute(j, req)
            self.assertEqual(j.verify_current()["tasks.json"].fields["/room"], "East Hall")
            execute(j, {"kind": "reverse", "id": r["id"]})
            p = preview(
                j,
                {"kind": "fix", "event": j.read("plan.md", "Venue"), "value": "Studio", "infer": False},
            )
            self.assertIn("tasks.json", p["writes"])

    def test_equal_calculation_retains_its_condition(self):
        _, store, _ = self.simple()
        with Journal(store) as j:
            task = j.read("tasks.json", "/room")
            staff = j.read("tasks.json", "/staff")
            req = proposal(
                j,
                [
                    {"target": j.read("plan.md", "Note"), "expr": "New note", "proposed": "New note"},
                    {
                        "target": task,
                        "expr": ref(j.read("plan.md", "Venue")),
                        "proposed": "East Hall",
                        "when": op("eq", ref(staff), 4),
                    },
                ],
            )
            r, _ = execute(j, req)
            self.assertNotEqual(j.read("tasks.json", "/room"), task)
            other = {"kind": "fix", "event": staff, "value": 2, "infer": False}
            self.assertFalse(preview(j, other)["ready"])
            execute(j, {"kind": "reverse", "id": r["id"]})
            self.assertTrue(preview(j, other)["ready"])

    def test_receipt_completeness(self):
        _, store, _ = self.simple()
        with Journal(store) as j:
            req = proposal(
                j, [{"target": j.read("plan.md", "Venue"), "expr": "New Hall", "proposed": "New Hall"}]
            )
            _, data = execute(j, req)
            damaged = deepcopy(data)
            damaged["commit"]["lineage"].pop()
            damaged["digest"] = seal(damaged["commit"])
            with self.assertRaises(ValueError):
                verify(damaged)

    def test_no_work_is_a_valid_decision(self):
        history = {
            "schema": "unwind.trace/1",
            "variables": {"u": binary("Use x?", "Yes", "No")},
            "events": [
                {"id": "x", "slot": "x", "observed": 0},
                {"id": "y", "slot": "y", "expr": op("if", {"var": "u"}, ref("x"), 0), "observed": 0},
                {"id": "later", "slot": "x", "observed": 7},
            ],
        }
        spec = {"schema": "unwind.flex/1", "levers": []}
        report = project(history, {"x": 1}, spec)
        self.assertEqual(report["worldsWithoutRemedy"], 0)
        self.assertEqual(report["frontier"][0]["questions"], 1)
        self.assertFalse(report["frontier"][0]["tree"]["branches"][1]["next"]["changes"])
        for i in range(150):
            history["variables"][f"noise{i}"] = binary("?", "a", "b")
        limited = project(history, {"x": 1}, {**spec, "limits": [{"event": "y", "equals": 0}]})
        self.assertEqual(limited["rowsWithoutRemedy"], 1)
        self.assertEqual(int(limited["worldsWithoutRemedy"]), 2**150)
        self.assertEqual(int(limited["population"]), 2**151)

    def test_no_question_no_changes_no_authority(self):
        _, store, q = self.simple()
        with Journal(store) as j:
            (j.folder.path / "plan.md").write_text("Venue: Office\nNote: hire a musician\n")
            (j.folder.path / "tasks.json").write_text('{"room":"Studio","staff":4}\n')
            j.capture("Later choices")
            r = consider(j, {**q, "infer": False}, {"schema": "unwind.flex/1", "levers": []})
            self.assertEqual(r["frontier"][0]["tree"]["changes"], {})
            self.assertIsNone(r["noQuestion"])
            self.assertFalse(j.pending)
