"""A retrospective recovery with files authored outside the engine.

Run on macOS with openpyxl. A Git repository, .docx, .xlsx and .eml are
created from scratch before importing UNWIND or starting its journal.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from pathlib import Path

import openpyxl
from openpyxl.styles import Font, PatternFill

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
WORK = ROOT / ".work"
WORK.mkdir(mode=0o700, exist_ok=True)


def git(cwd, *args):
    return subprocess.check_output(
        [
            "git",
            "-c",
            "commit.gpgSign=false",
            "-c",
            "user.name=UNWIND test",
            "-c",
            "user.email=local@example.test",
            "-c",
            "core.hooksPath=/dev/null",
            *args,
        ],
        cwd=cwd,
        env={"PATH": "/usr/bin:/bin", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull},
    ).strip()


def invitation(folder, people, tail):
    body = f"Food drive\nPrepare {people} lunch boxes for volunteers.\n{tail}\n".encode()
    raw = subprocess.check_output(
        ["/usr/bin/textutil", "-convert", "docx", "-stdin", "-stdout", "-format", "txt"], input=body
    )
    (folder / "Brief.docx").write_bytes(raw)


def draft(folder, n, other):
    e = EmailMessage()
    e["X-Unsent"] = "1"
    e["From"] = "organizer@example.test"
    e["To"] = "cook@example.test"
    e["Subject"] = f"Please pack {n} lunches"
    e.set_content("Set aside one vegetarian lunch.\n" + other + "\n", charset="utf-8", cte="8bit")
    (folder / "Order.eml").write_bytes(e.as_bytes(policy=policy.SMTP))


def write(folder, n):
    (folder / "Volunteer list.md").write_text(f"Volunteers: {n}\nTime: 12 pm\n")
    invitation(folder, n, "See you soon.")
    book = openpyxl.Workbook()
    page = book.active
    page.title = "Supplies"
    page.append(["Expense", "Dollars"])
    page.append(["Lunch", n * 23 + 117])
    page.append(["Ice", 18])
    page["B2"].font = Font(name="Helvetica", bold=True, color="013451")
    page["B2"].number_format = '"$"#,##0'
    page["B2"].fill = PatternFill(patternType="solid", fgColor="EDF6FA")
    page.column_dimensions["A"].width = 30
    book.save(folder / "Expense sheet.xlsx")
    draft(folder, n, "Thanks.")
    with (folder / "Setup.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerows([["Item", "Count", "Color"], ["Plates", n, "White"], ["Chairs", 81, "Black"]])


def manifest(folder):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.iterdir() if p.is_file()}


def check(condition, label):
    if not condition:
        raise AssertionError(label)


def experiment():
    base = Path(tempfile.mkdtemp(prefix="integration-", dir=WORK))
    folder = base / "Volunteer day"
    folder.mkdir(mode=0o700)
    git(folder, "init", "-q")
    for n in (20, 32, 45, 81):
        write(folder, n)
        git(
            folder,
            "add",
            "--",
            "Brief.docx",
            "Volunteer list.md",
            "Expense sheet.xlsx",
            "Setup.csv",
            "Order.eml",
        )
        git(folder, "commit", "-qm", f"Updated the volunteer count to {n}")
    # Uncommitted, independent changes made after the wrong count spread.
    invitation(folder, 81, "Bring the banner from Lina's car.")
    draft(folder, 81, "Please deliver at the west door.")
    w = openpyxl.load_workbook(folder / "Expense sheet.xlsx")
    w.active["B3"] = 26
    w.save(folder / "Expense sheet.xlsx")
    w.close()
    (folder / "Volunteer list.md").write_text("Volunteers: 81\nTime: 1 pm\n")
    (folder / "Setup.csv").write_bytes((folder / "Setup.csv").read_bytes().replace(b"White", b"Amber"))
    first = manifest(folder)
    git_head = git(folder, "rev-parse", "HEAD")
    git_index = (folder / ".git/index").read_bytes()
    from unwind.git_history import import_history, read_history
    from unwind.journal import Journal
    from unwind.planner import apply_plan, catalog, preview, receipt
    from verify_receipt import verify

    with Journal(base / "private", folder, create=True) as j:
        snapshots = read_history(j.folder, 30)
        import_history(j, snapshots)
        check(len(snapshots) == 4, "commit count")
        query = "I entered 81 volunteers instead of 45"
        found = catalog(j, query)
        check(found[0]["path"] == "Volunteer list.md", "ranked source")
        req = {"event": found[0]["id"]}
        pre = preview(j, req)
        questions = []
        answers = {}
        p = pre
        while p["question"]:
            q = p["question"]
            yes = next(o for o in q["options"] if not o["label"].startswith("Keep "))
            questions.append(
                {"asked": q["question"], "answer": yes["label"], "support": q.get("examples", [])}
            )
            answers[q["key"]] = yes["index"]
            p = preview(j, req, answers)
        check(len(p["writes"]) == 5 and len(p["changes"]) == 5 and p["ready"], "coverage")
        check(manifest(folder) == first, "preview touched a document")
        r = apply_plan(j, req, answers, p["approval"])
        proof = verify(receipt(j, r["id"], True))
        content = subprocess.check_output(
            ["/usr/bin/textutil", "-convert", "txt", "-stdout", str(folder / "Brief.docx")]
        ).decode()
        check(
            content
            == "Food drive\nPrepare 45 lunch boxes for volunteers.\nBring the banner from Lina's car.\n",
            "word text",
        )
        book = openpyxl.load_workbook(folder / "Expense sheet.xlsx")
        page = book.active
        check(
            page.title == "Supplies" and page["B2"].value == 1152 and page["B3"].value == 26,
            "Excel values",
        )
        check(
            page["B2"].font.bold
            and page["B2"].number_format == '"$"#,##0'
            and page["B2"].fill.fgColor.rgb.endswith("EDF6FA")
            and page.column_dimensions["A"].width == 30,
            "Excel style",
        )
        book.close()
        msg = BytesParser(policy=policy.default).parsebytes((folder / "Order.eml").read_bytes())
        check(
            msg["Subject"] == "Please pack 45 lunches"
            and msg["X-Unsent"] == "1"
            and "west door" in msg.get_content(),
            "email",
        )
        with (folder / "Setup.csv").open(newline="") as f:
            rows = list(csv.reader(f))
        check(rows[1:] == [["Plates", "45", "Amber"], ["Chairs", "81", "Black"]], "CSV")
        check((folder / "Volunteer list.md").read_text() == "Volunteers: 45\nTime: 1 pm\n", "Markdown")
        changed = manifest(folder)
        reverse = {"kind": "reverse", "id": r["id"]}
        back = preview(j, reverse)
        r2 = apply_plan(j, reverse, {}, back["approval"])
        verify(receipt(j, r2["id"], True))
        check(manifest(folder) == first, "exact reversal")
        check(
            git(folder, "rev-parse", "HEAD") == git_head
            and (folder / ".git/index").read_bytes() == git_index,
            "Git mutated",
        )
    report = {
        "source": "Four Git commits plus edits in the working tree before UNWIND was installed in the folder",
        "query": query,
        "ranked_source": found[0]["path"],
        "revisions": len(snapshots),
        "readers": [
            "macOS textutil",
            git(folder, "--version").decode(),
            f"openpyxl {openpyxl.__version__}",
            "Python email.parser",
            "Python csv",
            "standalone receipt verifier",
        ],
        "questions": questions,
        "fields": proof["changes"],
        "files": proof["files"],
        "total_dollars": {"current": 81 * 23 + 117, "proposed": 45 * 23 + 117},
        "first_digests": first,
        "after_digests": changed,
        "preserved": [
            "Banner pickup sentence",
            "Delivery door",
            "Ice cost",
            "Cell style",
            "Volunteer time",
            "Plate color",
            "81 unrelated chairs",
            "Git HEAD",
            "Git index",
        ],
        "all_document_bytes_restored": True,
    }
    (ROOT / "evidence/apps.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return report


if __name__ == "__main__":
    os.umask(0o077)
    experiment()
