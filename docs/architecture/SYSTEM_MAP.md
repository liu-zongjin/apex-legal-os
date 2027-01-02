# APEX System Map

## Windows workspace entry

The Windows source download packages `scripts/windows/graphical-setup.wsf` as
the only top-level file, `安装 Stella.wsf`. Windows Script Host starts a WinForms
window before checking for Python. The form owns the single-instance lock.
The isolated Python worker accepts only state-specific button commands on stdin.
It sends user-facing progress on stdout and keeps the same install on retry.
Only the final wait for a new browser session can be stopped. System installers
and security prompts remain under Windows control.

## Judicial SMS delivery

`backend/phone_sms_gateway.py` handles the dedicated HTTPS LAN path under
`/phone-sms`. Its ticket and credential are distinct from ordinary device
access. `backend/phone_sms.py` commits pending messages and idempotent receipts
in the judicial database. A same-origin case manager can request the
desktop settings panel with `apex:open-phone-sms` version 1. This navigation
does not enable a device. The browser keeps an encrypted outbox until a
matching receipt. The automatic invitation pins the local IPv4 address and
certificate for the Android client in `phone-companion/`. An eligible installer
and explicit permission are required for new SMS events. A Wi-Fi constrained
job can request expedited scheduling and fall back to a regular job.
The Android installer in the private desktop is an optional fixed artifact.
`backend/phone_android.py` pins the exact signed APK bytes. A desktop-only
action stages one explicit APK inside a temporary ZIP and opens the system
Bluetooth file chooser. The user selects the receiving phone. Opening the
chooser neither starts the LAN listener nor confirms transfer or installation.
USB transfer uses the original APK. Neither path requires a browser certificate.
An optional explicit request opens a two-minute read-only HTTPS download on the existing LAN
listener, separate from the native SMS invitation. While paused, its listener
cannot accept previous grants or enable sync. Refresh, close, network change
or explicit pairing invalidates the installation URL. If the browser cannot
authenticate the desktop, save the verified file locally and use USB instead.
No grant, SMS contents or workspace identity is embedded in the package.
Android 0.4 requests RECEIVE_SMS before camera access and pairing. A denial can
be retried inside the assistant. The receiver remains inactive until the user
confirms the pinned desktop. It screens new messages using judicial inbox text scores, with
no sender trust bonus. Only an automatic native grant accepts `auto_content`;
the desktop rescans the original. A separate opt-in enables local InboxJob
checks with READ_SMS. Only explicitly chosen history ranges precede opt-in.
The encrypted outbox reconciles broadcast and inbox observations before
delivery. The progress cursor advances after durable capture. Local row IDs
and matching digests never accompany the notice. Older pairings require
phone confirmation of the new scope. Old sealed events keep their wire IDs.
The standalone iOS application is on hold. Mac users can open Messages setup
without pairing. An explicit local download serves a fixed Apple-verified
shortcut over a two-minute ticket. The automatic and repair QR codes open
a local HTML page. Only its exact path plus the .shortcut suffix serves the
verified file. Both paths share the same expiry and origin. Prefer the local
name when available. Switching to the current address replaces the ticket.
The page and attachment GET flags indicate requests only, never installation,
pairing or delivery. Ordinary download tickets only accept GET/HEAD, even
with existing grants. In an isolated development run with
STELLA_RUN_IPHONE_PROBE=1 only, a separate script-free test ticket
also accepts one fixed POST payload on that exact HTTPS URL from a local
non-browser client. It echoes the test nonce and marks the in-memory ticket
only. Downloads cannot mark it. The probe cannot enable sync, issue grants,
send notices, or open the SSH listener. The iOS 27 device rejected the
local self-signed certificate. Both the diagnostic download and ticket
are disabled by default. A test receipt does not prove device identity.
The previous notification-only template remains available for old clients.

Mac setup defaults to Messages. The user explicitly enables the existing
schedule when ready. Opening the guide neither pairs a phone nor scans messages.
For direct delivery, the visible guide alone requests the desktop-only
`GET /api/case-manager/judicial-messages/setup/iphone-switches`. SQLite checks
the seven literals against at most 200 recent active non-phone inbox entries.
Only counts and the smallest set of matching row positions leave the endpoint.
An unmatched entry suppresses subset recommendations. A match describes
historical text only and cannot establish delivery, lock state or future coverage.

The iOS 27 workflow groups seven literal Message Contains triggers before
one optional 10:00 retry. Every accepted body must match at least one hint,
but no hint authorizes storage or delivery on its own. An absent condition
fails native export. An explicit empty string can export but has no proven
match-all semantics on an iPhone. Repeated rows can drop terms.
Mac export does not verify iPhone automation enablement or locked delivery.
The notification trigger provides a preview and a contact, with no guaranteed
original sender handle or complete body. Do not substitute either for Message
input. The desktop switch diagram is guidance only, never inferred state.
A foreground check and a fresh message share one SSH action. CHECK-CONTENT-3
confirms support for the LIVE and BACKLOG envelopes on an automatic grant.
LIVE carries CONTENT only. BACKLOG wraps the original pending CONTENT or
NOTICE, without changing the stored file, event ID or normalized digest.
Only a new committed inbox row advances that route's arrival time. The row
retains its original manual-iphone-shortcut or manual-iphone-shortcut-retry service on
replay. The manual- prefix preserves manual review and forbids guessing a
year for undated notices. Neither Mac Messages imports nor checks are iPhone arrivals.
The v2 TRIAL protocol remains isolated for old clients. The main workflow
and onboarding no longer generate or prompt for synthetic messages.
The phone screens the body before file access, again on retry,
and the desktop enforces the shared auto_content policy. Both ends guard
against common location and parcel coincidences in personal messages. A new CONTENT event
requires a saved CHECK-CONTENT, CHECK-CONTENT-2 or CHECK-CONTENT-3 from the automatic SMS device. Ordinary CHECK
does not expand an old connection. Legacy NOTICE retains the 12368 filter and
its original receipt identity. Only a device-local folder is eligible. See docs/PHONE_SMS.md
for pending file and trust limitations. The outbound built-in SSH action talks
to a dedicated AsyncSSH listener on the selected LAN interface (18869). No OS
accounts, process launches, shell, forwarding or shared directories. The
invitation is one-use and distinct from HTTPS grants. Enrollment and readback
of the device-specific credential precede a verified CHECK. The desktop can
resume a pending attempt after the QR has been consumed. Its non-secret attempt
and host key fingerprint disappear from the pending view once the first CHECK
is saved. A failed first save never returns READY. A subsequent connection
check watches only that device for a newer confirmation time. Scoped closes
match invitation type and attempt. Retrying a failed receiver never enables
paused sync or issues a ticket. Transient address or port conflicts retry on
the existing network watcher with capped backoff while access is still valid.
The scanner-capable workflow has its own name and on-device profile. Removing
a shortcut does not guarantee removal of a previous file. Its download page
offers a constant run link that only requests the camera and a separate
open-shortcut link that only names the editor target. Neither contains
a host address, credentials, device ID or grant. Only an explicit desktop action
issues the separate S27 code. The scanner ignores all saved endpoints and
credentials, verifies the returned host and unchanged profile, reads back
the new value and confirms that same attempt. It never processes the outbox.
Messages cannot launch pairing. Time retries use only the new profile.
In the Shortcuts app a user may explicitly choose to check a saved connection.
Only that choice can copy a still-valid legacy grant after a successful check.
The generic workflow is signed by Apple before local distribution. Pairing
and delivery stay on the LAN. Older clients retain their separately pinned
repair file. Queued items belong to their original device.
On a paired phone CHECK precedes any outbox access and cannot prove
delivery. A filtered new event is saved locally before its first send, ahead
of backlog enumeration. Only a matching device and event receipt permits
removal. Missing local file access can still delay a locked device. All deliveries
use the SMS channel lock, authorization lifetime, idempotent commit and refresh.
Pause, loss of the address and final revocation close the dedicated listener.

The compatibility iPhone adapter runs inside Scriptable. A second 120-second invitation
binds a handset public key to the local workspace. The handset pins the
desktop public key from this QR. Each direction uses an authenticated NaCl box,
including initial enrollment and a separate check tied to the pairing attempt.
The Scriptable request to the private IPv4 HTTPS listener allows a self-issued
certificate for this request only and rejects redirects. Neither TLS nor the
network address authenticates this endpoint. Only sealed messages and public
keys are sent. The receiver key stays in the private listener directory, with
DPAPI on Windows. No iPhone grant is usable as an Android, browser or
workspace credential. The phone stores pending ciphertext in its local library,
checks each returned nonce, workspace, device, event and receipt before removal,
and retries on subsequent events and a user-selected daily automation. Unknown
senders cannot be inferred from text. Original receipt time remains unknown
when unavailable. The separate Files experiment uses synthetic samples only.
Only the desktop receives the content-free
`judicial` invalidation on the existing changes stream. The case frame
coalesces arrivals while preserving edits, with a one-minute fallback.
No production relay is connected. See [phone notices](../PHONE_SMS.md).

## Reader passage questions (2026-12-20)

The reader shares one sidebar between notes and passage questions. Both the
selection toolbar and context menu capture text and an anchor before focus moves.
`article_question_routes.py` owns `/api/articles/{article_id}/questions`.
POST verifies the passage against the current article and reads up to 1,200
characters on either side. A follow-up takes a thread ID and uses the last three
completed turns from that article and thread. GET lists threads or reads a
thread by ID with an optional `before` cursor. DELETE removes one thread.

`article_questions.py` uses the chosen model, preferring fast mode and supported
native web tools. For other endpoints the optional public search receives only
known topic terms and article numbers. Responses distinguish provider sources,
supplemental search results, disabled search and missing evidence. A completed
pair is written only if the article and thread still match. Migration 34 links
`article_questions` to the article and its existing trash recovery flow.
General chat history, conversation memory, notes and browser storage do not
receive these turns. The existing `/api/ask-article` keeps its own scope.

## Single-article answers (2026-12-24)

`/api/ask-article` supplies ordered, compact paragraph references within
the article budget before considering ranked retrieval. For longer texts,
a ranked hit on a numbered list can bring its lead and siblings into the
selection. Model quotations still require visible text and source verification.
Simple unambiguous list lookups can return the original directly. The local
path checks sequence, boundaries and contiguous source offsets and retains
the lead and each item as separate citations. An incomplete model list can
be replaced with this original only when verified citations identify the
group. The response then carries a warning.

## AI Enhancement question entry points (2026-12-24)

- The front end dispatches through `ai-question-routing.js`. The API retains
  each existing form. Tag, category, domain and author endpoints resolve their
  IDs through `article_ids_for_scope`. They reuse the request plan and run
  locally. Empty selections never expand to the full library.
- Search results and research projects pass their ID allowlists to `/api/ask`.
  Ordinary single-document requests use the reader's paragraph checks.
  Main, scoped and combined knowledge searches share bounded task ranking,
  with scoped subqueries on older SQLite. Whole-set questions read short
  selections in full. Topical library searches can expand only ranked hits.
- Standalone and combined Fada retrieval use `rank_fada_answers`. The standalone
  citation verifier checks the visible record number and original. Combined
  source cards retain their evidence numbers. Per-document coverage warnings
  count distinct cited records and exclude uncited candidates.
- Direct chat and streaming, public case research, case database queries,
  file retrieval and the case hub retain their dedicated adapters. The
  local inventory shortcut matches only a pure count. Mixed MCP contexts
  use `ai_input.fit` and report empty and failed providers separately.
  Single-source drive and exact official lookups retain their native paths.
  No provider or additional material access is granted by task planning.

## AI answer checks, delivery and reconnect (2026-12-20)

Local lookup binds each article number to its title and selected version.
Only complete unambiguous matches can supply a verbatim answer. Knowledge
citations require a match in both the visible excerpt and the source record.
Case comparison checks the asserted facts and the court's reasoning against
the requested proposition. Matching words alone can provide a lead.

`ask_intent.finalize_answer` keeps the entire question and reviews the
answer before generating a download. Consecutive numbered tasks use a local
plan with a six-item check limit. Multi-source comparisons, tables and
calculation answers of at least 240 characters can use the same bounded
consistency check even without a numbered plan. Only predefined issue codes
can supply a review message. Local checks in `ask_calculation_review.py`
compare explicit decimal expressions, dated balances and counterparties.
For multi-step calculations the answer can identify the party, event, date,
conditions, source and equation on each row. Local review follows backward
references within the numbered sequence, checks the inputs of explicit yuan
sums against current excerpts and distinguishes an amount match from proof
of the transaction. Only explicit references can cross a numbering reset.
An unverified result stays pending even if a later formula reuses it.
Incomplete numbered rows count against coverage. Explicit joint credits
can prompt review when a payer allocates the full balance twice across
linked obligations. A complete column of itemized amounts can be checked
against its final total. None of these checks changes the stated amounts.
Selected files share direct citation checks with other file answers.
Conflicts and insufficient support qualify a positive consistency review.
Single Word drafts retain these notices without adding citation markers.
For file answers, the local evidence check flags completion claims when
none of the cited excerpts mention that kind of performance.
An ambiguous allocation or timeline prompts review, never reassignment. No extra
source excerpts are added unless the user requests a second read. Coverage
and consistency results are advisory. For calculations with an explicit
summary-first document request, `ai_artifacts` moves a single concluding
paragraph after the title before review, retaining its references verbatim.
The Word renderer and the file claim
checks share one Markdown table parser. Document text and same-cell claims
are checked before citations are renumbered. Downloads retain the excerpts
and location information available for the cited passages.

A stream that loses its consumer keeps only a registered producer owned
by the same request. The existing progress and result store handles recovery
within the running process. Explicit cancellation still stops the task.
History returns the stored request ID when available. A lost commit response
is reconciled with the next matching conversation version and privacy flags.
Conflicts leave the unsaved answer on the page. No automatic resubmission
or replay after a service restart is implied.

## AI enhancement context and citation reviews (2026-12-19)

AI enhancement owns context preparation for ordinary questions, file Q&A
and the combined route used by the case hub. The actual request selection
constrains optional history before planning and generation. File paths,
subtrees and attachment sessions are compared without filesystem access.
Message origins are frozen when a conversation changes scope. Explicit
contract and instalment references disambiguate remembered statements,
including same-subject corrections. Source exclusions cover the original
message, linked receipts and dependent summaries. Historical records remain
readable. Format preferences may survive material-only questions.

Native case citations can carry evidence roles and an opaque review key.
POST `/api/ai-context/citation-review` resolves the saved message and
citation server-side. Reviews reuse case-scoped user_memories with source
`citation`, existing status, version, source link and deletion controls.
They are excluded from ordinary memory prompts. By default reviews are
local annotations. Opt-in follow-up checks require a live source answer,
the same case, relative path, file digest, locator and a unique occurrence
of the cited text in an already selected span. Only a predefined check is
sent in the system message, tied to the selected batch's source numbers.
File blocks contain no review instructions. Before merging batch notes or
renumbering citations, an attributed echo of an active rule is withdrawn
unless present in a cited original. This literal check also handles adjacent
citations. It cannot verify paraphrases. Free-text notes never enter the
model or the local evidence text.
Ambiguous or changed material, OCR, visual content and derived results
cannot activate a review. The check grants no extra tools or file access.

For a separate, one-turn second read, start the question with `深度复核：`.
Only unambiguous native excerpts behind citations in the current answer
qualify. The request scope holds at most six excerpts of 600 characters.
`ask_intent.finish_task_review` combines them with the existing task coverage
check in one call for answers up to 12,000 characters. The review also
checks the consistency of the conclusion across the answer. The review
uses the selected model once, without failover, with a 20 second timeout.
If both fast and low are supported, low effort is capped at 4,546 output
tokens, unless the request selects fast. Only validated status codes are
retained. Missing support or an unavailable check produces a
warning without replacing the answer. No file is opened for this step.
Ordinary questions do not collect excerpts for a second read.

The smart reader reuses the verified snapshot digest and the chunks made
for the answer when indexing. It still checks original file versions.
On the first pass it can skip another search when all selected short native
texts fit in full and no calculation is indicated. Unread candidates,
long documents, tables and visual pages still use the existing retrieval
budget. File and combined Q&A can extract numbered tasks locally.
When the selection fits the three initial slots, the reader can fill
unused slots with small plain text files matching multiple question terms.
This search needs no OCR or additional model request.
Cross-domain test inputs and live model scoring stay outside the client.

When comparing claims with a final ruling, smart folder reading reserves
positions in the existing first pass for a complaint and judgments from
different instances, within the user's selection. Filenames guide retrieval.
Only the selected passages can support an answer.

File and combined answers share a narrow check before citation numbering.
If a cited appellate disposition affirms a numbered payment item but leaves
the parties implicit, an additional reference can point to the matching
trial order. Both passages must be supplied native text. The order, subject,
amount and named parties must resolve uniquely. Conflicting directions and
unresolved links are flagged. No extra file read or model request is made.
An added reference is disclosed in warnings and uses the same card and
review identity path as the other citations.
Later comparisons can reuse a verified pair only for the same cited
appeal and numbered order. A literal one-sided order can establish the
payer without identifying the recipient. File answers flag apparent
quotations missing from their cited passages for review.

Run `python3 tests/benchmark_ai_context.py --json` with the project
environment. Compare matching suite versions, routes and scenarios.
The offline benchmark separates prompt contents, deterministic checks on
fixed model answers, original citation attribution, text parses and calls.
It does not measure live model quality or billed costs.

## Project rules and evidence checks (2026-12-18)

AI enhancement is the common question entry. Case-hub questions use its
combined route and folder tools. Explicit fact checks also reuse the agent's
term extraction, passage scoring and source diversity in
`case_folder_agent.fact_candidates`, restricted to the workflow's already
verified snapshots and six passages per claim. Durable task orchestration,
original file IDs, the user's selection and OCR consent stay with the
workflow. Material analysis checks pending statements against the same
evidence rules before checkpointing or resuming an unfinished export.
Prior deliveries remain unchanged.

Run `python3 scripts/apex_guard.py rules 类案 方向` from the repository to
find the conditions, counterexamples, implementation symbols and focused
regression tests for a rule. Terms are matched together within one rule.
`impact` lists rules attached directly to the selected files. The registry
check validates these references, while running the named tests checks the
behavior. Entries describe reviewed project decisions. Keep client records
and raw conversations out of them.

For a specific implementation, use
`python3 scripts/apex_guard.py impact --tests-only 'backend/case_workflows.py#save_review'`.
The same selector accepts a full pytest node. `rules --tests-only` accepts
business terms. Both commands print one deduplicated test command and fail
on an empty selection. Python identifiers are checked against syntax trees.
JavaScript identifiers are checked lexically. A valid link does not establish
runtime coverage.

`backend/evidence_semantics.py` checks the role of cited material locally.
It can flag a specific gap but cannot certify that a fact is true. It does
not fetch new evidence or save case knowledge. The following paths differ
in which evidence they can check.

- Direct file, folder, attachment and combined answers check an unambiguous
  single citation at the end of a sentence against the referenced original
  chunk. A clear mismatch replaces the assertion with a review note, keeps
  the reference and clears the old reasoning. Tables, code blocks, multiple
  references, derived rows and marked OCR or vision rows are skipped.
- A draft fact provisionally marked supported is checked against its literal
  quotations in context. Reporting a party's position, promising performance
  or dating a document can leave a claim unproved. A flagged row retains
  its citations and enters the existing inference and lawyer review path.
  Previously saved reviews are unchanged.
- Standalone case research checks proposed facts against their quoted
  contexts before independent review. Both research paths compare the
  original question with the cited court reasoning for a single explicit
  proposition about the same object. They do not infer direction from who
  won. Unrecognized phrases and complex issues still require substantive
  review. Standalone conflicts stay pending. A judgment cited in a withdrawn
  combined comparison remains available for explicit comparison in reports.
  Check the first occurrence used in the report for clipped negation, conditions
  and corrections to quoted lower-court opinions. Distinguish the current
  court's own ruling from its account of other positions.
- Where an obligation or a document date leaves a gap, another event with a
  different unambiguous amount, day or payment role cannot fill it. A total
  across instalments or an ambiguous party mapping requires human review.

### Opt-in reminders for fact reviews

In the fact workbench, the lawyer can enable a reminder when rejecting the
initial classification or requesting changes to a fact with a literal source.
The original task keeps the note, evidence and conditions. The review PUT
records the choice by row in `review_reminders` and its change in the immutable
revision history. Saving from an older client preserves an unchanged choice
and retires one whose opinion changed. Disabling a reminder preserves the
original reviewed work product.

The client indicates potential matches from loaded case history. On expansion
only, GET `/api/case-workflows/cases/{case_id}/tasks/{job_id}/review-reminder/{item_id}`
checks the current revision and the newest earlier reviewed task for that
sentence within the ordinary 100-task history. A later review without consent
or a withdrawal blocks fallback to earlier advice. A unique exact sentence,
matching fact type, initial classification, selected paths and hashes, plus
matching quotations and positions are required. The service verifies the
current originals and case binding before returning an opinion. An expired
match gives a reason without returning its note. Changing the rest of a
draft can change meaning, so the reminder is read-only and never decides
the new review. No separate store, global memory, automatic OCR, model
request or report entry is created by this comparison.

## Manual list ordering (2026-12-27)

`apex-reorder.js` and `apex-reorder.css` serve vertical lists in the task
center, AI strategy editor, case hub, series editor and archive. Each direct
child of a `data-reorder-list` is one row. Its `apex-reorder-grip` button
provides touch and keyboard access. Pointer movement only previews the order.
On drop or keyboard movement the list emits a bubbling `apex:reorder` with the
row element and zero-based `from` and `to` indices. The owning editor updates
the row, restores focus and keeps its existing save and undo behavior.

## Case folder organization and file views (2026-12-31)

The case hub, file manager and extension workspace use `StellaOrganizerEntry.open`.
The active source frame opens `case-organizer.html` as its own case file tab.
The parent checks the source, case and recipient. Reopening the same case,
recipient and draft reuses the page and refreshes its return target. A normal
directory tab remains independent. Outside the workspace the same renderer
owns a browser history entry and suspends the hidden page's keyboard handlers.
`case-file-scroll.js` windows the long lists in the directory, classification
and proposal views. A directory drop confirms a physical move, a proposal drop
edits one draft destination and a classification drop adds only a membership.
Move and copy check destination collisions for the entire batch before writing.
Local routes under `/api/case-manager/cases/{case_id}/organizer` store revisioned
drafts in SQLite. The scanner checks the binding without running folder repair.
Reference roots contribute fixed pattern counts only. The native reader binds
one model configuration and checks optional OCR credentials before each page.
Extension tasks use `organizer-review` and `organizer-start` for a particular
recipient, case, draft revision and manifest. Refinement sends structure only.
Classification separates procedure, document use, filing party, stage and
the two dates. A missing required dimension or a contradictory suggestion
produces a review row at its original path. This row is eligible for authorized
analysis but contributes no disk operation or new index record. Only a current
preview may start analysis or execution. Reclassification preserves explicit
destinations and exclusions and invalidates stale restore points. Confirmed
labels and event dates follow matching file versions on subsequent runs.
Smart native analysis first screens batches of up to 24 authorized names,
then reads unresolved items and approved case references. It scans up to eight leading PDF pages
locally for at most two useful pages, sharing one budget for text and images.
Full reading and structure-only refinement
remain separate. Smart extension tasks request only destination folders.
Stella numbers the approved paths in manifest order, up to 120 per page
with smaller pages for long paths. The agent groups these numbers by
relative folder. Only the server supplies basenames and original IDs.
The server reviews eligible batches before saving the preview. Opening an
older smart extension proposal with outstanding corrections requests a single
revision-checked `review_routes` revision through the existing revise endpoint.
GET stays read-only. The original becomes the restore point, and deliberately
restoring it suppresses an automatic repeat. Optional alternate folders are
display-only until adopted as a manual preview edit. Disk operations require
separate confirmation of the displayed revision.
An explicit cross-check, full reading or a legacy task retains the detailed
protocol with up to 16 files per batch. Read permissions and recorded coverage
remain tied to the authorized file IDs in both modes. Manual changes take
priority over route suggestions. The live task validates and replaces retries by
batch number. Only one complete result with all approved IDs may advance
the draft. Codex can continue in the same thread after a new batch arrives.
Each continuation checks the current grant and draft revision. A missing
batch or a stale authorization cannot create a partial preview.
For new paged tasks the service maps compact task-specific IDs back to
the original IDs after validating membership and uniqueness. A PDF read
can include the same page's image if its text layer contains only a folio.

The disclosed `crosscheck` flag enables local comparison on approved court
analysis only. The input is the active manifest excluding retained and manually
corrected files. A transient index compares the visible regions of embedded
images across the pages of selected evidence books. Printed roles must match
the case, edition and filing stage before a link can supply the filing party.
The index never enters the draft. Page references travel with the proposal,
and only the native call reuses bounded text excerpts across its batches.
Chat compilations, cropped images and continuous sequences of visually similar
scans share the local comparison budget. Their page references and unverified
AI explanations are review aids only. A verified volume label supports lookup
by its filing party independently of who submitted the source file. It cannot
by itself change the source file's classification or proposed destination.
The local reader can open a linked book at a specific PDF page. A local PDF
evidence book may use the full existing 100 MiB cache budget on its own.
An unambiguous matching register and aligned printed pagination allow the
reader to jump from the volume to its item in the register. An attributed
working draft can be found using the preparation filter. This clue neither
identifies who filed the original nor authorizes a move.

Dates on individual chat records and similar exhibits remain timeline entries.
They do not split one evidence packet into different receipt folders. Only an
intact, visible packet offers a group edit. In the organizer, selecting a file
opens `case-organizer-reader.js` without a model call. POST `organizer/preview`
resolves a draft file ID, checks the case binding, revision and original file
on each page and uses the shared attachment renderer for images or plain text.

All three business types can suggest subfolders below the selected filing rule.
Each branch can retain its existing topics and split repeated material groups
independently. A manual destination takes precedence. The preview builds its
tree from all ancestors, including directories without direct files. Searching
a tree or a review list never limits the approved scope. The model can submit
suggestions. A separate local confirmation starts disk I/O.

The operations journal records source identity, parent identities, destination,
digest and phase. Recovery verifies pending changes before resuming. A move
updates live references and the ordered path history. Copies have independent
destinations. A successful operation projects verified file IDs into the file
views. Rebuilding a view reads the journal without running AI or file operations.
Classification edits maintain their own undo history. The local event and
same-origin parent message `apex:organizer-updated` identify the case by
`caseId` (message version 1). Neither carries paths or material permissions.
Embedded pickers retain their existing selection and authorization contracts.

The review starts with every selected file and all its parent folders, including
files remaining in place. Completed records compare file versions at their
expected locations. A whole-case move also reports additional files and
retained directories. Successful completion goes directly to the same case's
file tab. Explicit history requests stay on the record for inspection and undo.
The normal tab uses `organizer/home?brief=true` to restore a completed batch
and remembers the selected view per case and batch. The one-shot request waits
for the binding and directory without persisting paths in the workspace. POST
`organizer/open-folder` resolves the revisioned record and rechecks the
binding and copy identity before opening the directory.
After a fully successful move, cleanup visits only confirmed source ancestors,
deepest first. The batch parent journal records removal intent and removed
directories for exclusive recreation on undo. Existing records require the
explicit confirmed history action `cleanup`. The journal tracks affected
older batches under the same binding. Only an exclusive recreation by undo can
transfer a directory identity, in reverse batch order. Reading or rebuilding
views never cleans directories.

`folder_organizer_facets.py` computes groups for both existing and new records
from saved metadata and this case's registers. It does not open originals.
`links` describes association with a party, while `parties` retains the
filing source. Filename, hearing and archive dates have a separate marker flag.
Folder dates alone never count as receipts. Explicit receipt and submission
labels can be verified against a prior path in the same case's move or copy
journal only for the same file ID and output version. Month-only labels do
not supply a specific date. Edits and undo retain user overrides
without writing inferred associations into the next physical filing plan.

## Shared file picker (2026-12-17)

`frontend/apex-file-picker.js` and its stylesheet provide the row renderer,
static folder tree, keyboard navigation and delegated actions. Use
`ApexFilePicker.row` for lazy trees, search results and Finder columns, and
`ApexFilePicker.tree` for intake sessions with a fixed list of relative paths.
Call `attach` on the list host. Keep paths, labels and details as plain text.
Only application-owned icon and status markup belongs in the HTML slots.

The AI picker submits relative paths, directory prefixes or `__CASE_ROOT__`.
Intake expands a folder to its files. Series case binding accepts one existing
directory. Existing matter links open by binding ID. The case-files picker forwards its existing workflow and archive
messages. Quark uses folder IDs. These callers own their selection state,
eligibility rules and confirmations. Native disk access, the editable file
manager and case lookup retain their existing entry points.

## Case home and startup (2026-12-17)

`/case-manager?tab=home` uses the same per-workspace iframe and restoration
mechanism as the case list. The bare route still opens the list.
`caseManagerContext.pageKey` identifies the current view to the parent.
A new launch reads `legal_kb_launch_workspace` locally (knowledge by default,
or case), reuses an idle case home or opens a separate one, and keeps existing
tabs. Explicit navigation and reloads retain their own targets.
The existing `return_home` action resolves the current launch preference at
invocation time. The empty tab strip and the online knowledge workbench
reuse the most recently viewed available case home. Case details, open
drawers and dialogs prevent reuse. Explicit new workspaces stay independent.
Activating a tab group by click, Enter or Space
selects its only open page directly. With two or more pages it opens the
group overview. Hover, the chevron, the narrow-screen count and ArrowDown
still open the page list.
The global shortcut still shows all categories.
The host uses the existing `data-tab-type="case_manager"`
attribute for navigation styles shared across views. `case-home-page` identifies
home for reminders and keeps its iframe at the final width during automatic
desktop sidebar collapse on entry.
Before restoration the host reads the optional IndexedDB overrides in
`stella-local-workspace/workspace`. Launch target, delay, ready switch, keyboard shortcuts and
the tab snapshot normally use localStorage. Once a key overflows, its
IndexedDB copy takes priority on subsequent launches. The current window
still checks sessionStorage first for its own tab snapshot.
Article tabs persist the article ID, return links and tab metadata. The live
article object stays out of both snapshot copies. Legacy snapshots pass through
the same projection on restore. Readers reload by ID using the existing online
and offline adapter. Reading position is flushed before the reader is hidden.
The Mac reader lays out long articles normally on first view. On return, WebKit
can skip offscreen plain paragraphs using their measured block sizes. A change
in paper bounds, viewport or contents invalidates this optimization. The reader
keeps the entire document in place and stores no layout hints inside the HTML
used for formatting, undo or note anchors. Media and tables use normal layout.
The host sends visibility changes to affected frames and replies to each new
same-origin document's ready message even when its frame was reused.

The case home projects the existing offline snapshot and calendar events.
Boot owns the initial session check. A fresh page does not start a second
recovery request on pageshow. On an authenticated first visit without a
snapshot or pending edits, the case list can load alongside the dashboard,
calendar and delivery feeds. Cached startup renders the local page once.
Returning to a tab validates its snapshot via ETag. Unsynced edits take
priority. A failed cache write leaves the newer data available online only.
Procedure selection is local to the tab. The searchable menu opens on hover
without moving focus, or via click or keyboard. It validates the case ID,
stage, full case number and court again before applying a choice.
The hand-case list keeps a moving window of 60 rows over the ranked active
cases. The unfiltered list groups series members. The agenda view uses the
existing 30-day event feed across procedures and matches explicit case or
parent series IDs. The lower reminder and contact cards read the same snapshot
as case lookup.
`cm_home_layout_v1` stores three distinct lower card IDs in `order`, the
summary `view` (classic by default, columns or agenda), upper height
percentages for side-by-side and stacked layouts, and the recent agenda
`range` (7, 14 or 30 days, default 7). Resetting the layout preserves the
agenda range. Older preferences keep their
order and sizes. The host and standalone case page share
`workspace-storage.js` and the same per-key IndexedDB fallback described above.
Each completed drag, keyboard change or card selection saves the layout. Cancel writes back
the layout captured at edit start. Feed refreshes preserve the three card
elements so an active drag stays on the same card.
`cm_home_activity_v1` stores up to 240 local tuples of numeric case ID, visit
or edit, and timestamp for up to 60 days of ranking. No query text or contact
data is included. The home projections on `judicial-messages?home=true`,
`court-online/records?home=true`, and `court-online/readings?cache_only=true`
read local records. When the recent readings page is incomplete, opening
a case filters the current account's cached readings by normalized `case_no`
before pagination. The existing unread mail reminder feed adds subject/sender
classification and sends a same-origin `apex:case-mail-updated` version 1
invalidation signal without message data. These previews do not acknowledge
service, fetch attachments, or submit filings.

Case inbox navigation keeps the list filter, query, scroll offsets and row
reference in the originating case page only. Its SMS reader uses the existing
judicial drawer there. For full mail, the host associates the mailbox iframe
with its source tab for the current visit. The reader queues a reminder until
mail configuration loads and checks the folder scope before showing the mail.
`apex:case-inbox-back` version 1 carries no record data. The host verifies
the active same-origin mailbox frame and returns to its source, as it also
does on closing that mailbox tab. The case page restores the list once on
reactivation.

## Workspace loading and verified reuse (2026-12-08)

The homepage starts reminders without waiting for knowledge sidebar counts.
`apex:app-ready` follows workspace setup and, when opening the knowledge
homepage, the initial article list render. Restored work tabs and direct
article links can proceed while the hidden list loads. Sidebar counts finish
independently. Reminder clients can request NDJSON on the existing
route. The first event includes the local deadlines and any matching mailbox
snapshot. The second event replaces only the mail rows. Mail reads coalesce
across callers within the existing cadence and account scope. Plain JSON
clients still receive the aggregate. Mail rows stay out of offline storage.

The source-connected private Mac service starts from the last working code in
`.private/verified-service`. Imports, static files and the backend's existing
freshness check use the same serving directory. Requests still reject stale
or unavailable serving revisions. A separate watcher samples the canonical
worktree. The status API adds `workspace_status` (current, checking or rejected)
and `active_workspace_version` for this installation. The desktop can reconnect
to a healthy serving revision while the next edit is still being checked.

After three seconds of stable edits the launcher copies application code and
resources, excluding profile paths and links. The service interpreter checks
frontend bundles, imports, startup, status, home and shutdown in a disposable
profile. If the tree changes during validation the candidate is discarded.
The launcher waits for active requests, retains its loopback socket across
exec and runs only one live scheduler set. An attempt marker prevents retrying
a failed activation. Only successful startup replaces the active pointer.
Post-drain cleanup and trial startup (after import and database initialization)
each have a 30-second limit. On timeout launchd restarts the last working code.
This changes no database rollback policy. The local shell watches the active
pointer and refreshes only when the verified frontend content changes.
Other installations retain their existing source sampling and launch behavior.
The case browser opts into offline snapshot revalidation with
`X-Stella-Snapshot-Validation`. The server still builds the complete snapshot
under a read transaction and hashes its data without the generation timestamp.
A matching ETag returns 304. The browser retains its IndexedDB record, and
offline edits discard the validator. Ordinary API clients keep the full JSON.
Shell 481 refreshes the relevant scripts and retains offline records.

Completed timelines can preselect same-case materials in the fact-check
composer. The new task checks the timeline revision and original file hashes.
Only verified, native text PDF chunks from the same text-only model and OCR policy
can be reused. Updated input or an incompatible or unavailable cache is handled
by the existing confirmation or original-file parsing path. Increment the
native PDF cache key when native PDF extraction, cleanup or chunking changes.

## User manual navigation (2026-12-15)

The embedded manual uses the same-origin workspace to open existing tabs,
menus and settings sections. Standalone links use `/?manual=<key>`. The
workspace consumes this parameter once at `apex:app-ready`. Both paths use
the navigation allowlist in `frontend/user-manual-links.js`. The key never
specifies a function, arbitrary URL, record ID or form submission.

## AI and extension settings navigation (2026-12-01)

The extension settings menu is a responsive two-column grid. The localhost-only
AI task center is immediately left of the efficiency menu. Its toolbar,
welcome lesson, manual, shortcut and settings entries reuse one efficiency tab.
Only opening from settings sets a pending settings return. The host accepts the
shared return message only from the active same-origin extension frame, closes
that tab and reopens the extension settings menu. Standalone page
navigation returns through the same menu after the application starts.

## Search engine APIs (2026-12-01)

Settings exposes a dedicated search API manager for Yuanbao, Bocha and Tavily.
The fixed official endpoints use a single provider-selected credential and return
normalized public-web candidates. Credentials and the selected provider are stored
in the ignored owner-only `local_search_engine_config.json`; environment-provided
keys remain read-only. Management routes enforce same-origin and remote-management
policy, return masked keys only, and connection tests use a non-sensitive query.
General public-web retrieval makes at most one search API request per invocation;
failure or no relevant hits is disclosed before the existing fallback engines run.
The explicitly selectable `web` source participates in combined AI answers and
retains searchable source links and provider labels; existing local-only, MCP-only
and public-case isolation remain unchanged. File questions requesting public-web
research reuse the same adapter. Search results are untrusted data; provider raw
responses are not separately cached. Existing answer history can store citations
and generated text, and provider-specific retention terms remain applicable.
The AI composer anchors its search-provider menu to the existing web-search
control. Selection updates the shared default and each combined question freezes
the chosen provider at submission, so concurrent conversations cannot change an
in-flight request. Usage reads use fixed provider endpoints and the existing
management access checks; successful responses are cached for five minutes and
failures for one minute. Tavily displays the remaining plan or key credits as
approximate basic-search counts, Bocha reports its CNY balance without inventing
search counts, and Yuanbao links to its console rather than guessing free quota.

## Court and arbitration selector (2026-11-29)

The shared selector reads the existing court-directory hierarchy and a source-dated
static arbitration catalog, with prior local choices and explicitly added names.
The catalog is a partial compilation; historical entries are marked for checking.
Case intake, ordinary and series cases, contract and document tools reuse the same
selector. Automated filing limits it to courts and still resolves official codes
separately. Forms retain their existing text and save contracts. The shell caches
the selector and arbitration catalog, not user-specific court-directory responses.

