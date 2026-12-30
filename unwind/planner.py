"""Resolve a human request to versions, compile hypotheses, produce a sealed preview."""

from __future__ import annotations

import base64
import copy
import re
import unicodedata
from collections import defaultdict

from . import Stop, require
from .causal import edges, op, ref, same, solve, var
from .continuity import compile_lineage
from .induction import pattern_links
from .journal import digest, seal


def short(value, size=125):
    text = str(value).strip()
    return text if len(text) <= size else text[: size - 1] + "…"


def terms(text):
    text = unicodedata.normalize("NFKD", text.casefold())
    text = "".join(c for c in text if not unicodedata.combining(c))
    groups = [
        "people person guests guest count headcount attendance attendees seats invites rsvp party",
        "food catering meal dinner lunch kitchen meals supper",
        "price cost money dollars fee budget charge bill quote",
        "location venue place room address hall",
        "date day calendar schedule timing scheduled",
        "key keys",
        "table tables seating",
        "vase vases",
        "email message mail draft invite invitation",
        "helper agent assistant robot ai bot automation",
        "wrote set put changed edited entered typed copied moved replaced updated",
        "mistake error wrong incorrect accidentally undo fix revert reverse",
        "word docx document letter",
        "excel xlsx numbers sheet spreadsheet",
        "note notes markdown md obsidian",
    ]
    canon = {s: group.split()[0] for group in groups for s in group.split()}
    stop = set(
        "the i we a our an to for in by my of from instead me and that it is was as but on with should have been not change please when this did can undo mistake wrote".split()
    )
    return set(
        t
        for raw in re.findall(r"[a-zA-Z]+|[0-9]+|[^\W\d_]+", text)
        if (t := canon.get(raw, raw)) not in stop
    )


def catalog(journal, query="", limit=18, include_initial=False):
    events = journal.record()["events"]
    by_id = {e["id"]: e for e in events}
    snaps = {r["seq"]: r for r in journal.snapshots}
    heads = journal.heads()
    q = terms(query)
    numeric_pair = re.search(
        r"(?<!\d)(\d+)\b.{0,34}?\b(?:instead of|should (?:be|have been)|meant|back to)\s+(\d+)\b",
        query,
        re.I,
    )
    pasted = query.casefold().split()
    scored = []
    for e in events:
        if e.get("formula") or not (e.get("slot") or e.get("historic")) or e["observed"] is None:
            continue
        old = by_id.get(e.get("previous"))
        can_undo = old and old["observed"] is not None and not same(old["observed"], e["observed"])
        current = bool(e.get("slot") and heads[e["slot"]]["id"] == e["id"])
        if include_initial:
            if not current:
                continue
        elif not can_undo:
            continue
        label = e.get("label", snaps[e["seq"]]["label"])
        before = old["observed"] if old else None
        groups = [
            (terms(e["field"]), 7),
            (terms(e["path"]), 4),
            (terms(label + " " + e["actor"]), 3),
            (terms(str(e["observed"])), 5),
            (terms(str(before)), 4),
        ]
        # A word repeated in before/after or in a filename and a field is
        # still a single piece of evidence. Reward coverage and original causes.
        score = sum(max((w for t, w in groups if token in t), default=0) for token in q)
        overlap = sum(any(token in t for t, _ in groups) for token in q)
        score += 7 * overlap
        if len(pasted) > 1 and " ".join(pasted) in label.casefold():
            score += 8
        if numeric_pair and str(e["observed"]) == numeric_pair[1] and str(before) == numeric_pair[2]:
            score += 11
        if q and not score:
            continue
        if q:
            score += (4 if "expr" not in e else 0) + (1 if e["actor"] == "You" else 0)
            if snaps[e["seq"]]["kind"] == "commit" and "recovery" not in q:
                score -= 5
        result = {k: e[k] for k in ("id", "path", "field", "actor", "seq", "observed")}
        result.update(
            previous=before,
            current=current,
            canUndo=bool(can_undo),
            label=label,
            time=snaps[e["seq"]]["time"],
        )
        scored.append((score, e["seq"], result))
    return [row[2] for row in sorted(scored, key=lambda r: (-r[0], -r[1]))[:limit]]


