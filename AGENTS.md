# APEX Engineering Rules

These rules apply to every coding assistant and developer changing this repository.

## Browser test launches on macOS

- Never launch the installed Google Chrome from the Codex command sandbox.
  Before running a broad suite or standalone browser script, inspect the browser
  launch paths it can reach, including subprocesses and fallback branches.
- Use Playwright's bundled Chromium with an isolated profile for browser tests.
  Keep `STELLA_RUN_BROWSER_TESTS` unset during macOS suite discovery. For a scoped
  browser check, set `STELLA_RUN_BROWSER_TESTS=1` on that command only and use a
  permitted execution path that can launch the bundled browser.
- If bundled Chromium fails to launch, report the blocked check. A test that
  specifically requires installed Chrome can run only through a permitted
  unsandboxed execution path and with an isolated profile.
- If a Chrome crash dialog appears, stop the triggering test command and inspect
  its launch path before retrying. See [the macOS browser test workflow](CONTRIBUTING.md#browser-tests-on-macos).

## Source-only distribution

User-confirmed policy (2026-11-21; source-update workflow updated 2026-11-29):
initial installation on Windows and macOS remains AI-assisted from the public
GitHub source repository. Managed source clients may offer user-confirmed in-app
source updates; exceptional or older installations can still use AI assistance.
Only an explicitly promoted, tested `stella-stable` source ref is offered for
automatic updates. User-confirmed Windows distribution policy (2026-11-29): the
official Windows offering is the browser-based source installation. The retired
Windows native client is not routinely compiled, tested, or offered; retain its
historical source and existing user data unless explicitly instructed otherwise.
Users may independently choose their browser's install-as-app option. Validate
Windows source changes through browser-mode CI and macOS changes through source
desktop CI. Historical binary release procedures below describe legacy artifacts
and do not authorize new installers, binary updates, or update feeds.

After each successful promotion of the public `stella-stable` branch, verify
its full commit SHA on GitHub. In `liu-zongjin/stella-downloads` at
`docs/download.html`, refresh the fallback SHA and verification date in both
the Mac and Windows AI installation prompts, then verify the published page.
This keeps the verified fallback current for users in mainland China whose
networks cannot reach GitHub directly. Revise the installation steps only when
the deployment procedure changes.

## Fixed local development and historical public release policy

User-confirmed policy (2026-10-20); applies to every future Stella iteration.

- All feature iteration, optimization, debugging and testing default to the canonical
  local Stella project and take effect locally for the user to test. Maintain one
  source implementation; do not maintain a separate evolving public edition.
- Local and public Mac builds share feature implementations and entry points,
  including the native update menu. The user-confirmed exception (2026-10-22) is
  that public builds may omit Personal Center and its family-finance sync.
  Otherwise privacy sanitization removes user data/defaults, not features.
  Source-connected update checks must preserve the canonical source connection,
  identity and runtime: never install a public binary over that shell if doing
  so would switch its data directory or disconnect local iteration.
- Committing/merging source or updating website feature notes does not authorize
  building or publishing a public installer, update archive, delta or appcast.
  Only do those release actions when the user explicitly instructs packaging and
  publication after local testing. This policy update itself authorizes no release.
- At an authorized release, use the latest locally tested version, including all
  intended completed changes. Review and commit that exact source before freezing
  Git HEAD; do not accidentally build an older branch or omit tested local edits.
  Record the source revision and release version/build.
- Public full installers and incremental updates must contain no developer/local
  user data: prefilled court-network phone numbers/accounts, team lawyer identities,
  clients, opposing parties, cases, contacts, attachments, generated documents,
  databases, runtime directories, browser sessions/storage, credentials, tokens,
  personal settings, or identifying fixtures/defaults embedded in source/assets.
  An allowlist of source files alone is insufficient: also audit embedded defaults
  and the final artifact. Use empty initialization or demonstrably fictional data.
- Build in an isolated staging directory. Never clear or modify the developer's
  live data to obtain a clean package. Preserve shared functionality and layout;
  initialization and removal of private defaults must not become a second product.
- Deltas are generated only between exact previously published sanitized archives
  and the new sanitized archive, never from the developer's runtime/data directory.
  Preserve recipients' existing local data and settings during updates. Keep the
  full archive fallback when an eligible delta cannot be generated.
- Local installer retention (user policy 2026-10-29): retain installers only for
  the latest version, including the applicable platforms and architectures. This
  also retain only the latest officially published update ZIP for each Mac
  architecture. Preserve its exact bytes for the next eligible delta. See
  `docs/PUBLIC_UPDATES_AND_ADMIN.md`. This rule does not authorize a release.
- Before publication verify the final artifact is free of local user data and
  verify clean first launch plus update/data preservation using temporary anonymous
  profiles. If privacy checks fail, fix them before publishing.

## Pending next public release reminder (2026-10-21)

Before the next explicitly authorized installer release, remind the user to change
all shipping client telemetry reporting intervals from 60 seconds to six hours
(21,600 seconds), retaining an immediate first consented report. The cloud backend
already limits persistence to one save per installation per rolling six hours;
existing installers still send every minute. Track completion in
`docs/PUBLIC_UPDATES_AND_ADMIN.md`. This reminder authorizes no installer release.

## Public source documentation

- Raw product comparisons and generated answers stay local and must not be
  force-added. Existing public technical notes are explicitly allowlisted and
  anonymized; new research/review files default to local-only. Public change notes describe product behavior and
  relevant automated checks without identifying external comparison products.
- Retain provider names and protocol/model identifiers required by actual API
  integrations; these are functional configuration, not comparison disclosures.
- Before synchronization, inspect the latest remote main and the complete staged
  file list. Do not merge an old local branch into cleaned public history. Preserve
  divergent local refs privately, then synchronize the canonical local main to the
  exact verified remote revision and check both commit IDs and working-tree status.

## Proportionate development

- Start with the requested behavior and the simplest implementation that fits
  existing code. Reuse an existing helper when useful; do not add layers, generic
  frameworks, speculative fallback chains, or checks for impossible internal
  states solely for hypothetical future uses.
- Handle failures at the boundary where they can occur. Catch expected exceptions
  only when there is a useful recovery or error message; let unexpected failures
  surface. A broad catch needs a concrete purpose, such as isolating an external
  integration or task, and must not silently hide failures that affect important
  data, output, or safety. Report or record those failures as appropriate. A
  fallback that changes the meaning or source of a result must be disclosed,
  especially for legal research and source material.
- Start with an existing behavior test or a direct manual check. Add coverage for
  a specific failure or important new behavior those checks miss. When possible,
  extend an existing suite. Test observed behavior. Check exact source spelling
  or CSS formatting only when it is part of a public contract.
- Do not create extra baselines, backups, snapshots, hashes, probes, evidence
  bundles, or checkpoint commits for ordinary reversible edits. Use the existing
  Git history for source recovery. Make a checkpoint only when it addresses a
  concrete recovery risk, and never include unrelated work. The data, migration,
  privacy, source-update and release safeguards below remain mandatory.

## Before changing code

1. Check `git status` and preserve unrelated work. Read the relevant portions of
   `docs/architecture/SYSTEM_MAP.md`, `docs/design/DESIGN_SYSTEM.md`, and the
   shared-capability registry when the change involves those areas; there is no
   need to reread every document for a small independent change.
2. Search consumers of the behavior, component, field, route, or event actually
   changed. A file-level match in `apex_guard.py impact` is a candidate, not proof
   that every capability in that file is affected or requires its entire suite.
   For a registered rule, run `python3 scripts/apex_guard.py rules <term>`
   with a field, business term, file path or rule ID. For example,
   `rules stage_selection_explicit` shows the scope, prior mistake, source and
   focused test. Check the current contract before reusing a past fix.
   To narrow a shared file to a registered symbol or pytest node, use
   `python3 scripts/apex_guard.py impact 'backend/case_workflows.py#save_plan'`
   or pass a full `tests/file.py::Class::test_name`. Add `--tests-only` to
   `rules` or `impact` for one deduplicated pytest command. Inspect the
   selection and run it in the project virtual environment. An empty selection
   returns a failure and prints no command.
3. Use `python3 scripts/apex_guard.py preflight` when its impact or privacy checks
   are relevant, and before synchronizing public source. It is not mandatory for
   every local documentation or small feature edit.

## Change classification

- A focused change affects one feature without changing shared behavior, an API
  contract, database schema, native shell behavior, or a global visual token.
  Verify the feature, then use one clear commit and push to `origin/main` when
  synchronizing. An edit in a large shared file is not automatically cross-module.
- A cross-module change actually changes a shared behavior or contract, a migration,
  native shell behavior, a global visual token, or multiple features. Use a separate
  branch, review affected screens and behavior, and push the branch to GitHub. Do
  not merge it into `main` until the user has confirmed the relevant pages or
  behavior. Select extended verification according to the risk described below;
  a file-level registry match alone does not require the entire extended suite.
- Do not mix unrelated cleanup or refactoring into a requested change.

## Compatibility and data safety

- The privacy-cleaned GitHub history dated 2026-10-23 is the source baseline.
  Never merge or push pre-cleanup private history back into it.
- Real team identities, firm details, bank accounts, clients and case records
  belong in the installation local SQLite database, independent of source.
  Source defaults and frontend fallback maps must not carry private values.
  Preserve existing runtime records across source updates; never seed real or
  fictional people/clients into a normal installation from source.

- `legal_kb.db`, `uploads/`, `article_images/`, `data/`, browser profiles,
  generated previews, logs, and local secrets are runtime data, never source.
- Tests must use temporary databases and anonymous fixtures. Never point tests or
  migrations at the live database.
- Back up the live database before applying a new numbered migration.
- Additive API changes are preferred. Before removing or renaming a route, field,
  table, CSS variable, DOM event, or page entry, migrate every consumer or keep a
  documented compatibility adapter.
- Do not hard-code credentials. Keep real credentials in ignored local config or
  the macOS Keychain.

## Shared capabilities

- Reuse registered shared components and data adapters. Do not create a second
  implementation that is merely similar.
- When shared behavior changes, consider its actual consumers and run the relevant
  registered tests. Update the registry only if its recorded sources, consumers,
  tests, or compatibility contract need to change.
- For a recurring mistake with a verified regression test, keep the applicable
  condition, expected behavior and counterexample in the capability's optional
  `rules` list. Reference registered `path#symbol` and Python test node IDs.
  `python3 scripts/apex_guard.py registry` checks these links without running tests.
  Prefer Python definitions or mapping keys and JavaScript identifiers or
  property keys. The JavaScript check is lexical and does not verify execution.
- Cross-frame messages use namespaced `apex:*` event names and documented payloads.
- The case-management client archive is the single source of truth for client
  choices. Document generators may adapt its records but must not maintain a
  separate client archive.
- For image and scanned-document workflows, prefer usable native text. When
  the effective configured model supports images, send the required pages
  directly to that model. A vision error must not trigger cloud OCR. A
  text-only model may use cloud OCR through the feature's existing authorization.

## Design and performance

- Preserve APEX's restrained Apple-inspired visual language. Use design tokens;
  do not introduce near-duplicate colors, spacing, radii, shadows, or controls.
- Never use a decorative side stripe with inward-curving ends that resembles a
  parenthesis. This includes using a thicker or differently colored side border
  on a rounded container, and equivalent SVG or pseudo-element treatments.
  Distinguish alerts with text, icons, or a subtle background color.
- Do not use system- or browser-native dropdowns, dialogs, alerts, or similar
  controls inside an APEX page, including unstyled native HTML controls. Build
  or reuse APEX-styled menus, modals, drawers, and feedback components so their
  material, motion, typography, and interaction match the rest of the product.
- Reserve glass/blur for navigation, overlays, toolbars, and key containers.
  Dense content uses clear translucent or solid surfaces.
- Keep keyboard access, focus states, reduced motion, reduced transparency,
  light mode, and dark mode working.
- Inactive pages must pause nonessential polling and animation. Avoid unbounded
  DOM lists, concurrent jobs, timers, and in-memory caches.

## Verification and handoff

1. Verify the actual change with the smallest useful existing test or direct
   interaction. For documentation-only edits, check the diff and relevant links
   or commands. For UI changes, review the affected interaction and layout; expand
   coverage when shared behavior, responsiveness, or accessibility actually changes.
   Stop once the scoped check passes and any required checks below are complete.
   Repeat or broaden a check only when a later edit can affect its result or a
   specific risk from the current change still needs verification. If unrelated
   work blocks a broad check, report the limitation and finish the scoped checks.
2. Before public source synchronization, run `preflight` and inspect the staged
   files. CI runs `python3 scripts/apex_guard.py fast` on pushes and pull requests;
   run it locally when it adds useful coverage rather than repeating it for every
   small edit. Run `extended` and the relevant integration checks for changes to
   data migration or recovery, writes that could damage case records,
   authentication or privacy boundaries, installers or source updates, or
   comparably consequential shared contracts. Preserve the platform CI and
   authorized-release checks required above.
3. Update `CHANGELOG.md` only for user-visible behavior and architecture records
   only when a contract or decision changed.
4. Report the outcome, meaningful checks and any material unverified behavior
   concisely. Include a recovery point, backup, hash or other detail only when it
   is relevant to the change or requested by the user.
