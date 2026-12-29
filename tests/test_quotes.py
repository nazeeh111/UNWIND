"""First-use recovery from files, including negative evidence and independent save order."""

from __future__ import annotations

import copy
import itertools
import os
from pathlib import Path

from tests.test_engine import Local
from unwind import Stop
from unwind.examples import draft, excel
from unwind.intent import quote_request, suggest
from unwind.journal import Journal, seal
from unwind.planner import apply_plan, preview, receipt
from unwind.quote_fields import placements
from unwind.service import dispatch
from verify_receipt import verify

PROMPT = "I entered 60 instead of 16. Keep the negotiated discount."
LETTER = "Proposal.eml"
BOOK = "Print costs.xlsx"
NOTE = "Estimate.txt"


def version(index):
    q, cut = [(16, 0), (60, 0), (60, 72)][index]
    total = 12 * q - cut
    return {
        NOTE: (
            f"Print run\nUnits: {q}\nUnit price: $12\nSubtotal: ${q * 12}\n"
            f"Discount: ${cut}\nTotal: ${total}\nReference: 60\n"
            + ("Please check whether to include 60 ribbons.\nFinish: Matte\n" if index == 2 else "")
        ).encode(),
        BOOK: excel(
            [
                ("Quantity", q),
                ("Unit cost", 12),
                ("Gross", 12 * q),
                ("Discount", cut),
                ("Total", total),
                ("Room", 60),
                ("Time", "Thursday" if index == 2 else "Tuesday"),
            ],
            "Run",
        ),
        LETTER: draft(
            "test",
            f"Order of {q} posters",
            [
                f"Your {q} posters come to ${total}.00. Collect in room 60.",
                "The new cover is ready." if index == 2 else "Waiting for the cover.",
            ],
        ),
    }


def install(home, pattern):
    dirs = []
    for n, (a, b, c) in enumerate(pattern):
        d = home / f"revision-{n}"
        d.mkdir()
        dirs.append(d)
        for file, k in [(NOTE, a), (BOOK, b), (LETTER, c)]:
            if k is not None:
                (d / file).write_bytes(version(k)[file])
    return dirs


def snapshot(dirs):
    return {p: p.read_bytes() for d in dirs for p in d.iterdir()}


def attach(home, dirs):
    return dispatch(
        home / "private",
        {"cmd": "connect", "root": str(dirs[-1]), "earlier": [str(x) for x in dirs[:-1]] or None},
    )


