# Repair an order when you installed UNWIND too late

You have an older quote, a workbook and a draft. Somebody entered 42 mugs instead of 24. After the mistake, a supplier gave you a discount, you chose a different glaze and somebody arranged Friday pickup at Dock 42.

| What survives | Mugs | Before discount | Saving | Total |
| --- | ---: | ---: | ---: | ---: |
| First copy | 24 | $360 | $0 | $360 |
| Second copy | 42 | $630 | $0 | $630 |
| Today | 42 | $630 | $63 | $567 |
| Corrected with $63 off | 24 | $360 | $63 | **$297** |
| Corrected with 10% off | 24 | $360 | $36 | **$324** |

Every saved price fits both deals. There is no evidence in those amounts that distinguishes the two. Restoring the first copy loses the negotiation. The question that matters is **“How was the discount agreed?”** Both answers keep the glaze, collection arrangements and dock number. Neither answer settles a separate mention of 42 presentation sleeves. That count stays on hold.

## Try it

Open **Studio quote** in the Mac app or [build the offline tour](../README.md#try-it-offline). Read the price table, try both answers, then open **Evidence**. The tour only switches between prepared previews. In the app, **Review all changes** shows the actual proposed edits. A separate confirmation authorizes that proposal. The receipt provides an independent export and a reversal.

To use your own documents, choose a small local folder of copies. Save and close other editors. Keep an independent backup.

- **One folder of copies.** Use names such as `Offer v1.docx`, `Offer v2.docx` and `Offer.docx`. The unnumbered sibling is current. The workbook might have `Costs v3.xlsx`, `Costs v11.xlsx` and `Costs.xlsx`. Numbers order versions of each file separately. Earlier siblings remain unchanged by the quote plan.
- **Separate folders.** Choose **Add a folder**, tick **I have earlier versions in separate folders**, and enter the number of older folders. Select today’s folder first. Select the others from oldest to newest. Use matching filenames. An earlier folder may contain only the written quote.
- **Local Git.** The existing Git importer can supply the observations. It reads earlier commits without checking them out.

Review the suggested source and edit **Intended quantity** if needed. You can also type “I put 42 mugs instead of 24 on the quote. Keep the negotiated discount.” Stating “keep the 10% discount” narrows the choices if that rate fits. The description never authorizes a write. Review any file with uncertain delivery status. An edit affects only a local copy. No one receives an email.

## When the answer is a formula

In **Print studio**, the sheet orders 8 tubes of 12 prints. The written quote has earlier versions. Only today’s workbook and email survive. You need 72 prints. The original discount applies at any quantity.

| Choice | Tubes | Prints per tube | Total prints | Discounted price |
| --- | ---: | ---: | ---: | ---: |
| Today | 8 | 12 | 96 | $1,536 |
| Fewer tubes | 6 | 12 | 72 | $1,152 |
| Fewer prints per tube | 8 | 9 | 72 | $1,152 |

The total cannot resolve which commitment to keep. UNWIND works backward to the input cells and shows the two alternatives. The spreadsheet still calculates the quantity. The 96 cards and Studio 96 remain separate.

## Run it from a shell

From a checkout, generate a new fictional case or substitute an imported history. These commands need Python 3.11 or newer and a supported local filesystem.

```sh
umask 077
work=$(mktemp -d)
python3 -B -m unwind demo "$work/studio" --example quote
history="$work/studio/history"
query="I put 42 mugs instead of 24 on the quote. Keep the negotiated discount."
python3 -B -m unwind quote "$history" "$query" > "$work/question.json"
cat "$work/question.json"
```

The initial preview has no approval fingerprint. This example’s second answer keeps the percentage. Check the displayed key and option index in your own case.

```sh
python3 -B -m unwind quote "$history" "$query" --answers '{"quote.terms":1}' > "$work/plan.json"
cat "$work/plan.json"
```

Only after reading the preview, replace each placeholder with the value returned for your own run. Approval is bound to the full plan, including its answer, held values and current document hashes. The program reads the files again. A changed file requires a fresh preview.

```sh
python3 -B -m unwind apply "$history" "$work/plan.json" --approve "FULL_APPROVAL"
python3 -B -m unwind receipt "$history" "RECEIPT_ID" --bytes > "$work/receipt.json"
python3 -IB verify_receipt.py "$work/receipt.json" --expect "SAVED_DIGEST"
python3 -B -m unwind preview "$history" --reverse "RECEIPT_ID" > "$work/reverse.json"
cat "$work/reverse.json"
```

After approval, [change the quantity or discount](decisions.md) from the receipt. A reversal has its own approval. The [command guide](protocol.md) covers history and recovery. Full receipts may expose readable current and older document contents. Keep them private.

## How the comparison works

1. Parse the saved fields. Keep number positions, the current words around them and the file versions that supplied the numbers. Match supported roles in text, Word runs and Excel rows or columns. Distinguish labels, addresses and prior constants from price evidence.
2. Compare each application’s sequence of observed numbers. Collapse consecutive equal price states independently. An unrelated save can occur between the quantity error and the discount. For a shorter sequence, compute which earlier stages can hold its observations in order. The last copy must map to the last stage. Prefix and suffix counts meet at each potential placement. A placement survives if both counts are positive. Avoid choosing between multiple valid placements. No timestamps establish causality.
3. Test unit prices, subtotals, fees and discounts against the observations. Keep cents as integers. One percentage point is 100 basis points. A rate of 12.5% is 1,250 basis points. A percentage discount rounds the saving to the nearest cent, with halves rounded up. A spreadsheet rule can contradict a proposed change. A rate calculated by dividing an observed saving by a subtotal can simply describe a dollar adjustment.
4. Project supported choices onto the current files. Identify the individual number spans that would change. Compare questions under both possible answers. The primary quote must be computable. Prefer the largest guaranteed number of prices resolved, then the greatest spread in a single amount, then the number of values settled. Counting the largest spread avoids adding the same dollars across copies. Secondary links left undecided stay unchanged.
5. Recompute current formulas from the chosen inputs. Preserve the surrounding words, formula text and workbook formatting. Compare readback with the actual proposed values. Expose earlier versions and the selected numerical spans for independent verification.

A partial draft with missing evidence can be left out while the quote and workbook are corrected. With a single surviving draft, a common order reference and matching quantity and price facts are needed. With a single workbook, check the formula path from quantity and unit price through subtotal and total. The evidence panel identifies these exceptions. A conflicting primary price stops the comparison.

### Inverting a calculated quantity

The restricted inverse solver considers one positive integer input change at a time. Sums and products of nonnegative nondecreasing functions are nondecreasing. Rounding a nonnegative value up to a fixed pack size also preserves order. This induction applies through reused references in the formula graph.

For each eligible input, binary search finds the first integer that reaches the target and the first that exceeds it. Every integer between those two boundaries, including the lower and excluding the upper, gives exactly the requested result. An empty interval means no solution for that cell. For a nonempty interval the preview lists each distinct feasible value, including multiple values for the same cell. More than twelve alternatives put the calculation on hold. It compares the resulting worksheet with the other price evidence before offering a choice.

The current domain runs from 1 to 1,000,000. The implementation limits the number of ancestors and candidate cells, rejects unsupported operations, and does not promise to find solutions requiring coordinated changes to several inputs. If the deal and the packing are both unresolved, specify an agreed discount before trying to select a packing input.

## What the results establish

- In [12 designed pairs](../evidence/quote-twins.json), the two runs of each pair receive identical file bytes and descriptions but have different desired prices. A deterministic unconditional single answer can match at most one member per pair. UNWIND receives the answer to one question after generating the alternatives. All 24 runs passed field readback, independent verification and byte-exact reversal. These are generated tests with a common pricing structure.
- [Four separately authored scenarios](../evidence/quotes.json) came in [two rounds](../evidence/quote-transfer.json) from fresh-context reviewers working from a brief without implementation access. The first attempts on both rounds exposed failures. The price descriptions, formula grammar, mail handling and inverse workflow were revised using the cases. Both outcomes of each scenario are now regression tests. These results do not estimate accuracy on unseen folders or constitute a human study.
- The [question and matching oracle](../evidence/quote-oracle.json) compares the local computation against explicit joint outcomes. The [inverse oracle](../evidence/inverse-oracle.json) directly substitutes every candidate in a small domain. The [transfer reader](../research/quote_transfer.py) clears saved results and asks a separate spreadsheet application to evaluate the actual workbook again.

## Limits and related work

This is a bounded single-item model. It assumes that the chosen documents belong together. Labels, order references and correlated changes are evidence for a suggested repair. They cannot establish ownership or a contract. Missing quantities, tax bands, multiple currencies, scheduled price tiers, multiple simultaneous orders, unsupported forms of mail or workbook logic and lost history can require manual review. The independent checker verifies consistency of the supplied evidence and changes. It cannot establish whether the underlying agreement or inferred links are true.

Spreadsheet structure recovery has a long history. [FlashRelate](https://www.microsoft.com/en-us/research/publication/flashrelate-extracting-relational-data-from-semi-structured-spreadsheets-using-examples/) learns extractions from examples. [Guided Data Repair](https://docs.lib.purdue.edu/ccpubs/451/) prioritizes groups of repairs using the value of information. [Goal-Directed Debugging of Spreadsheets](https://web.engr.oregonstate.edu/~erwig/papers/GoalDebug_VLHCC05.pdf) studies working backward from a desired spreadsheet result. Here the experiment connects ordinary cross-file revisions, conditional price terms, alternative input edits, a limited question budget, and an inspectable reversible transaction. No priority claim is made for the component algorithms.
