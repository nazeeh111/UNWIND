"""A private per-folder journal. No executable recipes, network, or shell calls."""

from __future__ import annotations

import ctypes
import datetime as dt
import errno
import fcntl
import hashlib
import json
import os
import secrets
import sqlite3
import stat
import struct
import sys
from pathlib import Path

from . import Stop, require
from .causal import op, same, solve, var
from .documents import MAX_FILE, SUPPORTED, parse, suffix
from .vault import configure

SPLIT = "\x1f"
ZERO = "0" * 64
MAX_TOTAL = 40 * 1024 * 1024
MAX_DOCS = 100


def canonical(obj):
    return json.dumps(
        obj, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")
    ).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def seal(obj):
    return digest(canonical(obj))


def slot(path, field):
    require(path and field and SPLIT not in path + field, "Invalid field name.")
    return path + SPLIT + field


def timestamp():
    return dt.datetime.now(dt.UTC).isoformat(timespec="milliseconds")


def sync(fd):
    os.fsync(fd)
    if sys.platform == "darwin" and hasattr(fcntl, "F_FULLFSYNC"):
        try:
            fcntl.fcntl(fd, fcntl.F_FULLFSYNC)
        except OSError as err:
            if err.errno not in (errno.EINVAL, errno.ENOTSUP, errno.ENOTTY):
                raise


def valid_name(name):
    require(
        isinstance(name, str)
        and name
        and "/" not in name
        and not name.startswith(".")
        and not any(
            ord(c) < 32
            or 127 <= ord(c) < 160
            or 0x202A <= ord(c) <= 0x202E
            or 0x2066 <= ord(c) <= 0x2069
            for c in name
        ),
        "Only ordinary filenames inside the selected folder are supported.",
    )
    require(suffix(name) in SUPPORTED, "Unsupported file.")


def fingerprint(st):
    return (
        st.st_dev,
        st.st_ino,
        st.st_size,
        st.st_mtime_ns,
        st.st_mode,
        st.st_uid,
        st.st_gid,
        st.st_nlink,
    )


def exclusive_rename(fd, source, destination):
    lib = ctypes.CDLL(None, use_errno=True)
    fn = getattr(lib, "renameatx_np" if sys.platform == "darwin" else "renameat2", None)
    require(fn is not None, "Exclusive rename is unavailable here.")
    fn.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    fn.restype = ctypes.c_int
    if fn(fd, os.fsencode(source), fd, os.fsencode(destination), 4 if sys.platform == "darwin" else 1):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))


def exchange(fd, scratch, target):
    """Swap existing directory entries. Both versions survive even if the target races."""
    lib = ctypes.CDLL(None, use_errno=True)
    fn = getattr(lib, "renameatx_np" if sys.platform == "darwin" else "renameat2", None)
    require(fn is not None, "Atomic file exchange isn't supported here.")
    fn.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    fn.restype = ctypes.c_int
    if fn(fd, os.fsencode(scratch), fd, os.fsencode(target), 2):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))


def folder_identity(fd, st):
    """Use a persistent volume UUID on macOS. st_dev can change across reboots."""
    if sys.platform == "darwin":
        # attrlist, ATTR_BIT_MAP_COUNT, ATTR_VOL_INFO | ATTR_VOL_UUID (sys/attr.h).
        attr = ctypes.create_string_buffer(struct.pack("=HHIIIII", 5, 0, 0, 0x80040000, 0, 0, 0))
        buf = ctypes.create_string_buffer(20)
        get = ctypes.CDLL(None, use_errno=True).fgetattrlist
        get.argtypes = (ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_ulong)
        get.restype = ctypes.c_int
        if (
            get(fd, attr, buf, 20, 0) == 0
            and struct.unpack_from("=I", buf)[0] == 20
            and any(buf.raw[4:])
        ):
            return ["volume-" + digest(buf.raw[4:]), st.st_ino, st.st_birthtime.hex()]
    return [st.st_dev, st.st_ino]


