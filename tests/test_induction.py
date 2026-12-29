import json

from tests.test_engine import Local
from unwind.examples import ics
from unwind.journal import Journal
from unwind.planner import apply_plan, preview, receipt
from verify_receipt import verify


class Induction(Local):
    def test_inferred_price_and_consumption(self):
        folder = self.base / "files"
        folder.mkdir()
        with Journal(self.base / "ledger", folder, create=True) as j:
            for guests in [12, 23, 36, 81]:
                (folder / "Attendance.md").write_text(f"Guests: {guests}\n")
                (folder / "Bill.json").write_text(
                    json.dumps({"bill": guests * 21 + 75, "different": 814})
                )
                (folder / "Contract.txt").write_text(
                    "Total due is $" + str(guests * 21 + 75) + " today\n"
                )
                j.capture(f"{guests} invited")
            q = {"event": j.read("Attendance.md", "Guests")}
            p = preview(j, q)
            self.assertEqual(p["question"]["worst"], 2)
            self.assertEqual(len(p["question"]["examples"]), 4)
            answers = {}
            while p["question"]:
                answers[p["question"]["key"]] = 1
                p = preview(j, q, answers)
            result = apply_plan(j, q, answers, p["approval"])
            self.assertTrue(verify(receipt(j, result["id"], True))["checked"])
            self.assertEqual(j.verify_current()["Bill.json"].fields["/bill"], 831)
            q = {"kind": "fix", "event": j.read("Attendance.md", "Guests"), "value": "25"}
            p = preview(j, q)
            self.assertTrue(p["ready"])
            self.assertEqual(len(p["changes"]), 3)
            self.assertIn(600, [x["after"] for x in p["changes"]])

    def test_falsified_formula(self):
        folder = self.base / "files"
        folder.mkdir()
        with Journal(self.base / "ledger", folder, create=True) as j:
            for guests, bill in [(10, 175), (20, 275), (30, 375), (50, 599)]:
                (folder / "plan.json").write_text(json.dumps({"cost": bill, "guests": guests}))
                j.capture(f"{guests} guests")
            p = preview(j, {"event": j.read("plan.json", "/guests")})
            self.assertTrue(p["ready"])
            self.assertEqual(len(p["changes"]), 1)

    def test_offset_across_two_uninstrumented_calendars(self):
        folder = self.base / "files"
        folder.mkdir()
        with Journal(self.base / "ledger", folder, create=True) as j:
            for day, prior in [("2028-03-01", "20280229"), ("2028-03-05", "20280304")]:
                (folder / "Booking.txt").write_text("Date: " + day + "\n")
                (folder / "Reminder.ics").write_bytes(ics("a", "Trip", "North", "Bring key", prior))
                j.capture("Saved dates")
            q = {"event": j.read("Booking.txt", "Date")}
            a = {}
            p = preview(j, q)
            while p["question"]:
                a[p["question"]["key"]] = 1
                p = preview(j, q, a)
            self.assertEqual(len(a), 2)
            r = apply_plan(j, q, a, p["approval"])
            self.assertTrue(verify(receipt(j, r["id"], True))["checked"])
            self.assertEqual(j.verify_current()["Reminder.ics"].fields["a/DTSTART"], "20280229T170000")
