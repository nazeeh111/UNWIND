"""Two possible agreements, byte-identical observations, different correct outputs.

Use external document writers. Interpret an answer only after the owner-facing
question has been selected. Both policies must recover the exact intended
visible documents and reverse to their original bytes.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from decimal import ROUND_HALF_UP, Decimal
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from pathlib import Path

import docx
import openpyxl
import xlsxwriter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

BOOK = "Vendor.xlsx"
LETTER = "Reply.eml"
SPECS = [
    # Original, mistaken, intended, unit price, later negotiated percentage.
    (15, 60, 17, "19.95", "10"),
    (12, 80, 21, "17.50", "12.5"),
    (22, 48, 23, "20.25", "25"),
    (13, 100, 16, "21.60", "10"),
    (25, 64, 29, "13.75", "12.5"),
    (32, 40, 35, "34.90", "15"),
    (15, 72, 19, "40.00", "10"),
    (20, 50, 23, "20.40", "20"),
    (27, 56, 32, "15.75", "25"),
    (22, 44, 28, "26.50", "20"),
    (36, 84, 39, "14.00", "25"),
    (20, 90, 31, "47.20", "10"),
]
TYPES = (".docx", ".md", ".txt")


def values(i, step, agreement=None):
    old, bad, good, cost, pct = SPECS[i]
    unit = Decimal(cost)
    qty = good if agreement else (old if step == 0 else bad)
    gross = qty * unit
    eligible = bad * unit if agreement == "fixed" else gross
    saving = (
        (eligible * Decimal(pct) / 100).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
        if step == 2
        else Decimal(0)
    )
    return qty, unit, gross, saving, gross - saving


def as_text(i, step, agreement=None):
    q, unit, gross, saving, due = values(i, step, agreement)
    wrong = SPECS[i][1]
    line = ("Printed booklets", "Canvas totes", "Glazed tiles")[i % 3]
    suffix = "Match the new copper swatch." if step == 2 else "Use the original swatch."
    draft = f"Your {q} {line.lower()} come to ${due:,.2f}. Collection is at desk {wrong}."
    body = f"Hello,\n{draft}\n{suffix}\n"
    labels = [
        ("Qty", "Each", "Subtotal", "Savings", "Balance"),
        ("Units", "Unit price", "Gross", "Rebate", "Total due"),
        ("Quantity", "Unit cost", "Sub-total", "Discount", "Net total"),
    ][i % 3]
    quote = [
        line,
        f"{labels[0]}: {q}",
        *[
            f"{name}: ${value:,.2f}"
            for name, value in zip(labels[1:], (unit, gross, saving, due), strict=True)
        ],
        f"Reference: {wrong}",
        suffix,
    ]
    if step == 2:
        quote.append(f"Check whether we need {wrong} packing sheets.")
    return quote, f"Your order of {q} {line.lower()}", body


def author(folder, i, step):
    folder.mkdir(parents=True)
    quote, subject, body = as_text(i, step)
    source = folder / ("Quotation" + TYPES[i % 3])
    if source.suffix == ".docx":
        word = docx.Document()
        for k, line in enumerate(quote):
            # Alternate separate labeled runs and whole paragraphs.
            para = word.add_paragraph()
            name, sep, value = line.partition(": ")
            para.add_run(name + sep).bold = k == 0 or bool(sep)
            if value:
                para.add_run(value)
        word.save(source)
    else:
        source.write_text("\n".join(quote) + "\n")
    message = EmailMessage(policy=policy.SMTP)
    message["X-Unsent"] = "1"
    message["Subject"] = subject
    message["To"] = "studio@example.test"
    message.set_content(body, cte="8bit")
    (folder / LETTER).write_bytes(message.as_bytes())
    book = xlsxwriter.Workbook(folder / BOOK)
    page = book.add_worksheet("Terms")
    style = book.add_format({"num_format": '"$"#,##0.00', "bold": True})
    q, c, g, d, n = values(i, step)
    rows = [
        ("Quantity", q),
        ("Unit price", c),
        ("Subtotal", g),
        ("Discount", d),
        ("Total", n),
        ("Reference", SPECS[i][1]),
        ("Staffing", q),
    ]
    horizontal = i % 2
    for k, (label, value) in enumerate(rows):
        page.write(0 if horizontal else k, k if horizontal else 0, label)
        pos = (1, k) if horizontal else (k, 1)
        if k in (2, 4) and i % 4 < 2:
            expression = ({2: "=A2*B2", 4: "=C2-D2"} if horizontal else {2: "=B1*B2", 4: "=B3-B4"})[k]
            page.write_formula(*pos, expression, style, float(value))
        else:
            page.write_number(*pos, value, style if k in (1, 2, 3, 4) else None)
    book.close()


def arrange(root, i):
    copies = [root / f"source{n}" for n in range(3)]
    for step, d in enumerate(copies):
        author(d, i, step)
    mode = ("folders", "loose", "staggered")[i // 4]
    if mode == "folders":
        return mode, copies
    if mode == "loose":
        one = root / "mixed"
        one.mkdir()
        for v, d in enumerate(copies):
            for n, src in enumerate(sorted(d.iterdir())):
                seq = [(3, 12), (1, 15), (5, 8)][n]
                target = one / (src.name if v == 2 else f"{src.stem} v{seq[v]}{src.suffix}")
                shutil.copyfile(src, target)
                os.utime(target, (100000 - v, 100000 - v))
        return mode, [one]
    # No complete folder contains the middle price stage.
    folders = []
    for n, steps in enumerate([(0, 0, 0), (1, 0, 0), (2, 1, 0), (2, 2, 1), (2, 2, 2)]):
        folder = root / f"moment{n}"
        folder.mkdir()
        for src in copies[0].iterdir():
            k = steps[{BOOK: 1, LETTER: 2}.get(src.name, 0)]
            shutil.copyfile(copies[k] / src.name, folder / src.name)
        folders.append(folder)
    return mode, folders


def read_back(root, i, agreement):
    q, unit, gross, saving, total = values(i, 2, agreement)
    letter = BytesParser(policy=policy.default).parsebytes((root / LETTER).read_bytes())
    lines, subject, body = as_text(i, 2, agreement)
    assert letter["Subject"] == subject
    assert letter.get_content().splitlines() == body.splitlines()
    assert letter["X-Unsent"] == "1" and letter["To"] == "studio@example.test"
    source = root / ("Quotation" + TYPES[i % 3])
    if source.suffix == ".docx":
        word = docx.Document(source)
        assert [p.text for p in word.paragraphs] == lines
        assert word.paragraphs[1].runs[0].bold
    else:
        assert source.read_text() == "\n".join(lines) + "\n"
    wb = openpyxl.load_workbook(root / BOOK, data_only=True)
    sheet = wb["Terms"]
    data = sheet[2] if i % 2 else sheet["B"]
    assert data[4].font.bold
    assert [Decimal(str(c.value)) for c in data] == [
        q,
        unit,
        gross,
        saving,
        total,
        SPECS[i][1],
        SPECS[i][1],
    ]
    wb.close()
    return int(total * 100)


def files(dirs):
    return {(n, f.name): f.read_bytes() for n, d in enumerate(dirs) for f in d.iterdir()}


def run_twins(home, i):
    layout, original = arrange(home, i)
    before = files(original)
    from unwind.service import dispatch

    observations = []
    for option, mode in enumerate(("fixed", "rate")):
        base = home / mode
        folders = [base / d.name for d in original]
        for d, copy in zip(original, folders, strict=True):
            shutil.copytree(d, copy)
        assert files(folders) == before
        state = dispatch(
            base / "private",
            {
                "cmd": "connect",
                "root": str(folders[-1]),
                "earlier": [str(d) for d in folders[:-1]] or None,
            },
        )
        assert not state["skipped"], state["skipped"]

        def call(cmd, *, storage=base / "private", workspace=state["id"], **opts):
            return dispatch(storage, {"cmd": cmd, "workspace": workspace, **opts})

        _, bad, good, *_ = SPECS[i]
        description = f"I entered {bad} instead of {good} on the quote. Keep the negotiated discount."
        suggested = call("find", query=description)["suggestion"]
        req = suggested["request"]
        offer = call("preview", request=req)
        q = offer["question"]
        assert q["key"] == "quote.terms" and not offer["ready"]
        assert all(e["fields"] < q["fields"] for e in offer["quote"]["ranking"][1:])
        assert not offer["approval"] and files(folders) == before
        choice = {q["key"]: option}
        plan = call("preview", request=req, answers=choice)
        assert plan["ready"] and plan["question"] is None and len(plan["writes"]) == 3
        assert files(folders) == before
        applied = call("apply", request=req, answers=choice, approval=plan["approval"])
        actual = read_back(folders[-1], i, mode)
        assert actual == plan["quote"]["result"]["total"]
        assert all(
            before[k] == v
            for k, v in files(folders).items()
            if k[0] < len(folders) - 1 or k[1] not in plan["writes"]
        )
        packet = call("export", id=applied["id"])
        (base / "proof.json").write_text(json.dumps(packet))
        verified = json.loads(
            subprocess.check_output(
                [
                    sys.executable,
                    "-IB",
                    ROOT / "verify_receipt.py",
                    base / "proof.json",
                    "--expect",
                    applied["digest"],
                ]
            )
        )
        assert verified["checked"] and verified["externally_pinned"]
        reverse = {"kind": "reverse", "id": applied["id"]}
        back = call("preview", request=reverse)
        assert back["ready"], back["errors"]
        call("apply", request=reverse, answers={}, approval=back["approval"])
        assert files(folders) == before
        observations.append((q, actual))
    assert observations[0][0] == observations[1][0]
    assert observations[0][1] != observations[1][1]
    return {
        "layout": layout,
        "before": SPECS[i][1],
        "after": SPECS[i][2],
        "fixed_cents": observations[0][1],
        "rate_cents": observations[1][1],
    }


def run():
    base = ROOT / ".work"
    base.mkdir(exist_ok=True)
    root = Path(tempfile.mkdtemp(dir=base, prefix="quote-twins-"))
    print(root, flush=True)
    rows = []
    for i in range(len(SPECS)):
        result = run_twins(root / f"case-{i}", i)
        rows.append(result)
        print(i, result, flush=True)
    report = {
        "scope": "Designed pairs, each with identical file bytes and description, but two different intended discounts. The hidden answer goes only to the selected question.",
        "authors": "python-docx, XlsxWriter and Python email. Three programmed layouts. No operations recorded.",
        "pairs": len(rows),
        "one_answer_runs": 2 * len(rows),
        "exact_readbacks": 2 * len(rows),
        "verified_receipts": 2 * len(rows),
        "exact_reversals": 2 * len(rows),
        "unconditional_single_answer_upper_bound": len(rows),
        "cases": rows,
    }
    (ROOT / "evidence/quote-twins.json").write_text(json.dumps(report, indent=2) + "\n")
    for f in root.rglob("*"):
        if f.is_file():
            f.unlink()


if __name__ == "__main__":
    os.umask(0o077)
    run()
