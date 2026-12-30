"""Local, pipe-only API shared by the Mac shell and acceptance tests."""

from __future__ import annotations

import fcntl
import json
import os
import re
import secrets
import sqlite3
import sys
from pathlib import Path

from . import Stop, require
from .examples import EXAMPLES, create_demo
from .journal import Folder, Journal, seal
from .planner import apply_plan, catalog, present, preview, receipt
from .vault import Locked

ID = re.compile(r"(home|" + "|".join(EXAMPLES) + r")-[0-9a-f]{20}")


def state(j, include_index=True):
    summary = j.verify()
    history, commits = [], []
    for r in reversed(j.snapshots):
        history.append(
            {
                "time": (r.get("origin") or {}).get("time", r["time"])
                if isinstance(r.get("origin"), dict) and r["origin"].get("kind") == "git"
                else r["time"],
                "label": r["label"],
                "seq": r["seq"],
                "actor": r["actor"],
                "count": len([e for e in r["events"] if e.get("slot")]),
                "id": r.get("id"),
                "files": len(r["files"]),
            }
        )
        if r["kind"] == "commit":
            commits.append({**history[-1], "digest": seal(r), "approval": r["approval"]})
    latest = j.snapshots[-1] if j.snapshots else {}
    return {
        "protected": bool(j.vault),
        "name": j.folder.path.name,
        "folder": str(j.folder.path),
        "summary": summary,
        "history": history,
        "receipts": commits,
        "documents": sorted(j.current),
        "skipped": latest.get("skipped", []),
        "pending": j.inspect_pending() if j.pending else None,
        "candidates": catalog(j) if include_index else [],
    }


def binding(folder):
    return seal({"domain": "unwind-workspace-1", "identity": folder.identity})


def remember_identity(directory, folder):
    marker = directory / "identity"
    value = binding(folder)
    if not marker.exists():
        fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(value)
            f.flush()
            os.fsync(f.fileno())
    require(
        not marker.is_symlink() and marker.read_text() == value,
        "History registration is inconsistent. Inspect it before adding this folder.",
    )