def common_change(bad, good):
    """Find the smallest changed sequence of complete words between two strings."""
    if type(bad) not in (int, str) or type(good) not in (int, str):
        return None
    a, b = [re.findall(r"\w+|\s+|[^\w\s]", str(v)) for v in (bad, good)]
    start = 0
    while start < min(len(a), len(b)) and a[start] == b[start]:
        start += 1
    end = 0
    while end < min(len(a), len(b)) - start and a[-end - 1] == b[-end - 1]:
        end += 1
    old = "".join(a[start : len(a) - end])
    new = "".join(b[start : len(b) - end])
    if old.strip() and new.strip() and len(old) <= 160 and len(new) <= 160:
        return old, new
    return None


def unique_hit(text, token):
    return (
        type(text) in (str, int)
        and str(text).count(token) == 1
        and re.search(r"(?<!\w)" + re.escape(token) + r"(?!\w)", str(text)) is not None
    )


def binary(question, yes, no):
    return {
        "question": question,
        "options": [{"value": True, "label": yes}, {"value": False, "label": no}],
    }


def typed(observed, value):
    if type(observed) is int and type(value) is str and re.fullmatch("-?[0-9]{1,16}", value):
        value = int(value)
    if type(observed) is bool and type(value) is str and value.lower() in ("true", "false"):
        value = value.lower() == "true"
    require(type(observed) is type(value), "The new value needs to match this field's type.")
    return value


