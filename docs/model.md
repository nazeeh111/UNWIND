# Which parts of today would change?

A mistaken value can have many plausible consequences. A clean prior version may never have existed. The aim is to determine as much of the present as the evidence permits.

The guarantees here hold inside a finite model. A complete history, an honest answer and an accurate account of each calculation are assumptions. They do not follow from a timestamp or a checksum.

## Recorded worlds

An event writes a scalar to a version of a field. A read names an earlier version. An order that used 81 guests still used 81 after someone independently entered 46. The current value alone loses this distinction.

Let `x` be a tuple of finite choices, such as a missing price, an unknown packing policy or the owner’s decision about a candidate copy. Each version has a recorded expression. A literal event is a constant expression. An event without a visible destination can supply evidence.

1. **Check the history.** Retain every assignment for which all expressions agree in type and value with the observations. Intersect with the owner’s supplied answers. Call this set `H`. An empty set signals a contradiction.
2. **Change an input.** For each retained assignment evaluate the events again in order, substituting only the interventions. Use the same unknown choices in both runs.
3. **Project to today.** Read the last version of each field. An overwritten intermediate can disappear from view while still affecting other descendants.
4. **Decide.** Multiple values of any current field mean that the full repair is undetermined. A failed calculation is a separate outcome. Approval requires a usable result for every affected field and successful document preflight.

After conditioning, each factual read can use its recorded scalar directly. In the alternative run, reads instead follow corrected dependencies. A stated goal must never remove histories from `H`.

Types matter. Integer 1 and Boolean true are distinct. An opaque output is reusable only if its declared input equals its **frozen** original input. A phrase edit transfers only if the original phrase and enough context survive uniquely.

### How the solver scales

A reduced ordered multi-valued decision diagram represents each scalar. Internal nodes select a choice. Terminals hold values or the blocked marker. Identical subgraphs share storage. A choice whose branches all agree disappears.

Connect variables occurring in the same nonconstant observation or unresolved output. For each scalar, only evidence connected to its remaining variables can affect its values. An indirectly connected choice can still identify the result. Feasible assignment counts multiply across independent factors.

Diagram size can grow exponentially. The engine caps nodes and operations and can stop with a request to narrow the problem. It distinguishes an exact projection from an optimal question order.

## When to stop asking

Let `B` be the set of assignments still possible and `P(x)` the resulting present. For each question `q` partition `B` by its feasible answers. Write `B(q,a)` for the part with answer `a`. Ignore empty branches and questions that cannot split the set. The fewest worst-case, truthful, single-variable, unit-cost questions satisfy

```text
D(B) = 0                                      when all P(x) agree in B
D(B) = 1 + min over q of max over a D(B(q,a)) otherwise
```

Every strategy has a first question. Its hardest surviving branch gives a lower bound on what follows. An optimal strategy on each branch achieves the bound for the best first question. A common blocked result can still need manual resolution.

For independent components with separate outputs and disjoint questions, the depths add. Solving each component gives the upper bound. For the lower bound, maintain the sum of remaining depths. Each question touches one component. Some answer leaves that component’s depth at least its old depth minus one. An adversary can keep choosing such answers because the feasible sets are independent. The sum must reach zero to settle all outputs. This applies the decision-tree direct-sum principle.

Exact local search allows at most 512 candidate tuples and 180,000 tuple–output comparisons per component. Above those limits, coverage guides the next question and the engine omits its depth claim. The mathematical objective says nothing about which question is easiest for a person.

## What if no one remembers?

Allow a finite menu of additional changes to independent inputs with explicit costs. Include no extra change at zero cost. For each action `u` and exact resulting edit set `w` form a region of histories where the action produces exactly those edits, every calculation is usable and every stated limit holds. An empty write set means the present is already correct.

A leaf needs **one region covering the entire remaining set**. Regions may overlap. Pairwise agreement is insufficient. If three histories admit regions covering pairs 12, 23 and 13, every pair has a common action but there is no single solution for all three.

Let `L(B)` be the least cost of a covering region, or infinity if none exists. With up to `k` more answers,

```text
C(B,0) = L(B)
C(B,k) = min( L(B), min over q of max over feasible a C(B(q,a),k−1) )
```

