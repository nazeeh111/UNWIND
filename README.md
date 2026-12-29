# UNWIND

**Correct the mistake. Keep what came after.**

You entered 81 guests instead of 18. A planning assistant chose the wrong room, a second assistant prepared an order, and you spent the afternoon rewriting the welcome letter. The order needs fixing. The new letter, the pistachio cake and the separate purchase of 81 candles should survive.

UNWIND is a local Mac app and an open Python engine for selective recovery across files and cooperating assistants. It compares the presents that would follow from a correction, asks about differences that matter and shows the exact edits before you decide. A recovery can itself be reversed.

**Local research preview · 0.1.0.** Start with the examples or a separate copy of your folder. The engine handles selected formats, rules and recorded events. It cannot reconstruct an unrecorded life, recall a message, or control apps that ignore the protocol.

## Try it offline

From a checkout with Python 3.11 or newer, run

```sh
python3 -B scripts/tour.py
```

Open **dist/UNWIND Preview.html**. The single file contains eight interactive cases computed by the engine. It is read-only and makes no network requests. Changing a choice switches to the corresponding precomputed result.

| Try this case | What to look for |
| --- | --- |
| Volunteer mix-up | A column was sorted on its own. No clean copy exists. Six owners are identifiable, but only five rows can safely move yet. |
| Trip passes | Answer one question about Dev. Either answer settles five rows. Asking about Cara would settle two. |
| Art club order | Choose **I don’t know**. Allocating two kits for teachers makes both plausible pack sizes give the same order. Check the cost of that choice. |
| AI seating plan | Two local model calls made different errors. Apply both stated rules in the preview. Tables fall from eight to three while lanterns rise from four to six. |
| Late assistant | A proposal arrives after a correction. Compare the original and recalculated edits. Leave the conflicting groups out. |
| Mom’s birthday | Decide what the vases were for. Check the new total, later writing, unchanged candles and a simulated text already sent. |
| Moving day | Fix a date and its dependent tasks, keeping the independent cleaning date. A van booking still needs a human check. |
| Ferry pickup | Two devices agree on what is written and disagree about why. One answer determines both the pickup and the sign. |

### Use the Mac app

Build on Apple silicon with the macOS SDK, Swift and the **python.org CPython 3.14 framework**. The app includes a private interpreter. The source tree and build tools are unnecessary at runtime.

```sh
make app
```

Open **dist/UNWIND.app** in Finder. This is a locally signed build without Apple notarization. The first launch creates a fictional dinner folder. Try a change there, open its receipt, then preview its reversal. The app never installs a background service.

For your own work, choose **Add a folder**. Select a small local folder of copies. You can bring an earlier copy or read existing local Git revisions. Without any earlier version, try a direct correction, a worksheet with formulas or two related CSV exports. Save and close other editors before applying. The history watcher is optional and runs only while the app is open.

Try typing “I entered eighty-one guests instead of eighteen, but keep all eleven vases and the pistachio cake.” Language support is a small, local English parser plus search. Verify the source, the intended replacement and every preserved field. You can correct an older input even after someone has replaced its current value.

### Run an actual repair from source

The core has no third-party runtime packages. The writer needs a supported macOS or Linux file exchange operation. These commands use new fictional files in a private temporary directory.

```sh
umask 077
work=$(mktemp -d)
python3 -B -m unwind demo "$work/case" --example moving
history="$work/case/history"
python3 -B -m unwind find "$history" "key pickup"
python3 -B -m unwind preview "$history" s3.0 > "$work/preview.json"
cat "$work/preview.json"
```

Read the proposed fields and the outside-effect warning. If you accept the preview, replace the quoted placeholder with its full `approval` fingerprint. That fingerprint commits to this proposal and history.

```sh
python3 -B -m unwind apply "$history" "$work/preview.json" --approve "FULL_FINGERPRINT"
python3 -B -m unwind verify "$history"
python3 -B -m unwind preview "$history" --reverse "RECEIPT_ID"
```

An approval fingerprint is a consistency check. It does not authenticate the person entering it. Keep the writer and the authority to approve outside the assistant’s control. [Read the CLI and agent guide](docs/protocol.md).

## Inspect the evidence

```sh
make test
python3 -B scripts/proofs.py .work/my-evidence
python3 -IB verify_receipt.py .work/my-evidence/seating.receipt.json
```

Use a new destination for each evidence packet. Open its README for eight verification commands with fingerprints. The checker uses only the Python standard library and imports no UNWIND code. For your own receipt, keep the digest shown at completion separately and check it with `--expect`. Full exports contain readable private information.

The [paired-run benchmark](evidence/benchmark.json) runs the same four-file application with and without an earlier error. It supplies UNWIND with versioned operations and one scripted answer per case. A strong restore comparator receives the true set of fields to repair.

| Method | Exact presents out of 24 | Required fields correct out of 170 | Unintended edits |
| --- | ---: | ---: | ---: |
| Restore the previous snapshot | 2 | 130 | 102 |
| Restore exactly the affected fields | 4 | 130 | 0 |
| Replace the wrong number everywhere | 0 | 38 | 20 |
| Take only the unambiguous preview edits | 12 | 158 | 0 |
| UNWIND with the scripted answer | 24 | 170 | 0 |

Forty target values did not exist in the clean snapshot. These cases share one designed dependency structure. They measure a mechanism under known conditions. They give no estimate of success on arbitrary user folders.

Other checks include [Git and independently authored Office files](evidence/apps.json), [spreadsheet recalculation after clearing caches](evidence/formulas.json), [a real MCP client](evidence/agent.json), [process interruption and restart](evidence/process-deaths.json), and exhaustive comparisons against small independent reference solvers. See [results and prior work](docs/research.md) and [reproduction instructions](docs/reproduce.md).

## Boundaries worth knowing

- **Files.** One folder, top level only. Text, Markdown, selected JSON, simple UTF-8 CSV, plain unsent email drafts, local calendar files, Word text runs and a subset of Excel cells. Unsupported cases are held or skipped. The app does not edit accounts, cloud APIs or native app databases.
- **Evidence.** An observed read and a similar string are different evidence. Unrecorded copies and fitted historical rules require review. More than one history may survive after every present edit is settled.
- **Privacy.** History stays local. The Mac app offers password protection for new personal histories. CLI histories and examples are readable by default. Original files, exports and temporary exchange files remain subject to their own filesystem permissions. A synced folder can propagate edits.
- **Recovery.** Exchanges are atomic per file. Other processes may see a partial set. Interruption recovery checks the actual files and staged copies before offering an action. Keep independent backups.
- **Outside effects.** Sent messages and physical events survive. Cooperating gateways can record an operation before dispatch and inspect ambiguous outcomes before any retry. No transport is bundled.

[Safety and format details](docs/safety.md) · [Algorithms and guarantees](docs/model.md) · [Architecture](docs/design.md) · [Agent protocol](docs/protocol.md) · [MIT license](LICENSE)
