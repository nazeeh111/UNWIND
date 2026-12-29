"""Opt-in agent protocol. No outbound call, credential or transport is implemented here.

An agent should use observations to create a sidecar and an independent gateway
should own the business identity of each irreversible operation. See docs/protocol.md.
"""

from __future__ import annotations

from . import require
from .causal import IDENT, edges
from .journal import seal, slot


def observe(j):
    """Read an exact state token and versioned fields for an instrumented client."""
    require(not j.pending, "A recovery needs attention before reading this folder.")
    j.verify_current()
    return {
        "schema": "unwind.observation/1",
        "head": j.head,
        "workspace": j.log[0]["workspace"],
        "fields": [
            {k: e[k] for k in ("id", "path", "field", "observed")}
            for e in j.heads().values()
            if e["observed"] is not None
        ],
    }


def validate_reads(j, read_ids):
    require(
        isinstance(read_ids, list)
        and all(isinstance(x, str) for x in read_ids)
        and len(set(read_ids)) == len(read_ids),
        "Name each input version once.",
    )
    current = {v["id"] for v in j.heads().values() if v["observed"] is not None}
    require(
        set(read_ids) <= current, "A referenced value was replaced. Read the current versions again."
    )


def capture(j, spec, label, actor):
    """Validate declared inputs, outputs and their observed bytes before recording."""
    require(
        spec.get("schema") == "unwind.evidence/1" and spec.get("head") == j.head,
        "Agent evidence has an outdated or missing journal head.",
    )
    require(
        spec.get("workspace", j.log[0]["workspace"]) == j.log[0]["workspace"],
        "These observations belong to another workspace.",
    )
    writes = spec.get("writes", [])
    rules = spec.get("contracts", [])
    expr = {slot(x["path"], x["field"]): x["expr"] for x in writes}
    contracts = {slot(x["path"], x["field"]): x["rule"] for x in rules}
    require(
        len(expr) == len(writes)
        and len(contracts) == len(rules)
        and not expr.keys() & contracts.keys(),
        "Repeated field within an agent capture.",
    )
    if "reads" in spec:
        validate_reads(j, spec["reads"])
        inputs = set().union(
            *(edges(e) for e in expr.values()), *(edges(c["expr"]) for c in contracts.values())
        )
        require(inputs <= set(spec["reads"]), "A recipe refers to an undeclared version.")
    expected = {slot(x["path"], x["field"]): x["observed"] for x in writes + rules if "observed" in x}
    return j.capture(
        label,
        actor,
        expressions=expr,
        variables=spec.get("variables"),
        facts=spec.get("facts", []),
        external=spec.get("external", []),
        contracts=contracts,
        origin=spec.get("origin"),
        assertions=expected,
    )


def effect_status(j):
    """Outside-effect records survive all local recovery operations."""
    effects = {}
    for r in j.log:
        if r["kind"] == "reserved":
            effects[r["op"]["key"]] = {
                **r["op"],
                "id": r["id"],
                "status": "unknown",
                "reservedAt": r["time"],
                "next": "Check the original service. Do not repeat this action.",
            }
        if r["kind"] == "confirmed":
            record = effects[r["key"]]
            require(
                record["id"] == r["id"] and record["status"] == "unknown",
                "Invalid acknowledgment order.",
            )
            record.update(status=r["status"], confirmation=r["confirmation"], next=r["next"])
    return effects


def proposal(j, spec):
    """Bind a human-reviewable description and exact payload digest to this history."""
    require(not j.pending, "Resolve the pending repair first.")
    require(
        isinstance(spec, dict)
        and set(spec) == {"head", "key", "label", "destination", "payload", "reads"},
        "Use a stable operation key, destination, label, exact payload, head and versioned reads.",
    )
    require(IDENT.fullmatch(spec["key"]), "Invalid business operation key.")
    require(
        all(
            isinstance(spec[k], str) and 0 < len(spec[k].strip()) <= 500
            for k in ("label", "destination")
        ),
        "Name the external effect and who or what it will reach.",
    )
    existing = effect_status(j).get(spec["key"])
    if existing:
        return {"eligible": False, "action": "inspect", "prior": existing}
    require(spec["head"] == j.head, "The folder history changed. Review a fresh proposal.")
    validate_reads(j, spec["reads"])
    j.verify_current()
    plan = {"schema": "unwind.effect/1", "workspace": j.log[0]["workspace"], **spec}
    return {"eligible": True, "action": "review", "plan": plan, "approval": seal(plan)}


def reserve(j, spec, approval):
    """Consume one reviewed business key BEFORE any external transport can be attempted."""
    pre = proposal(j, spec)
    if not pre["eligible"]:
        return pre
    require(approval == pre["approval"], "This approval does not match the outside action.")
    # Do not retain the potentially sensitive payload in the effect index.
    op = {k: spec[k] for k in ("key", "label", "destination", "reads")}
    op["payloadDigest"] = seal(spec["payload"])
    item = j.append("reserved", id=seal({"op": op, "head": j.head}), op=op, approval=approval)
    return {
        "issued": True,
        "id": item["id"],
        "action": "reserved",
        "payloadDigest": op["payloadDigest"],
    }


def settle(j, key, identifier, status, confirmation):
    """Record the observed remote fact. Never restore or reissue a consumed key."""
    require(not j.pending, "Resolve the pending repair first.")
    require(
        status in ("sent", "confirmed", "rejected", "canceled")
        and isinstance(confirmation, str)
        and 0 < len(confirmation.strip()) <= 256,
        "Use a confirmed outcome and a short receipt reference.",
    )
    current = effect_status(j).get(key)
    require(current and current["id"] == identifier, "Receipt does not match a reserved operation.")
    if current["status"] != "unknown":
        require(
            current["status"] == status and current["confirmation"] == confirmation,
            "Conflicting confirmations. Check the original service.",
        )
        return current
    j.append(
        "confirmed",
        key=key,
        id=identifier,
        status=status,
        confirmation=confirmation,
        next="Check the original service before deciding whether to follow up.",
    )
    return effect_status(j)[key]
