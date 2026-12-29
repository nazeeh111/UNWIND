from tests.test_engine import Local
from unwind import Stop, agent
from unwind.causal import ref
from unwind.examples import edits
from unwind.journal import Journal
from unwind.planner import apply_plan, preview


class AgentTests(Local):
    def test_no_second_permit_after_crash_or_restore(self):
        _folder, history, req = self.simple()
        with Journal(history) as j:
            token = agent.observe(j)
            proposal = {
                "head": token["head"],
                "key": "volunteer.order.1",
                "label": "Reserve hall",
                "destination": "Local simulation",
                "payload": {"room": "East Hall"},
                "reads": [req["event"]],
            }
            before = j.head
            p = agent.proposal(j, proposal)
            self.assertEqual(j.head, before)
            with self.assertRaises(Stop):
                agent.reserve(j, {**proposal, "payload": {"room": "Maple"}}, p["approval"])
            sent = agent.reserve(j, proposal, p["approval"])
            self.assertTrue(sent["issued"])
        with Journal(history) as j:
            held = agent.reserve(j, proposal, p["approval"])
            self.assertEqual(held["prior"]["status"], "unknown")
            self.assertNotIn("issued", held)
            self.assertEqual(
                agent.reserve(j, {**proposal, "payload": {"room": "other"}}, p["approval"])["action"],
                "inspect",
            )
            repair = preview(j, req)
            self.assertEqual(repair["external"][0]["id"], sent["id"])
            r = apply_plan(j, req, {}, repair["approval"])
            with self.assertRaises(Stop):
                agent.proposal(j, {**proposal, "head": j.head, "key": "new"})
            back = {"kind": "reverse", "id": r["id"]}
            apply_plan(j, back, {}, preview(j, back)["approval"])
            self.assertEqual(agent.reserve(j, proposal, p["approval"])["action"], "inspect")
            settled = agent.settle(j, proposal["key"], sent["id"], "confirmed", "SIM-123")
            self.assertEqual(settled["status"], "confirmed")
            head = j.head
            self.assertEqual(
                agent.settle(j, proposal["key"], sent["id"], "confirmed", "SIM-123"), settled
            )
            self.assertEqual(j.head, head)
            with self.assertRaises(Stop):
                agent.settle(j, proposal["key"], sent["id"], "rejected", "SIM-124")

    def test_stale_agent_and_undeclared_read(self):
        folder, history, req = self.simple()
        with Journal(history) as j:
            token = agent.observe(j)
            edits(folder, "plan.md", {"Note": "East Hall"})
            spec = {
                "schema": "unwind.evidence/1",
                "head": token["head"],
                "reads": [],
                "writes": [
                    {
                        "path": "plan.md",
                        "field": "Note",
                        "expr": ref(req["event"]),
                        "observed": "East Hall",
                    }
                ],
            }
            with self.assertRaisesRegex(Stop, "undeclared"):
                agent.capture(j, spec, "Address", "Assistant")
            spec["reads"] = [req["event"]]
            agent.capture(j, spec, "Address", "Assistant")
            with self.assertRaisesRegex(Stop, "outdated"):
                agent.capture(j, spec, "Address", "Assistant")
            self.assertEqual(len(preview(j, req)["changes"]), 3)
