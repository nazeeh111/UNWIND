"""Transfer exercises supplied by fresh readers after development on the first two cases.

The authoring code uses office applications' file formats, never UNWIND
recipes. Fictional recipient domains have been moved to .test for distribution.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

import docx
import openpyxl

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
BIRCH = (
    "We ordered 36 trays. I entered 48 by mistake. Correct the quantity and prices everywhere and keep "
    "the discount we agreed afterward. I heard collection might move to Friday but haven’t confirmed."
)
MARLOW = (
    "We ordered 60 mugs, not 72. Keep the unit price and negotiated percentage. "
    "Correct the current quote, workbook and draft."
)


def trays_text(q, gross, discount, total, day, desk, sign):
    return (
        f"""# Birch trays
Quantity: {q}
Unit price: $25
Subtotal: ${gross}
Discount: ${discount}
Total: ${total}
Collection: {day}
Desk: {desk}
""",
        f"""To: Jo <jo@example.test>
Subject: Birch trays

Hi Jo,
{q} trays come to ${total} after a ${discount} discount.
Collect on {day} at desk {desk}.
{sign}
""",
    )


def trays(folder):
    dirs = []
    for name, q, g, d, t, day, desk, sign in [
        ("First", 36, 900, 0, 900, "Monday", 12, "Lee"),
        ("Mistake", 48, 1200, 0, 1200, "Monday", 12, "Lee"),
        ("Latest", 48, 1200, 120, 1080, "Tuesday", 48, "Thanks, Lee"),
    ]:
        root = folder / name
        root.mkdir(parents=True)
        dirs.append(root)
        quote, email = trays_text(q, g, d, t, day, desk, sign)
        (root / "quote.md").write_text(quote)
        (root / "draft.eml").write_text(email)
        book = openpyxl.Workbook()
        page = book.active
        page.title = "Order"
        for pair in [
            ("Quantity", q),
            ("Unit price", 25),
            ("Subtotal", "=B1*B2"),
            ("Discount", d),
            ("Total", "=B3-B4"),
            ("Desk", desk),
        ]:
            page.append(pair)
        book.save(root / "order.xlsx")
        book.close()
    return dirs


def mugs_text(q, gross, terms, discount, total, name):
    return f"""Marlow | Q-72
Stoneware mugs
{q} mugs at $25 each
Subtotal ${gross}
{terms}
Discount ${discount}
Total ${total}
Contact {name}"""


def reply(q, total):
    return f"""To: orders@example.test
Subject: Q-72
Content-Type: text/plain

