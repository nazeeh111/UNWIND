"""Follow-up corrections after a receipt, including independent saved edits."""

from __future__ import annotations

from copy import deepcopy

from tests.test_engine import Local
from tests.test_quote_evidence import reseal
from unwind import Stop
from unwind.causal import op, ref
from unwind.decisions import latest
from unwind.examples import create_demo
from unwind.intent import quote_request, suggest
from unwind.journal import Journal, slot
from unwind.planner import apply_plan, preview, receipt
from unwind.transplant import consensus, transport, words
from verify_receipt import verify


def accept(j, mode=1):
    spec = quote_request(j, "I put 42 mugs instead of 24 on the quote. Keep the discount.")["request"]
    ans = {"quote.terms": mode}
    return apply_plan(j, spec, ans, preview(j, spec, ans)["approval"])


def later(j):
    mail = j.folder.path / "Reply.eml"
    mail.write_bytes(
        mail.read_bytes()
        .replace(b"We can supply", b"I am pleased to confirm we can supply")
        .replace(b"Collect from", b"The side entrance is now open. Collect from")
    )
    j.capture("Rewrote the note for the client")


def add_agent(j):
    value = j.read("Costs.xlsx", "sheet1!B5")
    (j.folder.path / "Assistant.json").write_text('{"forecast":648,"packing":"Gold ribbon"}')
    j.capture(
        "New planning estimate",
        "Dispatch assistant",
        expressions={slot("Assistant.json", "/forecast"): op("times", ref(value), 2)},
        external=[
            {
                "id": "sent.1",
                "label": "Estimate shared",
                "reads": [value],
                "status": "sent",
                "simulated": True,
            }
        ],
    )


