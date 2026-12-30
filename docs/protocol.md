# Local command and agent guide

Run commands from the source directory with Python 3.11 or later on macOS or Linux. Substitute `unwind` if you installed the wheel. The Mac build also has `dist/UNWIND.app/Contents/MacOS/unwind-core`. All commands print JSON on success. Error messages go to standard error. Keep output files private and outside the folder being repaired.

## One complete, inspectable recovery

Start with fictional files. A new directory is required for each demo. No account or network connection is needed.

```sh
umask 077
work=$(mktemp -d)
python3 -B -m unwind demo "$work/birthday" --example dinner
history="$work/birthday/history"
python3 -B -m unwind describe "$history" "I entered eighty-one guests instead of eighteen"
python3 -B -m unwind preview "$history" s3.0 > "$work/question.json"
cat "$work/question.json"
```

The first candidate is the change to **Guests** in **Dinner plan.md**. In this example its ID is `s3.0`. The recovered guest count is 18. The preview is not ready because the vases could be a fixed order or one per table. An explicit choice of one per table selects option zero. Check both alternatives if you want to compare them.

```sh
python3 -B -m unwind preview "$history" s3.0 --answers '{"flowers":0}' > "$work/preview.json"
cat "$work/preview.json"
python3 -B -m unwind preview "$history" s3.0 --answers '{"flowers":1}'
```

The first alternative proposes 14 edits in seven files and a total of $745. The other gives $865. Both preserve the later invitation wording, the candles and the cake. Neither touches the simulated sent text.

Read the fields, the remaining outside effects, and any unverified assumptions. Only if you approve the saved preview, supply its 64-character `approval` value. Keep the returned receipt ID and `digest` separately. Replace the quoted placeholders in these commands.

```sh
python3 -B -m unwind apply "$history" "$work/preview.json" --approve "FULL_PREVIEW_FINGERPRINT"
python3 -B -m unwind verify "$history"
python3 -B -m unwind receipt "$history" "RECEIPT_ID" --bytes > "$work/evidence.json"
python3 -IB verify_receipt.py "$work/evidence.json" --expect "RETURNED_RECEIPT_DIGEST"
python3 -B -m unwind preview "$history" --reverse "RECEIPT_ID" > "$work/back.json"
cat "$work/back.json"
```

Reversal has its own preview and approval. It is evaluated against today’s files, including later independent edits. A fresh, unchanged example should reverse byte for byte. An interrupted attempt instead appears in `status`. Follow the [restart guide](safety.md) before taking another action.

## Quotes and calculated quantities

The [first-use guide](quotes.md) covers price ambiguity, single-input corrections and exact reversal. `quote HISTORY DESCRIPTION` returns a full preview. `describe` can also identify a quote intervention from an ordinary correction. Choose the displayed zero-based option with `--answers`. Under `quote.inputs` the options refer to distinct editable inputs that reach the requested quantity. Under `quote.terms` the alternatives refer to monetary agreements. An unresolved question has no approval. Some secondary links can remain explicitly on hold when other changes are ready.

The `quote` section includes the price stages, file observations, supporting number spans, per-question comparisons, omitted values and any inverse alternatives. Amounts are integer cents. `rateBps` is in hundredths of a percentage point. The `localMessages` list identifies changed local mail files whose delivery status is unknown. If the description specifies the agreement, `possibilities` contains only the permitted choice for that preview. `otherTerms` can retain a price that also fit the files for a future, separately authorized decision. A full export includes supporting older documents. Treat it as private.

## Revising a recovery

Use the latest active order receipt for that history. For a fictional order with later work already saved, use `python3 -B -m unwind demo NEW_DIRECTORY --example rethink`. Read `status` to find the receipt ID. If you edited actual documents after approval, use `capture` to save the latest files before comparing.

```sh
python3 -B -m unwind status HISTORY
python3 -B -m unwind revise HISTORY RECEIPT_ID --policy fixed
python3 -B -m unwind revise HISTORY RECEIPT_ID --quantity 28 --policy rate
```

These are alternative previews. Omitted terms retain the current agreement. Use the standard `apply` and `receipt --bytes` steps above. For the local pipe the request has `kind` set to `revise`, `id` set to the receipt ID, and either `quantity`, `policy` or both. The `decision` result includes earlier and proposed prices in cents, the parent digest, protected fields, linked versions, and hashes for saved edits. A prepared decision has its own approval. A full export includes `priorDecision` so the independent checker can trace the result to the original prices. A direct reversal that restores an eligible order can become the new active receipt.

A writer can name a recorded result with the optional `report` field on an outside effect. The value must be an event ID included in `reads`. The engine derives `comparison`. It contains the historical `recorded` value and a `recalculated` value only when `certain` is true, meaning all retained histories agree and evaluation succeeded. An earlier report outside the newly affected versions can still appear under `earlierReports`. This operation never invokes the writer or resends anything. [Follow an example](decisions.md).

## Bring your own history

