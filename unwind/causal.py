"""Finite structural models evaluated in two worlds over shared latent choices.

An ordered, reduced decision diagram represents each field separately.  We
never form a cartesian product of the output vectors.  See docs/model.md.
"""

from __future__ import annotations

import datetime as dt
import itertools
import math
import re
from functools import cache

from . import Stop, require

BAD = object()
IDENT = re.compile(r"[A-Za-z0-9_.:-]{1,100}$")
CAP = 131072


def scalar(x):
    return (
        x is None
        or type(x) is bool
        or type(x) is int
        and abs(x) < 2**53
        or type(x) is str
        and len(x) <= CAP
    )


def same(a, b):
    return type(a) is type(b) and a == b


def ref(name):
    return {"ref": name}


def var(name):
    return {"var": name}


def op(name, *args):
    return {"op": name, "args": list(args)}


def edges(expr):
    if not isinstance(expr, dict):
        return set()
    if "ref" in expr:
        return {expr["ref"]}
    return set().union(*(edges(x) for x in expr.get("args", ())))


def shift(value, days):
    for fmt in ("%Y-%m-%d", "%Y%m%d", "%Y%m%dT%H%M%S", "%Y%m%dT%H%M%SZ"):
        try:
            date = dt.datetime.strptime(value, fmt)
            if date.strftime(fmt) == value:
                return (date + dt.timedelta(days=days)).strftime(fmt)
        except ValueError:
            pass
    raise ValueError()


def splice(before, after, alternate):
    """Transfer a whole, uniquely surviving phrase. A detached value is insufficient."""
    if same(before, alternate):
        return after
    if same(before, after):
        return alternate
    if not all(type(x) is str for x in (before, after, alternate)):
        return BAD
    # An isolated 81 might now refer to candles. Require intact context
    # from both the changed and unchanged parts of the original phrase.
    if len(re.findall(r"\w+", before)) < 2 or not (
        set(re.findall(r"\w+", before)) & set(re.findall(r"\w+", alternate))
    ):
        return BAD
    start = after.find(before)
    if start < 0 or start != after.rfind(before):
        return BAD
    end = start + len(before)
    if (start and after[start - 1].isalnum() and before[0].isalnum()) or (
        end < len(after) and after[end].isalnum() and before[-1].isalnum()
    ):
        return BAD
    return after[:start] + alternate + after[end:]


ARITY = {
    "if": 3,
    "eq": 2,
    "plus": 2,
    "sheetAdd": 2,
    "sheetMultiply": 2,
    "sheetRound": 2,
    "sheetDivide": 2,
    "times": 2,
    "ceildiv": 2,
    "atleast": 2,
    "shift": 2,
    "date": 3,
    "splice": 3,
    "replace": 3,
    "contains": 2,
    "text": 1,
    "number": 1,
    "opaque": 3,
    "concat": None,
}


