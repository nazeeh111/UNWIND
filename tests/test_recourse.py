from tests.test_engine import Local
from unwind import Stop
from unwind.causal import op, ref, var
from unwind.planner import apply_plan, binary, consider, preview, receipt
from unwind.recourse import policy, project
from verify_receipt import verify


def agreement(j, maximum=116):
    return {
        "schema": "unwind.flex/1",
        "levers": [
            {
                "event": j.read("Club.md", "Teacher kits"),
                "options": [{"value": str(n), "cost": n} for n in range(1, 4)],
            }
        ],
        "limits": [{"event": j.read("Estimate.xlsx", "sheet1!B3"), "atMost": maximum}],
    }


class Recourse(Local):
    def test_kits(self):
        with self.open_sample("kits") as j:
            cause = j.read("Club.md", "Students")
            base = {"kind": "undo", "event": cause}
            now = j.current
            p = preview(j, base)
            self.assertEqual(p["question"]["key"], "pack")
            result = consider(j, base, agreement(j))
            self.assertEqual(result["population"], "2")
            self.assertEqual(
                [(x["maxCost"], x["questions"]) for x in result["frontier"]], [(2, 0), (0, 1)]
            )
            request = result["noQuestion"]
            self.assertEqual(request["adjust"], {j.read("Club.md", "Teacher kits"): "2"})
            self.assertEqual(j.current, now)
            p = preview(j, request)
            self.assertEqual(p["worlds"], "2")
            self.assertEqual(p["guards"][0]["values"], [116])
            with self.assertRaises(Stop):
                apply_plan(j, base, {"pack": 1}, p["approval"])
            with self.assertRaises(Stop):
                apply_plan(j, {**request, "limits": []}, {}, p["approval"])
            r = apply_plan(j, request, {}, p["approval"])
            checked = verify(receipt(j, r["id"], True), j.head)
            self.assertEqual(
                (checked["files"], checked["changes"], checked["consistent_assignments"]), (5, 9, 2)
            )
            docs = j.verify_current()
            self.assertEqual(docs["Order.eml"].fields["Body 2"], "Please deliver on Friday. Thank you!")
            self.assertEqual(docs["Packing.json"].fields["/kits"], 24)
            later = preview(
                j, {"kind": "fix", "event": j.read("Club.md", "Teacher kits"), "value": "0"}
            )
            self.assertEqual(later["question"]["key"], "pack")
            back = {"kind": "reverse", "id": r["id"]}
            r2 = apply_plan(j, back, {}, preview(j, back)["approval"])
            self.assertTrue(verify(receipt(j, r2["id"], True))["checked"])
            self.assertEqual(j.current, now)

    def test_limit_is_not_an_observation(self):
        with self.open_sample("kits") as j:
            base = {"event": j.read("Club.md", "Students")}
            result = consider(j, base, agreement(j, 100))
            self.assertEqual(result["population"], "2")
            self.assertEqual(result["worldsWithoutRemedy"], 1)
            self.assertEqual(result["frontier"], [])
            self.assertIsNone(result["noQuestion"])
            capped = {**base, "limits": agreement(j, 100)["limits"]}
            self.assertFalse(preview(j, capped)["ready"])
            self.assertFalse(preview(j, capped, {"pack": 1})["ready"])
            self.assertTrue(preview(j, capped, {"pack": 0})["ready"])
            s = agreement(j)
            s["unavailable"] = ["pack"]
            result = consider(j, base, s)
            self.assertEqual(len(result["frontier"]), 1)
            s["levers"] = []
            self.assertFalse(consider(j, base, s)["frontier"])

    def test_no_circular_control_or_stale_observation(self):
        with self.open_sample("kits") as j:
            base = {"event": j.read("Club.md", "Students")}
            for key in [base["event"], j.read("Packing.json", "/kits"), "nonexistent"]:
                spec = agreement(j)
                spec["levers"][0]["event"] = key
                with self.assertRaises(Stop):
                    consider(j, base, spec)

    def test_three_way_obstruction_is_not_pairwise(self):
        # All three pairs of histories share a valid adjustment, yet there
        # is no single action covering the three histories together.
        front, _ = policy([(0,), (1,), (2,)], [{"mask": s, "cost": 1} for s in [3, 5, 6]], ["which"], 1)
        self.assertEqual(front[0]["questions"], 1)
        self.assertEqual(front[0]["maxCost"], 1)

    def test_missing_cause_can_have_a_correlated_proxy(self):
        model = {
            "schema": "unwind.trace/1",
            "variables": {
                k: binary(k, "On", "Off")
                for k in ["actual", "proxy"] + [f"noise{i}" for i in range(150)]
            },
            "events": [
                {"id": "x", "observed": False, "slot": "source"},
                {"id": "equal", "observed": True, "expr": op("eq", var("actual"), var("proxy"))},
                {
                    "id": "a",
                    "slot": "child",
                    "observed": 0,
                    "expr": op("if", ref("x"), op("if", var("actual"), 2, 3), 0),
                },
            ],
        }
        spec = {"schema": "unwind.flex/1", "levers": [], "unavailable": ["actual"]}
        r = project(model, {"x": True}, spec)
        self.assertEqual(int(r["population"]), 2**151)
        self.assertEqual(r["decisionRows"], 2)
        self.assertEqual(r["frontier"][0]["tree"]["key"], "proxy")
        r = project(model, {"x": True}, spec, {"proxy": 0})
        self.assertEqual(r["frontier"][0]["questions"], 0)

    def test_one_action_must_settle_every_editable_output(self):
        model = {
            "schema": "unwind.trace/1",
            "variables": {"u": binary("Size?", "A", "B")},
            "events": [
                {"id": "x", "observed": 0, "slot": "source"},
                {
                    "id": "a",
                    "slot": "child",
                    "observed": 0,
                    "expr": op("times", ref("x"), op("if", var("u"), 2, 3)),
                },
                {"id": "b", "slot": "hidden", "observed": 0, "expr": ref("x")},
            ],
        }
        spec = {"schema": "unwind.flex/1", "levers": [], "limits": [{"event": "b", "equals": 1}]}
        r = project(model, {"x": 1}, spec)
        self.assertEqual(r["frontier"][0]["questions"], 1)
        model["events"].append({"id": "last", "observed": 9, "slot": "child"})
        self.assertEqual(project(model, {"x": 1}, spec)["frontier"][0]["questions"], 0)
