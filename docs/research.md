# Evidence, research questions and prior work

**Question.** How much of today’s work can be recovered when the desired state never existed as a snapshot, several pasts remain plausible, and some assistants are still acting on an old one?

The motivating unit is an editable field read at a particular version. A file can contain a dependent result, independent work and a new use of the same wrong number. Both deleting the file’s subsequent history and replacing each occurrence of that number can lose valuable work.

## First use without a supplied history

The [quote study](quotes.md) connects two problems. Identical observed prices can imply different future amounts. Conversely, two input changes can produce an identical total while requiring different physical commitments. The studies of [identical evidence](../evidence/quote-twins.json) and [inverse input intervals](../evidence/inverse-oracle.json) check these cases separately. The [first two](../evidence/quotes.json) and [next two](../evidence/quote-transfer.json) independently authored examples were each used for subsequent debugging. They are retained as acceptance cases.

## Three decisions that change the result

**One answer left.** An owner can sometimes settle only one identity in a damaged list. The person whose identity divides the remaining histories most evenly may unlock fewer safe repairs than another person. The [trip-pass counterexample](../evidence/one-answer.json) has four feasible arrangements. Asking about Cara guarantees two correct rows. Asking about Dev guarantees five. Both questions split the arrangements evenly. The difference comes from which displaced values can safely move together.

**No answer available.** A remembered order of 72 kits could have used packs of six or eight. Seventeen students would need 18 or 24 kits. Authorize testing a small change to the number of teacher kits. An allocation of two makes both remaining policies yield the same 24 kits and $116 total. The planner reports the alternative of answering a question and possibly spending only $92. The limit of $100 rules out a guaranteed solution. It does not make the six-pack theory more probable.

**A reply arrives after recovery.** A stale assistant proposal can contain a still-useful sentence, a quantity computed from an obsolete count, and a plan someone has since changed. The original proposal is first checked against the recorded inputs. Re-evaluable rules then use current versions. A changed destination, invalid condition or unknown result blocks its whole group. New writes are appended after previous actions so old readers of the destination remain historical.

These are proposed engineering contributions. The [model note](model.md) gives the exact assumptions, argument for the greatest safe subset, and the recurrences. The release makes no priority claim for the underlying mathematics. A broader objective and evidence from real users remain open questions.

## Measurements

### End-to-end comparisons

The [paired application](../research/benchmark.py) generates two independent folders for each scenario. It runs an ordinary Python application with the intended and wrong inputs, holding subsequent choices fixed. The engine sees the mistaken run, the stated versioned operations and one scripted answer. A separate reader parses all 13 visible fields of each final run. An unintended edit is a difference introduced on a field already correct before recovery.

| Strategy | Required fields recovered | Unintended edits | Exact final states |
| --- | ---: | ---: | ---: |
| Restore all four files | 130 / 170 | 102 | 2 / 24 |
| Restore files identified by the evaluator | 130 / 170 | 82 | 2 / 24 |
| Restore fields identified by the evaluator | 130 / 170 | 0 | 4 / 24 |
| Correct only the active source | 14 / 170 | 0 | 0 / 24 |
| Replace matching numbers | 38 / 170 | 20 | 0 / 24 |
| Preview edits common to all explanations | 158 / 170 | 0 | 12 / 24 |
| UNWIND after the scripted answer | 170 / 170 | 0 | 24 / 24 |

[Full report with controls](../evidence/benchmark.json). All 24 applied repairs passed the standalone checker and reversed to their original bytes. Forty required values were absent from the clean snapshot. Twenty cases added later independent work. Four controls did not. A field restore succeeds in those four controls. The common-preview row scores a partial preview and does not imply that the application silently applies uncertain repairs.

These strategies receive different information. The scope baselines get the correct fields or files from the evaluator. The engine gets program descriptions and one truthful answer. The cases use a common designed dependency structure. This experiment demonstrates why independent later work can require recomputation. It is neither a user study nor a comparison against production recovery products.

### Outside the instrumented example