def new_workspace(base, kind, root=None, earlier=None, revisions=None, secret=None):
    # Serialize discovery and creation. Never treat a busy or locked database
    # as an unregistered folder.
    fd = os.open(base / "registrations.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return _connect(base, kind, root, earlier, revisions, secret)
    finally:
        os.close(fd)


def _connect(base, kind, root=None, earlier=None, revisions=None, secret=None):
    require(kind == "home" or kind in EXAMPLES, "Choose a local folder or example.")
    name = kind + "-" + secrets.token_hex(10)
    directory = base / name
    if kind != "home":
        create_demo(directory, kind)
        return name
    records = None
    selected = Folder(root)
    try:
        require(
            not base.resolve().is_relative_to(selected.path)
            and not selected.path.is_relative_to(base.resolve()),
            "Choose a separate work folder outside UNWIND’s private storage.",
        )
        selected_binding = binding(selected)
        for registered in sorted(base.glob("home-*")):
            if not ID.fullmatch(registered.name) or registered.is_symlink():
                continue
            marker = registered / "identity"
            history = registered / "history"
            if not (history / "history.sqlite").exists():
                continue
            if not marker.exists():
                try:
                    with Journal(history) as old:
                        old.verify()
                        remember_identity(registered, old.folder)
                except Locked as err:
                    raise Stop("Unlock the earlier protected history before adding a folder.") from err
            require(
                not marker.is_symlink() and marker.is_file(), "Check the existing folder registration."
            )
            previous_marker = marker.read_text()
            require(re.fullmatch("[a-f0-9]{64}", previous_marker), "Incomplete folder registration.")
            if previous_marker == selected_binding:
                try:
                    with Journal(history, secret=secret) as old:
                        require(
                            old.folder.identity == selected.identity, "Conflicting folder identities."
                        )
                        old.verify()
                        require(
                            not earlier and revisions is None,
                            "Use the existing history for this folder.",
                        )
                        return registered.name
                except Locked as err:
                    raise Stop(
                        "This folder already has protected history. Unlock folder "
                        + registered.name[-5:]
                        + "."
                    ) from err
        files, _ = selected.scan()
        require(files, "No supported files at the top of this folder. Try a smaller work folder.")
        if revisions is not None:
            from .git_history import read_history

            require(not earlier, "Choose one source of history.")
            records = read_history(selected, revisions)
        copies = None
        if earlier:
            from .revisions import read_copies

            copies = read_copies(selected, earlier, base)
        for item in workspaces(base):
            if item.get("folder") == str(selected.path):
                require(
                    not earlier and not records and secret is None,
                    "This folder already has a readable history. Reopen it or use a different folder.",
                )
                return item["id"]
    finally:
        os.close(selected.fd)
    directory.mkdir(mode=0o700)
    with Journal(directory / "history", root, create=True, secret=secret) as j:
        require(binding(j.folder) == selected_binding, "The folder changed while connecting.")
        remember_identity(directory, j.folder)
        if records:
            from .git_history import import_history

            import_history(j, records)
            return name
        if copies:
            from .revisions import import_copies

            import_copies(j, copies)
        else:
            j.capture("First saved copy", "On this Mac")
    return name


def workspaces(base):
    out = []
    for d in sorted(base.iterdir()):
        path = d / "history" / "history.sqlite"
        if not ID.fullmatch(d.name) or d.is_symlink() or not path.is_file() or path.is_symlink():
            continue
        try:
            with Journal(d / "history") as j:
                item = {
                    "name": j.folder.path.name,
                    "folder": str(j.folder.path),
                    "time": j.log[-1]["time"],
                }
        except Locked:
            item = {"name": "Locked folder · " + d.name[-5:], "time": "", "locked": True}
        except (OSError, sqlite3.Error, Stop, KeyError, ValueError):
            item = {"name": "Folder unavailable", "time": "", "unavailable": True}
        out.append({**item, "id": d.name, "kind": d.name.split("-")[0]})
    return sorted(out, key=lambda x: x["time"], reverse=True)


def dispatch(base, msg):
    base = Path(base).absolute()
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    require(
        not base.is_symlink() and base.stat().st_uid == os.getuid() and not base.stat().st_mode & 0o077,
        "UNWIND needs a private folder for its history.",
    )
    cmd = msg["cmd"]
    name = msg.get("workspace", "")
    secret = msg.get("_vault")
    if cmd in ("start", "demo", "connect"):
        if cmd == "start":
            secret = None
            active = [w for w in workspaces(base) if not w.get("unavailable") and not w.get("locked")]
            if active:
                name = active[0]["id"]
            else:
                name = new_workspace(base, "quote")
        elif cmd == "demo":
            secret = None
            require(msg.get("example") in EXAMPLES, "Select an example.")
            name = new_workspace(base, msg["example"])
        else:
            require(
                not msg.get("protect") or secret is not None,
                "A password is required. No folder was added.",
            )
            if secret is not None:
                require(
                    type(secret) is str and 12 <= len(secret) <= 2048, "Use 12 to 2,048 characters."
                )
            name = new_workspace(base, "home", msg["root"], msg.get("earlier"), msg.get("git"), secret)
        cmd = "state"
    require(ID.fullmatch(name) and not (base / name).is_symlink(), "Select a workspace.")
    path = base / name / "history"
    if cmd == "state":
        all_spaces = workspaces(base)
        with Journal(path, secret=secret) as j:
            if name.startswith("home-"):
                if not (base / name / "identity").exists():
                    j.verify()
                remember_identity(base / name, j.folder)
            for entry in all_spaces:
                if entry["id"] == name and j.vault:
                    entry.update(name=j.folder.path.name, locked=False)
            example = {}
            if name.startswith("late-") and len([r for r in j.log if r["kind"] == "commit"]) == 1:
                packet = next(
                    (
                        s["origin"]["packet"]
                        for s in j.snapshots
                        if (s.get("origin") or {}).get("kind") == "exampleOffer"
                    ),
                    None,
                )
                example = {"offer": packet}
            if (
                msg.get("firstLook")
                and name.startswith("quote-")
                and not j.pending
                and len(j.snapshots) == 3
            ):
                from .intent import quote_request

                try:
                    request = quote_request(j, "I put 42 mugs instead of 24 on the quote")["request"]
                    example["firstLook"] = preview(j, request)
                except Stop:
                    # An edited example still needs the normal history screen.
                    pass
            return {
                **state(j),
                **({"recentEdits": j.recent_edits()} if msg.get("compare") else {}),
                **example,
                "historyPath": str(path),
                "id": name,
                "kind": name.split("-")[0],
                "workspaces": all_spaces,
            }
    with Journal(path, secret=secret) as j:
        if cmd == "find":
            matches = catalog(j, msg.get("query", "")[:600], 100, msg.get("fix", False))
            query = msg.get("query", "")[:600]
            repairs = []
            tables = []
            if sum(n.lower().endswith(".csv") for n in j.current) > 1:
                from .alignment import discover, inventory

                documents = j.verify_current()
                repairs = discover(documents, query)
                tables = inventory(documents)
            from .intent import quote_request, suggest

            suggestion = suggest(j, query) if query else None
            if (
                not query
                and name.startswith("home-")
                and not j.pending
                and any(n.lower().endswith(".xlsx") for n in j.current)
            ):
                try:
                    suggestion = quote_request(j, "wrong quantity on my quote")
                except Stop:
                    pass
            return {
                "matches": matches,
                "head": j.head,
                "repairs": repairs,
                "tables": tables,
                "suggestion": suggestion,
            }
        if cmd == "capture":
            event = j.capture(
                msg.get("label", "").strip() or "Saved changes",
                "On this Mac",
                expected_capture=msg.get("expectedCapture"),
            )
            return {"captured": bool(event), "head": j.head}
        if cmd == "observation":
            from .agent import observe

            return observe(j)
        if cmd == "snapshot":
            from .bridge import export

            require(msg.get("head") == j.head, "The folder changed. Choose the fields again.")
            require(
                not Path(msg["destination"]).parent.resolve().is_relative_to(base.resolve()),
                "Keep agent snapshots outside private history storage.",
            )
            return export(j, msg["fields"], msg["destination"])
        if cmd == "consider":
            from .planner import consider

            return consider(j, msg["request"], msg["spec"], msg.get("answers", {}))
        if cmd == "preview":
            result = preview(j, msg["request"], msg.get("answers"), detail=bool(msg.get("detail")))
            return {**result, "location": str(j.folder.path)}
        if cmd == "apply":
            done = apply_plan(j, msg["request"], msg.get("answers", {}), msg["approval"])
            return {"id": done["id"], "digest": seal(done)}
        if cmd == "resolve":
            r = j.resolve(msg["id"], msg["action"], msg.get("approval"))
            return {"id": msg["id"], "state": r["kind"]}
        if cmd == "receipt":
            from .decisions import latest

            r = receipt(j, msg["id"])
            active = latest(j)
            return {
                "editableOrder": active[1] if active and active[0] == msg["id"] else None,
                "id": r["commit"]["id"],
                "time": r["commit"]["time"],
                "digest": r["digest"],
                "plan": present(r["prepare"]["plan"]),
                "verified": True,
            }
        if cmd == "export":
            return receipt(j, msg["id"], include_bytes=True)
        if cmd == "history":
            seq = int(msg["seq"])
            r = next((s for s in j.snapshots if s["seq"] == seq), None)
            require(r, "This moment is missing.")
            by_id = {e["id"]: e for e in j.record()["events"]}
            return [
                {**e, "before": by_id.get(e.get("previous"), {}).get("observed")}
                for e in r["events"]
                if e.get("slot")
            ]
        if cmd == "location":
            return {"path": str(j.folder.path)}
    raise Stop("Unknown request.")


def pipe(base):
    os.umask(0o077)
    for line in sys.stdin.buffer:
        try:
            require(len(line) < 8 * 1024 * 1024, "Request too large.")
            message = json.loads(line)
            response = {"ok": True, "data": dispatch(base, message)}
        except (Stop, OSError, sqlite3.Error) as exc:
            response = {"ok": False, "error": str(exc)}
        except Exception:
            response = {
                "ok": False,
                "error": "Cannot process this request. Check the folder and reload its history.",
            }
        sys.stdout.buffer.write(
            json.dumps(response, ensure_ascii=True, separators=(",", ":")).encode() + b"\n"
        )
        sys.stdout.buffer.flush()