The directory list scopes a selected court to its subtree and paginates people
and department contacts together. The desktop page requests the default visible
statuses and can include history. Single-field write routes remain available.
The person and department PUT routes apply a detail dialog's changes and audit
records in one transaction. Case sources are collected through the explicit
sync action. Public imports validate edited preview rows before committing.
Search discovery reports provider verification and unreadable responses separately
from an empty result and offers the original search page.

Managed macOS and Windows source clients check the explicitly promoted
`stella-stable` Git ref at most once per 24 hours while active; users confirm
installation. A shared object cache incrementally prepares an isolated checkout
and rejects non-descendant revisions. Candidate startup is tested against a
disposable profile. The macOS updater serializes updates with a separate lock
while fetching, building and testing the candidate. It acquires the live
profile lock for backup and switching, and rechecks the installed app's identity
at that point. The browser liveness check covers legacy and per-account
profiles. Mac backups preserve only recognized browser links without following
them. macOS atomically swaps bundles; Windows
replaces verified shortcuts, then privately starts, stops and restarts the new
service against the real profile before comparing database records, attachments
and settings. Successful Windows checks permit audited cleanup of identified
transaction artifacts; modified, referenced or unknown sources remain. Windows
manual updates can explicitly select main while in-app updates remain stable-only.
Browser mode exposes a loopback-only, same-origin, per-session-token bridge and a
separate update window. Database rollback after migration is explicit.
On macOS, builds and the client use the same local Git check. The menu runs
the copy bundled in the app. The source must have its own Git metadata, an
exact root match, a commit and a clean working tree. If only the pointer of
a managed worktree is missing, a unique back-reference in its private cache
can establish identity without modifying the original directory. Recovery
never falls back to a parent repository or a previous runtime version marker.
An explicit Mac repair can rebuild an absent .git from a bundled commit
and file list, or from a catalog of public commits for older installations.
Only one matching tree is allowed. Verify modes, bytes, commit, index and
clean status before exclusive attachment. Background checks never write it.
Both updaters stage detached checkouts with independent Git objects. The
Mac installer also isolates a newly staged worktree from a legacy updater
before creating its environment. Only a fresh, verified candidate qualifies.
The Mac menu and helper compare the recorded build commit against local HEAD.
Windows validates the source root and unchanged commit before installing or
switching shortcuts. A managed installation saves a checkout-specific receipt
in its virtual environment with the original commit, Git tree listing, line
ending policy and a digest of checked-out bytes. If .git is absent, an
authenticated status check may offer repair. A separate same-origin POST
confirms that revision, revalidates the desktop shortcut and uses the shared
offline rebuild in scripts/macos/source_repair.py. It never requests a stop
or authorizes an update. The browser checks stable again after repair.
Both updaters can skip releases after checking ancestry.
On macOS the updater passes the existing virtual environment's base Python to
the candidate, even when Finder supplies a minimal PATH; initial source checks
also validate Python 3.12 in common user and system installation locations.
Both platforms run `scripts/python_dependency_locks.py` with the selected
interpreter to verify 64-bit CPython 3.12 and the checkout's actual virtual
environment. The application and candidate launchers repeat the check before
opening the profile database. Optimized Python runs the same checks. Source
verification also exercises drafting, saving, reopening and revising a document.
Mac Git fetches report progress and bounded retries, using a per-command
HTTP/1.1 fallback without changing the user's proxy or Git configuration.
Both source installers use the same pip runner. Completed downloads can be
reused from the pip cache. Fresh locked installs prepare a hash-verified pip
with in-process download resumption when needed. Transport errors receive
bounded retries. Dependency conflicts and hash failures stop immediately.

Windows manual and browser source updates expose a separate flushed download
progress log, bounded network retries and a configurable deadline. A locked
shared Git cache is preserved while an independent recovery cache is used;
post-verification cleanup refuses caches while Git processes exist. Explicit
manual adoption and disposable bootstrap cleanup require verified identity,
unchanged source and no known references, with auditable size totals.

## Case folder move and rename recovery (2026-12-20)

The binding stores a private native_locator in local SQLite, captured at bind
time or on verification of a still-accessible legacy binding. It never enters
the binding API or creates marker files. A missing folder can be located across
parents on macOS via a CoreFoundation bookmark (no UI or volume mounting) and
on Windows via OpenFileById on the stored volume GUID. Only the OS may supply
a cross-parent target. Verify the device, file ID, stable volume and birth time,
then recheck the target and original binding under the write lock before updating
the binding, native reference and owned archive paths together. A moved directory
in the trash, an occupied original path or an identity conflict blocks automatic
recovery. The bounded direct-sibling search still covers same-parent renames
with a unique identity and a complete scan, including legacy rows without a
native reference. Name similarity requires explicit confirmation. A persistent single-use notice survives
background verification until the case panel displays it. Ordinary and series
child panels share the behavior, and relative file indexes remain intact.
The case hub also uses the same binding and verified recovery endpoints when
its current folder is unavailable, including a local picker and path fallback.

On macOS, an accessible original under the current local home volume can have
a new volume UUID and inode after a full home migration. In that case
`case_folder_migration.py` checks ownership, access, canonical path, original
bookmark resolution and exact birth time. It checks a bounded sample of small
local archives against saved digests. A conflicting sample excludes the folder.
Without a sample, the same volume transition must also be verified for an
independent directory with a different creation time. Each directory and
database row is rechecked in one transaction before replacing native identities.
Paths, original binding dates and file records are retained. The private
`case_manager_folder_migrations` table links the old and new identities only
for saved draft verification. Explicit rebinding or a path change clears this
link. Task authorizations do not follow the migration. An occupied original
path never triggers suggestions based only on name similarity.

## Windows source browser launcher (2026-11-27)

Quick installation provisions Git and Python, prepares the per-checkout
environment, and creates a browser shortcut. The standalone service shares the
native source profile and its lifecycle lock. It opens the fixed loopback
workspace after Uvicorn reports readiness and retains the existing revision
backup. Browser updates reuse staged source validation, back up the profile,
and switch only their own shortcut after an anonymous-profile check. Cleanup also
requires real-profile verification and a successful restart. Chromium for court
automation is installed separately. The public Windows offering is browser-based;
the retired native client is not part of routine build or acceptance checks.

## First civil filing through Court Online Service (2026-11-27)

The filing workspace also has a separate application-for-enforcement review
path. It namespaces execution tasks by filing type and source folder, retains
legacy tasks as civil first instance, and recognizes selected execution materials
with the configured filing model. When that model supports images, scanned pages,
including raster pages with a searchable overlay, are sent directly to that
resolved model. Other readable text pages retain native extraction. During
processing, version-bound previews expose grounded application and basis fields
without overwriting reviewed input or persisting provisional values. Reviewed
execution drafts can be written through an isolated one-click workflow for a
single applicant, lawyer representation and either a civil/commercial court
document or a domestic arbitration award or settlement.
The writer can generate the service-address confirmation using the account's
saved address and signature. A read-only post-write review verifies the exact
draft under the original account and reports discrepancies before the lawyer
submits it.

After party read-back, the execution writer fills a missing draft title from
the applicant and respondents and verifies the stored title. A reviewed company
phone or an existing portal company phone takes precedence over the local
default. The local review shows the preset in the input while keeping it distinct
from a reviewed phone number. The execution writer uses the company contact
field identified in the court's party template for both writes and read-back.
Older draft checkpoints without this mapping refresh the template on resume.
The execution workspace can recognize materials, write or resume the draft, and
read it back from one action. The job detail reports material progress during
recognition, and the review form reveals newly filled fields without moving the
outer workspace. Both workflows reveal changed fields in form order, keep each
label and control visible in the center pane, and retain keyboard focus.
Reduced motion and inactive pages skip sequential animation.
Civil and execution reviews share workspace chrome and
section navigation styling. Each mode supplies its own destinations. Read-back puts unresolved items first. Payee
details and verified source versions are stored in the existing task snapshot.
Account source files are excluded from uploaded materials. A unique existing
signed court profile can be matched by applicant name and document number plus
any supplied account details. A blank payment contact defaults to the primary
lawyer's mobile for new confirmations. The value stays distinct from an
explicitly entered payment contact. Bank matching removes form captions and
uses the court's directory to resolve the official branch name. If no signed profile exists, complete account data
from a verified payment source or confirmed entry is matched to an exact bank
branch and signed with the active filing account's saved signature. A fee-refund
form supplies an editable account suggestion for the same applicant. A complete
account that needs authorization opens a confirmation in the draft read-back
dialog. Consent applies to the displayed account and continues the same draft.
Profile
creation and applicant attachment are checkpointed separately and reconciled
with the original draft before retrying.
Known payment attachments are read early within the visualization budget.
Vision-enabled recognition uses original page images for scans, including a
payment-only retry. Vision failure reports incomplete recognition. The
text-only configuration uses local OCR and keeps its account values editable.
Payment-only recognition reads selected payment attachments and updates the
original local task without calling the court.
Payment issues identify the source file and the reason it needs review.

The court's public frontend inspected on 2026-12-09 identifies the execution
wizard by `1501_000001-1002`. Its basis editor reads an execution-basis
category and, for applicable categories, an original case number; it also
maintains the issuing institution and basis-document number. The case-information
page has execution reason, request, and multiple execution-target types, with
corresponding amount, conduct, property-rights, movable and immovable fields.
Stella extracts the complete facts-and-reasons section from the selected
application, records its source, and verifies the full reason in the official
draft after the other draft operations. Two successive reads must match.
Recognition separates a formatted or split heading from the text and stops
before the salutation or signature. For one unchanged application PDF with a
completed reading but no located section, recognition and detail recovery can
retry locally within the eight-page OCR limit. Recovery requires both section
boundaries and readable text. The form identifies local OCR and preserves
manual edits. Opening an old task does not save or send its contents.
If the exact portal template reappears on the same editable basis, the writer
can restore the reason once, preserving the latest request and target fields.
The desktop wizard may regenerate the visible text when loading parties even
if the draft still contains the full reason. In the controlled browser,
`court_filing_ocr.py` checks the current account, completed task, court and
draft. It restores only a known template using the tab's own saved `zxyjzw`
and a matching fingerprint of the reason and request. Manual input stops
restoration. This display correction never saves, advances or submits a form.
Text exceeding the portal's limit stays available in local review.
The public frontend invokes `PATCH /api/v3/layy/ysxx` and
`PATCH /api/v3/zxyj` to save parts of that basis. A labelled, unsubmitted test
draft was used to verify creation, basis, party and agent writes, and material
uploads with read-back; synthetic parties and attachments were then removed.
For domestic arbitration, the execution writer matches the current portal's
exact category and uses the institution name and document number directly,
leaving court identifiers and the original case blank. It verifies the issuer
name as well as the category and number on read-back. A generic award title
alone cannot establish a domestic basis. The existing arbitration catalog
corroborates the issuing institution. Legacy inferred categories can be refined
with an identified mainland institution and a matching type of document number.
For court judgments, the execution writer keeps the reviewed original case number locally and
uses the reviewed effective document number for the portal's linked case and
basis fields. Recognition infers the category from the selected effective
document's heading or attributable case number, and rejects ungrounded new
model case numbers. Prior drafts with an unambiguous civil merits number can
recover a blank category. The web workspace and write endpoint share one
field-level preflight. Blocked attempts leave the draft job and run history
unchanged. If an effective document number is absent from the portal's list,
the writer follows the portal's manual-entry path using its court choices and
case-status check. For the same original and effective number, the portal must
confirm its status and effectiveness before manual entry. It reuses the verified court, basis match and template
after restart while those inputs stay unchanged. It reads back the original
draft before resuming, skips matching records and verified attachments, and
retries an interrupted binary transfer from the start of that file. A write
with an uncertain outcome requires a unique read-back or manual verification.
Recognition uses scanned headings and body text to classify unnamed materials.
The execution wizard's property-clue record links each file to respondents
supported by explicit ownership text, a clear operative preservation order,
or an existing manual choice. Scanned property materials use page-level visual
recognition and record unread pages. Job detail projects matching respondents
for the current file version independently of editable selections. The read-back
checks all expected links. Unclassified attachments use an actual, uniquely
matched Other material slot when available. When the draft has no Other slot,
those attachments stay local and do not count as outstanding. The execution
writer reads the court's `dllx` dictionary, fills `委托代理` for lawyers and
verifies that value when creating or updating their records. The lawyer template
also drives nationality, address, and legal-aid mapping. An empty agent address
uses the firm address saved in Stella's settings, and legal aid defaults to no.
Electronic delivery defaults to yes for each agent with no explicit local
choice. The writer and read-back honor an explicit choice for that agent.
The writer stops at the read-back before final submission. Execution recognition
checks individual identity pages and retains complete type and number pairs for
the same person, including older mixed image-and-text travel permit scans. It
keeps a separately printed renewal count out of the certificate number. The writer reads
the portal's current `sfzjlx` options before drafting, resolves exact or known
equivalent labels and uses the configured filing model for remaining ambiguous
labels. The classifier receives type labels and selects from the live options.
Unmatched documents are returned as field-level issues. The selected pair is
recorded for draft read-back and retry. The review exposes the official label
and read-back status while the selected pair and holder still match. Existing
civil filing uses its separate flow.

The existing Token API workflow resolves court identity and province/city from
the official court directory, verifies that the court supports civil first
instance, and uses the official civil cause tree and current account profile.
Draft creation uses the verified province as `sfid` and the current Token for
applicant identity. It no longer constructs the create payload from previously
synced applications. Court and cause selections must resolve to a unique
official code. The draft task checkpoints its resolved metadata and pre-write
submission-attempt marker in existing job data. A retry after an uncertain
write pauses for review in the official portal. It never binds an unverified
blank draft or repeats the create request. Tasks with an existing draft ID can
resume that draft. Draft work runs under the
same court account and stops before final submission. The service confirmation
uses the previously designated signature or the account's sole saved signature.
Recognition preserves reviewed facts and protects its final write against concurrent
changes. Source selection includes filing-specific agent documents; stored lawyer
certificates are read only when selected or matched to the authorization. Mixed
PDFs use embedded text first. For scanned pages the filing recognizer can use
the configured visual model and reports incomplete coverage. A retry keeps current edits.
Court read-back exposes field mismatches without claiming that stage counts prove
field completeness. Rerecognition fills empty fields and retains prior values.
The court does not require separate request or facts/reasons text fields; the
review asks the lawyer to check the uploaded pleading, without treating those
fields as read-back failures. Hearing procedure and related cases remain flagged
for court review because the existing basic-info API does not write them separately.
Both writers preserve supplied contacts and retain portal numbers for blank
fields. Only plaintiffs and applicants can receive an automatic filing contact
from the primary lawyer or presets. Opposing parties and their representatives
never inherit phones from the lawyer, presets or past profiles. Before writing,
the shared workbench lists opposing parties with no phone or a number matching
an agent or preset. Ordinary and task-center drafts require explicit checkbox
consent for these cases. Both start routes check consent for the current
revision, without saving it in the draft or accepting it from AI facts.
Service confirmation respects the material selection. It uses an unambiguous
saved court address and flags an opaque sole address for review.

Civil and enforcement filings use the same draft-status card and event history.
The task rail requests `GET /api/automated-filing/jobs` with `filing_kind` set
to `execution` or `civil`. The server filters before limiting results to the
100 most recent jobs. Omitting the parameter preserves the combined list.
Each tab keeps its own search text and ignores stale list responses.
The activity indicator belongs to the fixed panel, outside its scrolling content.
Changing tabs or opening an existing draft does not initiate a court write.
Once the user starts recognition and drafting, a complete civil job can save
its facts with `automatic` and `expected_revision` on the confirm route. This
does not attest to a manual review. An inferred cause remains a review note.
Blocking source conflicts still stop the combined action and the official
directory must resolve a unique enabled code before draft creation.
Unchanged, completed stages are reused.
The `agent_only` operation limits a repair to agent data and related materials.

Both workflows match lawyer cards by identity and practice documents, check
the represented party and preserve an existing conflicting relationship.
An unbound portal card can be updated by its ID when the grantor is unique.
The agent writer reconciles delayed or lost replies through bounded reads.
The transport does not retry agent updates independently. Before adding a card,
civil jobs record `api_pending_agent` in the existing job facts and enforcement
jobs use the existing pending operation. An unverified create is never replayed.
Once the matching card is visible the writer can finish its missing binding.
Authority and identity conflicts remain visible without changing unrelated cards.

The case detail menu opens a case-specific filing tab via the same-origin
`apex:open-automated-filing` message and its case ID. The filing page reads the
existing case-folder binding and offers its subfolders as recognition sources.
`POST /api/automated-filing/folders` lists the available subfolders; an optional
`selected_folders` array on the scan request restricts the task to those folders.
The selected scope persists with the task and is reused when refreshing material
classification. Requests without that field retain the original whole-folder flow.
Folder selection reuses the case-files workflow picker with `foldersOnly` and
`selectedPaths` in the existing status message; paths sent by the picker are
case-relative and are resolved under the binding before the scan validates them.


## Automatic case chronology and visual files (2026-11-28)

Creating a case with an intake folder binding starts a durable, idempotent
chronology task. Opening the case hub reuses that task, discovers older cases,
and incrementally adds newly found pleadings to a completed timeline. Restoring
the open tab and loading citation locations use `GET .../timeline-context` to
read the latest or selected job without discovering or creating work. Discovery
inspects bounded local candidate names and document headings. It skips symlinks,
large documents, and the configured and both standard Stella work-product
folders. Users can select evidence explicitly when no pleading is found. Case party
labels are inferred from folder/name or case-party roles and remain marked as
unconfirmed where ambiguous. Timeline events retain cited file, exact locator,
and quote; visual transcriptions are labelled unverified and link to the page.
Cross-source differences are review candidates; a bounded AI comparison reports
partial coverage and does not claim verified conflict. Incremental jobs snapshot
old and new inputs, copy the verified parsed source cache, retain reviewed and
excluded events, extract only new materials and enforce the parent revision.
Default mode is timeline except the existing explicit material-task entry.
The timeline-auto response provides role-to-side mappings and optional event
subject defaults derived from case parties. Roles shared by opposing groups
stay unclassified. A unique name is preferred for a known source role, with
the role itself used when a name is unavailable or ambiguous. The review
drawer offers a source subject only for blank fields. Saving accepts the
server-validated default without changing the original extraction. Manual
edits continue to use the normal revision and review-note checks. The
chronology uses a continuous page axis, compact filter/export disclosures and
a review drawer. Unknown sources are explicitly labelled, never inferred as
the client's own side.
For an initial timeline, discovery pauses before creating any job when more
than three automatically selected pleadings include a PDF. The hub presents
the preselected pleadings and other materials for editing, with access to the
case file picker. A confirmation token binds the selection to the folder and
discovered document versions; selected paths are revalidated on creation.
Unselected automatic candidates remain excluded across incremental successors,
while users may explicitly add them later. Existing timelines retain their
incremental behavior and historical inputs are unchanged.
The timeline adds a scroll-aware, keyboard-accessible date index, centered
within the visible workspace from the first screen. Source headings remain
visible below the navigation during timeline scrolling. The case name in the navigation header opens the
shared searchable case picker. `timeline-classify` validates case-scoped source paths and
suggests parties from paths and bounded document text using the same local discovery logic; optional per-source
party corrections apply only to new timeline inputs, survive task snapshots,
and propagate to extracted events. Inherited sources cannot be rewritten.
Linked Word text previews reuse the lossless extraction order for paragraphs
and table rows. Highlight ranges map normalized layout and number formatting
back to the original text. PDF highlights are drawn only in the preview, and
visual-only transcriptions retain their page reference.

## Case-folder Q&A (2026-12-17)

The one-click case shortcut sends the sole path `__CASE_ROOT__` without
loading the tree. Subfolders use case-relative paths with a trailing `/`
and may be combined with individual file paths. Preparation validates the
selection and returns deferred paths without walking the directories. The
server rejects mixed root markers, links, hidden and output paths in directory
selections. Parent selections subsume descendants. Only those subtrees and
individual files are inventoried per question, including for cached text,
counts, OCR grants and exports. The picker and history keep the original
scope instead of materializing file lists. File-only selections retain their
previous preparation, count limits and full-reading behavior.
File Q&A, combined Q&A, case-hub presets and knowledge-pack export accept
`case_read_mode=smart|full`. The default is smart even for earlier history.

`case_folder_materials.py` builds a new inventory on demand, excluding links,
hidden paths and current and legacy output directories. A model can request
only numbered entries from this inventory. Reads use verified snapshots and
check binding and file identity again before returning evidence. A text cache
is reused after validating the file digest. Case-hub timeline and party clues
may rank source paths but cannot serve as original evidence.
`case_folder_agent.py` ranks filenames and existing text, follows attachment
references and permits three rounds of constrained tool calls, with up to two
parallel subquestion reviews per round. Smart mode limits opened files (18),
distinct selected pages (64), image attempts (12), copied bytes and context.
The first pass usually reads two images on an unanchored scan. Date, heading,
signature and competing-source selections share up to five first-pass images.
An explicit selection can use all eight requested pages. Each further planning
round shares up to four more image attempts across its tools. A page checked
only for native text remains eligible for a targeted image read. Pending OCR
pages count against the same allowance. A consent retry cannot expand it.

Before each additional image, smart retrieval checks elapsed time (60 seconds)
and available model cost estimates (CNY 0.10 or USD 0.015, checked separately).
These thresholds stop automatic expansion. In-flight calls, unpriced services,
OCR and final synthesis can still affect elapsed time and cost. The computational
tools in `case_local_compute.py` interpret a restricted arithmetic expression
and support read-only table queries. No system command runner is available.

For a document's own date, the initial shortlist reserves a matching title
before cached objections or lists can crowd it out. Native day expressions,
the first pages of a packet and signature pages guide retrieval. Up to nine
local thumbnails from the beginning and end of one PDF can help locate red
marks and skip nearly blank pages. Only the selected pages are read. The
marks carry no evidentiary weight. Smart-mode excerpts preserve the date in
context. In coverage reports, `partial_pages` counts the subset of
`skipped_pages` with a partially legible transcription. Both prevent a
claim of complete coverage.

When several scans compete, smart retrieval shares the visual budget across
documents. If all initial matches are lists, secondary references or rebuttals,
it looks for independent originals even without a recognizable question form.
For a party's account of a specific issue, case_folder_focus.py separates
speaker and subject. Shortlisting reserves space for distinct document forms
and signed originals before cutting to 32 results. Initial reads favor native
matches, promising interior pages, and heading or signature pages.
When those sources do not address the issue, up to four small unlabelled files
can be checked locally (8 MiB total), including at most two scan header probes. Header OCR
only helps select files. It is never cached, cited or sent as evidence.
Direct and combined answers distinguish literal matches, related terms and
rebuttals, and flag a stronger uncited lead separately. Before citation
renumbering they check unqualified claims about a single speaker. If all cited
passages fail the attribution check or explicitly negate the same action, the
claim is replaced by a verification note retaining the original citations.
Uncited claims are only withdrawn when every available source has an explicit
attribution gap. The check does not infer aliases or invent a corrected claim.
For a single statement
question with the default library and case files, combined Q&A searches the
library but retains at most three passages matching the speaker and topic.
Explicit library selections and requests for legal analysis keep their scope.
The offline benchmark in tests/benchmark_case_folder_recall.py measures source
and page recall with simulated visual transcription and planner calls. Run
with `--variations` for the second set of natural-language questions and
`--middle-pages` for twelve interior positions and one negative control.

If native search misses and the question provides a short Chinese phrase,
smart mode can compare printed shapes on one verified PDF of at least six
pages and at most 64 MiB. It samples at most 16 interior thumbnails, with a
12 megapixel budget and a soft 450 ms processing deadline checked between
pages. The renderer periodically reduces MuPDF's shared cache of unused
decoded resources, without clearing the whole store. It ranks up to two
leads for ordinary page reading. A single-document
vision search can check other pages from its remaining allowance when the
transcription lacks the phrase. The optional `file_reading.local_shape_pages`
counts local comparisons separately from reads. Neither shapes nor scores
serve as evidence. The images stay local and ephemeral. A consent retry uses
the selected pages without a second comparison. Explicit page requests and
full review bypass this comparison.

`case_page_reader.py` reads native text and selected physical pages. Vision
errors never trigger cloud OCR. For text models a 409 challenge lists exact
pages. A one-use `case_ocr_grant` expires after ten minutes and is checked
against case, root, file versions, question, model and mode. Declining it
leaves native text usable and discloses missing pages. No grant enters history.
Explicit full mode visits each supported source in batches, subject to model
and extraction limits. A coverage gap must be reported even when partial
results are available. Large combined reviews use the individual batch
references to recover original passages for the final shared answer.
Responses carry `file_reading`, trace and coverage notes. Exports include
scope limitations in the manifest.

Exact whole-folder count questions use the local inventory. In smart mode
an unambiguous request such as 只读《证据册.pdf》第2、4页 selects those
physical pages directly. A quoted filename restriction narrows the tools'
visible inventory. The independent grep tool can locate text even if an
unrelated filename already matched. Small text and document header searches
reuse bounded samples during one retrieval only. Smart mode discloses scope
and sends a ranked shortlist to the planner. The model cannot read unlisted
IDs by guessing their numbers.

After synthesis the file and combined routes recheck opened originals.
Full mode also compares the final inventory to detect additions. Each batch
may cite only its own spans, and a synthesis can carry forward only references
found in the batch notes. The combined route retrieves the cited originals
without another intermediate synthesis. File answers share the combined
literal-field conflict checks, which do not establish the truth of a claim.
Visual and OCR pages are checked against the bound file before each upload.
The OCR page ceiling is independent of model call accounting.

## Case hub litigation visualization (2026-12-02)

The case hub loads visualization drafts and the template catalog when its
visualization entry opens. The catalog has 50 litigation templates mapped to
seven deterministic renderers. The visualization mode uses the same case-files
picker and assignment protocol as the other workbench modes. Recommendation
and generation read a bounded selection from the current bound folder through
the shared parser and use the selected vision model for scan pages when capable.
Table citations show the row's associated files and available locators.
Historical internal excerpt identifiers remain stored unchanged and are never
interpreted as page numbers. Citation clicks open the source and highlight a
unique exact quotation in text and Word, including table rows. PDF previews use
bounded local PDF passage localization shared with timeline previews: native
text first, then local OCR for scanned pages. A uniquely located passage is
highlighted on the rendered page; OCR and partial matches require review, and
unavailable or ambiguous matches are reported without a highlight.
Visual reading for diagrams and timelines can enqueue bounded local OCR work
to prepare page coordinates in the shared in-memory cache. Matching uses page
image content without another model call. A bounded process cache also reuses
located previews for the same file version, requested page and quotation.
The workbench can display a fast result directly or show the original while
bounded local recognition runs.
New diagrams focus on one reader question. Party relationship generation uses
short captions with operative terms and qualifiers, attributes pleading
positions to their speakers, and retains associated source passages. Complex
overviews may lead to separate diagrams for distinct issues. The editor keeps
existing saved drafts available for manual edits and AI refinement.
Dense relationship diagrams use directed rows with adjacent links between the
same endpoints grouped together. Each relation retains its own direction,
caption, status, and edit target. The same editable elements can switch to
the connections view and export in either presentation.
Graph nodes can store an optional element type independently of the flow shape
and factual status. The renderer resolves older untyped nodes during display,
and explicit types take precedence. Edges support a forward arrow, arrows at
both ends, or a plain line. An omitted direction preserves the layout default.
The connected network view aligns directly related parties, arranges small
directed party chains in reading order, and keeps linked projects and events
nearby. Parallel links have separate paths. If a route or its caption cannot
be placed safely, the default switches to the grouped rows. In the explicitly
selected connections view, remaining relations appear with both endpoints and
full text. Existing manual positions can be restored after reapplying the
automatic layout in the editor.
The editor and exports use the same chart-specific visual hierarchy.
The catalog exposes an opaque binding identifier so a file selection prepared
for a previous folder cannot be reused after rebinding. Shared parsers read
temporary verified copies of the selected files.
Visualizations use plain structured elements and relative source paths. Factual
elements retain quoted passages and qualified statuses for allegations, conflicts
and uncertainties. Source previews compare the current file's version metadata
with the saved citation and retain the original quoted passage for verification.
The output distinguishes proportional periods from dates
whose precision is insufficient to plot on a proportional scale.

Local manual edits and scoped AI edit operations use the same document. Saves
check the current revision, so edits in another window are preserved when a stale
save or AI response arrives. Drafts are stored per case in the bound folder's
work products directory. A browser session can recover unsaved editable fields
after reloading without duplicating source excerpts in browser storage. A stale
recovery stays separate from the current saved revision and can be exported.
SVG and PNG export uses the same geometry as the canvas.
Pinch gestures over the canvas change the chart scale. Element emphasis has an
optional saved fill, outline or combined style shared by the canvas and exports.
Older highlighted elements default to the combined style.

The issue and amount comparison templates accept per-cell references keyed by
column ID. Older rows retain their row-level references. Human review is stored
with the case-bound diagram and is independent of factual status. Review writes
require the saved revision and binding. Review and cited-export preflight check
linked file metadata on demand. New citations include an original-file
fingerprint. Review of citations without recorded versions uses the original
observed when opening the review panel. Opening an original from review rechecks
the saved binding and resolves recorded moves within the case folder while
retaining the stored citation. Cited SVG and PNG exports append an index
with user-selected source display names, confirmed locators and pending items.
Internal paths, saved quotations and private review metadata stay in the workbench.

## Case hub knowledge research (2026-11-27)

The case workbench opens AI enhancement with a folder scope bound to the current
case and grouped, editable research presets. Each preset checks its required
sources at send time. The stance control appears when a case-search preset and a
case source are active. The selected position stays in the case query after
extraction of the facts and issues from the selected material. The eight legal
and case MCP providers supplement the explicitly selected regular sources.
Evidence shares one citation sequence. The file picker and reader enforce the
100-file limit. Cloud OCR consent is explicit, applies to the selected material,
and expires after one hour. The knowledge pack exports lexical matches as
individual Word files with the query and coverage caveat.

The workbench's 案件研究 tab uses existing case research projects and their
article links. On opening the tab it loads the linked articles and requests
recommendations separately. A recommendation never writes a link. Single and
batch binding share the same case-scoped association API. The historical Q&A entry reads the existing project records in the workbench,
with search, citation links, and Markdown/Word exports.
The active case hub can send version-1 `apex:case-hub-back` to its same-origin host.
The host selects the last opener stored on that hub tab or activates case home
if the opener is gone. The message cannot specify a destination.

The workbench host accepts version-1 `apex:case-hub-knowledge` with optional
`scope: "case_articles"` from the registered iframe for that case and opens the
combined AI panel with the linked knowledge source selected. On each question,
`/api/ask-combined` resolves the case's current live article links server-side.
The request can run with only those articles, without a case-file selection.
The default action uses the selected completed timeline's explicit source paths
when available, otherwise smart retrieval in the bound case folder. Opening the
panel never starts timeline generation. A known unavailable folder or a source
set over the picker limit uses `scope: "knowledge_only"` with a visible notice.
The former `apex:case-hub-research-history` navigation is retired; the history
panel reads the selected case directly.

## Multi-source AI ask (2026-11-27)

The AI workspace shortcut opens a separate `public_web_cases` conversation
under `ask_history_public_web_cases`. The source picker defaults to public
judgments. It can request named case databases alone or alongside public
search. `GET /api/ai-ask/case-sources` returns local readiness and routing
policy without network probes or credentials. `/api/ask` checks the selected
`case_channel`, named `case_mcp_sources` and explicit `case_mcp_consent` on
each paid request. A second public round cannot repeat database calls.
Missing direct coverage can prompt a separate opt-in database follow-up.
Consent is never stored in conversation history, pending tasks or presets.
Summaries stay leads. Matched detail passages require the same quotation
and stance review as public judgments. The previous conversation, selected documents
and unedited case preset stay in memory for returning to the original scope.
The case hub's document requirement and combined-source picker remain unchanged.

Standalone public results and cited public judgments in combined answers may
carry a bounded `report_case` on an existing source card. It contains a
continuous passage from the retrieved judicial reasoning and the matching
docket. `GET /api/ai-ask/messages/{message_id}/case-report` prepares an editable
draft using saved cards. POST renders a Word review copy with the selected
native template and the current firm logo, if configured, on the cover only.
Both paths are local. Only an explicit POST to the same route's `/summarize`
suffix sends the issue and selected excerpts to the saved model for prose.
It checks each supporting quotation against the corresponding excerpt. The
export reloads each saved source. For standalone public answers, an older
source lacking report metadata is eligible only after its exact title and URL
locate a unique saved citation and its docket and continuous holding match a
separately parsed cached document. The draft returns source positions and
unavailable rows. Comparisons are opt-in and remain labelled in the document.
Ordinary Word export stays available. No schema migration.

`POST /api/ai-ask/messages/{message_id}/case-source/{position}` reads a saved
public source by position. The local public page cache keeps selected page
text separate from chat, keyed by URL, docket and page or index origin.
On a miss, only the explicit preview or recovery action can revisit a
recognized archive. An index copy requires a complete signed document.
Mismatches never replace the quotation. With no matching text, the preview
shows a labelled excerpt only. Report preparation and export do not fetch.

One ask turn may now draw on knowledge articles, Fada Wang entries and local
or case files at the same time. The source checklist also covers public cases
and internet search. Individual local sources keep their existing endpoints.
Multiple sources and the checklist's public or internet modes use
`/api/ask-combined`, which collects each source separately through the existing
article search, Fada scoring and file chunk helpers, allocates one shared token
budget, and generates a single answer. Evidence is renumbered once across all
sources with `【依据N】`, and legacy `[FILE:n]` markers are removed before the
answer is returned. Citations are mapped back onto the existing `cited_sources`
card payloads, so each card still opens its original article, Fada entry, file
or case attachment. The knowledge scope reuses the article ask contexts
(article, tag, category, domain, author, section, results), and Fada contributes
only items passing the same relevance threshold as the standalone Fada answer.
Per-source breakdown, research trace and a warning list are returned alongside
the answer; a turn that yields no material fails with 422 instead of answering
from model priors.

Wikisource citation cards, including saved answers that carry only the source
URL, use the existing cached-source preview. The route retains its verbatim
source and adds readable paragraphs and document metadata. A card locates its
saved excerpt when unique. Each inline reference uses its own preceding
statement, distinguishing a literal quotation from matches on shared wording,
dates, and amounts. Unmatched statements keep the full document available.
The original site remains available and a cache miss retains the saved excerpt.
The combined case-file PDF preview uses `citation-page` in same-page, native-text
mode without OCR. It labels the actual page and preserves in-app full-PDF access.
For Word, `citation-preview` accepts the saved quote, the clicked statement and
up to five alternate verbatim quotes from the same numbered span. Version 2
cards preserve the relevant row or sentence for each distinct match. The
shared Word renderer locates text across cells and keeps original row order.
An adjacent field outside a truncated legacy quote is labeled separately.
Ambiguous and missing matches do not highlight a location. Requests without
a quote still receive paragraphs and ordered blocks for older consumers.

Case hub sends applicable preset and stance metadata with the current user text.
File-only review skips retrieval planning. The case-material outline reuses the
planning turn for bounded verbatim task extraction when other sources are selected.
The final prompt includes the original user request and uses the transport's
output reservation. Combined citations retain case identifiers and source status.
Cards without valid inline references remain readable as candidate materials,
including in saved chats and Markdown exports. Scope exclusions stay out of
structured case evidence, and cached case text shows its fetch time when used
after a failed refresh.

Explicit numbered tasks can be read directly from the original request. Combined
article and Fada retrieval reserve existing candidate slots for task-specific
matches and stay within their term and result ceilings. Clear network or
professional-source exclusions narrow the selected scope. A request for the
document associated with a single docket retains that docket after query rewriting.
Citation diagnostics compare explicit fields in a singly cited statement with
the corresponding text or structured case metadata and flag differences for review.

Case-material planning can return bounded issue terms tied to verbatim excerpts.
Those terms reserve shortlist slots from already fetched judgments and select
passages within the existing token budget. Case passages keep connected
qualifications and distinguish findings, reasoning, dispositions, and allegations.
Explicit full-day judgment-date bounds use source dates. Candidates whose dates
cannot be verified stay in the search leads. The archive preserves partial date
precision and continues to use existing cached results.

When files and public judgments are both selected, ordinary combined ask and
case hub share one material outline in place of separate intent planning.
The outline samples original spans across files without path headers.
Only case hub can add its explicit professional adapters or use case timeline
clues. Other ordinary search sources keep the original query.
`case_material_research.py` validates issue terms against original excerpts or
the question and screens proposed short search phrases. Public discovery uses
up to three initial general queries and reserves one for missing reasoning or
contrast within the existing document and time limits. Discovery hints do not
establish stance. Only eligible judgments can earn shortlist slots. Combined
answers check explicit direction labels against quotations from the same
judgment's displayed findings and reasoning before citation renumbering.
Standalone public search can use an existing first-round slot for a contrary
angle without adding a proof path. Original constraints and opt-outs still apply.

Combined ask adds request-local model attempts, reported token totals, missing
report counts, and timing to `request_usage`. The existing research trace shows
aggregate numbers in history and export without a separate metrics store.

The composer separates regular sources and MCP into two views. Ordinary manual
MCP uses the exact selected providers allowed by the current strategy and
platform. Switching to a regular source restores the previous local scope.
Automatic MCP is an explicit `hybrid` mode and the strategy allow-list applies
to both planning and fallback. The default case-search preference is used for
automatic searches without an explicit case source.

Quark in ordinary AI chats uses one per-conversation selection. Explicit names,
inline mentions and the shared file picker all use the same selection. Only a
unique exact match can be accepted automatically. The conversation stores the
full IDs in context.quarkScope. The memory engine compares a digest and excludes
drive turns from cross-chat recall. The ask form includes quark_items (an empty
array requests topic search). Legacy clients without that field retain their
previous defaults. Local setup detects available dependencies and separates
installation, browser authorization and verification. No web-supplied command
or installation path is accepted.

