"""Repair a real, uninstrumented XLSX and ask a separate engine to recalculate it."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile

import openpyxl
from openpyxl.styles import Font

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def run(base):
    home = base / "Club"
    home.mkdir()
    path = home / "Estimate.xlsx"
    book = openpyxl.Workbook()
    page = book.active
    page.title = "Workshop"
    page.column_dimensions["A"].width = 29
    page.column_dimensions["B"].width = 16
    page.append(["Field trip", "Quantity"])
    page.append(["Participants", 81])
    page.append(["Tables", "=ROUNDUP($B$2/8,0)"])
    page.append(["Meals", "=B2*23+117"])
    page.append(["Table rental", "=B3*15"])
    page.append(["Total", "=SUM(B4:B5)"])
    page.append(["Other event attendees", 81])
    page.append(["New notes", "Bring a screen."])
    page["B6"].font = Font(bold=True)
    page["B6"].number_format = '"$"#,##0'
    book.save(path)
    book.close()
    original = path.read_bytes()
    with ZipFile(path) as z:
        assert z.read("xl/worksheets/sheet1.xml").count(b"<v></v>") == 4
    # Only after all outside authoring is complete, open UNWIND.
    from unwind.intent import suggest
    from unwind.journal import Journal
    from unwind.planner import apply_plan, preview, receipt
    from verify_receipt import verify

    with Journal(base / "history", home, create=True) as j:
        j.capture("Only surviving copy")
        request = suggest(j, "I put 81 in B2 instead of 18 in Estimate")["request"]
        assert request["event"] == j.read(path.name, "sheet1!B2")
        p = preview(j, request)
        answers = {}
        while p["question"]:
            q = p["question"]
            assert "sheet1!B7" in q["question"]
            answers[q["key"]] = next(o["index"] for o in q["options"] if o["label"].startswith("Keep"))
            p = preview(j, request, answers)
        assert p["ready"] and len(p["changes"]) == 5 and path.read_bytes() == original
        result = apply_plan(j, request, answers, p["approval"])
        proof = verify(receipt(j, result["id"], True), j.head)
        assert proof["checked"]
        values = openpyxl.load_workbook(path, data_only=True)
        cached = [values.active[f"B{r}"].value for r in range(2, 9)]
        assert cached == [18, 3, 531, 45, 576, 81, "Bring a screen."]
        values.close()
        expressions = openpyxl.load_workbook(path, data_only=False)
        sheet = expressions.active
        formulas = [sheet[f"B{r}"].value for r in range(3, 7)]
        assert formulas == ["=ROUNDUP($B$2/8,0)", "=B2*23+117", "=B3*15", "=SUM(B4:B5)"]
        assert sheet["B6"].font.bold and sheet["B6"].number_format == '"$"#,##0'
        assert sheet.title == "Workshop" and sheet.column_dimensions["A"].width == 29
        result_hash = hashlib.sha256(path.read_bytes()).hexdigest()
        # Discard every cache to force the second engine to evaluate the rules.
        fresh = base / "Recalculate.xlsx"
        expressions.save(fresh)
        expressions.close()
        with ZipFile(fresh) as z:
            assert z.read("xl/worksheets/sheet1.xml").count(b"<v></v>") == 4
        profile = (base / "profile").resolve().as_uri()
        cmd = ["soffice", "-env:UserInstallation=" + profile, "--headless"]
        engine = subprocess.check_output([*cmd, "--version"], text=True, timeout=45).strip()
        readback = subprocess.run(
            [
                *cmd,
                "--convert-to",
                "csv:Text - txt - csv (StarCalc):44,34,76,1,,0,false,false",
                "--outdir",
                str(base),
                str(fresh),
            ],
            capture_output=True,
            text=True,
            timeout=120,
        )
        report = base / "Recalculate.csv"
        if readback.returncode or not report.exists():
            raise RuntimeError(readback.stdout + readback.stderr)
        with report.open(newline="", encoding="utf-8-sig") as f:
            table = list(csv.reader(f))
        recalculated = [int(row[1].replace("$", "").replace(",", "")) for row in table[1:7]]
        assert recalculated == cached[:6], (recalculated, cached)
        back = {"kind": "reverse", "id": result["id"]}
        r = apply_plan(j, back, {}, preview(j, back)["approval"])
        assert verify(receipt(j, r["id"], True))["checked"]
        assert path.read_bytes() == original
    return {
        "prior_copies": 0,
        "instrumented_agents": 0,
        "direct_input": "sheet1!B2",
        "other_81_untouched": True,
        "typed_input_correction": [81, 18],
        "inferred_from_saved_formulas": 4,
        "original_caches": "empty",
        "owner_decisions_about_other_mentions": len(answers),
        "independent_reader": "openpyxl " + openpyxl.__version__,
        "cache_values": cached[:6],
        "second_engine": engine,
        "second_engine_after_removing_all_caches": recalculated,
        "unchanged_formulas": formulas,
        "preserved_formatting": True,
        "receipt_checked": True,
        "original_sha256": hashlib.sha256(original).hexdigest(),
        "repaired_sha256": result_hash,
        "byte_exact_reversal": True,
    }


if __name__ == "__main__":
    os.umask(0o077)
    work = ROOT / ".work"
    work.mkdir(exist_ok=True)
    base = Path(tempfile.mkdtemp(dir=work, prefix="formulas-"))
    data = run(base)
    (ROOT / "evidence/formulas.json").write_text(json.dumps(data, indent=2) + "\n")
    print(json.dumps(data, indent=2))
    for item in base.rglob("*"):
        if item.is_file() or item.is_symlink():
            item.unlink()
