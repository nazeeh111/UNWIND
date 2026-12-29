"""Reconcile explicit version reads and concurrent last-writer observations.

This models an atomic action order common to all fields. It is unsuitable for
merges with independently ordered last-writer clocks or unrecorded writes.
See docs/protocol.md for the graph and consistency criterion.
"""

from __future__ import annotations

from collections import defaultdict
from graphlib import CycleError, TopologicalSorter

from . import Stop, require
from .causal import IDENT, edges, op, ref, solve, var
from .journal import SPLIT, slot


def ordered(graph):
    try:
        return tuple(TopologicalSorter({k: sorted(graph[k]) for k in sorted(graph)}).static_order())
    except CycleError as err:
        raise Stop("Conflicting action order involving " + ", ".join(err.args[1][:10]) + ".") from err


def ancestors(graph):
    before = {}
    for k in ordered(graph):
        before[k] = set(graph[k])
        for p in graph[k]:
            before[k].update(before[p])
    return before


def components(groups, prior):
    # Maximal writes sharing an action or joined by an immutable order can
    # participate in one cycle. Disconnected groups admit independent orders.
    todo = set(groups)
    while todo:
        piece = {min(todo)}
        todo -= piece
        vertices = set(next(iter(piece)))
        while True:
            related = {
                g
                for g in todo
                if any(a == b or a in prior[b] or b in prior[a] for a in g for b in vertices)
            }
            if not related:
                break
            vertices.update(*related)
            todo -= related
            piece |= related
        yield sorted(piece), vertices


def order_checks(groups, prior):
    """Forbid cyclic prefixes of winner decisions. Never enumerate schedules."""
    checks = []
    visits = 0
    for component, vertices in components(groups, prior):
        if len(component) == 1:
            continue
        require(len(component) <= 24, "Too many coupled order choices. Split the synchronized trace.")
        graph = {v: prior[v] & vertices for v in vertices}

        def search(depth, assign, component=component, graph=graph):
            nonlocal visits
            if depth == len(component):
                return
            frontier = component[depth]
            key = groups[frontier]
            for winner in frontier:
                visits += 1
                require(visits <= 50000, "Conflict graph too large to reconcile exactly.")
                previous = graph[winner]
                graph[winner] = previous | (set(frontier) - {winner})
                condition = assign + [(key, winner)]
                try:
                    ordered(graph)
                except Stop:
                    # The conjunction of all decisions in this prefix is impossible.
                    expr = False
                    for name, action in reversed(condition):
                        expr = op("if", op("eq", var(name), action), expr, True)
                    checks.append(
                        {
                            "id": f"sync.check.{len(checks)}",
                            "observed": True,
                            "slot": None,
                            "expr": expr,
                            "actor": "Order check",
                        }
                    )
                    require(len(checks) <= 5000, "Too many identity conflicts.")
                else:
                    search(depth + 1, condition)
                graph[winner] = previous

        search(0, [])
    return checks