Send captures the input, model, reasoning, memory, sources and search engine
before waiting for history persistence. Fixed presets can store source kinds
and supplemental case MCP provider IDs. On application they use the current
document and file scopes and search engine. Existing presets retain their
previous meaning. Selected files are individually removable, and the file
picker can resume the current selection.


## Calculator workspace and case memos (2026-11-26)

Pasted screenshots use the existing configured OCR transport, then the same
local-first interest parser as pasted text. Missing end dates default to the
current day and are identified as provisional. Explicit dates remain in place.
Calculator results create ordinary case memo entries with text for Case AI and
a version-independent snapshot owned by the memo. One transaction writes both;
a client request ID makes retry idempotent. The snapshot route restores the
original details and editable inputs in the singleton calculator tab, independently
of calculator history and without recomputing current rates or fees.
Memo deletion cascades to snapshots. The same-origin host accepts version 1
`apex:open-calculator-memo` and `apex:calculator-memo-saved` messages only
from the corresponding registered workspaces. Desktop calculator and case
navigation share the glass selection. Shell 417 refreshes the calculator and memo
views, and merges old calculator tabs on session restore.


## AI 扩展任务中心（2026-12-27）

- `frontend/ima-settings.js` 供四个中心的连接管理和检索窗口共用。`status`、`settings` 只读本机状态，`check` 仅读目录，同一凭证的成功状态复用 5 分钟。WorkBuddy 只检查本机连接，远端授权在提问时确认。
- `ima_credentials.resolve` 自动选择完整的一组环境变量或本机 ima 配置，不拼接来源。专用凭证验证后存入 macOS 钥匙串或 Windows DPAPI。配置文件只记录连接模式。断开直连不删除外部配置。更换时重新验证当前智能体权限，清除旧会话引用、原文关联和关键词缓存。
- `data/ima-preferences.json` 记录查找范围、检索方式、语义与缓存开关、PDF 缩放和按凭证区分的常用库摘要。偏好损坏时保留原文件并提示重新保存，不影响授权管理。
- `frontend/ima-search.js` 供本机任务中心和案件问答阅读页复用。主题按库名归类，仅供展示。提问复用 WorkBuddy 临时 custom 任务，只交办所选书目、问题和检索要求，预填后由用户确认发送。当前窗口可见时检查任务状态，取得结果前校验连接与任务。仅当用户选用且原对话匹配才追加到草稿。
- 「最近提问」沿用本机 WorkBuddy 会话库和账号归属。仅同源任务中心通过 `X-Stella-Ima: 1` 和 `X-Stella-Retention: always` 发起的无附件、无案件关联的独立检索归入「ima 知识检索」，默认长期保留。普通任务即使包含相同文字也不进入此类。本机副本可回读问题、选材路径和回答，不保存 PDF 原件、临时调阅凭据或密钥。临时任务到期不清理长期副本，副本不延长任务或原件授权。已过期且未保存的旧记录无法补回。
- 本机案件阅读笔记通过 `POST /api/workbuddy/tasks/ima-cases` 建立或读取关联。按本机同源请求、当前 WorkBuddy 归属、已完成的独立检索、案件 ID 和创建时间复核。关系表 `ima_case_links` 只引用原结果和案件，不向任务添加案件或材料，不进入文章笔记、手机快照或 Excel。移除单个关联不删原回答，删除会话由外键清理入口。
- 案件列表只读取提问、书目和记录摘要。点击后，同源 `ima-case-reader.html` 通过内存中的 `stellaImaNote` 回调读取已关联的精确记录，在原案件上方只读展示，原文按当前授权另行定位。跨页面仅通过 `apex:ima-case-notes` 广播 `refresh`，网页存储与地址中不写入问答、记录号或书名。
- 提问列表提供记录数、内容大小和问题、书名、路径检索。原提问的完成状态只取首次回答。后续对话由 `has_chat` 标明，删除预览提示整条会话的影响。列表勾选删除（每批 1 至 100 条）和「储存管理 → AI 会话记录」按日期及任务类型清理共用 `backend/task_result_storage.py`。先预览，再按当前账号、筛选条件和记录版本复核确认，跳过收藏和使用中的记录。
- 标签页会话存储按任务中心、编辑器和连接的绑定摘要保留至多 10 个日志标记，另存一次性窗口状态，不保存任务 ID、问题、书目、回答或 PDF 引用。任务中心恢复原编辑器后，打开的检索窗口先校验连接并回读可用记录，再按需加载目录，不重发或自动读原件。未交办的问题和手工摘录不随刷新保存。特定检索前缀的本机历史请求返回完整问题和资料路径，打开时仍核对记录号、会话、任务类型及原请求。`remember-books` 和 `recall-books` 在服务内存中关联原 PDF 引用和记录号，绑定当前智能体、WorkBuddy、ima 账号和编辑器，至多 64 条，不续期。原关联失效后，从核验过的原始提问路径生成入口，不采信回答中的额外书目。主动点选最近提问时可以提前读第一个原文件夹的目录，同目录多本共用结果，不读 PDF。点击出处后复核同库、逐级目录及完整文件名，重名须点选，分页不全不得自动打开。仅有库名和文件名且根目录无结果时，点击后可在该库精确匹配搜索结果。路径一致不能证明文件内容未换版。
- `POST /api/ima/{operation}` 只供本机同源任务页及案件问答阅读页，按当前智能体连接和 ima 凭证绑定短期引用。客户端不能指定下载链接、访问头或任意文件路径。`titles` 每批至多 8 个已授权库，最多并发 4 个库，各取一页。先查个人和共享库，订阅按需勾选并逐库返回。片段检索按库拆分，按所选文件标识或直属文件夹筛选。
- 书目和片段共用 `_KeywordPages`。按连接授权、ima 账号、库、实际检索词和游标复用成功的关键词响应，返回时重新筛选范围。仅保留在进程内，最多 15 分钟、192 页响应、8 MiB，单页超 1 MiB 不缓存。订阅请求串行，220021 后暂停该账号当天的订阅库关键词请求，缓存仍可读。运行目录下 `data/ima-subscription-quota.json` 仅保存本机日期和当日账号摘要，次日由用户再次触发。
- `title-hints` 仅匹配已列出的至多 100 个库和 96 份近期资料，不访问远程。名称匹配复用首页本机向量模型，按批对候选名称排序，保留词面命中，补充至多 8 条语义相关结果。缺少模型时使用关键词，不自动下载模型，不为 PDF 正文建向量索引。
- `read-page` 返回单页 PNG，`X-Stella-Page` 只含页序、显示信息、归一化高亮区域和可选的本次识别标记。阅读器印刷页优先取数字书签，若与可识别的页脚冲突则提示按 PDF 页序核对。书签缺失时仅在目标页及邻页页脚连续且位置相符时定位。精准检索按印刷页核对仍要求数字书签。原件先验分段响应及版本，单次最多 10 页、2 MiB，不接收整文件回退。扫描页仅在本机识别，阅读时无短引不做 OCR。
- 阅读器合并相邻分段请求，先在后台解码新图再替换原页。开启「复用检索结果」并指定 progressive 时，按本机连接、选材引用、页序类型、页码和引文摘要复用渲染页。仅在进程内保留最多 5 分钟、16 项、24 MiB，包含页脚核对时已读取的相邻页。命中仍复查账号和选材期限，不延长有效期。刷新绕过当前书缓存，清除缓存、关闭复用或更换授权会阻止在途读取回填。不会保留下载地址、原 PDF 或 OCR 文本。
- 任务中心和案件阅读笔记共用 `frontend/ima-reader.js`。滚动区只挂载当前页和前后各至多 3 页，用估算高度保留其余书页的滚动范围。可见页按需串行读取，启用复用后可沿滚动方向提前读取将进入视野的页。逐张解码后释放临时 URL，离开阅读器或授权失效时清空书页。滚动页码取自 PDF 页序，印刷页和引文标记只来自对应书页的返回值。触控板和触屏缩放锚定纸面上的手势落点，独立于右侧回答。
- `read-marks` 仅使用同一请求标记对应的本机渲染页完成 OCR，不能传入图片或 URL。唯一的长片段只标部分命中，不作整句核验或页码更正依据。切页或离开时废弃过期识别结果。缩放和位置只留在编辑器内存中。
- 阅读器按已选书目的完整文件名唯一绑定，优先采用逐字短引。回执仅含目录范围时，点击后按原问题调用 `verify` 的 `related` 模式，沿用单次 10 页、2 MiB 限制。候选以原页文字或本机 OCR 排序，不改写回执。由页脚定位的印刷页未命中时，仅对长度至少 12 个字符的引文检查相邻 PDF 页的原生文字，唯一命中且页脚连续时提示更正。
- Mac 的阅读器辅助功能只在用户点选时读取 ima 的当前 PDF 控件，要求文件名匹配。预填不发送。预填前复核同一空输入框。回读须匹配先前的预填凭据，连续两次读取到同一输入框和相同的最近完整问答。页码与引用分开，题名相同不能证明同一版本。无本机辅助功能权限时不展示阅读器入口，WorkBuddy 独立检索仍可使用。

### DeepSeek Harness

- `backend/harness_setup.py` 仅在用户主动启用时按系统架构取固定版本官方核心包，校验长度、摘要、成员及版本，暂存成功后发布，清理专用缓存。卸载只处理带归属标记的目录。依赖 Stella 现有解释器与文书处理库，通过官方运行组件的 SDK 标准输入输出协议通信，不增加 Python SDK、Node.js、Office 或模型权重。
- `harness_profile.py` 只接内置官方 HTTPS 配置、独立密钥和官方浏览器授权。连接、资料权限和安装状态分离。账号与本机身份绑定，结果库按 owner 过滤，操作记录按身份分库。卸载后仍能核验原身份时仅开放问答与记录查阅。账号变更必须重新授权。
- `harness_client.py` 与 `harness_transport.py` 为每个任务准备独立目录和进程，禁用个人插件、额外日志和反馈上报。模型请求只经本机受限转发至官方接口。隔离模式核验工具清单。案管识别与文书选段修改使用无工具临时会话，不带任务历史。原生模式仍可能读取任务目录外文件。完全访问复用一次性本机确认。
- `workbuddy_connector.py` 注册独立 `/api/harness` 路由，`HarnessTasks` 复用嵌入式任务的原件清单、交付、审批与回执。模式沿用 `X-Stella-Codex-Mode`，连续执行使用 `X-Stella-Goal-Rounds`（0 或 2 至 30）。前端仅用任务描述及文件元数据推荐，手动决定优先。问答卡片按任务及单次随机键核对，停止、超时或撤权后失效。材料授权最长 7200 秒。原窗口跨期续办从本机读取所属副本的可见问答，服从原保存期，建立新的隔离会话。只允许调阅本轮引用的文稿及重新补充的附件。
- `pleading-plan.js` 与 `pleading_plan.py` 在起草方案阶段禁用自动续轮。重新拆分仅传当前方案，按原文对应关系校验，用户确认后才更新分项。确认起草时重新检查身份、原件版本和输出目录，重新创建工作副本与模型会话，沿用原到期时间。原生交回 DOCX 与本机正文排版分别标识。文书编辑器使用 `scripts/document_editor` 内已锁定的依赖单独构建。

### 共享任务与文稿

- 文稿追问在 `continue`、`reply` 和追加材料时可附 `draft_ref`（`version_id` 与 `kind`）。单份默认引用当前卡片，多份由用户选一份，可以取消引用。服务端从当前任务或副本取原引用，按智能体、账号、案件绑定和系列校验，锁外读取并核对 DOCX 摘要，发送前复核授权。只将本机统计和读取说明随问题交给智能体，按需通过 `stella_read_task(view=draft, char_offset=…)` 每次提取最多 16000 字符。正文限本轮，排除隐藏内容、删除修订、页眉页脚、批注、域和附件。原文及本轮读取权限不进入问答副本，也不重开原件授权。
- Codex 和 Kimi 临时任务的 `chat` 以原始下标定位导出。公开消息可带 `phase`，工具行附类别 `kind`、可识别的命令动作 `action`、已知的 `outcome` 和 `duration_ms`。首次交回普通正文的 `result_ready` 行在 64 条状态上限内保留，便于在后续追问之前显示成果。运行中返回本轮 `run_seconds`。工具参数、输出和推理不进入进度行，审批仍单独核对。长期保存的对话仅含用户与所选智能体的消息，保留公开消息阶段，并用 `result_position` 记录正文交回前的消息数。
- Codex 本机副本在 `chat` 之外保存最多 64 条原生工具摘要 `process`。仅保留固定类别、白名单动作、已知状态、耗时、消息位置及交回前后标记。普通读取、索引、桌面检索、交接与导出排除摘要。仅在本机任务中心向 `tasks/saved` 显式请求 `process: true` 时，校验同源和所属账号，再按固定映射生成标签，附上同一任务最新 48 条 `handoff_steps`。回执与工具行分开呈现。旧副本无原生工具摘要时不推断缺失步骤。近期及历史对话共用 `renderTranscript`，不把操作算入回答导出的下标。

- 案件中台案名旁、任务中心侧栏和案件快捷操作共用 `pleading-goals.js` 与 `pleading-composer.js`。中台通过同源草稿交接携带案件和优先材料，返回时核对来源标签类型与案件。输入时在本机按明确要求、程序地位和文件名匹配，手动选择优先，不调用模型和 OCR。
- `task-workspace-pins.js` 将快捷操作 ID 按智能体存入本机 `stella.workspacePins.<agent>`，与六项常用卡片分开。固定入口复用任务权限、草稿冲突和本地预览检查，点击只打开对应功能。任务与历史位于独立滚动的固定列表上方。
- 切回快捷操作时，未发送的文书草稿仅在任务页内存暂存，普通输入框清空关联、附件和要求。恢复时重新读取目录，发送前复核材料。切换智能体重新选技能和范本。禁止跨案沿用选材、范本或权限。已保存版本从本案文稿进入。
- 传输使用 `custom` 的 `options.pleadings`。范本通过独立的 `sample` 字段传递。原生模式由智能体写入任务目录，再通过 `stella_submit_task` 交回文件名、选证和待核清单。隔离模式仅允许正文、Stella 技能说明和本地版式参数。授权按智能体及账号分开，智能体没有本机版本管理接口。
- 每种文书的 `samples` 引用上传序号或本机常用搭配中的成员，兼容旧单份记录。按内容去重，行文参考用 `style-only-*/S序号.docx` 临时副本，S 不属于附件 A 或案卷 C。版式默认按多份测量值逐项取共识，`layout_index` 仅覆盖排版。仅套版式不提供该用途的原文。智能体以 `style_samples` 回报实际阅读的原文编号，漏报提示复核。跨文书核对所有范本的正文和旧案特征，硬性拒绝原稿、相同正文及将范本列作来源，不依据案由或文种匹配限制参考资格。
- 单份或已指定排版的文书在交回副本上按首节及段落角色应用可识别样式，正文和证据引用保持原位。复杂页眉、旧案签章不整段复制。仅仿行文不套版。交付前以最终 DOCX 核对版式及各份旧案特征。`pleading_review.py` 只比对该文书引用的 A 附件和已实际调阅且重新验证的 C 原件。优先使用原生文字，指定扫描页可限量本机识别，不调用云端。没有原文的摘要不作为核实依据。结果的 `checks` 按类别返回交回当时需复核的差异，兼容旧客户端的扁平 `review`。核对不会修改事实、金额、引文或法律结论。
- `task_case_scope.py` 按发送时确认的案卷清单调阅和复核原件。工作成果目录改名不会扩大清单。若新名称与已选案卷路径冲突、案件改绑或所读文件版本变化，停止相应调阅。
- `pleading_actions.py` 复核任务授权，`pleading_delivery.py` 接收原格式文书并按原件编号和页段从本机整理证据。临时成果支持下载或重试保存。保存时先在案件根目录的隐藏临时目录内复制并核验文件，再持有案件目录锁复核绑定，按本案已生效的工作成果目录名整体移入文书起草子目录。对应关系存放在本机运行目录，常用搭配需主动保存。历史查看与续改重新校验绑定。文稿交回时以首个请求为第 0 轮，根据后续用户消息数记录 `draft_turn`，随原版引用保存在本机副本，旧记录默认第 0 轮。展开对话时 `renderTranscript` 在该轮末尾按原版引用展示文稿，仅收起时直接编辑才默认打开最新版。同名临时文件按轮次、文件名和轮内版本从有效会话读取，内容不变的连续重试不重复计数。各轮共用数量与容量上限，文件不写入历史。WorkBuddy 续聊凭原任务的有效授权查看临时文稿。本机副本保留追问的引用标签，未发送的引用选择仅随页面中的草稿保留。Harness 确认起草方案后以 `opening_request` 展示原要求，确认文本单独作为下一轮要求。点版本号后才按当前账号、智能体、案件和文稿系列分页查询历史，切换时按确切版本标识重新载入整组成果，保留本次交回版标记。每份文稿的下载、续改和编辑按当前显示的版本与文件标识执行。待核事项、证据和管理入口共用 `pleading-composer.js` 的 `fileMenu`。编辑仅在副本上进行，`pleading_files.py` 依稳定证据标识和原段落定位我方引用，无法唯一定位时交律师核实。修改主张须逐项采纳，禁止全局替换裸数字。
- 已存案件文稿在本机版本记录中保留案件、根路径、目录编号、原生定位信息和原绑定值的联合摘要。系统重新挂载后，若设备号变化，先由案件目录服务验证原生身份，再核对摘要。缺少该字段的旧记录还须确认绑定早于文稿，逐份核对文稿及证据副本内容，并再次检查绑定。只在读取副本中使用当前绑定，不回写旧记录。任务选材和发布前后的绑定检查保持不变。
- 起草文书页的「打开 DOCX」读取本机文件，文书结果的「在 Stella 编辑」读取该版本的文书副本。`pleading-composer.js` 按需导入 `document-editor-host.js`，由同源 iframe 加载 `frontend/document-editor/`。EigenPal 和 HarfBuzz 由 `scripts/document_editor/build.cjs` 独立构建，关闭时移除编辑器。本功能暂限私有开发。
- 交回时记录提醒引用的编号与名称，旧版仅从明确、唯一的来源记录还原。界面按类别逐条展示，不改原始引文。单份下载在原有 `pleading-download` 上显式传 `save_to_case` 和文书种类，复核绑定并沿用已有文件或发布该份临时文稿。原任务未绑定时走普通下载，已有外部改动不覆盖。
- 交付卡片按已保存、临时或保存失败区分操作，文件和核对事项排在管理工具之前。历史对话只保留文稿引用时，通过本案文稿重新读取授权版本。复制、导出回答与下载交付文件分开。
- 有工作区时由 `openDocumentEditorTab` 挂载独立文稿标签。文件对象和回调仅在内存中保留，切换标签不卸载编辑器。刷新时仅将前台文章或文稿的引用、版本、纸面位置、缩放及审阅状态暂存于当前窗口的 sessionStorage。恢复时按原账号和版本重新读取，手动关闭不恢复。原生刷新前先检查各标签有无未提交内容。单关、整组关闭和全部关闭都检查未保存的修改、未导出的暂存版本和待处理建议。编辑器跟随工作区明暗和主题色，纸面保持文稿原色。
- 本机验证副本同时包含 `harfbuzz.wasm`。字体目录的 `hasHan` 支持英文名中文字体选择，`fallbackAliases` 区分实际替代与同一字体的别名。构建时在锁定的排版引擎内接入 `character-indents.js`，按段落样式和字号将字符缩进换算为布局长度，保留原 DOCX 的字符属性。升级依赖时须核对接入点并复测缩进和另存。
- 知识库「新建文章」与「编辑正文」直接打开 Word 编辑器。阅读页选区操作、表格型工作簿与案件记录保留原入口。没有已存 Word 文件的文章用 `article-document.js` 在窗口内生成 DOCX，以段落标识对应原 HTML，选区浮条支持加粗、高亮、标红、下划线和斜体。空表题只保留在原表格中，多段表题按原结构回存，须与原表格保持相邻。修改嵌套列表会阻止保存，扫描页或嵌套表格等无法可靠还原时提示原因并禁止写回。
- `article-images.js` 优先复用当前文章已加载的同源图片。网页图片沿用阅读页的 `getProxyImageUrl` 和 `/proxy/image`，本机上传图与内嵌图继续按原方式读取。临时 DOCX 内嵌位图，含图段落使用最小行高。加载失败或超限时显示占位，保存时还原原图，仅对新增或已缩放的图片写回显示宽高。修改占位图尺寸时阻止保存并提示撤销。
- `word-ribbon.jsx`、`ribbon.css` 共用开始、插入、页面、引用、审阅、视图、工具与表格及图片上下文操作。两个入口共用选区、字号、快捷键、撤销和缩放。文章保存与文稿另存仍分别交给宿主。
- 精简视图顶部按钮间距由 `word-ribbon.jsx` 监听快捷组和文件组的宽度变化，`ribbon.css` 为标题、收起和预览留位。退出精简视图时解除监听。
- `caret-geometry.js` 在中文和连续标点所在行核对水平文字光标与鼠标落点。仅在页、行、段落和文本范围对应时采用已绘制文字的位置，保留原有分页、文档坐标和打印输出。字体加载完成时沿用编辑器的事件监听，重新定位当前光标，避开组字和选区。升级排版引擎时用 `tests/document_editor_caret_ui.py` 复测字宽变化、点击和实际输入位置。
- 折叠后，`tool-strip.jsx` 仅在鼠标悬停时浮出工具栏，固定前不改变正文位置。`editor-dialog.jsx` 和 `engine-dialog.js` 共用 WebKit 焦点处理。`word-selection.js` 在失焦、取消捕获或主键松开时结束拖选，停止边缘滚动。
- `deletion-balloons.jsx` 从未配对的修订记录和已发布的页面坐标生成删文引线与批注框。编辑时只挂载视口附近的页边内容，按原修订地址交给审阅窗格处理。嵌入式显示偏好只保存在本机。预览、打印和 PDF 使用相同的锚点，页边无法完整容纳删文时提示切换嵌入方式。
- `word-review.jsx` 为功能区、修订列表和页边批注框共享当前文字修订。按类型、作者和原文或改文共同筛选，手动刷新按两侧完整修订地址与内容保留当前项。跟踪模式提交前核对引擎计划涉及的节点，普通模式重新核对包内地址、类型与内容。拒绝扩大处理范围。批注框署名、时间与引线的偏好只影响屏幕。打印签名另外校验每页删文全文、署名和重复次数。
- `tracked-edits.js` 从引擎的公开接口读取修订，正文输入、删除、撤销及重做走原有事务。新修订署名限当前文档会话，标记样式保存在本机。原始视图只读，退出后恢复原编辑状态。导入时尊重原稿的跟踪设置，强制修订优先于刷新恢复值。处理文字修订只使用已校验的正文记录，按文档版本、作者、编号和时间匹配。
- `page-view.js` 为双页、三页视图调整纸面、页眉页脚和注释区域的坐标，共用正文排版记录。`spread-engine.cjs` 为命中检测传入横纵坐标，按行保留可见页、相邻行和选区。增量排版与 PDF 使用原来的单列记录。刷新位置按实际页号、列数和缩放方式恢复。
- `find-pane.jsx` 在锁定的正文段落内查找，按已发布版面显示物理页号。勾选项绑定本次搜索结果，内容、范围或审阅方式变化时清空。`find-batch.js` 在引擎生成写入计划前按已确认的地址、长度和原文收窄范围，缺少目标时拒绝提交。选区偏移或数量限制使全文查找无法覆盖目标时，按选区内的结果倒序逐项替换并共用一次撤销。
- 状态栏、功能区和快捷键复用 `editor-chrome.jsx` 的页码定位面板。输入文字或按方向键时按需读取标题和非隐藏书签，同名标题按段落标识跳转。连续跳转基于最后一次指定的页号，避免并排页或未完成的滚动影响相对定位。`picture-size.jsx` 按原始绘图单位计算尺寸，提交前核对文档版本与图片标识。
- `resource-engine.cjs` 仅共享当前编辑器本机字体解析器持有的只读字节。字体集合按散列复用，保留各字形索引、校验与原有配额。外部传入及文档内嵌字体仍独立复制。保存时位图可直接存入 ZIP，若超过 16 MiB 则回到原压缩方式，压缩包缓存限制为 1 MiB，宿主版本历史独立保留。
- `article-context-menu.jsx` 的表格子菜单在滚动菜单外层定位，保留菜单内的键盘导航。`word-shortcuts.js` 在纸面获得焦点时优先全选鼠标指向的逻辑表格，再考虑插入点所在表格。`table-position.jsx` 与 `table-layout.js` 通过同一笔属性编辑提交环绕、定位、正文间距、行列尺寸和替代文字。跨页表格忽略重复表头，嵌套表格不写入整表定位。单元格按合并跨度和逻辑列号确定当前行列，显式选择整表才扩大范围。提交前重新核对行列和文档版本。
- 默认精简视图保留状态栏、预览、Office 核对、导出、保存和关闭。标尺默认关闭。`ruler.css` 用纸面内容框外的伪元素显示每页边距，仅屏幕可见。缩放手势限定在纸面内，主工作区及同源框架阻止页面级缩放。
- 定稿预览、导出 PDF 与打印共用 `paper.jsx` 中当前版本、修订视图及版式对应的一份 PDF。先提交待输入文字并排完屏幕外页面，再将 DOCX 和 `X-Stella-Paper`、`X-Stella-Display`、`X-Stella-Markup`、`X-Stella-Expected` 交给本机 `POST /api/document-editor/preview`。`editor_paper.py` 在临时离线 Playwright Chromium 环境中复用相同编辑器、字体目录和页面绘制逻辑，按节设置纸张尺寸，等待字体与图片加载完成。前后端比对各页布局摘要，服务端再检查 PDF 页数，失败时不回退到外部排版。只有外部核对走原来的 Office 转换流程。
- `file-output.js` 在桌面版隔离下载 PDF。打印复用定稿快照，本机 Mac 路由 `POST /api/document-editor/print` 校验预览凭证后通过 PDFKit 显示系统面板，浏览器使用 PDF 打印窗口。凭证失效只清除旧快照，不自动重打。同名文件先下载到临时位置，下载成功后再替换。
- `toc.jsx` 生成、更新和删除 Word 自动目录，`toc-engine.cjs` 接入大纲级别、目录域选项及前导符。复杂外部目录保留原域。页码样式用原生 PAGE、NUMPAGES 和 SECTIONPAGES 组合，双面布局仅修改当前节的常规与偶数页及其链接，使用同一撤销组。
- `documentSnapshot` 预检输入及文档版本，原稿未改时复用原始包。大字体源文件采用弱引用，重读时复核哈希并沿用原字节配额。`docx-zip.js` 重新打包时跳过已压缩位图的二次压缩。`tests/document_editor_stress_ui.py` 用匿名长文、多图、合并表格和修订样本测量打开、输入、滚动、保存、脚本堆及渲染进程内存。
- `table-layout.js` 复用分页结果计算栏宽、跨页行高与内容宽度。`table-design.js` 为选中表格生成样式操作，合并同表单元格写入，整组共用一次撤销。锁定引擎的表格写入、拖选和弹窗适配由 `build.cjs` 校验。
- `layout-check.js` 逐页对照当前版本的编辑稿和 WPS 定稿。已核对页只缓存差异摘要，正文修改后立即清空。未加载、超出核对范围的页面不能计为已匹配。
- `find-pane.jsx` 用引擎匹配和高亮层绘制查找结果，按文档版本校验替换目标。阅读笔记使用独立高亮层。审阅侧栏通过 `actions` 向宿主报告草稿和提交状态，切换前先检查是否会丢失输入。
- 专注编辑只让宿主扩展当前 `iframe[data-editor-focus]`，保留该文档的会话和撤销历史。缩放按钮、快捷键、手势和视图菜单共用 `article-zoom.js` 的视口定位。
- 文章和文稿使用同一套底栏缩放和字数统计。`tool-strip.jsx` 处理工具组溢出，`command-search.jsx` 保留选区，在执行原有命令前核对文档版本。`document-count.jsx` 按接受修订后的正文统计字符。
- `find-pane.jsx` 按全文、正文或选区查找。局部批量替换按逆序处理已核对的命中项并共用一个撤销组。外部改稿会使锁定的选区失效。`word-review.jsx` 只在段落和原文均匹配时显示修订定位，复杂修订保留在 DOCX 中。
- `word-package.js` 在同段内按相邻的删除和插入节点、同一署名、相同时间和连续编号（自定义署名还需毫秒级 ISO 时间）识别本编辑器生成的替换。两条记录共同接受、拒绝和撤销。含对象、内容控件等复杂结构的修订不参与批量决定。
- `paragraph-settings.jsx`、`paragraph-format.js` 从编辑器取得选区各段的有效属性。段落与制表位共用草稿，只将改动提交给一次原生段落命令。锁定版本的引擎通过 `build.cjs` 校验并扩展属性读写，升级时需复查中西文换行、段落边框、混合选区和撤销。
- 工具栏弹窗和功能搜索共用 `editor-dialog.jsx`。打开前由编辑器保留选区，关闭后按命令结果恢复焦点和选区。Mac 的 WKWebView 使用遮罩和键盘焦点限制，避免 `showModal()` 使正文进入 inert 状态后，系统输入法查询字符位置时反复遍历整篇文档。
- `header-footer.jsx`、`header-fields.js` 按当前纸页、节、首页或奇偶页和部件定位编辑区域。页内辅助线在文档内容外绘制，删除页码按域代码及范围识别。用 `tests/document_editor_layout_ui.py` 复核两个入口保存的段落、插图、页码域和分节引用。
- `_articleWordNotes` 用阅读页已标记的引文补充旧笔记缺少的上下文，不写回数据库。`note-ranges.js` 将阅读页的去空白偏移映射到 Word 已接受修订的正文，按段和修订跨度拆分高亮，批注导出复用同一个定位逻辑。歧义未解时保留引文并显示未定位。`review-links.jsx` 只在显示层绘制标记和页边编号。用 `tests/article_word_editor_ui.py` 核对重复文字、跨段引文、批注收录和导出。
- 阅读页和 Word 编辑器共用 `note-quote-context.js` 检查原引文是否已被替换。新建原生批注和修订时，`word-package.js` 核对选区对应的段落、偏移和原文，校验失败则停止写入。异步粘贴和图片解码完成后由 `word-selection.js` 复核选区。标尺拖动中断时由 `editor-chrome.jsx` 取消拖动。用 `tests/document_editor_note_ranges.js` 和 `tests/document_editor_layout_ui.py` 回归。
- `page-setup.jsx` 的快捷预设仅调整本节。详细设置按选择的范围提交改动，单改方向时交由引擎逐节旋转原尺寸。预览按纸张、边距和装订线计算正文区域。`insert-menus.jsx` 共用表格网格、符号、分隔符、页码和文字水印。右键与功能区复用当前编辑实例的对话框和批注窗格。
- `article_word.py` 为支持的 DOCX 在入库或保存事务内按文章保存原生包、正文摘要、版本和有待审文本时的阅读稿。首次变更前保留导入原件。原件与当前包通过外键跟随回收站。普通详情不读取二进制。阅读正文优先用 `word_reading_html`，索引、摘要与 AI 仍取 `content`。保存时同时核对原标题、正文、Word 版本。含原生 Word 或待审文字修订时拒绝用旧正文接口覆盖。
- `word-package.js` 处理选段文字修订、编号与批注副本，`word-review.jsx` 共用审阅窗格。知识库新批注沿用阅读笔记接口，导入批注保留于文件，明确收录才按文章和批注 ID 去重入库。默认导出合并笔记，无批注副本剔除批注及相关引用，保留修订。复杂修订仍需在原生软件核对。
- Word 窗口挂在原编辑区内，保留 Stella 标签栏和侧栏，进入时收窄左栏。切换标签时隐藏并保留对应的编辑器，关闭标签前检查未保存的修改。`document-editor-host.js` 同步窗口外观，`editor-chrome.jsx` 随主题更新纸张显示，`article.css` 负责文章工具栏和大纲。源 HTML 在隐藏区按白纸排版取样，字体、颜色、对齐、段距、缩进等与原文分开传递，避免把夜间配色或额外缩进写入文章及 DOCX。
- 文章标题识别结果写入对应级别的 Word 段落样式，大纲由编辑器跟随当前内容更新，点击跳到正文。文章模式不查询智能体状态、不加载选段修改面板，保存和错误状态独立显示。起草文书保留双智能体修改。
- 文章和文书共用标题栏。左侧显示标题、版本或图片说明和保存状态，中间放文章缩放或文书改写，右侧分组显示预览核对、导出和保存。窄窗口把预览、核对、导出收进「更多」，保存和关闭始终可见。「文件」在展开时读取当前保存方式。快捷键和标题栏保存先校验并提交正在编辑的格式输入。
- `editor-chrome.jsx` 在正文滚动容器外挂载纵标尺，`build.cjs` 校验并替换引擎原来的纵标尺位置。常规刻度跟随文档缩放，滚动正文时固定。整页纵标尺按可用高度独立缩放，可调整当前节的上下边距。`article-zoom.js` 分别处理 WebKit 累计手势比例和组合键滚轮增量，结束时提交显示比例并校正滚动位置。切换标尺和缩放不写入文章或 DOCX。
- `word-home.jsx` 在文书和文章的同一编辑器上下文中渲染桌面「开始」功能区。窄窗口保留紧凑工具栏。`word-selection.js` 根据原生选区绘制可见行，不修改选区和 DOCX。WPS 后台转换可使用不同于桌面窗口的字体，后台核对结果只对应当次生成的 PDF。
- `font-sizes.js` 为工具栏、状态栏及 HTML 转换提供统一的字号范围和中文名称，按半磅写入 DOCX。`build.cjs` 为锁定版编辑器接通工具栏插槽。文章和文书 iframe 的原生右键转发和浏览器事件均绕过通用事项识别菜单，由 `article-context-menu.jsx` 调用编辑器的选区、剪贴板和段落命令。
- 文书正文的 `word-shortcuts.js` 用编辑器命令复制和粘贴格式，格式刷仅保存在本次打开的版本中。Mac 窗口的 ⌘R 在正文内转给右对齐命令，其他页面沿用原快捷键。
- 保存快捷键先提交字号输入。编辑器从生成 DOCX 快照到完成写回均保护当前标签，用文档修订号检查保存期间的新修改。明确保存才通过 `saveBody` 走原 `PUT /api/articles/{id}/editor`，核对绑定文章、原标题及正文。仅改标题沿用原正文，冲突时保留 Word 窗口，正文更新后仍由知识库刷新索引和笔记。文章不写案件文稿历史，完整 Word 版式可单独导出 DOCX。
- 普通外部文件只在编辑器内存中暂存版本，关闭前需导出 DOCX。已存入案件的文书用 `pleading-editor` 取得快照和摘要，`pleading-revise` 复核案件绑定、版本、文书种类和 `editor_sha256`，通过后另存新版本，保留原稿。底稿已变化时拒绝保存。直接编辑证据清单时核对证据对应关系，保留表格原有排版。
- `pleading_local.py` 通过 `pleading-versions` 下同一智能体及账号的 0 号目录存放本机文稿。无案件目录时可勾选单独保存文书。打开临时稿后用 `pleading-revise` 的 `local` 主动保存当前文书，复核授权及摘要，不带同批其他文件或证据原件。对话只记录持久版本引用。历史 `pleading-load` 可按 `latest` 读取同系列最新版本，指定版本仍可单独打开。
- 交回卡片或独立编辑器通过内存中的 `workBuddyDraft.rewrite` 预填原智能体的修改要求页。只在用户发送后提交 `custom` 任务，`options.pleadings.mode=rewrite` 携带版本、文书种类、摘要和要求，不附带对话、附件、原任务及案件授权。`pleading_rewrite.py` 在本机解出正文及表格片段，按原文和片段编号验证改动。存档前复核底稿和归属，在原系列另存新版。此操作不影响独立的选段改写。
- 可直接手改，或在同一段内选中文字，指定 Codex、WorkBuddy 或 DeepSeek Harness 并填写要求。`document_revision.py` 的 `POST /api/document-editor/rewrite` 沿用本机连接授权，只向所选智能体提供选段和要求，禁用工具。用户对照原文后决定是否采纳。授权失效或调用失败时保留原文，不自动换用其他智能体。
- `document_editor.py` 仅在本机提供可用字体和快照核对入口。字体目录由 `document_fonts.py` 读取系统、用户和 WPS 字库的字体名称、别名、字重及集合索引，不接受前端路径。只在需要排版时按编号读取字体，超过 24 MiB 的集合仅供本机按名称使用。`document_preview_local.py` 复用 `task_document_preview.py` 的 DOCX 检查，检测到本机 WPS 后，打开文档或编辑停顿时可后台生成核对副本。编辑器隐藏、弹窗打开或输入法组字期间暂缓自动核对，恢复后只检查最新版本。初始版本自动核对直接用原包，主动核对在读取版本前提交待处理的输入。`layout-check.js` 通过带预览凭据的 `POST /api/document-editor/layout-check` 比较同一版本已加载正文行、位置及页数，更新文档立即废弃旧结果。对能识别的单一中文字体，比较编辑器的请求字体和 PDF 对应汉字使用的字体族。若发现替换则显示首处差异，不回写字体。未加载的页面、图形、复杂混排和未知字体不作为一致性结论。未带 X-Stella-Paper 的外部核对请求优先用 Mac WPS 转 PDF，也可用本机 LibreOffice，明确显示实际转换程序。预览按页核对当前 PDF 的本机凭据并生成页图，关闭后释放，不在服务端留存文档。macOS 和 Windows 通过字体目录响应中的 `office_apps` 获取可用应用标识。用户选择后，`POST /api/document-editor/word` 或 `/wps` 复查本机安装位置并校验文档，用指定应用打开独立只读副本，30 分钟后尝试清理。文件被占用时保持只读，每分钟重试一次，最多重试 30 次。编辑器分页与办公软件可能有差异，正式交付前应核对导出的 DOCX。

