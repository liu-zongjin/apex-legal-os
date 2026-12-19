# APEX System Map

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
invocation time. The empty tab strip opens case home. An open drawer or
dialog prevents reuse. Activating a tab group opens the existing overview
scoped to its pages, including the case group. A notes-only group retains
direct navigation. Hover, chevron and ArrowDown retain the page list.
The global shortcut still shows all categories.
The host uses the existing `data-tab-type="case_manager"`
attribute for navigation styles shared across views. `case-home-page` still identifies home for reminders.
Before restoration the host reads the optional IndexedDB overrides in
`stella-local-workspace/workspace`. Launch target, delay, ready switch, keyboard shortcuts and
the tab snapshot normally use localStorage. Once a key overflows, its
IndexedDB copy takes priority on subsequent launches. The current window
still checks sessionStorage first for its own tab snapshot.

The case home projects the existing offline snapshot and calendar events.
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
`apex:app-ready` follows the initial article load and workspace setup, while sidebar
counts finish independently. Reminder clients can request NDJSON on the existing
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

The extension settings menu is a responsive two-column grid. WorkBuddy opens in
its own settings tab while retaining the existing localhost-only authorization
flow and linked-article entry. Each extension page supplies the shared return
control; the host accepts its message only from the active, same-origin settings
iframe, closes that tab and reopens the extension settings menu. Standalone page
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
Windows validates the source root and unchanged commit before installing or
switching shortcuts. Both updaters can skip releases after checking ancestry.
On macOS the updater passes the existing virtual environment's base Python to
the candidate, even when Finder supplies a minimal PATH; initial source checks
also validate Python 3.12 in common user and system installation locations.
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

## Case folder rename recovery (2026-11-29)

The shared case-folder binding checks a missing directory against bounded direct
siblings in its original parent. A complete scan with one matching device and
directory identifier repairs the binding and its owned archive paths atomically;
on macOS a creation time later than the original binding blocks inode reuse.
Name similarity is only a suggestion, with explicit confirmation and fresh
identity/binding checks. Replaced paths, unavailable parents, symlinks and
truncated scans do not auto-bind. A persistent single-use notice survives
background verification until the case panel displays it. Ordinary and series
child panels share the behavior, and relative file indexes remain intact.
The case hub also uses the same binding and verified recovery endpoints when
its current folder is unavailable, including a local picker and path fallback.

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
Both writers preserve supplied and existing portal representative contacts.
For an empty legal-entity representative phone, the current matter's first
named lawyer supplies a filing-only mobile. The form labels this default
separately and keeps it out of client and opponent archives. Existing phone
presets remain available when the lawyer's number is unavailable.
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
selected pages (64), visual or OCR pages (5), copied bytes and context. These
are per-question budgets, independent of directory size. The computational
tools in `case_local_compute.py` interpret a restricted arithmetic expression
and support read-only table queries. No system command runner is available.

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


## WorkBuddy local connector (2026-11-24)

The Settings entry explicitly registers a local stdio MCP tool with WorkBuddy.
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
Shell 410 caches the guide to finding, pinning and using the separately installed
Skill, and the custom MCP setup guide. The 11 opt-in scopes govern the custom
MCP; new scopes default to off for existing profiles. Expanded resources use
fixed read-only queries and paginated results, with index-only file text and
saved local invoice export metadata. Personal Center remains independently
locked. Schedule aggregation groups complete results by type or month.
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
Model setup precedes AI intake. Manual entry remains independent. Each task
loads one local MP4 from `welcome-videos/` using a revocable blob URL for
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

## Settings storage and backups (2026-11-22)

Expanded accordion headers pin inside the settings scroll container. Reload
restores the storage scroll position after its asynchronous inventory loads.
The storage report counts logical bytes once per canonical regular-file path
across the runtime and configured roots, including active SQLite sidecars and
recognized scheduled/rollback backups. Independent source checkouts and links
are skipped. Browser offline article bytes are estimated separately but appear
in the filter counts. The server category controls which actions are shown.
Legacy databases and Feishu task queues are protected from bulk cleanup.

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
tooltip viewport for all trigger labels. The mobile drawer and tab restoration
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
starts and roles. The browser assembles those groups from the original HTML and
checks text order and existing note locations. The existing content save route
accepts an optional `base_content` for an atomic version check. Committed layout
blocks bypass automatic reclassification. Inline formatting stays in the body,
and note records are not rewritten. No database migration is required.
After model planning, the reader enforces a consistent level for consecutive
provisions, starts numbered subitems separately, and retains in-paragraph
semicolon continuations. Multiple footer cues identify web boilerplate, which
stays in its original text order with separate visual labels and no model reflow.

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

`case_contacts.py` owns the case contact parser and source-validated row
splitting and registers the contact split endpoint at its original position.
`case_manager.py` keeps its existing contact parsing exports;
saved records and the contact response shapes are unchanged.
`case_notice_recognition.py` owns text and upload recognition for hearing and
preservation notices and opposing-party documents. `case_manager.py` still
registers the endpoints and matches recognized fields with existing cases.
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
Feishu delivery. `main.py` keeps the scheduler lifecycle and route registration.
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

Windows development uses the same FastAPI/frontend implementation with a Tauri/NSIS
bootstrap under `windows-installer/`. A small frozen worker validates signed,
content-indexed components before activation; runtime data remains in a separate
LocalAppData profile. Platform-only capabilities are explicit and leave Mac
behavior intact. Manual SMS preview/confirmation reuses existing analysis without
automatic case writes. The shared public message feed is unchanged. Development
CI is not a public release or a completed Windows acceptance test; see
`docs/WINDOWS_BOOTSTRAP.md` for trust boundaries and remaining release gates.
The separate production candidate workflow uses a stable public trust root, builds
all four clean components and verifies NSIS paths, native dependencies and an
actual component upgrade. Local signing and explicit public publication remain
separate from CI; private release signing material never enters the runner.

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

## iPhone offline shell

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
safe area outside the home page and embedded tab viewports. Embedded pages
use the available viewport for lists, drawers and dialogs. The article reader
and AI panel manage their own bottom controls.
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
that retain their state across folder navigation and search. Host opening uses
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

### Case fact timeline

`backend/case_timeline.py` provides literal-citation validation, date precision, review normalization and deterministic chronological exports. `timeline` jobs reuse workflow material snapshots and parsed-source hashes, process every chunk in checkpointed batches, and optionally compare a reference legal document using the existing fact-check engine. Sorting bounds for month/year/ranges are internal only; unknown and relative dates are not inferred. Date differences and duplicate candidates require human review.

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

The cleanup endpoint in `main.py` authorizes the request and delegates to
`storage_cleanup.py`. Each existing cleanup type has its own operation, using
the same paths and classifications as the storage inventory.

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
literal source case-number matcher. Only extraction runs: existing form Save owns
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
Parser v4 retains Wingdings 2 checked boxes and refreshes DOCX indexes and
upload sessions on demand. Other formats keep their v3 caches. Word previews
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