Amir, {q} mugs at $25 each come to ${total} after our agreed 15% discount.
Meet in room 72.
"""


DEAL = "Negotiated discount 15% at any quantity"


def mugs(folder):
    dirs = []
    for name, q, g, terms, d, t, contact in [
        ("01", 48, 1200, "No discount", 0, 1200, "Eve"),
        ("02", 72, 1800, "No discount", 0, 1800, "Eve"),
        ("Current", 72, 1800, DEAL, 270, 1530, "Amir"),
    ]:
        root = folder / name
        root.mkdir(parents=True)
        dirs.append(root)
        world = docx.Document()
        for line in mugs_text(q, g, terms, d, t, contact).splitlines():
            world.add_paragraph(line)
        world.save(root / "Quote.docx")
    book = openpyxl.Workbook()
    page = book.active
    page.title = "Order"
    for pair in [
        ("Cartons", 6),
        ("Mugs per carton", 12),
        ("Mugs", "=B1*B2"),
        ("Unit price USD", 25),
        ("Subtotal USD", "=B3*B4"),
        ("Negotiated discount", 0.15),
        ("Discount USD", "=B5*B6"),
        ("Total USD", "=B5-B7"),
        ("Labels requested", 72),
        ("Meeting room", 72),
    ]:
        page.append(pair)
    page["B6"].number_format = "0%"
    book.save(dirs[-1] / "Cost.xlsx")
    book.close()
    (dirs[-1] / "Draft.eml").write_text(reply(72, 1530))
    return dirs


def original(dirs):
    return {p: p.read_bytes() for d in dirs for p in d.iterdir()}


def recalculate(base, book, expected):
    """Remove stored results and ask a second application to evaluate the formulas."""
    import csv
    import subprocess
    from decimal import Decimal
    from zipfile import ZipFile

    fresh = base / "Recalculate.xlsx"
    book.save(fresh)
    with ZipFile(fresh) as z:
        assert z.read("xl/worksheets/sheet1.xml").count(b"<v></v>") == 4
    profile = (base / "profile").resolve().as_uri()
    subprocess.run(
        [
            "soffice",
            "-env:UserInstallation=" + profile,
            "--headless",
            "--convert-to",
            "csv:Text - txt - csv (StarCalc):44,34,76,1,,0,false,false",
            "--outdir",
            str(base),
            str(fresh),
        ],
        check=True,
        capture_output=True,
        timeout=180,
    )
    with (base / "Recalculate.csv").open(encoding="utf-8-sig", newline="") as f:
        table = list(csv.reader(f))
    assert len(table) == len(expected)
    for (_, v), ref in zip(table, expected, strict=True):
        x = Decimal(v.strip("%"))
        if v.endswith("%"):
            x /= 100
        assert x == Decimal(str(ref)), (v, ref)


def assess(base, make, phrase, answer, office):
    import subprocess

    folders = make(base)
    today = folders[-1]
    before = original(folders)
    from unwind import Stop
    from unwind.service import dispatch

    home = base / "history"
    source = dispatch(
        home, {"cmd": "connect", "root": str(today), "earlier": [str(x) for x in folders[:-1]]}
    )
    assert len(source["documents"]) == 3 and not source["skipped"]

    def call(cmd, **kwargs):
        return dispatch(home, {"cmd": cmd, "workspace": source["id"], **kwargs})

    intent = call("find", query=phrase)["suggestion"]
    assert intent and not intent["unresolved"]
    req = intent["request"]
    p = call("preview", request=req)
    assert not p["ready"] and not p["approval"] and not p["writes"]
    key = p["question"]["key"]
    assert key == ("quote.inputs" if make is mugs else "quote.terms")
    if make is mugs:
        assert p["quote"]["inverse"]["selected"] is None
        assert not any(x["field"] in ("sheet1!B1", "sheet1!B2") for x in p["changes"])
        assert {s["field"] for s in p["alternatives"]} == {"sheet1!B1", "sheet1!B2"}
        assert any(x["field"] == "sheet1!B9" for x in p["quote"]["held"])
    else:
        assert any("Friday" in x for x in p["quote"]["uncertain"])
    choices = {key: answer}
    plan = call("preview", request=req, answers=choices)
    assert plan["ready"] and len(plan["localMessages"]) == 1 and len(plan["writes"]) == 3, plan[
        "errors"
    ]
    assert original(folders) == before
    email = today / plan["localMessages"][0]
    email.write_bytes(before[email] + b"Keep this late edit.\n")
    try:
        call("apply", request=req, answers=choices, approval=plan["approval"])
    except Stop:
        assert original(folders) == {**before, email: before[email] + b"Keep this late edit.\n"}
    else:
        raise AssertionError("Stale approval")
    email.write_bytes(before[email])
    assert original(folders) == before
    assert plan["approval"] == call("preview", request=req, answers=choices)["approval"]
    res = call("apply", request=req, answers=choices, approval=plan["approval"])
    assert all(p.read_bytes() == raw for p, raw in before.items() if p.parent != today)
    if make is mugs:
        invoice = docx.Document(today / "Quote.docx")
        assert [x.text for x in invoice.paragraphs] == mugs_text(
            60, 1500, DEAL, 225, 1275, "Amir"
        ).splitlines()
        expected_email = reply(60, 1275)
        values = [6, 10] if answer else [5, 12]
        cells = values + [60, 25, 1500, 0.15, 225, 1275, 72, 72]
        formulas = values + ["=B1*B2", 25, "=B3*B4", 0.15, "=B5*B6", "=B5-B7", 72, 72]
        price = 1275
        name = "Cost.xlsx"
    else:
        saved, price = (90, 810) if answer else (120, 780)
        quote, expected_email = trays_text(36, 900, saved, price, "Tuesday", 48, "Thanks, Lee")
        assert (today / "quote.md").read_text() == quote
        cells = [36, 25, 900, saved, price, 48]
        formulas = [36, 25, "=B1*B2", saved, "=B3-B4", 48]
        name = "order.xlsx"
    assert email.read_bytes() == expected_email.encode()
    for data in (True, False):
        book = openpyxl.load_workbook(today / name, data_only=data)
        observed = [c.value for c in book["Order"]["B"]]
        assert observed == (cells if data else formulas), (observed, cells)
        if make is mugs and not data and office:
            recalculate(base, book, cells)
        book.close()
    check = call("export", id=res["id"])
    packet = base / "proof.json"
    packet.write_text(json.dumps(check))
    read = json.loads(
        subprocess.check_output(
            [sys.executable, "-IB", ROOT / "verify_receipt.py", packet, "--expect", res["digest"]]
        )
    )
    assert read["checked"] and read["quote"]["total_cents"] == price * 100
    back = {"kind": "reverse", "id": res["id"]}
    undo = call("preview", request=back)
    assert undo["ready"], undo["errors"]
    call("apply", request=back, answers={}, approval=undo["approval"])
    assert original(folders) == before
    return {
        "case": make.__name__,
        "question": p["question"]["question"],
        "answer": p["question"]["options"][answer]["label"],
        "reviewer_choice": bool(answer),
        "total": price,
        "files": read["files"],
        "edits": read["changes"],
        "unchanged_formula_count": sum(str(x).startswith("=") for x in formulas),
        "stale_approval_rejected": True,
        "earlier_files_unchanged": True,
        "all_visible_values_checked": True,
        "independent_receipt_check": True,
        "separate_recalculation": make is mugs and office,
        "exact_reversal": True,
    }


def run():
    os.umask(0o077)
    work = ROOT / ".work"
    work.mkdir(exist_ok=True)
    base = Path(tempfile.mkdtemp(dir=work, prefix="quote-transfer-"))
    print(base, flush=True)
    office = "--no-office" not in sys.argv
    report = []
    for build, phrase in ((trays, BIRCH), (mugs, MARLOW)):
        for answer in (1, 0):
            result = assess(base / (build.__name__ + str(answer)), build, phrase, answer, office)
            print(result, flush=True)
            report.append(result)
    if office:
        body = {
            "scope": "Two fresh-reader acceptance examples. Both initially failed intake. The revised code was developed against them. Fictional email domains use .test here.",
            "first_attempt": "Both descriptions missed the quantity pair. Neither local composition had a delivery marker. One file set also needed inverse calculation with only earlier copies of the quote.",
            "runs": report,
        }
        (ROOT / "evidence/quote-transfer.json").write_text(
            json.dumps(body, indent=2, ensure_ascii=False) + "\n"
        )
    for item in base.rglob("*"):
        if item.is_file():
            item.unlink()


if __name__ == "__main__":
    run()