def compile_request(journal, request, transfers=None):
    data = copy.deepcopy(journal.record())
    events = data["events"]
    by_id = {e["id"]: e for e in events}
    heads = journal.heads()
    interventions, roots, generated = {}, [], {}
    kind = request.get("kind", "undo")
    earliest = len(journal.log) + 1
    if kind == "reverse":
        commit = next((r for r in journal.snapshots if r.get("id") == request["id"]), None)
        require(commit and commit["kind"] == "commit", "No completed recovery with that receipt.")
        items = [{"event": e["id"]} for e in commit["events"] if not by_id[e["id"]].get("formula")]
        require(items, "No visible changes to reverse.")
        from .decisions import carry_back

        source = journal.log[commit["seq"] - 2]["plan"]
        if source.get("quote") or source.get("decision") or source.get("reversal", {}).get("order"):
            require(
                set(request) == {"kind", "id"}, "Review the complete order reversal before applying it."
            )
        extras, transferred = carry_back(journal, commit, by_id)
        items.extend(extras)
        if transfers is not None:
            transfers.update(transferred)
    else:
        require(kind in ("undo", "fix"), "Unknown kind of repair.")
        items = request.get("items", [request])
    require(1 <= len(items) <= 3000, "Select at least one change.")
    for item in items:
        key = item["event"]
        e = by_id.get(key)
        require(
            e
            and (e.get("slot") or e.get("historic"))
            and key not in interventions
            and e["observed"] is not None,
            "This change cannot be selected.",
        )
        require(not e.get("formula"), "Choose the input instead of the formula result.")
        if kind == "reverse" and "value" in item:
            value = item["value"]
        elif kind == "fix":
            if e.get("sheetNumber"):
                from .sheets import number

                value = number(item["value"])
            else:
                value = typed(e["observed"], item["value"])
        else:
            prior = by_id.get(e.get("previous"))
            require(
                prior and prior["observed"] is not None,
                "This field has no earlier value. Enter a correction.",
            )
            value = prior["observed"]
        require(not same(e["observed"], value), "The new value is already there.")
        interventions[key] = value
        roots.append(
            {
                "id": key,
                "path": e["path"],
                "field": e["field"],
                "before": e["observed"],
                "after": value,
                "seq": e["seq"],
                "actor": e["actor"],
                "current": bool(e.get("slot") and heads[e["slot"]]["id"] == key),
                "previous": by_id.get(e.get("previous"), {}).get("observed"),
                "live": heads.get(e.get("slot"), {}).get("observed"),
            }
        )
        earliest = min(earliest, e["seq"])
    # Candidate links are NEVER inferred as facts. A synthetic scalar contains
    # only the nominated value change, not a purported historical read.
    hints, synthetic = [], []
    if kind != "reverse" and request.get("infer", True):
        for n, r in enumerate(roots):
            delta = common_change(r["before"], r["after"])
            if delta and delta not in [pair for _, pair, _ in hints]:
                key = f"unwind.hint.{n}"
                require(key not in by_id, "Reserved identifier.")
                synthetic.append({"id": key, "slot": None, "observed": delta[0]})
                interventions[key] = delta[1]
                hints.append((r, delta, key))
    patterns = {}
    if len(roots) == 1 and kind != "reverse" and request.get("infer", True):
        anchor = by_id[roots[0]["id"]]
        if "expr" not in anchor and anchor.get("slot"):
            # Simultaneous, uninstrumented observations. The candidate input
            # has no readers within itself and may be placed first in its group.
            pos = next(i for i, e in enumerate(events) if e["seq"] == anchor["seq"])
            events.remove(anchor)
            events.insert(pos, anchor)
            patterns = pattern_links(events, roots[0], by_id)
    affected = set(interventions)
    seen = set()
    for e in events:
        seen.add(e["id"])
        if e["id"] in interventions:
            continue
        if "expr" in e:
            if edges(e["expr"]) & affected:
                affected.add(e["id"])
            continue
        if e["seq"] < earliest or not e.get("slot") or e["observed"] is None:
            continue
        if e["id"] in patterns:
            key, choice, expr, description = patterns[e["id"]]
            require(key not in data["variables"], "Reserved question name.")
            data["variables"][key] = choice
            generated[e["id"]] = description
            e["expr"] = expr
            affected.add(e["id"])
            continue
        old = by_id.get(e.get("previous"))
        v = e["observed"]
        guess, label, explanation, key = None, None, None, "guess." + e["id"]
        if old and old["id"] in affected and type(old["observed"]) is str and type(v) is str:
            # A later rewrite is a new intention unless the user explicitly
            # elects to transplant the earlier correction into it.
            if (
                old["observed"]
                and old["observed"] in v
                or any(
                    unique_hit(v, pair[0]) and unique_hit(old["observed"], pair[0])
                    for _, pair, _ in hints
                )
            ):
                guess = op("splice", old["observed"], v, ref(old["id"]))
                label = "Carry the correction forward"
                explanation = "A later edit still contains the old wording."
        if guess is None:
            for root, (bad, good), source in hints:
                if not unique_hit(v, bad):
                    continue
                # A value unchanged since before the mistake is independent evidence.
                if kind == "undo" and (
                    e["seq"] < root["seq"] or old and unique_hit(old["observed"], bad)
                ):
                    continue
                if kind == "fix" and heads[e["slot"]]["id"] != e["id"]:
                    continue
                if type(v) is int and not re.fullmatch("-?[0-9]{1,15}", good):
                    continue
                replacement = ref(source)
                if root["id"] in seen and str(root["before"]) == bad and str(root["after"]) == good:
                    replacement = op("text", ref(root["id"]))
                guess = op("replace", str(v), bad, replacement)
                if type(v) is int:
                    guess = op("number", guess)
                label = f"Change to {short(str(v).replace(bad, good), 75)}"
                explanation = "A matching value is a possible copy. No read was recorded."
                break
        if guess is not None:
            require(key not in data["variables"], "Reserved question name.")
            data["variables"][key] = binary(
                f"Should {e['path']} · {e['field']} follow the correction? It says “{short(v, 90)}”",
                label,
                "Keep this value",
            )
            e["expr"] = op("if", var(key), guess, v)
            generated[e["id"]] = explanation
            affected.add(e["id"])
    data["events"] = synthetic + events
    for key, value in request.get("resolve", {}).items():
        require(
            key in affected and key in by_id and key not in interventions,
            "This manual decision is outside the affected history.",
        )
        e = by_id[key]
        require(
            e.get("slot") and heads[e["slot"]]["id"] == key and not e.get("formula"),
            "Only a current input can be resolved.",
        )
        interventions[key] = typed(e["observed"], value)
        generated[key] = "You supplied the final value."
    rules = request.get("honor", [])
    require(type(rules) is list and len(rules) == len(set(rules)), "Choose each stated rule once.")
    for key in rules:
        e = by_id.get(key)
        require(
            e
            and "contract" in e
            and key in affected
            and key not in interventions
            and not same(e["observed"], e["contract"]["expected"])
            and kind != "reverse",
            "This rule is not part of the selected correction.",
        )
        interventions[key] = e["contract"]["expr"]
        generated[key] = "You selected the stated rule."
    protected = request.get("protect", [])
    require(
        type(protected) is list and len(protected) == len(set(protected)),
        "Choose each protected value once.",
    )
    for key in protected:
        e = by_id.get(key)
        require(
            e and e.get("slot") and heads[e["slot"]]["id"] == key and e["observed"] is not None,
            "A value you asked to keep is no longer current. Review the latest edits.",
        )
        require(not e.get("formula"), "Protect the inputs to a worksheet calculation, not its result.")
        require(key not in interventions, "A change and a keep instruction target the same field.")
        # Explicitly fix a later value. Its readers see the protected value.
        # No hidden fact is ruled out to make the request come true.
        interventions[key] = e["observed"]
        generated[key] = "You chose to keep this value."
    adjust = request.get("adjust", {})
    require(type(adjust) is dict and len(adjust) <= 8, "Review the extra input choices.")
    for key, value in adjust.items():
        e = by_id.get(key)
        require(
            e
            and e.get("slot")
            and heads[e["slot"]]["id"] == key
            and key not in interventions
            and "expr" not in e
            and e["observed"] is not None
            and kind != "reverse",
            "A flexible input is no longer available.",
        )
        require(type(value) is type(e["observed"]), "Use the exact type of the flexible input.")
        require(not same(value, e["observed"]), "No change to this flexible input.")
        interventions[key] = value
        generated[key] = "Additional adjustment you selected."
    # Order must survive a round-trip through sorted JSON in the journal.
    data["variables"] = dict(sorted(data["variables"].items()))
    return data, interventions, roots, generated


