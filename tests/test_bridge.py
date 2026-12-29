import json
import stat
import subprocess
import sys

from tests.test_engine import Local
from unwind import Stop
from unwind.bridge import MODERN, PREFIX, export
from unwind.journal import Journal
from unwind.service import dispatch


class Protocol(Local):
    def issue(self, filename, requests):
        result = subprocess.run(
            [sys.executable, "-B", "-m", "unwind", "mcp", str(filename)],
            input=b"".join(json.dumps(p).encode() + b"\n" for p in requests),
            capture_output=True,
            timeout=30,
            check=True,
        )
        self.assertFalse(result.stderr)
        return [json.loads(s) for s in result.stdout.splitlines()]

    def test_modern_client(self):
        out = self.base / "selected.json"
        with self.open_sample("kits") as j:
            source = j.read("Club.md", "Students")
            target = j.read("Packing.json", "/students")
            original = j.head
            export(j, [source, target], out)

            def query(i, method, params=None, version=MODERN):
                meta = {
                    PREFIX + "protocolVersion": version,
                    PREFIX + "clientInfo": {"name": "UNWIND test", "version": "1"},
                    PREFIX + "clientCapabilities": {},
                }
                return {
                    "jsonrpc": "2.0",
                    "id": i,
                    "method": method,
                    "params": {"_meta": meta, **(params or {})},
                }

            def call(i, name, **args):
                return query(i, "tools/call", {"name": name, "arguments": args})

            replies = self.issue(
                out,
                [
                    query(1, "server/discover"),
                    query(2, "tools/list"),
                    call(3, "unwind_observe"),
                    call(
                        4,
                        "unwind_draft",
                        key="craft",
                        actor="Test",
                        writes=[
                            {"target": target, "expr": {"op": "number", "args": [{"ref": source}]}}
                        ],
                    ),
                    call(5, "unwind_apply"),
                    call(6, "unwind_observe", path="Walk.md"),
                    query(7, "tools/list", version="1900-01-01"),
                ],
            )
            self.assertEqual(len(replies), 7)
            self.assertIn(MODERN, replies[0]["result"]["supportedVersions"])
            self.assertEqual(replies[1]["result"]["cacheScope"], "private")
            self.assertTrue(
                all(t["annotations"]["readOnlyHint"] for t in replies[1]["result"]["tools"])
            )
            self.assertEqual(len(replies[2]["result"]["structuredContent"]["fields"]), 2)
            self.assertNotIn("Estimate.xlsx", str(replies))
            self.assertNotIn("Teacher kits", str(replies))
            self.assertEqual(replies[3]["result"]["structuredContent"]["writes"][0]["proposed"], 71)
            self.assertEqual(replies[4]["error"]["code"], -32602)
            self.assertTrue(replies[5]["result"]["isError"])
            self.assertEqual(replies[6]["error"]["code"], -32022)
            self.assertEqual(j.head, original)
            j.verify_current()

    def test_no_snapshot_replacement_or_unobserved_input(self):
        out = self.base / "selected.json"
        with self.open_sample("kits") as j:
            key = j.read("Club.md", "Students")
            export(j, [key], out)
            initial = out.read_bytes()
            self.assertEqual(stat.S_IMODE(out.stat().st_mode), 0o600)
            with self.assertRaises(FileExistsError):
                export(j, [key], out)
            self.assertEqual(out.read_bytes(), initial)
            with self.assertRaises(Stop):
                export(j, ["no-such-field"], self.base / "other")
            with self.assertRaises(Stop):
                export(j, [key], j.folder.path / "no.json")
            with self.assertRaises(Stop):
                export(j, [key], j.store / "no.json")

    def test_recheck_approval_after_intervening_capture(self):
        base = self.base / "app"
        state = dispatch(base, {"cmd": "demo", "example": "moving"})

        def issue(cmd, **kwargs):
            return dispatch(base, {"cmd": cmd, "workspace": state["id"], **kwargs})

        old = issue("observation")
        with Journal(base / state["id"] / "history") as j:
            (j.folder.path / "New.md").write_text("Later note\n")
        issue("capture", label="Personal note")
        path = self.base / "stale.json"
        with self.assertRaises(Stop):
            issue("snapshot", head=old["head"], fields=[old["fields"][0]["id"]], destination=str(path))
        self.assertFalse(path.exists())
