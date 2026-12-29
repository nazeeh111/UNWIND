from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
import unittest
from contextlib import closing

from tests.test_engine import Local
from unwind import Stop
from unwind.journal import Journal
from unwind.planner import apply_plan, preview, receipt
from unwind.service import dispatch
from unwind.vault import Locked, Vault, library_path
from verify_receipt import verify


@unittest.skipUnless(
    library_path().exists() and sys.platform == "darwin", "Requires mac/Vault.swift built on Mac"
)
class HistoryProtection(Local):
    def setUp(self):
        super().setUp()
        self.key = "Fictional private test " + os.urandom(12).hex()
        self.root = self.base / "sample"
        self.root.mkdir()
        self.store = self.base / "vault"
        self.file = self.root / "something personal.md"
        self.file.write_text("People: 18\nPlan: message for a friend\n")

    def test_native_interop(self):
        v = Vault(self.key, b"v" * 16)
        self.assertEqual(
            v.key.raw, hashlib.pbkdf2_hmac("sha256", self.key.encode(), b"v" * 16, 600000, 32)
        )
        for raw in [b"", b"a\0b", os.urandom(50000)]:
            box = v.box(raw, "a")
            self.assertNotEqual(v.box(raw, "a"), box)
            self.assertEqual(v.box(box, "a", open_box=True), raw)
            with self.assertRaises(Stop):
                v.box(box, "b", open_box=True)
        v.close()

    def test_encrypted_resume_no_contents(self):
        with Journal(self.store, self.root, create=True, secret=self.key) as j:
            j.capture("Original plans")
            self.file.write_text("People: 81\nPlan: message for a friend\n")
            j.capture("My saved edit")
            q = {"event": j.read(self.file.name, "People")}
            p = preview(j, q)

            def crash(step, name):
                if step == "swapped":
                    raise InterruptedError()

            with self.assertRaises(InterruptedError):
                apply_plan(j, q, {}, p["approval"], crash)
        current = self.file.read_bytes()
        with self.assertRaises(Locked):
            Journal(self.store)
        with self.assertRaises(Stop):
            Journal(self.store, secret=self.key + "X")
        self.assertEqual(self.file.read_bytes(), current)
        with Journal(self.store, secret=self.key) as j:
            self.assertEqual(j.inspect_pending()["files"][self.file.name], "after")
            r = j.resolve(
                j.pending["id"], "finish", j.inspect_pending()["choices"]["finish"]["approval"]
            )
            proof = receipt(j, r["id"], True)
            self.assertTrue(verify(proof)["checked"])
            self.assertNotIn(self.key, json.dumps(proof))
            self.assertNotIn(str(self.root.parent), json.dumps(proof))
        for path in self.store.iterdir():
            records = path.read_bytes()
            for needle in [
                "My saved edit",
                self.key,
                self.file.name,
                "message for a friend",
                "Original plans",
                str(self.root),
                hashlib.sha256(current).hexdigest(),
            ]:
                self.assertNotIn(needle.encode(), records)
        with closing(sqlite3.connect(self.store / "history.sqlite")) as db, db:
            db.execute("UPDATE objects SET body=zeroblob(length(body))")
        with Journal(self.store, secret=self.key) as j:
            with self.assertRaises(Stop):
                j.verify()

    def test_locked_folder_visibility(self):
        base = self.base / "app"
        start = dispatch(base, {"cmd": "start"})
        data = dispatch(
            base, {"cmd": "connect", "root": str(self.root), "protect": True, "_vault": self.key}
        )
        self.assertTrue(data["protected"])
        self.assertNotIn(self.key, json.dumps(data))
        item = dispatch(base, {"cmd": "state", "workspace": start["id"]})
        hidden = next(w for w in item["workspaces"] if w["id"] == data["id"])
        self.assertTrue(hidden["locked"])
        self.assertNotIn("folder", hidden)
        with self.assertRaises(Locked):
            dispatch(base, {"cmd": "state", "workspace": data["id"]})
        unlocked = dispatch(base, {"cmd": "state", "workspace": data["id"], "_vault": self.key})
        self.assertEqual(unlocked["documents"], [self.file.name])

    def test_no_silent_downgrade(self):
        base = self.base / "app"
        with self.assertRaises(Stop):
            dispatch(base, {"cmd": "connect", "root": str(self.root), "protect": True})
        self.assertFalse(list(base.iterdir()))
        with Journal(self.store, self.root, create=True) as j:
            j.capture("Saved")
        first = (self.store / "history.sqlite").read_bytes()
        with self.assertRaises(Stop):
            Journal(self.store, secret=self.key)
        self.assertEqual(first, (self.store / "history.sqlite").read_bytes())

    def test_protected_folder_has_single_registration(self):
        app = self.base / "private-app"
        created = dispatch(
            app, {"cmd": "connect", "root": str(self.root), "protect": True, "_vault": self.key}
        )
        paths = list(app.glob("home-*"))
        with self.assertRaisesRegex(Stop, "Unlock folder"):
            dispatch(app, {"cmd": "connect", "root": str(self.root), "protect": False})
        self.assertEqual(list(app.glob("home-*")), paths)
        reopened = dispatch(
            app, {"cmd": "connect", "root": str(self.root), "protect": True, "_vault": self.key}
        )
        self.assertEqual(reopened["id"], created["id"])
        for f in app.rglob("*"):
            if f.is_file():
                self.assertNotIn(b"message for a friend", f.read_bytes())
