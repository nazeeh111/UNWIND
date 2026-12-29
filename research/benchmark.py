"""Paired reference runs with and without a typo. All inputs are synthetic.

The reference application below is ordinary Python and file I/O. UNWIND sees
only wrong-run bytes and a separate versioned description of the operations.
Handing the right field set to a restore comparator is intentionally generous.
"""

from __future__ import annotations

import csv
import hashlib
import itertools
import json
import math
import random
import re
import sys
import tempfile
from email.parser import BytesParser
from email.policy import default
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

LIST = "Signups.md"
AGENT = "Helper.json"
BOOK = "Inventory.csv"
MAIL = "Packing.eml"


def write(folder, name, body):
    (folder / name).write_bytes(body.encode("utf-8"))


def reference(folder, c, wrong):
    """Yield the actual files at each step using a second implementation."""
    good, bad, pack, rate = c["correct"], c["typo"], c["size"], c["price"]

    def note(n, time):
        write(folder, LIST, f"Guests: {n}\nStart: {time}\n")

    def helper(n, room):
        boxes = math.ceil(n / pack)
        write(
            folder,
            AGENT,
            json.dumps({"guests": n, "packs": boxes, "room": room, "cost": boxes * rate, "price": rate})
            + "\n",
        )

    def lists(packs, ribbons, label):
        write(
            folder,
            BOOK,
            f"Item,Quantity,Note\r\nCases,{packs},Carry upright\r\nRibbons,{ribbons},{label}\r\n",
        )

    def mail(n, room, prefix, closing):
        write(
            folder,
            MAIL,
            "X-Unsent: 1\r\nTo: supplies@example.test\r\n"
            + f"Subject: {prefix}For {n} people in {room}\r\n\r\n{closing}\r\n",
        )

    note(good, "3 pm")
    helper(good, "Lounge")
    initial = math.ceil(good / pack)
    lists(initial, initial, "White")
    mail(good, "Lounge", "", "Thank you.")
    yield read(folder)
    chosen = bad if wrong else good
    note(chosen, "3 pm")
    yield read(folder)
    total = math.ceil(chosen / pack)
    place = "Hall" if chosen >= 55 else "Lounge"
    helper(chosen, place)
    yield read(folder)
    ribbons = total if c["derived"] else math.ceil(bad / pack)
    lists(total, ribbons, "White")
    mail(chosen, place, "", "Thank you.")
    yield read(folder)
    if c["later"]:
        note(c["newest"] if c["overwrite"] else chosen, "4 pm")
        # The assistant's count was correct for the independent raffle.
        lists(total, ribbons, "Yellow")
        mail(chosen, place, "Updated pickup. ", f"Also pack {bad} raffle tickets.")
        record = json.loads((folder / AGENT).read_bytes())
        record["price"] = c["new_price"]
        record["cost"] = total * c["new_price"]
        write(folder, AGENT, json.dumps(record) + "\n")
    yield read(folder)


def read(folder):
    output = {}
    for line in (folder / LIST).read_text().splitlines():
        key, value = line.split(": ", 1)
        output[LIST, key] = value
    for key, value in json.loads((folder / AGENT).read_bytes()).items():
        output[AGENT, "/" + key] = value
    with (folder / BOOK).open(newline="") as f:
        for r in csv.DictReader(f):
            for key in ("Quantity", "Note"):
                output[BOOK, r["Item"] + " / " + key] = r[key]
    msg = BytesParser(policy=default).parsebytes((folder / MAIL).read_bytes())
    output[MAIL, "Subject"] = str(msg["Subject"])
    output[MAIL, "Body 1"] = msg.get_content().strip()
    return output


def score(candidate, actual, desired):
    required = {k for k in desired if actual[k] != desired[k]}
    fixed = {k for k in required if candidate[k] == desired[k]}
    collateral = {k for k in desired if k not in required and candidate[k] != desired[k]}
    return {
        "target_fields_correct": len(fixed),
        "target_fields_wrong": len(required - fixed),
        "collateral_edits": len(collateral),
        "exact_presents": int(candidate == desired),
    }


def replace_number(value, old, new):
    if type(value) is int:
        return new if value == old else value
    return re.sub(r"(?<!\w)" + str(old) + r"(?!\w)", str(new), value)


def digest(folder):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.iterdir()}