def summarize(data, result, roots, generated):
    events = {e["id"]: e for e in data["events"]}
    affected = result["affected"]
    root_ids = {r["id"] for r in roots}
    steps = []
    for e in data["events"]:
        name = e["id"]
        if name not in affected or not (e.get("slot") or e.get("historic")):
            continue
        inputs = sorted(edges(e.get("expr")) & set(affected))
        reason = "Selected change" if name in root_ids else generated.get(name, "Recorded calculation")
        if e.get("formula"):
            reason = "Workbook formula · =" + e["formula"]
        steps.append(
            {
                "id": name,
                "path": e["path"],
                "field": e["field"],
                "actor": e["actor"],
                "reason": reason,
                "reads": inputs,
                "status": affected[name],
                "current": result["heads"].get(e["slot"]) == name,
            }
        )
    kept = []
    earliest = min(r["seq"] for r in roots)
    for _address, name in result["heads"].items():
        if name in affected:
            continue
        e = events[name]
        if e["observed"] is None:
            continue
        if generated.get(name) == "You chose to keep this value.":
            why = generated[name]
        elif e.get("previous") in affected:
            why = "A later edit replaced it."
        elif edges(e.get("expr")) & set(affected):
            why = "The calculation still gives the same answer."
        elif name in generated:
            why = "Kept by your decision or the remaining evidence."
        elif e["seq"] > earliest:
            why = "No recorded dependency changes this field."
        else:
            continue
        kept.append(
            {
                "path": e["path"],
                "field": e["field"],
                "value": e["observed"],
                "why": why,
                "actor": e["actor"],
            }
        )
    return steps, kept