class Quotes(Local):
    def exercise(self, dirs):
        original = snapshot(dirs)
        workspace = attach(self.base, dirs)
        with Journal(workspace["historyPath"]) as j:
            first = suggest(j, PROMPT)
            request = first["request"]
            self.assertEqual(request["kind"], "quote")
            p = preview(j, request)
            self.assertFalse(p["ready"])
            self.assertIsNone(p["approval"])
            self.assertEqual(p["writes"], {})
            self.assertEqual(p["question"]["key"], "quote.terms")
            self.assertEqual(p["question"]["worst"], 1)
            self.assertEqual(p["quote"]["possibilities"]["rate"]["total"], 17280)
            self.assertEqual(p["quote"]["possibilities"]["fixed"]["total"], 12000)
            chosen = {"quote.terms": 1}
            settled = preview(j, request, chosen)
            self.assertEqual(snapshot(dirs), original)
            self.assertTrue(settled["ready"], settled["errors"])
            self.assertEqual(set(settled["writes"]), {NOTE, BOOK, LETTER})
            self.assertIsNone(settled["question"])
            with self.assertRaises(Stop):
                apply_plan(j, request, {"quote.terms": 0}, settled["approval"])
            with self.assertRaises(Stop):
                preview(j, request, {"quote.terms": True})
            self.assertEqual(snapshot(dirs), original)
            done = apply_plan(j, request, chosen, settled["approval"])
            full = receipt(j, done["id"], True)
            self.assertEqual(verify(full, j.head)["quote"]["total_cents"], 17280)
            self.assertEqual(
                (dirs[-1] / NOTE).read_text(),
                (
                    "Print run\nUnits: 16\nUnit price: $12\nSubtotal: $192\nDiscount: $19.20\n"
                    "Total: $172.80\nReference: 60\nPlease check whether to include 60 ribbons.\nFinish: Matte\n"
                ),
            )
            self.assertIn(
                b"Your 16 posters come to $172.80. Collect in room 60.",
                (dirs[-1] / LETTER).read_bytes(),
            )
            self.assertIn(b"The new cover is ready.", (dirs[-1] / LETTER).read_bytes())
            self.assertEqual(j.verify_current()[BOOK].fields["sheet1!B5"], "172.8")
            for path, raw in original.items():
                if path.parent != dirs[-1] or path.name not in {NOTE, BOOK, LETTER}:
                    self.assertEqual(path.read_bytes(), raw)
            forged = copy.deepcopy(full)
            prep = forged["prepare"]
            prep["plan"]["quote"]["saved"][0]["unit"] += 1
            prep["approval"] = forged["commit"]["approval"] = seal(prep["plan"])
            forged["commit"]["parent"] = seal(prep)
            forged["digest"] = seal(forged["commit"])
            with self.assertRaisesRegex(ValueError, "quote arithmetic"):
                verify(forged)
            before = full["prepare"]["plan"]["quote"]["sources"][0]["files"][NOTE]
            del full["objects"][before]
            with self.assertRaises((KeyError, ValueError)):
                verify(full)
            undo = {"kind": "reverse", "id": done["id"]}
            reversal = preview(j, undo)
            self.assertTrue(reversal["ready"], reversal["errors"])
            r = apply_plan(j, undo, {}, reversal["approval"])
            self.assertTrue(verify(receipt(j, r["id"], True))["checked"])
            self.assertEqual(snapshot(dirs), original)

    def test_staggered_saves_never_synced_at_the_mistake(self):
        self.exercise(install(self.base, [(0, 0, 0), (1, 0, 0), (2, 1, 0), (2, 2, 1), (2, 2, 2)]))

    def test_mixed_folder_with_no_global_version_numbers(self):
        d = self.base / "loose"
        d.mkdir()
        for name, numbers in ((NOTE, [1, 7]), (BOOK, [3, 11]), (LETTER, [4, 10])):
            for i, n in enumerate(numbers):
                old = Path(name)
                file = d / f"{old.stem} v{n}{old.suffix}"
                file.write_bytes(version(i)[name])
                os.utime(file, (110000 - n, 110000 - n))
            (d / name).write_bytes(version(2)[name])
        self.exercise([d])

    def test_missing_draft_evidence_cannot_be_guessed(self):
        dirs = install(self.base, [(0, 0, 0), (1, 1, None), (2, 2, 2)])
        with Journal(attach(self.base, dirs)["historyPath"]) as j:
            req = quote_request(j, PROMPT)["request"]
            before = preview(j, req)
            self.assertEqual(before["question"]["key"], "quote.terms")
            self.assertGreaterEqual(len(before["quote"]["ranking"]), 2)
            p = preview(j, req, {"quote.terms": 0})
            self.assertNotIn(LETTER, p["writes"])
            self.assertTrue(any(x["path"] == LETTER for x in p["quote"]["held"]))
            done = apply_plan(j, req, {"quote.terms": 0}, p["approval"])
            self.assertTrue(verify(receipt(j, done["id"], True))["checked"])
            self.assertEqual((dirs[-1] / LETTER).read_bytes(), version(2)[LETTER])

    def test_first_use_rejects_duplicate_folders_before_storing_history(self):
        dirs = install(self.base, [(0, 0, 0), (1, 1, 1), (2, 2, 2)])
        before = snapshot(dirs)
        for sources in [[dirs[0], dirs[0], dirs[2]], [dirs[-1], dirs[-1]]]:
            with self.assertRaises(Stop):
                attach(self.base, sources)
        self.assertEqual(snapshot(dirs), before)
        self.assertFalse(list((self.base / "private").rglob("*.sqlite")))

    def test_per_cell_coincidences_and_mismatched_terms(self):
        dirs = install(self.base, [(0, 0, 0), (1, 1, 1), (2, 2, 2)])
        now = dirs[-1] / NOTE
        now.write_text(now.read_text().replace("Discount: $72", "Discount: $69"))
        original = snapshot(dirs)
        with Journal(attach(self.base, dirs)["historyPath"]) as j:
            req = quote_request(j, PROMPT)["request"]
            with self.assertRaisesRegex(Stop, "consistent"):
                preview(j, req)
            self.assertEqual(snapshot(dirs), original)

    def test_all_small_alignment_supports(self):
        for height, width in ((1, 3), (2, 3), (3, 4)):
            for mask in itertools.product([False, True], repeat=width * height):
                allowed = [mask[i : i + width] for i in range(0, len(mask), width)]
                valid = [
                    p
                    for p in itertools.combinations(range(width), height)
                    if all(allowed[i][k] for i, k in enumerate(p))
                ]
                count, support = placements(allowed)
                self.assertEqual(count, len(valid))
                self.assertEqual(support, [sorted({p[i] for p in valid}) for i in range(height)])

    def test_same_motion_is_not_sufficient_even_inside_an_attached_workbook(self):
        dirs = install(self.base, [(0, 0, 0), (1, 1, 1), (2, 2, 2)])
        for i, d in enumerate(dirs):
            q = 16 if i == 0 else 60
            cost = 12 * q
            cut = 72 if i == 2 else 0
            (d / BOOK).write_bytes(
                excel(
                    [
                        ("Quantity", q),
                        ("Unit price", 12),
                        ("Gross", cost),
                        ("Discount", cut),
                        ("Total", cost - cut),
                        ("Staffing", q),
                        ("Other department", cost),
                    ]
                )
            )
            (d / LETTER).write_bytes(
                draft(
                    "test",
                    f"Order of {q} posters",
                    [f"Your {q} posters cost ${cost - cut}.", f"We have {q} drivers."],
                )
            )
        with Journal(attach(self.base, dirs)["historyPath"]) as j:
            req = quote_request(j, PROMPT)["request"]
            p = preview(j, req, {"quote.terms": 0})
            fields = {(x["path"], x["field"]) for x in p["changes"]}
            self.assertTrue(p["ready"])
            self.assertIn((LETTER, "Body 1"), fields)
            self.assertFalse(fields & {(BOOK, "sheet1!B6"), (BOOK, "sheet1!B7"), (LETTER, "Body 2")})
            self.assertTrue(
                {"sheet1!B6", "sheet1!B7", "Body 2"} <= {x["field"] for x in p["quote"]["held"]}
            )

    def test_conflicting_quote_stops_preparation(self):
        dirs = install(self.base, [(0, 0, 0), (1, 1, 1), (2, 2, 2)])
        note = dirs[-1] / NOTE
        note.write_text(note.read_text().replace("$648", "$649"))
        with Journal(attach(self.base, dirs)["historyPath"]) as j:
            req = quote_request(j, PROMPT)["request"]
            with self.assertRaisesRegex(Stop, "disagrees"):
                preview(j, req, {"quote.terms": 0})
            self.assertFalse(j.pending)

    def test_conflicting_draft_held_as_a_whole(self):
        dirs = install(self.base, [(0, 0, 0), (1, 1, 1), (2, 2, 2)])
        draft_file = dirs[-1] / LETTER
        special = draft_file.read_bytes().replace(b"$648", b"$649")
        draft_file.write_bytes(special)
        with Journal(attach(self.base, dirs)["historyPath"]) as j:
            req = quote_request(j, PROMPT)["request"]
            ans = {"quote.terms": 0}
            p = preview(j, req, ans)
            self.assertNotIn(LETTER, p["writes"])
            self.assertTrue(any(x["field"] == "Entire draft" for x in p["quote"]["held"]))
            result = apply_plan(j, req, ans, p["approval"])
            self.assertTrue(verify(receipt(j, result["id"], True))["checked"])
            self.assertEqual(draft_file.read_bytes(), special)

    def test_inserted_paragraph_before_a_live_amount(self):
        dirs = install(self.base, [(0, 0, 0), (1, 1, 1), (2, 2, 2)])
        f = dirs[-1] / LETTER
        f.write_bytes(f.read_bytes().replace(b"Your", b"Keep the later line.\r\nYour"))
        with Journal(attach(self.base, dirs)["historyPath"]) as j:
            req = quote_request(j, PROMPT)["request"]
            ans = {"quote.terms": 1}
            p = preview(j, req, ans)
            self.assertIn("Body 2", {x["field"] for x in p["changes"]})
            result = apply_plan(j, req, ans, p["approval"])
            self.assertIn(b"Keep the later line.\r\nYour 16 posters", f.read_bytes())
            self.assertTrue(verify(receipt(j, result["id"], True))["checked"])

    def test_stated_terms_cannot_be_overruled_by_an_answer(self):
        dirs = install(self.base, [(0, 0, 0), (1, 1, 1), (2, 2, 2)])
        with Journal(attach(self.base, dirs)["historyPath"]) as j:
            first = quote_request(j, "We need 16 posters, not 60. Keep the agreed 10% discount.")[
                "request"
            ]
            self.assertEqual(first["agreement"]["policy"], "rate")
            p = preview(j, first)
            self.assertEqual(p["quote"]["result"]["total"], 17280)
            self.assertTrue(p["question"]["key"].startswith("quote.draft."))
            with self.assertRaises(Stop):
                preview(j, first, {"quote.terms": 0})
            second = quote_request(j, "My quote had 60 instead of 16. Keep $72 off.")["request"]
            self.assertEqual(preview(j, second)["quote"]["result"]["total"], 12000)
            wrong = quote_request(j, "I entered 60 instead of 16, keep the 12% discount")["request"]
            with self.assertRaisesRegex(Stop, "stated discount"):
                preview(j, wrong)
            ans = {p["question"]["key"]: 0}
            p = preview(j, first, ans)
            self.assertTrue(p["ready"])
            done = apply_plan(j, first, ans, p["approval"])
            self.assertTrue(verify(receipt(j, done["id"], True))["checked"])

    def test_priority_and_mixed_sentence_integrity(self):
        with self.open_sample("quote") as j:
            spec = quote_request(j, "I put 42 instead of 24 on the quote")["request"]
            p = preview(j, spec, detail=True)
            self.assertNotIn("proof", p)
            self.assertIsNone(p["quote"]["result"])
            self.assertFalse({e["id"] for e in p["roots"]} & {e["id"] for e in p["alternatives"]})
            ranking = p["quote"]["ranking"]
            self.assertEqual(len(ranking), 2)
            self.assertEqual((ranking[0]["spreadCents"], ranking[0]["moneyFields"]), (2700, 5))
            self.assertIn("sleeves", ranking[1]["question"])
            self.assertFalse(ranking[1]["settlesPrice"])
            self.assertEqual(ranking[1]["fields"], 1)
            self.assertTrue(any(h["text"] == "42" for h in p["quote"]["held"]))
            with self.assertRaises(Stop):
                preview(j, spec, {ranking[1]["key"]: 0})
            yes = {"quote.terms": 1}
            full = preview(j, spec, yes)
            result = apply_plan(j, spec, yes, full["approval"])
            self.assertTrue(verify(receipt(j, result["id"], True))["checked"])
            self.assertIn("42 presentation sleeves", (j.folder.path / "Studio quote.md").read_text())
            raw = (j.folder.path / "Reply.eml").read_bytes()
            self.assertIn(b"24 enamel mugs for a total of $324.00. Collect from Dock 42.", raw)
            self.assertIn(b"X-Unsent: 1", raw)

    def test_missing_copies_handle_partial_evidence_and_preserve_versioned_files(self):
        dirs = install(self.base, [(0, 0, 0), (1, 1, 1), (2, 2, 2)])
        for n, d in enumerate(dirs[:-1]):
            (d / "Prior notes.md").write_text("Unrelated old-only work. " + str(n))
        state = attach(self.base, dirs)
        with Journal(state["historyPath"]) as j:
            self.assertTrue(all("Prior notes.md" not in v["files"] for v in j.snapshots))
            spec = quote_request(j, "The quantity on the estimate was wrong")["request"]
            self.assertEqual(spec["quantity"], 16)
            ans = {"quote.terms": 0}
            p = preview(j, spec, ans)
            self.assertNotIn("Prior notes.md", str(p))
            self.assertEqual(len(p["quote"]["streams"]), 3)
            self.assertEqual(len(p["writes"]), 3)
            done = apply_plan(j, spec, ans, p["approval"])
            self.assertNotIn("Prior notes.md", str(receipt(j, done["id"], True)))

    def test_coherent_price_with_only_a_later_count_uncertain(self):
        dirs = install(self.base, [(0, 0, None), (1, 1, None), (2, 2, None)])
        for d in dirs:
            path = d / NOTE
            path.write_text(path.read_text().replace("Discount:", "Flat discount:"))
        with Journal(attach(self.base, dirs)["historyPath"]) as j:
            req = quote_request(j, PROMPT)["request"]
            plan = preview(j, req)
            key = plan["question"]["key"]
            self.assertTrue(key.startswith("quote.mention"))
            self.assertIn("ribbons", plan["question"]["question"])
            self.assertEqual(plan["quote"]["policy"], "fixed")
            self.assertFalse(plan["ready"])
            chosen = {key: 0}
            accepted = preview(j, req, chosen)
            self.assertTrue(accepted["ready"])
            result = apply_plan(j, req, chosen, accepted["approval"])
            self.assertTrue(verify(receipt(j, result["id"], True))["checked"])
            self.assertIn("16 ribbons", (dirs[-1] / NOTE).read_text())

    def test_distinct_named_counts_with_identical_histories(self):
        dirs = install(self.base, [(0, 0, 0), (1, 1, 1), (2, 2, 2)])
        for i, p in enumerate(dirs):
            note = p / NOTE
            note.write_text(f"Staff count: {60 if i else 16}\n" + note.read_text())
        with Journal(attach(self.base, dirs)["historyPath"]) as j:
            spec = quote_request(j, PROMPT)["request"]
            p = preview(j, spec, {"quote.terms": 1})
            self.assertEqual(spec["event"], j.read(NOTE, "Units"))
            self.assertNotIn("Staff count", {entry["field"] for entry in p["changes"]})
            self.assertIn("Staff count", {entry["field"] for entry in p["quote"]["held"]})
            done = apply_plan(j, spec, {"quote.terms": 1}, p["approval"])
            self.assertTrue(verify(receipt(j, done["id"], True))["checked"])
            self.assertIn("Staff count: 60", (dirs[-1] / NOTE).read_text())

    def test_conflict_in_same_item_count_prevents_any_draft_change(self):
        dirs = install(self.base, [(0, 0, 0), (1, 1, 1), (2, 2, 2)])
        draft_file = dirs[-1] / LETTER
        draft_file.write_bytes(draft_file.read_bytes().replace(b"Your 60 posters", b"Your 61 posters"))
        with Journal(attach(self.base, dirs)["historyPath"]) as j:
            spec = quote_request(j, PROMPT)["request"]
            for answer in (0, 1):
                p = preview(j, spec, {"quote.terms": answer})
                self.assertTrue(p["ready"])
                self.assertNotIn(LETTER, p["writes"])
                self.assertIn("Entire draft", {x["field"] for x in p["quote"]["held"]})

    def test_conflict_must_not_degrade_to_a_single_field_suggestion(self):
        dirs = install(self.base, [(0, 0, 0), (1, 1, 1), (2, 2, 2)])
        with Journal(attach(self.base, dirs)["historyPath"]) as j:
            with self.assertRaisesRegex(Stop, "one intended discount"):
                suggest(j, "I entered 60 instead of 16 on the quote. Keep $72 off and 10% off.")