- 一审外部任务在 `checked_draft` 归一案由、当事人后调用 `_civil_case_name` 补空，旧的未确认核对稿在 `_job_dict` 只读补空并标注来源。纯数字案名和居民身份证栏内的手机号由核对页和后端分别检查。标的额不从事实段推算，单位电话和负责人证件不使用代理人电话。
- 立案选材由 `_filing_folder_files` 遍历所选目录，跳过隐藏项，目录读取失败时中止并提示。三个智能体共用 `inventory` 返回的相对路径、原件版本键和未纳入原因。`filingScope` 按所在目录列出文件数，重新扫描只保留版本一致的勾选项。路径及排除原因仅在本机核对。
- Codex 或 Kimi 的立案工具校验通过即返回 review，任务保持 reading 和“待核对草稿”，预览及随机审批键只在临时任务中保留。模型结束本轮或断线不会撤回预览。仅本机 approve 按匹配的键和明确同意保存已核对的那份草稿，重验账号、连接权限和原件，成功后才返回 filing_id。未交回草稿的正常结束轮次可用 reply 的 retry_filing 指定当前 revision，在原会话重试。Codex 原生工具仍逐次等待授权。
- 三个智能体交回立案草稿时，跨文件核对后只列影响填报的实质问题。Codex 和 Kimi 在审批前运行 checked_draft，保存时重验材料。Stella 在本机通过 complete_filing_profiles 按唯一匹配和身份佐证补空，再交给工作台检查。档案来源与人工判断分开，工具回执不返回档案，账户确认与官网操作继续由用户决定。
- 任务中心使用 X-Stella-Materials: originals-v1。WorkBuddy 与 Codex 原生、完全访问模式通过 task_documents.py 在各任务独立目录提供完整副本。stella_read_task 返回 workspace_files、原名称及 file_id，一次交付全部所选材料。目录只给本次选材，原件路径不进入启动 URL。归档仍由本机处理。未升级客户端兼容原分段协议。临时文件按任务生命周期清理，客户端交接单独限时。
- 所有新建任务通过 options.local_folders 增加本次材料，沿用完全访问签名，保留原任务工具和权限。立案、拆分另选主材料。归档仅在明确勾选 archive_folders 时将目录成员加入原件清单，沿用单件和总量限制。folder-select 只接受本机选择器返回的目录，按连接保留两小时的选择编号与清单摘要，发送时重新核对。浏览器拖入的目录在发送时用 X-Stella-Folder-Drop、相对路径和 folder_file 传入，task_folder_drop.py 按组建立临时目录，随任务清理。task_local_folders.py 将目录追加到原有案件范围后，保留案件编号和权限核验。未绑定案件也可调阅用户选定的文件夹，不授予案件索引权限。两种来源均按 stella_read_case_material 的任务编号与文件编号读取。起草使用 internal_folders 标记仅供分析的文件夹。
- 智能拆分 PDF 使用 pdf-select 的单次本机凭据。WorkBuddy 与 Codex 原生工具取得整份 PDF 副本。隔离模式通过 task_pdf_split.preview_sheet 自动接收带页号的四页预览，可按物理页号复核高清原页。智能体仅提交连续页码和标题。Stella 验证原件版本、页码覆盖和分件页数，重新校验权限后在原件旁发布新目录。pdf-open 仅按所属任务和目录身份打开。保存结果时目录绑定单独写入 split_folders，随成果删除，不进入可分享内容。
- 立案准备期间，StellaBeginFiling 只在同源工作台 iframe 暂存选中名称和请求状态。创建成功后按任务编号跟踪。已提供仅表示交付，原件版本验证和本地草稿审批保持不变。
- 外部 AI 申请执行先处理申请书、证照和其他材料。能明确归类的裁判文书只作附件，保留版本、文件序号与勾选状态，不在模型清单、识别分段和已提供数量中。保存本地草稿时，缺少执行依据字段才按申请书引用或已知文号匹配 PDF 首页文字，不转图片或 OCR。通用裁定、保全续封和财产线索继续识别。只有裁判文书可用时仍按原流程识别。
- 财产线索材料的 property_clues 按 document_number 保存每名被执行人的 content 和本地页码 pages，property_respondents 仍表示关联选择。换版清除旧明细。官网使用独立线索表时按人写入 xsnr，文件名只用于附件。恢复和复核检查被执行人、正文及附件引用。旧稿仅有文件名或官网已有不同内容时，提示核对原记录，不覆盖或另建。
- Codex 隔离模式与 Kimi 的建案和自动化立案共用分批投递。按实际报文大小、图数、字数及段数尽量一次送齐。turn/start 返回后记交付，当前轮成功结束后自动续批，中途不接受提前交回。长裁判文书可按原段号复核页图。其他隔离附件按文件聚合图文，超出单次预算可按 next_page 续读。
- Codex 设置可提供最近的本地可见模型预览。菜单后台更新，模型与档位组合由同一账号和 App Server 的实时目录校验，发送时最多复用 30 秒内的校验目录。

- 任务中心的关联列表复用 ApexCasePicker 的 association 布局。普通任务和研究任务新建关联时，当前智能体有材料权限且案件绑定可用才默认预选整个目录。指定原件与本案索引互斥。重选同案、切换预置问题、恢复草稿不扩大手选范围。限定来源、原有明确选材和沿用历史回答的任务保留来源约束。调整时在选材窗口暂存改动，确认后替换本次范围。切换案件保留本地附件，选材与发送授权分开。
- 本机速览由同一按钮展开和收起，过期响应不重新展开。案件选择用统一 ApexFilePicker 和案件原件目录接口。任务页调用 case-scope 校验材料权限并绑定本次目录，本机 case-review 先展示指定接收方、每份原件相对路径及云端处理提示。提交须显式确认接收方，携带 agent_read_v1 和单次五分钟凭据，绑定本连接及全清单路径与版本摘要。取消不会发送。task_case_scope.py 只建立选定范围的相对路径和版本清单，不用 AI 增强的检索、排名、片段预算或云 OCR。stella_read_task 返回首页目录，stella_read_case_material 支持 list、search、read、image，整份副本用 workspace，隔离模式用 document 按文件批量读取，由智能体决定查词、跳页和续读。工具仅接收本任务编号和清单内文件编号，不接收路径。每次调用校验任务、授权和案件绑定，按需读取临时验证副本，变更文件须重新选材。目录和搜索不计入调阅数。WorkBuddy 交回后结束调阅。Codex 和 Kimi 仅在原临时会话执行追问时可以继续读取，不能扩大清单。任务来源与全案索引互斥。选材路径仅在临时会话保留，不写入指令或长期成果。
- 同一任务的 search 可提交 queries（最多 8 个原词），按原有页码、文件和结果预算续查。Scope 的内存缓存只复用本任务原生文字（最多 2048 页，文字对象合计不超过 4 MiB），不进入恢复快照。顺序检索优先保留即将读到的缓存页，按需单页阅读仍按最近使用顺序淘汰。每次调阅核对目录绑定和文件版本。只有实际交付的原件或页段有调阅记录，目录、检索命中和内嵌图片均不代替正文。
- task_case_evidence.py 结合本次交付范围逐字检查引文。结构化成果和 check_claim 本地预检共用核对逻辑。原生工作流与外部交回的支持性事实共用 evidence_semantics.py 的数字、单位和履行方向核对。保留初稿及待核原因，扫描文字、失效来源或未能定位的引句不得包装成已核实证据。
- 本机案件文件通过同源消息 apex:check-case-document 直达同案核对页。父页校验当前来源及单选文书，只把路径交给新标签的临时 liveTask，接收后立即移除。核对页只预填文书，沿用旧材料需主动选择，提交前不调用模型。疑点清单仅应用户点击复制，不含私人备注。
- 原件授权可显式请求 with_reviews，按中台最近改动的 100 个任务查找本案已完成的事实核对和时间轴，最多列 60 条。相同事实按创建时间取最新核对，时间轴按来源原件取最新版本，检查继承链。先排除撤回、修改、删除和时间冲突，再检查本次原件清单、内容摘要和数字。证据方案继承的旧结论不可代替原表。review_keys 绑定五分钟的预览凭据，提交和 reviewed 调阅均复查版本与权限。只传用户选中的条目，反证单列。授权期与用户保存成果的期限独立。
- 自定义任务的 case_only 只适用于本次授权。内嵌任务强制隔离，关闭终端、插件、知识库查询与建案，保留选材调阅、核验和成果交回。WorkBuddy 仅限制带本任务编号的调用，客户端独立操作另受其原授权约束。stella_read_task 按权限列出可用的法源和文书工具。search_laws 只查询本机快照，verify_article 核对本次命中的正文和可选案号，preview_draft 在内存中检查 Word 结构，无权保存或读取任意路径。

- task_legacy_doc.py 校验二进制 DOC，在本机隔离目录转换副本并检查 DOCX。整件交接、归档及常用搭配保留输入字节，起草范本按原文件去重。对照旧案与证据时同步校验原件和转换副本的摘要。
- POST /api/preferences/word-export-layouts/recognize 在本机解析 DOC 或 DOCX。仅在用户勾选 AI 辅助时发送匿名分组。前端拿到的是排版参数与短期识别凭据。确认保存后，版式和本机资源分开写入 app_preferences，更新或删除时同步处理。资源不经版式列表返回，不包含原件、正文或域指令。版本 3 按有序段落、表格、分节和目录处理。导出优先采用显式选择，自动匹配依次查看标题、封面和任务。

- 案管六处表单在打开识别菜单时通过 `GET /api/ai-task-center/recognition` 复查本机授权，只列出返回值为 `true` 的智能体。连接变更事件 `stella.taskState` 触发刷新，过期响应丢弃。原 POST 只在用户点选菜单项时携带 `X-Stella-Recognition-Agent`（`workbuddy`、`codex` 或 `kimi`）。服务端检查同源、回环、端口及所选连接，在本机提取文件文字，再以固定指令和本次文本调用 WorkBuddy 桌面版内置 CLI 或 Codex、Kimi 的隔离临时会话。三者均禁用工具，识别期间不读取案件目录，不创建任务中心会话。显式选择失败不转给其他模型。案件关联与原文校验留在本机。短信文件预览只在本机读取。底部确认导入使用 `POST /api/case-manager/judicial-messages/import`，显式选择时先查重再分析，只发送本条短信和本机提取字段。分析成功后将原文与分析结果一起入库，案件匹配在本机完成，不自动关联或创建事项。联系人分列重试沿用所选智能体。
- `frontend/ai-task-center.js` 从本机 `GET /api/ai-task-center` 读取 WorkBuddy、Codex、Kimi 和 DeepSeek Harness 的授权状态。自动显示时，任务中心提供全部入口，顶栏显示已授权品牌，零授权时显示全部。自定义时按 `stella.taskCenter.display` 的可见列表、默认智能体、顶栏开关渲染。实际授权与可见项的交集供任务中心选择接收方，不修改独立的案管识别授权。切换和打开 `workbuddy_manager` 均不发送材料。隐藏当前入口时，有未发送内容的编辑器保留原接收方，空闲时切至可见智能体。
- `frontend/task-center-settings.js` 在设置弹窗内管理入口、工作区、任务偏好、默认模型、常用指令与文书范本。设置搜索只索引静态标签。显示变化通过本机存储和 `apex:task-display` 通知。连接与权限仍由同源任务中心处理，通过现有 iframe 的 `dataset.configureAgent` 和 `apex:configure-agent` 定位。指令、保存期限、建议、入门提示、起草及执行模式复用 `stella.tasks.<agent>.*`，完全访问不能设为默认。模型使用原偏好和 `tasks/model-default`，通过 `apex:task-model-defaults` 广播智能体和最新默认值。
- `frontend/task-pin-settings.js` 复用工作区编辑器。开启 `stella.workspacePins.shared` 时写入共用顺序，保留各自配置和其他智能体专有的操作。常用卡片仍按智能体独立保存。
- `frontend/task-pleading-settings.js` 复用 `pleading-skills` 本机库。四个智能体的 `POST /api/{agent}/tasks/pleading-presets` 仅接受本机授权请求，按版本核对来源和各目标类型，批量写入失败时回滚。默认按智能体和账号分别保存。显式开启共用后使用本机 `pleading-presets/shared`，首次可复制当前账号范本与配套 Stella 技能。关闭时保留共用库。普通起草与设置保存均核验库状态和被替换的版本。只存储 15 种固定类型，排除文件夹和自定义。未标记自动应用的旧搭配仍手动选用，涉及原文的搭配不可自动应用。保存后通知同源编辑器 `apex:pleading-presets`，通过 BroadcastChannel 传递 agent、shared 和 switched 标志，无文件信息。重新读取本机库并保留本次手工选择。隔离模式选用共用范本只取版式。
- `backend/workbuddy_connector.py` 按 `/api/{agent}/` 分开路由，三个智能体分别维护授权、任务池、回执、历史和操作记录。任务解析、交回、确认、导出和业务写入复用同一套检查。WorkBuddy 仍由本机连接器领取，Codex 与 Kimi 默认无资料库权限，由本机页面发起任务和追问。所选智能体调用失败时，任务不会转给其他智能体。
- `POST /api/kimi/install` 只接受本机同源页面明确发出的 `authorize_connection: true`。安装前复查本机 CLI 和 Node.js，优先复用系统或 Stella 自带的兼容版本。仅缺少组件时才从官方固定地址下载并校验，再放入 Stella 专用目录。安装不写入账号或资料授权。
- `backend/kimi_tasks.py` 复用 `CodexTasks` 的任务流程并独立校验账号和授权。`backend/kimi_runtime.py` 在本机查找 CLI 和兼容的 Node.js，检查连接不触发安装。`backend/kimi_profile.py` 通过设备码登录，仅在登录成功后替换 `data/kimi-connector/profile` 下的专用配置。登录后还须通过 `PUT /api/kimi/settings` 明确授权。账号标识与授权不匹配时连接不可用。撤销仅清除此连接及其临时任务，保留 CLI 登录和已保存的成果。
- 临时会话沿用 Stella 专用 CLI 登录的设备标识。`POST /api/kimi/check` 只检查本机登录和模型目录，不发送推理请求。仅在本机同源页面明确请求 `POST /api/kimi/test-model` 且 `test_model: true` 时，按当前账号及授权发起无工具的固定问候测试，仅返回是否收到模型回复或归类后的错误，不保存任务。ACP 的 `-32000` 可表示订阅受限、模型权限不足或登录失效，不能单凭错误码要求重登。中断原因只作状态展示，已收到的回复仍按原下标和版本导出。
- `backend/kimi_client.py` 通过标准输入输出与 Kimi Code CLI 2.11.0 或更高版本建立 ACP 会话，核验版本、恢复能力和手动权限模式。每个任务使用独立临时目录，按需启动 CLI 并恢复同一会话。`POST /api/kimi/check?models_only=1` 从 ACP 配置项读取模型及思考档位。Kimi 仅允许隔离模式，禁用客户端接续、原生文件读写、终端和外部检索。每个任务的回环 MCP 端点使用独立随机凭据，仅提供该任务已获授权的 Stella 工具。工具调用仍须核对任务范围，新增资料须经本机审批。表单识别不开放 MCP 工具。
- `backend/codex_client.py` 通过本机 Codex App Server 的标准输入输出通信。发送材料前核对临时会话与所选权限。隔离会话不加载客户端的历史连接器，不代为保存账号凭据。`backend/codex_tasks.py` 只公开任务与授权范围内的 Stella 工具。对话和输入最多在内存中保留两小时，重启服务、变更授权或撤销连接后清除。持久化的业务记录、操作摘要和用户选择保存的结果独立保留。
- Windows 版 Codex 一键连接由 `/api/ai-task-center` 的 `X-Stella-Codex-Quick-Connect` 响应头标明可用。仅用户主动点击时调用 `PUT /api/codex/settings?connect=1`，核验登录与隔离会话后以全关闭的资料权限首次连接，已有授权保持不变。打开页面和 `/check` 不创建授权。`backend/codex_windows.py` 从同用户进程、安装记录和快捷方式定位组件，校验控制台程序及发布者签名。连接记录中的 `windows_cli` 仅供本机重新定位，使用前重新校验，不返回给前端。
- `frontend/task-workspace.js` 和 `workbuddy-tasks.js` 复用工作区、任务详情与历史。常用排序、保存偏好和用户主动保存的指令按智能体保存在本机浏览器。建议仅匹配当前输入及文件名，切换保留草稿，仍须用户发送。各智能体的 `/tasks/preview` 接口使用当前智能体的日程、文章或期限读取权限。期限速览合并保全、上诉和异议记录，按到期日升序分页，只查本机今天至第七天，有案件概况权限才附案名。速览只返回列表，分析文章时按用户点选的 ID 读取正文，避免入库顺序变化导致错发。
- 快捷操作和侧栏复用 `task-workspace.js` 的 `journalPage`。快捷操作按当前智能体和账号，从有效任务与排除活动副本的本机历史中按 `created_at` 取最近一组对话，不应用历史筛选。点「查看全部对话」打开未筛选的历史首页，侧栏「任务与历史」保留原筛选及页码。历史可按原案、材料、任务类型、收藏和文稿标记筛选，保存副本作为筛选项，操作明细单独查看。用户选案或搜索时，按各连接独立查询本机摘要，点击匹配数才带着筛选条件切换，不在智能体间转交对话。文稿按需读取并复核版本，单份直开，多份由用户选择。
- 「任务与历史」默认合并当前智能体的临时任务和已保存问答，临时任务在前，按同一任务的保存键在历史分页前去重。连接器的 `journal_tasks` 按会话选取最新一轮，取消续问后回到已保存的问答或仍有效的上一轮临时任务。进度轮询另保留首次任务的取消回执。文稿与拆分目录按原任务绑定或保存记录重新校验，续问不延长文件授权。沿用本机同源任务接口，`search` 搜索用户要求、公开问答和材料名，`X-Stella-History` 仅在列表需要时提供短摘要。按原位置还原交回结果。用户在问答下方发送后，`/tasks/continue` 按账号、智能体、保存键与版本复核。有明确绑定的可回复线程走原 `reply`。跨期由 `task_results.continuation` 仅带入可见问答文字（最近 60000 字符），另开隔离线程，原件和业务操作均不恢复。WorkBuddy 通过短期交接让用户在客户端确认。新回复沿用原记录、成果、收藏和到期日，正文变化使原客户端读取许可失效。通过 `trace` 和 `activity` 按准确绑定往返，推测关联不取正文。回执只保留必要的展示信息和本地编号。`activity-file` 点击后根据操作编号、清单位置复核材料权限、所属案件、文件记录及摘要，调用既有案件文件定位入口。案管识别按表单区分，跳转功能页不代表识别已保存。
- `backend/task_results.py` 按智能体在各自的连接器目录维护 `results.sqlite3`。Codex 和 Kimi 临时会话的材料授权最长 2 小时，服务重启后结束。WorkBuddy 的材料授权最长 30 分钟，临时恢复记录与成果库独立。新任务默认长期保存，`X-Stella-Retention` 可选 always、7、30、temporary（兼容空值），仅本次临时选项在发送成功后复原。`X-Stella-Layout` 记录 Word 版式。选择保留时从创建开始按任务摘要键更新同一行，交回立即保存，结束时补全对话。只保存结果、任务要求、允许的对话与必要的元数据。起草文书保留方案或案件与本机版本引用，按当前账号和原智能体核对版本。原件、临时文书文件、任务令牌、工具参数、审批对象不入成果库。查询、启动及定时清理非收藏的过期副本。复用已有任务操作路由的 save、history、saved、modify、saved-export。操作明细仅按任务摘要键关联，无法推断旧记录正文。
- 历史检索从同库 FTS5 索引筛选，再按可见文字核对。首次建索引时包含原有记录，之后随新增、修改和删除更新。SQLite 不支持 trigram 时使用原文本检索。设置的储存管理通过本机 `/tasks/storage` 按当前账号统计内容字节数，按创建日期、案件和任务类型预览。确认清理时在同一事务内重新核对账号、预览范围和内容，跳过收藏与处理中的任务。清除对应的保存绑定，保留原件、业务文件、操作摘要和有效期内的临时任务。
- `interrupted` 默认为 0，兼容已有成果。未完成副本只在本机任务历史呈现，有活动任务时优先使用实时状态。刷新通过按智能体区分的 sessionStorage 记录摘要与当前授权列表匹配，不存正文或任务令牌，不重放审批或业务动作。私有 Mac 服务自动切换版本前复查 HTTP 请求、在线任务、临时文件与 WorkBuddy 恢复状态，等待任务安全结束或自然到期。
- `backend/codex_history.py` 仅在用户开启客户端接续时调用 Codex CLI 注册本机 `stella-history`。独立的 `codex_history_stdio.py` 只访问 `POST /api/codex/history-call`，此端点与 WorkBuddy 传输一样使用回环地址和独立凭据校验，拒绝浏览器及转发请求。在同一账号和授权下只读逐条分享的结果或按随机编号领取的临时内容。内容更新后需再次分享。更改连接权限、断开连接、关闭读取均使旧授权失效。交接内容留在内存，按页取完、来源到期或最多 10 分钟后清除。打开新对话仅预填通用指令和编号，不恢复隔离线程。补充材料与交接通过 multipart 的 supplement、handoff 提交。
- 任务中心在展开模型菜单时按需读取当前连接器的目录。Codex 和 Kimi 的追问与思考强度菜单共用同一刷新流程。关闭菜单、切换智能体后忽略迟到的响应。目录没有后台轮询。
- WorkBuddy 的 handoff_models 可附带白名单字段 credit_multiplier、efforts、default_effort、context_windows 和 default_window。缺少窗口档位时可单列 max_input_tokens 输入上限。以上仅用于展示目录信息。繁忙程度、实际消耗和会话档位由客户端提供，任务仅保留模型标识及名称。
- 快捷操作中心以快捷操作 ID（案件工作流使用 workflow ID）区分默认模型。三个智能体的 settings 以及 Codex、Kimi 的连接检查返回 model_defaults。本机 POST /api/{agent}/tasks/model-default 逐项校验并原子更新各自连接器目录的 quick-models.json，只保存操作和模型标识，空模型清除该项。已指定时发送区改选仅本次生效，未指定时沿用浏览器原有偏好。显式复用的 Codex 或 Kimi 指令可携带当次模型。发送仍走原有模型请求头与权限检查。
- 已连接的 WorkBuddy 设置以 handoff_models 返回本机产品缓存中任务模型的标识与名称。浏览器按建案、立案、其他任务分别保存偏好。WorkBuddy 新任务可带 X-Stella-Model，后端对照目录校验并绑定到该任务。指定模型时先打开 workbuddy://home，短暂等待后重新检查授权和待领取状态，再打开唯一一条携带任务编号及 model 的链接。跟随 WorkBuddy 时直接打开任务。requested_model 仅表示预选名称。复制指令不含模型或思考强度。实际选择以 WorkBuddy 发送时为准。
- Codex 任务中心通过 `POST /api/codex/check?models_only=1` 读取 `model/list`，保留旧的 `models` 列表并提供 `model_options` 中的模型名称、可用思考强度和默认档位。新任务使用可选的 `X-Stella-Model` 与 `X-Stella-Effort`，本机只记忆新任务偏好。继续对话可通过 `reply` 的 `model`、`effort` 调整后续轮次，执行中的补充要求沿用当前参数。
- stella_read_task 的 overview 返回附件页码范围，find 可按原生文字定位并续查，不计作已读。普通分析 PDF 仅登记物理页，按请求解析文字或页图，在锁外渲染后复核任务和授权。普通结果可随时交回，写入和结构化草稿按实际已读页集合核对。临时附件仅供本次任务，Codex 和 Kimi 活跃追问沿用原授权。研究来源为可选范围，检索结果可分页，Codex 和 Kimi 的研究正文读取须同时满足权限和同类命中。
- backend/codex_modes.py 为任务中心新建的 Codex 任务默认请求原生能力，在独立临时目录中使用工作区写入、网页检索和按需审批。隔离模式仍适用于旧客户端。完全访问须经同源页面单独确认，凭证绑定授权、任务内容和选材信息，两分钟内单次使用。续问沿用线程权限。原生工具可以读取工作目录以外的文件，Stella 接口授权仅约束 Stella 数据入口。命令和插件确认只接受单次，权限扩展最多本轮。用户选择的普通附件和按需调阅的原件只提供副本。交回文件只按任务临时下载，不进保存的回答或历史连接。
- Codex 隔离会话要求显式传入 baseInstructions 和 developerInstructions。前者仅标明智能体并尊重用户偏好，后者说明任务协议与授权。用户和智能体消息完整保留，进度独立淘汰。单次任务要求最多 1 MiB，普通结果不按字数截断，连接器按报文大小拒绝超限传输。
- 任务中心导入文章时，clean_ai_summary 只复用内容清理和异常检测。摘要不受 AI 增强的编号和长度模板限制。原文引文、重复结论、智能目录和待审核状态仍按知识库写入接口核验。
- 从任务中心发送建案或立案任务后，工作区仅在对应 iframe 内存中关联智能体与任务编号，复用同一任务页，保留其他表单。原页通过各自授权的任务详情接口读取进度。隐藏时暂停轮询，重新显示时刷新。只统计成功返回的不同材料片段，目录与检索不计入阅读量。最近十份读完的材料保留时间，Codex 和 Kimi 可显示公开消息。
- 新建案件抽屉复用 case-intake.js 的原生核对卡片。点选委托人后仅预选未手动决定的项目，任务中心跳回同一页。保存时按保留的当事人重算委托人下标，reviewed_draft 通过原草稿校验和同一任务的幂等确认，独立页旧版选择仍兼容。
- 建案材料使用 stella_read_task 原授权和审计通道。交付进度与委托人选择、最终建案确认分开。
- 立案复用原有保存审批和本地任务回执，按回执编号载入原生表单并逐项回填。此路径不调用 Stella 的识别模型，不启动官网写入。
- Codex 和 Kimi 建案沿用委托人选择和确认流程，新增待办、收录文章和归档材料逐次审批。立案仅回填待核对的本地草稿。手机接入和定时任务仍走 WorkBuddy。隔离模式下研究任务只可选择本地来源。
- 任务详情和建案、立案进度共用 task-progress.js 的决策说明。操作范围以实际请求为准，插件原话和模型说明单列，技术详情默认折叠。普通命令、运行中输入、本人确认、联网、文件改动与本轮授权分别说明风险和拒绝后果。无法核实的权限范围不授权。未设置偏好时，首次核对案件材料可选择本机长期保留、保存 7 天或仅临时使用，完全访问另行确认。
- 原生和完全访问任务可用 stella_preview_document 检查任务目录内生成的 DOCX。限定本机程序读取临时副本，按文件摘要和页码只缓存最近一次结果。识别到仅预览本任务文书的快速查看请求时，拒绝原命令并改用内置检查。首页缩略图和结构核验不能代替逐页视觉检查。只读续取同一缓存原文和核对已归档回执无需重复审批。保存前仍核验账号、任务和输入。

## WorkBuddy local connector (2026-11-24)

The explicit connect action registers a local stdio MCP tool with WorkBuddy.
A small version-independent launcher uses the existing Python installation and
the already-running Stella service. Supported desktop launchers can wake
Stella on connection refusal. The service binds every tool call to the current
runtime's revocable bearer and selected scopes. The token and launcher stay
under that runtime's ignored data directory; WorkBuddy receives only a command
configuration. Local article and approved knowledge-card retrieval reuse the
library logic inside a read-only snapshot. Case and schedule queries return
only their allowed fields. The settings list uses the shared extension card.
First successful registration can request the installed WorkBuddy desktop app
through a same-origin, loopback-only launch route with a fixed app identity.
GET and PUT settings report the local grant (`enabled`) separately from the
matching WorkBuddy entry (`registered`). The read-only check distinguishes
`registered`, `missing`, `unavailable`, `conflict` and `invalid` in `connection_state`.
A match does not verify trust or login inside WorkBuddy. A revoked grant with a
matching entry opens permission selection. A browser preference can remember
that the user chose limited access. It never authorizes a tool.
Shell 410 caches the guide to finding, pinning and using the separately installed
Skill, and the custom MCP setup guide. Eleven read scopes and four independently opt-in add operations govern the custom
MCP. New scopes default to off for existing profiles. Expanded resources use
fixed read-only queries and paginated results, with index-only file text and
saved local invoice export metadata. Personal Center remains independently
locked. Schedule aggregation groups complete results by type or month.
Schedule details keep the 12-row default and expose `next_offset` for continuation.
The article-details grant includes `recent_articles` in `stella_read_records`.
It projects collection metadata ordered by timestamp and ID, ignoring UI pins.
`article_text` accepts `article_id` or the legacy `record_id`. Registration
recognizes an older directory alias only when it identifies the same launcher
filename and runtime connector directory. The independently installed Skill
uses its own login and is outside the MCP permission and revocation boundary.

The local task center lists reads, writes and connection changes. The Skill's
client identifier is an attribution hint on authenticated local requests only.
It confers no authorization. The history route is restricted to the local UI.
The runtime connector directory stores summaries and write receipts in a
separate SQLite file. A unique per-grant, per-tool request key is reserved
before execution. Identical successful retries return the original IDs. A
conflict, failure or interrupted execution does not silently retry a write.
No request body, attachment, prompt, query string or credential is retained.
Read and connection history is periodically trimmed to 5,000 unkeyed rows.
The browser-only history groups events before pagination. An additive
activity_task table in the connector database maps receipt IDs to opaque
handoff keys and optional linked case IDs. Standalone write retries share
the same per-grant operation key. A read-only fallback marks inferred
legacy groups only after a matching handoff and pickup within the task
lifetime. Overlapping starts stay separate. Independent shortcut launches
are folded per day and label, never counted as executions.
Category and operation kind can match an intermediate step. Status uses
the last step. POST /api/{workbuddy,codex,kimi}/activity/search accepts keywords
and/or an exact positive case_id in the request body. A matching task binding,
case link, linked todo or returned case ID on any step selects the complete
group before pagination. Keywords search only projected local metadata.
The task center keeps the selected case across temporary tasks, saved results,
favorites and operation history. For a confirmed intake, the write receipt
supplies the new case ID before local result retention. Task type filters use
the fixed catalog title for actions sharing the custom task kind, independently
of the workflow keys used for workbench delivery.
A read snapshot combines connector receipts
with existing local filing jobs in the server-assigned WorkBuddy namespaces.
Filing rows identify local form preparation only. The court submission state
is outside this history. Page details use the saved summary and bounded local
lookups for linked titles, file names, case numbers and filing metadata.
Raw receipts, filing facts and credentials stay off the response. The temporary
browser task list can also show the associated or proposed case title.
The four tools directly add cases, text or public URL articles, todos and individual files
without an approval queue. They cannot replace a folder binding or change an
existing record. The read-only bulk action preserves saved writes and pending
write selections. A separate explicit full-access action describes and saves
all eleven reads and four additions together in one request. Submissions allow 6 MiB transport frames for up to 4 MiB of file bytes.
Ordinary reads and responses retain the 64 KiB limit. A selected task page can
return up to 2 MiB including one JPEG. Submission frames can contain a case draft.

The task center and new-case drawer share the same local shortcut catalog. Browser
requests to /api/workbuddy/tasks create or inspect temporary work. The launcher
prefills a short instruction and a random task identifier. Free text, paths,
filenames and case data stay out of launch URLs. Users send the draft themselves.
Copying a shortcut alone retains direct conversation behavior. Copying the
composer short sentence carries the task identifier without launching WorkBuddy.

WorkBuddy tasks last up to 30 minutes from creation, with at most six
active and sixteen total. Only the browser can list, cancel or confirm them.
The connector checks the original grant and identifier for stella_read_task
and stella_submit_task. Updated clients expose complete temporary copies of selected
uploads. Older clients retain the text and image protocol. Archive requests bind the supplied originals to the selected
case and file identifiers. Existing write tools use the request key and actual
receipts. A staged case becomes a draft. Saving it requires an explicit browser
choice of clients or an unassigned decision and confirmation.

WorkBuddy recovery uses sealed local manifests and a separate material file in
the connector runtime. Revalidate the grant, original deadline and temporary
directory identities on restart. Do not replay interrupted writes. Revocation,
cancellation and expiry invalidate recovery. Ordinary file copies and draft
documents remain in task-owned OS temporary directories. A separately sealed
directory receipt lets the service check folder identity and clean up these copies
even after grant loss. Unverified directories are left untouched. Codex and Kimi sessions end on
service restart. Each agent keeps a separate recent index in activity.sqlite3
with only digest, owner, fixed task type/title and creation time. A same-origin
list with X-Stella-Recent=1 adds past metadata keyed by exact task digest.
Use this index for notifications and restoration. Only the shared journal lists
tasks. Keep operation-only receipts in the activity view. Saved bodies are fetched
on demand with the original account check. Never infer a task from similar names.

The existing workspace watcher uses a per-tab launch timestamp, never a stored
task ID, to resume after reload. On first successful stella_read_task pickup,
workbuddy_return.py requests OS focus only from a foreground WorkBuddy instance.
The same-origin apex:workbuddy-tasks event carries {items, past}. The frame also
accepts the previous live array. Show only matched operation receipts, including
optional task_id on supported standalone reads. Keep notifications generic and
out of the public message feed. The bridge retries only refused connections and
the explicit pre-dispatch runtime restart gate.

On loopback, the workspace accepts version 1 `apex:workbuddy-draft` only
from its active same-origin case, file, archive, workflow or filing tab. The
payload is a draft with an allowed kind and, for case-scoped tools, the tab's
caseId. Filing includes filingType, path, subfolders, browse, bound and optional
selected relative paths. The host's own AI and knowledge controls pass text
and supported sources directly. An in-memory slot on the single task frame
holds the latest request until the composer is ready. No source data enters
a launch URL or saved tab data. Opening an entry does not run an instant
shortcut or create a task. Changed drafts require an explicit replacement.
The filing inventory rechecks the case binding and selected directory scope.
Existing checkmarks transfer by relative path, excluding newly discovered files.

Case workbench AI actions send an in-memory `case_workflow` draft with workflow,
caseId, caseTitle, paths, text and an optional plain-text attachment. The task
center and its seven case shortcuts use the same editable goals. They submit as
`custom`, without AI Enhance presets, native ranking, OCR settings or model
budgets. Explicit paths go through case-scope and recipient-specific case-review.
An automatic file choice in the native diagram tool grants no folder access.
The server validates options.workflow against CASE_WORKFLOWS. It labels the
handoff without placing case titles or request text in the launch URL. The local
case-results operation lists live and saved summaries by agent, current grant or
owner, case ID and workflow. The case-record operation rechecks grant or owner,
scope and workflow on every read and promotion. task_case_output.py validates
structured replies and supplies the same records and file writers as native AI.
Each business page owns the only result view and toolbar, with inline author
attribution. Never add a separate task card or embed another workbench for
an extension. General answers open in AI Enhanced with the normal attachments.
Filing, intake and write actions use their original review and receipt flows.
Viewing does not save, overwrite existing work or call a model again. Explicit
edits or case exports can create a separate normal record under a stable ID.
Temporary replies expire or disappear on restart. Only structured workbench
outputs enter the business pages. Never infer events from Markdown tables.
For case_visualization, options.diagram_templates carries explicit template IDs.
An empty array requests automatic choice. A recommendation-only request returns
ranked entries for the native template selector. task_visualization.py supplies
template guidance, checks one result per template and reuses the native layout
validator. The stella-visualization-v1 result is a JSON string containing
diagrams or explicit material gaps. Source names and quotes are display-only,
never trusted as native verified citations or file handles. Only a unique match
to an authorized, unchanged local source can enable its preview. The native
visualization page owns the diagram canvas and file export controls.
Native submissions, reviews and exports keep their existing routes.

AI Enhance passes a selected article's ID and display title in the in-memory
study draft. On explicit submission, both agents accept `article` in
`options.sources` with a positive `article_id`, mutually exclusive with
`knowledge`. The server checks `article_details`, looks up the title and plain
body by ID and delivers the text through sequential task pages. The agent
cannot use this source to query other articles. An unavailable or empty article
stops preparation. Removing the selection leaves full-library search off.

Recent task results and messages from Codex and Kimi use the AI panel's Markdown renderer
without interactive AI-history citation markers. Copy preserves the source.
The existing per-agent export operation checks task access and exports a stored
result or a revision-matched reply from Codex or Kimi as Markdown or formatted Word. It
never needs a new AI conversation. The AI panel's Word picker and saved layouts
are shared. Download-center case saves require an explicit destination choice.
Knowledge packages retain their original ZIP behavior.

The composer uses ApexCasePicker and the same question definitions as the
AI panel. Study tasks record the user's source choices. A scoped task read
can retrieve knowledge snippets, published Fada answers and indexed passages
from the selected case. The connector checks the grant on each read, requires
each selected searchable source to be queried, and keeps references to hits for
the optional Word package. WorkBuddy handles analysis and any external search.
Study and custom tasks direct external searches to authorized WorkBuddy MCP
tools without forwarding Stella provider settings. Only selected local sources
are valid for stella_read_task. Stella cannot verify external tool execution.

For filing, only the local browser selects folders, lists files and chooses
the versioned entries for a new task. The task center defaults to automatic
selection of the civil or enforcement template. Only selected documents inform
this decision. A linked objection-suit case type can resolve an otherwise
unknown automatic selection. Mixed or unclear selections require a choice.
A complaint without an enforcement application corrects the former enforcement
default. The server rechecks main document categories and scanned application
transcripts before saving. The connector receives file identifiers
and selected content. It can return reviewed fields and classifications, never
paths, payment confirmations, court identifiers or submission commands. The
server checks the file versions and maps each identifier exactly once into a
new local automated_filing_jobs record. A receipt opens the corresponding
review tab by job_id. The job persists after the temporary task expires.
Execution applications retain the filing workbench's original-section and
version checks. The user initiates any official draft write in the workbench.

Mobile instructions use
WorkBuddy's same-account desktop connection and a user-pinned conversation.
Stella does not create a remote endpoint or change the device's permissions.
The Stella capture conversation treats public legal links as knowledge and
private pleadings as case intake, with choices for ambiguous shares. Article
creation accepts a URL under the existing grant. Public retrieval checks every
hop, pins public addresses and never opens an authenticated browser. Missing
text and uncertain intent fail before insertion and allow a corrected retry.

