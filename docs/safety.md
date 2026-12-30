# Before you use UNWIND

Start with an example. Then try a **separate local copy** of a small work folder. Keep your existing backup. Save and close editors before previewing and applying a change. Avoid folders in active sync. Other applications can read, rewrite or transmit files independently.

## What changes

1. Connecting a folder copies supported files and their parsed fields into a separate history. Connecting does not change source documents. Compare mode also stores matching earlier documents. A quote receipt may include entire older versions that support a proposed repair. In a folder with numbered copies, all supported siblings are part of the history. Only unnumbered current files can be changed by a quote plan. Other recovery tools can still select historical files explicitly. Git mode reads first-parent commits for supported files still present, without checkout or network fetch.
2. Search, questions and previews read the journal and check the current files. An optional watcher saves changes while UNWIND is open. It polls every 15 seconds, pauses during review, and can miss intermediate states.
3. Every proposed file edit is prepared in memory and parsed again. The preview includes the field changes, uncertainties, applicable limits, skipped mentions, worksheet cache updates and outside effects known to the selected model. It cannot discover every downstream event. Review each file before continuing.
4. Applying requires a new comparison of the proposal, recorded history and file digests. The Mac app shows a native confirmation in addition to the preview. The CLI requires the full matching approval digest. An agent with unrestricted write access can bypass the workflow. Keep approval under the owner’s control.
5. UNWIND verifies stored originals and proposed bytes before recording its intent. It exchanges files one at a time using a stage in the selected directory, checks the displaced original and reads the live version back. A commit records the result. **A multi-file update can be visible in parts.** This is not a single filesystem transaction across applications.

## Interrupted writes

On reopening the folder, check the pending recovery first. The CLI equivalent is `python3 -B -m unwind status HISTORY`. Do not delete, rename or edit temporary copies. The program compares the live and staged bytes to both authorized versions. Each possible next action has a new digest that covers the state inspected and the remaining changes.

| Choice | Consequence |
| --- | --- |
| Finish | Apply only missing changes if everything else still agrees. |
| Reverse this attempt | Put the earlier version back only where the change landed. |
| Save unexpected copies | Preserve unexpected stage contents under new readable names ending in `.recovered`. Inspect these files separately. This step does not finish or cancel the repair. |
| Keep the current files | When an intervening edit conflicts, record the live branch without overwriting it. This ends the earlier attempt incomplete. |

Use `resolve HISTORY ID ACTION --approve CURRENT_ACTION_DIGEST` for one of `finish`, `reverse`, `preserve` or `accept` offered in the current status. Inspect again after each step. A missing, unreadable or unsafe file can prevent all four actions. Preserve the history and files together until the problem is understood. If the latest record is already a commit, review its receipt before attempting any further change.

The interruption tests kill running processes, including mid-write. They do not simulate a failed drive or guarantee survival of every power interruption. Permission, identity and digest checks reduce accidental races. A writer with an open file descriptor, a syncing provider or a malicious process can still race an exchange. Changing an inode can affect other applications. Reversal aims to restore file contents, with current file permissions retained where supported. It does not restore inode numbers, timestamps, every platform attribute or an external service.

## Scope and supported records

The top level of one folder is eligible. The writer expects ordinary, owner-controlled regular files. Symlinks, hard links, locked documents, special file flags and unsupported formats can block a change. Hidden entries and unrelated extensions are ignored. The engine limits a folder to 100 supported documents, 8 MiB per file, 40 MiB total, 6,000 fields per document and 12,000 fields per folder. Limits also apply to history, expressions and search complexity. Once a file is tracked, an unreadable replacement can block capture. Keep a separate copy of an unfamiliar export.