- [Git and five ordinary files](../evidence/apps.json). Four commits and uncommitted work predate UNWIND. A count of 81 should be 45. Three copy questions and a fitted price calculation are accepted by a script. Word text is read back by macOS textutil. A separate workbook library checks $1,152, formatting and the later ice cost. The CSV still has 81 unrelated chairs. The draft still has the delivery instruction. Git HEAD and the index are unchanged.
- [One workbook, no prior copy](../evidence/formulas.json). An openpyxl workbook has four formulas with empty caches. UNWIND changes an input from 81 to 18 and leaves the second 81 alone after one scripted decision. Openpyxl reads the stored values. A fresh serialization removes the caches. LibreOffice recalculates 18, 3, 531, 45, 576 and 81 from the unchanged formulas. The test preserves formatting and verifies exact reversal.
- [Two model calls](../unwind/data/seating.json). A local Qwen3 0.6B generation returned 8 tables for 81 guests with 8 seats per table. The [next call](../unwind/data/rentals.json) received the first answer and returned 8 tablecloths and 4 lanterns for a two-lantern rule. The two archived results, the explicit checked instructions and scripted document propagation are distinct. Correcting to 18 guests under both rules gives 3 tables and 6 lanterns. Replay invokes neither model. This single sequence does not estimate a model error rate.
- [Official MCP Python client](../evidence/agent.json). Two selected fields cross the process boundary. A participant count changes while the planner holds an old observation. Its submitted proposal says 168 bottles. The accepted result is 96, with the new delivery instruction retained. An unshared reference is rejected. A reused task key is held after reversal. [Packaged-engine run](../evidence/agent-bundle.json). This client exercises the 2025-11-25 protocol revision. The separate, newer protocol checks use test messages.

### Algorithm checks

The reference implementations use different computations on a deliberately small domain. Each script stops on disagreement. A zero denotes no mismatch observed on the specified set.

| Comparison | Cases and scope | Mismatches |
| --- | --- | ---: |
| [Projection and questions](../evidence/oracle.json) | 1,200 generated traces, 20,120 consistent assignments, 9,072 comparisons | 0 |
| [Joint device orders](../evidence/order-oracle.json) | 500 packets, 480,738 schedules, full winner tuples and corrected vectors, 500 additional read-induced cycles rejected | 0 |
| [Column repair](../evidence/assignment-oracle.json) | 1,530 bipartite graphs, every graph through size three, 6,395 candidate write sets, 914 exact depth checks | 0 |
| [One answer](../evidence/one-answer.json) | 1,392 ambiguous cases among 2,000 generated, all 20,398 replies checked | 0 |
| [Allowed adjustments](../evidence/flex-oracle.json) | 1,200 finite decision problems, 24,264 action–world pairs, 7,636 policy paths | 0 |

For projection, 323 of 1,104 cases with an uncertain past needed no answer. The stress trace has 192 binary choices in 48 independent components. Its exact depth is 96. The factorization matters. A single coupled component of similar size can exceed the limits.

For column repair, the matching oracle found 282 feasible graphs with forced changes that had to wait. The one-answer selector guaranteed a combined 1,941 additional settled rows. Choosing the largest domain gave 1,858. Minimizing the largest remaining partition gave 1,849. The first available question gave 1,473. Baseline ties follow input order. These are sums of per-case worst outcomes on the generator, not observed benefits in a population. The adjustment oracle found no guaranteed strategy in 205 cases and multiple useful trade-offs in 373. Its generated programs use a single flexible input. Separate regressions cover simultaneous changes and irrelevant hidden variables.

### Returning to an earlier decision

[Revising an agreement](decisions.md) tests whether two histories can reach the same working files. For each of 12 designs we first observed the two original answers separately. We then compared both directions of a later change of answer after a human rewrite and two versioned calculations. [All 24 folder comparisons](../evidence/decision-paths.json) matched byte for byte. The input documents use three programmed layouts. The outside observations and private journals are intentionally separate. A [fresh reader’s example](../evidence/decision-transfer.json) exposed an omitted draft and an unsupported rewrite before becoming a regression case. No success rate on an unseen population follows.

### Interruption and continuity