Desktop, phone and standalone callers use Stella's web importer to parse
the public response. The WeChat fetch budget allows 12 MiB for its page shell.
No embedded image fetch, JavaScript execution or authenticated session is
needed. The sanitized HTML and byline stay in the local request cache. Only
text and a bounded list of heading hints reach the WorkBuddy conversation.
These responses are transient, scoped to the grant and operation, limited to
eight sources with a 20-minute validity period and excluded from receipts.
Final submission reuses the source and request IDs. The managed launcher
requires WorkBuddy's outline, summary and knowledge extraction. Verified
headings bind to blocks and line breaks in source order. Positions and the
content hash in app_preferences let the reader and offline snapshot use those
levels without modifying the HTML, citation offsets or duplicate key. Edits
invalidate the positions. Plain text is identified in receipts. The article,
outline, paragraphs, verified evidence, pending claims and completed WorkBuddy
job commit together. A rejected analysis
can be corrected under the same operation ID. No provider fallback is scheduled,
including for unresolved taxonomy matches on this imported revision.

The WorkBuddy stdio launcher advertises article_worker=stdio-v1 to the local
service and runs a one-shot BGE worker after commit. Only a successful receipt
under the current grant and request can select the article. The worker uses
the shared CorpusIndex with read-only business data, writes to the disposable
local cache and verifies article and card readiness before returning success.
Retrying a receipt can finish indexing without repeating the insert. Legacy
launchers keep the local queue and rule-based outlines until refreshed.
Pending cards remain ineligible for approved-knowledge search.
The same-origin settings action explicitly installs the pinned BGE encoder if
needed, then requeues the local sweep. No article is sent to the model host.
On startup the generated standalone launcher can be upgraded in place without
changing the existing WorkBuddy registration or grants.

The case tool records parties with explicit representation or an intentional
unassigned choice. Direct WorkBuddy conversations obtain any missing decision
in the conversation. Staged intake obtains it in Stella.
The ordinary case transaction inserts new profiles or links existing profiles
without updating them, checks supplied case data and records each claim.
The contact array uses the normal contact editor's six groups and one row per
contact. Older free-text inputs require unambiguous attribution. Ordinary case
details display existing claims in the memo preview without copying them into
the editable memo. Series claim editors and storage remain unchanged.
The receipt reports counts of verified fields, never raw party details. A 422
during case input validation leaves a failed activity but allows a corrected
submission with the original operation ID. Saved cases expose their basic
details even before client selection. The existing edit guard remains in place.
No business migration, second index, or result cache.

## Unmatched law review (2026-11-24)

Unmatched or failed scans offer scoped keyword searches and optional public
official-domain search. Candidates require a user confirmation; differing titles
require explicit acknowledgment and a refreshed official title check. Official
metadata is only bound after comparison succeeds. The scan reuses the existing
summary glow while keeping real progress and cancellation available. Shell 406
refreshes the updated assets.

## Court meeting minutes review (2026-11-23)

The fixed court sources for the eighth and ninth civil trial meeting minutes
are compared against the library body without pretending they are NPC laws.
Replacement re-fetches and verifies both body hashes, keeps notes and stores a
rollback snapshot; rollback refuses to overwrite subsequent edits. The ninth
minutes may show the separately fetched association database status with its
source and check time. Missing verifiable status stays unknown. No schema change.
Shell 405 refreshes the reader assets without discarding offline data.

## Home law directory and search (2026-12-14)

- `GET /api/national-laws/directory` reads active articles and national law links.
  `backend/library_law_review.py` groups them by legal subject using the official
  title or a local title and filename. Arbitration rules have their own branch.
  The same classifier drives sidebar counts, article filters and offline snapshots.
  This view leaves tags, domains, and the national law update scan unchanged.
  No migration or backfill is needed.
- Directory responses include `branch_order` and `default_order` with empty
  branches. The sidebar omits empty branches. The manager sends the full
  `order` and `previous_order` to `PUT /api/national-laws/directory/order`.
  An empty `order` restores defaults. SQLite serializes the comparison and
  update to `app_preferences.law_directory_branch_order`. Stale writes return
  409 and reload the order. Offline browsing uses the last confirmed order.
- `GET /api/articles` accepts `law_branch=all` or a branch label before pagination.
  The offline snapshot includes `law_branch` and an optional `law_official_title`.
  The sidebar opens individual articles in the shared reader. Saved views retain
  the branch and older snapshots require a refresh before filtering by branch.
- The home search control and settings share `/api/preferences/default-search-scope`.
  Only user choices update that preference. The client serializes writes, retains
  unsynced selections locally and retries on reconnect. Opening a law branch
  reapplies that preference even after a saved view with its own scope.
- An empty first page in All Knowledge or Laws can trigger an automatic lookup
  for ordinary keywords in the all, title and content scopes. Laws also checks
  for a matching title when local results only mention the query. Explicit
  content searches request full text from the national database. Summary,
  notes, author and tag scopes stay local. Personal filters and likely identifiers
  such as email addresses, case numbers and long digit strings require a click.
  The client sends the query to `POST /api/national-laws/search` first. Only
  if it fails or has no matching result does `POST /api/authoritative-legal-search`
  send the query to Bing and filter links by official domain. Only an explicit
  add uses national law import or URL submission.

## National law scan lifecycle (2026-11-23)

Manual and scheduled scans register their task, recover interrupted database records, and support explicit cancellation. Each item has a bounded wait. Word parsing and diff work run off the event loop. Official detail links use the current id and title parameters. Shell 402 refreshes the scan interface.

## Orientation and library law checks (2026-11-23)

The welcome guide in `stella-welcome.js` uses the top layer when available.
Model setup precedes AI intake. Manual entry remains independent. The WorkBuddy lesson
shares the static `stella-local` diagram in `workbuddy-guide.js` with the connection guide.
Each other lesson loads one local MP4 from `welcome-videos/` using a revocable blob URL for
offline seeking in WebKit. Captions and close-ups use the video timeline.
Reduced motion disables autoplay and close-ups. The guide pauses when hidden
and opens a real destination only on explicit request. Returning home or
closing the target form or tab resumes the same position. The dismissal
preference stays local. Windows uses manual SMS import and omits Mac-only
sync tasks. Keep the video and entry URLs in the service worker in sync.

National law
scans accept an optional explicit list of library article IDs, persist that scope
in the scan mode and retain the existing review/apply flow. Unbound candidates
require user confirmation. The library returns a separate `document_kind` for
the reader and collection list. It uses bound official categories first, then
formal titles and promulgation evidence in the preamble. Insufficient evidence
leaves the badge empty. Only bound records supply status and effective dates.
Text comparison ignores formatting and whitespace; same-title search order is
not treated as version order. Missing publication dates cannot establish a newer
version.

## Web article import structure (2026-11-23)

WeChat, Toutiao and selected general-web article containers share the DOM
extractor in `backend/web_article_html.py`. The saved HTML carries source TOC
roles, local anchor references and allowed inline formatting. Search and
summaries read text at block boundaries. The reader derives the sidebar from
actual body headings, and the editor starts from stored structure without
transient navigation links. Legacy web TOC recovery runs at display time.
Article storage, routes and image OCR fallback retain their existing contracts.
The reader adapts full-article web wrappers to the available reading width.
Nested content keeps its source dimensions except when a vertical scroll box
needs to expand into the page flow. Existing web imports with a matching scroll
prompt and constrained prose reflow in the reader; the stored body and its text
positions remain intact. Editor saves retain stored wrapper styles. When
numbered case titles lead into repeated case sections, the
reader builds a case-level outline and joins split titles in the navigation
label. Promotional and source headings are omitted from the sidebar. Search
snippets open the same tab reader as article titles and scroll the body to the
hit. The link inbox reuses the summary glow and opts into progress events on the existing URL
submit route. JSON remains the default for other clients. Phase messages are
emitted by the corresponding server operations, including a WeChat fallback
when it runs. The terminal response reports the saved rule summary and whether
an AI update is queued. Shell 397 refreshes the cached reader and inbox.

## Settings storage and backups (2026-12-27)

Expanded accordion headers pin inside the settings scroll container. Reload
restores the storage scroll position after its asynchronous inventory loads.
The storage report counts logical bytes once per canonical regular-file path
across the runtime and configured roots, including active SQLite sidecars and
recognized scheduled/rollback backups. Known maintenance archives, local
retrieval models and the current database's search indexes have separate
protected entries. Independent source checkouts and links are skipped.
The compact inventory sends source summaries. The management gate protects
searchable, largest-first file pages for reviewable categories. The AI
conversation summary is a separate view of data already counted on disk.

Only Python bytecode, Swift compiler caches and recognized court browser
caches qualify for one batch. The server validates the full category set,
rechecks each file before removal, serializes batches and holds the court
browser guard during removal. It reports results by category. Business
attachments sharing the uploads folder are excluded from original-file
cleanup, which rechecks preview revisions. Browser article snapshots and
shared images have their own estimate and opt-in action. The page invalidates
in-flight snapshot refreshes and preserves unrelated keys and pending uploads.

Backup management joins the existing scheduled and rollback inventories. Both
retain the original filenames and expose optional display metadata and file
revisions. Files without a recognized creation timestamp display modification
time. Scheduled Mac backups stage and verify SQLite snapshots before publishing
them to the existing archive directory. Windows continues to show source-update
rollback points from its existing runtime. Shell 386 refreshes the assets.

## Page search shortcut (2026-11-22)

The host and same-origin workspaces share the search shortcut resolver. The
foreground dialog takes precedence over the current tab. Standalone pages also
use the shared listener. Repeating the shortcut blurs the current search field
without changing its query. Offline shell 385 includes the shared script.

## Workspace sidebar (2026-11-22)

On desktop, the host uses the selected tab to switch between the home directory
and the shared compact navigation. The desktop collapse preference also applies
when the home sidebar is manually collapsed. The rail delegates clicks to the existing
sidebar entries, opens the same directory in a floating panel, and uses one
tooltip viewport for all trigger labels. During desktop sidebar motion the
article grid defers tag overflow measurements until the final width, including
when the user reverses the animation. The mobile drawer and tab restoration
keep their existing state model. Offline shell 384 caches the current rail and case-workspace assets.

## Court Online Service window activation (2026-12-14)

The dedicated browser runs independently of the backend. Shutdown disconnects
Playwright and leaves tabs open. On startup the scheduler can reconnect to the
active profile's exact local DevTools WebSocket and restore filing handlers
without launching, navigating or focusing a window. Reveal preserves the
current page. Reauthentication uses a new tab if a document is open.
Cache cleanup waits for the user to close an active window. Explicit logout
or account switching closes the connected dedicated browser through CDP.

Scheduled sync and keepalive use an existing court session. An expired session
updates the in-app status and waits for the user to open the portal. Chrome launch
and foreground activation belong to explicit login, reveal, and portal actions.
Saved credentials and profiles are reused. The legacy auto-login settings field
remains readable and writable for compatibility. Shell 370 refreshes the settings
page assets.

## Mac overlay backdrop (2026-11-19)

Marked masks declare `--stella-overlay-blur` next to their existing browser
material. The native overlay guard observes openings in the host and same-origin
documents. A mask requests one viewport crop from the loopback-only
`overlayBackdrop` bridge. WebKit captures at up to 192 points per side before
Retina scaling, and Core Image applies Gaussian blur to the small raster before
encoding it. The mask releases the result when it closes or its tab is hidden.
Capture failure, external embedded documents, reduced transparency, and older
shells use the tint fallback. The Personal Center lock is opaque and never
requests a backdrop. Shell 369 refreshes the assets without changing offline data.

## Generated letter seal applications (2026-11-19)

Both generators use the existing submit-and-approve route. A confirmed MingSi
application ID is saved before approval preparation. A timeout in later calls
keeps the submission pending and tells the user whether approval was attempted.
A successful approval response records approval directly. Concurrent requests
reserve each generated artifact once, and matching repeats return the saved
result even after the generated bytes expire. A save timeout without an ID
requires checking MingSi before resubmitting. No schema or route changes.

## Windows workspace and startup (2026-11-21)

Tauri uses the primary monitor work area in logical pixels for the initial window.
WebView2 lays out the shared home page within its actual content area. The Windows
toolbar keeps a fixed-size update icon with accessible status labels. Statistics
settings live under System and Support. The Windows ICO uses the same opaque tile
canvas as the Mac icon, with transparent edges around the rounded tile. The Windows source shell starts loopback service directly.
A clean checkout at the same revision reuses its ready marker and skips the SQLite
backup. Changed, dirty and unknown revisions still require a verified backup before
backend startup. The existing Windows health sampler runs independently of startup
readiness, and the update check runs after the workspace opens. Legacy installed
clients retain signed launch validation and explicit maintenance.

## Frontend display layout review (2026-11-17)

At viewport widths up to 1000px, the AI composer places text, selected files,
file actions and reasoning/Send in independent grid rows. Attachment chips retain
their local scrolling; action buttons wrap. Existing menus and send behavior are
unchanged. Case-file grids use a zero-minimum content track; header titles have
a two-line preview and the complete name as a tooltip. Its toolbar retains
intrinsic control widths inside the existing horizontal scroller. Invoice actions
and scanner settings wrap; long dialog/selected-case text can shrink and wrap
without displacing actions. Reminder-card file actions retain their own width.
Changes are scoped to these components rather than document typography or a global
overflow rule. Shell 363 and the regenerated stylesheet refresh cached resources
without clearing offline data. No API or database change is required.

## Subcase editing and lifecycle reliability (2026-11-17)

The subcase editor retains each number row's four procedural dates as row metadata,
including during reorder. Editor/detail loads use a shared side-panel request
sequence; saves are bound to their original workspace and editor session. Repeated
child saves and batch actions coalesce. Late inline adds, common-field saves and
column saves cannot mutate another workspace. Successful writes refresh the
existing offline snapshot even after navigation.

Automatic child codes skip occupied manual and deleted-row codes. Series deletion
leaves already-deleted rows and their pre-delete state intact. Lifecycle batches
use one existing series endpoint and commit before calendar effects. The ordinary
case route registrar returns its existing clear/sync calendar callbacks; main passes
them to the series registrar through an optional calendar_hooks argument. Child
and parent lifecycle routes reuse these callbacks, without a second calendar
implementation. No API route, database schema or stored-data migration changes.
Shell 361 refreshes assets without clearing offline storage.

## Series child contact editing (2026-11-16)

Legacy contacts mapped from main-table cells enter the existing contact editor
as editable rows, with stable IDs derived from source column keys and matching
display selections. Opening or cancelling edits does not mutate the child record.
Only an explicit save persists them through the existing contact serialization
and child PUT route. Saved selections prevent duplicate fallback rows and retain
explicit deletions. Ordinary cases, series common contacts and hearing views keep
the shared renderer. Shell 360 refreshes assets without clearing business storage.
No route or database migration is added.

## Case and reminder editing reliability (2026-11-16)

Manual reminder PUTs update the addressed row without content-based merging or
replacement. IDs, source keys, completion metadata, local links and hearing ledger
identities remain stable; explicit empty notes/contacts replace their prior text.
Missing rows return 404 and explicit case IDs are validated against the case archive.
Manual creation uses independent source identities while retaining the existing
duplicate-content checks. Different todo recurrences remain distinct. No migration
or route change is required. Editor saves coalesce repeat clicks, and asynchronous
detail/section loads and save results are fenced to the requesting editor. Folder
bindings finish for the originally selected case folder even after navigation;
successful case saves schedule a fresh offline snapshot. Shell
359 loads the updated assets without clearing offline records or pending operations.


## Fada AI workspace alignment (2026-11-16)

Fada opens the existing AI Enhance workspace through `apex:open-fada-ai` v1
with `{context: {type: "fada", ids: null | string[], title}, question}`. Only a
registered same-origin Fada iframe may request this action. Standalone pages
use a one-shot `open_fada_ai` launch parameter. Null IDs mean the full corpus;
an empty list means no selected items. Filtered and single-item selections are
frozen at entry, including procedure and note searches. The existing `/api/fada-ask`
retains legacy scope forms and adds the common cancellable request, reasoning,
Skill, memory, context, progress and artifact fields. It never expands an empty
scope or cites unselected records. Citation quotes are checked against provided
original text; absent quotes do not become automatic citations. Fada conversations
use separate scope hashes inside shared database history; the old browser history
is removed only after successful import. Model menus, input controls, files,
presets and exports remain the shared workspace implementation. No migration or
new polling timer is added.

Batch 27 follows the regular answer, AI and case-link workflows. The runtime
cache can hold the verified court text, while the bundled corpus carries marked
summaries and the source link to supersede faulty older cache entries. Restating
the same question can preserve its ID. Replacing a different question retains
the historical ID for its notes and existing case links. Saved AI conclusions
for a revised source require a matching source revision.

## Settings refresh state (2026-11-15)

The settings overlay saves its active category, expanded section, search and scroll
position while it is open. Session storage is used for the current window, with a
local fallback in the macOS shell where document navigation may skip unload events.
A browser reload or the shell's changed reload token restores the snapshot after
normal tab restoration. Closing settings clears it; an explicit reset or ordinary
navigation does not reopen it. Shell version 357 includes these frontend assets.

## AI workspace reasoning (2026-12-17)

`GET /api/ai-ask-models` can include ordered `reasoning_levels` and a
`reasoning_default` for each provider-qualified model. An empty choice keeps
existing request defaults. The slider and named presets use the same options.
The server checks the selected model and effort again before sending. Explicit
effort applies to the answer and designated public-case research stages.
Fallback stays on the same provider and requires the selected level.

`ai_reasoning.py` maps choices to the endpoint's toggle, budget or effort.
The private catalog cache accepts bounded Go capability metadata. Only known
first-party Go routes can switch between Chat Completions, Responses,
Messages and GenerateContent. The catalog cannot set an endpoint.
`ai_messages.py` and `ai_generate_content.py` normalize text and usage for
streaming and ordinary calls. Custom Chat Completions and
Responses providers can declare `reasoning_models` by exact model ID.

## First AI connection (2026-12-20)

The AI API page uses the provider catalog's `setup_supported` flag for official
DeepSeek and Qianwen addresses. On explicit submission, the same-origin
management action `POST /api/ai-providers/{provider_id}/setup` verifies the
selected model with a short test before saving a new local key. It reuses an
existing key without replacing it. Redirects and arbitrary endpoints are
disallowed. Only `enable_model` may unhide the recommended model and only
`make_default` changes the global default. A changed configuration during
verification aborts the save. The existing API manager handles custom
endpoints, key replacement, purpose overrides and model visibility.

## AI model discovery (2026-12-16)

The settings and AI workspace read the shared catalog immediately. The same-origin
management action `POST /api/ai-providers/sync-models` refreshes expired entries
after 30 minutes. `force=true` requests a manual refresh and `ask=true` returns
only the existing AI workspace projection. Built-in models remain available for
compatibility. Only configured built-in catalog APIs receive their own Bearer
token at their original endpoint. Public DeepSeek version and Qianwen text tables
are read without credentials. Custom model lists stay under user control.
A bounded private `local_ai_catalog.json` cache stores validated IDs, labels,
timestamps, source fingerprints and optional per-million text rates from the
existing DeepSeek and OpenCode discovery responses. Explicit default and purpose IDs remain
routable if the cache is missing. Qianwen uses its own `qianwen:` prefix and
the pay-as-you-go Chat Completions endpoint.

The same-origin settings iframe dispatches `apex:ai-models-changed` on the
parent window without a payload. A visible AI panel re-reads its options.
New models and changed versions carry `confirmation_version` in the ask list.
Before the first send the client asks for confirmation and remembers acceptance
in local storage by provider and model ID for that version. Cancel leaves the
draft and history untouched. Previously hidden IDs retain their visibility.
WorkBuddy remains a standalone connector under `/workbuddy-manager`. Its old
model alias is excluded from the catalog, provider counts and SCNet checks.
Legacy defaults use the prior fallback if set, otherwise the application default.

## AI purpose defaults (2026-11-14)

Purpose-specific models retain explicit user selections. Unset purposes follow
the current global default model, including the fallback purpose; a separate
fallback therefore requires an explicitly selected different model. The AI API
management page starts with purpose settings collapsed. No stored preferences
are rewritten by this change.

## Article reading layout (2026-11-10)

The article reader sends numbered text fragments to the configured summary model.
`POST /api/articles/{article_id}/layout/preview` validates a layout made of group
starts and roles. An optional `hints` list pairs 1-based fragment IDs with
allowlisted source roles and line boundaries. Legacy requests remain valid.
`article-ai-layout.js` collects text separately within nested web wrappers and
retains source anchors, content images, data tables and native lists. It prepares a local
preview, then requests one bounded batch at a time with independent numbering.
If a request fails, the preview identifies the unplanned portion using local
rules. Choosing a view manually prevents a late response from changing it.
The browser assembles the selected groups from the original HTML and
checks text order and existing note locations. The existing content save route
accepts an optional `base_content` for an atomic version check. Committed layout
blocks bypass automatic reclassification. Inline formatting stays in the body,
and note records are not rewritten. No database migration is required.
After model planning, the reader enforces a consistent level for consecutive
provisions, starts numbered subitems separately, and retains in-paragraph
semicolon continuations. Multiple footer cues identify web boilerplate, which
stays in its original text order with separate visual labels and no model reflow.

`article-layout-media.js` checks web decoration locally. Context, caption,
table, gallery and raster checks restrict which individual occurrences are
eligible. The layout preview can remove empty decorative branches and unpack
a one-row borderless cover with a blank color panel. Image choices are shared
between local and model previews. Both paths verify the retained image sequence
before confirmation. Regular text plans contain no image bytes. Only a per-photo
user action sends a `photo` request to the preview endpoint with a bounded JPEG
and neighboring text. The configured summary model must support vision. It sees
the article title and those inputs, with no OCR or model fallback. The only
response is a `photo_role` of `content`, `decorative` or `uncertain`. Errors and
uncertainty keep the image. Saving updates the article HTML only and leaves
image files and other occurrences intact.

In web imports, ordinary block containers inside a wrapping, normal-white-space
pre can be reflowed without relaxing protection for code. Narrow GIF dividers
are checked against their position, nearby text and pixels. A linked WeChat
banner needs both closing cues and image checks. Ambiguous standalone GIFs
remain visible unless individually removed. Animation review stays local.
The preview and confirmed HTML use the same allowlisted paragraph settings.
Only an explicit default choice writes to localStorage under
Stella's `stella.articleLayout.style.v1`. The original view, saved notes, lists,
headings, tables and captions do not receive the prose settings.

`article-layout-presets.js` applies the selected edition to reflowed blocks in
the preview and clean save template. Its palette is scoped to the reading
surface and thumbnails. Paragraph overrides remain independent. Structural
lead phrases use existing text runs, and bylines require matching source
metadata. Reflow unwraps those presentation spans and groups before rebuilding.
Switching editions does not request another plan or change image choices.

Manual image selection uses the original occurrence index in either candidate.
The action and keyboard attributes exist only on the disposable preview.
Manual removals can be restored before confirmation and do not trigger vision.
Selection also works for linked, repeated and image-only content. A completely
empty result cannot be saved. The reader accepts a leading figure or image
when removal changes the first block.

## Public case source expansion (2026-11-10)

Public case discovery runs a bounded Exa public-index lookup per research round
alongside existing engines and Wikisource. It sends a bounded proposition and
several shorter reformulations,
scopes results to court and archive hosts, and reserves four original-page reads.
The public index supplies URLs and vocabulary for refining uncovered paths.
Independent original-page identity and evidence checks remain required.
Network, response and quota failures preserve results from the existing lanes.

Each fact path may also supply two short discovery angles using role, transaction
or decision vocabulary. These bypass anchor concatenation and preserve the
existing fact requirements. Four site groups use different query angles. The
archive collects title hits first, then interleaves the query ranks across up to
three five-document batches. A snippet-only or interrupted pass does not become
a fresh result cache. The reviewer receives bounded reasoning passages and checks
citations against continuous original text. Exclusion can cite an exact title
or factual passage. The macOS embedding installer uses Application Support, with
backward-compatible cache lookup for existing installs.

The existing public case route runs four bounded site-group queries alongside
general web discovery. Court, archive, practice and media groups reserve up to
two initial reads each. Site matching uses returned hostnames, including the
destination metadata of normal 360 results. Retrieval runs record targeted and
returned hosts separately. Scoped requests retain public URL and redirect checks.
Known source pages need a court caption, docket, reasoning and disposition to
enter the judgment pool. Reports, compilations and snippets yield bounded docket
leads. A linked court or archive document can be read during the existing one-hop
lookup, with exact docket verification. Unresolved leads appear separately from
reviewed cases. Spaced legacy docket formats are accepted. No new API or migration.

## Public case research recall and result boundaries (2026-11-04)

Public internet research reserves a broad relation-plus-fact query within its existing
four-query budget, independently of unchanged proof requirements. One fact path can
have four retrieval angles; sufficiently specific relation synonyms do not accumulate
the primary anchor. Rejected compilation pages yield at most three sourced dockets
for one follow-up hop, with exact docket matching before admission. Ordinary 360
search links and snippets supply recall when Google is unavailable. All fetched
leads are ranked before three lookups, and lookup links are ranked before four
body reads. A proxy-only public DNS check for fixed search hosts handles poisoned local DNS without
allowing private destinations; legacy public-web callers keep their validation. At most two
partial matches in open questions show their remaining proof gaps. Directional
requests keep partial and opposite matches in the trace. Pending reviews and actual exclusions
are separate. Missing model rows are disclosed, and an unavailable review is never
a negative legal finding. This adds no provider, database migration or UI entry point.

## Contact sheet row extraction (2026-11-02)

The shared contact sheet source is `frontend/case-manager/contacts.js`. The
organization lookup uses the current case, input and search text when applying
a response, so a delayed lookup cannot reopen or replace another field's choices.

The existing `POST /api/case-manager/contacts/ai-split` adds a `contacts` array;
`contact` remains the first row for compatibility. Each extracted row has at most
one telephone including area code and extension. Person boundaries, procedure
context and explicit respective wording determine ownership; ambiguous lists
are not zipped or guessed. Unassigned numbers retain source text in notes and
emit a review warning. AI hints cannot swap owners or drop source numbers.
Review stage and procedure remain in the compatible department text field.
Smart input preserves paragraph breaks. Both row splitting and smart add consume
all returned rows; the original row keeps its ID, category and pin, and extra rows
receive fresh IDs directly after it. Existing serialization, offline snapshots,
case/series/hearing renderers and saved records remain compatible. Shell v325
updates assets without clearing data; there is no database migration or automatic
rewriting of stored contacts.

## AI enhancement intent planning (2026-10-29)

AI ask routes use a bounded advisory intent pass for complex questions; the main
knowledge-base route performs it before follow-up resolution and routing. Only
verbatim task spans can trigger up to three additional scoped local retrievals.
Other article, direct, case-database and selected-file routes retain their own
retrieval boundaries, with the plan provided as advisory context. Original user
questions and explicit scope remain authoritative. Planning failures are reported;
a bounded post-answer task check reports potential omissions but does not verify
factual or legal correctness. Source status distinguishes failure from an empty
return; candidate retrieval counts do not establish claim coverage. Explicit quote
location does not prove that a source entails a claim. The progress panel presents
actual emitted events and remains visible during streaming; terminal completion
is recorded after coverage review and result storage. Selected-file and knowledge answers can produce bounded text artifacts, delivered through the existing download flow; Markdown/text artifacts can be exported as editable Word without inserting the chat transcript. Skill scripts are not executed implicitly. The composer ignores IME confirmation Enter events. An unsent composer draft stays visible across scope and conversation changes and is stored only in the current window's session storage, with a 30-day freshness limit. Refresh restores exact text; clearing it or confirming a send removes the stored draft, without overwriting edits made while saving.

## Material-first case intake (2026-10-28)

The case drawer keeps a temporary selected-folder session before a case exists.
The existing case-folder card also hosts intake recognition and a hierarchical
file/subfolder selector; directory selections expand only to supported files.
`backend/case_intake.py` reads only selected local files through the existing parser
and complete-file AI reader. Native PDF text is preferred; only necessary scanned
pages and images use a capable model. Visual batches do not repeat native text.
The intake model can be configured independently in AI API management; when unset
it follows the AI Enhance default. OCR fallback requires separate consent. Text quotations are checked against the
extracted text; visual/OCR evidence is labeled for verification against the original.
Suggested fields and parties can be edited directly before user confirmation; original evidence remains visible and changing a party name clears the prior company lookup. Recognition reuses the article summary glow in a bounded wait panel and pauses it when the case page is inactive. The review groups parties, case numbers and other fields with explicit selection states and keyboard focus retained after a choice. Multiple recognized case numbers are confirmed one per row and written to separate rows of the case-number card instead of one combined text field. Intake matches case causes to the shared catalog and removes explanatory notes without stripping official parentheses; a specific execution-objection subtype requires supporting party capacities and corresponding relief. Court and arbitration names must be supported by the selected material, and abbreviations expand only to a unique evidenced directory name. Unmatched suggestions remain for manual review. The grouped fixed stage catalog and explicit custom stages reuse the shared cause picker; fixed options cannot be renamed or deleted. New case creation can explicitly leave the current stage blank rather than inheriting an older case-number type; legacy API clients keep their existing fallback. Selected
parties use the existing client/opponent archive APIs and the folder is bound only
after case creation. A duplicate case title is rejected for this flow. Sessions
are in-memory and expire; no schema migration or temporary case is created.

The intake prompt distinguishes the current cause from earlier and related
cases. For a text or OCR pleading, intake can correct a conflicting model cause
when the same cited pleading unambiguously connects party capacities, current
relief and an objection ruling to the present suit. The review shows separate
verbatim excerpts for that decision; OCR retains its original-review warning.
Visual-only material continues through the model and its marked visual citation.

Native recognition and task drafts share the material guidance in
`backend/intake_materials.py`. A transaction can support a suggested cause
without establishing a procedural role. Contract labels (`material_role`) and
task excerpts (`case_type_basis`) are review-only. A single textual agreement
can supply a missing or broad cause when the relationship is unambiguous.
The shared review derives an editable title from the parties and cause.
Both review paths keep the heading, selection count and section navigation
outside the scrolling drawer body. Choices update in place. The first client
selection preselects named nonclients and populated rows, respecting prior
decisions and existing native field values. Unmatched empty values remain
unselected. Task confirmation preserves the original selection and approval
checks. Neither path persists review metadata as party roles or case notes.

## Runtime

APEX is a single-user hybrid macOS application distributed as `dist/Stella.app`. The AppKit shell
containing one WKWebView. It loads the local FastAPI service at
`http://localhost:8000`. The Python service owns business logic, SQLite access,
file processing, AI integrations, scheduled work, and browser automation.

Article routing lives in `article_catalog.py`, `article_editor.py`,
`article_metadata.py`, and `article_notes.py`. `knowledge_center.py` serves the
Legal Knowledge Center and article relations. One `KnowledgeJobs` instance owns
the extraction and organization queue for the API and article importers.
`article_authors.py` resolves bylines from import metadata, the summary response
and the first knowledge extraction batch. A model suggestion needs a matching
source excerpt. Personal signatures take priority over issuing institutions
and then verified WeChat or Toutiao profiles. Authors remain in the existing
`作者:` tags. An `article_auto_author:<id>` preference identifies replaceable
automatic fallbacks and is cleared on manual edits. Other named tags are protected.
The summary regeneration and knowledge responses include the saved author.
`GET /api/articles/{article_id}/summary` returns only summary and author for
bounded background refresh after import.
The extraction worker commits verified evidence and progress together. Retrying
a partial job resumes at its next batch if the content hash and batch count
still match. Structured output recovery is limited to the affected batch.
The reader shows only current, verified evidence for non-rejected, non-merged
claims. Its `outdated` flag separates prior-revision jobs from current errors.
`main.py` assembles the routers, supplies the existing database and AI adapters,
and registers queue recovery and shutdown. The queue creates its wake signal on
the running server loop and schedules wakeups from synchronous routes on that
loop. WorkBuddy calls the same article listing and knowledge card search
functions as the desktop routes. Both knowledge library statistics templates
live in `frontend/`. The statistics route uses the alternate template when the
primary file is absent.

AI question workflows share request-local completion state and validated
conversation history in `ask_context.py`, and advisory task planning and
coverage review in `ask_intent.py`. The application supplies its existing model
fallback policy to the case-file routes explicitly. The single-source drive and
mail responses live in `ask_single_source.py`; their source scope, progress and
response contracts remain unchanged. Public-case answering and file questions
do not import the application entry point for these shared capabilities.
`ask_citations.py` parses local article references and verifies quoted passages
against the supplied text and articles in the active search scope. The application supplies its
existing paragraph retriever and database connection factory.
`ask_local_search.py` selects local articles, ranks paragraph evidence and
assembles citation context in source order.
`ask_combined.py` receives article search, the installation's Fada catalog and
national-law retrieval from the HTTP entry point. Provider modules own the
remaining legal database searches. An explicitly invalid knowledge-scope type
omits local knowledge evidence and leaves the other selected sources available.
`ask_export_rendering.py` builds Markdown and Word exports from prepared turns
and renders the selected Word layout. `main.py` resolves saved layouts and
registers the download route.
`word_layout_routes.py` validates the saved settings on write and resolution.
`word_sample.py` shares paragraph measurement and export planning with
`pleading_files.py`. Version 3 adds up to nine heading levels. The
`word_sample_toc.py` and `word_sample_numbering.py` modules rebuild fields,
bookmarks and list definitions from the new headings. `word_sample_sections.py`
matches section starts by role and occurrence. `word_sample_gaps.py` preserves
blank paragraphs and independent page breaks, including consecutive section
boundaries. `word_sample.structured_plan` identifies paragraphs, fenced examples,
tables and leading TOC markers before numbering and variant matching. A marked
TOC position in the new draft takes priority over the learned cover length.
Fresh answers and pleading drafts share the Normal style and language defaults.
`word_sample_variants.py` reapplies paragraph variants and inline labels only to
matching structures. Matching spans use numeric offsets and allowlisted
character styles. The representative style index distinguishes an explicit
edit from a previously captured variant, keeping unrelated properties intact.
Single-level body lists require a matching role sequence and yield to typed
numbers. Mixed request lists retain the native prefix or checked positions
within a typed sequence. Decimal amounts cannot supply list markers. The
measurement pass processes inserted runs and deleted paragraph marks in
memory. It neither edits the upload nor imports the revision history.
Matching heading variants reset incompatible inherited indents and page
breaks. Unique neighbouring role sequences can realign a section after
insertions. Variable-length uniform groups reuse their local paragraph
properties without assuming character offsets. For an edit inside a mixed
paragraph the local resource store keeps bounded, revision-salted digests
of the surrounding text. Only a unique match can resize a run. Legacy DOC
samples also supply bounded East Asian punctuation settings before the
layout is saved. `word_sample_notes.py` creates native Word footnotes from paired
references and single-line definitions in the new answer. If references cannot
be placed exactly once, the original answer is rendered with literal markers.
`word_sample_table.py` matches the first 32 tables by position and column count,
then ranks same-width grids by row count and proximity. Matching row counts also restore
minimum heights, repeated headers and row splitting. A matched merge
rectangle is restored only for compatible cells. Independent content or
formatting in the new draft takes priority. An independent list inside a
cell requires the same grid position and paragraph count. Explicit numbers
take precedence. Checkbox font families are recorded separately from values.
Only explicit Unicode choices in the new table can supply a checked state.
`word_sample_furniture.py`
rebuilds running heads and page fields from allowed properties. The shared
picker returns a router-local recognition token with the anonymous profile.
`word_sample_resources.py` binds bounded local data to a saved card revision
in the same transaction. The export path resolves just this revision.
`word_sample_artwork.py` rebuilds compatible running heads, raster images
and line art, including simple rectangle gradients and straight arrows.
A digest of ordered paragraph and cell contents gates private
labels, note text, printed folios and non-generic floating pictures. The TOC
keeps only display numbers for unchanged content, layout and index position.
Edited drafts get fresh fields. The original package and field instructions
are never reused. Older profiles require re-recognition to acquire resources.
`word_review_comments.py` moves system warnings to native comments. Deleted
exhibit numbers are reported separately in the pleading review panel. Native pleading drafts retain their existing header parts and
numbering. The separate pleading sample workflow keeps its own handling of
approved letterheads and sample copies.

`case_contacts.py` owns the case contact parser and source-validated row
splitting and registers the contact split endpoint at its original position.
`case_manager.py` keeps its existing contact parsing exports;
saved records and the contact response shapes are unchanged.
`case_notice_recognition.py` owns text and upload recognition for hearing and
preservation notices and opposing-party documents. `case_manager.py`
registers the endpoints. `case_notice_matching.py` matches notices to active
cases. `case_manager_audit.py` records changes in the caller's transaction.
`case_reminder_records.py` reconciles reminders and judgment deadlines, and
`case_hearing_ledger.py` links hearings to case research records.
`case_manager_statistics.py` builds the `/api/case-stats` response with the
same SQLite adapter. Both modules share the case value normalization in
`case_manager_values.py`. `case_manager_queries.py` supplies the case list,
the shared picker and party lookups. Online case lists and offline snapshots
share status filtering, latest-activity calculations, and reminder queries.
`case_manager_schema.py` groups the case routes' existing compatibility
initialization. Numbered migrations remain the application schema baseline.
`case_calendar.py` applies reminder rules and owns calendar sync records and
the macOS Calendar and Contacts adapters. Case and series routes call it through
the existing per-case lifecycle hooks. First-judgment appeal creation stays in
the case ledger.

The application mounts routers in request matching order. Domain modules
own request models, handlers and their own dependencies. New endpoints for
these domains belong in the corresponding router. Keep startup and shutdown,
middleware and shared runtime configuration in `main.py`. Pass live adapters
to routers that use application services instead of importing the entry point.
The API contract records the source file for each method and path.

- `access_routes.py` manages login, biometrics, access links and sessions.
  `server_routes.py` handles status and restart requests. The home reminder
  center uses `home_reminder_routes.py` for totals, pagination and links.
  `interest_routes.py` handles recognition for the interest calculator.
