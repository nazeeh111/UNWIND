"""Review a delayed, read-only agent proposal against both moments.

No model, command or external effect is re-run. The agent offers values and
pure calculations over version IDs. A held group needs a new proposal or an
explicit decision to leave it out. Approval goes through the regular writer.
"""

from __future__ import annotations

from . import Stop, require
from .causal import ARITY, BAD, IDENT, calculate, edges, op, ref, same, scalar
from .journal import canonical, seal


def evaluate(expr, read, depth=0):
    require(depth < 28, "The assistant calculation is too deeply nested.")
    if scalar(expr):
        return expr
    require(type(expr) is dict, "Expected a literal, a version, or a calculation.")
    if set(expr) == {"ref"}:
        key = expr["ref"]
        require(type(key) is str and key in read, "A version was unavailable at observation time.")
        return read[key]
    op, args = expr.get("op"), expr.get("args")
    require(
        set(expr) == {"op", "args"}
        and type(op) is str
        and op in ARITY
        and type(args) is list
        and 1 <= len(args) <= 32
        and ARITY[op] in (None, len(args)),
        "Unsupported proposal operation.",
    )
    if op == "opaque":
        require(scalar(args[1]) and scalar(args[2]), "Opaque results need frozen input and output.")
    value = calculate(op, [evaluate(a, read, depth + 1) for a in args])
    return value if scalar(value) else BAD


def substitute(expr, ids):
    if type(expr) is not dict:
        return expr
    if "ref" in expr:
        return ref(ids[expr["ref"]])
    return {"op": expr["op"], "args": [substitute(a, ids) for a in expr["args"]]}


