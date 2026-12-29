"""Import existing snapshots from a local work tree without a checkout.

Only current, supported top-level files are eligible. Do not request remote
objects, execute checkout filters, read reflogs, or write the index.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

from . import Stop, require
from .documents import MAX_FILE, parse
from .journal import MAX_TOTAL, digest


def git(root, *args, data=None):
    exe = "/usr/bin/git" if sys.platform == "darwin" else "git"
    env = {
        "PATH": "/usr/bin:/bin",
        "LANG": "C",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_NO_LAZY_FETCH": "1",
        "GIT_ALLOW_PROTOCOL": "",
        "GIT_NO_REPLACE_OBJECTS": "1",
        "GIT_PAGER": "cat",
        "GIT_LITERAL_PATHSPECS": "1",
    }
    try:
        proc = subprocess.run(
            [
                exe,
                "--no-pager",
                "-c",
                "core.fsmonitor=false",
                "-c",
                "core.hooksPath=/dev/null",
                "-c",
                "log.showSignature=false",
                *args,
            ],
            input=data or b"",
            cwd=root,
            env=env,
            capture_output=True,
            timeout=40,
        )
    except (OSError, subprocess.TimeoutExpired) as err:
        raise Stop("Could not open local Git history. Check the Git installation.") from err
    require(
        proc.returncode == 0,
        "The selected local Git history could not be read. No objects were fetched.",
    )
    return proc.stdout


def read_history(folder, limit):
    require(type(limit) is int and 1 <= limit <= 250, "Choose 1 to 250 Git revisions.")
    root = folder.path
    require(
        (root / ".git").is_dir() and not (root / ".git").is_symlink(),
        "Choose the top level of a local Git repository with a .git directory.",
    )
    current, _ = folder.scan()
    require(current, "No supported local files.")
    git_dir = Path(os.fsdecode(git(root, "rev-parse", "--absolute-git-dir").rstrip(b"\n")))
    require(git_dir.resolve() == root / ".git", "Choose an ordinary local work tree.")
    history = git(
        root,
        "log",
        "--first-parent",
        "--no-decorate",
        "--no-notes",
        "--no-show-signature",
        "--format=%H%x00%cI%x00%s",
        "-n",
        str(limit),
        "HEAD",
        "--",
    )
    records = []
    cache = {}
    volume, fields = 0, 0
    for line in reversed(history.split(b"\n")):
        if not line:
            continue
        sha, when, subject = line.split(b"\0", 2)
        require(re.fullmatch(rb"[0-9a-f]{40,64}", sha), "Invalid Git revision.")
        tree = git(root, "ls-tree", "-lz", sha.decode(), "--", *sorted(current))
        objects = {}
        for row in tree.split(b"\0"):
            if not row:
                continue
            metadata, filename = row.split(b"\t", 1)
            mode, kind, identity, size = metadata.split()
            name = os.fsdecode(filename)
            if name not in current or mode not in (b"100644", b"100755") or kind != b"blob":
                continue
            require(
                re.fullmatch(rb"[0-9a-f]{40,64}", identity) and 0 <= int(size) <= MAX_FILE,
                "Historical document too large. Select fewer revisions.",
            )
            objects[name] = (identity, int(size))
        todo = {h: size for h, size in objects.values() if h not in cache}
        volume += sum(todo.values())
        require(volume <= 4 * MAX_TOTAL, "More than 160 MB of prior versions. Choose fewer revisions.")
        if todo:
            output = git(root, "cat-file", "--batch", data=b"".join(h + b"\n" for h in todo))
            offset = 0
            for h, length in todo.items():
                end = output.index(b"\n", offset)
                require(
                    output[offset:end] == h + b" blob " + str(length).encode(),
                    "Missing historical blob.",
                )
                offset = end + 1
                raw = output[offset : offset + length]
                require(
                    len(raw) == length and output[offset + length : offset + length + 1] == b"\n",
                    "Incomplete historical blob.",
                )
                cache[h] = raw
                offset += length + 1
            require(offset == len(output), "Unexpected Git response.")
        docs = {name: parse(name, cache[h]) for name, (h, _) in objects.items()}
        require(sum(len(d.raw) for d in docs.values()) <= MAX_TOTAL, "Large Git revision.")
        files = {name: digest(doc.raw) for name, doc in docs.items()}
        if not files or (records and records[-1]["files"] == files):
            continue
        fields += sum(len(d.fields) for d in docs.values())
        require(fields <= 200000, "Narrow the Git range.")
        records.append(
            {
                "files": files,
                "docs": docs,
                "revision": sha.decode(),
                "when": when.decode(),
                "subject": subject.decode("utf-8", "replace").strip()[:240] or sha[:10].decode(),
            }
        )
    require(records, "No matching file history in those revisions.")
    # Recheck the current bytes in case the user edited while Git was reading.
    require(
        folder.scan(current)[0] == current, "Files changed while reading Git. Open this folder again."
    )
    return records


def import_history(journal, records):
    require(not journal.snapshots, "Only a new history can start from Git.")
    for record in records:
        origin = {"kind": "git", "revision": record["revision"], "time": record["when"]}
        journal.capture(record["subject"], "Git", origin=origin, archived=record["docs"])
    journal.capture("Current files", "On this Mac")
    journal.verify_current()