- `ai_provider_routes.py` manages provider settings. Read the current default
  model when handling each request. `ask_ai_runtime.py` handles fallback,
  streaming and continuation. `ask_progress_routes.py` owns progress,
  cancellation and result recovery for a request.
- `ask_routes.py` and `ask_combined_routes.py` expose the knowledge and
  combined question workflows. `ask_knowledge.py` coordinates source selection,
  exact lookups and evidence collection. The local, legal, company and personal
  collectors use the scope and evidence types in `ask_evidence.py`.
  `ask_research_answer.py` builds the answer and verifies citations.
  `ask_history_routes.py`, `ask_export_routes.py` and `word_layout_routes.py`
  manage history, downloads and reusable document layouts.
- `case_file_parser.py` reads local files and enforces the cloud OCR choice.
  `research_records.py` saves project records and attachments.
  `research_exports.py` renders questions and article packages.
- `article_store.py` owns article insertion, deduplication, indexing and
  filtered lists. `article_summary.py` refreshes summaries. `domain_jobs.py`
  runs background classification against the current taxonomy.
- `preference_routes.py` provides saved views, tool order and search defaults.
  `case_library_routes.py` uses the same default case sources as the question workflow.
  `national_law_routes.py` shares the scan workflow with the scheduler.
- `search_provider_routes.py` and `ai_strategy_routes.py` handle search settings
  and versioned AI strategies. The debug route calls the production question handler.
- `article_import_routes.py` mounts the submission and local file endpoints
  on either side of the catalog. Feishu uses the same URL importer.
  `article_proxy_routes.py` shares the bounded image fetcher with Word export.
  `author_routes.py` manages author names and tags.
- `explore_routes.py` handles search and verified imports, `radar_routes.py`
  handles monitoring and digests, and `explore_workspace_routes.py` handles
  saved searches, sources and keywords. The Explore page loads its styles and
  classic scripts in document order.
- `brand_routes.py` and `page_routes.py` serve brand assets and standalone pages.
  `document_schema.py` holds the legacy document initialization.
  `document_authorization_routes.py` shares renderers with document generators.
- Case option lists and party records live in `case_manager_options.py` and
  `case_party_directory.py`. Judicial inbox, judgment reminders and case
  outputs live in `judicial_inbox.py`, `judicial_judgment_reminders.py` and
  `judicial_message_outputs.py`. Series definitions, schema, queries, record
  edits, bulk actions and workbook handling live in the corresponding `series_*`
  modules. The series table scripts are assembled by `frontend/source-bundles.json`.
- `judicial_document_routes.py` calls `judicial_documents.py` to stage and
  archive files. Court, Guangdong electronic delivery and Guangzhou
  arbitration use separate `judicial_delivery_*` adapters.
- `automated_filing.py` coordinates intake and review. `filing_jobs.py`
  manages job state, progress and recovery. `filing_profiles.py` applies
  contact defaults and `filing_payloads.py` maps reviewed fields to court
  values. `filing_reference_routes.py` exposes local reference data and
  `filing_court_routes.py` manages court drafts under the job's account.
  `filing_documents.py` owns recognition and local OCR. `filing_causes.py`,
  `filing_parties.py`, `filing_materials.py` and `filing_readback.py` handle
  cause selection, identity matching, attachments and draft reconciliation.
  Existing imports from `automated_filing.py` remain available to execution
  filing and task services.

Article-library domain and custom-tag HTTP routes live in `domain_routes.py`
and `tag_routes.py`. Domain review and the background classifier reuse the
same rule proposal, and both routers use the existing SQLite adapter. The tag
editor continues to save domain, author and custom-tag changes together.

`research_routes.py` registers case research, project, question export and
research memo APIs. JSON record edits and multipart resource edits use the
same timeline save operation. `authority_watch_routes.py` connects legacy
watch requests to the current radar runner and shares article import with
the radar inbox. Both surfaces use the existing SQLite adapter.
`radar_tasks.py` owns task records and the SQLite claim, retry and result
transactions. `radar_digest.py` builds and stores the daily brief and handles
Feishu delivery. `main.py` keeps the scheduler lifecycle and mounts the monitoring routers.
`national_law_workflow.py` handles the regulation library, scan lifecycle,
review, apply and rollback operations. `national_law_documents.py` loads the
official Word documents and court minutes used by that workflow.

The Explore workspace groups legal search, enterprise due diligence and
monitoring in the existing `/knowledge-expand` entry. A legal topic search
requires the entered terms to match the result and keeps the publication
window and source selections. Browsing by domain retains the saved domain
keywords. `explore_search.py` runs the search and writes reproducible conditions
to the existing history row. `explore_sources.py` loads the configured sources
and extracts candidates from their lists. `explore_article.py` extracts and
checks article bodies and publication dates. `/api/knowledge-expand/workspace`
loads unread counts, the latest brief and recent search metadata without fetching
inbox bodies.
Enterprise options reuse client and opposing-party archives. Search results
use the article and research-project APIs for saving and linking. Monitoring
uses the same search configuration and the existing radar scheduler, and the
inbox supports paged reading and coverage feedback.

Explore history keeps source coverage alongside the search conditions and
uses the publication source's date in the Shanghai time zone. Built-in keyword
exclusions are recorded in the existing keyword table and can be reversed by
adding the keyword again. Explore imports reuse an article with the same source
URL or identical stored content. Batch summaries run after import. Radar
scheduled runs recheck eligibility when claimed, bulk read applies through
the displayed inbox watermark, and a daily brief records successful Feishu
delivery before accepting a later regeneration for the same issue.

The standalone law-firm letter, power of attorney, and legal representative
certificate pages and APIs are assembled by `document_generators.py`. The Word
renderers in `document_rendering.py` also serve document bundles and case-folder
filing. `document_authorization.py` renders business approvals and composes
authorization bundles for download or case-folder filing. `main.py` registers
the existing routes. The startup schema setup and document history storage remain
shared with the rest of the application. Migration 30 creates the shared history table
for new databases and adds missing representative name and title columns to
existing databases. Existing values are preserved and previously unrecorded
details stay empty.

Mailbox HTTP routes are registered by `qq_mail_routes.py` and use the existing
`qq_mail_mcp.py` integration. One `InvoiceService` instance in `mail_invoices.py`
owns the shared export history, archive storage and monthly scheduler. The
homepage reminder and WorkBuddy retain their existing mail data adapters.
`invoice_parsing.py` reads metadata from attachments already on disk. Judicial
notice classification and field extraction live in `judicial_sms_parsing.py`.
`mail_mime.py` decodes message content, `mail_imap_metadata.py` reads lightweight
IMAP summaries, and `mail_attachment_cards.py` renders outgoing attachment links.
The mail composer requests NDJSON updates from the existing send route. Its
progress follows the browser upload, acknowledged NetEase NOS slices and SMTP
DATA bytes. NetEase web session credentials stay on the mail API origin. NOS
gets only the storage token. Explicit NetEase cloud delivery requires all
nonempty files to return download links before SMTP starts. JSON callers retain
the existing response shape, and oversized messages without an explicit cloud
selection can still use the existing fallback.
`apple_messages_store.py` reads Apple Messages records. Judicial delivery link
and document parsing live in `judicial_delivery_parsing.py`.

The `tests` package switches runtime, configuration, service data and backups
to a temporary profile before importing the app. Use pytest or package-aware
unittest discovery (`python3 -m unittest discover -s tests -t .`) so import-time
schema and directory setup stays in that profile.

The optional anonymous mobile pilot is a separate Docker runtime. It serves the
same FastAPI and web assets with a separate, fictional SQLite database and has no
connection to the Mac application's data directory. Its container entry point is
`scripts/mobile_pilot_entrypoint.py`; see `APEX_MOBILE_CLOUD_PILOT.md`.

```text
Stella.app (AppKit)
  └─ WKWebView
       ├─ frontend/index.html + app-bootstrap.js + style.min.css
       ├─ feature pages loaded as same-origin iframes
       └─ HTTP / postMessage / native message handlers
              ↕
        FastAPI backend
          ├─ legal_kb.db
          ├─ uploads and case folders
          ├─ AI, mail, Feishu, Quark and legal-data integrations
          └─ court browser automation and background schedulers
```

## Health and loading contracts (2026-10-16)

`frontend/source-bundles.json` defines the source order for the workspace and
case manager. Edit their JavaScript in `frontend/app-source/` and
`frontend/case-manager/`, and their CSS in `frontend/styles/`. Run
`npm run build:frontend` to refresh the existing browser assets. The build
preserves classic script bindings and execution order, and CSS cascade order.
The build selects optional AI functions by declared name from the syntax tree.
The shared feature loader coalesces those loads, and the verified offline shell
retains that chunk. Versioned public assets use immutable caching,
and HTML revalidates without clearing browser data.
For the case manager JS and CSS and the intake script, the build appends a
content revision to the URLs in both the case page and the offline worker after
writing the bundles. This keeps a native refresh during a build from pinning an
earlier asset under the new shell version.
`apex:app-ready` permits an optional readiness-driven native splash.

Runtime version checks read a memory snapshot refreshed every 1.5 seconds. An
expired sampler fails closed. Runtime directories are pruned before source walks.
Case offline export uses one query-only read transaction and batch detail hydration.
The application database factory closes request connections after the outermost
transaction context. A read snapshot owns its underlying connection and lends
it to the queries in that snapshot.
Relation scans reuse unchanged input revisions; edits invalidate their saved state.

Migration 24 adds maintenance markers, relation revisions and lossless recovery
storage. Numbered migration alone does not discard orphan records. The explicit
backup-first maintenance command can preserve invalid rows and all dependent rows,
then optimize/compact FTS. Authenticated `/data-recovery` permits export and deliberate
reattachment to a verified existing parent, retaining the preserved original.

`POST /api/ask-stream` is additive and limited to `direct_ai`; final-answer deltas
are temporary previews and its final result follows the existing history contract.
Planning, model reasoning and background context work never enter previews.
Pooled transports isolate request credentials/cookies and foreground/background
capacity. Disconnect cancels the producer. Existing whole-answer APIs remain valid.

## Cloud OCR settings (2026-10-25)

Settings exposes a dedicated `/ocr-settings` page beside AI API management.
`backend/ocr_service.py` owns the fixed SCNet GENERAL transport and resolves either
existing `SCNET_API_KEY` (default) or an explicitly saved OCR-only credential.
Private values reuse the atomic local AI secret writer and its environment-variable
precedence; saving OCR settings never changes the model-provider key. Material
image/scanned-PDF parsing and manual synthetic-image tests use the same resolver.
Additive GET/PUT `/api/ocr-settings` and POST `/api/ocr-settings/test` retain local
management and same-origin checks. One process-local test snapshot is tied to the
current configuration; no polling or automatic paid OCR request is introduced.
The sample test uploads no business files. Document recognition first extracts
usable native text and then resolves the effective model for the current task.
For a vision-capable model, any remaining scan pages go to that model directly.
The cloud OCR settings and existing consent paths apply to text-only models.
A failed model vision request does not retry through cloud OCR. Dedicated local
recognition and court sign-in verification use their own existing mechanisms.

## Ownership boundaries

### Durable material analysis tasks (2026-10-23)

`backend/agent_tasks.py` coordinates additive material-analysis jobs in the existing
backend process. Migration 25 adds parent tasks, steps, stable child commands and
monotonically numbered events to the current SQLite database; the migration runner
backs up an existing database before applying it. No additional runtime dependency
or second database is required. Task metadata is excluded from case-AI factual SQL.

AI Enhance's task entry opens the existing case-workflow tab with `mode=tasks`.
The shared picker selects explicit bound-case sources; an optional existing research
project must be linked to that case. Unbound projects are not accepted. Parent jobs
pin their model, opaque service-configuration revision, request limit and input hashes.
`agent_policy` checks the selected model before fallback and consumes the budget
immediately before each HTTP/client request, including retries. Ordinary AI calls
have no task policy and retain their previous behavior.

The existing workflow owns parsing, immutable input copies, timeline batches and
artifact publication. Owned `material_analysis` children use stable internally
allocated IDs; a private preparation directory is atomically renamed only after
its inputs and task metadata are complete. Retry reconciles the same child.
`material_analysis.py` validates literal source quotes for each batch of analysis
and generates review-required Markdown, JSON and DOCX using that shared source
cache. It performs no external legal research, case-data writes or message sending.

Closing a page stops observation, not execution. Pause/stop cancel outstanding work
and fence parent updates with a generation; in-flight synchronous conversions or
already accepted remote requests may continue. Restarted unfinished parents become
interrupted and await explicit resume. Resume rechecks originals, service revision
and execution version; completed batches are reused. Status reads use file metadata
for change hints; continuation and owned artifact downloads verify full source hashes.
Hidden pages stop polling, lists and initial analysis rendering are bounded, and
partial checkpoints are visibly distinct from delivered and professionally reviewed
results. UI shell 279 and bootstrap 2026102302 publish the additive entry without
clearing business data or offline queues.

Windows runs the shared FastAPI/frontend implementation in the browser from
source. The maintained deployment checks are Windows browser and source storage
safety, and the macOS source desktop on Apple Silicon and Intel. See
`docs/SOURCE_UPDATE_CHANNEL.md`. The historical Tauri/NSIS installer and frozen
components in `docs/WINDOWS_BOOTSTRAP.md` are retired. Retain existing user data.
No installer build, signing or diagnostic report branch is part of source updates.

- `native-shell/`: window lifecycle, macOS menus and shortcuts, notifications,
  permissions, downloads, clipboard, biometric bridge, and WebKit recovery.
- `frontend/`: presentation and browser-side interaction. Shared browser assets
  use the `apex-*.js` / `apex-*.css` prefix.
- `backend/`: APIs, persistence, integrations, document generation, and workers.
- `tests/`: isolated tests using temporary or in-memory data.
- `scripts/`: maintenance, preflight, contract, release, and diagnostic tooling.

Runtime data and credentials remain outside version control even when physically
located inside the project directory. See `.gitignore` and `AGENTS.md`.
`LEGAL_KB_RUNTIME_DIR` may redirect the database, uploads, and article images to
an isolated runtime directory. The private Mac service, restart verification,
installer, and backup script can locate an external private environment file via
`LEGAL_KB_PRIVATE_ENV_PATH` or an ignored `.env.private-location` file containing
one absolute path. The external environment sets `LEGAL_KB_RUNTIME_DIR`,
`LEGAL_KB_CONFIG_DIR`, and `LEGAL_KB_DATA_DIR` for the private installation. The
private server requires the configured database to exist before startup when
storage is separate. Source-connected private launches keep the original
configuration locator and native helper paths across code changes.

## Mail and court attachment previews (2026-12-15)

The mail reader and the court list and detail cards use the same
`apex-attachment-preview.js` dialog. The authenticated mail preview GET checks
the selected mailbox generation and UID before reading a named MIME part.
The latest full detail may supply up to 50 MiB of already decoded parts for
two minutes after read-only UID verification. The court preview GET uses the
active account's saved copy or reads the official file on demand. It no longer
delegates to the download action. No preview initiates a read flag change,
acknowledgment, archive or download job. Remote hosts may record file access.

`attachment_preview.py` returns only private, non-cacheable raster images or
plain text. PDF page numbers start at one. For multi-page documents the caller
returns the opaque `X-Preview-Id` as `preview_id` with `page` on the same route.
The in-process pool holds at most four PDFs totaling 100 MiB for ten minutes,
scoped to the original account and attachment identity. Only the viewer's
static JS and CSS join the offline shell.

## Court attachment archive reliability (2026-10-22)

Saving court attachments reuses the available bound case folder and shared
`store_case_file` path. The macOS archive-folder Finder tag is optional decoration;
its helper dependency imports and filesystem writes are best effort and cannot
force an otherwise valid case archive into the default downloads directory.
Regression tests cover single/batch download with an unavailable optional helper,
and keep all default downloads and browser profiles in anonymous temporary folders.

## Windows installer progress and validation (2026-10-22)

The worker streams archive and extracted-file hashes and reuses existing component
checks only inside one installation lock. Post-smoke-test disk validation and full
validation on every launch remain required. Optional signed mirror URLs are bounded
and every redirect remains subject to the compiled HTTPS host allowlist. Low-speed,
network and hash failures use bounded retries with Range validation. The original
GitHub production channel remains active until a verified mirror is configured.
Installer events add measured transfer speed, total downloaded bytes, extraction
bytes, per-component file checks and four smoke-test milestones. The native shell
forwards startup validation/readiness events. Progress bars always represent measured
work; unquantifiable startup waits have explicit text without looping animation.
Download ETA excludes local installation and startup time. These local source changes
do not publish or update existing installers.

## Source phone connections and offline capture

The macOS and Windows source launchers install `backend/phone_sync.py` on
the loopback desktop app.
The permanent runtime owns pairing state. Only direct desktop requests get
the script that activates the top-level Settings group before Backup.
The existing private login remains required. Paired requests on the separate
phone listener carry a server-set ASGI grant only after the device and route
checks succeed. Neither a request header nor a copied phone cookie grants
access on the private server or on a reverse proxy. Only the desktop can enable
the separate HTTPS service. While enabled, it watches eligible LAN addresses
even with Settings closed. Each available address has an explicit socket.
Peers must belong to that socket's subnet, including a phone providing
a hotspot. Neither forwarded addresses nor a union of subnets are used.
Changes to the LAN addresses invalidate invitations and refresh cursors
without creating grants. Reconnection can request an immediate cursor
check before returning to long polling. The cached offline entry uses the
same change cursor to refresh its local case index after reconnecting.
The gateway checks Host, Origin,
cookie grants and the method/path allowlist in `phone_sync_routes.py`.
The QR fragment expires after 120 seconds and is consumed on a phone tap.
Device secrets are stored as digests. Desktop-only duration changes apply
to all active grants. Zero means permanent (the default), 360 or 90 days
run from binding or the latest policy change, whichever is later. Expired
legacy grants are discarded before migration. The server refreshes the
browser cookie without extending a fixed deadline and publishes the same
deadline to the offline snapshot on reconnection. A visible window
polls for invalidations, deferring refresh during editing. No cloud relay,
port mapping or change to standalone private deployments is required.

When available, the OS local name is the default QR host. The exact name
selects a separate DNS leaf via TLS SNI so its fingerprint and browser
origin survive DHCP changes. The separate IP certificate lists only the bound IPv4 addresses.
Invitations are bound to their issued origin. The desktop can generate
an IP invitation when the network does not resolve local names.

The phone homepage replaces the desktop tour with a dismissible home screen
hint. Settings keeps the installation action available. Installed apps omit
both controls. System installers can fetch the manifest and fixed icon names
without cookies on the LAN listener. These responses use packaged Stella
artwork and never query custom branding or clear device cookies. The phone,
case, pairing and offline pages include the 180 px PNG in their initial HTML
alongside a conventional touch icon URL. Only fixed installation resources
permit cookie-free HEAD requests and an opaque Origin. The launch
URL is always `/`. On iPhone the paired, top-level browser can register
a digest scoped to the workspace, HTTPS host, direct peer IPv4 address,
the existing link-layer neighbor entry and screen dimensions. The platform
lookup reads only the connected peer, without a network scan. Neither the
raw neighbor address nor the screen dimensions are stored. A standalone
launch checks the original cookie first. Without it, exactly one matching
active browser grant permits automatic linking without another expiry or
use counter. This convenience assumes a trusted local network. Cloned
network identities and shared proxies can defeat device recognition.
When no neighbor is available, the confirmed QR or an authenticated
primary browser can register digests for the direct IPv4 peer, receiving
address, HTTPS host and screen in memory on the current listener.
Safari can then be suspended. Registration is cleared on listener stop,
grant replacement, expiry or revocation. No additional timer or use count
applies. Reassigned IPs and shared gateways can cause false matches. Only
use on a trusted LAN. Forwarded requests and conflicting registrations
cannot use automatic linking. The manual fallback starts a
two-minute request scoped to the source address and HTTPS origin. Only the
paired browser can approve the matching request ID after comparing digits.
The digits never grant access. The app redeems a separate single-use secret
in a same-origin POST. One home cookie shares its parent's ID, expiry and
revocation. Replacing it invalidates the prior linked home cookie. Requests
are bounded and cleared on listener changes. The original QR flow remains
available. Neither the manifest nor the launch URL carries a credential.

The phone entry uses a separate origin and service worker. Only a data-free
shell and its static assets are cached. The browser reports actual offline
launch readiness. The phone keeps a searchable IndexedDB projection from
`phone_offline.read_cases` plus an installation-specific outbox. The desktop
must identify the original workspace before submission. Re-pairing at the
same origin can recover unsent work. Revocation rejects further access and
retires the cached index when observed. Remote deletion while disconnected
is impossible. Switching between IP literals or from IP to a local name
creates a distinct browser storage origin. Unsent items stay at the old one.
An IP entry remembers the computer's own local name in the workspace index
and offers a link without credentials when the outbox is empty. It never
forwards a ticket, cookie or draft across origins. A repeat scan can reuse a
valid cookie without invalidating a copy in an installed app. QR renewal
rotates the grant while retaining the binding ID and original binding time
for the same browser. A random per-origin storage marker can match a repeat
scan after cookie loss only after ticket validation. Its digest is private
and cannot authorize requests. Browser names and client IPs are not identity.

Each authorized index entry retains its summary and adds a `details` object.
The phone reads explicit columns for active and archived cases, including
visible series children and their effective claims. It caches text records,
contacts and reminders, excluding identity fields, client profiles, attached
files, raw judicial SMS and audit logs. The top-level phone window overlays
unsent entries after each IndexedDB transaction. Embedded case views open
the same detail on disconnect. Cold navigation can restore `case_id` or
`restore_case_id`. Older summaries work until an index refresh succeeds.
Desktop changes to ledgers and memos invalidate the phone index without
granting direct access to research projects.

Case creation, additive memos and reminders use transaction-bound receipts
in `phone_case_inbox.py`. Temporary IDs and pending dependent items are
remapped together after acknowledgement. Same-name conflicts require review.
`phone_article_inbox.py` accepts plain text or validated public URLs, with
a receipt, index and eligible extraction job in the article transaction.
Network failures retain queued data. Hidden tabs pause retries and foreground
return resumes them. Existing desktop cache and private PWA stores are separate.

## iPhone offline shell

The deferred `frontend/mobile-layout.js` entry checks the same-origin top
window, excluding Windows and the macOS desktop shell. A mobile or touch-first
host uses the phone layout through 760 CSS pixels or in landscape up to
1024 × 540. An embedded panel cannot opt in by shrinking on desktop.
The root class `stella-mobile` gates the shared material tokens and one of
the workspace, cases, centers or tools stylesheets. Resizing and page
restoration update the class. Login uses only the shared sheet. Keep the
loader, shared, home and case assets in the offline shell and public static
allowlist. Center and tool sheets follow their authenticated pages.

Shell 436 keeps the case-manager create button's content stable across
unchanged status refreshes, so an API completion during a pointer press does
not cancel the first click. Desktop, compact, keyboard and split-menu actions
retain their existing behavior and offline data remains untouched.

The Home Screen entry `/case-manager` is a public, data-free application shell.
Its versioned CSS/JavaScript and Service Worker are public so an expired session
cannot prevent repair or upgrade; every case API and offline-snapshot API remains
authenticated. `GET /api/pwa/session-status` exposes only reachability,
authentication state, and the shell version.

The Service Worker validates the shell version header and content type before a
staged cache becomes active. Navigation is cache-first and keeps one previously
verified release for rollback. Case snapshots continue to use the existing
`legal-kb-case-manager` IndexedDB database, while pending case mutations retain
their existing localStorage queue. Shell repair may remove shell caches and the
worker registration, but must never remove either user-data store.

Legacy top-level case entries enter the existing main tab host at /?workspace=cases
and reuse its mobile floating navigation. Case iframes are never redirected.
At widths up to 760px the main workspace reserves the floating bar and bottom
safe area outside the home page and embedded tab viewports. On compact phones
the top-level mobile loader keeps five fixed navigation targets. It reuses
the existing home and tools controls, groups open tabs in the page overview,
and moves secondary actions into the More sheet, including late-arriving phone
and message controls. Leaving compact mode restores the original controls.
Embedded pages use the available viewport for lists, drawers and dialogs.
On phones the article reader reuses the original action buttons and search
field in a compact header and a disclosure panel. The body remains the scroll
container for restoration, highlights and notes. Only a vertical swipe over
the body can hide the bottom dock. A reverse swipe or tap brings it back.
The phone sidebar keeps its footer outside the scrolling directory.
Existing LAN case details omit the desktop folder section and use the local
case snapshot for ledger and memo shortcuts. An absent group leaves the case
open. The phone gateway keeps the same permissions.
The worker prepares the main
page and its required assets from public data-free /app-shell and static assets.
Installation requires a complete main shell even in a fresh standalone store.
Manifest identity remains /case-manager, but new installations start at /. Legacy
standalone case HTML redirects to the main host before app startup; iframe HTML
does not redirect. Expired case iframe authentication opens login in the parent. It never
caches login HTML. Offline root navigation uses a separate completion marker;
online root navigation still respects login responses. No business API becomes
public and no cached user data is deleted during this upgrade.

## Page activity and overview visibility

`apex-page-lifecycle.js` derives activity from two independent inputs: the host
tab selection and document visibility. Backgrounding must not overwrite the host
selection; returning to the foreground resumes selected pages and their timers.
Unselected iframes remain paused. Overview cards use visible base styles with no
entry animation, so suspended or cancelled animations cannot hide navigation.
Shell v245 refreshes these assets while retaining offline records and drafts.

## Stability boundaries

- FastAPI route method, path, request parameters, and documented response fields
  form the browser/backend contract.
- The Efficiency Center endpoint `/api/preferences/legal-assistant-tool-order`
  accepts `order`, optional `groups` and `subtitles` maps and an optional
  `hidden` list of unique tool IDs. A PUT preserves omitted customization
  fields and commits the changes with the order in one SQLite transaction.
  Hiding affects menu presentation only. Edit mode retains all registered entries.
- Shared component options and emitted `apex:*` events form the page/component
  contract.
- Active-case menus share `apex-case-picker.js` and its CSS. Popup and inline
  hosts keep their own selection actions; the component owns browsing, keyboard
  navigation, recent selections, client grouping, and full series-child names.
  The AI file picker uses the optional `detailed` layout and filters bound
  folders after flattening, so each child is checked independently.
  `GET /api/case-manager/case-lookup` supports bounded offset pagination;
  `items` remains compatible, and `has_more`, `next_offset`, and `folder_bound`
  are additive. Every active series child remains selectable by its original ID.
- Native message-handler names and cross-frame message names form the WebKit
  bridge contract.
- When the disk source changes, the backend returns 503 until the service reloads.
  Browser navigations receive a self-recovering waiting page; API callers retain
  JSON status. The native shell also intercepts local main-frame 503 responses
  and reloads only after `/api/server-status` reports current source.
- Knowledge center `apex:knowledge-prefill-ask` messages carry version 1 and a
  question. The parent accepts them only from a knowledge center tab iframe.
- Knowledge center `apex:knowledge-close-article-claim` messages carry version
  1. The parent accepts them only from the active claim iframe opened from an
  article and uses its saved source tab to return to that article.
- SQLite changes go through `backend/migrations.py`; startup schema helpers may
  remain during gradual migration but may not introduce new unnumbered changes.
- The knowledge article editor saves title, HTML body, and per-article margins
  through `PUT /api/articles/{id}/editor` in one transaction. The request includes
  the original title and body for conflict detection. `GET /api/articles/{id}/editor-layout`
  loads margins; legacy title and content routes remain available to other clients.
- Article deletion uses `article_trash` snapshots rather than a permanent first
  delete. `DELETE /api/articles/{id}` and `DELETE /api/articles/bulk` preserve the
  article and cascading rows for 30 days; trash list, restore, and purge APIs
  manage those snapshots. An hourly backend task removes expired snapshots,
  including immediately after service startup. Original uploaded files are not
  removed by article-trash cleanup.
- Knowledge classification keeps `articles.domains` as the compatible top-level
  field. Numbered migrations 12-13 add approved two-level taxonomy nodes, per-article
  child choices and exclusions, a durable classification queue, suggestion evidence,
  and persistent child ordering. Article inserts and title/body edits enqueue
  classification; migration 13 queues historical articles once. Rules propose
  concrete child topics from titles and summaries, with configured AI used when
  the rules cannot identify an existing or proposed child. Suggestions need user
  approval before joining the catalog. Migration 16 supplements historical child-topic
  suggestions for previously uncovered domains without changing article choices.
  Title and abstract evidence take precedence over body mentions. Automatic
  assignment picks one preferred path per topic and respects manual choices
  and exclusions. AI can fill a missing custom topic per unresolved root
  or choose one fallback root when no subject was found. The worker verifies
  the article, child choices and catalog again after the model call. A failed
  inference keeps existing visible assignments, adds rule matches and marks
  the article for review. `GET /api/domains`
  adds child nodes and counts without removing legacy `domain` and `count` fields;
  `GET /api/articles` accepts optional `subcategory_id` and classification status,
  while `GET /api/domains/pending-count` counts articles awaiting review.
  `GET /api/domains/discovery-status` counts supported suggestions and single-article
  topics separately. The paged suggestion reader accepts `filter=single` for
  inspecting these topics and drafting a manual category. A suggestion needs
  two distinct supporting articles before a user can approve it.
  Creation, renaming and approval check for existing topics across parents.
  Lists exclude already registered topics and include IDs for two examples. `GET /api/domains/suggestions/{suggestion_id}/articles`
  pages through all supporting records for a pending topic. Each row identifies
  the current location of a literal topic match or indicates a historical link,
  and includes existing same-name category paths. Reading a title in the
  directory uses the article reader's sanitized body and preserves list state.
  `POST /api/domains/suggestions/scan` gathers local evidence in batches of up to
  100 articles without AI, classification jobs or changes to assignments.
  The paged list and evidence reader return the same `review_key` for the
  destination and ordered supporting article identities, titles and exclusions.
  Approval checks this key within the write transaction and returns 409 if
  it changed. Clients predating the key can still send a bodyless request.
  Approval adds only the accepted association to supporting articles whose
  parent is not excluded. Manual creation leaves old assignments alone.
  The catalog exposes rule_terms and merge_target. GET merge-preview under
  /api/domains/categories pages through a duplicate pair's union. POST merge
  requires the reviewed IDs and review_key, rejects stale or conflicting
  choices, and keeps parent domains, manual modes and exclusions. The
  domain_merged_children_v1 preference supplies merged_ids for saved views.
  Merge returns the target child count and `domain_count` for its parent.
  The client remaps cached articles and saved views before reloading the directory.
  Active child counts, online filters, labels and offline snapshots require
  the same visible parent. Article reads use one transaction for parent and child
  associations. Tag-only edits preserve classification provenance. The optional
  `original_tags` form field preserves intervening tag changes during category
  edits and detects conflicting tag edits before committing either change.
  Full automatic reclassification remains a separate, confirmed action.
  Interactive reclassification defaults to `mode=supplement` to add matches
  without replacing existing assignments. Separate `mode=review` shows why
  local rules did not match prior automatic assignments. Only explicitly
  selected `remove_keys` are marked as excluded. Removing a parent requires
  selecting all affected children. Neither mode enqueues a new classification
  job. The UI skips unchanged batches while `has_more` is true and posts
  selected IDs with mode-specific `review_key` values. A stale selection
  rejects the entire write with HTTP 409. The original whole-batch API remains
  available to legacy clients that supply explicit batch bounds.
- Case archive assignments, saved checklist snapshots, and export history are
  kept in SQLite by `backend/case_archive.py`; the bound local case folder
  remains the material source of truth. Saving a checklist does not generate an
  electronic case file. Each export is a separate version under `APEX案卷归档`
  and never changes case status.
- The archive workbench embeds the existing `/case-files` page in an archive picker
  mode. Its file columns, sorting, search, selection, and preview remain owned
  by that page; same-origin `apex:archive-*` messages carry selected relative
  paths and status updates to the archive page.
- Aggregate runtime metrics live only in process memory. The settings performance
  panel never records request bodies, query strings, client names, or file paths.
- Private Mac backup management uses `GET /api/backup-management`,
  `PUT /api/backup-management/settings`, and
  `DELETE /api/backup-management/files/{category}/{name}`. Settings live in
  `LegalKBBackups/backup-settings.json`; the schedule updates the existing
  launchd agent. File deletion accepts only generated names directly inside the
  configured database or uploads backup directory.

## Court accounts

The court settings PUT accepts optional `add_account` to reject duplicate accounts
and `expected_account_id` to reject stale edits. In the same account switch lock,
adding and activating an account, switching accounts and clearing credentials
pause dossier jobs and stop the old login, sync and browser before changing
the active account. Passwords and sessions are per account. OCR credentials,
sync settings and the download directory remain shared. Browser login success
requires a portal page outside the login flow, a live token and a successful
authenticated response. Old tokens without a verified account binding cannot
start background sync. Offline court lists and search suggestions use the
active account. Quarantined copies (account IDs prefixed with `quarantine_`)
and their attachment/audit rows are excluded from case AI snapshots.

## Online reading downloads

`backend/court_dossiers.py` owns `/api/case-manager/court-online/readings`
and `/api/case-manager/court-online/downloads`. Numbered migration 17 stores
account-scoped reading records, jobs, and file state. Session headers and output
directories come from the existing court integration; signed download URLs stay
in memory and are resolved again before continuing a job. Cookie/Authorization
headers are sent only to the court origin, not to OSS file hosts.

One job executes at a time with up to three streaming transfers. Partial files
use validated Range/If-Range or restart when unsupported. Startup recovery pauses
interrupted jobs; account switching pauses jobs before replacing the session.
ZIP64 creation runs off the event loop and includes a manifest. Full-dossier
and category downloads merge each numbered volume's direct category into a PDF
when all its files completed and each is a single-page PDF, in directory order.
Other categories retain downloaded originals and include the reason in the
manifest and task feedback. Individual downloads retain their names. Partial
success is visibly distinct from complete success.
The independent `/court-online-downloads` page uses the shared lifecycle and only
polls while active. Application-material test tasks use the same executor but a
separate labeled source, with no application documents in dossier downloads.

Downloaded dossier pages remain in the original-files directory for recovery.
Once every member of an official document folder has downloaded, its PDF is
published atomically in `整理后文件/按文书` in directory order. Finished category
PDFs are also available in `整理后文件/按类别`; existing conflicting outputs are
not overwritten. The ZIP contains both category results and organized documents.

For an approved online reading, resolve its associated cases before requesting
the official directory. Material paths are exchanged on demand for the court's
watermarked PDF URLs, which remain in memory. An actual open dossier and a
single-file download have been verified; full large-dossier downloads have not.
If no downloadable files are returned, show a clear notice rather than claiming
success.

## Change flow

Focused changes run the fast guard. Changes to a boundary above are cross-module:
generate an impact report, update compatibility documentation, run the extended
guard, and inspect every registered consumer.

## AI provider retirement (2026-12-16)

Foreground calls and background jobs share `ai_client.api_config`. Built-in
discovery ignores retired providers and filters retired model IDs on both
network refresh and offline cache load. Other gateway entries stay available.
Old purpose overrides follow the global model. Explicit requests for retired
models fail before a different provider can receive the question or files.

## Workspace refresh (2026-11-22)

One startup path restores the saved active tab and its outer navigation layout. The current window snapshot
takes precedence over the local fallback for a recreated native document.
Browser reload and the desktop reload token both retain tab identity; forced
refresh only revalidates assets. Case-manager frame IDs keep existing subpage
and drawer state. The AI workspace saves the active history key and whether
its sidebar is open, with empty conversation placeholders kept locally.

## Case AI management

Efficiency Center places 案件 AI 管理 below AI增强. The CASE_AI tab mounts the
existing AI chat panel and saves a separate `ask_history_case_database` history.
Both history sidebars use the shared case picker to file saved conversations.
Migration 28 adds an optional conversation case ID, saved independently of the
messages and AI retrieval scope. Existing per-answer case research links remain
independent. The history view resolves the filed case label from the case archive.
`POST /api/ask` with `source_mode=case_database` returns before KB/MCP/skill routing.
`backend/case_ai.py` discovers case-management, case-archive and case-linked tables,
including case-linked research_projects and their ledgers, memo entries, notes and research memos,
plus all synced 一张网 records, filing audits, hearings, deliveries, messages,
attachments and original JSON fields. Model-planned read queries run on one SQLite
snapshot through a restrictive authorizer, with bounded rows, text and execution
time. Aggregation scans all matching records; truncated details require pagination.
Authentication settings and secret columns are excluded. Answers include database
query evidence and snapshot time, distinguish sync dates from real-time portal
state, and link sources back to case management or 一张网. No schema change.

## Hearing case-number synchronization

`backend/hearing_case_numbers.py` merges a saved hearing's numbers and receiving
institutions into its linked case in the same transaction as the existing hearing
ledger callback. Manual, recognition-confirmed, imported and judicial-SMS hearing
saves share this path; series batch hearing creation calls the same merge service.
Whitespace/bracket variants and concatenated historical numbers are deduplicated.
Only missing number types/courts are filled; existing case numbers, manual values
and procedural dates are retained, and actual changes are audited. No API or schema
change is required. `scripts/sync_hearing_case_numbers.py` previews historical
repair on an in-memory snapshot and backs up the database before `--apply`.

## Saved user memories

Migration 18 adds `user_memories` and singleton `user_memory_settings`.
The authenticated `/api/user-memory` routes manage records independently of
chat history. The list defaults to personal memory and can include one explicitly
selected, available case. Memory and context reads bypass HTTP caching.

Managed and legacy AI requests share the same active-memory relevance filter,
deduplication, and prompt limits. Explicit identity questions select identity
memories. Unrelated records, pending or inactive records, and other cases are
excluded. Persisted messages retain their original scope when a conversation
changes case. AI answers carrying saved memories stay in the current transcript
and are excluded from cross-conversation recall and automatic summaries.

Explicit chat commands save provenance in the same transaction as a memory.
Automatic captures advance the list revision and carry forward queued jobs with
the same prior revision. Management changes still invalidate older capture
consent. Global disable suspends durable capture and recall. The per-turn opt-out
also blocks those uses for that turn while allowing same-chat continuity.