| Format | Editable unit and limits |
| --- | --- |
| Markdown and text | A uniquely named line or a physical line. Reflowing or reordering anonymous lines can change identity. |
| JSON | Non-null scalar strings, Booleans and exact bounded integers. Nested keys use JSON Pointer escaping. Arrays use position. No automatic structural merge. |
| CSV | Simple UTF-8 comma-separated records with distinct headers. No multiline cells or inserted formulas. A recognized unique name or ID can anchor a row. Otherwise the displayed record number is positional. Column matching separately checks the keys and clue pairs you choose. |
| Email | Plain UTF-8 drafts marked `X-Unsent: 1` and minimal local compositions with To and Subject. Without the marker, only optional MIME version, plain content type and 7-bit or 8-bit encoding headers are allowed. The preview discloses unknown delivery status. Only the local subject and body can change. No sending or mailbox access. |
| Calendar | Supported properties of local iCalendar events identified by UID. Shared, recurring and complex invitations are outside scope. Edits do not rebook services. |
| Word | Simple nonempty text runs in the main document. Tracked edits and embedded fields may cause rejection. A run is smaller than a paragraph. |
| Excel | Bounded decimal and integer numbers, selected inline strings and a narrow subset of same-sheet formulas. Simple shared strings can supply labels in the quote comparison. Shared strings cannot be written. Charts, macros, external data, arbitrary formulas and cross-sheet logic are outside the model. |

Worksheet calculations include addition, subtraction, multiplication, exact bounded division, simple parentheses, percentages, `ROUND(expression,2)`, a vertical `SUM` over at most 128 present numeric cells, and `ROUNDUP(cell/positive_integer,0)`. Only plain numeric cells with at most eight decimal places and bounded precision are supported. Repeating quotients and arbitrary spreadsheet floating-point behavior are outside this subset. UNWIND keeps formulas in place, checks stored numeric results, and can populate empty result slots on a changed dependency path. A conflicting stored total, unknown function, missing referenced value or circular calculation stops intake. Unsupported parts can remain invisible. Numeric formats such as dates, currencies and identifiers can give numbers a meaning beyond the stored number. Confirm the interpretation in the originating app.

## How private is it?

- The engine does not require network access. The app loads bundled resources and communicates with its child through pipes. Other software may sync, back up or inspect the selected folder or history.
- App histories are under `~/Library/Application Support/UNWIND/Workspaces`. Each command-line history lives at the path you choose. History has no automatic expiration. The app can show its storage in Finder. Before moving or removing a history make sure there is no pending repair. Removing the only journal loses reversal evidence and consumed operation keys.
- New personal Mac histories offer a password. A protected history encrypts entry and object contents using [CryptoKit AES-GCM](https://developer.apple.com/documentation/cryptokit/aes/gcm) and derives a key from a random salt with PBKDF2-HMAC-SHA256, 600,000 iterations. See [Vault.swift](../mac/Vault.swift), [the storage wrapper](../unwind/vault.py) and [OWASP’s password derivation guidance](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html). No password recovery or external key escrow is implemented. Use a strong, unique password.
- The app retains the password in process memory while unlocked. Explicit lock, switching workspaces or quitting drops the active unlock. The design does not guarantee erasure of every temporary in memory. Filesystem metadata, sizes, counts, access patterns, registration tokens and the existence of a protected history can remain visible.
- Examples and ordinary CLI histories use readable owner-only storage. Password protection of a history does not encrypt the working files, their exchange stages, Git metadata, visible retained copies or exports. An exported receipt can contain entire source documents and a history of field values, including unrelated content in those documents.
- A selected assistant snapshot contains the chosen filenames, field addresses, values, version IDs and journal identifiers. The MCP server has two read-only tools. This is a capability of that interface. The assistant running it may have separate permissions and may transmit its inputs. Only share with a trusted system.
- New receipts use a workspace identifier and the selected folder’s name for scope. Parent directories are omitted from this display field. Arbitrary file contents and user labels can still contain identifying information.

## Evidence and consent

The independent reader checks observed values, bounded replay, recorded decisions, field changes, preserved claims, relevant matching evidence, file hashes and the transition from prepare to commit. It compares normalized unedited content. It does not independently derive every inferred link or prove that an operation actually happened, that a person authorized it, that an agent was honest or that an exported history was complete. A fingerprint stored with the data can be replaced alongside it. Retain the completion digest independently to check for substitution. Verification can stop on a receipt over the checker’s size or enumeration limits.

When you revise an order, the comparison can include documents saved between decisions. A full receipt may contain an earlier chain of approvals and their supporting documents. Save it only in a private location. If new edits are present when you use a receipt, the app lists the changes before offering to save them. The capture is bound to the listed files and history head. A mismatch requires another review. An earlier report is historical evidence. A new predicted value is conditional on the writer’s rule.

An absent outside-effect entry means **no effect was recorded**, which cannot establish that nothing happened. A provider confirmation must come from that provider. There is no recall or automatic compensation. A user who already sent a message may still need to contact its recipient.