def make_plan(journal, request, answers=None, *, aliases=(), numeric_sources=None):
    require(not journal.pending, "Resolve the interrupted repair before previewing.")
    answers = answers or {}
    docs = journal.verify_current()
    if request.get("kind") == "revise":
        from .decisions import build

        return build(journal, request, answers, docs, make_plan)
    if request.get("kind") == "quote":
        from .quotation import build

        return build(journal, request, answers, docs, make_plan)
    if request.get("kind") == "align":
        from .alignment import build

        return build(journal, request, answers, docs, make_plan)
    proposal = None
    transfers = {}
    if request.get("kind") == "proposal":
        from .proposals import compile_offer

        require(not answers, "Assistant proposals do not accept automatic answers.")
        data, interventions, roots, proposal = compile_offer(journal, request)
        generated = {}
        if not roots:
            return {
                "schema": "unwind.plan/1",
                "folder": journal.scope,
                "head": journal.head,
                "files": journal.current,
                "request": request,
                "answers": {},
                "label": "Review assistant edits",
                "roots": [],
                "ready": False,
                "writes": {},
                "changes": [],
                "kept": [],
                "steps": [],
                "blocked": [],
                "errors": [],
                "alternatives": [],
                "external": [],
                "proposal": proposal,
                "question": None,
                "worlds": None,
                "forced": {},
                "skipped": journal.folder.skipped,
                "conflicts": [],
            }, {}
    else:
        data, interventions, roots, generated = compile_request(journal, request, transfers)
    result = solve(data, interventions, answers)
    events = {e["id"]: e for e in data["events"]}
    steps, kept = summarize(data, result, roots, generated)
    reasons = {s["id"]: s["reason"] for s in steps}
    changes, blocked, replacements, alternatives = [], [], {}, []
    patches = defaultdict(dict)
    for outcome in result["outcomes"]:
        e = events[outcome["id"]]
        base = {
            "id": e["id"],
            "path": e["path"],
            "field": e["field"],
            "before": outcome["before"],
            "reason": reasons[e["id"]],
            "actor": e["actor"],
            "formula": e.get("formula"),
        }
        choices = outcome["choices"]
        if len(choices) > 1:
            alternatives.append({**base, "options": choices})
            continue
        choice = choices[0]
        if choice["blocked"] or choice["value"] is None or e["path"] not in docs:
            blocked.append(
                {**base, "why": "No safe replay for this result. Supply a value or leave it alone."}
            )
            continue
        changes.append({**base, "after": choice["value"]})
        patches[e["path"]][e["field"]] = choice["value"]
    errors = []
    from .recourse import accepts, available, check_limits

    constraints = request.get("limits", [])
    check_limits(constraints, set(result["heads"].values()))
    outcomes = {c["id"]: c["choices"] for c in result["outcomes"]}
    guards = []
    for rule in constraints:
        key = rule["event"]
        event = events[key]
        choices = outcomes.get(key, [{"blocked": False, "value": event["observed"]}])
        ok = all(not c["blocked"] and accepts(rule, c["value"]) for c in choices)
        guards.append(
            {
                "id": key,
                "path": event["path"],
                "field": event["field"],
                "test": rule,
                "met": ok,
                "values": [c["value"] for c in choices],
            }
        )
        if not ok:
            errors.append(
                "The requested limit for "
                + event["path"]
                + " · "
                + event["field"]
                + " may be exceeded."
            )
    if proposal and proposal["pending"]:
        errors.append("Defer the held groups or obtain a new proposal. No changes are authorized.")
    if request.get("unresolved"):
        errors.append("Unresolved keep request. Check " + ", ".join(request["unresolved"]) + ".")
    for path, values in sorted(patches.items()):
        try:
            reference = None
            if numeric_sources and path in numeric_sources and docs[path].numbers & values.keys():
                from .documents import parse

                reference = parse(path, journal.blob(numeric_sources[path]))
            replacements[path] = docs[path].patch(values, reference=reference)
            journal.folder.read(path, writable=True)
        except (OSError, Stop, UnicodeError) as err:
            errors.append(f"{path} — {err}")
    # Recover the exact original byte stream after a clean reversal, including
    # Office serialization, without overwriting edits made since the repair.
    if request.get("kind") == "reverse":
        prior = next(r for r in journal.log if r["kind"] == "prepare" and r["id"] == request["id"])
        for path in set(replacements) & set(prior["stages"]):
            if (
                journal.current[path] == prior["after"][path]
                and digest(replacements[path]) != prior["before"][path]
            ):
                from .documents import parse

                raw = journal.blob(prior["before"][path])
                if parse(path, raw).fields == parse(path, replacements[path]).fields:
                    replacements[path] = raw
    caches = []
    for name, raw in sorted(replacements.items()):
        doc = docs[name]
        if not doc.formulas:
            continue
        from .documents import parse

        new = parse(name, raw)
        for k in sorted(doc.empty_results ^ new.empty_results):
            caches.append(
                {
                    "path": name,
                    "field": k,
                    "formula": doc.formulas[k]["text"],
                    "before": None if k in doc.empty_results else doc.fields[k],
                    "after": None if k in new.empty_results else new.fields[k],
                }
            )
    ready = bool(replacements) and not (blocked or errors or alternatives or result["question"])
    label = (
        "Review " + proposal["actor"]
        if proposal
        else "Reverse recovery"
        if request.get("kind") == "reverse"
        else "Correct " + roots[0]["field"]
        if request.get("kind") == "fix"
        else "Undo " + next(r["label"] for r in journal.snapshots if r["seq"] == roots[0]["seq"])
    )
    plan = {
        "schema": "unwind.plan/1",
        "folder": journal.scope,
        "head": journal.head,
        "files": journal.current,
        "request": request,
        "answers": answers,
        "label": label,
        "roots": roots,
        "guards": guards,
        "cacheUpdates": caches,
        "adjustments": [
            {
                "id": k,
                "path": events[k]["path"],
                "field": events[k]["field"],
                "before": events[k]["observed"],
                "after": interventions[k],
            }
            for k in sorted(request.get("adjust", {}))
        ],
        "protected": [
            {
                "id": k,
                "path": events[k]["path"],
                "field": events[k]["field"],
                "value": events[k]["observed"],
                "override": "expr" in events[k],
            }
            for k in request.get("protect", [])
        ],
        "ready": ready,
        "writes": {n: digest(b) for n, b in replacements.items()},
        "changes": changes,
        "kept": kept,
        "steps": steps,
        "blocked": blocked,
        "errors": errors,
        "alternatives": alternatives,
        "external": result["effects"],
        "question": result["question"],
        "worlds": result["worlds"],
        "forced": {k: data["variables"][k]["options"][j]["label"] for k, j in result["forced"].items()},
        "skipped": journal.folder.skipped,
        "merges": [
            v["summary"]
            for v in data.get("origins", {}).values()
            if isinstance(v, dict) and v.get("kind") == "replicas" and "summary" in v
        ],
        "conflicts": [
            {
                **v,
                "selected": v["id"] in request.get("honor", []),
                "path": events[v["id"]]["path"],
                "field": events[v["id"]]["field"],
            }
            for v in result["conflicts"]
            if v["id"] in result["affected"]
            or edges(events[v["id"]]["expr"]) & result["affected"].keys()
        ],
        "proof": {"model": data, "interventions": interventions, "projection": result},
    }
    if request.get("kind") == "reverse":
        original = next(r for r in journal.snapshots if r.get("id") == request["id"])
        plan["reversal"] = {
            "id": original["id"],
            "digest": seal(original),
            "direct": journal.head == seal(original),
        }
        if plan["reversal"]["direct"]:
            from .decisions import restored

            resume = restored(journal.log[original["seq"] - 2]["plan"])
            if resume:
                plan["reversal"]["order"] = resume
        if transfers:
            plan["reversal"].update(transfers)
            for item in steps + changes:
                if item["id"] in transfers.get("transferred", []):
                    item["reason"] = "Restored numbers inside the later wording"
    compared = {effect.get("report") for effect in result["effects"]}
    earlier = [
        {"label": e["label"], "report": e["report"], "recorded": events[e["report"]]["observed"]}
        for e in data.get("external", [])
        if "report" in e and e["report"] not in compared
    ]
    if earlier:
        plan["earlierReports"] = earlier
    local_messages = sorted(name for name in replacements if docs[name].local_message)
    if local_messages:
        plan["localMessages"] = local_messages
    if proposal:
        plan["proposal"] = proposal
        for item in plan["changes"] + plan["steps"]:
            item["reason"] = "Reviewed assistant calculation"
    if request.get("protect"):
        for k in request["protect"]:
            for item in plan["kept"]:
                if item["path"] == events[k]["path"] and item["field"] == events[k]["field"]:
                    item["why"] = "You chose to keep this value."
    if result["question"] and request.get("kind") != "reverse" and not request.get("adjust"):
        choices = available(data, interventions)
        if choices["inputs"]:
            plan["flexible"] = choices
    if ready:
        plan["lineage"], plan["introduced"] = compile_lineage(journal, plan, aliases)
    return plan, replacements


