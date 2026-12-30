# Reproduce the results

All commands start in the project root. The examples use fictitious data. The main tests do local file exchanges and deliberately end some child processes. Use a filesystem that supports atomic exchange and ordinary ownership checks. Never point an experiment at a personal folder.

## Fast path

Python 3.11 or newer on macOS or Linux is enough to run the CLI and generate a local tour. File exchange support is needed even for the tour because the late-assistant example constructs an earlier correction. Use ordinary Python with assertions enabled.

```sh
python3 -B -m unwind --version
python3 -B scripts/tour.py
python3 -B -m unittest discover -v
python3 -B scripts/proofs.py .work/evidence-run
python3 -IB verify_receipt.py .work/evidence-run/seating.receipt.json
```

Open `dist/UNWIND Preview.html` locally. The initial Studio quote should offer totals of $297 and $324. In Print studio, check the two packing options. The volunteer list should show eight records and one question about Eli. The checker should report 15 field changes in six files for the two-model case. The generated packet contains eleven fictional receipts and a standalone reader. Use a fresh evidence destination each time.

The suite skips the optional Mac protection tests until the native library exists. The build below supplies it. `-B` suppresses bytecode files. `-I` also isolates the checker from the project import path. The checker never opens a file mentioned inside a receipt.

## First-use checks

The [command guide](protocol.md) walks through one full correction. [Safety notes](safety.md) cover scope, readable exports, recovery after interruption and when to stop. The examples can also be generated separately with `python3 -B -m unwind demo NEW_DIRECTORY --example NAME`. Available names are `quote`, `packing`, `rethink`, `dinner`, `moving`, `seating`, `harbor`, `roster`, `passes`, `kits` and `late`.

A supported Python installation can build a wheel offline with a compatible uv release. A separate environment tests that the examples and data travel with the package. The wheel includes the CLI and Python engine. The independent verifier and native Mac library are distributed separately in the source project and Mac build, respectively.

```sh
uv build --offline --wheel --out-dir .work/wheels
python3 -m venv .work/clean
.work/clean/bin/python -m pip install --no-index --no-deps .work/wheels/unwind_recovery-0.3.0-py3-none-any.whl
.work/clean/bin/unwind --version
```

## Mac build

The reference environment uses Apple silicon, Xcode with Swift and the python.org CPython 3.14 framework. The bundle builder checks the interpreter, bundles standard-library source and checked-hash bytecode with the required extension modules, links a private executable, includes the Python license, signs locally and verifies the resulting tree. It includes no model weights. The desktop build targets macOS 14 or newer. Compatibility with every earlier hardware and OS combination above that target is untested.

```sh
make app
make test
codesign --verify --deep dist/UNWIND.app
dist/UNWIND.app/Contents/MacOS/unwind-core --version
```

The staging copy is also checked with `codesign --verify --deep --strict`. File providers may attach extra metadata to a copied app. A local ad hoc signature is not Developer ID signing or Apple notarization.

The separate GUI test target is for a logged-in Mac session. Its private example directories are beside the QA bundle. It has a test-only approval path for those directories and refuses personal folder connections. Do not distribute it. The production target is built without the QA flag.

```sh
make qa
.work/qa/UNWIND.app/Contents/MacOS/UNWIND
```

A successful native run writes `checks.txt` with snapshots under a new `.work/qa/interface-*` directory. Inspect the actual screenshots, focus order, spelling, clipping and native prompts separately. The development environment for this release could build the target but could not start the native GUI session. Native screen rendering and the operating system’s confirmation panels remain unverified.

## Interface behavior

Node.js and LinkeDOM 0.18.12 are optional test dependencies. Use an existing installation or install this test dependency locally. It does not ship in the app. The test can also use an equivalent local standalone `.work/dom-worker.mjs`.

```sh
npm install --no-save --package-lock=false --ignore-scripts linkedom@0.18.12
make check-ui
make check-bundle
```

The harness uses the actual app JavaScript with a DOM implementation, emulates the native boundary and runs the real child process. It checks all tour examples and the content policy, both dinner answers, later independent work, canceled and stale requests, file readback, proposal groups, sharing a selected field, matching, budgets and reversal. It does not run a browser rendering engine. Success ends in `UI_FLOW_OK source` or `UI_FLOW_OK packaged`.

## Algorithm and failure checks

```sh
make evidence
```

The scripts refresh their respective JSON summaries under `evidence/`. For a read-only checkout, run them in a copy. Inputs are generated from fixed seeds. Elapsed times, temporary paths, timestamps, commit IDs and serialized office-file hashes can vary. Compare outcomes and counts. Never run with Python optimization enabled because the reference solvers use assertions.

