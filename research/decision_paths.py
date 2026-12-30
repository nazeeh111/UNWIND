"""Does a revised decision converge on getting the answer right in the first place?

Create two private folders from each identical source. In each, approve a
different agreement, run the same later writers, then amend the agreement.
Compare every file with the other branch captured before its amendment.
No comparison branch or target bytes are available to the repair engine.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from research.quote_twins import BOOK, LETTER, SPECS, arrange, files, read_back


def continue_work(history, folder, horizontal):
    from unwind.causal import op, ref
    from unwind.journal import Journal, slot

    # Two consumers see the same data at *different* points in the edit.
    with Journal(history) as j:
        cell = "sheet1!E2" if horizontal else "sheet1!B5"
        due = j.read(BOOK, cell)
        old = j.read(LETTER, "Body 2")
        now = j.verify_current()
        message = now[LETTER].fields["Body 2"]
        price = str(now[BOOK].fields[cell])
        first = "Estimate.json"
        (folder / first).write_text(json.dumps({"price": price, "first": message, "finish": "Copper"}))
        j.capture(
            "Record the initial estimate",
            "Estimate assistant",
            expressions={slot(first, "/price"): op("text", ref(due)), slot(first, "/first"): ref(old)},
        )
        mail = folder / LETTER
        source = mail.read_bytes()
        mail.write_bytes(
            source.replace(b"\r\nYour ", b"\r\nAs discussed, your ").replace(
                b" Collection is", b" We arranged a side entrance. Collection is"
            )
        )
        assert j.capture("Write a different opening and pickup instructions")
        note = j.read(LETTER, "Body 2")
        assert note != old
        # The later estimate reads the first assistant's output, not the workbook.
        quoted = j.read(first, "/price")
        second = "Collection.json"
        body = j.verify_current()[LETTER].fields["Body 2"]
        assert "As discussed" in body and "side entrance" in body
        (folder / second).write_text(
            json.dumps({"reminder": body, "invoice": "Quote total " + price, "van": "Thursday"})
        )
        j.capture(
            "Prepare a collection note",
            "Scheduling assistant",
            expressions={
                slot(second, "/reminder"): ref(note),
                slot(second, "/invoice"): op("concat", "Quote total ", ref(quoted)),
            },
            external=[
                {
                    "id": "reported",
                    "label": "Estimate shared",
                    "status": "sent",
                    "reads": [quoted],
                    "simulated": True,
                }
            ],
        )


def run_case(home, i):
    layout, original = arrange(home, i)
    before = files(original)
    from unwind.service import dispatch

    reference = {}
    delayed = {}
    totals = {}
    modes = ["fixed", "rate"]
    for option, mode in enumerate(modes):
        base = home / mode
        alt = modes[1 - option]
        dirs = [base / p.name for p in original]
        for src, dst in zip(original, dirs, strict=True):
            shutil.copytree(src, dst)
        assert files(dirs) == before
        folder = dirs[-1]
        private = base / "private"
        state = dispatch(
            private,
            {"cmd": "connect", "root": str(folder), "earlier": [str(p) for p in dirs[:-1]] or None},
        )

        def call(cmd, *, storage=private, workspace=state["id"], **opts):
            return dispatch(storage, {"workspace": workspace, "cmd": cmd, **opts})

        _, bad, good, *_ = SPECS[i]
        text = f"I entered {bad} instead of {good} on the quote. Keep the discount."
        req = call("find", query=text)["suggestion"]["request"]
        answers = {"quote.terms": option}
        plan = call("preview", request=req, answers=answers)
        assert plan["ready"] and files(dirs) == before
        first = call("apply", request=req, answers=answers, approval=plan["approval"])
        totals[mode] = read_back(folder, i, mode)
        continue_work(Path(state["historyPath"]), folder, i % 2)
        reference[mode] = files(dirs)
        request = {"kind": "revise", "id": first["id"], "policy": alt}
        preview = call("preview", request=request)
        assert preview["ready"] and len(preview["writes"]) == 5, preview["errors"]
        assert [effect["status"] for effect in preview["external"]] == ["sent"]
        assert files(dirs) == reference[mode]
        amended = call("apply", request=request, approval=preview["approval"])
        delayed[alt] = files(dirs)
        packet = base / "check.json"
        packet.write_text(json.dumps(call("export", id=amended["id"])))
        checked = json.loads(
            subprocess.check_output(
                [
                    sys.executable,
                    "-IB",
                    ROOT / "verify_receipt.py",
                    packet,
                    "--expect",
                    amended["digest"],
                ]
            )
        )
        assert checked["checked"] and checked["files"] == 5 and checked["outside_effects"] == 1
        reverse = {"kind": "reverse", "id": amended["id"]}
        back = call("preview", request=reverse)
        assert back["ready"]
        call("apply", request=reverse, approval=back["approval"])
        assert files(dirs) == reference[mode]
    assert files(original) == before
    for policy in modes:
        mismatch = [
            name for name in reference[policy] if reference[policy][name] != delayed[policy].get(name)
        ]
        assert reference[policy] == delayed[policy], (i, policy, mismatch)
    assert totals["fixed"] != totals["rate"]
    return {"case": i + 1, "layout": layout, "price_cents": totals, "matches": 2}


def run():
    work = ROOT / ".work"
    work.mkdir(exist_ok=True)
    root = Path(tempfile.mkdtemp(dir=work, prefix="decision-paths-"))
    data = []
    try:
        for i in range(len(SPECS)):
            case = run_case(root / str(i), i)
            print(case, flush=True)
            data.append(case)
        n = len(data) * 2
        summary = {
            "scope": "Designed pairs. Each compares agreeing initially with changing the answer after a human rewrite and two recorded computations. Only folder bytes are compared. Journals and a simulated sent estimate remain different.",
            "comparisons": n,
            "folders_byte_identical": n,
            "matching_current_files": 5 * n,
            "receipts_verified": n,
            "reversals_byte_identical": n,
            "simulated_prior_effects_flagged": n,
            "pairs": data,
        }
        (ROOT / "evidence/decision-paths.json").write_text(json.dumps(summary, indent=2) + "\n")
    finally:
        for f in root.rglob("*"):
            if f.is_file():
                f.unlink()


if __name__ == "__main__":
    os.umask(0o077)
    run()