def preview(journal, request, answers=None, detail=False):
    plan, _ = make_plan(journal, request, answers)
    return present(plan, detail)


def present(plan, detail=False):
    out = {
        k: v for k, v in plan.items() if detail or k not in ("proof", "files", "lineage", "introduced")
    }
    out["approval"] = seal(plan) if plan["ready"] else None
    out["fileCount"] = len(plan["files"])
    return out


def apply_plan(journal, request, answers, approval, fault=lambda *args: None):
    plan, replacements = make_plan(journal, request, answers)
    return journal.transact(plan, replacements, approval, fault)


def receipt(journal, repair, include_bytes=False):
    journal.verify()
    prep = next((r for r in journal.log if r.get("id") == repair and r["kind"] == "prepare"), None)
    done = next((r for r in journal.log if r.get("id") == repair and r["kind"] == "commit"), None)
    require(
        prep
        and done
        and prep["after"] == done["files"]
        and prep["approval"] == done["approval"]
        and seal(prep) == done["parent"]
        and seal(prep["plan"]) == prep["approval"],
        "No verified receipt for this recovery.",
    )
    result = {"schema": "unwind.receipt/1", "prepare": prep, "commit": done, "digest": seal(done)}
    if include_bytes:
        if prep["plan"].get("decision"):
            original = prep["plan"]["decision"]["source"]
            result["priorDecision"] = receipt(journal, original, True)
        if prep["plan"].get("reversal"):
            previous = prep["plan"]["reversal"]["id"]
            if "saves" in prep["plan"]["reversal"]:
                result["sourceRecovery"] = receipt(journal, previous, True)
            else:
                # Ordinary reversals need only the preceding transaction.
                result["sourceRecovery"] = {
                    phase: next(
                        r for r in journal.log if r.get("id") == previous and r["kind"] == phase
                    )
                    for phase in ("prepare", "commit")
                }
        hashes = {prep[key][n] for key in ["before", "after"] for n in prep["stages"]}
        for scope in ("decision", "reversal"):
            for row in prep["plan"].get(scope, {}).get("saves", []):
                hashes.update((row["hash"],row["origin"]))
        for item in prep["plan"].get("decision", {}).get("links", []):
            hashes.add(prep["before"][item["path"]])
        for row in prep["plan"].get("quote", {}).get("sources", []):
            hashes.update(row["files"].values())
        for witness in prep["plan"].get("proposal", {}).get("sources", []):
            hashes.add(witness["originalHash"])
            if witness["currentHash"]:
                hashes.add(witness["currentHash"])
        for claim in prep["plan"]["kept"]:
            hashes.add(prep["before"][claim["path"]])
        if prep["plan"].get("alignment"):
            hashes.add(prep["before"][prep["plan"]["alignment"]["index"]])
        result["objects"] = {h: base64.b64encode(journal.blob(h)).decode() for h in sorted(hashes)}
    return result


