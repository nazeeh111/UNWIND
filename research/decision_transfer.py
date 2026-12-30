"""Replay a previously unseen, independently specified order and rewrite.

The reader supplied the wording, input numbers, intended scope, two reversals,
and a conflict before seeing the implementation. Fictional addresses use .test
for distribution. Only standard office writers create the source files.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import docx
import openpyxl

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
BEGIN = (
    "I typed 36 kiln shelves when Clover ordered 30. Please correct the quote, order sheet and draft "
    "while keeping the saving we negotiated afterward and Jo’s collection instructions."
)
CHANGE = "I checked with Jo. We agreed on 12.5% of the subtotal, not a fixed dollar saving."
NOTE = "Ask for Jo at the studio."
HEADERS = """From: orders@clay.test
To: jo@clover.test
Subject: K17 kiln shelves
X-Unsent: 1
Content-Type: text/plain; charset=UTF-8

"""
ORIGINAL = "The final price is ${price}.00."
EDITED = "For the studio’s records, ${price}.00 is the agreed price for the shelves."


def wording(count, subtotal, saving, price, note, rewritten=False):
    line = (EDITED if rewritten else ORIGINAL).format(price=price)
    quote = [
        "Clover Studio — Order K17",
        f"We offer {count} kiln shelves at $24.00 each.",
        f"Subtotal is ${subtotal}.00.",
        f"The agreed saving is ${saving}.00.",
        line,
        "Coverage lasts 36 months.",
        note,
    ]
    draft = (
        HEADERS
        + f"""Hello Jo,
We have {count} kiln shelves at $24.00 each.
Subtotal is ${subtotal}.00. The saving is ${saving}.00.
The final price is ${price}.00.
Coverage lasts 36 months.
{note}
Regards,
Pat
"""
    )
    return quote, draft


def write_files(folder):
    for n, (qty, subtotal, cut, total) in enumerate(
        ((30, 720, 0, 720), (36, 864, 0, 864), (36, 864, 108, 756))
    ):
        root = folder / str(n)
        root.mkdir(parents=True)
        note = NOTE if n == 2 else "Ask for Pat at reception."
        quote, draft = wording(qty, subtotal, cut, total, note)
        word = docx.Document()
        for line in quote:
            word.add_paragraph(line)
        word.save(root / "Quote.docx")
        book = openpyxl.Workbook()
        sheet = book.active
        sheet.title = "Order"
        for label, amount in zip(
            [
                "Kiln shelves",
                "Unit price",
                "Subtotal",
                "Saving",
                "Final price",
                "Coverage in months",
                "Collection",
                "Order",
            ],
            [qty, 24, "=B1*B2", cut, "=B3-B4", 36, note, "K17"],
            strict=True,
        ):
            sheet.append([label, amount])
        for n in (2, 3, 4, 5):
            sheet[f"B{n}"].number_format = '"$"#,##0.00'
        book.save(root / "Order.xlsx")
        book.close()
        (root / "Draft.eml").write_bytes(draft.replace("\n", "\r\n").encode())
    return [folder / str(i) for i in range(3)]


def rewrite(root, new_price):
    word = docx.Document(root / "Quote.docx")
    word.paragraphs[4].text = EDITED.format(price=new_price)
    word.save(root / "Quote.docx")


def recalculate(root):
    """An exact restoration includes the original writer's empty formula caches."""
    import csv
    from decimal import Decimal

    checkout = root.parent.parent / "recompute"
    checkout.mkdir()
    subprocess.run(
        [
            "soffice",
            "-env:UserInstallation=" + (checkout / "profile").resolve().as_uri(),
            "--headless",
            "--convert-to",
            "csv:Text - txt - csv (StarCalc):44,34,76,1,,0,false,false",
            "--outdir",
            str(checkout),
            str(root / "Order.xlsx"),
        ],
        check=True,
        capture_output=True,
        timeout=180,
    )
    with (checkout / "Order.csv").open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.reader(stream))
    return [Decimal(r[1].replace("$", "").replace(",", "")) for r in rows[:6]]


def read_back(root, count, subtotal, saving, price, edited, restored=False):
    quote, draft = wording(count, subtotal, saving, price, NOTE, edited)
    word = docx.Document(root / "Quote.docx")
    assert [p.text for p in word.paragraphs] == quote, [p.text for p in word.paragraphs]
    assert (root / "Draft.eml").read_bytes() == draft.replace("\n", "\r\n").encode(), (
        root / "Draft.eml"
    ).read_text()
    for cache in (False, True):
        book = openpyxl.load_workbook(root / "Order.xlsx", data_only=cache)
        vals = [c.value for c in book["Order"]["B"]]
        if restored and cache:
            assert vals == [count, 24, None, saving, None, 36, NOTE, "K17"], vals
            vals[:6] = recalculate(root)
        assert vals == [
            count,
            24,
            subtotal if cache else "=B1*B2",
            saving,
            price if cache else "=B3-B4",
            36,
            NOTE,
            "K17",
        ], vals
        assert all(book["Order"][f"B{n}"].number_format == '"$"#,##0.00' for n in (2, 3, 4, 5))
        book.close()
    return quote, draft, vals


def saved(root):
    return {f.relative_to(root): f.read_bytes() for f in root.rglob("*") if f.is_file()}