[Twenty-nine process-death cases](../evidence/process-deaths.json) stop a child at preparation, a partial write, full staged content, flush, individual exchanges, post-verification or a lost reply after commit. An independent read checks the journal and actual file bytes before any resumption. The test compares the exact set of exchanges required with the exchanges performed. Both finish and reverse paths are exercised where possible.

[Regression cases](../tests/test_transitions.py) cover a formula replaced with its numerically identical literal, a rounded result that still needs a stored value, a restored prior reader, a same-value proposal with a condition, a no-op decision and consistency of successor records. These are functional tests. They cannot establish power-loss durability, safety under arbitrary races or resilience to a malicious writer.

## Related work and the choices it informed

- [Greenberg’s algorithms for all longest common subsequences](https://arxiv.org/abs/cs/0211001) distinguish a common string from the ways it occurs. UNWIND asks a narrower question about one particular position in every optimal alignment. The [enumeration check](../research/transport_oracle.py) tests both the engine’s prefix and suffix calculation and the reader’s shortest-path counts.
- [Verifying semantic conflict freedom in three-way merges](https://arxiv.org/abs/1802.06551) relates behavior across versions of a program. Here we can execute both orders of a bounded set of document edits and compare the actual results. The file experiment does not establish general semantic equivalence.

- [RETRO](https://people.csail.mit.edu/nickolai/papers/kim-retro.pdf) and [WARP](https://taesoo.kim/pubs/2011/chandra%3Awarp.pdf) established selective re-execution and repair across system and web histories. [Azurite](https://www.cs.cmu.edu/~azurite/) demonstrates selective undo at finer editing granularity. UNWIND’s local file adapters operate at recorded fields, without replaying live side effects.
- [Historical what-if queries](https://arxiv.org/abs/2203.12860) study changes to past transactions and their consequences. [Replicated register undo](https://arxiv.org/abs/2404.11308) addresses concurrent editing. The replica model here assumes common atomic action order and named version reads. It is not a general collaborative text or conflict-free replicated data type implementation.
- [Régin’s matching-based filtering](https://cdn.aaai.org/AAAI/1994/AAAI94-055.pdf) is the basis for determining supported assignment edges. The separate question here concerns safe simultaneous edits when some determined targets are still held by ambiguous rows.
- [Equivalence-class determination](https://arxiv.org/abs/1010.3091), [overlapping decision regions](https://publications.ri.cmu.edu/storage/publications/pub_files/2014/4/javdani14hec_extended.pdf) and [direct-sum results](https://arxiv.org/abs/1004.0105) motivate the stopping tests and factorization. [Recourse under imperfect causal knowledge](https://proceedings.neurips.cc/paper_files/paper/2020/hash/02a3c7fb3f489288ae6942498498db20-Abstract.html) and [graph ambiguity](https://arxiv.org/abs/2611.34723) address action choice under incomplete causal information. This implementation checks finite hypotheses and requires agreement on actual edits under all retained histories.
- Recent work on [Lancet](https://arxiv.org/abs/2612.19986) and [memory-guided rollback](https://arxiv.org/abs/2608.10502) examines retaining unrelated progress after agent mistakes. [UndoBench](https://arxiv.org/abs/2610.05622) separates task success from recovery capability. [Concord](https://arxiv.org/abs/2610.05281) and [commit guards](https://arxiv.org/abs/2609.29522) address stale observations. These motivate separate tests of recalculated, unchanged and held proposal groups.
- [ACRFence](https://arxiv.org/abs/2603.20625) and work on [checking execution edits](https://arxiv.org/abs/2608.22928) motivate preserving task and effect identities across local reversals. Work on [effects surviving recovery](https://arxiv.org/abs/2612.31782) underscores why a local repair cannot certify the outside world. The cited arXiv work includes preprints.

## Limits and next experiments

The hardest missing evidence is often a human intention. The engine cannot prove a copy was intended merely because a phrase recurs. It does not estimate access to an answer, human error rates or semantic correctness of an agent’s declared rule. Many formats lack durable field identifiers. A corpus of independently authored recovery tasks with blinded user judgments and realistic time gaps would test how often the bounded assumptions pay off. [Reproduce the present evidence](reproduce.md) before generalizing from it.