def view(j, request):
    """Re-evaluate on the old snapshot first, then the current one."""
    require(
        set(request) <= {"kind", "packet", "defer"} and request.get("kind") == "proposal",
        "Use a proposal and optional deferred groups only.",
    )
    p = request["packet"]
    require(
        type(p) is dict
        and set(p) == {"schema", "workspace", "head", "key", "actor", "writes"}
        and p["schema"] == "unwind.proposal/1"
        and p["workspace"] == j.log[0]["workspace"]
        and len(canonical(p)) <= 512 * 1024,
        "Check the proposal format, size and workspace.",
    )
    require(
        type(p["key"]) is str
        and IDENT.fullmatch(p["key"])
        and type(p["actor"]) is str
        and 0 < len(p["actor"].strip()) <= 100,
        "Give this task a stable key and a short assistant name.",
    )
    require(
        type(p["writes"]) is list and 1 <= len(p["writes"]) <= 128, "Use one to 128 proposed edits."
    )
    prior = {r["id"]: r for r in j.log if r["kind"] == "prepare"}
    for r in j.log:
        if r["kind"] == "commit" and prior[r["id"]]["plan"].get("proposal", {}).get("key") == p["key"]:
            raise Stop(
                "This task was already accepted. Inspect receipt "
                + r["id"]
                + ". It cannot be replayed."
            )
    anchor = next((r for r in j.log if seal(r) == p["head"]), None)
    require(anchor and anchor["kind"] != "prepare", "The proposal is missing its original observation.")
    seq = anchor["seq"]
    record = j.record()
    original = {}
    missing = set()
    for e in record["events"]:
        address = e.get("slot")
        if not address:
            continue
        if e["seq"] <= seq:
            original[address] = e
        elif e["observed"] is None:
            missing.add(address)
    old = {e["id"]: e for e in original.values() if e["observed"] is not None}
    current = j.heads()
    versions = {k: e["observed"] for k, e in old.items()}
    rebound = {k: current[e["slot"]]["id"] for k, e in old.items()}
    today = {k: current[e["slot"]]["observed"] for k, e in old.items()}
    snapshot = next((s for s in reversed(j.snapshots) if s["seq"] <= seq), None)
    require(snapshot, "No documents were recorded at the named observation.")
    used = set()
    targets = set()
    rows = []
    held = set()
    formulas = {}
    groups = set()
    for i, w in enumerate(p["writes"]):
        require(
            isinstance(w, dict)
            and set(w) <= {"target", "expr", "proposed", "when", "group"}
            and {"target", "expr", "proposed"} <= w.keys(),
            "Unexpected assistant edit.",
        )
        key = w["target"]
        group = w.get("group", "together")
        require(
            type(key) is str and key in old and key not in targets, "Choose distinct, observed fields."
        )
        require(type(group) is str and IDENT.fullmatch(group), "Invalid group name.")
        groups.add(group)
        targets.add(key)
        e = old[key]
        require(not e.get("formula"), "Assistant edits may not overwrite a worksheet formula.")
        addr = e["slot"]
        expr = w["expr"]
        test = w.get("when", True)
        before = evaluate(expr, versions)
        require(
            same(before, w["proposed"])
            and type(before) is type(e["observed"])
            and evaluate(test, versions) is True,
            "The assistant’s original calculation or condition does not check out.",
        )
        reads = edges(expr) | edges(test)
        used |= reads | {key}
        value = evaluate(expr, today)
        target = current[addr]
        status = "unchanged"
        changed = sorted(k for k in reads if rebound[k] != k)
        reason = ""
        if target["id"] != key:
            reason = "Someone edited the destination after this task started."
        elif any(old[k]["slot"] in missing or today[k] is None for k in reads):
            reason = "An input vanished or lost its identity."
        elif evaluate(test, today) is not True:
            reason = "The assistant’s condition no longer holds."
        elif value is BAD or type(value) is not type(before):
            reason = "The recorded result cannot safely be reused with today’s inputs."
        elif not same(target["observed"], value):
            status = (
                "recalculated" if not same(before, value) else "rechecked" if changed else "proposed"
            )
        elif reads:
            # Explicit proposal formulas are future commitments. A matching
            # value alone does not mean the old field already had this rule.
            status = "link"
        if reason:
            status = "held"
            held.add(group)
        alias = f"unwind.offer.{i}"
        # A future recovery that falsifies the original condition must
        # withhold this result rather than retaining an obsolete calculation.
        guarded = expr if test is True else op("if", test, expr, op("opaque", False, True, before))
        formulas[alias] = substitute(guarded, rebound)
        rows.append(
            {
                "id": alias,
                "target": key,
                "current": target["id"],
                "path": e["path"],
                "field": e["field"],
                "before": target["observed"],
                "offered": before,
                "after": value if not reason else None,
                "group": group,
                "status": status,
                "reason": reason,
                "readChanges": changed,
            }
        )
    defer = request.get("defer", [])
    require(
        type(defer) is list and len(defer) == len(set(defer)) and set(defer) <= groups,
        "Choose only groups in this proposal.",
    )
    active = {}
    for r in rows:
        if r["group"] in held and r["status"] != "held":
            r["status"] = "held"
            r["reason"] = "Another edit in the same group needs review."
            r["after"] = None
        r["deferred"] = r["group"] in defer
        if not r["deferred"] and r["status"] not in ("held", "unchanged"):
            active[r["id"]] = formulas[r["id"]]
    witnesses = []
    for k in sorted(used):
        e = old[k]
        name = e["path"]
        witnesses.append(
            {
                "id": k,
                "current": rebound[k],
                "path": name,
                "field": e["field"],
                "before": versions[k],
                "now": today[k],
                "originalHash": snapshot["files"][name],
                "currentHash": j.current.get(name),
            }
        )
    return {
        "key": p["key"],
        "actor": p["actor"],
        "observedSeq": seq,
        "stale": p["head"] != j.head,
        "rows": rows,
        "held": sorted(held),
        "pending": sorted(held - set(defer)),
        "sources": witnesses,
    }, active


def compile_offer(j, request):
    """Append prospective aliases so old readers stay tied to old versions."""
    report, actions = view(j, request)
    data = j.record()
    ids = {e["id"] for e in data["events"]}
    live = {e["id"]: e for e in j.heads().values()}
    roots = []
    for entry in report["rows"]:
        key = entry["id"]
        if key not in actions:
            continue
        require(key not in ids, "Proposal identifier collision.")
        target = live[entry["target"]]
        e = {name: target[name] for name in ("path", "field", "slot", "observed")}
        e.update(
            id=key,
            actor=report["actor"],
            seq=len(j.log) + 1,
            previous=target["id"],
            expr=ref(target["id"]),
        )
        data["events"].append(e)
        roots.append(
            {
                "id": key,
                "path": e["path"],
                "field": e["field"],
                "actor": report["actor"],
                "before": entry["before"],
                "after": entry["after"],
                "seq": report["observedSeq"],
            }
        )
    return data, actions, roots, report