class Folder:
    def __init__(self, path):
        path = Path(path).expanduser().absolute()
        require(not path.is_symlink(), "Select the folder itself, without a link.")
        self.path = path.resolve(strict=True)
        self.fd = os.open(self.path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        s = os.fstat(self.fd)
        self.live = [s.st_dev, s.st_ino]
        self.identity = folder_identity(self.fd, s)
        self.skipped = []

    def verify(self):
        s = os.stat(self.path, follow_symlinks=False)
        require(
            [s.st_dev, s.st_ino] == self.live, "The selected folder moved. Reopen it before continuing."
        )

    def read(self, name, internal=False, writable=False):
        if not internal:
            valid_name(name)
        else:
            require(
                (name.startswith(".unwind-") or name.startswith("UNWIND retained "))
                and "/" not in name,
                "Bad staging name.",
            )
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=self.fd)
        with os.fdopen(fd, "rb") as f:
            s = os.fstat(fd)
            require(
                stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and s.st_size <= MAX_FILE,
                f"Check the size or links for {name}.",
            )
            require(s.st_uid == os.getuid(), f"You do not own {name}.")
            if writable:
                require(
                    s.st_mode & 0o200 and not s.st_mode & 0o7000,
                    f"{name} is locked or uses special permissions.",
                )
                require(
                    not (getattr(s, "st_flags", 0) & ~getattr(stat, "UF_TRACKED", 0)),
                    f"{name} has special file flags.",
                )
            raw = f.read(MAX_FILE + 1)
            after = os.fstat(fd)
            require(
                fingerprint(s) == fingerprint(after) and len(raw) == s.st_size,
                f"{name} changed while reading. Try again.",
            )
            if s.st_ctime_ns != after.st_ctime_ns:
                # A provider may tag the file without changing its data. In
                # that case require a second identical read from the same fd.
                f.seek(0)
                require(
                    raw == f.read(MAX_FILE + 1) and fingerprint(s) == fingerprint(os.fstat(fd)),
                    f"{name} changed while reading. Try again.",
                )
            return raw, s

    def scan(self, required=()):
        self.verify()
        required = set(required)
        files, docs, self.skipped = {}, {}, []
        total = 0
        names = sorted(os.listdir(self.fd))
        require(len(names) <= 4000, "Select a smaller work folder.")
        for name in names:
            if name.startswith(".") or suffix(name) not in SUPPORTED:
                continue
            require(len(files) < MAX_DOCS, f"Select up to {MAX_DOCS} supported documents.")
            try:
                raw, _ = self.read(name)
                doc = parse(name, raw)
            except (OSError, Stop, UnicodeError) as err:
                if name in required:
                    raise Stop(f"Cannot safely read {name}. {err}") from err
                self.skipped.append({"name": name, "reason": str(err)})
                continue
            total += len(raw)
            require(total <= MAX_TOTAL, "Select a folder with at most 40 MB of supported documents.")
            files[name] = digest(raw)
            docs[name] = doc
        require(sum(len(d.fields) for d in docs.values()) <= 12000, "Select fewer fields.")
        return files, docs

    def stage(self, name, temp, raw, fault=lambda *args: None):
        """Copy file metadata, write the proposed bytes and flush before exchange."""
        self.read(name, writable=True)
        src = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=self.fd)
        try:
            st = os.fstat(src)
            require(
                stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_uid == os.getuid(),
                "The document changed type.",
            )
            dest = os.open(
                temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=self.fd
            )
            with os.fdopen(dest, "wb") as out:
                mid = max(1, len(raw) // 2)
                out.write(raw[:mid])
                out.flush()
                fault("writing", name)
                out.write(raw[mid:])
                out.flush()
                fault("content", name)
                if os.fstat(dest).st_gid != st.st_gid:
                    os.fchown(dest, -1, st.st_gid)
                if sys.platform == "darwin":
                    # COPYFILE_SECURITY | COPYFILE_XATTR (ACL, stat, extended attributes).
                    lib = ctypes.CDLL(None, use_errno=True)
                    if lib.fcopyfile(src, dest, None, 1 | 2 | 4):
                        err = ctypes.get_errno()
                        raise OSError(err, os.strerror(err))
                    os.utime(dest, None)
                elif hasattr(os, "listxattr"):
                    for key in os.listxattr(src):
                        os.setxattr(dest, key, os.getxattr(src, key))
                os.fchmod(dest, stat.S_IMODE(st.st_mode))
                sync(dest)
        finally:
            os.close(src)
        sync(self.fd)


class Journal:
    """SQLite commits the intention before the first swap, then records readback."""

    def __init__(self, store, root=None, create=False, *, upgrade_legacy=False, secret=None):
        self.store = Path(store).expanduser().absolute()
        self.db = self.folder = self.lock = self.vault = None
        try:
            if create:
                if secret is not None:
                    require(
                        isinstance(secret, str) and 12 <= len(secret) <= 2048,
                        "Use 12 to 2,048 characters.",
                    )
                self.store.mkdir(mode=0o700, parents=True, exist_ok=True)
            s = self.store.lstat()
            require(
                stat.S_ISDIR(s.st_mode) and s.st_uid == os.getuid() and not s.st_mode & 0o077,
                "Use a private history folder with owner-only access.",
            )
            self.lock = os.open(self.store / "lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            path = self.store / "history.sqlite"
            fresh = not path.exists()
            require(not path.is_symlink() and (create or not fresh), "History not found.")
            if fresh:
                require(root is not None, "Select a folder before creating history.")
            else:
                require(
                    stat.S_ISREG(path.lstat().st_mode) and path.lstat().st_nlink == 1,
                    "Unexpected history file.",
                )
            self.db = sqlite3.connect(path, timeout=1)
            self.db.execute("PRAGMA synchronous=FULL")
            self.db.execute("PRAGMA fullfsync=ON")
            self.db.execute("PRAGMA trusted_schema=OFF")
            self.log, self.head = [], ZERO
            if fresh:
                self.db.executescript("""
                CREATE TABLE objects (id TEXT PRIMARY KEY, body BLOB NOT NULL);
                CREATE TABLE events (seq INTEGER PRIMARY KEY, entry BLOB NOT NULL, digest TEXT NOT NULL);
                PRAGMA user_version=1;
                """)
                os.chmod(path, 0o600)
            self.vault = configure(self.db, fresh, secret)
            if not fresh:
                for i, body, checksum in self.db.execute("SELECT * FROM events ORDER BY seq"):
                    if self.vault:
                        body = self.vault.box(body, f"event/{i}", open_box=True)
                        require(
                            self.vault.tag(digest(body)) == checksum, "Protected event index differs."
                        )
                        checksum = digest(body)
                    r = json.loads(body)
                    require(
                        i == len(self.log) + 1
                        and digest(body) == checksum
                        and r["parent"] == self.head
                        and r["seq"] == i,
                        "The history chain does not verify.",
                    )
                    self.log.append(r)
                    self.head = checksum
                require(self.log, "Missing workspace identity.")
                if root is None:
                    root = self.log[0]["folder"]
            self.folder = Folder(root)
            require(
                self.folder.path != self.store.resolve()
                and not self.store.resolve().is_relative_to(self.folder.path),
                "Choose a separate location for the private history.",
            )
            if fresh:
                self.append(
                    "open",
                    folder=str(self.folder.path),
                    identity=self.folder.identity,
                    workspace=secrets.token_hex(16),
                )
            else:
                recorded = next(
                    r["identity"] for r in reversed(self.log) if r["kind"] in ("open", "binding")
                )
                require(self.log[0]["folder"] == str(self.folder.path), "The selected path changed.")
                if upgrade_legacy and len(recorded) == 2 and len(self.folder.identity) == 3:
                    require(
                        recorded[1] == self.folder.identity[1] and not self.pending and self.current,
                        "The original folder and a settled history are required.",
                    )
                    self.verify()
                    self.verify_current()
                    self.append("binding", identity=self.folder.identity, previous=recorded)
                else:
                    require(
                        recorded == self.folder.identity or recorded == self.folder.live,
                        "Folder identity changed. Nothing was written.",
                    )
        except BaseException:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def close(self):
        if self.vault is not None:
            self.vault.close()
            self.vault = None
        if self.folder is not None:
            os.close(self.folder.fd)
            self.folder = None
        if self.db is not None:
            self.db.close()
            self.db = None
        if self.lock is not None:
            os.close(self.lock)
            self.lock = None

    def append(self, kind, **kw):
        r = {"seq": len(self.log) + 1, "kind": kind, "parent": self.head, "time": timestamp(), **kw}
        body = canonical(r)
        key = digest(body)
        stored = self.vault.box(body, "event/" + str(r["seq"])) if self.vault else body
        self.db.execute(
            "INSERT INTO events VALUES(?,?,?)",
            (r["seq"], stored, self.vault.tag(key) if self.vault else key),
        )
        self.db.commit()
        self.log.append(r)
        self.head = key
        return r

    def put(self, raw):
        h = digest(raw)
        stored = self.vault.box(raw, "object/" + h) if self.vault else raw
        self.db.execute(
            "INSERT OR IGNORE INTO objects VALUES(?,?)",
            (self.vault.tag(h) if self.vault else h, stored),
        )
        require(self.blob(h) == raw, "History storage failed.")
        return h

    def blob(self, key):
        token = self.vault.tag(key) if self.vault else key
        row = self.db.execute("SELECT body FROM objects WHERE id=?", (token,)).fetchone()
        require(row, "Missing document history.")
        raw = self.vault.box(row[0], "object/" + key, open_box=True) if self.vault else row[0]
        require(digest(raw) == key, "Damaged document history.")
        return raw

    @property
    def scope(self):
        """Display the workspace and folder name without exporting its parent path.

        The journal head covers the original absolute path and volume identity.
        The native confirmation reads the live path separately, under lock.
        """
        return self.log[0]["workspace"] + "/" + self.folder.path.name

    @property
    def snapshots(self):
        return [r for r in self.log if r["kind"] in ("capture", "commit")]

    @property
    def current(self):
        return self.snapshots[-1]["files"] if self.snapshots else {}

    @property
    def pending(self):
        return self.log[-1] if self.log[-1]["kind"] == "prepare" else None

    def record(self):
        data = {"schema": "unwind.trace/1", "variables": {}, "events": [], "external": []}
        for r in self.snapshots:
            data["variables"].update(r.get("variables", {}))
            data["events"].extend(r.get("lineage", r["events"]))
            data["external"].extend(r.get("external", []))
            if r.get("origin"):
                data.setdefault("origins", {})[str(r["seq"])] = r["origin"]
        if any(r["kind"] == "reserved" for r in self.log):
            from .agent import effect_status

            data["external"].extend(effect_status(self).values())
        return data

    def heads(self):
        return {e["slot"]: e for e in self.record()["events"] if e.get("slot")}

    def read(self, path, field):
        return self.heads()[slot(path, field)]["id"]

    def describe(self, docs, actor, expressions=None, facts=(), seq=None):
        seq = seq or len(self.log) + 1
        expressions = dict(expressions or {})
        events, heads = [], self.heads()
        new = {slot(n, k): v for n, doc in docs.items() for k, v in doc.fields.items()}
        for address in sorted(set(new) | set(heads)):
            old, value = heads.get(address), new.get(address)
            path, field = address.split(SPLIT, 1)
            # Pasting a formula result as a literal is an edit even when the
            # displayed value stays identical. A later capture must cut the link.
            lost_formula = (
                old and old.get("formula") and (path not in docs or field not in docs[path].formulas)
            )
            if old and same(value, old["observed"]) and address not in expressions and not lost_formula:
                continue
            event = {
                "id": f"s{seq}.{len(events)}",
                "path": path,
                "field": field,
                "slot": address,
                "actor": actor,
                "observed": value,
                "seq": seq,
                "previous": old["id"] if old else None,
            }
            if address in expressions:
                event["expr"] = expressions.pop(address)
            events.append(event)
        require(not expressions, "A recorded write has no matching document field.")
        for f in facts:
            events.append(
                {
                    "id": f["id"],
                    "actor": actor,
                    "seq": seq,
                    "slot": None,
                    "observed": f["observed"],
                    "expr": f["expr"],
                }
            )
        return events

    def capture_key(self, files):
        return seal(
            {"purpose": "save current edits", "scope": self.scope, "head": self.head, "files": files}
        )

    def recent_edits(self):
        """Inspect disk before offering to save new copies, including additions and removals."""
        require(not self.pending, "Resolve the interrupted recovery first.")
        files, _ = self.folder.scan(self.current)
        previous = self.current
        if files == previous:
            return None
        return {
            "approval": self.capture_key(files),
            "changes": [
                {
                    "path": name,
                    "status": "new"
                    if name not in previous
                    else "missing"
                    if name not in files
                    else "edited",
                }
                for name in sorted(previous.keys() | files.keys())
                if previous.get(name) != files.get(name)
            ],
        }

    def capture(
        self,
        label,
        actor="You",
        *,
        expressions=None,
        variables=None,
        external=(),
        facts=(),
        source=None,
        force=False,
        contracts=None,
        origin=None,
        archived=None,
        preface=(),
        assertions=None,
        expected_capture=None,
    ):
        require(not self.pending, "Finish or reverse the interrupted repair first.")
        require(isinstance(label, str) and label.strip() and len(label) <= 300, "Name this moment.")
        reader = Folder(source) if source else self.folder
        try:
            if archived is not None:
                docs = archived
                files = {n: digest(d.raw) for n, d in docs.items()}
            else:
                files, docs = reader.scan(self.current)
        finally:
            if source:
                os.close(reader.fd)
        require(
            files or self.current,
            "No supported documents found. Select the folder containing the files.",
        )
        if expected_capture is not None:
            require(
                self.capture_key(files) == expected_capture,
                "The folder changed while you were reviewing it. Check the latest edits again.",
            )
        if assertions is not None:
            actual = {slot(n, k): v for n, d in docs.items() for k, v in d.fields.items()}
            require(
                assertions.keys() <= actual.keys()
                and all(same(v, actual[k]) for k, v in assertions.items()),
                "The observed merge differs from the documents. Check the selected folder.",
            )
        if (
            not (force or expressions or variables or external or facts or contracts or origin)
            and self.current == files
            and self.matches_fields(docs)
        ):
            return None
        expressions = dict(expressions or {})
        variables = dict(variables or {})
        contracts = dict(contracts or {})
        require(not (expressions.keys() & contracts.keys()), "One recipe or contract per field.")
        # A model's wrong answer is a fact about the original run. Its
        # corrected rule is an explicit option, never retroactive evidence.
        for address, rule in contracts.items():
            path, field = address.split(SPLIT, 1)
            observed = docs[path].fields[field]
            expected = rule["expected"]
            expr = rule["expr"]
            require(
                isinstance(rule["basis"], str) and 0 < len(rule["basis"]) <= 500,
                "State the original instruction for this calculation.",
            )
            if same(observed, expected):
                expressions[address] = expr
                continue
            key = f"contract.{len(self.log) + 1}.{len(variables)}"
            require(key not in variables, "Reserved choice name.")
            variables[key] = {
                "question": f"Use the stated rule for {path} · {field}?",
                "options": [
                    {"value": True, "label": "Recalculate from the rule"},
                    {"value": False, "label": f"Keep the recorded result ({observed})"},
                ],
            }
            expressions[address] = op(
                "if", op("eq", expr, expected), observed, op("if", var(key), expr, observed)
            )
        from .sheets import describe as describe_workbooks

        events = [{**e, "seq": len(self.log) + 1} for e in preface] + describe_workbooks(
            self, docs, files, expressions, actor, facts
        )
        for e in events:
            if e.get("slot") in contracts:
                e["contract"] = contracts[e["slot"]]
        data = self.record()
        require(
            not (data["variables"].keys() & (variables or {}).keys()), "Question names must be unique."
        )
        data["events"].extend(events)
        data["variables"].update(variables or {})
        data["external"].extend(external)
        first = data["events"][0]
        solve(data, {first["id"]: first["observed"]})
        for name, doc in docs.items():
            if files[name] != self.current.get(name):
                self.put(doc.raw)
        return self.append(
            "capture",
            label=label.strip(),
            actor=actor,
            files=files,
            events=events,
            variables=variables or {},
            external=list(external),
            skipped=reader.skipped,
            origin=origin,
        )

    def matches_fields(self, docs):
        active = {k: e["observed"] for k, e in self.heads().items() if e["observed"] is not None}
        actual = {slot(n, k): v for n, doc in docs.items() for k, v in doc.fields.items()}
        expected_rules = {k: e["formula"] for k, e in self.heads().items() if "formula" in e}
        actual_rules = {
            slot(n, k): rule["text"] for n, doc in docs.items() for k, rule in doc.formulas.items()
        }
        return (
            expected_rules == actual_rules
            and active.keys() == actual.keys()
            and all(same(active[k], v) for k, v in actual.items())
        )

    def verify_current(self):
        files, docs = self.folder.scan(self.current)
        require(files == self.current, "Files changed. Capture the latest edits and preview again.")
        require(
            self.matches_fields(docs),
            "The saved fields differ from today’s document layout. Save a new moment before reviewing.",
        )
        return docs

    def verify(self):
        seen = set()
        for item in self.log:
            for k in ("files", "before", "after"):
                for h in item.get(k, {}).values():
                    if h not in seen:
                        self.blob(h)
                        seen.add(h)
        return {
            "entries": len(self.log),
            "objects": len(seen),
            "head": self.head,
            "pending": bool(self.pending),
        }

    def verify_versions(self, *manifests):
        for key in sorted({h for group in manifests for h in group.values()}):
            self.blob(key)

    def _state(self, transition, name, *, internal=False):
        path = transition["stages"][name] if internal else name
        try:
            body, st = self.folder.read(path, internal=internal)
        except FileNotFoundError:
            return {"state": "absent" if internal else "unavailable"}
        except (OSError, Stop):
            return {"state": "unavailable"}
        h = digest(body)
        state = next(
            (label for label in ("before", "after") if transition[label][name] == h), "changed"
        )
        # Sync providers can change inode metadata time asynchronously. Bind
        # the actual permissions, owner, identity, data time and bytes instead.
        metadata = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_mode, st.st_uid, st.st_gid)
        return {"state": state, "hash": h, "metadata": [str(n) for n in metadata]}

    def inspect_pending(self):
        r = self.pending
        require(r, "There is no interrupted repair.")
        self.folder.verify()
        live = {n: self._state(r, n) for n in r["stages"]}
        shadow = {n: self._state(r, n, internal=True) for n in r["stages"]}
        files = {n: v["state"] for n, v in live.items()}
        stages = {n: v["state"] for n, v in shadow.items()}
        result = {"id": r["id"], "files": files, "stages": stages, "label": r["label"], "choices": {}}
        observed = seal(
            {"head": self.head, "folder": self.folder.identity, "files": live, "stages": shadow}
        )

        def offer(action, changes, **details):
            data = {
                "id": r["id"],
                "action": action,
                "observed": observed,
                "changes": changes,
                **details,
            }
            result["choices"][action] = {**data, "approval": seal(data)}

        if "unavailable" in stages.values() or "unavailable" in files.values():
            return result
        if "changed" in stages.values():
            copies = {n: self.rescue_name(r, n) for n, s in stages.items() if s == "changed"}
            offer("preserve", [], copies=copies)
            return result
        if "changed" in files.values():
            current, docs = self.folder.scan(self.current)
            changes = [
                {
                    "path": e["path"],
                    "field": e["field"],
                    "after": e["observed"],
                    "before": self.heads().get(e["slot"], {}).get("observed"),
                }
                for e in self.describe(docs, "On this Mac")
            ]
            offer("accept", changes, files=current)
            return result
        for action, target in [("finish", "after"), ("reverse", "before")]:
            changes = []
            for change in r["plan"]["changes"]:
                if files[change["path"]] == target:
                    continue
                edits = {k: change[k] for k in ("path", "field", "before", "after")}
                if action == "reverse":
                    edits["after"], edits["before"] = edits["before"], edits["after"]
                changes.append(edits)
            for change in r["plan"].get("cacheUpdates", []):
                if files[change["path"]] == target:
                    continue
                item = {k: change[k] for k in ("path", "field", "before", "after")}
                if action == "reverse":
                    item["before"], item["after"] = item["after"], item["before"]
                item["field"] += " · stored result"
                changes.append(item)
            offer(action, changes)
        return result

    def rescue_name(self, transition, name):
        return "UNWIND retained " + transition["stages"][name].split(".unwind-", 1)[1] + ".recovered"

    def _preserve(self, transition, selection):
        # Rename each unexpected staging file without replacing an existing file.
        # The next inspection observes any partial effect before another decision.
        for name, dest in selection["copies"].items():
            require(dest == self.rescue_name(transition, name), "Unknown rescue path.")
            src = transition["stages"][name]
            observed = self._state(transition, name, internal=True)
            require(observed["state"] == "changed", "Review the staging files again.")
            exclusive_rename(self.folder.fd, src, dest)
            sync(self.folder.fd)
            require(
                digest(self.folder.read(dest, internal=True)[0]) == observed["hash"],
                "The retained file changed. Review it separately.",
            )
        return {"kind": "preserved", "id": transition["id"], "copies": selection["copies"]}

    def _discard_known(self, r, name):
        stage = r["stages"][name]
        h = self._state(r, name, internal=True)
        if h["state"] == "absent":
            return
        require(
            h["state"] in ("before", "after"),
            f"Unexpected copy at {stage}. Review it before continuing.",
        )
        self.blob(h["hash"])
        require(
            h == self._state(r, name, internal=True),
            "Staging file changed. Reinspect before continuing.",
        )
        os.unlink(stage, dir_fd=self.folder.fd)

    def _accept(self, transition, selection):
        files, docs = self.folder.scan(self.current)
        require(files == selection["files"], "Review these edits again.")
        from .sheets import describe as describe_workbooks

        events = describe_workbooks(self, docs, files, {}, "On this Mac", ())
        history = self.record()
        history["events"].extend(events)
        first = history["events"][0]
        solve(history, {first["id"]: first["observed"]})
        for doc in docs.values():
            self.put(doc.raw)
        for name in transition["stages"]:
            self._discard_known(transition, name)
        sync(self.folder.fd)
        require(
            self.folder.scan(self.current)[0] == files, "The folder changed again. Inspect it first."
        )
        return self.append(
            "capture",
            label="Kept current files after interruption",
            actor="On this Mac",
            events=events,
            files=files,
            interrupted=transition["id"],
            approval=selection["approval"],
            skipped=self.folder.skipped,
        )

    def transact(self, plan, replacements, approval, fault=lambda *args: None):
        require(not self.pending, "Inspect the interrupted repair before continuing.")
        require(
            plan["head"] == self.head
            and plan["folder"] == self.scope
            and plan["ready"]
            and approval == seal(plan),
            "This authorization does not match the preview.",
        )
        require(
            replacements and {n: digest(b) for n, b in replacements.items()} == plan["writes"],
            "The proposed documents differ from the preview.",
        )
        fcntl.flock(self.folder.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            self.verify_current()
            before = self.current
            require(before == plan["files"], "The source state changed.")
            after, stages = before.copy(), {}
            repair = secrets.token_hex(12)
            for i, (name, raw) in enumerate(sorted(replacements.items())):
                self.folder.read(name, writable=True)
                require(name in before and digest(raw) != before[name], "No change to make.")
                after[name] = self.put(raw)
                stages[name] = f".unwind-{repair}-{i}"
            self.verify_versions(before, after)
            for sample in plan.get("quote", {}).get("sources", []):
                self.verify_versions(sample["files"])
            for witness in plan.get("proposal", {}).get("sources", []):
                self.blob(witness["originalHash"])
            self.append(
                "prepare",
                id=repair,
                label=plan["label"],
                plan=plan,
                approval=approval,
                stages=stages,
                before=before,
                after=after,
            )
            fault("prepared", None)
            return self._complete("finish", fault)
        finally:
            fcntl.flock(self.folder.fd, fcntl.LOCK_UN)

    def resolve(self, repair, action, approval=None, fault=lambda *args: None):
        require(
            self.pending and repair == self.pending["id"],
            "Inspect the interrupted repair before continuing.",
        )
        fcntl.flock(self.folder.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            r = self.pending
            selection = self.inspect_pending()["choices"].get(action)
            require(
                selection and approval and selection["approval"] == approval,
                "The recovery changed or needs a fresh inspection. Review the remaining steps.",
            )
            self.verify_versions(r["before"], r["after"])
            if action == "preserve":
                return self._preserve(r, selection)
            if action == "accept":
                return self._accept(r, selection)
            return self._complete(action, fault, selection)
        finally:
            fcntl.flock(self.folder.fd, fcntl.LOCK_UN)

    def _complete(self, action, fault, reviewed=None):
        r, folder = self.pending, self.folder
        require(seal(r["plan"]) == r["approval"], "Damaged repair authorization.")
        self.verify_versions(r["before"], r["after"])
        target, other = ("after", "before") if action == "finish" else ("before", "after")
        for witness in r["plan"].get("proposal", {}).get("sources", []):
            self.blob(witness["originalHash"])
        inspection = self.inspect_pending()
        require(
            action in inspection["choices"], "Inspect all files and retained copies before continuing."
        )
        require(
            reviewed is None or inspection["choices"][action] == reviewed,
            "The recovery changed. Review the remaining steps.",
        )
        status = inspection["files"]
        live = {n: self._state(r, n) for n in status}
        stages = {n: self._state(r, n, internal=True) for n in status}
        require(
            self.inspect_pending()["choices"].get(action) == inspection["choices"][action],
            "File states changed during the check. Inspect them again.",
        )
        if action == "finish":
            files, _ = folder.scan(self.current)
            expected = {**r["before"], **{n: r[s][n] for n, s in status.items()}}
            require(
                files == expected, "The folder changed during recovery. Reverse the interrupted repair."
            )
        for name, stage in r["stages"].items():
            folder.verify()
            desired, prior = r[target][name], r[other][name]
            require(
                self._state(r, name) == live[name]
                and self._state(r, name, internal=True) == stages[name],
                "Files changed after inspection. Review the current state.",
            )
            if status[name] == target:
                continue
            # A stage may predate a permission or ACL change. Its bytes alone
            # cannot prove its metadata was preserved or that it was flushed.
            self._discard_known(r, name)
            folder.stage(name, stage, self.blob(desired), fault)
            fault("staged", name)
            raw, stat_before = folder.read(name, writable=True)
            require(
                digest(raw) == prior
                and self._state(r, name) == live[name]
                and digest(folder.read(stage, internal=True)[0]) == desired,
                f"{name} changed after authorization. Both copies were kept.",
            )
            exchange(folder.fd, stage, name)
            sync(folder.fd)
            fault("swapped", name)
            displaced, stat_old = folder.read(stage, internal=True)
            require(
                digest(displaced) == prior
                and stat_before.st_ino == stat_old.st_ino
                and digest(folder.read(name)[0]) == desired,
                f"Concurrent edit to {name}. Both copies were kept.",
            )
        require(
            set(self.inspect_pending()["files"].values()) == {target},
            "Readback differs from the proposed repair.",
        )
        if action == "finish":
            files, docs = folder.scan(self.current)
            require(files == r["after"], "A file changed before final verification.")
            events = self.describe(docs, "UNWIND")
            lineage = r["plan"].get("lineage", events)
            check = {e["id"]: (e["slot"], e["observed"]) for e in lineage if not e.get("sameValue")}
            require(
                check == {e["id"]: (e["slot"], e["observed"]) for e in events},
                "Recorded values and proposed calculations differ.",
            )
        # Verify both durable versions immediately before releasing backups.
        self.verify_versions(r["before"], r["after"])
        for name in r["stages"]:
            self._discard_known(r, name)
        sync(folder.fd)
        fault("verified", None)
        require(
            set(self.inspect_pending()["files"].values()) == {target},
            "A file changed before recording completion.",
        )
        resume = reviewed["approval"] if reviewed else None
        if action == "finish":
            receipt = self.append(
                "commit",
                id=r["id"],
                label=r["label"],
                files=files,
                events=events,
                actor="UNWIND",
                approval=r["approval"],
                lineage=lineage,
                variables=r["plan"].get("introduced", {}),
                resume=resume,
            )
        else:
            receipt = self.append("aborted", id=r["id"], label=r["label"], resume=resume)
        fault("committed", None)
        return receipt