class CompletedDecisions(Local):
    def test_reverse_past_later_rewriting(self):
        with self.open_sample("quote") as j:
            first = accept(j)
            later(j)
            previous = j.current
            req = {"kind": "reverse", "id": first["id"]}
            offer = preview(j, req)
            self.assertTrue(offer["ready"])
            self.assertTrue(offer["reversal"]["transferred"])
            result = apply_plan(j, req, {}, offer["approval"])
            self.assertEqual(
                j.verify_current()["Reply.eml"].fields["Body 2"],
                "I am pleased to confirm we can supply 42 enamel mugs for a total of $567.00. The side entrance is now open. Collect from Dock 42.",
            )
            self.assertTrue(verify(receipt(j, result["id"], True), j.head)["checked"])
            back = {"kind": "reverse", "id": result["id"]}
            again = apply_plan(j, back, {}, preview(j, back)["approval"])
            self.assertTrue(verify(receipt(j, again["id"], True))["checked"])
            self.assertEqual(j.current, previous)

    def test_change_agreement_after_rewriting_and_an_agent(self):
        with self.open_sample("quote") as j:
            first = accept(j)
            later(j)
            add_agent(j)
            original = j.current
            req = {"kind": "revise", "id": first["id"], "policy": "fixed"}
            p = preview(j, req)
            self.assertTrue(p["ready"])
            self.assertEqual(p["decision"]["result"]["total"], 29700)
            self.assertEqual(p["external"][0]["status"], "sent")
            self.assertEqual(
                set(p["writes"]), {"Costs.xlsx", "Studio quote.md", "Reply.eml", "Assistant.json"}
            )
            self.assertEqual(j.current, original)
            result = apply_plan(j, req, {}, p["approval"])
            docs = j.verify_current()
            self.assertEqual(
                docs["Reply.eml"].fields["Body 2"],
                "I am pleased to confirm we can supply 24 enamel mugs for a total of $297.00. The side entrance is now open. Collect from Dock 42.",
            )
            self.assertEqual(
                docs["Assistant.json"].fields, {"/forecast": 594, "/packing": "Gold ribbon"}
            )
            self.assertEqual(docs["Costs.xlsx"].fields["sheet1!B4"], 63)
            self.assertEqual(docs["Studio quote.md"].fields["Finish"], "Teal")
            self.assertTrue(verify(receipt(j, result["id"], True), j.head)["checked"])
            with self.assertRaises(Stop):
                apply_plan(j, req, {}, p["approval"])
            rev = {"kind": "reverse", "id": result["id"]}
            undone = apply_plan(j, rev, {}, preview(j, rev)["approval"])
            self.assertEqual(j.current, original)
            self.assertTrue(verify(receipt(j, undone["id"], True))["checked"])

    def test_repeat_price_projections(self):
        with self.open_sample("quote") as j:
            first = accept(j, 0)
            later(j)
            req = {"kind": "revise", "id": first["id"], "quantity": 28}
            p = preview(j, req)
            self.assertEqual(p["decision"]["result"]["total"], 35700)
            result = apply_plan(j, req, {}, p["approval"])
            self.assertTrue(verify(receipt(j, result["id"], True), j.head)["checked"])
            self.assertEqual(latest(j)[0], result["id"])
            again = {"kind": "revise", "id": result["id"], "policy": "rate", "quantity": 30}
            p = preview(j, again)
            self.assertEqual(p["decision"]["result"]["total"], 40500)
            done = apply_plan(j, again, {}, p["approval"])
            self.assertTrue(verify(receipt(j, done["id"], True), j.head)["checked"])
            self.assertIn(
                "30 enamel mugs for a total of $405.00.",
                j.verify_current()["Reply.eml"].fields["Body 2"],
            )

    def test_overlapping_or_ambiguous_changes_hold_the_order(self):
        for i, change in enumerate(
            [
                lambda s: s.replace(b"$324.00", b"$319.00"),
                lambda s: s.replace(b"24 enamel mugs", b"24 team members"),
                lambda s: s.replace(
                    b"We can supply", b"We can supply 24 enamel mugs and we can supply"
                ),
                lambda s: s.replace(b"24 enamel mugs for", b"24 enamel mugs or 24 enamel mugs for"),
            ]
        ):
            with self.subTest(i=i), Journal(create_demo(self.base / str(i), "quote")) as j:
                first = accept(j)
                mail = j.folder.path / "Reply.eml"
                mail.write_bytes(change(mail.read_bytes()))
                j.capture("Potentially overlapping change")
                before = j.current
                for req in (
                    {"kind": "revise", "id": first["id"], "quantity": 30},
                    {"kind": "reverse", "id": first["id"]},
                ):
                    with self.assertRaises(Stop):
                        preview(j, req)
                self.assertEqual(j.current, before)
                self.assertFalse(j.pending)

    def test_ambiguous_duplicate_positions(self):
        self.assertEqual(consensus(list("Xar"), list("Xarar"), [0, 1, 2]), {0: 0, 1: None, 2: None})
        self.assertEqual(consensus(list("aaa"), list("aa"), [0, 1, 2]), {0: None, 1: None, 2: None})
        self.assertEqual(transport("Buy 24 mugs", "Hello, Buy 24 mugs and ship", {1}), {1: 3})
        self.assertEqual(
            [m[0] for m in words("Pay €3,560.80 plus 3%")], ["Pay", "€", "3,560.80", "plus", "3", "%"]
        )

    def test_description_uses_the_approved_agreement(self):
        with self.open_sample("quote") as j:
            first = accept(j)
            for sentence, change in [
                (
                    "I put twenty-four instead of twenty-eight on the quote. Keep the discount.",
                    {"quantity": 28},
                ),
                ("We now need 28. Keep the original discount.", {"quantity": 28}),
                ("We ordered 28 mugs, not 24. Keep the discount.", {"quantity": 28}),
                ("We need 28 on the quote. Keep 10%.", {"quantity": 28, "policy": "rate"}),
                ("The discount was $63 off, not 10%.", {"policy": "fixed"}),
                ("It was $63 off.", {"policy": "fixed"}),
                (
                    "We need 28 on the order. Keep the fixed discount.",
                    {"quantity": 28, "policy": "fixed"},
                ),
            ]:
                with self.subTest(sentence=sentence):
                    r = suggest(j, sentence)
                    self.assertEqual(r["request"], {"kind": "revise", "id": first["id"], **change})
            for sentence in [
                "The discount was $75 off.",
                "The discount was £63 off.",
                "It was 10% off or $63 off.",
                "The discount might be $63 off.",
                "The discount wasn't $63 off.",
                "I put 23 instead of 28 on the quote.",
                "I entered 24 instead of 28 on the quote. We need 31.",
                "We need 28. Keep the $64 discount.",
                "We need 28. Keep the price.",
                "The discount was $63 off. Keep the percentage.",
                "We ordered 28 mugs, not 22. Keep the discount.",
                "The price should be $63.",
                "We need 28.353 on the quote.",
            ]:
                with self.subTest(sentence=sentence), self.assertRaises(Stop):
                    suggest(j, sentence)

    def test_earlier_lock_survives_answer_change(self):
        with self.open_sample("quote") as j:
            req = quote_request(j, "The quote was 42 instead of 24")["request"]
            req["protect"] = [j.read("Studio quote.md", "Discount")]
            ans = {"quote.terms": 0}
            first = apply_plan(j, req, ans, preview(j, req, ans)["approval"])
            again = {"kind": "revise", "id": first["id"], "policy": "fixed", "quantity": 28}
            saved = apply_plan(j, again, {}, preview(j, again)["approval"])
            self.assertTrue(verify(receipt(j, saved["id"], True), j.head)["checked"])
            with self.assertRaisesRegex(Stop, "asked to keep"):
                preview(j, {"kind": "revise", "id": saved["id"], "policy": "rate"})

    def test_later_value_edited_then_retyped_is_not_continuity(self):
        with self.open_sample("quote") as j:
            first = accept(j)
            path = j.folder.path / "Reply.eml"
            raw = path.read_bytes()
            path.write_bytes(raw.replace(b"$324.00", b"$319.00"))
            j.capture("A different price")
            path.write_bytes(raw)
            j.capture("Same number, new edit")
            for req in (
                {"kind": "revise", "id": first["id"], "quantity": 27},
                {"kind": "reverse", "id": first["id"]},
            ):
                with self.assertRaisesRegex(Stop, "Reply.eml"):
                    preview(j, req)

    def test_changed_role_and_adjacent_currency(self):
        cases = [
            ("Order 24 enamel mugs", "Order 24 enamel plates", 1),
            ("A total of $324.00.", "A deposit of $324.00.", 4),
            ("Order 24 enamel mugs", "Order 24% enamel mugs", 1),
            ("Cost £90 today", "Cost $90 today", 2),
        ]
        for before, after, index in cases:
            with self.subTest(after=after), self.assertRaises(Stop):
                transport(before, after, {index})
        self.assertEqual(
            transport("Your 24 enamel mugs", "As agreed, your 24 enamel mugs", {1}), {1: 4}
        )

    def test_rewrite_evidence_includes_overwritten_versions(self):
        with self.open_sample("quote") as j:
            first = accept(j)
            later(j)
            mail = j.folder.path / "Reply.eml"
            mail.write_bytes(mail.read_bytes().replace(b"I am pleased", b"We are happy"))
            j.capture("Change the greeting a second time")
            req = {"kind": "revise", "id": first["id"], "quantity": 30}
            done = apply_plan(j, req, {}, preview(j, req)["approval"])
            data = receipt(j, done["id"], True)
            self.assertTrue(verify(data, j.head)["checked"])
            self.assertEqual(len(data["prepare"]["plan"]["decision"]["saves"]), 2)
            for error in ("source", "file", "omitted", "position", "dollars", "earlier"):
                packet = deepcopy(data)
                d = packet["prepare"]["plan"]["decision"]
                if error == "source":
                    d["source"] = "wrong receipt"
                elif error == "file":
                    d["saves"][0]["hash"] = d["saves"][1]["hash"]
                elif error == "omitted":
                    d["saves"].pop()
                elif error == "position":
                    d["links"][0]["roles"][0]["index"] += 1
                elif error == "dollars":
                    d["result"]["total"] += 1
                else:
                    packet["priorDecision"]["prepare"]["plan"]["quote"]["result"]["total"] += 1
                    reseal(packet["priorDecision"])
                reseal(packet)
                with self.subTest(error=error), self.assertRaises(ValueError):
                    verify(packet)
            self.assertTrue(verify(data, j.head)["checked"])

    def test_try_another_decision_after_reversal(self):
        with self.open_sample("rethink") as j:
            req = suggest(j, "The discount was $63 off.")["request"]
            saved = apply_plan(j, req, {}, preview(j, req)["approval"])
            back = {"kind": "reverse", "id": saved["id"]}
            restored = apply_plan(j, back, {}, preview(j, back)["approval"])
            self.assertEqual(latest(j)[0], restored["id"])
            req = suggest(j, "The quote needs 24 instead of 28. Keep the discount.")["request"]
            p = preview(j, req)
            self.assertEqual(p["decision"]["result"]["total"], 37800)
            done = apply_plan(j, req, {}, p["approval"])
            self.assertEqual(j.verify_current()["Forecast.json"].fields["/forecast"], 756)
            data = receipt(j, done["id"], True)
            self.assertTrue(verify(data, j.head)["checked"])
            self.assertEqual(verify(data)["decision"]["depth"], 3)

    def test_reports_remain_historical_across_approvals(self):
        with self.open_sample("rethink") as j:
            req = suggest(j, "I meant $63 off.")["request"]
            p = preview(j, req)
            self.assertEqual(
                p["external"][0]["comparison"],
                {"recorded": "$648", "certain": True, "recalculated": "$594"},
            )
            amendment = apply_plan(j, req, {}, p["approval"])
            evidence = receipt(j, amendment["id"], True)
            self.assertTrue(verify(evidence, j.head)["checked"])
            changed = deepcopy(evidence)
            for obj in (
                changed["prepare"]["plan"]["external"],
                changed["prepare"]["plan"]["proof"]["projection"]["effects"],
            ):
                obj[0]["comparison"]["recalculated"] = "$630"
            reseal(changed)
            with self.assertRaisesRegex(ValueError, "outside effects"):
                verify(changed)
            req = {"kind": "revise", "id": amendment["id"], "quantity": 28}
            p = preview(j, req)
            self.assertFalse(p["external"])
            self.assertEqual(p["earlierReports"][0]["recorded"], "$648")
            again = apply_plan(j, req, {}, p["approval"])
            data = receipt(j, again["id"], True)
            self.assertTrue(verify(data, j.head)["checked"])
            data["prepare"]["plan"].pop("earlierReports")
            reseal(data)
            with self.assertRaisesRegex(ValueError, "prior report"):
                verify(data)

    def test_dont_assert_an_unsettled_prediction(self):
        from unwind.causal import solve, var
        from unwind.planner import binary

        row = {"id": "x", "slot": "order", "observed": 1}
        fact = {"id": "output", "slot": None, "observed": 1, "expr": op("if", var("v"), ref("x"), 1)}
        outside = {"reads": ["output"], "report": "output", "label": "Earlier estimate"}
        model = {
            "schema": "unwind.trace/1",
            "events": [row, fact],
            "variables": {"v": binary("Connected?", "yes", "no")},
            "external": [outside],
        }
        result = solve(model, {"x": 2})
        self.assertEqual(
            result["effects"][0]["comparison"], {"recorded": 1, "certain": False, "recalculated": None}
        )
        self.assertFalse(result["question"])
        with self.assertRaises(Stop):
            solve({**model, "external": [{**outside, "report": "x"}]}, {"x": 2})

    def test_only_clear_rephrased_totals_survive(self):
        old = "The final price is $612.00."
        good = "For the studio’s records, $612.00 is the agreed price for the shelves."
        amount = next(i for i, m in enumerate(words(old)) if m[0] == "612.00")

        def positions(text):
            return transport(old, text, {amount}, total=True, products={"shelves"})

        place = positions(good)[amount]
        self.assertEqual(words(good)[place][0], "612.00")
        for sentence in [
            good.replace("shelves", "brackets"),
            good.replace("agreed", "previous"),
            good.replace("$", "£"),
            good.replace("is", "is not"),
            good.replace("price", "deposit"),
            good + " Or $612.00.",
            "The old final price is $612.00.",
            "The final price is $612.00 for brackets.",
        ]:
            with self.subTest(sentence=sentence), self.assertRaises(Stop):
                positions(sentence)

    def test_capture_binds_the_edits_the_user_saw(self):
        with self.open_sample("rethink") as j:
            self.assertIsNone(j.recent_edits())
            start = j.head
            draft = j.folder.path / "Reply.eml"
            draft.write_bytes(draft.read_bytes().replace(b"Hi Sam,", b"Good morning,"))
            a = j.recent_edits()
            self.assertEqual(a["changes"], [{"path": "Reply.eml", "status": "edited"}])
            self.assertEqual(j.head, start)
            (j.folder.path / "Later.json").write_text('{"note":"do not include silently"}')
            with self.assertRaisesRegex(Stop, "folder changed"):
                j.capture("Expected one file", expected_capture=a["approval"])
            self.assertEqual(j.head, start)
            b = j.recent_edits()
            self.assertEqual(len(b["changes"]), 2)
            j.capture("Include both edits", expected_capture=b["approval"])
            self.assertIsNone(j.recent_edits())
            with self.assertRaises(Stop):
                j.capture("Already captured", expected_capture=b["approval"])

    def test_competing_claims_inside_and_elsewhere_in_the_draft(self):
        for i, addition in enumerate(
            (
                b" Correction: the final total is $319.00.",
                b"\r\nCorrection: the final total is $319.00.",
                b" Correction: the final total is 319.",
                b" We actually need 29 enamel mugs.",
                b"\r\nWe actually need 29 enamel mugs.",
                b"\r\nCorrection: discount now 15%.",
                b" Leave the crates at Dock 24.",
            )
        ):
            with (
                self.subTest(addition=addition),
                Journal(create_demo(self.base / str(i), "quote")) as j,
            ):
                first = accept(j)
                path = j.folder.path / "Reply.eml"
                path.write_bytes(path.read_bytes().replace(b"of $324.00.", b"of $324.00." + addition))
                j.capture("An extra sentence")
                current = j.current
                for req in (
                    {"kind": "revise", "id": first["id"], "policy": "fixed"},
                    {"kind": "reverse", "id": first["id"]},
                ):
                    if b"Dock" in addition:
                        p = preview(j, req)
                        self.assertTrue(p["ready"])
                        self.assertTrue(any("Dock 24" in str(x["after"]) for x in p["changes"]))
                    else:
                        with self.assertRaisesRegex(Stop, "Reply.eml"):
                            preview(j, req)
                    self.assertEqual(current, j.current)
                    self.assertFalse(j.pending)

    def test_spaced_discount_does_not_become_a_quantity(self):
        from unwind.decisions import follow_up

        with self.open_sample("quote") as j:
            first = accept(j, 0)
            for form in ("10%", "10 %", "10 percent", "10\u00a0%"):
                text = f"We need {form} off."
                for answer in (suggest(j, text), follow_up(j, text, None, [])):
                    self.assertEqual(
                        answer["request"], {"kind": "revise", "id": first["id"], "policy": "rate"}
                    )
                    self.assertEqual(answer["after"], "$324.00")
            with self.assertRaises(Stop):
                suggest(j, "We need 28. It was never $63 off.")

    def test_sign_and_new_amount_rejected_by_both_readers(self):
        from verify_receipt import trace_positions

        old = "Total: $324.00."
        for current in (
            "Total: -$324.00.",
            "Total: ($324.00).",
            "Total: $324.00. Correction: $319.00.",
        ):
            with self.subTest(current=current):
                with self.assertRaises(Stop):
                    transport(old, current, {3}, total=True)
                with self.assertRaises(ValueError):
                    trace_positions(old, current, {3: "total"}, set())

    def test_reversal_checks_unchanged_quantity_in_overwritten_subject(self):
        with self.open_sample("quote") as j:
            first = accept(j, 0)
            req = {"kind": "revise", "id": first["id"], "policy": "rate"}
            change = apply_plan(j, req, {}, preview(j, req)["approval"])
            draft = j.folder.path / "Reply.eml"
            hashes = []
            for a, b in (
                (b"Your order", b"About your order"),
                (b"About your order", b"Checking your order"),
            ):
                draft.write_bytes(draft.read_bytes().replace(a, b))
                j.capture("Subject edit")
                hashes.append(j.current["Reply.eml"])
            rev = {"kind": "reverse", "id": change["id"]}
            p = preview(j, rev)
            self.assertFalse(any(c["field"] == "Subject" for c in p["changes"]))
            back = apply_plan(j, rev, {}, p["approval"])
            data = receipt(j, back["id"], True)
            self.assertTrue(verify(data, j.head)["checked"])
            self.assertTrue(set(hashes) <= data["objects"].keys())
            bad = deepcopy(data)
            del bad["objects"][hashes[0]]
            with self.assertRaisesRegex(ValueError, "intermediate"):
                verify(bad)
            bad = deepcopy(data)
            bad["prepare"]["plan"]["reversal"]["saves"][0]["hash"] = hashes[1]
            reseal(bad)
            with self.assertRaisesRegex(ValueError, "intermediate"):
                verify(bad)

    def test_check_label_changes_without_losing_independent_pickup(self):
        from io import BytesIO
        from zipfile import ZipFile

        for n, (old, new) in enumerate(
            ((b"Quantity", b"Staff count"), (b"Total", b"Deposit due"), (b"Friday", b"Monday"))
        ):
            with self.subTest(label=old), Journal(create_demo(self.base / str(n), "quote")) as j:
                first = accept(j)
                path = j.folder.path / "Costs.xlsx"
                stream = BytesIO()
                with ZipFile(path) as src, ZipFile(stream, "w") as dst:
                    for info in src.infolist():
                        raw = src.read(info)
                        if info.filename.endswith("sheet1.xml"):
                            self.assertIn(old, raw)
                            raw = raw.replace(old, new)
                        dst.writestr(info, raw)
                path.write_bytes(stream.getvalue())
                j.capture("Edit label")
                rev = {"kind": "reverse", "id": first["id"]}
                change = {"kind": "revise", "id": first["id"], "quantity": 28}
                if old == b"Friday":
                    self.assertTrue(preview(j, rev)["ready"])
                    out = apply_plan(j, change, {}, preview(j, change)["approval"])
                    self.assertTrue(verify(receipt(j, out["id"], True), j.head)["checked"])
                    self.assertEqual(j.verify_current()["Costs.xlsx"].fields["sheet1!B7"], "Monday")
                else:
                    for query in (rev, change):
                        with self.assertRaisesRegex(Stop, "Costs.xlsx.*label"):
                            preview(j, query)
                    self.assertEqual(path.read_bytes(), stream.getvalue())

    def test_shared_label_changes_with_no_scalar_event(self):
        from io import BytesIO
        from zipfile import ZipFile

        def replace_label(path, text):
            stream = BytesIO()
            with ZipFile(path) as src, ZipFile(stream, "w") as dst:
                for item in src.infolist():
                    if item.filename == "xl/sharedStrings.xml":
                        continue
                    data = src.read(item)
                    if item.filename.endswith("sheet1.xml"):
                        data = data.replace(
                            b't="inlineStr"><is><t>Quantity</t></is>', b't="s"><v>0</v>'
                        )
                        self.assertIn(b't="s"><v>0</v>', data)
                    dst.writestr(item, data)
                dst.writestr(
                    "xl/sharedStrings.xml",
                    '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                    f"<si><t>{text}</t></si></sst>",
                )
            path.write_bytes(stream.getvalue())

        with self.open_sample("quote") as j:
            first = accept(j)
            path = j.folder.path / "Costs.xlsx"
            replace_label(path, "Quantity")
            j.capture("The same label in a shared string")
            req = {"kind": "revise", "id": first["id"], "quantity": 28}
            one = apply_plan(j, req, {}, preview(j, req)["approval"])
            self.assertTrue(verify(receipt(j, one["id"], True), j.head)["checked"])
            replace_label(path, "Other product")
            changed = j.capture("Changed shared label")
            self.assertEqual(changed["events"], [])
            replace_label(path, "Quantity")
            j.capture("Copy the label back alone")
            with self.assertRaisesRegex(Stop, "Costs.xlsx.*label"):
                preview(j, {"kind": "revise", "id": one["id"], "quantity": 30})

    def test_revise_an_explicitly_supplied_term_without_rewriting_consent(self):
        for n, (terms, initial, other, amount) in enumerate(
            (
                ("Keep the negotiated percentage.", "rate", "fixed", 29700),
                ("Keep $63 off.", "fixed", "rate", 32400),
                ("Keep the 10% discount.", "rate", "fixed", 29700),
            )
        ):
            with self.subTest(terms=terms), Journal(create_demo(self.base / str(n), "quote")) as j:
                req = quote_request(j, "I entered 42 instead of 24 on the quote. " + terms)["request"]
                first_choice = preview(j, req)
                self.assertEqual(first_choice["question"]["key"], "quote.draft.0")
                # The first request fixed the agreement in words. Only the
                # draft's inclusion can be settled by answering this question.
                answer = {"quote.draft.0": int(n == 2)}
                p = preview(j, req, answer)
                self.assertTrue(p["ready"])
                self.assertIsNone(p["question"])
                self.assertEqual(list(p["quote"]["possibilities"]), [initial])
                self.assertEqual(list(p["quote"]["otherTerms"]), [other])
                first = apply_plan(j, req, answer, p["approval"])
                earlier = receipt(j, first["id"], True)
                change = {"kind": "revise", "id": first["id"], "policy": other}
                alternate = preview(j, change)
                self.assertEqual(alternate["decision"]["result"]["total"], amount)
                self.assertEqual("Reply.eml" in alternate["writes"], n != 2)
                with self.assertRaises(Stop):
                    apply_plan(j, change, {}, p["approval"])
                done = apply_plan(j, change, {}, alternate["approval"])
                self.assertTrue(verify(receipt(j, done["id"], True), j.head)["checked"])
                self.assertEqual(earlier, receipt(j, first["id"], True))
                earlier["prepare"]["plan"]["quote"]["otherTerms"][other]["total"] += 1
                reseal(earlier)
                with self.assertRaises(ValueError):
                    verify(earlier)

    def test_explicit_total_does_not_depend_on_incidental_articles(self):
        from verify_receipt import trace_positions

        def amounts(text):
            return [i for i, m in enumerate(words(text)) if m[0][0].isdigit()]

        products = {"shelves", "kiln shelves"}
        for unit in "$£€":
            before = f"The final price is {unit}612.00."
            (i,) = amounts(before)
            for intro in ("For your records, ", "For the studio’s records, ", ""):
                for label in ("agreed price", "net amount", "total cost", "balance due"):
                    new = f"{intro}{unit}612.00 is the {label} for the shelves."
                    (j,) = amounts(new)
                    self.assertEqual(transport(before, new, {i}, total=True, products=products), {i: j})
                    self.assertEqual(trace_positions(before, new, {i: "total"}, products), {j: "total"})
                    for unsafe in (
                        new.replace("612", "613"),
                        new.replace("shelves", "brackets"),
                        new.replace("is the", "was previously the"),
                        new.replace(unit, "-" + unit),
                        new + " Or 612.00.",
                    ):
                        with self.assertRaises(Stop):
                            transport(before, unsafe, {i}, total=True, products=products)
                        with self.assertRaises(ValueError):
                            trace_positions(before, unsafe, {i: "total"}, products)
        # A reference alignment by itself really cannot decide this rewrite.
        old = [t[0].casefold() for t in words("The final price is $612.00.")]
        late = [
            t[0].casefold()
            for t in words("For your records, $612.00 is the agreed price for the shelves.")
        ]
        self.assertIsNone(consensus(old, late, {5})[5])