Migration 29 adds status to later version snapshots. Earlier snapshots retain
their original content and date and display no inferred status. The version
endpoint returns the current record and historical snapshots from one read.
Shell 387 refreshes the frontend assets while preserving offline business data.

## Automatic judicial case work

Judicial SMS and AI API management share the `judicial_messages` purpose.
GET `/api/case-manager/judicial-messages/settings` returns the effective `ai_model`
and `ai_model_policy` with the explicit selection, default, labels, visibility
and configured provider groups. The flat `available_models` list contains the
same visible IDs. Hiding a model does not change an existing assignment.
On PUT, an omitted `ai_model` leaves the purpose alone, an empty string clears
the override and a new ID must be visible and configured. Purpose edits use
the management access check. The two settings pages notify each other via
`apex:ai-purpose-models-changed` and preserve drafts for unrelated settings.

The Mac SMS assistant uses the read-only judicial-messages status check on
open and on return. The source_status values are ready, empty, missing,
permission and unavailable. Neither file age nor read access verifies iPhone
forwarding. A check never starts a scan. The separate scheduled reader follows
the saved switch and interval. An explicit scan still uses the regular scan
route and existing automation preferences.

POST `/api/case-manager/judicial-messages/setup/{action}` is restricted to
direct local Mac requests. The permissions, reveal and messages actions can
only open fixed destinations or reveal the configured service executable.
No client path or URL is accepted. The enable action only sets the scheduled
reader flag. Windows retains manual import. No migration is needed.

Migration 32 adds local judicial automation switches and persistent homepage
notices. Court Online uses the registered hearing saver and legal document
folder binding. Judicial SMS retains its own matching and write flow. The
homepage records successful automated hearing inserts and actual archive counts;
repeat operations do not duplicate notices. Notice folder actions resolve the
current validated case folder binding and are restricted to the local desktop.
Turning an automation off preserves case suggestions and explicit actions.
Background SMS downloads are separately opt-in because the provider can submit
an electronic receipt. The case ledger resolves current and historical SMS
references through the existing case-manager SMS deep link.

Settings → Workspace exposes one delivery archive scope for Court Online and SMS.
The local preference persists the start of the default new-delivery window on
first launch of this version. Changing the setting starts a new window, with a
30-day lookback for the recent option and no date filter for all time. The
archive workers compare the portal's delivery timestamp and the SMS receipt
timestamp before selecting automatic work. Explicit archive actions keep their
existing behavior.

SMS archival checks first-instance civil dismissal rulings for both an operative
dismissal and an explicit ten-day appeal notice in native text. A distinct ruling
source key preserves the ten-day period on case edits. Without a recorded date,
only a confirmed receipt on the SMS day for the same link permits a provisional
ruling deadline, labeled for verification. The case service field stays unchanged.

Judgment reminders share the State Council holiday calendar in
`backend/legal_deadlines.py`. Case-number saves and confirmed Court Online
syncs reconcile generated reminders in the same database transaction. Portal
sync accepts an explicit electronic service time for a signed judgment with a
matching case number. SMS-only reminders have an empty deadline and appear on
the receive day with `reminder_status` set to `待核送达日`. Missing official
holiday data produces `待核休假安排`. Migration 33 corrects identifiable
generated legacy rows while preserving manual edits, record IDs and sync links.

`court_case_sync.py` builds Court Online case details and the local sync plan.
Detail, plan and confirmed writes all resolve the court case in the active
account. An invalid legacy payload cannot supply a service date, and usable
indexed fields remain available.

## Judicial SMS document download progress

The existing download POST remains synchronous and adds a `progress` result.
`GET /api/case-manager/judicial-messages/{message_id}/documents/{document_id}/download-progress`
returns authenticated, request-local byte counters, current filename, successful/failed
file counts and terminal state. HTTP streams update actual decoded bytes; unknown
lengths remain indeterminate. No URLs, tokens or contents are stored in progress.
At most 64 snapshots are kept in memory, evicting finished entries; duplicate
downloads for the same document return 409. Restart clears snapshots. The case
manager polls serially every 600 ms only during a download with a visible detail
drawer and active page, and stops after completion or when hidden. Final results
distinguish complete success, partial failure, failure and required page action.

Guangdong EMS delivery pages that require the last four digits of a phone
number enter this download flow from the SMS drawer. The backend submits the
suffix in phone mode to the official identity form, then uses the same session
to retrieve the document list and files. Background SMS scans leave these links
pending user action. The verification-start route reports `mode: phone_suffix`
for these pages and continues to return a captcha for the older flow.

## Unified downloads and native delivery

`backend/download_center.py` owns authenticated download-center APIs and atomic JSON
metadata under the runtime `data/download-center` directory. No numbered schema
change is required. Generated exports are streamed through an explicit opt-in
`ApexDownloads.fetch` adapter, staged under server-owned IDs and then delivered by
the existing browser/native save flow. File-upload and in-memory export paths keep
a 500 MiB bound; native delivery of already-generated dossier ZIPs remains streamed
and retains its prior large-file capability. Server-assigned records retain
source, purpose, confirmed case, actual path, byte/file counters and terminal state.
Legacy browser history imports once by stable digest; only exact existing Downloads
basenames are located. Historical judicial documents and dossier jobs are adapted
from their original tables with source and case context, never guessed from names.

Mailbox jobs explicitly separate invoice, case and other attachments. Case jobs
validate the chosen binding before dispatch and again at write, reusing
`store_case_file` with the configured mail folder (default `#邮箱案件材料`);
generic confirmed copies use the configured downloads folder (default `#下载材料`).
Mail attachments saved into either case destination use a Shanghai download-date
prefix (`YYYYMMDD_`). A deferred save uses the staged record's download time.
The download record uses the final basename, including any collision suffix.
Failed case writes retain staged files and expose partial failure. Ordinary legacy
mail attachment collection now uses its own attachment directory; invoice scanning
retains its invoice directories. Managed mail/court jobs survive page closure,
run at most three concurrently, and restore as interrupted after server restart.
Client-side jobs report page closure as interrupted; inactive pages pause polling.

Native `WKDownload.progress` observations route byte updates to the same-origin
originating frame. A captured record ID allows updates through the parent after a
source frame closes. Final save-panel paths are accepted only after the server
compares the candidate with a known managed artifact using streamed hashes.
This provides accurate Finder locations for user-selected directories without
an API that accepts arbitrary readable file paths. Existing download routes and
case file indexing remain intact. Cleaning completed display history never removes
files, active jobs or unassigned/pending case materials.
## Engagement contract generation (2026-12-03)

The engagement contract workspace and Appearance settings share the installation
brand and the existing lawyer directory. The default template preference
`stella.contract-template.default.v1` points to a reviewed local DOCX in the
existing contract template store. An empty preference resolves to the complete
civil engagement DOCX. The installation may provide its original private copy
in the template store. The current firm must match the firm in the local original
for it to supply the cover and branded header. Other firms use the bundled
de-identified layout starting with the contract body.
The settings editor marks exact spans and controls and previews sample
substitutions. Confirmed templates can be selected per case independently of the
installation default. A template can also be used without any field mappings.
Unconfirmed anchors preserve the uploaded content. Templates can insert one
generated fee clause or use conditional paragraphs to supply their own terms by
fee plan. The built-in template keeps the selected terms only. Contract-specific
case and client fields are stored in the existing profile; confirmed company
lookup results populate these fields without editing the client archive.
The editing preview uses HTML laid out from the generated Word file. Form
changes refresh this view without running the page converter. An explicit
pagination check converts the current preview token's DOCX. Archive writes
compare current case values, settings and the template revision before storing
those same DOCX bytes.

## Managed case folder names

The main settings page uses localhost-only GET and PUT
`/api/case-manager/folder-names`. Each installation stores six first-level names
in `app_preferences`: work products, mailbox materials, electronic delivery,
downloads and scanner imports, contracts and authorizations, and case archives.
Binding rows track the names already applied on disk. Save applies the new names
to existing available bindings immediately and leaves folders that have never
been used uncreated. Binding access retries changes for unavailable or busy
folders and reports name collisions without merging unrelated directories.

Renames preserve generated files and update live paths in case files, local
indexes, archive entries, local shortcuts and court-online attachments. Recorded
path changes allow older download and workflow records to locate moved files.
An interrupted filesystem move is reconciled using the recorded directory
identity before its corresponding database paths are updated.
Judicial SMS and court-online attachments share the default
`#Stella短信电子送达`. Folder creation and migration of legacy court directories
retain the existing Important Finder tag behavior. Renaming a current directory
preserves its existing tags. The default work-products directory is
`stella办案工作成果`. Previous standard names are upgraded through the managed
rename flow, and customized names remain available. Series child bindings keep
their own directory names.

## Matter local shortcuts

Numbered migration 20 stores per-reminder local paths in `case_manager_matter_local_links`,
with exclusive foreign keys to todos, hearings, preservations or appeals and cascading
metadata deletion. Authenticated `/api/case-manager/matters/{matter_kind}/{item_id}/local-links`
list/add/remove/select/open APIs keep case folder bindings independent. Local desktop
access requires a loopback peer and target, local Origin when present, and no proxy
forwarding headers. Authenticated localhost sessions work in private mode; remote
and proxied sessions cannot open paths on the host. Authentication remains in the
existing middleware. Case API 403 errors retain their permission detail; only 401
or actual login HTML triggers authentication navigation.
Selection uses the existing macOS osascript picker pattern; opening uses argv without
a shell and validates existence and saved kind. Only metadata is removed on unbind.

## Judicial delivery to preservation

The SMS list uses the text and filenames for classification. Local message details
inspect up to eight available originals in `judicial_preservation.py` and expose
`preservation_suggestion`. Reading a draft never visits a service URL. Scanned
pages use local OCR on explicit `POST /api/case-manager/judicial-messages/{message_id}/preservation-scan`.
A generic document confirmation that reveals a preservation also returns this
draft. Only a user's subsequent confirmation writes those records.

For `destinations` including `preservation`, the existing local confirmation
route accepts `preservation_records` with per-asset `document_ids` and
`preservation_document_hashes`. `judicial_preservation_writes.py` checks the
message, case, file and digest. The handler archives only selected downloaded
originals, without starting downloads or sending receipts. Archives remain on
a failed write for retry. A single transaction saves records, audit and links.
Calendar sync follows commit. Each link uses `preservation:<id>` in the existing
unique slot and `preservation` in the client response. Repeating a confirmed
batch preserves manual edits. Moving the matter to another case detaches these
sources. No schema migration is required.

`matter-details.js` and `matter-details.css` provide read-only projections of
reminders and series agenda entries. `judicial.js` shares this sheet and shows
editable preservation suggestions and their document associations.

## Preservation renewals

The editor saves all groups through `POST /api/case-manager/preservations/batch`.
The existing record ID, if provided, applies to the first group. Record writes,
reference links and audit entries commit together. For groups that merge into one
record, the audit compares its original and final state. Calendar sync runs after
commit. Preservation saves run off the request event loop.
The single-record routes retain their existing contracts.

`preservation_renewals.py` scans open cases at startup and every ten minutes while
Stella runs. It catches up within the 45 calendar days before expiry and on the
deadline day. Migration 31 adds the original court, two optional reference roles
on matter shortcuts, and one durable job per preservation, case and deadline.
In addition to the two manual roles, `judicial_preservation` accepts multiple
user-confirmed delivery originals for one matter. Folder recovery rebinds their
paths. Renewal checks the archive identity before using these sources. Ordinary
file shortcuts stay outside the model context. Case, party and preservation facts come from the case manager. The original
court comes from the user's entry or the original preservation sources, and an
arbitration institution or unrelated case court cannot substitute for it.

The configured AI model drafts prose from those facts. A dedicated Word renderer
controls the five reference layouts and emits no branded header. Files land at the
root of the bound case folder. The worker checks for changes before publishing and
never overwrites an existing file. The reminder center adds a dedicated
`preservationRenewals` item only after a recorded outcome, and a failed job can
retry. The folder-opening action uses the same direct-local permission as matter
shortcuts. Reference inputs reuse the case-files workflow picker for a single
file within the bound case folder or the native desktop file picker. The server
resolves case-relative selections against the current binding at save time.
The manual generate action shares the scheduled worker's claim and stored outcome,
and polls with the case and deadline identity. It can also draft outside the
automatic window and never replaces an existing generated file.
When the notice identifies distinct underlying preservation proceedings, the
generator verifies the applicant, docket numbers and asset against source text
for each proceeding and produces separately named applications. Ambiguous
associations fail visibly. Re-generation preserves existing files and publishes
the new group together; clients receive `renewal_files` alongside the legacy
`renewal_file` field.

## Native Touch ID bridge

The native shell and server share a randomly generated runtime key under the
local `data/` directory. Both require an owner-only regular file. The native
shell signs a short-lived challenge after Touch ID succeeds. Login, Personal
Center unlocking, and enrollment use distinct proof scopes and one-use tickets
where browser confirmation is needed. The server requires a direct loopback
request with the local target port and rejects forwarding headers. The shell
returns the proof result only to the requesting same-origin WebKit frame.
Accounts with a password can continue to use it if the bridge is unavailable.

## Mail team labels

Authenticated `GET/PUT /api/qq-mail/team-labels` reads members directly from
`suohan_lawyers`, the document generator's existing library. Atomic JSON under
the runtime `data/mail-team-labels` directory stores one member per email, scoped
by account, folder and UID with date/from/subject identity checks. Labels survive
summary-cache eviction; missing or invalid persistence fails visibly. Bulk writes
validate all member IDs and cached summaries before saving. Removed members keep
previous labels for filtering; rename uses current member names. This is local
Stella metadata, not mailbox-server flags or synchronization across installations.
The UI filters the loaded summary set (up to 300), alongside existing search,
unread and language filters; changing filters clears selections.
An optional runtime recipient mapping is scoped to the exact configured NetEase
mailbox address. In its inbox, one unambiguous mapped recipient supplies a label
when no valid manual label exists; multiple mapped members remain unassigned.
Without a matching local mapping the member controls are hidden. Mapping data and
identities remain local and are never source defaults.

## Authentication errors

The local access middleware marks rejected API requests with
`X-Apex-Auth-Required: local`. The case API adapter redirects the parent to login
only for this marker, legacy plain local authentication responses, or local login
HTML. Integration JSON 401 responses and business 4xx remain feature errors and
never enter the offline fallback. The public session-status probe detects actual
session expiry. The browser cookie and server validation share a 30-day
lifetime. `/access-link` points to `/login`, and old bookmarks follow the
standard access gate. CORS handles preflight requests before the access and
stale-runtime gates and exposes their error responses to configured origins.

## Invoice scan coverage

All three mailbox accounts scan selectable IMAP folders, including custom folders,
using read-only selection and BODY.PEEK. Folder names remain server-encoded; folder
hashes isolate UID caches and stored files. Lightweight headers include sender and
date. Generic file names reach content parsing, ZIP entries are bounded and read
without extracting paths, and attachment discovery does not suppress body links.
Link URL hashes prevent same-name collisions. Failed BODYSTRUCTURE reads remain
retryable. The scan cache records remaining UIDs and prior rows for the same date,
format and keyword selection; repeat scans prioritize remaining messages and
folders, retaining completed-folder results so failed links cannot starve later folders.
The existing invoice response adds folder counters and mailbox provenance. Warnings
propagate to download registration and monthly collection as partial completion;
a partial monthly result never advances its successful last_period.

Invoice link resolution unwraps the known Nuonuo QR-generator `content` parameter
before discovery/deduplication and when loading existing scan caches. Vpiaotong
public receipt routes use their read-only invoice information and electronic-file
endpoints, selecting PDF/OFD/XML according to the requested formats. Linked ZIPs
reuse bounded attachment ZIP parsing and retain every selected member. Downloaded
file signatures are checked so an HTML error page cannot masquerade as an invoice.
No browser session, user credential, or external JavaScript execution is required.

## Invoice audit consistency

Invoice scans serialize each account through a reentrant lock before their deadline
starts. Complete date-range UID searches are consumed in bounded passes; completed
and remaining UIDs are retained with each selection and parser version. Metadata
fetches stop at the same deadline. Invoice summaries use their own folder-scoped
cache and do not replace mail-list attachment summaries. Version 2 mail-summary
writes also replace legacy invoice-generated attachment entries with fresh original
mail summaries on their next mail-list load; valid new hashed filenames stay cached. Scan JSON writes replace
atomically; UIDVALIDITY changes reset summary/scan state and write to a new storage
epoch, preserving files from the previous mailbox generation. Metadata caches use
nanosecond file times and a parser version.

Rows add invoice_number and invoice_code from structured fields or invoice text/names. Default
selection and totals group explicit invoice identities; unidentified files remain
distinct by folder, UID and basename. Credit amounts retain their sign and decimal
rounding. New ordinary documents are parsed in staging and not retained as invoices.
Unknown attachment names can be inferred for document MIME types in invoice scanning
only; failed ZIP members do not discard sibling files. ZIP/XML/OFD parsing shares
bounded archive checks. Single-invoice tabular CSVs map header names to their data
row; explicitly named invoice images reuse the existing local macOS Vision OCR
engine. A labelled RMB capital total can recover a rotated/unreadable numeric total.
Ordinary agreements and court documents discussing payments are not invoice evidence.

The existing invoice download API builds all selected files in a worker (at most
5000 files / 250 MiB), validates the selected account's root, and assigns collision-free
ZIP member names. Export history read/repair/write uses one lock and atomic files.
Keys use invoice number plus format, or streamed content hashes for unidentified
files; migrated histories retain legacy aliases. Browser requests carry view/request
revisions so an old account cannot replace current results, selection or histories.

Monthly automation resumes up to 12 bounded passes per execution. Incomplete or
failed collections remain eligible after a 15-minute backoff; successful periods
are skipped, and missed due dates catch up. Existing archives and history persist.

## Case fact-check and evidence-book workflows

`backend/case_workflows.py` owns the additive `/case-workflows` workbench and
`/api/case-workflows/cases/{case_id}/tasks` APIs. Existing case rows and folder
bindings remain authoritative. Durable task metadata and unique output versions
are atomic JSON/files under the bound folder's `stella办案工作成果/过程文件/<task_id>`.
Saved editable diagrams use `过程文件/visualizations-<case_id>.json`. Recognized
legacy records move into the process directory using the existing path journal
when the workbench opens, without rewriting job contents. Sources carry SHA-256
snapshots and verified private input copies; fixed parsed candidates are hash-checked on resume. Changed originals block continuation, source retrieval and review export.

Fact checking parses every selected file, retrieves bounded candidates for every
draft sentence, validates literal model quotes against those candidates, and
delivers Word/Excel/Markdown plus a JSON audit sheet. AI support/contradiction
labels are preliminary; lawyer review is separate, revision-checked and creates
new immutable files. Vision-capable models receive scan pages directly. Cloud
OCR on a text-only model requires explicit consent. Empty scan reads and
incomplete model responses fail visibly rather than silently
omitting claims. Candidate retrieval is not proof of exhaustive semantic recall.

Evidence books require an ordered, user-confirmed title/purpose list. They share
PDF/image insertion through `backend/pdf_assembly.py` with existing case archive
exports, flatten visible annotations/widgets in a private copy (PyMuPDF >=1.24.2), then add footer space to the compiled copy, bookmarks, independent
Word/Excel catalogs and original-to-compiled page ranges. Original files and case
status stay unchanged. Word conversion uses the existing archive converter.

Jobs retain checkpoints, cancellation and recovery after process restart; one
heavy worker runs at a time. Cancelled synchronous conversions may finish only
in unpublished staging, never register a downloadable artifact. Task/artifact
identity is independent of display filenames. Previous export revisions remain
downloadable. The workbench reuses the registered case picker and file browser.
Timeline review accepts a revision and optional `source_parties` keyed by task
source path. A file-only correction updates its events and citations together,
preserving review states, original inputs and prior output versions. Direct
我方 / 对方 choices are independent of procedural roles. Unassigned arbitration
filings can use a named filing party matched to the case archive, including
literal quotes in legacy tasks. Explicit choices take precedence.
Timeline export offers explicit file-format selection and writes named files into
`stella办案工作成果/时间轴成果`, with download-center records.
`frontend/case-workflow-timeline-delivery.js` owns export settings, previews and
historical output links. Each paginated preview image has at most one request
in flight. Visualization exports
save SVG and PNG under `诉讼可视化`. Regeneration uses the saved generation settings
or the materials cited by legacy diagrams and saves a separate diagram in the same
case. The editor keeps a bounded per-diagram undo history in the open workbench;
undoing a saved change creates an editable draft. Relationship graph nodes may
store an optional preset shape, color and text alignment; edges may store an optional preset color.
Absent appearance fields retain the default appearance, and the same renderer
applies them to the canvas and exports. Compatible same-direction relationship
edges may share a displayed line; each underlying edge retains its own status,
source references and editing entry. Generated party graphs only convert contract
intermediaries when direct party relationships are supported by matching source
quotes without risky surrounding context; otherwise the original structure is retained
with a review warning. Evidence-insufficient claims retain their prior reported status
alongside the pending verification status for review, editing and export.
Truly unconnected nodes without manual positions remain editable in a separate
review area. An optional, bounded model pass proposes source-linked relationships
for review only; it never inserts the suggested connections automatically.
Explicit delivery of existing workflow artifacts
copies the verified revision to the corresponding product category, and the
historical artifact retrieval API stays available. Batch diagram review records
eligible confirmations in one revision after checking the displayed source-version
token and the current originals. Missing or changed sources and cells with
unsupported values remain pending. The dual-sided
option outputs PDF only; portrait and landscape previews render each actual PDF
page through the same renderer as export. Existing task versions and the legacy
dual-PDF endpoint remain available. Automatic selection uses the timeline's
creation time rather than the last modification time, and selected-format
exports invoke only their requested renderers.
Its picker messages are version-1 `apex:workflow-status`, `-assign`, `-selection`,
`-clear-selection` and `-picker-ready` (same caseId/paths/itemCode shape as archive
picker messages). Source pickers can set `allowMultiple` in `-status` for checkboxes
that retain their state across folder navigation and search. Timeline intake
opts into direct selection with `timelineSelection: {paths, folders}` in
`apex:workflow-status`. The picker includes `changes: {added, removed, folders}`
in its selection message. After local classification the workbench sends
`apex:workflow-selection` back to that frame with the resolved file paths and
checked folders, without echoing a new change. Only individual file paths go
to the task. Inherited files count towards the 40-file limit on append.
Other pickers retain explicit assignment. Host opening uses
`apex:open-case-workflows`, accepted only from
a case-manager frame; case changes use `apex:case-workflow-case-selected` from the
registered workflow frame. Hidden pages pause bounded serial polling.

The fact, evidence, and knowledge workspaces open the latest record by creation
time when there is no prior selection in the current session. Each workspace
keeps its own current-case history and input draft. Document and source buttons
scope the existing v1 picker to one assignment role. Passing a fact result
into evidence planning explicitly seeds its composer. Fact review keeps the
drafted review state in memory until the existing revision-checked save.

The evidence intake can seed that same transition from the latest completed
fact check and retains any earlier unsent preparation for restoration. New
handoffs pin the selected review revision. Workflow assignment events apply
only to the active picker role, and timeline classifications are discarded
after a case or workspace switch.

Knowledge matching accepts an explicit question-only request
without a case attachment, in addition to the existing material-backed job.
Question-only results identify research leads. A rerun carrying a knowledge
task ID checks the prior case, pasted text, and material fingerprints before
using its sources again.

The case research brief editor calls `POST /api/case-research/cases/{case_id}/brief/ai`
to generate a proposal from bounded case records, available prior work and
the editor draft. Case records and workflow text are model input data. The
proposal has no persistence effect until the existing brief save operation
is invoked from the editor. Workbench saves atomically compare the prior
project ID and saved brief. A competing update returns a conflict and leaves
the local draft available alongside the newer saved version. Legacy callers
may omit the baseline.

### Document-led planning upgrade

`backend/evidence_planning.py` normalizes one-to-many evidence/material relationships,
physical page ranges and document item IDs. `evidence_plan` jobs require a legal
document (pasted text or a verified original) and candidate materials; reuse the
fact-check engine and distinguish facts, legal positions, requests and opinions.
Each item retains document paragraph/item or parsed PDF page location. A completed
reviewed fact task can seed a plan only when document text and material hashes match;
its review notes/statuses and source revision are retained.

Plans draft titles, objective summaries and proof purposes from bounded excerpts,
require literal summary references, and retain unassociated documents and unsupported
claims visibly. Suggestions are never certified semantic proof. Lawyer edits include
summary, proof purpose, optional origin/group, linked document IDs and multiple
materials with source page selections. `PUT .../plan` persists optimistic-revision
versions; compilation accepts the fixed plan/revision and checks input fingerprints.
Missing/contradictory links or selected pages that omit cited proof require explicit
acknowledgement; this does not turn the gap into a supported fact.

Books include synchronized Word/Excel catalogs, compiled PDF bookmarks, exact
selected-source-page to compiled-page mapping, and an internal document/evidence
sheet. Legacy one-file entries remain accepted. Task-scoped `material-info`,
`material-preview` and `material-page` provide actual converted page counts and
page-image reading without relying on a browser PDF viewer. No database migration.
A verified Word conversion serves the selected evidence pages in both preview
and compilation. Invalid page ranges remain editable in a saved draft;
compilation validates them against the physical page count before publishing.

## Scanner case imports

`POST /api/scanner-inbox/import` keeps its existing case response and writes PDF
files through `store_case_file` with category `download_material` under the bound
case folder/`#下载材料`. It registers source metadata in `case_manager_files`,
checks folder availability and duplicate imports before contacting the printer,
and revalidates the binding at each write. The scanner page shows save progress
and the destination after completion. Device originals remain read-only.
Local scanner PDF and ZIP downloads use unassigned download records. Their file
responses carry `X-Stella-Save-Directory: downloads` so the macOS save panel
starts in Downloads even after a case folder was used.

### Case fact timeline

Cancelling a failed or interrupted timeline records `cancelled` with
`timeline_dismissed`. The workbench returns to the completed parent or latest
completed timeline, or reopens material selection if none exists. History
remains accessible. A confirmed selection posts `reselect_timeline_id` and
selected paths to the existing task creation route. It snapshots the current
files, carries forward exclusions and omits unchecked files from later automatic
addition. For an append it validates the original parent revision and inherits
only that parent's reviewed events. Resume still verifies the original hashes.

`backend/case_timeline.py` provides literal-citation validation, date precision, review normalization and deterministic chronological exports. `timeline` jobs reuse workflow material snapshots and parsed-source hashes, process every chunk in checkpointed batches, and optionally compare a reference legal document using the existing fact-check engine. Sorting bounds for month/year/ranges are internal only; unknown and relative dates are not inferred. Date differences and duplicate candidates require human review.

The timeline tab lists only this case's timeline jobs, including completed
agent deliveries. Hovering from a different workspace reads history without
activating discovery or consuming pending agent navigation. The case-scoped
`PUT .../tasks/{job_id}/timeline-name` compares `previous_name` (initially
empty) and writes only `timeline_name` on completed records under the workflow
and case-folder locks. This label is independent of review revisions and
export filenames. Naming an unsaved delivery uses the existing explicit
save-to-case flow before setting the label.

Current and historical timeline records are normalized on read without changing
their saved dates or records. Whitespace, full-width digits, Chinese numerals and
common complete date formats map to precision-preserving bounds; an AI date may
only be realigned to an equivalent literal expression in its cited quote. The
index and reading pane use the same date nodes. Each known date appears once.
Unresolved dates share a section with each event's literal date visible. Each
side's facts share a card for the date or section.
Categories and explicit requests distinguish separate facts within a day.
The locally remembered compact view uses the full width for reading, with
abbreviated fact text and individual review controls. Source links appear in
the detailed view. Each review and export uses the full saved text.
A shared, reversible display projection groups unedited exact-day extractions
with matching actors, cited passage and fact descriptions. Word and PDF
counterparts with the same path stem, source party, actors and description
also qualify at day, month or year precision when their normalized quotations
match, contain one another at a passage boundary, or share a complete dated
clause that contains the stated fact. Known source attributions, including
variations in how a payment table is introduced, are ignored for matching. An omitted
case-context qualifier is tolerated only for identical quoted passages.
For separate documents, the projection also compares the dated act in each
summary with its literal citation. It checks the direction of the act, object,
issuer and numeric details, including equivalent monetary units. Model suggestions
can support compatible paraphrases but cannot bypass the pairwise checks.
For longer and shorter accounts, the complete leading act must agree in both
summaries and the shared original passage. Attribution and displaced measurement
units are normalized only for comparison. A contract form and prose at different
locations in one file may match on verified property, total price and area or
contract title. Explicit discrepancies in units, parties or identifiers block
that match. Separate payment rows in the same file stay separate. Timeline
refresh compares group IDs even when the saved revision has not changed.
Conflicts, manual or amended records and uncertain dates stay separate.
A legacy rejected date stays blank. Its citation may join a dated document
record only when it starts with that same complete sentence and contains a
single explicit day. The dated record remains the representative.
Every original ID, review and citation remains
independently accessible, and group deletion moves all visible member records to
the existing reversible deleted state. Formal previews and exports share the
projection; the JSON audit retains raw records and group IDs. Historical
artifacts and task snapshots are not rewritten.

Extraction keeps the four-fragment checkpoints. Only additional context
competes for the remaining model budget, starting with adjacent fragments.
An AI citation with layout differences must map to a unique literal slice
of its assigned fragment through the shared citation index. Cross-document
comparison prioritizes same-day records from different files. When complete
documents exceed the comparison budget, the same request can check intact
quotes for duplicates only. The coverage notice reports the restriction.
Manual citations and the original date and number checks remain strict.

Additive task routes `PUT .../timeline`, `GET .../timeline-source`, and `GET .../timeline-fragments` retain case scope and original hash checks. Reviews use optimistic revisions and immutable version folders. Manual additions must cite a literal fragment from the fixed task cache. Outputs include reviewed event tables and neutral numbered SVG/PDF chronologies; event spacing does not represent elapsed time. The host keeps its existing tab and opening event identifiers while its entry label now names timeline capability.

### Timeline export presentation

`backend/timeline_presentation.py` normalizes `export_options` (`style`: axis/table/cards; `include_evidence`: boolean) and shares visible-event selection, deduplicated sources and visual rendering across previews and exports. The timeline review PUT accepts options additively, retains immutable output revisions and rechecks originals. `GET .../timeline-preview` accepts a saved revision plus presentation options, validates case/task scope and source hashes, renders the first eight included events to escaped SVG, and never writes artifacts or invokes a model.

Word references are native OOXML endnotes, with decimal numbering, internal bookmarks and NOTEREF fields for shared citations. Hidden evidence removes reference marks and the endnotes part from Word and source sections from visual/Markdown/Excel delivery. Source positions that are not verified are omitted from formal notes; the workbench and JSON audit retain original citations and limitations. Review states and excluded records remain in the audit, while formal delivery contains included event text without review columns. Layout options apply to Word/PDF/SVG; Excel remains a fact table. PDF pagination uses existing PyMuPDF Story; no new runtime dependency or schema migration.

## AI generated files

Direct AI instructions request complete fenced files for drawing and file creation.
`backend/ai_artifacts.py` validates bounded text artifacts (eight files, 256 KiB each);
SVG XML and JSON must parse, HTML must be a complete document. Descriptors are derived
from the persisted answer, including legacy code blocks, so there is no new storage
or migration. The message export API adds `artifact_index` and returns original file
bytes or the existing Word conversion for text artifacts. The AI workspace uses the
existing unified downloads flow for delivery. HTML/SVG previews are isolated in
sandboxed frames with restrictive CSP and active/navigation elements removed.
Generated content is never executed on the host. This channel has no raster image
generation service; SVG drawing is available without claiming native image synthesis.


### Case-related knowledge (2026-10-15)

`backend/case_knowledge.py` owns local article retrieval, grounded topic extraction,
per-article usefulness assessment and report generation for the additive
`knowledge_match` task kind. The injected ArticleRepository reuses the article FTS
helper with a complementary escaped LIKE ranking, interleaved and deduplicated even when FTS has hits. At most 48 grounded topics are retrieved against; further proposed topics are counted visibly. At most 120 unique candidates are retrieved,
40 substantive bodies are assessed and 20 recommendations are delivered (10 shown
initially). Insufficient bodies, excluded candidates and failed assessments remain
visible in coverage/audit data. No external search or legal currency check occurs.

The workflow processes selected case chunks in checkpointed batches. Article
body fingerprints and analyzed fragments are saved once in a hash-checked task snapshot;
recommendations require literal quotes on both the article and case side. Per-article assessment prioritizes up to six article-matched issues and twelve case chunks; analyzed issue/source IDs are retained in the audit, including failed candidates. Requests
may contain only pasted document text, only files or both. Optional position, focus
and modified research questions are untrusted instructions for the research task,
not facts. Current article identity/content is compared when opening its snapshot;
changed/deleted articles retain their historical analyzed context.

`GET .../tasks/{job_id}/knowledge-articles/{article_id}` enforces case/task scope
and never fetches arbitrary article IDs. The existing source route accepts validated
knowledge references and safely serves pasted-document text when appropriate.
Word and audit JSON outputs use the existing versioned task publication protocol.
The frontend can explicitly add an article using the existing case-research API;
recommendation generation performs no article-association writes. Article opening
uses version-1 `apex:workflow-open-article` with articleId, accepted only from a
same-origin registered CASE_WORKFLOWS iframe.

## AI context and scoped memory

`backend/ai_context.py` owns migration 21, request-scoped context construction,
scoped recall and persisted extraction jobs. Only new messages explicitly marked
eligible after the migration epoch participate; legacy messages remain viewable.
`history_key` and `current_message_id` identify the saved current request across
all ask scopes and both file endpoints. The server validates conversation/message
ownership and explicit case IDs. Mixed-case conversations do not borrow case memory.

History saves upsert stable message IDs, synchronize removals, and optionally
compare the conversation revision. New UI clients always send the revision.
`context_usage` records the selected memories, summary version and source messages.
`GET/PUT /api/ai-context` exposes summary/recall/exclusions with optimistic revision
checks; `POST /api/ai-context/rebuild` explicitly retries/rebuilds eligible content.
User-memory status and version endpoints support confirmation and audit history.

A single bounded worker runs after a successful answer is persisted, using that
answer's selected model. Jobs persist across restart, deduplicate by user message,
and recheck conversation, summary and memory revisions before committing. Only
verbatim user spans can become automatic memories; assistant legal conclusions
are not extracted as facts. Conflicts suspend both alternatives until confirmation.
Deleted/edited memory content is suppressed against automatic re-creation.
Per-turn no-memory messages remain in current-chat context but cannot be mined
or recalled across chats. Deleting a conversation removes derived context while
retaining separately saved memories with a missing-source indicator.

Input accounting uses a conservative UTF-8 byte upper bound and reserves response
space. `STELLA_AI_INPUT_BUDGETS` optionally maps catalog model IDs to application
budgets; the default is 24000, not a provider context-window claim. Full prompts
are checked before provider calls, including actual fallback output allowances.
Insufficient space returns an explicit 413; original source data is preserved.

### Context audit and concurrent chat generation (2026-10-16)

Migration 22 separates `history_version` (message save leases) from conversation
`version` (context settings and generation snapshots). Inspecting or editing context
never adopts another window's history lease. Browser legacy imports retain the
server-returned lease. Source-grounded summaries survive independent memory edits.

`private_context` follows selected private messages through derived AI answers;
such answers stay in the same conversation and cannot enter cross-chat recall
or automatic summary sources. The migration propagates existing eligible taint
chains and invalidates affected automatic summaries. Jobs record capture consent
at creation; disabling auto-capture does not disable conversation summarization,
and later enabling it does not retroactively grant extraction permission.

Workers claim jobs with the current generation in a transaction. Rebuilds queue a
replacement generation; stale responses cannot cancel or overwrite it. Incomplete
or malformed provider JSON becomes a visible failure, and additional source
batches remain pending until covered. Rebuild retries failed work plus the latest
turn, without rerunning every completed extraction.

The shared AI panel owns a conversation-keyed task map, with at most four active
generations. Request inputs/controllers/results belong to their original key;
legacy loading variables describe only the visible conversation. Navigation and
new chat creation keep other requests alive. Drafts, cancellation and recovered
answers retain their own conversation identity. Pending task storage accepts old
single markers and bounded arrays. Recovery polls sequentially, avoids forcing a
conversation switch and reports invalidated server state rather than waiting forever.

Memory/context sheets reserve translucent materials for chrome; source cards and
editing surfaces remain quiet and readable. Footer actions stay visible while
the body scrolls, with reduced-motion/transparency and narrow-screen behavior.

Local restart verification is shared by the desktop command and restart API.
`restart.py` reads environment or ignored private login configuration in memory,
then checks loopback status for a new PID and current source. Credential loading
has a timeout; unauthorized, malformed or stale responses cannot report success.
The desktop command propagates this result and opens the configured port.

## Case memo and ledger attachments

Migration 23 adds `resources_json` to the two existing timeline tables; fresh-schema
definitions include the same column. Multipart `with-resources` endpoints validate
kept resource IDs against their owner and save text plus metadata in the existing
timeline transaction. Uploads use opaque UUID names under
`uploads/case-entry-resources`, with 40 items per record, 50 MiB per file and
100 MiB per request. Failure removes newly staged uploads. Explicit removal of an
upload deletes its managed copy after commit; unlinking never alters local sources.
Record/project deletion removes metadata; managed uploads retained by that deletion
remain part of uploads storage rather than deleting legal source material implicitly.

Authenticated resource listing/download/open routes validate record ownership. Local
binding uses the reminder module's loopback, Origin/proxy and strict path checks;
remote listings omit paths and desktop actions remain local-only. Legacy JSON CRUD
preserves resources. Case details use one fixed-size, scrollable reading/editing
canvas for memo and ledger records, with draft attachment changes submitted only
on Save. The older research workspace and offline snapshots retain existing text
behavior; case-detail attachment management requires a connection. PWA shell 254
refreshes compatible assets without removing cached business records.