A new journal and its selected folder must be separate. Point the program at a small working copy that you own. Choose one initialization command. The first records the current folder, which can already contain numbered siblings. Repeat `--earlier` up to 24 times in chronological order. The final form imports local Git commits for supported files still present.

```sh
python3 -B -m unwind init "$history" "$folder"
python3 -B -m unwind init "$history" "$folder" --earlier "$oldest" --earlier "$previous"
python3 -B -m unwind init "$history" "$folder" --git 30
```

The default CLI journal is readable to the owner. On the Mac build use `--private` before the command name for a password prompt during creation and every subsequent operation. The app uses the same storage format. Keep existing app histories in place. The history path is shown in the assistant proposal dialog. Use the corresponding journal for a folder to preserve the task and effect ledger.

After saving your work to disk, record it before previewing.

```sh
python3 -B -m unwind capture "$history" "After editing the catering plan"
python3 -B -m unwind find "$history" "I mistyped the headcount"
python3 -B -m unwind find "$history" "attendance" --current
python3 -B -m unwind heads "$history"
python3 -B -m unwind preview "$history" "EVENT_ID" --fix 45
```

The final command substitutes 45 at a specific current or historical input. If a later literal replaced it, its earlier readers can still change. A protected field stays at the owner’s chosen value. A protected calculation becomes a fixed input to dependent computations in that repair. A phrase such as “keep the pistachio cake” can suggest a protected field. Ambiguous matches must be checked. Directly selecting a different result starts a new request.

For more control pass `--request request.json` to `preview`. These JSON snippets illustrate different request types. Use actual IDs returned by your journal.

```json
{"kind":"fix","event":"s3.0","value":"45","protect":["s8.3"],"infer":false}
```

```json
{"kind":"undo","items":[{"event":"s3.0"},{"event":"s5.1"}]}
```

```json
{"kind":"reverse","id":"RECEIPT_ID"}
```

- `infer` permits optional suggestions for uninstrumented copies or historical patterns. `--no-infer` disables them. A suggestion needs an answer.
- `resolve` maps specific affected current version IDs to manually chosen final values. This is a new assumption. It cannot override a workbook formula.
- `honor` lists IDs of implicated, violated assistant contracts to recalculate from their original rules. Each rule is visible for review.
- `protect` lists current, nonmissing versions to freeze. A single input cannot be both changed and protected.
- `--answers` takes an object mapping a question key to an option index. Use the supplied index, which can differ from the option’s position in a filtered list.
- `--detail` includes the inference model, interventions and future calculation records. Treat it as sensitive.

## Restore a mixed-up column

```sh
python3 -B -m unwind demo "$work/roster" --example roster
python3 -B -m unwind align "$work/roster/history" "Volunteers.csv" Email "Bus pass log.csv" Route Team --partial --follow
```

This preview restores only collision-free, forced owners and named copies. Omit `--partial` to resolve the remaining ambiguity. `--strategy one` compares the lowest guaranteed gain from each available question. `--follow` includes reviewable suggestions in companion files. In a request file, pass their IDs in `exclude` to decline individual edits, or row indices in `skip` to avoid asking about specific people.

These differently named exports can also be paired. Each person and each source address must be unique. An empty trusted clue contributes no evidence.

```sh
python3 -B -m unwind align "$history" List.csv Email Runs.csv Route \
  --owner-key Person --index-key "Contact address" --anchor-map '{"Route":"Run"}'
```

## Compare flexibility with questions

`consider` accepts a correction request and a separate `unwind.flex/1` agreement. The agreement below belongs to the unchanged `kits` example. Inspect the observed IDs using `heads` before using an agreement in a different journal.

```json
{
  "schema": "unwind.flex/1",
  "levers": [
    {"event":"s2.1","options":[{"value":"1","cost":1},{"value":"2","cost":2},{"value":"3","cost":3}]}
  ],
  "limits": [{"event":"s5.1","atMost":116}],
  "questions": 4,
  "unavailable": []
}
```

```sh
python3 -B -m unwind demo "$work/art" --example kits
python3 -B -m unwind heads "$work/art/history"
python3 -B -m unwind consider "$work/art/history" examples/art-request.json examples/art-flex.json
```

The no-question option adds two teacher kits. With one answer the maximum extra allocation falls to zero. Each option has a cost, a question budget and a decision tree. Each question branch uses the original option index. A leaf identifies an action and the exact projected changes. A leaf with no changes requires no write. The output is planning advice. Preview the specific `noQuestion` request separately to obtain an approval. A limit cannot turn an unknown fact into evidence.

## A cooperating assistant

The preferred connection shares a small, read-only observation. The receiving assistant can still send data to its own provider. Check the destination before sharing. Never give an untrusted assistant a shell, a writable folder or access to the journal on the strength of this protocol alone.