| Script in `research/` | Independent check |
| --- | --- |
| `oracle.py` | Generate expressions and separately evaluated Python functions. Enumerate assignments and compare each projection and exact question depth. |
| `order_oracle.py` | Enumerate schedules. Compare whole winning-writer tuples and resulting states. Add a read-induced cycle for each case. |
| `matching_oracle.py` | Enumerate permutations and forced write subsets. Check all small graphs and samples up to seven rows, then exercise larger factorized cases. |
| `one_answer.py` | For each answer, enumerate the best collision-free subset and compare guaranteed gains. |
| `recourse_oracle.py` | Enumerate actions, outcomes and question trees. Verify the predicted cost frontier and walk each returned policy. |
| `benchmark.py` | Execute a correct and an erroneous four-file workflow, compare strategies and independently check each reversal. |
| `power_loss.py` | Exit child processes at 29 points and directions. Check live bytes and the durable record before any resume. |

The ordinary tests additionally exercise unsupported inputs, stale previews, held references, recovery after later edits, password protection when available, same-value formulas and multi-input costs. The [results note](research.md) explains what is and is not measured.

## External application checks

These optional checks ran with macOS textutil and Git, openpyxl 3.1.5, a headless LibreOfficeDev 26.8 build available as `soffice` and the Python MCP SDK 1.28.1. No account access is necessary. Use a separate development environment for the optional packages.

```sh
python3 -B research/app_roundtrip.py
python3 -B research/formula_roundtrip.py
python3 -B research/agent_roundtrip.py
python3 -B research/agent_roundtrip.py --bundle
```

The Git test creates a new, disposable local repository with hook and global configuration disabled. The formula test deliberately strips saved results before asking a second engine to recalculate. The assistant test talks to a real subprocess over standard input and output.

## First use with quotes

The pure-Python reference checks are `python3 -B research/quote_oracle.py` and `python3 -B research/inverse_oracle.py`. They compare supported revision positions, one-question scores and inverse input ranges against direct enumeration. The tests in `tests/test_quotes.py` and `tests/test_inverse.py` use actual files. They include mismatched primary prices, partial drafts, stale answers and independently changed values that happened to move together.

For separately authored Word, workbook and draft exercises, use an environment with python-docx 1.2.0, openpyxl 3.1.5 and XlsxWriter 3.2.9. The transfer check also uses headless LibreOffice via `soffice`. With LibreOffice absent, `--no-office` skips that readback and does not replace the full report. These libraries are for authoring and testing. The distributed engine needs none of them.

```sh
python3 -B research/try_quotes.py ".work/Try these files"
python3 -B research/quote_roundtrip.py
python3 -B research/quote_transfer.py
python3 -B research/quote_twins.py
```

Open `Start here.txt` in the generated folder. It contains four exercises. Each folder already includes the numbered earlier versions. No history has been prepared. For an example using only the runtime, `python3 -B -m unwind demo NEW_DIRECTORY --example packing` creates the workbook, quote and draft along with a journal of the saved files. See [the first-use guide](quotes.md).

## Revising a decision

The alignment oracle uses only the standard library. The remaining three scripts use the Office authoring environment above. The transfer check also needs `soffice` on the command path. Each works on fresh fictional files under `.work/`.

```sh
python3 -B research/transport_oracle.py
python3 -B research/decision_roundtrip.py
python3 -B research/decision_paths.py
python3 -B research/decision_transfer.py
```

Compare the generated reports with the [measured results](decisions.md#what-we-measured). The folder comparisons use the actual document bytes. The standalone verifier reads the receipts independently. The transfer case checks the supplied Word paragraphs, mail bytes, cells, formulas, price roles and reported advance. It also checks the $613 conflict. The original Excel file had empty result caches. After reversal, the harness checks the original bytes and uses LibreOffice to calculate the formulas.

In **Changed my answer**, check $324 becoming $297. In the desktop app, apply it in the fictional example. Open **Change quantity or discount**. Enter 28 and compare $357 with $378. Choose 10% off and look for a local forecast of $756. Reverse that decision and check the $297 quote and $594 forecast.

## Local model observations

The desktop examples use parsed results and SHA-256 observations in [seating.json](../unwind/data/seating.json) and [rentals.json](../unwind/data/rentals.json). No model or provider is necessary for replay. The recorded results came from two separate local generations using the same Qwen3 0.6B weights. The second prompt includes the first response’s parsed values. See [the harness](../scripts/model_run.py) for the synthetic task templates, exact local weight check, input formatting and result extraction.

Exact regeneration is optional and environment-specific. The native probe was built for the x86-64 CPU libraries in an existing Ollama Mac application, with [llama.cpp headers at aa16847d7](https://github.com/ggml-org/llama.cpp/tree/aa16847d7), greedy sampling and one CPU thread. It requires matching headers in `.work/llama`, the corresponding libraries, x86-64 execution support and a pre-existing local `qwen3:0.6b` model. It never downloads those artifacts. With that environment, run

```sh
LIB=/Applications/Ollama.app/Contents/Resources
clang++ -std=c++17 -O2 -arch x86_64 -I.work/llama scripts/generate.cpp \
  -L"$LIB" -Wl,-rpath,"$LIB" -lllama -lggml -lggml-base -o .work/generate
python3 -B scripts/model_run.py
```

Compare the printed result and fingerprints with the included observations. Sampling behavior and runtime versions can vary. The harness is separate from the packaged application. Source archives exclude private document history, raw model responses, generated receipts, weights and local build products.
