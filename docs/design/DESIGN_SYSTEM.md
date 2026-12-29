# APEX Design System

## Direction

APEX uses an Apple-inspired, quiet, premium interface with restrained translucent
materials. Clarity and information hierarchy take priority over decoration.

## Visual rules

- Use the system font stack and the shared type scale. Body copy remains readable
  at 13–15 px; secondary text never relies on extreme low contrast.
- Use shared spacing, radius, border, shadow, material, color, duration, and easing
  tokens from `frontend/apex-design-tokens.css`.
- Load `color-theme.js` on each application page. Use `--kb-theme-primary` for
  solid actions with white text, `--kb-theme-ink` for links and icons, and
  `--kb-theme-soft` or `--kb-theme-surface` for selected controls. Keep page
  and sidebar surfaces neutral. Preserve status, chart and document colors.
- Use glass materials for navigation, floating controls, drawers, modal chrome,
  and toolbars. Use solid or lightly translucent surfaces for dense tables, long
  forms, legal text, and scrolling lists.
- One screen has one primary action. Destructive actions are visually distinct and
  require the existing confirmation behavior.
- Motion explains state changes. Keep it brief and disable nonessential motion when
  `prefers-reduced-motion` is active.
- Respect `prefers-reduced-transparency`; glass surfaces must remain legible without
  backdrop blur.

## Component behavior

- For manual ordering, let users drag an item directly to its destination. Show
  a visible grip, move adjacent items aside during the drag, and keep the
  previewed order on drop. Use `apex-reorder` for vertical lists. Support
  Escape to cancel, keyboard movement from the grip and touch scrolling away
  from the grip. Do not use separate up/down buttons for manual ordering.
  Ascending and descending controls still apply to sorting by a field.
- Inputs, buttons, selectors, drawers, dialogs, toasts, loading states, and empty
  states use shared primitives before feature-specific CSS is added.
- Focus rings are always visible for keyboard use. Restoring a page or a task
  should preserve the current input and avoid outlining an entire reading pane.
  Keep control focus and validation feedback visible. Hover alone must not expose
  a required action.
- Shared controls keep identical label placement, hit targets, disabled treatment,
  loading treatment, error language, and keyboard semantics across pages.
- For an icon-only close button, give the button an accessible name and use
  `<i class="apex-close-icon" aria-hidden="true"></i>` as its only child.
  The shared mask draws a centered 14 px cross in a 16 px box with a minimum
  32 px target. Use `apex-close-icon-sm` for compact tab, chip and clear actions.
  Keep display and responsive visibility on the host. Check the painted cross
  in both appearances, since font size alone cannot verify optical alignment.
- New colors, radii, shadows, or spacing values require a token or an explicit
  feature-specific reason in the change description.
- Never use a parenthesis-shaped decorative edge with curved ends. A colored
  or thickened side border must not follow a card's rounded corners. Use status
  text, an icon, or a subtle background color to distinguish callouts and alerts.

## Review views

Long case names, filenames, paths and status messages must be included in layout
checks. Flex/grid content may shrink and wrap while action controls keep readable
labels. An intentional table/toolbar scroller owns its overflow; it must not widen
the surrounding page or shrink buttons into clipped text. Selected attachments
and composer controls need distinct space in narrow layouts. A clamped title
retains its complete accessible text and a full-name tooltip.

Desktop layout takes priority. Mobile layout changes must also pass desktop
window, fullscreen, drawer and history-column checks before acceptance. The AI
composer keeps its integrated desktop card above 760 px, including 960 px Mac
windows. History owns a separate column; a narrow remaining pane uses two control
rows regardless of monitor width. Text, attachments and controls reserve separate
space, and hint actions wrap as whole buttons. Test both sides of responsive
boundaries, attached files, multiline input, light/dark and Chromium/WebKit.

For changes to shared visual tokens or controls, visual regression uses 1440×900
and 1024×768 in light and dark appearance. Review the relevant consumers among the
home page, case manager, client picker, a document generator, AI workspace, and
personal center. For a feature-only visual change, check the affected screen and
the viewports or appearance modes relevant to that change; do not create a new
project-wide screenshot baseline by default. Replace real client and case data
with anonymous fixtures whenever screenshots or visual tests require test data.