1. In the Mac app choose **Find a mistake**, **Review an assistant’s proposal**, then **Choose fields for an assistant**. Include each intended input and destination. Save outside the tracked folder. Alternatively run the two CLI commands below.
2. Give a trusted client the `mcp` command with this one snapshot as its argument. The server opens the file once and exposes two tools. It has no live workspace parameter, write tool or outbound transport.
3. Have the assistant call `unwind_observe` and then `unwind_draft`. Copy the resulting JSON object to the app’s proposal dialog.
4. Inspect held groups, original values and recalculated values. Choose groups and approve the exact plan separately. Use a new task key for any intentionally omitted work that needs its own proposal.

```sh
python3 -B -m unwind heads "$history"
python3 -B -m unwind share "$history" "$work/selected.json" "INPUT_VERSION" "DESTINATION_VERSION"
python3 -B -m unwind mcp "$work/selected.json"
```

The last command is a standard-input server for an MCP client. It waits for newline-delimited requests. Bind it in a client with an absolute executable and snapshot path. The example below assumes the installed wheel.

```json
{
  "mcpServers": {
    "unwind": {
      "command": "/absolute/path/to/unwind",
      "args": ["mcp", "/absolute/path/to/selected.json"]
    }
  }
}
```

Example arguments for `unwind_draft` after observing a numeric count `s3.0` and a text destination `s2.0` follow. A group is the smallest set that can be accepted or held together. An omitted group name means `together`.

```json
{
  "actor":"Supplies planner",
  "key":"hydration.1",
  "writes":[{
    "target":"s2.0",
    "expr":{"op":"concat","args":[{"op":"text","args":[{"op":"times","args":[{"ref":"s3.0"},2]}]}," bottles"]},
    "group":"supplies"
  }]
}
```

A draft returns `unwind.proposal/1` with the selected workspace, observed journal head, key, actor and writes including the originally calculated `proposed` values. A write can also specify a Boolean `when` expression that must hold both then and now. If the count has changed from 84 to 48, the review shows 168 bottles becoming 96. If a person edited the destination, the group is held. If the expression agrees with the current value but adds a rule, the review calls out the new dependency. A proposal with only unchanged values cannot authorize a document write.

For CLI review, supply `{"kind":"proposal","packet":...,"defer":[]}` as the request, replacing the ellipsis with the actual returned object. The proposal format does not authenticate an author. A literal supplied by the assistant is an assertion of independence. Review it closely.

The compatibility tests exercise a real [Python MCP client](../research/agent_roundtrip.py) using the [2025-11-25 handshake](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle). Separate protocol tests exercise the [2026-07-28 discovery](https://modelcontextprotocol.io/specification/2026-07-28/server/discover) and [tool calls](https://modelcontextprotocol.io/specification/2026-07-28/server/tools). Full conformance across clients is untested.

## Recorded operations and synchronized changes

For a trusted local integration, `observe` returns every available field, exact version IDs, the workspace identifier and the journal head. A cooperating writer can save files, then supply `capture --evidence evidence.json` with schema `unwind.evidence/1`, the observed head, workspace, `reads` and `writes`. Each write names `path`, `field`, a pure `expr` and optionally `observed`. Include all reads and observed results. A declared rule under `contracts` adds a checked expected result and a human-readable basis. This after-the-fact interface records activity. It cannot prevent an external writer from acting.

The scalar language uses literal strings, integers, Booleans, null, `{"ref":"version"}`, `{"var":"choice"}` and `{"op":"name","args":[...]}`. Allowed operations cover Boolean selection, equality and thresholds, integer arithmetic, whole-pack rounding, text and number conversion, concatenation, date shifting, limited text transfer and opaque actions. See [the evaluator](../unwind/causal.py) and [its independent checker](../verify_receipt.py). No command strings, model calls or scripts run during replay.

For synchronized actions, supply `unwind.replicas/1` with explicit predecessor action IDs, per-version reads and observed current fields. The [pier example](../unwind/data/harbor.json) is a complete packet.

```sh
python3 -B -m unwind reconcile unwind/data/harbor.json --interventions '{"typo":"Pier 12"}'
```

Use `init --replicas packet.json` with matching current files to attach a packet to a new journal. The model requires one consistent atomic action order across fields.

## External effects

A trusted gateway can use `outside HISTORY SPEC` to review an operation, then `outside HISTORY SPEC --approve FINGERPRINT` to record a reservation **before** any provider call. The specification has exactly six members. Supply the observed `head`, stable business `key`, `label`, `destination`, exact `payload` and a list of version IDs in `reads`. Never derive the key solely from model wording or an attempt number.

Only a fresh issued reservation should allow the gateway to dispatch. A lost acknowledgment leaves the key consumed. Use `effects HISTORY` to inspect it, check the actual provider, then record a verified outcome with `confirm HISTORY KEY RESERVATION_ID STATUS REFERENCE`. Valid statuses are `confirmed`, `sent`, `rejected` and `canceled`. A local reversal does not reopen the key.

There is no provider adapter or exactly-once network guarantee. A copied or rolled-back journal, a different key, or a gateway that ignores the protocol can defeat duplicate suppression. The application never dispatches a message, booking or payment.
