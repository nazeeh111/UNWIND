# Change an answer after the work has moved on

Open **Changed my answer** in the [offline tour](../README.md#try-it-offline) or the Mac app. The studio already corrected 42 mugs to 24. They chose 10% off, rewrote the email and made a forecast for two orders. A supplier saw an estimate. Now the studio has confirmed a fixed $63 saving.

| What you care about | Last approval | Proposed revision |
| --- | ---: | ---: |
| Mugs | 24 | 24 |
| Unit price | $15 | $15 |
| Subtotal | $360 | $360 |
| Saving | $36 | $63 |
| Quote, workbook and email total | $324 | **$297** |
| Local forecast for two orders | $648 | **$594** |
| Estimate previously shared, simulated | $648 | $648 |

The new pickup instructions stay in the email. So do Dock 42 and the promises about glaze and pickup. The forecast can be recalculated because its writer recorded how it used the price. The earlier report remains in the record. No one is contacted.

## Use it on your files

1. Start with the [saved copies](quotes.md). No UNWIND history needs to predate the original mistake. Keep the local history created when you approve the recovery.
2. If you change the files later, save them and close the editors. Under **Recoveries**, open the active order’s receipt and select **Change quantity or discount**. If it finds new edits, UNWIND lists the changed, new or missing files. You can save the latest state in local history or cancel. Saving copies does not edit the documents.
3. Compare the prices. Change the quantity, the agreement or both. You can also describe the correction in search, for example “I meant $63 off” or “We now need 28. Keep the discount.” The two paths use the same engine to generate a full preview.
4. Read the changed sentences and the **Evidence** tab. Confirm the meaning of each number, especially after a rewrite. Review any outside effects. Authorize only the proposed files. Keep the receipt digest separately if you want to check an export later.

**Preview reversal** goes back one decision. Reversing the $297 revision immediately returns the $324 order and the wording that existed when you revised it. Reversing the original recovery from the $324 state instead would restore 42 mugs and $567, retaining later wording if it still fits. Each is a separate preview and approval.

## A harder example

Generate the [trial kit](reproduce.md#first-use-with-quotes) and open **04 Kiln shelves**. Correct 36 to 30. Choose $108 off. The quote now says “The final price is $612.00.” Rewrite the entire paragraph as “For the studio’s records, $612.00 is the agreed price for the shelves.” Save it and close the editor.

Find the recovery receipt and preview 12.5% off. The new price is $630. The agreed saving changes to $90. Only the amount in the rewritten paragraph should change. The coverage still lasts 36 months. A later manual price of $613 stops the comparison.

The [separate experiment](../research/decision_transfer.py) also records a fictional assistant’s one-third advance. An owner who had already seen $204 needs to know that the same calculation now produces $210. The assistant’s recorded output stays intact. The experiment checks both possible reversals. LibreOffice independently recomputes the restored original workbook’s $756 total from its formulas.

## What the evidence has to say

**Before installation.** The engine compares observed trajectories and arithmetic across the supplied copies. Several possible intentions can fit the same numbers. A person settles the consequential ambiguity. [How the first question is chosen](quotes.md#how-the-comparison-works).

**After approval.** The receipt binds the chosen agreement, supporting documents, price roles, reviewed changes, saved file hashes and the versions produced. A further decision starts from those roles. It carries earlier keep requests forward and examines each *recorded* successor of each linked field. A changed amount, a new competing price or product count, a changed worksheet label, a missing field or a conflicting calculation can stop the entire amendment. Even a separate price added to an order document can require review. A number edited away and later retyped does not regain its identity automatically. An edit never captured by the history cannot be checked.

**Inside a sentence.** Words, punctuation and entire numbers are separate tokens. Consider all ways to align as many equal tokens as possible in order. For ordinary prose, a number may move only if every such alignment places it at one particular destination. A single occurrence in today’s draft can still be ambiguous. Try aligning “24 box” with “box 24”. Keeping either token gives an equally long match.

The [engine](../unwind/transplant.py) compares prefix and suffix lengths on both sides of each relevant token. An optimal match that skips it rules out moving it. Otherwise exactly one destination must attain the optimum with it. A second check compares neighboring words, currency, boundaries and changes in qualifying language. This cannot establish semantic intent.

**When a sentence becomes an equation.** A separate rule handles an explicit, single total. “The final price is $612.00” and “For your records, $612.00 is the agreed price for the shelves” put the amount and its label in opposite orders. Aligning their words can tie. Both sentences must independently express one recognized total with the same currency and numeric token. Any named product must match an item phrase tied to the approved quantity. The engine then matches the two unique amounts directly. A competing figure, new qualification or changed sign stops the comparison. If just one sentence qualifies, the comparison stops too.

**Across files.** The engine recalculates from the unit price, quantity, charges and selected agreement. It checks each required worksheet result, preserves formulas and follows later recorded readers without rerunning a model. A local editable projection and a previously issued report are different objects. For a recorded report the preview can compare its actual value with a single supported recalculation. If the outcomes differ across the surviving explanations, it withholds a single prediction. Reports tied to earlier versions can appear separately.

**Outside the app.** The [standalone checker](../verify_receipt.py) replays the recorded choices, checks the parent receipt, compares intermediate saved fields against their bytes and checks the file edits. It solves the alignment question independently by counting shortest insert/delete paths. A matched token pair is compulsory precisely when the number of shortest paths passing through its diagonal edge equals the total number of shortest paths. An independently saved digest is needed to detect wholesale substitution. Exports can contain full private documents and earlier receipts.

## What we measured

| Test | Result | What it establishes |
| --- | --- | --- |
| [Different decisions, same later work](../evidence/decision-paths.json) | 24/24 comparisons matched all folder bytes | On 12 generated pairs, amending the answer after a rewrite and two recorded assistant calculations gave exactly the files obtained by choosing correctly first. Each direction covered five current files. Each revision was independently checked and reversed. The histories and simulated outside effects remain different. |
| [Saved Office documents](../evidence/decisions.json) | 6/6 revisions, reversals and retries | Three separately specified orders, each revised both ways. A separate reader checked the exact wording, prices and workbook values. A stale approval stopped in each case. |
| [Kiln shelves](../evidence/decision-transfer.json) | Revised, reversed, stopped on a conflicting price | A fresh reader specified this case without seeing the implementation. The first attempt left out the draft. The next stopped on the rewritten sentence. It became a regression case during development. |
| [All short alignments](../evidence/transport.json) | 3,969 pairs, 17,441 longest alignments, zero discrepancies | Both implementations agree with direct enumeration on every pair over a two-token alphabet through length five. Of 16,254 old token positions, 2,562 are ambiguous even with a single matching token in the new sequence. This checks alignment only. |

A second [regression test](../tests/test_decisions.py) checks 36 equivalent price sentences across three currencies. It also checks 180 variations with a different amount, product, time reference, sign or an additional figure. After a test of the Mac communication bridge exposed a tie in raw word alignment, the explicit-total rule made the choice independent of introductory words such as “your” or “the”.

The path comparison caught a real difference. One route wrote `119.7` into a cell that originally contained `119.70`. Both display the same price. A returning numeric literal now uses its earlier decimal spelling when the value matches. The writer changes only the addressed span.

## When to stop

- The amendment action supports the latest active single-item order with a directly editable quantity. An order whose quantity required solving a packing formula still supports [initial recovery and reversal](quotes.md#when-the-answer-is-a-formula).
- The earlier evidence must support the requested choice. If you originally specified the agreement in words, new receipts retain any compatible alternative so you can change that decision after a separate review. Receipts from 0.2.0 can only offer alternatives that the earlier version retained. A new discount rate, a changed contract, a new item or a changed worksheet rule needs separate review. Amounts use integer cents, and percentage savings round half up.
- The engine checks up to eight linked decision steps, including immediate restorations. Changed text fields are limited to 512 tokens per side. A shifted Word run, a changed field address or an unsupported rewrite can stop the comparison.
- Correctness depends on the supplied files, recorded reads and the owner’s interpretation. A new unrecorded copy elsewhere, a live service and a recipient’s copy are outside the guarantee. The measured results are bounded checks on fictional cases.

[Run the checks](reproduce.md#revising-a-decision) · [Commands and receipt fields](protocol.md#revising-a-recovery) · [What stays private](safety.md)
