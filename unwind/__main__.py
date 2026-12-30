"""Command-line entry point. The preview digest authorizes exactly one transition."""

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

from . import Stop, __version__, require
from .causal import solve
from .examples import EXAMPLES, create_demo
from .journal import Folder, Journal, seal
from .planner import apply_plan, catalog, preview, receipt
from .service import pipe, state


def load(path):
    return json.loads(Path(path).read_bytes()) if path != "-" else json.load(sys.stdin)


def run(args=None):
    parser = argparse.ArgumentParser(
        prog="unwind", description="Inspect and selectively repair a private folder."
    )
    parser.add_argument(
        "--private", action="store_true", help="prompt for a protected Mac history password"
    )
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("demo", help="create a fresh sample folder and private journal")
    p.add_argument("directory")
    p.add_argument("--example", choices=list(EXAMPLES), default="dinner")
    p = sub.add_parser("solve", help="analyze a portable model without opening documents")
    p.add_argument("case")
    p = sub.add_parser("reconcile", help="check replica actions and preview a shared outcome")
    p.add_argument("packet")
    p.add_argument("--interventions", help="JSON mapping of version names to corrected values")
    p.add_argument("--answers", default="{}")
    p = sub.add_parser("mcp", help="serve one selected observation over read-only standard I/O")
    p.add_argument("snapshot", help="private snapshot from the share command")
    p = sub.add_parser("pipe", help="local desktop JSON interface")
    p.add_argument("directory")

    def scoped(command, help):
        p = sub.add_parser(command, help=help)
        p.add_argument("history", help="directory containing the private history.sqlite")
        return p

    p = scoped("init", "save a first copy or compare an earlier folder with today's files")
    p.add_argument("folder")
    hist = p.add_mutually_exclusive_group()
    hist.add_argument(
        "--earlier",
        action="append",
        metavar="DIR",
        help="matching earlier files in a separate folder, repeat oldest first",
    )
    hist.add_argument("--replicas", help="import a matching action packet")
    hist.add_argument(
        "--git",
        type=int,
        metavar="N",
        help="read up to N first-parent commits for current top-level files",
    )
    p = scoped("capture", "record saved edits and, optionally, an agent's evidence")
    p.add_argument("label")
    p.add_argument("--actor", default="You")
    p.add_argument("--evidence")
    scoped("status", "show scope, history, pending writes and receipts")
    p = scoped("share", "write a readable snapshot of selected fields to a new private file")
    p.add_argument("destination")
    p.add_argument("fields", nargs="+", help="specific version IDs from heads")
    scoped("observe", "read a consistent journal head and present field versions")
    scoped("effects", "check durable reservations before a retry")
    p = scoped("outside", "preview or reserve one business operation, without sending it")
    p.add_argument("spec")
    p.add_argument("--approve")
    p = scoped("confirm", "record a receipt from the actual service")
    p.add_argument("key")
    p.add_argument("id")
    p.add_argument("status", choices=("confirmed", "sent", "rejected", "canceled"))
    p.add_argument("reference")
    scoped("heads", "list current version identifiers for agents")
    scoped("verify", "check journal entries, stored content and the current folder")
    p = scoped("describe", "resolve an ordinary-language correction and keep clauses")
    p.add_argument("description")
    p = scoped("quote", "compare saved quote, workbook and draft revisions")
    p.add_argument("description")
    p.add_argument(
        "--answers", default="{}", help="one displayed question key and zero-based option index as JSON"
    )
    p.add_argument("--detail", action="store_true")
    p = scoped("revise", "correct a completed quote while preserving subsequent work")
    p.add_argument("receipt")
    p.add_argument("--quantity", type=int)
    p.add_argument("--policy", choices=("rate", "fixed"))
    p = scoped("find", "find likely changes from a description")
    p.add_argument("query", nargs="?", default="")
    p.add_argument(
        "--current", action="store_true", help="search current values for a direct correction"
    )
    p = scoped("align", "propose a column reconstruction using a second CSV as evidence")
    p.add_argument("target")
    p.add_argument("column")
    p.add_argument("index")
    p.add_argument("anchors", nargs="+")
    p.add_argument("--answers", default="{}")
    p.add_argument("--partial", action="store_true")
    p.add_argument("--owner-key")
    p.add_argument("--index-key")
    p.add_argument("--anchor-map", help="JSON object from roster clues to index columns")
    p.add_argument("--strategy", choices=["one", "fewest"], default="fewest")
    p.add_argument("--follow", action="store_true")
    p = scoped("consider", "compare question costs for a finite set of flexible input choices")
    p.add_argument("request", help="original correction request, as JSON")
    p.add_argument("spec", help="unwind.flex/1 agreement as JSON")
    p.add_argument("--answers", default="{}")
    p = scoped("preview", "compute a proposal without changing documents")
    p.add_argument("event", nargs="?")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--fix", metavar="VALUE")
    group.add_argument("--reverse", metavar="RECEIPT")
    group.add_argument("--request", metavar="FILE")
    p.add_argument("--answers", default="{}", help="JSON object mapping choice names to option indexes")
    p.add_argument("--detail", action="store_true")
    p.add_argument("--no-infer", action="store_true")
    p = scoped("apply", "recompute and authorize the exact preview")
    p.add_argument("file", help="reviewed preview JSON")
    p.add_argument("--approve", required=True, help="full approval digest from the preview")
    p = scoped("resolve", "finish or reverse an interrupted write after checking status")
    p.add_argument("id")
    p.add_argument("action", choices=["finish", "reverse", "preserve", "accept"])
    p.add_argument("--approve", required=True, help="current action digest from status")
    p = scoped("receipt", "inspect a completed recovery and export its evidence")
    p.add_argument("id")
    p.add_argument("--bytes", action="store_true", help="include full before and after documents")
    ns = parser.parse_args(args)
    c = ns.cmd
    if c == "demo":
        store = create_demo(ns.directory, ns.example)
        with Journal(store) as j:
            return {
                "history": str(store.absolute()),
                "folder": str(j.folder.path),
                "candidates": catalog(
                    j,
                    {"moving": "move date", "harbor": "ferry pier", "kits": "student count"}.get(
                        ns.example, "guest count"
                    ),
                    1,
                ),
            }
    if c == "mcp":
        from .bridge import serve

        return serve(ns.snapshot)
    if c == "pipe":
        return pipe(ns.directory)
    if c == "reconcile":
        from .replicas import compile_packet

        merged = compile_packet(load(ns.packet))
        if not ns.interventions:
            return merged["summary"]
        return {
            "summary": merged["summary"],
            "result": solve(merged["model"], json.loads(ns.interventions), json.loads(ns.answers)),
        }
    if c == "solve":
        case = load(ns.case)
        return solve(case["model"], case["interventions"], case.get("answers"))
    secret = None
    if ns.private:
        import getpass

        require(sys.stdin.isatty(), "An interactive terminal is required for password entry.")
        secret = getpass.getpass("Local history password: ")
        if c == "init":
            require(secret == getpass.getpass("Repeat the password: "), "The two passwords differ.")
    if c == "init":
        require(not Path(ns.history).exists(), "Use a fresh history directory.")
        if ns.replicas:
            from .replicas import attach, compile_packet

            packet = load(ns.replicas)
            compile_packet(packet)
            with Journal(ns.history, ns.folder, create=True, secret=secret) as j:
                attach(j, packet)
                return state(j)
        if ns.git is not None:
            from .git_history import import_history, read_history

            folder = Folder(ns.folder)
            try:
                records = read_history(folder, ns.git)
            finally:
                os.close(folder.fd)
            with Journal(ns.history, ns.folder, create=True, secret=secret) as j:
                import_history(j, records)
                return state(j)
        if ns.earlier:
            from .revisions import import_copies, read_copies

            folder = Folder(ns.folder)
            try:
                copies = read_copies(folder, ns.earlier, ns.history)
            finally:
                os.close(folder.fd)
            with Journal(ns.history, ns.folder, create=True, secret=secret) as j:
                import_copies(j, copies)
                return state(j)
        with Journal(ns.history, ns.folder, create=True, secret=secret) as j:
            j.capture("Today's files")
            return state(j)
    with Journal(ns.history, secret=secret) as j:
        if c == "share":
            from .bridge import export

            return export(j, ns.fields, ns.destination)
        if c == "status":
            return state(j)
        if c == "verify":
            result = j.verify()
            j.verify_current()
            return {**result, "current": True}
        if c == "heads":
            return [
                {k: e[k] for k in ("id", "path", "field", "observed")}
                for e in j.heads().values()
                if e["observed"] is not None
            ]
        if c == "quote":
            from .intent import quote_request

            request = quote_request(j, ns.description)["request"]
            return preview(j, request, json.loads(ns.answers), ns.detail)
        if c == "revise":
            fields = {
                k: v for k, v in (("quantity", ns.quantity), ("policy", ns.policy)) if v is not None
            }
            return preview(j, {"kind": "revise", "id": ns.receipt, **fields})
        if c == "describe":
            from .intent import suggest

            candidate = suggest(j, ns.description)
            return {"suggestion": candidate, "matches": catalog(j, ns.description, 10)}
        if c == "find":
            return catalog(j, ns.query, 100, ns.current)
        if c in ("capture", "observe", "effects", "outside", "confirm"):
            from . import agent

            if c == "observe":
                return agent.observe(j)
            if c == "effects":
                return agent.effect_status(j)
            if c == "outside":
                spec = load(ns.spec)
                return agent.proposal(j, spec) if not ns.approve else agent.reserve(j, spec, ns.approve)
            if c == "confirm":
                return agent.settle(j, ns.key, ns.id, ns.status, ns.reference)
            r = (
                agent.capture(j, load(ns.evidence), ns.label, ns.actor)
                if ns.evidence
                else j.capture(ns.label, ns.actor)
            )
            return {"captured": bool(r), "head": j.head, "events": r["events"] if r else []}
        if c == "align":
            mapping = {
                k: v
                for k, v in (
                    ("ownerKey", ns.owner_key),
                    ("indexKey", ns.index_key),
                    ("anchorMap", json.loads(ns.anchor_map) if ns.anchor_map else None),
                )
                if v is not None
            }
            return preview(
                j,
                {
                    "kind": "align",
                    **mapping,
                    "strategy": ns.strategy,
                    "target": ns.target,
                    "index": ns.index,
                    "column": ns.column,
                    "anchors": ns.anchors,
                    "follow": ns.follow,
                    "partial": ns.partial,
                },
                json.loads(ns.answers),
            )
        if c == "consider":
            from .planner import consider

            return consider(j, load(ns.request), load(ns.spec), json.loads(ns.answers))
        if c == "preview":
            if ns.request:
                req = load(ns.request)
            elif ns.reverse:
                req = {"kind": "reverse", "id": ns.reverse}
            elif ns.fix is not None:
                req = {"kind": "fix", "event": ns.event, "value": ns.fix}
            else:
                req = {"kind": "undo", "event": ns.event}
            if ns.no_infer:
                req["infer"] = False
            return preview(j, req, json.loads(ns.answers), ns.detail)
        if c == "apply":
            p = load(ns.file)
            require(
                p == preview(j, p["request"], p["answers"], "proof" in p),
                "That preview changed. Generate and review a new one.",
            )
            r = apply_plan(j, p["request"], p["answers"], ns.approve)
            return {"id": r["id"], "digest": seal(r), "files": r["files"]}
        if c == "receipt":
            return receipt(j, ns.id, ns.bytes)
        if c == "resolve":
            result = j.resolve(ns.id, ns.action, ns.approve)
            return {"id": ns.id, "outcome": result["kind"]}


def main():
    os.umask(0o077)
    try:
        output = run()
        if output is not None:
            print(json.dumps(output, ensure_ascii=False, indent=2))
    except (Stop, OSError, ValueError, KeyError, TypeError, sqlite3.Error, RecursionError) as err:
        print(f"UNWIND stopped. {err}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
