# Contributing to Stella / APEX

Stella / APEX is maintained by LIU Zongjin. Contributions should improve reusable
legal workflow tools while protecting private user data.

Before opening an issue, remove client names, case records, court account details,
tokens, private paths and identifying screenshots. Prefer a minimal reproduction
with fictional data. Report security concerns privately as described in SECURITY.

For a proposed change, explain the problem and expected behavior, search existing
issues and read AGENTS.md and the relevant architecture documents. Keep the change
focused and consider consumers of behavior that actually changes. Use temporary
databases and synthetic fixtures when needed. Never test against a real user's
database or browser session.

## Where to start

Use the [README repository map](README.md#开发) to find the relevant area and
the [system map](docs/architecture/SYSTEM_MAP.md) to trace a workflow before
editing. Common starting points:

- **UI or shared controls:** work in [`frontend/`](frontend/) and check the
  [design system](docs/design/DESIGN_SYSTEM.md) and the
  [shared-capability registry](docs/architecture/shared-capabilities.json)
  for existing components and their consumers.
- **Business behavior or APIs:** start in [`backend/`](backend/). For example,
  the Word tools wire their pages and endpoints in
  [`document_generators.py`](backend/document_generators.py) and render Word
  documents in [`document_rendering.py`](backend/document_rendering.py).
  Consult the [API compatibility guide](docs/architecture/API_COMPATIBILITY.md)
  before changing an existing interface.
- **Installation or updates:** start with the
  [macOS](docs/MACOS_SOURCE_DEPLOYMENT.md) or
  [Windows](docs/WINDOWS_SOURCE_DEPLOYMENT.md) source deployment guide.
  Check the [stable source update policy](docs/SOURCE_UPDATE_CHANNEL.md) for
  changes that affect updates.

## Verification and review

Follow [AGENTS.md](AGENTS.md) to choose checks for the actual change and its risk.
Prefer an existing behavior test or direct interaction to a new test file. A registry
match is a lead to inspect, not a requirement to run every related test. Use
`python3 scripts/apex_guard.py impact --details <paths>` for the full candidate
list; run `preflight` before synchronizing public source. CI runs `fast` on pushes
and pull requests. For documentation-only changes, verify relevant links, commands
and referenced paths, and confirm the diff does not include runtime files.

Pull requests should include the reason for the change, relevant validation and
any workflows that were not exercised. Changes remain subject to maintainer
review. Source contributions do not authorize publishing installers or updates.

Original project code is licensed under AGPL-3.0-only, with third-party rights retained as described in NOTICE.md and THIRD_PARTY_NOTICES.md.
By submitting a contribution, you must have the right to contribute it under the
license applicable to the affected files. Preserve all third-party notices.
