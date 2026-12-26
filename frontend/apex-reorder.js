// Vertical lists preview the move without mutating form fields, indices or saved data.
// The list owner applies one apex:reorder event on drop or a keyboard move.
(() => {
  const listSelector = '[data-reorder-list]';
  const gripSelector = '.apex-reorder-grip';
  let drag;

  function send(list, row, from, to) {
    if (from === to || to < 0 || to >= list.children.length) return;
    list.dispatchEvent(new CustomEvent('apex:reorder', {bubbles:true, detail:{from, to, row}}));
  }

  function scrollParents(list) {
    const parents = [];
    for (let el = list; el && el !== document.documentElement; el = el.parentElement) {
      if (el.scrollHeight > el.clientHeight && /auto|scroll/.test(getComputedStyle(el).overflowY)) parents.push(el);
    }
    parents.push(document.scrollingElement);
    return parents;
  }

  function scrollEdge(g, box) {
    let top = 0, bottom = innerHeight;
    for (const el of g.parents) {
      if (el !== document.scrollingElement) {
        const rect = el.getBoundingClientRect();
        top = Math.max(top, rect.top);
        bottom = Math.min(bottom, rect.bottom);
      }
      const edge = Math.min(36, (bottom - top) / 4);
      const delta = Math.max(0, g.y - bottom + edge) - Math.max(0, top + edge - g.y);
      if (!delta) continue;
      // A visible first/last row is a drop target, not a request to scroll the page.
      if (el !== g.list && (delta < 0 ? box.top >= top : box.bottom <= bottom)) continue;
      const before = el.scrollTop;
      el.scrollTop += Math.max(-12, Math.min(12, delta / 2));
      if (before !== el.scrollTop) return true;
    }
    return false;
  }

  function preview(allowScroll = true) {
    const g = drag;
    g.frame = 0;
    const {list, row, from, slots} = g;
    if (!row.getClientRects().length || list.children[from] !== row) return finish();
    const box = list.getBoundingClientRect();
    const top = Math.max(0, box.top), bottom = Math.min(innerHeight, box.bottom);
    const outside = g.x < box.left - 20 || g.x > box.right + 20 || g.y < top - 28 || g.y > bottom + 28;
    if (!outside && allowScroll && scrollEdge(g, box)) schedule();

    // Compare against the original positions, never against a row still moving out of the way.
    const start = slots[from];
    const dy = outside ? 0 : g.y - g.startY + g.origin - box.top + list.scrollTop;
    const shift = Math.max(slots[0].top - start.top, Math.min(slots.at(-1).bottom - start.bottom, dy));
    let to = from;
    if (shift < 0) {
      while (to > 0 && start.top + shift < slots[to - 1].mid) to--;
    } else {
      while (to + 1 < slots.length && start.bottom + shift > slots[to + 1].mid) to++;
    }
    row.style.setProperty('--apex-row-y', shift + 'px');
    if (to === g.to) return;
    g.to = to;
    const target = slots[to];
    const y = to > from ? target.bottom - start.height : target.top;
    list.style.setProperty('--apex-slot-y', y - list.clientTop + 'px');
    const offset = to > from ? start.top - slots[from + 1].top :
      to < from ? start.bottom - slots[from - 1].bottom : 0;
    slots.forEach(({element}, i) => {
      if (i === from) return;
      const moved = i > from && i <= to || i < from && i >= to;
      element.style.setProperty('--apex-row-y', (moved ? offset : 0) + 'px');
    });
  }

  function schedule() {
    if (drag?.slots && !drag.frame) drag.frame = requestAnimationFrame(() => preview());
  }

  function finish(commit = false) {
    const g = drag;
    if (!g) return;
    drag = null;
    const {list, row, from, to, slots} = g;
    if (row.hasPointerCapture(g.id)) row.releasePointerCapture(g.id);
    if (!slots) return;
    cancelAnimationFrame(g.frame);
    window.removeEventListener('scroll', schedule, true);
    list.classList.remove('apex-reordering');
    for (const key of ['x','y','width','height']) list.style.removeProperty('--apex-slot-' + key);
    row.classList.remove('apex-reorder-active');
    for (const slot of slots) slot.element.style.removeProperty('--apex-row-y');
    if (commit && slots.length === list.children.length && slots.every((s, i) => list.children[i] === s.element)) {
      send(list, row, from, to);
    }
  }

  document.addEventListener('pointerdown', event => {
    if (drag || !event.isPrimary || event.button !== 0) return;
    const list = event.target.closest(listSelector);
    if (!list || list.childElementCount < 2) return;
    const row = event.target.closest('[data-reorder-list] > *');
    if (!row || row.parentElement !== list || !row.querySelector('.apex-reorder-grip:enabled')) return;
    const grip = event.target.closest(gripSelector);
    if (!grip && (event.pointerType === 'touch' ||
        event.target.closest('input, textarea, select, button, a, summary, label, [contenteditable], [role="button"]'))) return;
    row.setPointerCapture(event.pointerId);
    drag = {list, row, id:event.pointerId, startY:event.clientY, from:Array.from(list.children).indexOf(row)};
  });

  document.addEventListener('pointermove', event => {
    const g = drag;
    if (!g || event.pointerId !== g.id) return;
    if (!g.slots) {
      if (Math.abs(event.clientY - g.startY) < 4) return;
      const {list, row} = g;
      if (list.children[g.from] !== row) return finish();
      const box = list.getBoundingClientRect();
      g.origin = box.top - list.scrollTop;
      g.slots = Array.from(list.children, element => {
        const {top, bottom, height, left, width} = element.getBoundingClientRect();
        return {element, top:top - g.origin, bottom:bottom - g.origin, mid:(top + bottom)/2 - g.origin, height, left, width};
      });
      g.parents = scrollParents(list);
      const start = g.slots[g.from];
      list.style.setProperty('--apex-slot-x', start.left - box.left + list.scrollLeft - list.clientLeft + 'px');
      list.style.setProperty('--apex-slot-width', start.width + 'px');
      list.style.setProperty('--apex-slot-height', start.height + 'px');
      list.classList.add('apex-reordering');
      row.classList.add('apex-reorder-active');
      window.addEventListener('scroll', schedule, true);
    }
    g.x = event.clientX;
    g.y = event.clientY;
    schedule();
  });

  document.addEventListener('pointerup', event => {
    if (!drag || event.pointerId !== drag.id) return;
    if (drag.slots) {
      cancelAnimationFrame(drag.frame);
      drag.x = event.clientX;
      drag.y = event.clientY;
      preview(false);
    }
    finish(true);
  });
  for (const type of ['pointercancel','lostpointercapture']) {
    document.addEventListener(type, event => { if (event.pointerId === drag?.id) finish(); });
  }
  for (const type of ['blur','resize','pagehide']) window.addEventListener(type, () => finish());
  window.addEventListener('keydown', event => {
    if (drag) {
      if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
        finish();
      }
      return;
    }
    if (!event.target.matches?.(gripSelector) || event.metaKey || event.ctrlKey || event.altKey) return;
    const row = event.target.closest('[data-reorder-list] > *');
    if (!row) return;
    const list = row.parentElement;
    const from = Array.from(list.children).indexOf(row);
    const to = {ArrowUp:from-1, ArrowDown:from+1, Home:0, End:list.childElementCount-1}[event.key];
    if (to === undefined) return;
    event.preventDefault();
    event.stopPropagation();
    send(list, row, from, to);
  }, true);
})();
