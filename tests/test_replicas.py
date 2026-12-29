import json

from tests.test_engine import ROOT, Local
from unwind import Stop
from unwind.causal import solve
from unwind.planner import apply_plan, preview, receipt
from unwind.replicas import compile_packet
from verify_receipt import verify


class MergeTests(Local):
    def test_joint_question(self):
        with self.open_sample("harbor") as j:
            req = {"event": "typo"}
            p = preview(j, req)
            self.assertEqual(p["worlds"], "2")
            self.assertEqual(p["question"]["worst"], 1)
            a = {p["question"]["key"]: 1}
            keep = preview(j, req, a)
            self.assertEqual(len(keep["changes"]), 2)
            self.assertEqual({c["path"] for c in keep["changes"]}, {"Trip.md"})
            a = {p["question"]["key"]: 0}
            follow = preview(j, req, a)
            self.assertEqual(len(follow["changes"]), 4)
            r = apply_plan(j, req, a, follow["approval"])
            self.assertTrue(verify(receipt(j, r["id"], True))["checked"])
            self.assertEqual(j.verify_current()["Pickup.json"].fields["/car"], "Red hatchback")

    def test_order_independence(self):
        p = json.loads((ROOT / "unwind/data/harbor.json").read_bytes())
        first = compile_packet(p)["model"]
        p["actions"].reverse()
        p["present"].reverse()
        self.assertEqual(first, compile_packet(p)["model"])

    def test_one_confirmed_field_resolves_two_unknowns(self):
        p = json.loads((ROOT / "unwind/data/harbor.json").read_bytes())
        p["actions"][3]["writes"][0]["observed"] = "North gate"
        merge = compile_packet(p)
        res = solve(merge["model"], {"typo": "Pier 12"})
        self.assertIsNone(res["question"])
        self.assertEqual(res["worlds"], "1")
        self.assertEqual(len(res["outcomes"]), 4)

    def test_cyclic_winner_tuple(self):
        actions = []
        for i in range(3):
            a = {"id": str(i), "actor": str(i), "writes": []}
            for field in (i, (i - 1) % 3):
                a["writes"].append(
                    {"id": f"v{i}_{field}", "path": "a.txt", "field": str(field), "observed": "A"}
                )
            actions.append(a)
        packet = {
            "schema": "unwind.replicas/1",
            "actions": actions,
            "present": [{"path": "a.txt", "field": str(i), "observed": "A"} for i in range(3)],
        }
        compiled = compile_packet(packet)
        self.assertEqual(compiled["summary"]["consistent_winner_assignments"], "6")
        self.assertEqual(compiled["summary"]["cyclic_prefixes"], 2)
        for i, action in enumerate(actions):
            for rec in action["writes"]:
                rec["observed"] = "A" if rec["field"] == str(i) else "B"
        with self.assertRaisesRegex(Stop, "Conflicting"):
            compile_packet(packet)

    def test_cycle_in_observations_stops(self):
        p = json.loads((ROOT / "unwind/data/harbor.json").read_bytes())
        p["actions"][0]["after"] = ["phone"]
        with self.assertRaisesRegex(Stop, "order"):
            compile_packet(p)
