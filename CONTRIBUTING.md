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

## Python environment

Use Python 3.12 for local development and CI. On macOS, run `python3.12 -m
venv .venv`, then use `.venv/bin/python` for dependency installation, tests and
the guard. On Windows, use `py -3.12 -m venv .venv` and
`.venv\Scripts\python.exe`. Check the selected interpreter with `-V` before
running tests. The platform source installers and Linux CI select the Python
3.12 lock for their platform from [`requirements/locks/`](requirements/locks/).
The locks record exact direct and transitive versions and check distribution
hashes. All packages use wheels except Jieba, which is built from its verified
source archive.

When changing a Python requirement or compatibility constraint, install
`uv` and run `python3.12 scripts/python_dependency_locks.py --compile` to
regenerate the four locks, then run the script with `--check` to verify that
each lock matches its input manifests. To reevaluate compatible versions,
add `--upgrade` to the compile command. Keep the source install checks for
Windows and both Mac architectures in the review.

Managed source updates preserve the currently installed versions through
[`scripts/source_constraints.py`](scripts/source_constraints.py).

Install `pytest` in the development environment before running the extended
guard. The guard rejects Python versions below 3.12 before running a check or
updating the API snapshot. Its extended suite runs unittest discovery. Run
`python -m pytest -q` to include standalone functions and parameterized cases.
Default pytest discovery stays in `tests/` so platform checks under `scripts/`
only run with their dedicated setup.

For optional static checks, run `uvx --python 3.12 ruff check` and
`uvx --python 3.12 mypy` at the repository root. Ruff checks all Python sources
for bare exceptions, undefined names and selected control flow mistakes.
The initial mypy scope covers the guard, database connections, document table
setup and article trash. Pass additional paths to check other modules.

## Editing workspace JavaScript and styles

[`frontend/source-bundles.json`](frontend/source-bundles.json) lists the source
files in execution and cascade order. Edit those files and run `npm ci` if the
build dependencies are missing, then run `npm run build:frontend` and include the
regenerated browser assets with your change. The existing asset URLs and offline
cache continue to serve the assembled files. Keep classic script execution and
CSS cascade order when moving source between files. Run
`npm run build:frontend -- --check` to verify the generated files without
rewriting them. When a versioned browser asset changes behavior, update its
version in the relevant page, loader and offline cache entries.

## Browser tests on macOS

On 2026-12-02, a Codex run of `apex_guard.py extended` triggered repeated macOS
Chrome crash dialogs. Test discovery reached two launch paths. The case-picker
test started the installed Chrome executable directly. The court login feedback
tests passed the application's browser path to Playwright, which also started
the installed Chrome. Both paths used headless mode and still crashed.
[Case-picker tests](tests/test_case_picker.py) · [Court login feedback tests](tests/test_court_login_feedback.py)

Before running a broad suite, inspect its discovered tests and any scripts they
invoke for browser launches. Do the same for standalone browser scripts. Watch for
`channel="chrome"`, direct paths to `Google Chrome.app`, and shared browser
resolvers or fallback branches that can select the installed browser. Keep
`STELLA_RUN_BROWSER_TESTS` unset for macOS suite discovery. That skips the seven
browser cases in the two modules above while still running their non-browser checks.

Run those browser cases separately from the repository root using a permitted
execution path. If bundled Chromium is missing, run `python3 -m playwright install chromium`
with the same interpreter used for the test command. Playwright gives these tests
disposable browser sessions.

```bash
STELLA_RUN_BROWSER_TESTS=1 python3 -m unittest \
  tests.test_case_picker.CasePickerBrowserTests.test_real_browser_interactions \
  tests.test_court_login_feedback.CourtLoginFeedbackTests
```

If Chromium cannot start, report the browser check as blocked. If a crash dialog
appears, stop the triggering command and inspect its launch path before retrying.
[Repository browser launch rules](AGENTS.md#browser-test-launches-on-macos)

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
