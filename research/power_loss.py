"""Abruptly exit children at journal boundaries, reopen with independent readers.

These are process deaths and lost acknowledgements. They do not simulate a
power cut in the drive or prove hardware durability.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from unwind import Stop
from unwind.causal import ref
from unwind.journal import Journal, slot
from unwind.planner import apply_plan, preview, receipt
from verify_receipt import verify


def manifest(folder):
    return {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in folder.iterdir()
        if p.suffix == ".md"
    }


def child(store, stage, count):
    request = {"event": "s3.0"}
    seen = 0

    def fail(step, name):
        nonlocal seen
        if step == stage:
            seen += 1
            if seen == count:
                os._exit(76)

    with Journal(store) as j:
        apply_plan(j, request, {}, preview(j, request)["approval"], fail)
    raise RuntimeError("unreached fault point")


def trial(parent, index, stage, count, action):
    folder = parent / f"files-{index}"
    folder.mkdir()
    store = parent / f"ledger-{index}"
    for i in range(3):
        (folder / f"{i}.md").write_text(f"Place: Maple\nMessage: original {i}\n")
    with Journal(store, folder, create=True) as j:
        j.capture("Original")
        (folder / "0.md").write_text("Place: Oak\nMessage: original 0\n")
        j.capture("Wrong hall")
        for i in (1, 2):
            (folder / f"{i}.md").write_text(f"Place: Oak\nMessage: edited {i}\n")
            j.capture(
                "Copied the venue",
                "Setup helper",
                expressions={slot(f"{i}.md", "Place"): ref(j.read(f"{i - 1}.md", "Place"))},
            )
        before = manifest(folder)
        proposal = preview(j, {"event": "s3.0"})
        if len(proposal["writes"]) != 3:
            raise AssertionError(proposal)
        after = proposal["writes"]
    proc = subprocess.run(
        [sys.executable, "-B", __file__, "--kill", str(store), stage, str(count)],
        capture_output=True,
        timeout=180,
    )
    if proc.returncode != 76:
        raise AssertionError(proc.stderr[-1000:])
    with closing(
        sqlite3.connect((store / "history.sqlite").absolute().as_uri() + "?mode=ro", uri=True)
    ) as db:
        last = json.loads(
            db.execute("SELECT entry FROM events ORDER BY seq DESC LIMIT 1").fetchone()[0]
        )
    # Observe the bytes before requesting any further effects.
    midway = manifest(folder)
    statuses = {
        name: ("before" if before[name] == digest else "after" if after[name] == digest else "unknown")
        for name, digest in midway.items()
    }
    if "unknown" in statuses.values():
        raise AssertionError(statuses)
    with Journal(store) as j:
        ops = []
        if last["kind"] == "commit":
            if j.pending or midway != after:
                raise AssertionError("lost acknowledgement")
            if stage != "committed":
                raise AssertionError("late exit")
            try:
                j.resolve(last["id"], "finish")
            except Stop:
                pass
            else:
                raise AssertionError("accepted duplicate resolution")
        else:
            actual = j.inspect_pending()
            if statuses != actual["files"]:
                raise AssertionError("misclassified partial repair")
            if "preserve" in actual["choices"]:
                if stage != "writing":
                    raise AssertionError("Unexpected staged residue")
                preserved = j.resolve(last["id"], "preserve", actual["choices"]["preserve"]["approval"])
                for retained in preserved["copies"].values():
                    if not (folder / retained).read_bytes():
                        raise AssertionError("missing preserved prefix")
                actual = j.inspect_pending()
            j.resolve(
                last["id"],
                action,
                actual["choices"][action]["approval"],
                lambda step, name: ops.append(name) if step == "swapped" else None,
            )
            expected = {
                f for f, s in statuses.items() if s != ("after" if action == "finish" else "before")
            }
            if set(ops) != expected or len(ops) != len(expected):
                raise AssertionError("repeated effect")
        if j.pending or manifest(folder) != (after if action == "finish" else before):
            raise AssertionError("wrong recovery")
        j.verify_current()
        if list(folder.glob(".unwind-*")):
            raise AssertionError("staging residue")
        commits = [e for e in j.log if e["kind"] == "commit"]
        if len(commits) != (1 if action == "finish" else 0):
            raise AssertionError("commit count")
        if commits:
            verify(receipt(j, commits[0]["id"], True))
    return {
        "exit": stage,
        "occurrence": count,
        "resume": action,
        "already_swapped": sum(s == "after" for s in statuses.values()),
        "swaps_on_resume": len(ops),
        "verified": True,
    }


def run():
    import tempfile

    base = Path(tempfile.mkdtemp(prefix="power-", dir=ROOT / ".work"))
    cases = []
    for stage, n in [
        ("prepared", 1),
        ("writing", 3),
        ("content", 3),
        ("staged", 3),
        ("swapped", 3),
        ("verified", 1),
        ("committed", 1),
    ]:
        for k in range(1, n + 1):
            for action in ["finish"] if stage == "committed" else ["finish", "reverse"]:
                row = trial(base, len(cases), stage, k, action)
                cases.append(row)
                print(json.dumps(row), flush=True)
    (ROOT / "evidence/process-deaths.json").write_text(
        json.dumps(
            {"kind": "abrupt process exit with os._exit", "verified": len(cases), "cases": cases},
            indent=2,
        )
        + "\n"
    )
    for p in base.rglob("*"):
        if p.is_file():
            p.unlink()


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "--kill":
        child(Path(sys.argv[2]), sys.argv[3], int(sys.argv[4]))
    else:
        run()
