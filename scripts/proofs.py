"""Build a local packet of independently checkable fictional repairs."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from unwind.alignment import discover
from unwind.examples import PLAN, create_demo
from unwind.journal import Journal
from unwind.planner import apply_plan, catalog, consider, preview, receipt


def select(j, kind):
    if kind == "rethink":
        from unwind.intent import suggest

        return suggest(j, "The discount was $63 off.")["request"], {}
    if kind == "packing":
        from unwind.intent import quote_request

        return quote_request(j, "We ordered 72 prints, not 96. Keep the negotiated percentage.")[
            "request"
        ], {"quote.inputs": 1}
    if kind == "quote":
        from unwind.intent import quote_request

        return quote_request(j, "The quote had 42 instead of 24")["request"], {"quote.terms": 1}
    if kind == "roster":
        return {**discover(j.verify_current())[0], "partial": True}, {}
    if kind == "passes":
        base = {**discover(j.verify_current())[0], "strategy": "one"}
        q = preview(j, base)["question"]
        return {**base, "partial": True}, {q["key"]: q["options"][0]["index"]}
    if kind == "late":
        offer = next(
            c["origin"]["packet"]
            for c in j.snapshots
            if (c.get("origin") or {}).get("kind") == "exampleOffer"
        )
        base = {"kind": "proposal", "packet": offer}
        return {**base, "defer": preview(j, base)["proposal"]["pending"]}, {}
    if kind == "kits":
        base = {"kind": "undo", "event": j.read("Club.md", "Students")}
        spec = {
            "schema": "unwind.flex/1",
            "levers": [
                {
                    "event": j.read("Club.md", "Teacher kits"),
                    "options": [{"value": str(n), "cost": n} for n in (1, 2, 3)],
                }
            ],
            "limits": [{"event": j.read("Estimate.xlsx", "sheet1!B3"), "atMost": 116}],
        }
        return consider(j, base, spec)["noQuestion"], {}
    if kind in ("seating", "dinner"):
        base = {"kind": "undo", "event": j.read(PLAN, "Guests")}
        if kind == "seating":
            base["honor"] = [c["id"] for c in preview(j, base)["conflicts"]]
            return base, {}
        return base, {"flowers": 0}
    text = "ferry pier" if kind == "harbor" else "key pickup"
    base = {"kind": "undo", "event": catalog(j, text)[0]["id"]}
    q = preview(j, base)["question"]
    return base, ({q["key"]: 1} if q else {})


def run(target):
    work = ROOT / ".work"
    work.mkdir(exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="inspect-", dir=work))
    target.mkdir(parents=True, exist_ok=False, mode=0o700)
    checker = target / "verify_receipt.py"
    shutil.copy(ROOT / "verify_receipt.py", checker)
    report = {}
    lines = [
        "# Inspect a UNWIND recovery",
        "",
        "Every case here uses fictional household or volunteer data. The files are readable. Nothing was sent or booked.",
        "",
        "Each receipt contains the preview, field changes, recorded model, and supporting files. Run Python 3.11 or later inside this directory. The verifier only needs the selected receipt and the Python standard library.",
        "",
        "```sh",
    ]
    for kind in (
        "quote",
        "packing",
        "rethink",
        "seating",
        "kits",
        "late",
        "dinner",
        "roster",
        "passes",
        "harbor",
        "moving",
    ):
        with Journal(create_demo(root / kind, kind)) as j:
            original = j.current.copy()
            request, answers = select(j, kind)
            p = preview(j, request, answers)
            assert p["ready"] and j.current == original, kind
            if kind in ("packing", "quote"):
                assert len(p["writes"]) == 3, (kind, p["quote"]["held"])
            result = apply_plan(j, request, answers, p["approval"])
            fingerprint = j.head
            data = receipt(j, result["id"], True)
            item = target / (kind + ".receipt.json")
            body = json.dumps(data, ensure_ascii=False, indent=2)
            assert str(ROOT) not in body and str(Path.home()) not in body
            item.write_text(body + "\n")
            actual = json.loads(
                subprocess.check_output(
                    [sys.executable, "-IB", str(checker), str(item), "--expect", fingerprint]
                )
            )
            assert actual["checked"] and actual["externally_pinned"]
            lines.append(f"python3 -IB verify_receipt.py {item.name} --expect {fingerprint}")
            reverse = {"kind": "reverse", "id": result["id"]}
            reversal = preview(j, reverse)
            assert reversal["ready"], (kind, reversal["errors"])
            apply_plan(j, reverse, {}, reversal["approval"])
            j.verify_current()
            assert j.current == original, kind
            entry = {k: v for k, v in actual.items() if k not in ("externally_pinned", "digest")}
            entry["byte_exact_reversal"] = True
            report[kind] = entry
            print(kind, entry["changes"], entry["files"], fingerprint, flush=True)
    lines.extend(
        [
            "```",
            "",
            "These example fingerprints travel with the packet. To check your own evidence, save the fingerprint shown at completion separately. A match establishes consistency with that fingerprint. It does not identify an author or guarantee that every relevant operation was recorded.",
            "",
            "The receipt checker’s SHA-256 digest is `"
            + hashlib.sha256(checker.read_bytes()).hexdigest()
            + "`.",
        ]
    )
    (target / "README.md").write_text("\n".join(lines) + "\n")
    (target / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
    for f in root.rglob("*"):
        if f.is_file():
            f.unlink()
    return report


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="a new directory for the verification packet")
    out = parser.parse_args().destination
    if out.exists():
        parser.error("Choose a new folder. Existing evidence is never replaced.")
    run(out)
