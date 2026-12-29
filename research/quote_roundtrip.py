"""Independent authoring and acceptance for first-use quote recovery.

Two fresh readers supplied the wording, prices, layout and answer keys after
the first implementation had been frozen. Only the authoring libraries and
standard library create the examples. The evaluator retains the expected
outputs. No edit history, file roles, formulas outside the workbook, or
expected answers travel to the importer.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import docx
import openpyxl

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
BRASS = "I accidentally changed the brass label count from 32 to 48 on the quote. We only need 32."
LIGHT = "I mistakenly changed the quote to 24 lanterns on Wednesday. We need 20."


def brass_text(q, s, d, t, place, extra):
    quote = f"""Pineglass Museum
Engraved brass exhibit labels
Quantity: {q}
Unit price: $75
Subtotal: ${s}
Discount: ${d}
Total: ${t}
Collection: {place}
Please give 48 hours' notice.
"""
    draft = f"""Subject: Exhibit labels for Pineglass
Hi Eli,
Your {q} engraved brass labels come to ${t} after a discount of ${d}. Collect from the {place} with 48 hours' notice.{extra}
Thanks,
Mara
"""
    return quote, draft


CLIPS = " I've reserved 48 clips for installation."


def brass(path):
    for folder, q, s, d, t, place, extra in [
        ("01", 32, 2400, 0, 2400, "front desk", ""),
        ("02", 48, 3600, 0, 3600, "front desk", ""),
        ("03", 48, 3600, 450, 3150, "loading bay", CLIPS),
    ]:
        root = path / folder
        root.mkdir(parents=True)
        quote, draft = brass_text(q, s, d, t, place, extra)
        (root / "Quote.txt").write_text(quote)
        (root / "Draft.txt").write_text(draft)
        book = openpyxl.Workbook()
        page = book.active
        page.title = "Labels"
        for label, value in zip(
            ["Quantity", "Unit price", "Subtotal", "Discount", "Total"], [q, 75, s, d, t], strict=True
        ):
            page.append([label, value])
        book.save(root / "Pricing.xlsx")
        book.close()
    return [path / k for k in ("01", "02", "03")]


def light_text(count, gross, saving, rate, due, time, note):
    body = f"""Willow Hall • Lantern hire
{count} lanterns at $50.00 each
Hire charge ${gross:,.2f}
Courtesy reduction ${saving:,.2f} ({rate}%)
Balance ${due:,.2f}
Payment within 24 days."""
    extra = "I pencilled in 24 cases for the van.\n" if note else ""
    draft = f"""Hi Bea,