def exercise(home, scenario):
    from unwind import Stop
    from unwind.causal import op, ref
    from unwind.journal import Journal
    from unwind.service import dispatch

    case = home / scenario
    copies = case / "copies"
    shutil.copytree(home / "source", copies)
    current = copies / "2"
    initial = saved(copies)
    state = dispatch(
        case / "private",
        {"cmd": "connect", "root": str(current), "earlier": [str(copies / str(i)) for i in range(2)]},
    )
    assert len(state["documents"]) == 3 and not state["skipped"], state["skipped"]

    def call(cmd, **params):
        return dispatch(case / "private", {"workspace": state["id"], "cmd": cmd, **params})

    def accept(req, answers):
        before = saved(copies)
        p = call("preview", request=req, answers=answers)
        assert p["ready"] and len(p["writes"]) == 3 and before == saved(copies), p["errors"]
        done = call("apply", request=req, answers=answers, approval=p["approval"])
        packet = case / "proof.json"
        packet.write_text(json.dumps(call("export", id=done["id"])))
        result = json.loads(
            subprocess.check_output(
                [sys.executable, "-IB", ROOT / "verify_receipt.py", packet, "--expect", done["digest"]]
            )
        )
        assert result["checked"] and result["changes"] == len(p["changes"])
        assert all(saved(copies)[k] == v for k, v in initial.items() if k.parts[0] != "2")
        return done, p

    direct = scenario == "direct"
    req = call("find", query=BEGIN)["suggestion"]["request"]
    p = call("preview", request=req)
    assert p["question"]["key"] == "quote.terms" and not p["approval"] and saved(copies) == initial
    first, _ = accept(req, {"quote.terms": int(direct)})
    cut, total = (90, 630) if direct else (108, 612)
    read_back(current, 30, 720, cut, total, False)
    print(scenario, "initial recovery verified", flush=True)
    rewrite(current, 613 if scenario == "conflict" else total)
    call("capture", label="Reword price sentence")
    if direct:
        return read_back(current, 30, 720, 90, 630, True)
    if scenario != "conflict":
        with Journal(state["historyPath"]) as j:
            cost = j.read("Order.xlsx", "sheet1!B5")
            fact = "advance.report"
            price = op("sheetDivide", ref(cost), 3)
            output = "One-third advance for K17 is $204.00."
            j.capture(
                "Advance estimate",
                "Billing assistant",
                facts=[
                    {
                        "id": fact,
                        "observed": output,
                        "expr": op(
                            "concat", "One-third advance for K17 is $", op("text", price), ".00."
                        ),
                    }
                ],
                external=[
                    {
                        "id": "advance",
                        "label": "Advance estimate",
                        "status": "recorded",
                        "reads": [
                            cost,
                            j.read("Quote.docx", "Text 5"),
                            j.read("Draft.eml", "Body 4"),
                            fact,
                        ],
                        "report": fact,
                        "simulated": True,
                    }
                ],
            )
            evidence = j.snapshots[-1]
    before = saved(copies)
    if scenario == "reverse":
        req = {"kind": "reverse", "id": first["id"]}
        _, plan = accept(req, {})
        assert plan["reversal"]["transferred"]
        assert saved(copies)[Path("2/Order.xlsx")] == initial[Path("2/Order.xlsx")]
        assert (
            plan["external"][0]["comparison"]["recalculated"] == "One-third advance for K17 is $252.00."
        )
        read_back(current, 36, 864, 108, 756, True, restored=True)
        return
    revision = call("find", query=CHANGE)["suggestion"]["request"]
    assert revision == {"kind": "revise", "id": first["id"], "policy": "rate"}, revision
    if scenario == "conflict":
        try:
            call("preview", request=revision)
        except Stop as error:
            assert "Quote.docx" in str(error) and "$613.00" in str(error) and "$612.00" in str(error)
            assert saved(copies) == before
            return
        raise AssertionError("A later conflicting amount did not stop the preview")
    amended, plan = accept(revision, {})
    assert len(plan["changes"]) == 6
    assert plan["external"][0]["comparison"] == {
        "recorded": output,
        "recalculated": "One-third advance for K17 is $210.00.",
        "certain": True,
    }
    result = read_back(current, 30, 720, 90, 630, True)
    with Journal(state["historyPath"]) as j:
        assert j.log[evidence["seq"] - 1] == evidence
    accept({"kind": "reverse", "id": amended["id"]}, {})
    assert saved(copies) == before
    read_back(current, 30, 720, 108, 612, True)
    return result


def run():
    work = ROOT / ".work"
    work.mkdir(exist_ok=True)
    home = Path(tempfile.mkdtemp(dir=work, prefix="shelf-check-"))
    try:
        write_files(home / "source")
        before = saved(home / "source")
        correct = exercise(home, "direct")
        assert exercise(home, "amend") == correct
        exercise(home, "reverse")
        exercise(home, "conflict")
        assert saved(home / "source") == before
        report = {
            "case": "Kiln shelves",
            "initial": 612,
            "revised": 630,
            "reverse_original": 756,
            "restored_total_recalculated_in_libreoffice": 756,
            "recorded_advance": 204,
            "recalculated_advance": 210,
            "rewrite_preserved": True,
            "matched_direct_readback": True,
            "conflict_stopped": True,
            "revision_reversed_exactly": True,
        }
        (ROOT / "evidence/decision-transfer.json").write_text(json.dumps(report, indent=2) + "\n")
        print(report)
    finally:
        for f in home.rglob("*"):
            if f.is_file():
                f.unlink()


if __name__ == "__main__":
    os.umask(0o077)
    run()
