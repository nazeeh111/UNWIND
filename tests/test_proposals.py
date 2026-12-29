from copy import deepcopy

from tests.test_engine import Local
from unwind import Stop
from unwind.agent import observe
from unwind.causal import op, ref
from unwind.examples import edits
from unwind.journal import Journal, seal
from unwind.planner import apply_plan, preview, receipt
from verify_receipt import verify


def delayed(j):
    return next(
        r["origin"]["packet"]
        for r in j.snapshots
        if (r.get("origin") or {}).get("kind") == "exampleOffer"
    )


class Proposals(Local):
    def test_delayed_agent_after_recovery(self):
        with self.open_sample("late") as j:
            start = j.current
            request = {"kind": "proposal", "packet": delayed(j)}
            p = preview(j, request)
            self.assertFalse(p["ready"])
            self.assertIsNone(p["approval"])
            report = p["proposal"]
            self.assertEqual(
                [r["status"] for r in report["rows"]],
                ["recalculated"] * 4 + ["proposed"] + ["held"] * 3,
            )
            self.assertEqual(report["pending"], ["summary", "transport"])
            accepted = {**request, "defer": report["pending"]}
            q = preview(j, accepted)
            self.assertTrue(q["ready"])
            with self.assertRaises(Stop):
                apply_plan(j, request, {}, q["approval"])
            r = apply_plan(j, accepted, {}, q["approval"])
            docs = j.verify_current()
            self.assertEqual(docs["Supplies.xlsx"].fields["sheet1!B2"], 96)
            self.assertEqual(docs["Supplies.xlsx"].fields["sheet1!B3"], 72)
            self.assertEqual(docs["Walk.md"].fields["Pickup"], "Jo is driving")
            self.assertEqual(docs["Welcome.eml"].fields["Body 2"], "Bring your gloves. Thanks!")
            self.assertEqual(docs["Route.json"].fields["/summary"], "Waiting for notes")
            proof = receipt(j, r["id"], True)
            self.assertEqual(verify(proof, j.head)["verified_proposal_writes"], 5)
            alter = deepcopy(proof)
            prep = alter["prepare"]
            plan = prep["plan"]
            plan["proposal"]["rows"][0]["offered"] = 95
            prep["approval"] = alter["commit"]["approval"] = seal(plan)
            alter["commit"]["parent"] = seal(prep)
            alter["digest"] = seal(alter["commit"])
            with self.assertRaises(ValueError):
                verify(alter)
            with self.assertRaisesRegex(Stop, "already accepted"):
                preview(j, accepted)
            follow = preview(
                j,
                {
                    "kind": "fix",
                    "event": j.read("Walk.md", "Volunteers"),
                    "value": "36",
                    "infer": False,
                },
            )
            self.assertTrue(follow["ready"])
            self.assertIn("Print 36 badges", [c["after"] for c in follow["changes"]])
            back = {"kind": "reverse", "id": r["id"]}
            done = apply_plan(j, back, {}, preview(j, back)["approval"])
            self.assertTrue(verify(receipt(j, done["id"], True))["checked"])
            self.assertEqual(j.current, start)
            with self.assertRaisesRegex(Stop, "already accepted"):
                preview(j, accepted)

    def test_disallow_fabricated_or_unsupported_evidence(self):
        with self.open_sample("late") as j:
            packet = delayed(j)
            for shift in [
                {"head": j.head},
                {"workspace": "wrong"},
                {"head": "invalid"},
                {"key": "a/b"},
            ]:
                with self.assertRaises(Stop):
                    preview(j, {"kind": "proposal", "packet": {**packet, **shift}})
            for change in [
                {"proposed": 96},
                {"target": j.read("Walk.md", "Pickup")},
                {"expr": op("opaque", ref("s3.0"), ref("s3.0"), 168)},
                {"expr": {"op": "exec", "args": ["no"]}},
                {"unreviewedEffect": True},
            ]:
                bad = deepcopy(packet)
                bad["writes"][0].update(change)
                with self.assertRaises(Stop):
                    preview(j, {"kind": "proposal", "packet": bad})
            self.assertFalse(j.pending)

    def test_prospective_edits_do_not_change_old_readers(self):
        folder, store, _unused = self.simple()
        with Journal(store) as j:
            obs = observe(j)
            venue = j.read("plan.md", "Venue")
            clause = op("eq", ref(j.read("tasks.json", "/staff")), 4)
            packet = {
                "schema": "unwind.proposal/1",
                "workspace": obs["workspace"],
                "head": obs["head"],
                "key": "move",
                "actor": "Calendar assistant",
                "writes": [
                    {"target": venue, "expr": "New Hall", "proposed": "New Hall", "when": clause}
                ],
            }
            edits(folder, "plan.md", {"Note": "Call the band"})
            j.capture("Independent note")
            req = {"kind": "proposal", "packet": packet}
            p = preview(j, req)
            self.assertEqual([r["path"] for r in p["changes"]], ["plan.md"])
            r = apply_plan(j, req, {}, p["approval"])
            self.assertTrue(verify(receipt(j, r["id"], True))["checked"])
            self.assertEqual(j.verify_current()["tasks.json"].fields["/room"], "East Hall")
            q = preview(
                j, {"kind": "fix", "event": j.read("tasks.json", "/staff"), "value": 2, "infer": False}
            )
            self.assertFalse(q["ready"])
            self.assertEqual(q["blocked"][0]["path"], "plan.md")

    def test_group_conflict_holds_the_other_member_and_stale_consent(self):
        with self.open_sample("late") as j:
            req = {"kind": "proposal", "packet": delayed(j), "defer": ["summary", "transport"]}
            p = preview(j, req)
            edits(j.folder.path, "Welcome.eml", {"Subject": "Meet at the station"})
            j.capture("An independent subject")
            with self.assertRaises(Stop):
                apply_plan(j, req, {}, p["approval"])
            q = preview(j, req)
            self.assertFalse(q["ready"])
            self.assertEqual(q["proposal"]["pending"], ["welcome"])
            self.assertTrue(
                all(w["status"] == "held" for w in q["proposal"]["rows"] if w["group"] == "welcome")
            )
            self.assertNotIn("Welcome.eml", q["writes"])
            self.assertFalse(j.pending)