The {count} lanterns come to ${due:,.2f} after a ${saving:,.2f} reduction.
Delivery is at {time} pm.
{extra}Cheers,
Jo
"""
    return body, draft


def lights(path):
    for folder, q, g, d, rate, due, time in [
        ("Monday", 18, 900, 0, 0, 900, 4),
        ("Wednesday", 24, 1200, 0, 0, 1200, 4),
        ("Friday", 24, 1200, 120, 10, 1080, 5),
    ]:
        root = path / folder
        root.mkdir(parents=True)
        body, draft = light_text(q, g, d, rate, due, time, folder == "Friday")
        word = docx.Document()
        for n, line in enumerate(body.splitlines()):
            word.add_paragraph().add_run(line).bold = n == 0
        word.save(root / "Lantern hire.docx")
        (root / "Reply.txt").write_text(draft)
        book = openpyxl.Workbook()
        page = book.active
        page.title = "Hire"
        for k, (label, value) in enumerate(
            zip(
                ["Lanterns", "Each", "Hire charge", "Courtesy reduction", "Reduction rate", "Balance"],
                [q, 50, "=B1*B2", d, "=B4/B3", "=B3-B4"],
                strict=True,
            ),
            1,
        ):
            page.append([label, value])
            page[f"B{k}"].number_format = "0" if k == 1 else "0%" if k == 5 else '"$"#,##0.00'
        book.save(root / "Costs.xlsx")
        book.close()
    return [path / k for k in ("Monday", "Wednesday", "Friday")]


def originals(files):
    return {p: p.read_bytes() for d in files for p in d.iterdir()}


def selected(files):
    return {p.name: p.read_bytes() for p in files[-1].iterdir()}


def connect(base, dirs):
    from unwind.service import dispatch

    return dispatch(
        base, {"cmd": "connect", "root": str(dirs[-1]), "earlier": [str(d) for d in dirs[:-1]]}
    )


def check_brass(root, mode):
    cut, total = (450, 1950) if mode == "fixed" else (300, 2100)
    quote, draft = brass_text(32, 2400, cut, total, "loading bay", CLIPS)
    assert (root / "Quote.txt").read_text() == quote
    assert (root / "Draft.txt").read_text() == draft
    wb = openpyxl.load_workbook(root / "Pricing.xlsx", data_only=True)
    assert list(wb["Labels"].values) == [
        ("Quantity", 32),
        ("Unit price", 75),
        ("Subtotal", 2400),
        ("Discount", cut),
        ("Total", total),
    ]
    wb.close()
    return total


def check_lights(root, mode):
    cut, rate, total = (120, 12, 880) if mode == "fixed" else (100, 10, 900)
    body, draft = light_text(20, 1000, cut, rate, total, 5, True)
    w = docx.Document(root / "Lantern hire.docx")
    assert [p.text for p in w.paragraphs] == body.splitlines()
    assert w.paragraphs[0].runs[0].bold
    assert (root / "Reply.txt").read_text() == draft
    for formulas in (True, False):
        wb = openpyxl.load_workbook(root / "Costs.xlsx", data_only=not formulas)
        page = wb["Hire"]
        assert [c.value for c in page["B"]] == (
            [20, 50, "=B1*B2", cut, "=B4/B3", "=B3-B4"]
            if formulas
            else [20, 50, 1000, cut, rate / 100, total]
        )
        assert page["B5"].number_format == "0%" and page["B6"].number_format == '"$"#,##0.00'
        wb.close()
    return total


def assess(base, author, query, mode, reader, independent):
    # No imports of the engine until all prior files have been written.
    dirs = author(base)
    initial = originals(dirs)
    current = dirs[-1]
    earlier = originals(dirs[:-1])
    state = connect(base / "store", dirs)
    assert len(state["history"]) == 3 and not state["skipped"] and len(state["documents"]) == 3
    from unwind import Stop
    from unwind.service import dispatch

    def request(cmd, **args):
        return dispatch(base / "store", {"workspace": state["id"], "cmd": cmd, **args})

    found = request("find", query=query)["suggestion"]
    spec = found["request"]
    assert spec["kind"] == "quote", spec
    preview = request("preview", request=spec)
    q = preview["question"]
    assert q["key"] == "quote.terms" and not preview["ready"] and not preview["approval"]
    answer = {q["key"]: ["fixed", "rate"].index(mode)}
    p = request("preview", request=spec, answers=answer)
    assert p["ready"] and p["question"] is None and len(p["writes"]) == 3, p["errors"]
    assert p["quote"]["policy"] == mode
    assert any(t["status"] == "uncertain" for t in p["quote"]["held"])
    assert originals(dirs) == initial
    # Make a real post-preview edit. Stale authorization must not overwrite it.
    letter = next(x for x in current.iterdir() if x.name.startswith(("Reply", "Draft")))
    letter.write_bytes(initial[letter] + b"New independent line\n")
    pending = originals(dirs)
    try:
        request("apply", request=spec, answers=answer, approval=p["approval"])
    except Stop:
        assert originals(dirs) == pending
    else:
        raise AssertionError("Accepted an obsolete approval")
    letter.write_bytes(initial[letter])
    assert originals(dirs) == initial
    confirmed = request("preview", request=spec, answers=answer)
    assert confirmed["approval"] == p["approval"]
    result = request("apply", request=spec, answers=answer, approval=p["approval"])
    assert originals(dirs[:-1]) == earlier
    total = reader(current, mode)
    assert p["quote"]["result"]["total"] == total * 100
    exported = request("export", id=result["id"])
    path = base / "evidence.json"
    path.write_text(json.dumps(exported))
    check = json.loads(
        subprocess.check_output(
            [sys.executable, "-IB", ROOT / "verify_receipt.py", path, "--expect", result["digest"]]
        )
    )
    assert check["checked"] and check["quote"]["total_cents"] == total * 100
    reverse = {"kind": "reverse", "id": result["id"]}
    undo = request("preview", request=reverse)
    assert undo["ready"], undo["errors"]
    request("apply", request=reverse, answers={}, approval=undo["approval"])
    assert originals(dirs) == initial
    return {
        "case": author.__name__,
        "policy": mode,
        "reviewer_choice": independent,
        "visible_total": total,
        "questions": 1,
        "files": check["files"],
        "edits": check["changes"],
        "stale_approval_rejected": True,
        "whole_documents_match": True,
        "independent_receipt_check": True,
        "older_files_unchanged": True,
        "byte_exact_reversal": True,
    }


def run():
    base = ROOT / ".work"
    base.mkdir(exist_ok=True)
    root = Path(tempfile.mkdtemp(dir=base, prefix="quote-office-"))
    print(root, flush=True)
    results = []
    for author, query, reader, pick in [
        (brass, BRASS, check_brass, "fixed"),
        (lights, LIGHT, check_lights, "rate"),
    ]:
        for mode in ("fixed", "rate"):
            report = assess(
                root / (author.__name__ + "-" + mode), author, query, mode, reader, pick == mode
            )
            print(report, flush=True)
            results.append(report)
    data = {
        "scope": "Two fictional examples authored by separate fresh-context reviewers from a brief. The first frozen implementation handled neither. Both were used to correct the code before these checks.",
        "first_attempt": [
            "Did not distinguish the account of a past change from the requested quantity.",
            "Skipped a workbook ratio and missed a target quantity expressed in a separate sentence.",
        ],
        "input": "Three ordered folders per example, created with python-docx, openpyxl and plain text. No operation history.",
        "readers": [
            "python-docx " + docx.__version__,
            "openpyxl " + openpyxl.__version__,
            "standalone verifier",
        ],
        "runs": results,
    }
    path = ROOT / "evidence/quotes.json"
    path.write_text(json.dumps(data, indent=2) + "\n")
    for f in root.rglob("*"):
        if f.is_file():
            f.unlink()


if __name__ == "__main__":
    os.umask(0o077)
    run()
