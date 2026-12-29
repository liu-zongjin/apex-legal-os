import {observeSelectionDrag,selectionLayer} from './word-selection.js';
// Use the same five actions as the article reader. The document owns selection,
// formatting and undo history, including ranges spanning multiple paragraphs.
const tools = [
  ['bold', 'B', '加粗'],
  ['highlight', 'H', '高亮显示'],
  ['red', 'A', '标红'],
  ['underline', 'U', '加下划线'],
  ['italic', 'I', '倾斜']
];

function action(mark, format) {
  if (mark === 'highlight') {
    const active = format?.highlight === 'yellow';
    return [active, {type:'setMarkAttr', mark:'highlight', attr:'val', value:active ? 'none' : 'yellow'}];
  }
  if (mark === 'red') {
    const active = format?.color?.kind === 'hex' && format.color.value.toUpperCase() === 'C62828';
    return [active, {type:'setMarkAttr', mark:'color', attr:'val', value:active ? 'auto' : 'C62828'}];
  }
  return [!!format?.[mark], {type:'toggleMark', mark}];
}

export function attachQuickFormat(editor, rewrite) {
  const mount = document.getElementById('mount');
  const bar = document.createElement('div');
  bar.className = 'doc-quick-format';
  bar.setAttribute('role', 'group');
  bar.setAttribute('aria-label', '选中文字操作');
  bar.hidden = true;
  for (const [mark, glyph, label] of tools) {
    const button = document.createElement('button');
    button.type = 'button';
    button.dataset.quickFormat = mark;
    button.title = label;
    button.setAttribute('aria-label', label);
    const icon = document.createElement('span');
    icon.textContent = glyph;
    button.append(icon);
    bar.append(button);
  }
  mount.after(bar);

  if (rewrite) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'quick-rewrite';
    button.textContent = 'AI 改写';
    bar.append(button);
  }
  const overlay = selectionLayer(mount);
  let dragging = false;
  const stopObservingDrag = observeSelectionDrag(document, active => {
    dragging = active;
    if (active) hide();
    else schedule();
  });
  const buttons = bar.querySelectorAll('[data-quick-format]');
  let frame = 0, displayed = null, dismissed = null, pin = null;
  function hide() {
    if (!bar.hidden) bar.hidden = true;
    displayed = null;
  }
  function refresh() {
    frame = 0;
    // The modal already pins and paints the editor's selection. Don't lay
    // out the underlying page again when focus moves between its fields.
    if (document.getElementById('word-ribbon')?.querySelector('.wr-dialog[open]')) {
      overlay.clear();
      return hide();
    }
    overlay.paint();
    if (dragging) return;
    if (mount.closest('[inert]') || (!mount.contains(document.activeElement) && !bar.contains(document.activeElement))) {
      return hide();
    }
    const state = editor.snapshot();
    if (!state.editable || !state.selectionRange || state.selectionCollapsed || dismissed === state.selectionRange) {
      return hide();
    }
    const rect = editor.getCaretRect();
    const bounds = mount.getBoundingClientRect();
    if (!rect || rect.bottom < bounds.top || rect.top > bounds.bottom ||
        rect.left < bounds.left || rect.right > bounds.right) return hide();
    let enabled = !!rewrite;
    for (const button of buttons) {
      const [active, command] = action(button.dataset.quickFormat, state.formatting);
      if (button.getAttribute('aria-pressed') !== String(active)) button.setAttribute('aria-pressed', String(active));
      const disabled = !editor.can(command).ok;
      if (button.disabled !== disabled) button.disabled = disabled;
      enabled ||= !button.disabled;
    }
    if (!enabled) return hide();
    displayed = state.selectionRange;
    if (bar.hidden) bar.hidden = false;
    const {offsetWidth:width, offsetHeight:height} = bar;
    const left = Math.max(bounds.left + 8, Math.min(rect.left - width / 2, bounds.right - width - 8));
    // Shift+End can put the insertion point on the following line. Anchor
    // outside the visible selection, including multi-line native ranges.
    let first = rect.top, last = rect.bottom;
    const selected = document.getSelection();
    if (selected?.rangeCount && !selected.isCollapsed && mount.contains(selected.anchorNode)) {
      const range = selected.getRangeAt(0).getBoundingClientRect();
      if (range.height) {
        first = Math.min(first, range.top);
        last = Math.max(last, range.bottom);
      }
    }
    const above = first - height - 8, below = last + 8;
    const top = above >= bounds.top + 8 ? above : below + height < bounds.bottom - 8 ? below :
      Math.max(bounds.top + 8, Math.min(rect.bottom + 8, bounds.bottom - height - 8));
    bar.style.left = left + 'px';
    bar.style.top = top + 'px';
  }
  function schedule() {
    if (!frame) frame = requestAnimationFrame(refresh);
  }
  function release() {
    if (pin) editor.releaseSelection(pin);
    pin = null;
  }
  bar.addEventListener('pointerdown', event => event.preventDefault());
  bar.addEventListener('focusin', () => { pin ??= editor.retainSelection(); });
  bar.addEventListener('focusout', event => {
    if (!bar.contains(event.relatedTarget)) release();
  });
  bar.addEventListener('click', event => {
    const button = event.target.closest('button');
    if (!button || button.disabled || !displayed || mount.closest('[inert]')) return;
    const state = editor.snapshot();
    // Never format a new selection while the toolbar is catching up to the caret.
    if (displayed !== state.selectionRange || state.selectionCollapsed) return schedule();
    if (button.classList.contains('quick-rewrite')) {
      dismiss();
      rewrite();
      return;
    }
    const [, command] = action(button.dataset.quickFormat, state.formatting);
    editor.exec(command);
    schedule();
  });
  function dismiss() {
    // On WebKit, clicking a button outside the editor can leave focus on its input.
    dismissed = editor.getSelectionRange();
    hide();
  }
  function onPointer(event) {
    if (bar.contains(event.target) || event.target.closest('.wr-dialog')) return;
    if (mount.contains(event.target) || event.target.closest('#local-fonts')) dismissed = null;
    else dismiss();
  }
  function onKey(event) {
    if (event.key !== 'Escape' || bar.hidden || event.target.closest('#local-fonts')) return;
    if (bar.contains(event.target)) editor.focus();
    dismiss();
  }
  let hasRange = !editor.snapshot().selectionCollapsed;
  const offSelection = editor.on('selectionChange', state => {
    hasRange = !state.selectionCollapsed;
    schedule();
  });
  const offChange = editor.on('change', schedule);
  const events = new AbortController();
  const options = {capture:true, signal:events.signal};
  document.addEventListener('selectionchange', schedule, options);
  document.addEventListener('focusin', schedule, options);
  document.addEventListener('pointerdown', onPointer, options);
  document.addEventListener('keydown', onKey, options);
  mount.addEventListener('scroll', () => {
    // With an ordinary insertion caret there's no floating UI to reposition.
    if (hasRange || displayed || mount.hasAttribute('data-text-selection') || !document.getSelection()?.isCollapsed) schedule();
  }, options);
  window.addEventListener('resize', schedule, options);
  schedule();
  return () => {
    events.abort();
    stopObservingDrag();
    offSelection();
    offChange();
    release();
    cancelAnimationFrame(frame);
    bar.remove();
    overlay.remove();
  };
}
