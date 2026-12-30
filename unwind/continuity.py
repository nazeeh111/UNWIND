"""Preserve data flow across a repair, including currently insensitive fields.

Old actions stay in the journal. The extra versions describe how to calculate
the new present if it is edited again. No agent or outside service is invoked.
"""

from __future__ import annotations

from . import require
from .causal import edges, ref, solve


def compile_lineage(journal, plan, aliases=()):
    proof = plan["proof"]
    trace = proof["model"]
    heads = proof["projection"]["heads"]
    edits = proof["interventions"]
    original = journal.record()
    observed = {e["id"]: e for e in original["events"]}
    prospective = {
        e["id"]: e
        for e in trace["events"]
        if plan.get("proposal") and e["id"] in edits and e["id"] not in observed
    }
    observed.update(prospective)

    def predecessor(k):
        return prospective[k]["previous"] if k in prospective else k

    # Match the document writer's stable (sorted slot) numbering.
    changed = {c["id"]: c["after"] for c in plan["changes"]}
    seq = len(journal.log) + 2
    names = {k: f"s{seq}.{i}" for i, k in enumerate(sorted(changed, key=lambda k: observed[k]["slot"]))}
    known = {
        k: trace["variables"][k]["options"][index]["value"]
        for k, index in {**proof["projection"]["forced"], **plan["answers"]}.items()
    }
    generated = {}
    # References to intermediate values that have since been overwritten are
    # inlined into surviving expressions, never written back as visible state.
    mapping = {}
    events = []
    size = 0

    def rewrite(x, sub, depth=0):
        nonlocal size
        size += 1
        require(size <= 150000 and depth < 36, "Linked calculations are too large to keep safely.")
        if not isinstance(x, dict):
            return x
        if "ref" in x:
            return sub.get(x["ref"], x)
        if "var" in x:
            k = x["var"]
            if k in known:
                return known[k]
            if k not in original["variables"]:
                generated[k] = trace["variables"][k]
            return x
        args = [rewrite(a, sub, depth + 1) for a in x["args"]]
        if x["op"] == "if" and type(args[0]) is bool:
            return args[1] if args[0] else args[2]
        return {"op": x["op"], "args": args}

    def emit(e, expression, contract=None):
        k = e["id"]
        identifier = names.get(k, f"s{seq}.r{len(events)}")
        item = {
            "id": identifier,
            "slot": e["slot"],
            "path": e["path"],
            "field": e["field"],
            "actor": e["actor"] if k in prospective else "UNWIND",
            "previous": predecessor(k),
            "observed": changed.get(k, e["observed"]),
            "seq": seq,
            "expr": expression,
        }
        if k not in names:
            item["sameValue"] = True
        if contract is not None:
            item["contract"] = contract
        if e.get("formula"):
            item["formula"] = e["formula"]
        if e.get("sheetNumber"):
            item["sheetNumber"] = True
        events.append(item)
        return ref(identifier)

    # A clean reversal restores predecessor recipes, including aliases of
    # unchanged fields. Subsequent writes still take precedence for each slot.
    reverse = {}
    if plan["request"].get("kind") == "reverse":
        commit = next(r for r in journal.snapshots if r.get("id") == plan["request"]["id"])
        for e in commit.get("lineage", commit["events"]):
            if heads.get(e["slot"]) == e["id"] and e.get("previous") in observed:
                reverse[e["previous"]] = e
    restoration = {}
    for e in trace["events"]:
        k = e["id"]
        if k in mapping:
            continue
        if k in reverse:
            old = observed[k]
            repl = reverse[k]
            formula = rewrite(old.get("expr", old["observed"]), restoration)
            contract = old.get("contract")
            if contract:
                contract = {**contract, "expr": rewrite(contract["expr"], restoration)}
            restoration[k] = mapping[repl["id"]] = emit(repl, formula, contract)
        elif reverse and k in observed and edges(observed[k].get("expr")) & restoration.keys():
            # A prior document may have been rewritten. A later live recipe
            # can still reach its old hidden version.
            old = observed[k]
            restored = {**restoration, **mapping}
            expression = rewrite(old["expr"], restored)
            if old.get("slot") and heads[old["slot"]] == k and k not in edits:
                contract = old.get("contract")
                if contract:
                    contract = {**contract, "expr": rewrite(contract["expr"], restored)}
                restoration[k] = mapping[k] = emit(e, expression, contract)
                continue
            restoration[k] = expression
        expr = e.get("expr", e["observed"])
        if k in edits:
            expression = rewrite(edits[k], mapping)
        elif k in aliases and not e.get("formula") and not edges(e.get("expr")):
            # An unchanged agreed input still belongs to the new order.
            # Rebind future readers at approval and leave past ones alone.
            expression = e["observed"]
        elif edges(expr) & mapping.keys():
            if "contract" in e and e["id"] in changed:
                expression = rewrite(e["contract"]["expr"], mapping)
            else:
                expression = rewrite(expr, mapping)
        else:
            continue
        if e.get("slot") and heads[e["slot"]] == k:
            mapping[k] = emit(e, expression)
        else:
            mapping[k] = expression

    require(
        {e["previous"] for e in events if not e.get("sameValue")} == {predecessor(k) for k in changed},
        "Recovery would lose an active dependency.",
    )
    # Validate before authorization. A failed reconstruction must never strand
    # a partial transaction or narrow prior uncertainty without an answer.
    original["events"].extend(events)
    original["variables"].update(generated)
    first = original["events"][0]
    check = solve(original, {first["id"]: first["observed"]})
    require(not check["outcomes"], "Could not preserve prior calculations.")
    return events, generated