def trial(base, index, c):
    from unwind.causal import op, ref, var
    from unwind.journal import Journal, slot
    from unwind.planner import apply_plan, binary, preview, receipt
    from verify_receipt import verify

    folder = base / f"actual-{index}"
    other = base / f"expected-{index}"
    folder.mkdir()
    other.mkdir()
    desired = list(reference(other, c, False))[-1]
    run = reference(folder, c, True)
    with Journal(base / f"history-{index}", folder, create=True) as j:
        old = next(run)
        j.capture("Before")
        next(run)
        j.capture("Accidental count")
        source = j.read(LIST, "Guests")
        count = op("number", ref(source))
        next(run)
        packs = op("ceildiv", count, c["size"])
        j.capture(
            "Choose room and count supplies",
            "Planner",
            expressions={
                slot(AGENT, "/guests"): count,
                slot(AGENT, "/packs"): packs,
                slot(AGENT, "/cost"): op("times", packs, ref(j.read(AGENT, "/price"))),
                slot(AGENT, "/room"): op("if", op("atleast", count, 55), "Hall", "Lounge"),
            },
        )
        total = ref(j.read(AGENT, "/packs"))
        text = op("text", total)
        independent = str(math.ceil(c["typo"] / c["size"]))
        next(run)
        j.capture(
            "Stage orders",
            "Buyer",
            expressions={
                slot(BOOK, "Cases / Quantity"): text,
                slot(BOOK, "Ribbons / Quantity"): op("if", var("ribbons"), text, independent),
                slot(MAIL, "Subject"): op(
                    "concat",
                    "For ",
                    op("text", ref(j.read(AGENT, "/guests"))),
                    " people in ",
                    ref(j.read(AGENT, "/room")),
                ),
            },
            variables={"ribbons": binary("One ribbon per case?", "Yes", "No")},
        )
        actual = next(run)
        if c["later"]:
            j.capture(
                "Agreed on later pickup and changed the price",
                "Organizer",
                expressions={
                    slot(MAIL, "Subject"): op(
                        "concat", "Updated pickup. ", ref(j.read(MAIL, "Subject"))
                    ),
                    slot(AGENT, "/cost"): op("times", total, c["new_price"]),
                },
            )
        before = digest(folder)
        changed = {k for k in actual if actual[k] != desired[k]}
        files = {k[0] for k in changed}
        candidates = {
            "whole_snapshot": old,
            "restore_right_files": {k: old[k] if k[0] in files else v for k, v in actual.items()},
            "restore_right_fields": {k: old[k] if k in changed else v for k, v in actual.items()},
            "root_only": {k: desired[k] if k == (LIST, "Guests") else v for k, v in actual.items()},
            "replace_matching_number": {
                k: replace_number(v, c["typo"], c["correct"]) for k, v in actual.items()
            },
        }
        req = {"kind": "undo", "event": source, "infer": False}
        tentative = preview(j, req)
        candidates["unanimous_preview_only"] = {
            **actual,
            **{(e["path"], e["field"]): e["after"] for e in tentative["changes"]},
        }
        answers = {"ribbons": int(not c["derived"])} if tentative["question"] else {}
        p = preview(j, req, answers)
        assert p["ready"] and digest(folder) == before
        done = apply_plan(j, req, answers, p["approval"])
        candidates["unwind_with_scripted_answer"] = read(folder)
        verified = verify(receipt(j, done["id"], True), j.head)
        assert verified["changes"] == len(changed)
        assert read(folder) == desired, (
            index,
            {k: (actual[k], read(folder)[k], desired[k]) for k in changed},
        )
        rev = {"kind": "reverse", "id": done["id"]}
        q = preview(j, rev)
        assert q["ready"]
        back = apply_plan(j, rev, {}, q["approval"])
        verify(receipt(j, back["id"], True), j.head)
        assert digest(folder) == before
    return {
        "need": len(changed),
        "later": c["later"],
        "questions": len(answers),
        "new_values": sum(desired[k] != old[k] for k in changed),
        "results": {name: score(v, actual, desired) for name, v in candidates.items()},
    }


def main(repetitions=6):
    work = ROOT / ".work"
    work.mkdir(exist_ok=True)
    base = Path(tempfile.mkdtemp(dir=work, prefix="counterfactuals-"))
    rng = random.Random(24213)
    trials = []
    for overwrite, derived, rep in itertools.product((False, True), (False, True), range(repetitions)):
        good = rng.randint(16, 37)
        c = {
            "correct": good,
            "typo": rng.randint(68, 93),
            "price": rng.randint(8, 12),
            "size": rng.randint(4, 10),
            "new_price": rng.randint(13, 19),
            "newest": good + 1,
            "overwrite": overwrite,
            "later": rep != 0,
            "derived": derived,
        }
        trials.append(trial(base, len(trials), c))

    def summary(items):
        return {
            "runs": len(items),
            "target_fields": sum(x["need"] for x in items),
            "targets_absent_from_clean_snapshot": sum(x["new_values"] for x in items),
            "answers": sum(x["questions"] for x in items),
            "methods": {
                name: {metric: sum(t["results"][name][metric] for t in items) for metric in metrics}
                for name, metrics in items[0]["results"].items()
            },
        }

    report = {
        "seed": 24213,
        "setup": "Scripted four-file reference application. All scenarios have the same dependency topology.",
        "scoring": "Corrected reference run supplies evaluator targets. Exact means all 13 parsed fields agree.",
        "information": "Only UNWIND receives versioned operations and the scripted answer. Restore-right baselines get true affected scopes.",
        "combined": summary(trials),
        "with_later_edits": summary([t for t in trials if t["later"]]),
        "controls": summary([t for t in trials if not t["later"]]),
        "verified_repairs": len(trials),
        "byte_exact_reversals": len(trials),
    }
    print(json.dumps(report, indent=2))
    if repetitions == 6:
        (ROOT / "evidence/benchmark.json").write_text(json.dumps(report, indent=2) + "\n")
    for f in base.rglob("*"):
        if f.is_file():
            f.unlink()


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 6)
