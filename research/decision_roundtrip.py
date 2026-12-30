"""Change a negotiated agreement in real office files after further work.

The initial documents and answer keys are reuse tests of the independently
written examples. The intervening edits and new prices are new regression
scenarios. Nothing in the input folders identifies fields or records edits.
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
from research.quote_roundtrip import (
    BRASS,
    LIGHT,
    brass,
    brass_text,
    connect,
    light_text,
    lights,
    originals,
)
from research.quote_transfer import BIRCH, trays, trays_text


def rewrite(author, body):
    if author is brass:
        return body.replace("Your ", "As requested, your ").replace(
            "Collect from", "Our courier will call first. Collect from"
        )
    if author is lights:
        return body.replace("The ", "As discussed, the ").replace("reduction.", "reduction. Thank you.")
    return body.replace("discount.", "discount. We will wrap each tray individually.")


def check(author, folder, mail, mode):
    if author is lights:
        discount, rate, due = (120, 12, 880) if mode == "fixed" else (100, 10, 900)
        quote, draft = light_text(20, 1000, discount, rate, due, 5, True)
        word = docx.Document(folder / "Lantern hire.docx")
        assert [p.text for p in word.paragraphs] == quote.splitlines()
        assert word.paragraphs[0].runs[0].bold
        sheet = folder / "Costs.xlsx"
        raw = [20, 50, "=B1*B2", discount, "=B4/B3", "=B3-B4"]
        cached = [20, 50, 1000, discount, rate / 100, due]
    elif author is trays:
        discount, due = (120, 780) if mode == "fixed" else (90, 810)
        quote, draft = trays_text(36, 900, discount, due, "Tuesday", 48, "Thanks, Lee")
        assert (folder / "quote.md").read_text() == quote
        sheet = folder / "order.xlsx"
        raw = [36, 25, "=B1*B2", discount, "=B3-B4", 48]
        cached = [36, 25, 900, discount, due, 48]
    else:
        discount, due = (450, 1950) if mode == "fixed" else (300, 2100)
        quote, draft = brass_text(
            32, 2400, discount, due, "loading bay", " I've reserved 48 clips for installation."
        )
        assert (folder / "Quote.txt").read_text() == quote
        sheet = folder / "Pricing.xlsx"
        raw = cached = [32, 75, 2400, discount, due]
    assert mail.read_text() == rewrite(author, draft), mail.read_text()
    for values, expected in [(False, raw), (True, cached)]:
        book = openpyxl.load_workbook(sheet, data_only=values)
        assert [c.value for c in book.active["B"]] == expected
        book.close()
    return due


def exercise(base, author, query, change):
    dirs = author(base)
    earlier = originals(dirs[:-1])
    current = dirs[-1]
    storage = base / "history"
    state = connect(storage, dirs)
    from unwind import Stop
    from unwind.service import dispatch

    def call(cmd, **kw):
        return dispatch(storage, {"workspace": state["id"], "cmd": cmd, **kw})

    old = call("find", query=query)["suggestion"]["request"]
    first = call("preview", request=old)
    assert first["question"]["key"] == "quote.terms" and not first["approval"]
    chosen = {"quote.terms": int(change == "fixed")}
    result = call("preview", request=old, answers=chosen)
    assert result["ready"] and result["quote"]["policy"] != change
    call("apply", request=old, answers=chosen, approval=result["approval"])
    mail = current / {lights: "Reply.txt", brass: "Draft.txt", trays: "draft.eml"}[author]
    old_body = mail.read_text()
    mail.write_text(rewrite(author, old_body))
    assert old_body != mail.read_text()
    assert call("capture", label="New wording in the price sentence")["captured"]
    old_price = check(author, current, mail, result["quote"]["policy"])
    before = originals(dirs)
    lookup = "The discount was " + (
        ("$450 off" if author is brass else "$120 off")
        if change == "fixed"
        else ("12.5% off" if author is brass else "10% off")
    )
    request = call("find", query=lookup)["suggestion"]["request"]
    assert request["kind"] == "revise" and request["policy"] == change
    plan = call("preview", request=request)
    assert plan["ready"] and not plan["question"] and len(plan["writes"]) == 3, plan["errors"]
    assert any(len(e["versions"]) > 1 for e in plan["decision"]["links"])
    assert originals(dirs) == before
    mail.write_bytes(before[mail] + b"Another change before approval.\n")
    stale = originals(dirs)
    try:
        call("apply", request=request, approval=plan["approval"])
    except Stop:
        assert originals(dirs) == stale
    else:
        raise AssertionError("applied after an intervening edit")
    mail.write_bytes(before[mail])
    approved = call("apply", request=request, approval=plan["approval"])
    new_price = check(author, current, mail, change)
    assert originals(dirs[:-1]) == earlier
    assert new_price * 100 == plan["decision"]["result"]["total"]
    file = base / "decision.receipt.json"
    file.write_text(json.dumps(call("export", id=approved["id"])))
    report = json.loads(
        subprocess.check_output(
            [sys.executable, "-IB", ROOT / "verify_receipt.py", file, "--expect", approved["digest"]]
        )
    )
    assert report["checked"] and report["decision"]["total_cents"] == new_price * 100
    reverse = {"kind": "reverse", "id": approved["id"]}
    back = call("preview", request=reverse)
    assert back["ready"]
    restored = call("apply", request=reverse, approval=back["approval"])
    assert originals(dirs) == before
    resumed = call("receipt", id=restored["id"])["editableOrder"]
    assert resumed["policy"] == result["quote"]["policy"]
    more = call("find", query=lookup)["suggestion"]["request"]
    assert more["id"] == restored["id"]
    second = call("preview", request=more)
    assert second["ready"] and second["decision"]["result"] == plan["decision"]["result"]
    out = call("apply", request=more, approval=second["approval"])
    assert check(author, current, mail, change) == new_price
    file.write_text(json.dumps(call("export", id=out["id"])))
    after = json.loads(
        subprocess.check_output(
            [sys.executable, "-IB", ROOT / "verify_receipt.py", file, "--expect", out["digest"]]
        )
    )
    assert after["checked"] and after["decision"]["depth"] == 3
    assert originals(dirs[:-1]) == earlier
    return {
        "case": author.__name__,
        "policy": change,
        "from_dollars": old_price,
        "to_dollars": new_price,
        "changed_fields": report["changes"],
        "later_wording_exact": True,
        "independent_check": True,
        "stale_approval_stopped": True,
        "byte_exact_reversal": True,
        "verified_after_retry": True,
    }


def run():
    work = ROOT / ".work"
    work.mkdir(exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="decision-replay-", dir=work))
    rows = []
    try:
        for author, query in ((brass, BRASS), (trays, BIRCH), (lights, LIGHT)):
            for mode in ("fixed", "rate"):
                case = exercise(folder / (author.__name__ + mode), author, query, mode)
                print(case, flush=True)
                rows.append(case)
        (ROOT / "evidence/decisions.json").write_text(json.dumps(rows, indent=2) + "\n")
    finally:
        for f in folder.rglob("*"):
            if f.is_file():
                f.unlink()


if __name__ == "__main__":
    os.umask(0o077)
    run()
