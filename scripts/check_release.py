"""Check an isolated source tree or index before distribution.

Runs locally. Prints affected filenames and reasons only. These checks are
supplementary. Review the public files and commit identity independently.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
TOP = {".gitignore", "LICENSE", "Makefile", "README.md", "pyproject.toml", "verify_receipt.py"}
KINDS = {
    "unwind": {".py"},
    "unwind/data": {".json"},
    "scripts": {".py", ".cpp"},
    "mac": {".swift", ".c", ".py"},
    "research": {".py"},
    "tests": {".py", ".mjs"},
    "ui": {".css", ".html", ".js"},
    "examples": {".json"},
    "docs": {".md"},
    "evidence": {".json"},
}
MARKERS = {
    "absolute user or temporary path": r"/(?:Users|home|private/(?:var|tmp))/[^\s]+|[A-Za-z]:\\Users\\",
    "private key material": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "token-like text": r"(?<!\w)(?:github_pat_|gh[pours]_|sk-(?:proj-)?|AKIA)[A-Za-z0-9_-]{16,}",
    "embedded access information": r"https?://[^/\s]+:[^/\s]+@",
    "raw journal": r'"schema"\s*:\s*"unwind\.(?:receipt|observation|plan|effect)/1"',
}
ADDRESS = re.compile(r"(?<![\w.])[a-zA-Z0-9_+.-]+@([a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+)")


def command(*args: str):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def files(ref):
    if ref == "index":
        entries = command("ls-files", "--stage", "-z")
    else:
        entries = command("ls-tree", "-rz", ref)
    data = {}
    for entry in entries.split(b"\0"):
        if not entry:
            continue
        meta, name = entry.split(b"\t", 1)
        mode, kind, third = meta.split()
        if mode not in (b"100644", b"100755"):
            raise ValueError("No links or submodules are allowed.")
        key = kind if ref == "index" else third
        data[name.decode()] = key
    proc = subprocess.run(
        ["git", "cat-file", "--batch"],
        cwd=ROOT,
        input=b"\n".join(data.values()) + b"\n",
        capture_output=True,
        check=True,
    )
    body = proc.stdout
    out = {}
    pos = 0
    for name, key in data.items():
        end = body.index(b"\n", pos)
        sha, kind, length = body[pos:end].split()
        if sha != key or kind != b"blob":
            raise ValueError("Git object mismatch.")
        pos = end + 1
        raw = body[pos : pos + int(length)]
        pos += int(length) + 1
        if (ROOT / name).is_symlink() or raw != (ROOT / name).read_bytes():
            raise ValueError("Reviewed bytes differ from working file " + name)
        out[name] = raw
    return out


def inspect(data):
    errors = []

    def issue(name, why):
        errors.append(f"{name} · {why}")

    required = TOP | {
        "unwind/data/seating.json",
        "unwind/data/rentals.json",
        "unwind/data/harbor.json",
        "tests/flow.mjs",
        "ui/index.html",
        "ui/app.css",
        "ui/app.js",
        "mac/core.c",
        "mac/main.swift",
        "docs/protocol.md",
        "docs/safety.md",
        "docs/reproduce.md",
        "docs/research.md",
        "docs/model.md",
    }
    for name in sorted(required - data.keys()):
        issue(name, "required file missing")
    for name, raw in data.items():
        path = Path(name)
        if name not in TOP and path.suffix not in KINDS.get(str(path.parent), set()):
            issue(name, "outside public source scope")
        if (
            name == "docs/brief.md"
            or ".receipt." in name
            or any(s.startswith(".") for s in path.parts if s != ".gitignore")
        ):
            issue(name, "private or generated material")
        if len(raw) > 768 * 1024:
            issue(name, "unexpected size")
        try:
            src = raw.decode("utf-8")
        except UnicodeError:
            issue(name, "binary file")
            continue
        if b"\0" in raw:
            issue(name, "binary content")
        for reason, pattern in MARKERS.items():
            if reason == "raw journal" and path.suffix != ".json":
                continue
            if re.search(pattern, src):
                issue(name, reason)
        # A pinned npm dependency has the shape of an address.
        for host in ADDRESS.findall(src.replace("linkedom@0.18.12", "linkedom")):
            if not host.lower().endswith(".test"):
                issue(name, "check non-fixture address")
        if path.suffix == ".py":
            ast.parse(src, filename=name)
        if path.suffix == ".json":
            json.loads(src)
        if path.suffix == ".md":
            for link in re.findall(r"\]\(([^)]+)\)", src):
                dest = link.split("#")[0]
                if not dest or dest.startswith("https://"):
                    continue
                target = (ROOT / path.parent / unquote(dest)).resolve()
                if not target.is_relative_to(ROOT) or str(target.relative_to(ROOT)) not in data:
                    issue(name, "unresolved local link " + dest)
    version = tomllib.loads(data["pyproject.toml"].decode())["project"]["version"]
    for name in ("unwind/__init__.py", "mac/build.py"):
        if ('"' + version + '"') not in data[name].decode():
            issue(name, "version drift")
    if errors:
        print("\n".join(sorted(set(errors))), file=sys.stderr)
        raise SystemExit(1)
    print(
        json.dumps(
            {
                "checked_files": len(data),
                "bytes": sum(map(len, data.values())),
                "documents": sum(name.endswith(".md") for name in data),
                "version": version,
            }
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", choices=["index", "HEAD"], default="index")
    inspect(files(parser.parse_args().ref))