## AI enhancement audit (2026-10-17)

Direct/web requests validate mandatory input before external search. The shared
public-web adapter ranks verbatim passages across the entire fetched page, retains
table rows and immediate qualifications, and deduplicates sources/passages.
Adaptive 4/7/12 KB UTF-8 evidence ceilings remain bounded by the direct request's
remaining application budget and 8,000-token output reserve. No extra model call
is used for compression. Only represented sources are returned; incomplete topic
coverage is explicit. Source retrieval time remains distinct from publication date.

Terminal stream failures preserve their message and status. Actual disconnects
continue through the original request's progress state; provider EOF without a
finish marker is a transport failure, not a complete answer. Whole-answer fallback
remains available for browsers without response streams. Persisted Skill selection
is visible/validated, and mandatory Skill overflow identifies that setting.
Cancellation requires JSON success; stopped/error answers are not memory sources.
Main/lazy bundle versions move together; offline snapshot stores are unchanged.

File questions share a budgeted original-span selector: every selected file must
be represented before additional relevance-ranked spans are admitted. Large input
that cannot represent every file is rejected explicitly. Responses disclose partial
retrieval, not whole-file review. File-route errors and cancellation update progress
before HTTP exception conversion; context scope and no-memory boundaries are retained.

Direct web planning has an independent eight-second deadline and 450-token output
ceiling. Timeout falls back to local query construction, preserving explicit site
filters, dotted API identifiers and an immediate follow-up's user antecedent.
This deadline does not shorten the final-answer provider timeout.

## Selected-Skill follow-up correction (2026-10-17)

A persisted litigation Skill was still overflowing the initial 24,000 ceiling.
Task Skills now load only one complete SKILL.md (bounded to 48 KB), with no
recursive installation/reference/source injection and no silent core truncation.
Basic identity/memory/greeting questions bypass task instructions but retain the
same scoped memory context. Other references are explicitly not claimed as read.
Official deepseek-flash/deepseek-v4-pro use a conservative 64,000 application
ceiling; unknown/gateway routes stay at 24,000. Deployment overrides remain first.
Provider capacity reference: https://api-docs.deepseek.com/quick_start/pricing/ .
Frontend assets advance to 2026101702 and offline shell 259.

## OpenCode Go Grok 4.7 (2026-10-17)

`backend/ai_responses.py` adapts the Responses endpoint to the existing choices
and usage contract in both AI gateways. Only `opencode:grok-4.7` selects it.
Requests replay local messages with `store=false`; streaming displays output text
only and requires a completed/incomplete terminal event. Existing model defaults,
hidden preferences and Chat Completions routes are retained.

## Storage output review

The cleanup endpoint in `storage_routes.py` uses the management gate from
`main.py` and delegates to
`storage_cleanup.py`. Each existing cleanup type has its own operation, using
the same paths and classifications as the storage inventory.

GET /api/storage/preview and POST /api/storage/reveal require local management
access. They resolve a category, opaque file ID and revision against the current
inventory. The shared attachment viewer requests PDF pages on demand and the
server checks the file again on each request. Desktop location selects the
listed item in Finder or Explorer. Neither action changes the cleanup selection.

The storage dashboard distinguishes cleanable caches, rebuildable search resources,
manually reviewed items (the existing optional kind), and protected system data.
GET /api/storage/files?manage=true requires management access and returns the
selection preview. The compact overview omits archive filenames. POST
/api/storage/cleanup with manual_files accepts only a category and selected
ID/revision pairs. storage_manual.py resolves them against current inventory,
grouping archived database files with their transaction sidecars. Scheduled
backups and active storage trees are outside this selection. The rebuildable
operation accepts a search category and preview revision. storage_rebuild.py
verifies installed model files or clears and compacts the current derived index
under SQLite locking. Neither operation is part of cache_batch.

Storage management classifies outputs as optional generated artifacts.
GET /api/storage/exports returns every regular output file with relative path,
size, purpose, modification time and a stat revision. The browser renders 50
rows per page, supports searching all rows and exports a full CSV manifest.
GET /api/storage/exports/download returns attachment-only bytes. Manual cleanup
uses POST /api/storage/cleanup type export_files with 1-200 name/revision pairs;
all paths and revisions are validated before deleting any selection. Traversal,
symlinks, changed files and sources outside outputs are rejected. Existing
storage cleanup contracts remain compatible.

## Download-center analysis and selection (2026-10-19)

Explicit download anchors share the staged adapter, including detached anchors and
case/expense/research export buttons. Source panels cover all current export areas.
GET records adds actual disk size, availability, revision, global size sorting and
inclusive Shanghai created-at bounds. Unknown size sorts last. Analysis only treats
a missing file with a readable parent directory as missing; offline directories,
unlocated browser history and batch summaries remain separate. Confirmed cleanup
rechecks server-owned IDs and removes display metadata only. Selected physical files
require a revision match and are sent to Finder Trash; batch results retain errors.
No database migration or automatic filesystem deletion is introduced.

## Public distribution updates and administration

Public updater-enabled builds use Sparkle 2.10.0 and macOS 12, with an app-only
signed update ZIP, immutable GitHub Releases assets and a Pages appcast. The native
public executable owns backend launch/shutdown; SQLite backup precedes new build
initialization. All user data remains outside the replaceable bundle. The private
development shell keeps its existing runtime and identity. Consent-based anonymous
heartbeats feed a separate Workers/D1 service; a generated administrator password
and signed session cookies protect its dashboard without Cloudflare Access.
See `docs/PUBLIC_UPDATES_AND_ADMIN.md` for contracts, publication order,
recovery, telemetry limits and metric definitions.

The public administration entrance is `https://stella-admin.pages.dev`, including
`/v1/events` for new app builds. Its Pages Function forwards original requests to
the existing statistics Worker using a private Service Binding. Database, login,
rate limits and scheduled GitHub synchronization remain owned by the Worker.
Automatic asset clean-URL redirects are disabled; the Worker explicitly resolves
login and dashboard HTML while preserving error statuses.

Website visit analytics is a separate public ingest path. `website_events` holds
pageviews, section views and download clicks; `website_interactions` holds the
2026-10-31 video, chapter, source-install copy, platform-tab and AI-assistant
control events. Both store only anonymous visitor/session hashes, public control
identifiers and coarse request-derived categories. The authenticated dashboard
applies one date/device filter to both and exports them together. See
`docs/PUBLIC_UPDATES_AND_ADMIN.md` for payload allowlists and release order.

## System messages and shared personalization

The same public-admin Worker/D1 owns `system_messages`. Admin-only same-origin
POST publishes immutable plain text or withdraws an ID; the protected dashboard
previews content and paginates history. Public `GET /v1/messages` (CORS, no cookies)
returns at most 100 active messages; one atomic insert enforces that bound. The
canonical homepage adds its top-right bell in local/public/PWA editions alike.
Clients fetch without identifiers independently of statistics consent, poll only
while visible every five minutes, and keep bounded read IDs/last-known text locally.
Opening the panel clears the current red dot; successful refresh removes withdrawals.
The focus-contained custom modal supports macOS 12.0 WebKit. Offline copies persist
until reconnection; closed apps fetch when they next run.

`backend/appearance.py` owns one existing app-preferences row for the user name and
firm identity, separate from the application brand. Blank/new-user defaults are
shared by all code; configured local data is retained outside the app bundle.
Browser previews and DOCX/bundle/case-save paths read this same profile, with
validated PNG/WebP logo input normalized to PNG. Settings edit shared greetings
without resetting conversations. Canonical customization notices lead to the
unchanged meeting/approval pages after explicit acknowledgment or remembered choice.

`backend/ai_custom.py` stores custom Chat Completions/Responses providers only in
owner-only ignored runtime JSON. Namespaced allowlisted models are added to the
same provider catalog and shared transport used by AI enhancement, purpose models,
judicial-message analysis and hearing-notice analysis. Existing imported allowed
sets retain object identity across runtime reload. API payloads mask keys; unknown
custom IDs fail closed. See `docs/PUBLIC_UPDATES_AND_ADMIN.md` for contracts.

## Temporary storage review

Storage management exposes per-entry `temporary_items` under the existing
`temp_files` storage-info item. `backend/storage_temporary.py` owns purpose and
retention advice, metadata revisions and selected cleanup. Unknown, SQL, database
and sensitive files are protected. Only recognized generated artifacts can be
selected, with a second confirmation, all-selection validation and fail-closed
open-file inspection. Legacy requests without explicit items never empty `.tmp`.

## MCP service setup (2026-12-20)

`GET /api/mcp-servers` exposes `setup_group` and `setup_supported` for the manager.
The built-in law and case services need no key. Existing mail and drive flows keep
their own controls. With no shared key, the page opens the task guide first.
`POST /api/mcp-servers/{server_id}/setup` accepts an optional `api_key` via the
same-origin management gate. Empty input checks the existing credential. New
credentials require official endpoints throughout the group and a matching
initialize result from the selected endpoint before an atomic local save.
The response contains `ok`, `latency_ms` and `shared_count`. Only the tested
endpoint gets a test result. The original PUT remains available in advanced
settings. The local QCC helper uses its own authorization and
`QCC_DOCUMENT_STDIO_COMMAND`, separate from the online document endpoint.
`openAskFromMcpSetup(serverId)` locates an available source without selecting it,
replacing a conversation or sending a prompt.

When only the national law database is selected, a complete title-and-number
or count request skips LLM planning. `backend/national_law_qa.py` matches one
effective edition, validates sequential article headings for counts and extracts
requested provisions from the official body. The optional form flag
`national_lookup_only` on `POST /api/ask` rejects unsupported requests instead
of using a default model. The health check probes both title and article search.

## Mail account setup (2026-10-20)

Settings → 工作空间 → 服务与资料 exposes one 邮箱配置 entry with three secondary mailbox tabs. They reuse
`/mcp-manager?mail=qq_exmail|netease_exmail|qq_mail`, a filtered view of the
canonical manager with its existing credential form inline and connection test.
Switching tabs preserves independent unsaved drafts in page memory without saving. The
ordinary MCP entry resets to the complete catalog. Per-provider instructions are
shared between the filtered page and ordinary drawer; no second credential store,
mail adapter or API is introduced.

### Mailbox connection and UID scope

Direct IMAP and SMTP verify certificate chains and server hostnames. Single-message
deletion requires UID EXPUNGE support and never uses a folder-wide cleanup command.

The mailbox list and detail return an opaque account scope from the authenticated
login and an opaque cache scope derived from the selected folder and IMAP
UIDVALIDITY. The browser can use its stored summary and body only after verifying
the exact folder scope. Reopening cached mail also verifies that the UID still
exists on that connection, without fetching the body again. The service follows
the same scope check for its summary cache.

`frontend/mail-cache.js` runs on workspace and standalone mailbox startup.
It copies each `qqmail_cache_v1_`, `v2_` or `v3_` string to the `folders` store
in the dedicated `stella-mail-cache` IndexedDB database, preserving its key.
Only matching, committed copies with an unchanged source leave localStorage.
Earlier versions stay isolated. The reader accepts only matching v3 account,
folder and server scope. Frames share the write queue. Quota failures retry
with summaries alone, then retain the full list in memory for this session.
Mail preferences, workspace state and drafts keep their existing stores.

Mail detail returns the full decoded text for reading and quoting. The MIME
decoder selects one alternative per group, preserves separate inline body
parts, and resolves bounded raster images from related MIME parts. The reader
sizes its sandboxed HTML frame to the body and adapts NetEase Mail Master
attachment tables without changing their download URLs. Body render version 3
replaces stale rendered details when opened. Large messages stay in the
selected view without displacing persisted summaries.
Legacy entries lack this proof and are rebuilt from the server. UID actions from
the mailbox and home reminders carry the expected scope, which the service checks
on the selected connection before fetch, flag changes, or attachment collection.
The status response identifies the configured account during connection failures
so a retained tab can detect failed switches. Contacts use the login scope. Home
reminders fetch mail online and preserve local case reminders in offline snapshots.

## Frozen resource integrity

The shared sanitized snapshot includes the committed public Fada page/crawler, never the local Fada data directory or user notes. Fada reads immutable resources through `_RESOURCE_DIR` and stores recipient updates/notes under `RUNTIME_DIR/fada-wang/data`; a missing runtime cache is populated logically from the committed public page. Rendering merges current data without rewriting the signed bundle. Mail cache/attachments, invoice export history/automation and filing certificate storage use the runtime root.

`backend/package_integrity.py` generates a resource hash manifest and discovers HTML GET entries plus static references from the sanitized snapshot. Both Mac and Windows frozen service checks must load these entries and a populated Fada catalog. Mac precompiles Calendar, Contacts and Vision helpers into `Contents/MacOS`; the backend resolves these helpers from the running bundle, retaining development fallbacks. Contacts permission text is included in Info.plist.

## Case record formatting

`apex-case-record-editor.js` adapts case memo/ledger draft textareas to the existing
knowledge article editor and sanitized Markdown/HTML renderer. Same-origin hosted
pages use the main editor directly; standalone pages lazily load the same host.
A record session applies content/title to the still-connected draft and never
calls article save/layout/annotation/upload/export APIs. Explicit record Save
keeps the existing resource transaction, optimistic revision and offline contract.

The frontend builder derives `apex-record-typography.css` from the canonical article
and editor rules. The inline record canvas is editable, shares the host color tokens,
and renders already-formatted HTML without repeating article heading inference.

## Shared Mac update entry (2026-10-22)

Local and packaged shells compile `ApplicationUpdates.swift`, register the same
menu entry and use pinned Sparkle with the same architecture feed/trust key.
PublicDistribution owns packaged backend lifecycle and telemetry, not a separate
updater. Source-connected shells probe official versions without overwriting the
source attachment or switching data directories; a shared delegate blocks install
checks before download for source/unknown identities. Official bundles keep native
full/delta updates. Probe results distinguish source progress from public release
numbers and report network/configuration failures. Local rebuilds now require
macOS 12, stage and sign before replacement, and retain a recovery app. This change
does not publish an installer or restart the local backend.

Local business identity: `backend/business_profile.py` reads `stella.business-profile.v1` in the installation SQLite `app_preferences` table. Firm/bank defaults and chapter approver names never reside in source. Existing people, clients and cases stay in their established SQLite tables; initialization never seeds people or clients.

Material task citation recovery (2026-10-24): `backend/material_analysis.py` builds bounded deterministic passage catalogs from immutable parsed sources. The model selects passage IDs; quotes and offsets are restored by the program. Legacy quotes accept whitespace-only alignment. One bounded validation correction uses the pinned model and task call budget; diagnostics stay in local runtime checkpoints and source audit exports. Existing completed batches remain compatible.

## File question evidence coverage (2026-10-24)

Both local attachment and bound-case file questions reuse `_budgeted_file_chunks`.
Complete extracted texts take priority when the request/model budget permits.
Longer documents use local query relevance, generic headings, duplicate suppression
and adaptive position/section diversity, with fair rounds across selected files.
The selector preserves original text and index-relative character locations and
makes no additional provider calls. Per-file extraction/supplied counts appear in
both the provider prompt and existing research trace. Partial coverage never
establishes absence from the original file; FILE references identify passages.
Extraction success remains distinct from faithful parsing of every source format.

The second coverage review moves synchronous upload parsing and evidence selection
off the event loop. Selection carries the request's context budget into its worker
and cooperatively cancels. Duplicate/position scores update incrementally. Original
excerpts retain neighboring conditions plus inherited section labels. Shared file
prompt construction accounts for all evidence framing before admitting optional
external results; over-budget results are explicitly excluded with their sources.
Fallback cards identify distinct files even when the model omits valid citations.


Material workbench reading flow (2026-10-25): records are a secondary workspace action; one-role workflow pickers assign directly with the existing v1 message. Compose and result screens are mutually exclusive, preserve unsubmitted input while polling, and default results to issues/gaps/conflicts, with separate statement/timeline views and six-at-a-time rendering. Evidence is expandable and all original artifact/source routes remain available. In material mode the legacy workflow list is hidden and its polling stops. Model/project selection, request budgets, pause/resume, case scoping and idempotency remain unchanged.

New workflow PDF parses use `backend/pdf_body.py`: identifiable mastheads and page labels are separated from body text; arbitrary repetition is never a sufficient deletion rule. Physical page markers and original PDFs remain unchanged; removed lines and reasons stay in the pinned parse cache. Missing OCR coordinates use a narrower masthead/page-number rule. Ambiguous content, body clauses, dates and monetary values remain. Existing parse caches and completed artifacts are never rewritten. The rule does not correct arbitrary OCR character errors or guarantee table reading order.

Material analysis selects exact source passages of at most 320 characters, prefers concise goal-specific findings and requires actual incompatible statements before proposing a conflict. Exact duplicate items are removed without semantic merging. Report bodies use source numbers, and repeated verbatim evidence appears once in a source appendix; JSON retains full offsets and audit records. Existing pending batches and legacy literal quotes remain compatible.


Material task second review (2026-10-25): new requests pin `material_input_version=1` in request JSON after hashing user parameters. Existing request keys still return the original configuration, and old children/cache/batch numbering remain untouched. New pasted text is an immutable citable source (draft-* IDs, SHA-256 of the full pinned text, extracted-fragment locators) in the same parse cache as files; text-only tasks are accepted. Their text does not become a separate set of fact-check claims, so the ordinary timeline/material analysis budget remains sufficient. Existing knowledge-match text handling and other workflow draft semantics remain unchanged. The existing source endpoint returns only the selected task's verified reference text; no new route or migration. Source audit exports retain the pinned pasted text. History adds a bounded `goal` field while omitting request JSON and draft bodies.

Client task selection retains the old complete record until the requested detail is available, disables stale actions during selection, invalidates outstanding reads before controls, and resumes refresh for the current case after controls finish. Temporary read errors retry only for active jobs and stop with page lifecycle. Open evidence/audit disclosures survive same-task polling. Saved results can load when model/project options are temporarily unavailable. The form separates range, goal, configuration and submission; past results and new input never render as competing primary panels. Context navigation shares one consistent order and ResizeObserver-driven sticky offsets across workflow modes.

## Selected-text reminder drafts (2026-10-25)

The main host's existing page-context bridge includes four selected-text recognition
actions across same-origin pages and dynamically nested mail srcdoc documents.
A fresh case-manager workspace receives the text through a same-origin function
after frame loading and startup readiness; text never enters URLs or serializable
tab state. Cross-origin remote pages are outside this DOM bridge.

`backend/reminder_recognition.py` adds POST recognition routes for todos and appeals.
They reuse the notice file/OCR extractor, the configured hearing-notice model and
literal source case-number matcher. All todo drafts, including short commands,
use the selected model first. A blank model time stays blank. Local time parsing
is reserved for default-model failures and is disclosed in the editor.
An original docket takes precedence. Without a docket the model can quote a
case reference in the same call. The local matcher checks that quote against
the source and allows an omitted company suffix with a matching case subject.
Only a unique active record supplies the case ID and full title. The model
never receives the case list. A retry replaces only automatic associations.
The four reminder forms, contact splitting and opponent recognition allow the
default model 20 seconds for up to 1,000 characters or 60 seconds for longer
sources, including retries. On timeout the form reports local extraction.
Connector-specific timeouts and errors are preserved. PDF and image extraction
runs off the request loop. Stopping a reminder request ends the browser wait,
keeps inputs and ignores late results, including after a retry.
Only extraction runs. Existing form Save owns
record writes and calendar synchronization. Missing dates and periods remain blank,
and no legal-period or holiday deadline inference is performed. Async responses
are fenced to their original drawer. Shell 283 refreshes the shared cached assets.

### WebKit mail context clicks (2026-10-25 review)

WebKit suppresses context callbacks in script-disabled mail documents, unlike
Chrome. The macOS window's local right/control-click monitor now calls
`window.apexOpenSelectionMenuAtPoint(xFraction, yFraction)` in the trusted loopback
host. That function follows only same-origin frames at the click position, reads
the actual selection and opens the existing menu in the host document. Password
inputs and inaccessible remote documents return false. Text is captured only for
the menu; no AI request happens until an action is chosen. Coordinates scale with
viewport size and magnification. The original event is replayed when no selection
exists or evaluation fails/times out. Mail sandbox restrictions are unchanged.
The local native shell must be rebuilt once for this monitor to take effect.
Recognition handoff also verifies the precise editor instance after async setup.

## Ordinary todos without case ownership (2026-10-25)

Migration 26 allows NULL `case_manager_todos.case_id`. The migration runner backs
up the existing database before rebuilding that table, preserving IDs, columns,
indexes/triggers, local-shortcut foreign keys and AUTOINCREMENT high-water. Both
fresh initialization paths use the same nullable case reference. Ordinary todos
store an empty case title; saving never creates a placeholder case. An explicit
existing case ID binds a todo and the persisted case title comes from that record.

The global list/snapshot, dashboard, home reminder/cache signature, event calendar
and calendar synchronization include standalone todos. Case-specific and series
queries retain their explicit ownership filters. Completing an ordinary todo
records its completion date and removes its reminder without creating a case
ledger or project. Linked todos keep the existing case-ledger completion path.
AI recognition and manual forms share the same Save API; association is visibly
optional and save errors are displayed in the existing toast. Shell 285 refreshes
the form assets while preserving business caches.

## Todo calendar reminder rules (2026-10-25)

Migration 27 adds `todo_reminder_days` and `todo_reminder_time` to the existing
calendar settings. Default `[0]` with empty time preserves each todo original
reminder hour. Explicit time and days alter calendar alarms only, retaining event
start and recurrence. Older settings clients that omit these fields preserve saved
values. The migration runner backs up existing databases before upgrade.

## Series child table editing (2026-10-27)

The child table retains a visible row ID and column key with viewport offsets across
mode switches and local rerenders, excluding hidden selection headers and frozen
overlays. Editable/display cells share content geometry. Mode exit waits for pending
and dirty rich-cell saves; failed saves retain user input. Successful saves render
canonical response values and formats. The existing cell PATCH treats case_no and
court as whole newline-delimited display columns, updating their structured records
without appending the original displayed values again. Counterpart fields and filing
metadata remain on their existing rows. No schema change or live-data cleanup occurs.
Unchanged lines retain their record identity across reorder/removal; concurrent mode
clicks coalesce and workspace identity fences callbacks after navigation.
Shell 289 refreshes the local/offline assets without clearing business storage.

## Article spreadsheets (2026-10-28)

Excel article readers embed `/article-spreadsheet?article_id=...` and use additive
GET/PUT `/api/articles/{article_id}/spreadsheet` plus GET `.../export`. Existing
source files stay intact. Immutable managed copies live beneath uploads in
`article-workbooks/{id}/{sha256}.xlsx`; `app_preferences` holds the authoritative
revision pointer. A write transaction fences both workbook bytes and article body,
updates search paragraphs and invalidates knowledge claims with the pointer. A
failed transaction removes its new copy. These files are runtime data, not source.
XLS conversion preserves values and is disclosed before editing; XLSX preserves
workbook formatting and formulas without executing formulas on the server.
The 50-by-20 viewport and file/cell bounds keep rendering and editing bounded.
`apex:article-workbook-saved` carries `{articleId, content}` to the owning same-origin
article frame host, which checks source window identity before updating its cache.
Body tables use the existing article editor and save route; shared HTML sanitizing
preserves cell spans and styles, and Word export maps row height/spacing/borders.


## AI Enhance reliability and efficient document reading (2026-10-28)

`ai_input` owns request-local source allocation and shared model-request counting;
`ai_context` estimates text tokens and supplies source-scoped memory. Official
DeepSeek context capacity was verified against provider documentation before
replacing the former 64KB byte ceiling. Input estimates retain headroom; exact
provider usage remains authoritative. Nested planners/retries share one bounded
foreground allowance and reserve final-answer requests. Complete selected files
are scheduled in ordered batches rather than silently reduced to excerpts.

Each foreground question owns one cost meter shared by model attempts across
planning, retries, fallback, continuation and a matching OCR consent retry.
`ai_pricing` prices individual calls by model, provider, start time, context
tier and reported cache reads. Official OpenCode charges take precedence over
list prices. Missing prices and interrupted calls without usage are marked
separately. Background jobs, OCR and search service charges are excluded.
The existing progress, cancellation and answer responses expose an additive
`task_cost` snapshot with numeric counts and separate CNY and USD totals.
For supported official endpoints the final call can stream upstream to count
output during generation. Only direct answers forward answer deltas. The
provider's final usage replaces provisional counts. No extra model request is
needed. Saved replies keep the snapshot in message metadata, separate from
prompt text, memory and exports. Progress and streaming previews follow the
bottom until the reader scrolls up. Returning to the bottom resumes following.

`file_text` extracts complete Word text independently of the article renderer.
Parser v5 and sample recognition share checkbox decoding for Wingdings
and Wingdings 2 and read just one representation of a drawing with fallback
text. DOCX indexes and upload sessions refresh on demand. Other formats
keep their v3 caches. Word previews
can match older excerpts that omitted symbol runs while retaining literal
Unicode checkboxes. `file_vision` first inspects PDFs locally, reuses native text and
renders only scanned or task-relevant graphic pages. Model/transport capabilities
come from verified mappings, bounded provider metadata discovery or custom
`vision_models` settings. Chat Completions and Responses preserve
image inputs. Images remain transient and never enter saved history; visual
failure never switches images to an unselected text-only provider. File research
can use locally extracted outlines or reuse an already completed visual reading.

Case AI expands table fields on demand, keeps all table names discoverable and
rebuilds bounded valid query-result JSON each round. Read-only snapshots,
authorizers, original data and source IDs remain authoritative. Shell 293 refreshes
shared generated assets without clearing drafts, offline records or attachments.
See `docs/AI_ENHANCE_RELIABILITY_20261028.md` for verification and remaining limits.

## Internet-only case retrieval (2026-11-02)

`public_web_cases` exits before local KB/MCP routing. `public_case_answer.py` bounds model query planning and validates stance quotations against court text; identifiers and links render from parsed source fields. `public_case_discovery.py` discovers and fetches public judgment pages through the existing validated public-web transport alongside the Wikisource adapter. Snippets remain leads; complete identifiers and court reasoning are required for selected candidates. Known issue constraints survive semantic rewriting. This improves precision without claiming exhaustive retrieval or official/effective-judgment verification.

The case transport reads the configured system web proxy (without changing it), avoiding an HTTP-client/browser route mismatch on macOS. Wikisource reader HTML search and body pages back up JSON endpoints. Multi-case compilation articles are excluded when identifier/holding assignment is ambiguous.

### Case transport recovery (2026-11-02)

`CaseRoutes` races direct and configured system-proxy access after a short hedge delay, cancels losing requests, and never pins a failed route. Existing shared public-URL/redirect/size validation is retained for arbitrary web sources. Wiki JSON search and batch body reads precede HTML fallbacks. Per-request deadlines fit inside a bounded source budget; source cancellation returns already accumulated cases instead of replacing them with an empty result. Empty search results are recorded as zero hits, not network errors. Detailed diagnostics stay in retrieval records, while user warnings are deduplicated.

### Multi-path semantic case research (2026-11-02)

For the classification of a named instrument, discovery retains the article,
alternate instrument names and final legal effect as independent search terms.
These are query angles, not alternative fact paths. A matching instrument
must be grounded in the court text. A narrower conclusion needs an independent
review of a continuous passage, its scope and its difference from the claim.
The reporting counts reflect displayed cases. Reviewed counts retain excluded
and contrary cases for audit.

Public-only research builds up to three independent fact paths. It interleaves queries for each path and individual evidentiary issues. The two retrieval rounds share one deadline, with a shortlist of up to 24 documents per round and up to 32 in the merged pool. Shorter batches keep long conjunctions within the selected reasoning budget. Single-path follow-ups reuse completed assessments only for unchanged evidence. Cited regulations are removed before inferring court scope. Explicit filters remain in force. Cache keys include the query families, paths and follow-up state.

Direct support requires grounded proof of every necessary fact and a quote from the deciding court. An analogy requires a narrower point, an explicit difference and an independent review against the same holding. Analogies leave the path open for further search. At most two partially related cards appear. Public compilations can supply docket leads for one-hop lookup. They remain outside case counts and report evidence.

Standalone public search can read a separate index page-text field for recognized archives when the original page could not be verified. A document must have a caption, its own docket, party roles, holding, disposition, a dated judicial signature and clerk. Snippets and capped responses are ineligible. A fetched original takes priority. Index provenance remains visible in the answer, case selector and Word draft. Neither source establishes finality.

### Generic public candidate retrieval (2026-11-02)

Public case questions now use `public_case_planning.generic_case_plan`, with no legal-topic branches, canned fact paths or sample docket IDs. User-specific paths and optional fact-state kinds are generated per request. `case_hybrid` combines BM25 (word and character bigram features) with locally computed pretrained BGE cosine similarities and reciprocal-rank scores. The bounded shortlist reserves both lexical and vector candidates before model entailment checks; similarity is never a legal conclusion. `case_embeddings` uses a hash-checked 24 MB ONNX model, two CPU threads, bounded batches and a 512-vector memory cache. Inference is offline and installation is explicit via `scripts/install_case_embedding_model.py`; no weights enter source or public release artifacts. Missing/broken models report sparse-only fallback. This is hybrid selection over retrieved public documents, not a dense index of all Wikisource or the entire internet. Existing local KB search and MCP integrations remain separate and are not mislabeled as upgraded global semantic retrieval.

Public proof checking is domain-neutral: common necessary facts are carried into every model-generated alternative, and fact state is represented structurally (actual/agreement/legal fiction/unspecified). An independent counter-review sees the original question, paths and source quotations; broader statements cannot establish narrower user conditions. No housing/engineering words or test docket IDs appear in the public planner, generic semantic validators or vector ranking modules.

## Local knowledge hybrid search (2026-11-02)

Article search and Knowledge Center search opt into the additive `semantic=true`
parameter. Legacy clients retain text search. The existing intelligent/fuzzy switch
controls the article opt-in; `fuzzy=false` and author/tag/note scopes stay literal.
Full case identifiers and specific provision lookups do not use approximate recall.

`backend/knowledge_search.py` owns one shared, disposable SQLite sidecar in the
platform cache, partitioned by canonical business-DB path and index/model version.
The business DB is opened read-only by the finite background index worker. All
article body windows are indexed (220 characters, 180-character stride), alongside
separate title/summary fields. Approved knowledge indexes issue, statement,
conditions, exceptions and source titles. Text hashes reuse unchanged documents;
changed documents replace chunks atomically, and deleted records are pruned.
Startup performs an initial finite sweep. Successful article imports, edits,
deletions and restores queue the changed IDs on the same worker. A write during a
sweep stays queued until the worker can read the latest committed version. Claim
edit/review paths mark the index dirty. Request-driven sweeps are throttled to
once a minute, and there is no idle polling. No numbered business schema migration is required for
this disposable derived cache. It contains private source excerpts and vectors
and must never enter source or release artifacts.

Segmented FTS5/BM25 and local BGE dense recall independently search the eligible
corpus. RRF combines bounded result sets. The foreground applies existing field,
directory/domain/tag and knowledge governance/evidence/effective-date filters;
source hashes reject stale candidates. Exact literal article matches retain
priority; case/favorite ranking cannot independently admit a knowledge card.
The response adds `search_info` (actual method, build/coverage/fallback notice)
and per-hit `search_match` (channel, field, verbatim excerpt, offset). UI excerpts
are escaped, content matches reuse existing quote navigation, and knowledge cards
retain conditions/exceptions. Semantic similarity does not establish legal support.
Missing models, unavailable/incomplete indexes and offline fallback retain text
search with honest status. With the optional local relevance model unavailable,
case recommendations can retain stronger BGE matches at cosine 0.68 or higher
and report the threshold fallback. Models are reused locally without implicit downloads,
cloud inference or paid per-search calls. Shell 328 updates canonical generated
assets without deleting business/offline data.


## Path-balanced public case research (2026-11-02)

Public fact alternatives require distinct proof requirements; invalid duplicate paths trigger one bounded replanning and otherwise fall back to the complete question without claiming separate coverage. Each path contributes independent BM25 and dense ranking channels. Missing-path query refinements retain path IDs and requirements. Review candidates carry explicit global indices in array records and OR alternatives are checked independently. Verified case/path pairs persist across rounds with evidence identity checks; later work on another path cannot erase them. Review and output reserve representatives for covered paths; at most twelve independent reviews per round keep model work bounded. Candidate audits record stage selection and per-path scores. Complete JSON root responses survive duplicated trailing text; truncated roots are not repaired. The shared case_hybrid terms tokenizer remains compatible with knowledge_search; this change adds no local-knowledge indexing behavior.

The BGE cross-encoder (`backend/knowledge_reranker.py`) reviews at most 48 fused
candidates using the supplied excerpt plus only in-scope title/summary or rule
fields. In article searches, rejected or unreviewed candidates require a passage
containing all input words to survive as text hits. An unavailable reviewer
uses the same literal evidence and reports the fallback. This filter leaves
knowledge-center search and case recommendations unchanged.
The 279MB quantized model and 17MB tokenizer are pinned by revision and SHA256
and installed by `scripts/install_knowledge_reranker.py`, which checks inference
before reporting success. On macOS the default installation directory is
`~/Library/Application Support/Stella/models/bge-reranker-base`. Existing cache
installations remain readable. A separate native tokenizer wheel can be isolated
in the model folder. No model download runs in a query.
Two CPU threads, 256 cached pair scores, a .5-second admission wait and a one-shot
five-minute idle-unload timer bound runtime resources. Relevance review does not
prove legal entailment or resolve every negation/subject/time mismatch.

## Statistics coverage and delivery (2026-11-05)

Source runtimes now expose a same-origin opt-in statistics route and reuse the
Windows sender with explicit source channel. Successful samples retain six-hour
persistence; failures use bounded backoff on source, Windows and future Mac builds.
Timestamped samples provide Shanghai daily counts without reinterpreting legacy
UTC history. Website UV/session/recent counts include interaction-only visitors;
copy attempts and clipboard-confirmed successes remain distinct. Website delivery
retries reuse UUIDs; tab changes come from the actual selection controller.
GitHub source traffic remains a dated, authenticated snapshot separate from usage.

## Default-on usage metrics (2026-11-05)

Source and future Windows/Mac senders default to reporting without a first-launch
consent prompt. The existing API/storage flags become on/off settings; explicit
opt-out survives upgrades and restarts. Python missing-state initialization uses
the existing profile lock; corrupt state fails closed. Source/Windows toolbar and
Mac menu open the settings only on demand. Six-hour success sampling, bounded
backoff and the payload remain unchanged; public binaries require a separate
release to receive these client changes. Website opt-out and DNT/GPC still apply.

## Series table editing foundation (2026-11-05)

Additive cells/batch validates series ownership and writes values/formats in one
transaction. table/insert-copy creates fresh child IDs/codes or independent custom
column keys, copying displayed editable fields without cloning folder/ledger bindings.
No schema migration or automatic historical rewrite. Row cut/paste reorders existing
IDs. Header selection supports Shift and Command/Ctrl; navigation skips editable
text and IME composition. Advanced formula/view/printing work remains separate.

### Series table scoped transactions and optional views (2026-11-05)

- `backend/series_table_editing.py` maps UTF-16 formatting spans and validates optional column/view metadata without converting historical cell strings.
- `table/paste`, `table/delete`, and optional history on `table/insert-copy` use existing SQLite business adapters and scoped before/after journals. Journals are bounded to 16 entries / 12 MB / 30 minutes and reject replay after intervening related edits. They do not include case files or ledger replacement.
- `frontend/series-table-advanced.js` extends the existing table through an optional namespace: multi-sort, precise decimal/date conditions, validation, row heights, conditional highlighting, saved views, candidate buttons and selected-area printing. Existing `table_settings_json` stores bounded optional metadata; freeze-only clients retain it.
- Rich clipboard snapshots, literal replacement and sequence fills share batch persistence. Pending editor saves drain before navigation and table tools; unrelated case data is never used in browser fixtures.

## Series case workbench (2026-12-11)

The existing case workspace has three views. An implicit open uses a preference
stored for that series ID in the local browser or Stella profile. The default is
the overview. Explicit links and restored tabs take precedence over the preference.
The legacy bare series fragment still opens the child table.

The overview and public views have bounded read projections. Overview attention
items keep the original record and case IDs and exclude deleted children. Opening
the workbench reads SQLite without starting case tools or file scans. The full
series response remains available for the main table. Public fields use scoped
writes with expected values, and common claims keep stable IDs across edits.
The overview shows actionable records first. Historical records open in the
existing paged drawer. Visible reminder rows share one bounded case-identity lookup
from stored numbers, parties and explicit party-labeled table fields.
Bulk preview binds the exact selection and proposed changes with an expiring token.
Confirmation rechecks the scope in the write transaction and uses the existing
batch record to replay the receipt. Existing callers without a preview still work.
Large desktop browse grids keep frozen rows and mount a scroll window. The full
table remains available, and editing continues to render the full grid.
The page title and view selector occupy the same space in all three views.
Spreadsheet commands belong to the main table, outside the shared header.
The paginated child endpoint loads relationships in batches limited to the
current page and reuses the same projection as the full table.

Material intake starts from pasted text, a document or a recognized folder.
It resolves normalized case numbers before creating or filling a child record.
Confirmation checks the match again under the write transaction. Existing
nonempty fields and ambiguous matches remain available for manual review.
Cross-case AI review is opt-in. It bounds the record scope and excerpts,
reuses the existing provider in a single attempt, and checks quoted text
against the selected sources. It does not change case records. A selected
child can still open the ordinary case tools for deeper work.
Shell 490 refreshes the assets and retains existing offline data and tab storage.


## Public statistics integrity and calendar-day activity (2026-11-30)

The public admin adds `today_active`, a distinct six-hour sampled-installation
count from Shanghai midnight. A configurable clean cutoff excludes pre-cutoff
samples on its activation day; older potentially contaminated records remain.
Legacy summary fields and receipt rows remain compatible. Successful throttled
reports no longer write per-request receipt or health counters. CI and disposable
source checks explicitly disable production telemetry. Website landings use the
first in-range pageview per session; embedded guides do not generate another PV,
while genuine interactions and legacy chapter categories remain available.
