from __future__ import annotations

import io
from zipfile import ZipFile

from tests.test_engine import Local
from unwind import Stop
from unwind.documents import parse
from unwind.examples import excel
from unwind.journal import Journal
from unwind.planner import apply_plan, preview, receipt
from verify_receipt import verify


def workbook(count=81, price=15, cache="", formula="ROUNDUP(B2/8,0)"):
    raw = excel(
        [
            ("Final", 210),
            ("Attendance", count),
            ("Tables", 11),
            ("Cost", price),
            ("Total", 165),
            ("Bags", 81),
            ("Hall", 210),
        ]
    )
    data = io.BytesIO()
    with ZipFile(io.BytesIO(raw)) as prev, ZipFile(data, "w") as output:
        for m in prev.infolist():
            b = prev.read(m)
            if m.filename.endswith("sheet1.xml"):
                for name, old, expression, value in [
                    ("B1", 210, "B5+45", ""),
                    ("B3", 11, formula, cache),
                    ("B5", 165, "$B$3*B4", ""),
                    ("B7", 210, "SUM(B4:B6)", ""),
                ]:
                    start = f'<c r="{name}" t="n">'
                    b = b.replace(
                        (start + f"<v>{old}</v>").encode(),
                        (start + f"<f>{expression}</f><v>{value}</v>").encode(),
                    )
            output.writestr(m, b)
    return data.getvalue()


class Workbooks(Local):
    def test_live_rules_and_exact_reversal(self):
        home = self.base / "club"
        home.mkdir()
        f = home / "Estimate.xlsx"
        original = workbook(cache="11")
        f.write_bytes(original)
        with Journal(self.base / "ledger", home, create=True) as j:
            j.capture("One copy")
            source = j.read(f.name, "sheet1!B2")
            total = j.read(f.name, "sheet1!B1")
            with self.assertRaises(Stop):
                preview(j, {"kind": "fix", "event": total, "value": 400})
            request = {"kind": "fix", "event": source, "value": 18, "infer": False}
            p = preview(j, request)
            self.assertTrue(p["ready"])
            self.assertEqual(len(p["changes"]), 5)
            d = apply_plan(j, request, {}, p["approval"])
            self.assertEqual(verify(receipt(j, d["id"], True))["changes"], 5)
            data = parse(f.name, f.read_bytes())
            self.assertEqual(data.fields["sheet1!B1"], 90)
            self.assertEqual(data.fields["sheet1!B7"], 141)
            self.assertEqual(data.formulas, parse(f.name, original).formulas)
            later = preview(
                j, {"kind": "fix", "event": j.read(f.name, "sheet1!B2"), "value": 9, "infer": False}
            )
            self.assertEqual(
                next(c["after"] for c in later["changes"] if c["field"] == "sheet1!B1"), 75
            )
            rev = {"kind": "reverse", "id": d["id"]}
            done = apply_plan(j, rev, {}, preview(j, rev)["approval"])
            self.assertTrue(verify(receipt(j, done["id"], True))["checked"])
            self.assertEqual(f.read_bytes(), original)

    def test_formula_uses_later_price(self):
        home = self.base / "club"
        home.mkdir()
        f = home / "Estimate.xlsx"
        f.write_bytes(workbook(count=18))
        with Journal(self.base / "ledger", home, create=True) as j:
            j.capture("First")
            f.write_bytes(workbook())
            j.capture("Incorrect attendance")
            key = j.read(f.name, "sheet1!B2")
            f.write_bytes(workbook(price=20))
            j.capture("Negotiated new price")
            req = {"event": key, "infer": False}
            p = preview(j, req)
            self.assertEqual(next(c["after"] for c in p["changes"] if c["field"] == "sheet1!B5"), 60)
            done = apply_plan(j, req, {}, p["approval"])
            self.assertTrue(verify(receipt(j, done["id"], True))["checked"])

    def test_invalid_cache_or_reference_rejected(self):
        with self.assertRaisesRegex(Stop, "disagrees"):
            parse("a.xlsx", workbook(cache="9"))
        for formula in [
            "B3",
            "B5",
            "ROUNDUP(B2/0,0)",
            "SUM(B2:C2)",
            "A1*2",
            "IF(A1,4,5)",
            "NOW()",
            "XFE1",
            "Another!B2",
            "3.14159",
            "ROUNDUP(B2/2,2)",
        ]:
            with self.subTest(formula=formula), self.assertRaises(Stop):
                parse("a.xlsx", workbook(formula=formula))

    def test_negative_rounds_away_from_zero(self):
        self.assertEqual(parse("a.xlsx", workbook(count=-9)).fields["sheet1!B3"], -2)