def consider(journal, base, spec, answers=None):
    """Compute an inspectable option. Only a new, ordinary preview can authorize it."""
    from .recourse import project

    require(
        not journal.pending
        and base.get("kind", "undo") in ("undo", "fix")
        and not any(base.get(k) for k in ("adjust", "unresolved", "limits")),
        "Choose an original correction before exploring alternatives.",
    )
    journal.verify_current()
    data, interventions, _, _ = compile_request(journal, base)
    result = project(data, interventions, spec, answers)
    result["head"] = journal.head
    result["spec"] = spec
    result["noQuestion"] = None
    result["alreadyCorrect"] = False
    if result["frontier"] and not result["frontier"][0]["questions"]:
        stop = result["frontier"][0]["tree"]
        action = result["actions"][stop["action"]]
        change = {**base, "adjust": action["adjust"], "limits": spec.get("limits", [])}
        plan = preview(journal, change, answers)
        if not stop["changes"]:
            require(
                plan["worlds"] == result["population"]
                and not any(
                    plan[k]
                    for k in (
                        "approval",
                        "ready",
                        "writes",
                        "blocked",
                        "alternatives",
                        "errors",
                        "question",
                    )
                ),
                "The proposed no-op has unresolved effects.",
            )
            result["alreadyCorrect"] = True
            return result
        require(
            plan["worlds"] == result["population"]
            and plan["ready"]
            and {c["id"]: c["after"] for c in plan["changes"]} == stop["changes"],
            "The proposed result would not be writable in this folder.",
        )
        result["noQuestion"] = change
    return result