The stopping option allows an adjustment now. The other option allows a different adjustment after each answer. The first-question argument proves the recurrence. Retain the first feasible point and each strict cost improvement as the budget grows. Unavailable questions leave the menu while their possible histories remain.

Take the union of variables relevant to any action and their observation-connected proxies. Eliminated independent components cannot affect edits or limits. They multiply the number of histories per decision row. The bounded search allows up to 48 combinations, 8,192 candidate tuples, 512 feasible decision rows and 12 answers, with additional work and diagram limits. Exceeding a cap stops the analysis. A policy is a planning result. Any actual edit needs its own preview and approval.

**Art club.** An order of 72 kits for 71 students fits packs of six or eight. For 17 students, the rules give 18 kits at $92 or 24 at $116. One extra teacher kit leaves both totals possible. Two give 19 recipients. Both pack sizes now imply 24 kits. Within the allowed increases of zero through three, two is the smallest adjustment requiring no answer. A $100 limit blocks a guaranteed solution because the eight-pack case still costs $116.

## Repairing a damaged column

A list has stable unique identifiers and one damaged column. An index supplies the same number of unique candidate values. The owner pairs trustworthy columns. Blanks rule out nothing. The damaged association itself supplies no evidence of ownership.

Construct a bipartite graph between records and values. An edge survives when all jointly populated clues match and the owner’s explicit answers allow it. A reconstruction is a perfect matching. If an augmenting search fails, the visited left vertices have fewer neighbors than records. This is a checkable obstruction.

Given one matching, contract its matched edges. Draw a directed edge to the partner of each alternative value. An alternative lies in a complete matching exactly when the edge lies on a directed cycle. Flipping that cycle constructs a witness. Conversely, the difference of two perfect matchings consists of alternating cycles. Strongly connected components therefore identify the supported edges. Just one supported edge means the target is forced.

### A known correction can still be unsafe

Assume nonblank current values are unique. Let `F` contain the changed rows whose targets are forced. A row can receive its target only if that target is free or its current holder is also moving. Starting with `F`, remove every row whose target is held outside the remaining set. Repeat until nothing changes.

The fixed point is collision-free. Its targets are distinct because they occur in a complete matching. Every occupied target has its previous holder inside the moving set. Conversely, any safe subset of `F` lies in the initial set. Each removal is necessary for every safe subset still contained in the previous set, since an outside holder cannot move. By induction every safe subset lies in the fixed point. This is the **unique greatest safe subset** under these conditions.

The guarantee concerns one completed column in a single file exchange. It excludes partial cell-by-cell writes, duplicate populations, wrong answers and proposed copies in other files.

### Two objectives for questions

- To **finish**, minimize worst-case question count in each independent ambiguity component. A complete component of size `n` requires exactly `n−1` answers. Small irregular components use bounded enumeration. Beyond the policy budget the app drops the depth claim.
- To **help with one answer**, maximize the minimum increase in settled rows across every feasible response to each available question. A settled row is identified and already correct, or safely writable. Recompute writability globally after each hypothetical answer. Displaced values can be held across component boundaries.

On the seven-row trip, asking about Cara guarantees two settled rows. Asking about Dev guarantees five. The number of physical writes may be smaller. The second policy does not claim to minimize later questions.

## Conflicting devices

Assume one shared order of atomic actions and explicit version reads. The last writer supplies each visible field. Predecessors, previous versions and reads constrain the order. Only maximal writers can win. For each candidate winner add an edge from every competing maximal writer to it. A set of choices is realizable exactly when this augmented graph is acyclic and the selected values match observations. A topological order is a witness. The reverse follows because a real order cannot contain a cycle.

Fields with the same maximal writers share a decision. The compiler rules out cyclic decision prefixes. It counts winner assignments. Many complete action orders can have the same winners. Different service merge semantics need different models.

## Scope of the objective

Ordinary repair follows supplied rules. Column repair computes a greatest safe subset. Flexibility search minimizes stated adjustment cost under a question budget. None of these defines a universal measure of human value. People still choose the scope, interpretation, acceptable compromises and authorization. [Prior work and evidence](research.md) distinguish established algorithms from the combinations tested here.