def compile_packet(packet):
    require(packet.get("schema") == "unwind.replicas/1", "Unrecognized synchronization evidence.")
    actions = packet["actions"]
    require(type(actions) is list and 1 <= len(actions) <= 800, "Invalid action count.")
    byid = {}
    writers = defaultdict(dict)
    versions = {}
    for a in actions:
        k = a["id"]
        require(IDENT.fullmatch(k) and k not in byid, "Duplicate action name.")
        require(
            type(a["actor"]) is str and a["actor"].strip() and len(a["actor"]) <= 100,
            "Missing writer name.",
        )
        byid[k] = a
        for w in a["writes"]:
            addr = slot(w["path"], w["field"])
            require(
                k not in writers[addr]
                and IDENT.fullmatch(w["id"])
                and w["id"] not in versions
                and not w["id"].startswith("sync."),
                "Duplicate field or version in synchronization evidence.",
            )
            writers[addr][k] = w["id"]
            versions[w["id"]] = (k, addr)
    require(0 < len(versions) <= 8000, "No version evidence or too many writes.")
    graph = {k: set(a.get("after", ())) for k, a in byid.items()}
    for k, a in byid.items():
        require(graph[k] <= byid.keys(), "Missing predecessor action.")
        for w in a["writes"]:
            prev = w.get("previous")
            if prev is not None:
                require(
                    prev in versions and versions[prev][1] == versions[w["id"]][1],
                    "Previous version belongs to a different field.",
                )
                graph[k].add(versions[prev][0])
            for read in edges(w.get("expr")):
                require(read in versions, "Unknown version in synchronized read.")
                graph[k].add(versions[read][0])
    before = ancestors(graph)
    history = []
    for k in ordered(graph):
        a = byid[k]
        for w in a["writes"]:
            e = {x: w[x] for x in ("id", "path", "field", "observed")}
            e.update(
                actor=a["actor"],
                slot=None,
                historic=True,
                action=k,
                previous=w.get("previous"),
                label=a.get("label", a["actor"]),
            )
            if "expr" in w:
                e["expr"] = w["expr"]
            history.append(e)
    visible = {}
    for p in packet["present"]:
        addr = slot(p["path"], p["field"])
        require(addr in writers and addr not in visible, "Missing or repeated observed field.")
        visible[addr] = p["observed"]
    require(visible, "A merge needs a present observation.")
    groups = {}
    variables = {}
    expressions = {}
    for addr in sorted(visible):
        versions_for_slot = writers[addr]
        maximal = tuple(
            sorted(a for a in versions_for_slot if not any(a in before[b] for b in versions_for_slot))
        )
        require(0 < len(maximal) <= 12, "Too many concurrent writers for one field.")
        if len(maximal) == 1:
            expressions[addr] = ref(versions_for_slot[maximal[0]])
            continue
        key = groups.setdefault(maximal, "sync.order." + str(len(groups)))
        if key not in variables:
            names = [byid[k]["actor"] for k in maximal]
            question = packet.get("questions", {}).get("|".join(maximal))
            if not question:
                question = "Which edit should take priority for " + addr.replace(SPLIT, " · ") + "?"
            variables[key] = {
                "question": question,
                "options": [
                    {
                        "value": k,
                        "label": byid[k].get(
                            "choice",
                            byid[k]["actor"] + (f" ({k})" if names.count(byid[k]["actor"]) > 1 else ""),
                        ),
                    }
                    for k in maximal
                ],
            }
        expr = ref(versions_for_slot[maximal[-1]])
        for k in reversed(maximal[:-1]):
            expr = op("if", op("eq", var(key), k), ref(versions_for_slot[k]), expr)
        expressions[addr] = expr
    checks = order_checks(groups, before)
    preface = history + checks
    merged = []
    for addr, expr in expressions.items():
        path, field = addr.split(SPLIT, 1)
        merged.append(
            {
                "id": f"sync.present.{len(merged)}",
                "expr": expr,
                "observed": visible[addr],
                "path": path,
                "field": field,
                "slot": addr,
                "actor": "Observed files",
            }
        )
    data = {
        "schema": "unwind.trace/1",
        "variables": variables,
        "events": preface + merged,
        "external": packet.get("external", []),
    }
    anchor = history[0]
    result = solve(data, {anchor["id"]: anchor["observed"]})
    return {
        "model": data,
        "preface": preface,
        "expressions": expressions,
        "visible": visible,
        "summary": {
            "actions": len(actions),
            "versions": len(versions),
            "joint_choices": len(groups),
            "cyclic_prefixes": len(checks),
            "consistent_winner_assignments": result["worlds"],
        },
    }


def attach(j, packet):
    require(not j.snapshots, "Import synchronized evidence into a new history.")
    result = compile_packet(packet)
    return j.capture(
        "Synchronized copies",
        "Observed files",
        expressions=result["expressions"],
        variables=result["model"]["variables"],
        external=result["model"]["external"],
        preface=result["preface"],
        assertions=result["visible"],
        origin={"kind": "replicas", "packet": packet, "summary": result["summary"]},
    )