def calculate(name, a):
    """Total, bounded, pure scalar algebra. BAD is contagious except under if."""
    if name == "if":
        return a[1] if a[0] is True else a[2] if a[0] is False else BAD
    if BAD in a:
        return BAD
    numeric = all(type(v) is int for v in a)
    strings = all(type(v) is str for v in a)
    try:
        if name == "eq":
            return same(*a)
        if name == "atleast" and numeric:
            return a[0] >= a[1]
        if name in ("sheetAdd", "sheetMultiply", "sheetRound", "sheetDivide"):
            from .sheets import arithmetic

            return arithmetic(name, a)
        if name == "plus" and numeric:
            return a[0] + a[1]
        if name == "times" and numeric:
            return a[0] * a[1]
        if name == "ceildiv" and numeric and a[1] > 0:
            return -(-a[0] // a[1])
        if name == "concat" and strings:
            return "".join(a)
        if name == "text" and type(a[0]) in (str, int):
            return str(a[0])
        if name == "number" and strings and re.fullmatch("-?[0-9]{1,16}", a[0]):
            return int(a[0])
        if name == "contains" and strings:
            return a[1] in a[0]
        if name == "shift" and type(a[0]) is str and type(a[1]) is int:
            return shift(*a)
        if name == "date" and type(a[0]) is str and type(a[1]) is int and type(a[2]) is bool:
            if not re.fullmatch(r"(?:\d{8}|\d{4}-\d{2}-\d{2})", a[0]):
                return BAD
            original = dt.datetime.strptime(a[0].replace("-", ""), "%Y%m%d").date()
            new = (original + dt.timedelta(days=a[1])).isoformat()
            return new if a[2] else new.replace("-", "")
        if name == "replace" and strings and a[1] and a[0].count(a[1]) == 1:
            return a[0].replace(a[1], a[2])
        if name == "splice":
            return splice(*a)
        if name == "opaque":
            # Only keep a nondeterministic result when its recorded input agrees.
            return a[2] if same(a[0], a[1]) else BAD
    except (ArithmeticError, ValueError, TypeError):
        pass
    return BAD


class Diagram:
    """Hash-consed ordered multi-valued decision diagrams with scalar leaves."""

    def __init__(self, variables):
        self.keys = list(variables)
        self.options = [v["options"] for v in variables.values()]
        self.sizes = [len(x) for x in self.options]
        self.n = len(self.keys)
        self.level, self.children, self.value = [], [], []
        self.unique, self.memo = {}, {}
        self.calls = 0
        self.false = self.leaf(False)
        self.true = self.leaf(True)
        self.bad = self.leaf(BAD)

    def register(self, key, level, children, value):
        if key not in self.unique:
            index = len(self.level)
            require(
                index < 90000, "Too many different outcomes to compare safely. Narrow the selection."
            )
            self.unique[key] = index
            self.level.append(level)
            self.children.append(children)
            self.value.append(value)
        return self.unique[key]

    def leaf(self, x):
        if not scalar(x):
            x = BAD
        return self.register((type(x), x), self.n, (), x)

    def branch(self, i, children):
        if all(c == children[0] for c in children):
            return children[0]
        return self.register((i, children), i, children, None)

    def variable(self, key):
        require(key in self.keys, f"Unknown question {key}.")
        i = self.keys.index(key)
        return self.branch(i, tuple(self.leaf(o["value"]) for o in self.options[i]))

    def cases(self, node, i):
        if self.level[node] == i:
            return self.children[node]
        return (node,) * self.sizes[i]

    def apply(self, name, *nodes):
        if name == "if":
            if nodes[0] == self.true:
                return nodes[1]
            if nodes[0] == self.false:
                return nodes[2]
        if name == "_and":
            if self.false in nodes:
                return self.false
            if self.true in nodes:
                return nodes[1] if nodes[0] == self.true else nodes[0]
        key = (name, nodes)
        if key in self.memo:
            return self.memo[key]
        self.calls += 1
        require(self.calls <= 280000, "This history is too complex. Select fewer changes.")
        level = min(self.level[n] for n in nodes)
        if level == self.n:
            args = [self.value[n] for n in nodes]
            if name == "_match":
                value = same(*args)
            elif name == "_and":
                value = all(args)
            else:
                value = calculate(name, args)
            result = self.leaf(value)
        else:
            cases = zip(*(self.cases(n, level) for n in nodes), strict=True)
            result = self.branch(level, tuple(self.apply(name, *case) for case in cases))
        self.memo[key] = result
        return result

    def conjunction(self, predicates):
        result = self.true
        for v in predicates:
            result = self.apply("_and", result, v)
        return result

    def support(self, nodes):
        seen, pending, levels = set(), list(nodes), set()
        while pending:
            n = pending.pop()
            if n in seen or self.level[n] == self.n:
                continue
            seen.add(n)
            levels.add(self.level[n])
            pending.extend(self.children[n])
        return levels

    def possible(self, root, valid):
        """One partial assignment witnessing each distinct result."""
        seen, out = set(), {}

        def visit(node, ok, path):
            if ok == self.false or (node, ok) in seen:
                return
            seen.add((node, ok))
            if self.level[node] == self.n and ok == self.true:
                out.setdefault(node, path)
                return
            i = min(self.level[node], self.level[ok])
            for j, (r, v) in enumerate(zip(self.cases(node, i), self.cases(ok, i), strict=True)):
                visit(r, v, {**path, self.keys[i]: j})

        visit(root, valid, {})
        return out

    def count(self, root):
        suffix = [math.prod(self.sizes[i:]) for i in range(self.n + 1)]

        @cache
        def visit(node, start):
            if node == self.false:
                return 0
            if node == self.true:
                return suffix[start]
            i = self.level[node]
            return suffix[start] // suffix[i] * sum(visit(c, i + 1) for c in self.children[node])

        return visit(root, 0)

    def restrict(self, node, i, j):
        if self.level[node] > i:
            return node
        if self.level[node] == i:
            return self.children[node][j]
        key = ("restrict", node, i, j)
        if key not in self.memo:
            self.memo[key] = self.branch(
                self.level[node], tuple(self.restrict(c, i, j) for c in self.children[node])
            )
        return self.memo[key]


def validate(data):
    require(data.get("schema") == "unwind.trace/1", "Unrecognized trace format.")
    variables = data.get("variables", {})
    require(type(variables) is dict and len(variables) <= 192, "Select at most 192 choices.")
    for k, v in variables.items():
        require(
            IDENT.fullmatch(k) and type(v.get("question")) is str and v["question"].strip(),
            "Each choice needs a name and a question.",
        )
        options = v.get("options")
        require(type(options) is list and 2 <= len(options) <= 12, f"{k} needs two to twelve options.")
        for opt in options:
            require(
                isinstance(opt.get("label"), str)
                and opt["label"].strip()
                and "value" in opt
                and scalar(opt["value"]),
                "Invalid answer.",
            )
        require(
            len({(type(o["value"]), o["value"]) for o in options}) == len(options),
            "Answers must differ.",
        )
    events = data.get("events")
    require(type(events) is list and 0 < len(events) <= 30000, "Invalid history length.")
    visited = set()
    for e in events:
        key = e.get("id", "")
        require(IDENT.fullmatch(key) and key not in visited, "Duplicate or invalid event identifier.")
        require("observed" in e and scalar(e["observed"]), f"Missing observation for {key}.")
        require(
            e.get("slot") is None or (type(e["slot"]) is str and 0 < len(e["slot"]) <= 1000),
            "Invalid field identifier.",
        )
        visited.add(key)
    for e in data.get("external", []):
        require(
            type(e.get("label")) is str and type(e.get("reads")) is list and set(e["reads"]) <= visited,
            "External record has missing evidence.",
        )
        require(
            "comparison" not in e and ("report" not in e or e["report"] in e["reads"]),
            "A reported result needs a recorded read.",
        )


def components(d, predicates, fields=()):
    """Connect latent choices only through nonconstant factors or output fields.

    A predicate that holds everywhere and a write superseded by a later edit
    join no components. One-variable tests cannot cross the resulting cut.
    """
    parent = list(range(d.n))

    def find(i):
        while i != parent[i]:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    items = []
    for role, nodes in (("checks", predicates), ("outputs", fields)):
        for node in dict.fromkeys(nodes):
            scope = sorted(d.support([node]))
            if not scope:
                continue
            for i in scope[1:]:
                a, b = find(scope[0]), find(i)
                if a != b:
                    parent[max(a, b)] = min(a, b)
            items.append((role, node, scope))
    groups = {}
    for role, node, scope in items:
        group = groups.setdefault(find(scope[0]), {"scope": set(), "checks": [], "outputs": []})
        group[role].append(node)
        group["scope"].update(scope)
    return [groups[k] for k in sorted(groups)]


class Evidence:
    """Condition locally. Multiplication is over counts, never global state tuples."""

    def __init__(self, d, checks):
        self.d = d
        self.conditions = [d.true] * d.n
        self.memo = {}
        self.count = universe = math.prod(d.sizes)
        if d.false in checks.values():
            failed = next(k for k, n in checks.items() if n == d.false)
            raise Stop("Conflicting evidence. Check " + failed + ".")
        for group in components(d, checks.values()):
            valid = d.conjunction(group["checks"])
            if valid == d.false:
                core = [key for key, n in checks.items() if n in group["checks"]]
                if len(core) <= 120:
                    for k in list(core):
                        if d.conjunction(checks[x] for x in core if x != k) == d.false:
                            core.remove(k)
                raise Stop("Conflicting evidence. Check " + ", ".join(core[:12]) + ".")
            local_size = math.prod(d.sizes[i] for i in group["scope"])
            self.count = self.count // local_size * (d.count(valid) // (universe // local_size))
            for i in group["scope"]:
                self.conditions[i] = valid

    def feasible(self, i, j):
        return self.d.restrict(self.conditions[i], i, j) != self.d.false

    def possible(self, node):
        if node not in self.memo:
            conditions = sorted({self.conditions[i] for i in self.d.support([node])})
            self.memo[node] = self.d.possible(node, self.d.conjunction(conditions))
        return self.memo[node]


def choose_question(d, checks, outputs, known):
    """Factor the remaining problem after answers and logical implications.

    When every component is solved exactly, worst-case depths add and output
    class counts multiply. A helper choice used only in a constraint can still
    distinguish two results. No test about a wholly irrelevant component helps.
    """

    def condition(node):
        for i in sorted(d.support([node]) & known.keys()):
            node = d.restrict(node, i, known[i])
        return node

    predicates = [condition(n) for n in dict.fromkeys(checks)]
    goals = [condition(n) for n in dict.fromkeys(outputs)]
    parts = components(d, predicates, goals)
    options = []
    for part in parts:
        if not part["outputs"]:
            continue
        result = local_question(d, d.conjunction(part["checks"]), part["outputs"])
        require(result and result["index"] >= 0, "No separating question found.")
        options.append(result)
    require(options, "No remaining decision was found.")
    optimal = all(o["worst"] is not None for o in options)
    # Any component can start an optimal strategy. Show high-impact choices first.
    first = min(
        options, key=lambda o: (-sum(o["index"] in d.support([n]) for n in outputs), o["index"])
    )
    classes = math.prod(o["classes"] for o in options) if optimal else None
    if classes and classes > 2**53 - 1:
        classes = str(classes)
    return {
        "index": first["index"],
        "method": "minimax" if optimal else "coverage",
        "classes": classes,
        "components": len(options),
        "depths": [o["worst"] for o in options],
        "worst": sum(o["worst"] for o in options) if optimal else None,
    }


def local_question(d, valid, outputs):
    """Exact minimax over present-output equivalence classes within a budget.

    Include variables used only by observations. They can be cheaper proxies
    for many unknowns. A branch has zero further cost iff every output is fixed.
    """
    indices = sorted(d.support([valid, *outputs]))
    if not indices:
        return None
    size = math.prod(d.sizes[i] for i in indices)
    exact = size <= 512 and len(outputs) * size <= 180000
    if exact:
        rows = []

        def follow(n, assignment):
            while d.level[n] < d.n:
                n = d.children[n][assignment[d.level[n]]]
            return n

        for row in itertools.product(*(range(d.sizes[i]) for i in indices)):
            a = dict(zip(indices, row, strict=True))
            if follow(valid, a) == d.true:
                rows.append((row, tuple(follow(n, a) for n in outputs)))
        # Rows for the same final state have the same colour. Use bit sets.
        masks, colors = [], {}
        for j, i in enumerate(indices):
            masks.append(
                [sum(1 << k for k, (a, _) in enumerate(rows) if a[j] == b) for b in range(d.sizes[i])]
            )
        for k, (_, output) in enumerate(rows):
            colors[output] = colors.get(output, 0) | (1 << k)
        monochrome = [colors[x] for _, x in rows]

        @cache
        def cost(group):
            first = (group & -group).bit_length() - 1
            if group & ~monochrome[first] == 0:
                return 0, 0, -1
            best = (math.inf, math.inf, -1)
            for j, parts in enumerate(masks):
                groups = [group & m for m in parts if group & m]
                if len(groups) < 2:
                    continue
                scores = [cost(g) for g in groups]
                # Break ties by total path length under a uniform row prior.
                score = (
                    1 + max(c[0] for c in scores),
                    group.bit_count() + sum(c[1] for c in scores),
                    indices[j],
                )
                best = min(best, score)
            return best

        depth, _, picked = cost((1 << len(rows)) - 1)
        return {"index": picked, "worst": depth, "classes": len(colors), "method": "minimax"}
    # Conservative fallback changes question order only, never assignments.
    # Prefer a question occurring in many unresolved fields.
    supports = [d.support([node]) for node in outputs]
    candidates = sorted(indices, key=lambda i: (-sum(i in s for s in supports), i))
    for i in candidates:
        if sum(d.restrict(valid, i, j) != d.false for j in range(d.sizes[i])) > 1:
            return {"index": i, "worst": None, "classes": None, "method": "coverage"}
    raise Stop("No answer can separate these outcomes.")


def evaluate_trace(data, interventions, answers=None):
    """Compile factual evidence and a proposed intervention on a shared diagram."""
    validate(data)
    answers = answers or {}
    variables = data.get("variables", {})
    d = Diagram(variables)
    real, alt, heads, checks, changed = {}, {}, {}, {}, set()
    conflicts = []

    def evaluate(expr, env, depth=0):
        require(depth < 36, "Recipe too deeply nested.")
        if scalar(expr):
            return d.leaf(expr)
        require(type(expr) is dict, "Invalid recipe.")
        if set(expr) == {"ref"}:
            require(expr["ref"] in env, f"Unknown or forward read of {expr['ref']}.")
            return env[expr["ref"]]
        if set(expr) == {"var"}:
            return d.variable(expr["var"])
        name, args = expr.get("op"), expr.get("args")
        require(
            set(expr) == {"op", "args"}
            and name in ARITY
            and type(args) is list
            and 1 <= len(args) <= 32
            and ARITY[name] in (len(args), None),
            "Unsupported recipe.",
        )
        if name == "opaque":
            require(
                scalar(args[1]) and scalar(args[2]),
                "An opaque action needs a fixed recorded input and a fixed recorded result.",
            )
        return d.apply(name, *(evaluate(x, env, depth + 1) for x in args))

    for e in data["events"]:
        name, value = e["id"], e["observed"]
        recipe = e.get("expr", value)
        if "contract" in e:
            rule = e["contract"]
            expectation = evaluate(rule["expr"], real)
            require(
                expectation != d.bad and d.level[expectation] == d.n,
                "A checked calculation must give one answer for the original inputs.",
            )
            require(same(rule["expected"], d.value[expectation]), f"Invalid checked result for {name}.")
            if not same(value, rule["expected"]):
                conflicts.append(
                    {"id": name, "actual": value, "expected": rule["expected"], "basis": rule["basis"]}
                )
        obs = d.leaf(value)
        check = d.apply("_match", obs, evaluate(recipe, real))
        if check != d.true:
            checks[name] = check
        # After conditioning, every factual read is exactly the observed value.
        counter = evaluate(interventions.get(name, recipe), alt)
        real[name], alt[name] = obs, counter
        if counter != obs:
            changed.add(name)
        if e.get("slot") is not None:
            heads[e["slot"]] = name
    require(interventions and interventions.keys() <= real.keys(), "Unknown intervention.")
    answered = {}
    for key, j in answers.items():
        require(key in d.keys, "This question is out of date.")
        i = d.keys.index(key)
        require(type(j) is int and 0 <= j < d.sizes[i], "Invalid answer.")
        checks["answer/" + key] = d.branch(i, tuple(d.leaf(n == j) for n in range(d.sizes[i])))
        answered[i] = j
    evidence = Evidence(d, checks)
    return d, real, alt, heads, checks, changed, conflicts, answered, evidence


def solve(data, interventions, answers=None):
    """Abduce consistent worlds, intervene on version IDs, project to today."""
    variables = data.get("variables", {})
    d, real, alt, heads, checks, changed, conflicts, answered, evidence = evaluate_trace(
        data, interventions, answers
    )
    count = evidence.count
    forced = {}
    known = answered.copy()
    for i, k in enumerate(d.keys):
        if i not in answered:
            options = [j for j in range(d.sizes[i]) if evidence.feasible(i, j)]
            if len(options) == 1:
                forced[k] = known[i] = options[0]
    outcomes, unresolved, affected = [], [], {}
    for slot, key in heads.items():
        if key not in changed:
            continue
        examples = evidence.possible(alt[key])
        if len(examples) == 1 and real[key] in examples:
            continue
        choices = [
            {"value": d.value[n] if n != d.bad else None, "blocked": n == d.bad, "witness": path}
            for n, path in examples.items()
        ]
        outcomes.append({"slot": slot, "id": key, "before": d.value[real[key]], "choices": choices})
        if len(choices) > 1:
            unresolved.append(alt[key])
    for key in sorted(changed):
        variants = evidence.possible(alt[key])
        if len(variants) > 1 or real[key] not in variants:
            affected[key] = "possible" if real[key] in variants else "definite"
    effects = []
    for effect in data.get("external", []):
        hits = [k for k in effect["reads"] if k in affected]
        if hits or not effect["reads"]:
            entry = {**effect, "affectedReads": hits}
            if "report" in effect:
                key = effect["report"]
                values = evidence.possible(alt[key])
                certain = len(values) == 1 and d.bad not in values
                entry["comparison"] = {
                    "recorded": d.value[real[key]],
                    "certain": certain,
                    "recalculated": d.value[next(iter(values))] if certain else None,
                }
            effects.append(entry)
    question = None
    if unresolved:
        score = choose_question(d, checks.values(), unresolved, known)
        i = score.pop("index")
        key = d.keys[i]
        opts = []
        for j, o in enumerate(d.options[i]):
            if evidence.feasible(i, j):
                opts.append({"index": j, "label": o["label"]})
        question = {"key": key, "question": variables[key]["question"], "options": opts, **score}
        if "examples" in variables[key]:
            question["examples"] = variables[key]["examples"]
    return {
        "worlds": str(count),
        "outcomes": outcomes,
        "question": question,
        "forced": forced,
        "affected": affected,
        "effects": effects,
        "heads": heads,
        "conflicts": conflicts,
        "nodes": len(d.level),
    }
