/* Scroll through the full list while retaining only the viewport and a short
   buffer. Each row owns its whole height, including vertical spacing. */
(() => {
  'use strict';
  const mounted = new WeakMap();
  const spacer = () => {
    const el = document.createElement('div');
    el.setAttribute('aria-hidden','true');
    return el;
  };

  function attach(host, options) {
    if (mounted.has(host)) {
      const list = mounted.get(host);
      list.configure(options);
      return list;
    }
    const above = spacer(), below = spacer(), template = document.createElement('template');
    const rows = new Map();
    let values = [], offsets, pinned = 0, selectors, start, end, pending;
    const edge = i => offsets ? offsets[i] : options.height * i;
    function indexAt(y) {
      if (!offsets) return Math.floor(y / options.height);
      let lo = 0, hi = values.length;
      while (lo < hi) {
        const mid = (lo + hi) >> 1;
        if (edge(mid + 1) <= y) lo = mid + 1;
        else hi = mid;
      }
      return lo;
    }
    function create(i) {
      let el = options.row(values[i], i);
      if (typeof el === 'string') {
        template.innerHTML = el;
        el = template.content.firstElementChild;
      }
      el.dataset.cfsIndex = i;
      el.style.height = (edge(i + 1) - edge(i)) + 'px';
      rows.set(i, el);
      options.after?.(el, values[i], i);
      return el;
    }
    function paint(top, height) {
      top = Math.max(0, Math.min(top, edge(values.length) - height));
      const first = Math.max(pinned, indexAt(top) - 9);
      const last = Math.min(values.length, indexAt(top + height) + 10);
      if (first === start && last === end) return false;
      // Removing a focused row may flush layout. Grow the incoming spacer
      // before removing rows to keep the scrollbar at the intended position.
      const upper = (edge(first) - edge(pinned)) + 'px';
      const lower = (edge(values.length) - edge(last)) + 'px';
      if (first > start) above.style.height = upper;
      if (last < end) below.style.height = lower;
      start = first;
      end = last;
      // Keep overlapping nodes in place so scrolling never replaces a checkbox,
      // a focused button or a drop target still inside the window.
      for (const [i, el] of rows) {
        if (i >= pinned && (i < start || i >= end)) {
          el.remove();
          rows.delete(i);
        }
      }
      let next = below;
      for (let i = end - 1; i >= start; i--) {
        if (!rows.has(i)) next.before(create(i));
        next = rows.get(i);
      }
      above.style.height = upper;
      below.style.height = lower;
      return true;
    }
    function scroll() {
      if (!values.length || !host.clientHeight) return;
      if (pending) return position(pending.top, pending.index);
      // During a large scrollbar jump WebKit can clamp scrollTop while the
      // outgoing rows are removed. Restore the requested offset only when
      // repainting changed it, leaving native momentum scrolling alone.
      const top = host.scrollTop;
      if (paint(top, host.clientHeight) && host.scrollTop !== top) host.scrollTop = top;
    }
    function position(top, index) {
      if (!values.length) return;
      const height = host.clientHeight;
      // On a narrow screen the preview may temporarily hide the list.
      // Retain its requested location until the list has a layout box again.
      pending = height ? null : {top,index};
      if (index >= 0 && index < values.length) {
        top = Math.min(top, edge(index) - edge(pinned));
        top = Math.max(top, height ? edge(index + 1) - height : edge(index) - edge(pinned));
      }
      top = Math.max(0, Math.min(top, edge(values.length) - height));
      paint(top, height);
      if (height) host.scrollTop = top;
      else if (host.clientHeight) position(pending.top, pending.index);
    }
    const reveal = index => position(host.scrollTop, index);
    function focus(index, selector) {
      const row = rows.get(index);
      if (!row) return;
      for (const query of [selector,...selectors]) {
        const control = row.matches(query) ? row : row.querySelector(query);
        if (control && !control.disabled) {
          control.focus({preventScroll:true});
          return;
        }
      }
    }
    function navigate(event) {
      if (event.defaultPrevented || event.isComposing || event.altKey || event.metaKey || event.ctrlKey || event.shiftKey) return;
      const selector = selectors.find(s => event.target.matches(s));
      if (!selector) return;
      const index = Number(event.target.closest('[data-cfs-index]')?.dataset.cfsIndex);
      if (!Number.isInteger(index)) return;
      const step = Math.max(1,host.clientHeight - edge(pinned));
      const next = {ArrowUp:index-1, ArrowDown:index+1, Home:0, End:values.length-1,
        PageUp:Math.min(index-1,indexAt(edge(index)-step)),
        PageDown:Math.max(index+1,indexAt(edge(index)+step))}[event.key];
      if (!Number.isInteger(next)) return;
      event.preventDefault();
      event.stopPropagation();
      const to = Math.min(values.length-1, Math.max(0,next));
      reveal(to);
      focus(to, selector);
    }

    function render(data, {reset = false, follow, empty = '', top = reset ? 0 : host.scrollTop} = {}) {
      const active = document.activeElement;
      const activeRow = host.contains(active) && active.closest('[data-cfs-index]');
      const selector = activeRow && selectors.find(s => active.matches(s));
      const index = selector && Number(activeRow.dataset.cfsIndex);
      const prior = selector && options.key && options.key(values[index]);
      rows.clear();
      values = data;
      start = end = offsets = undefined;
      if (!data.length) {
        pending = null;
        host.innerHTML = empty;
        return;
      }
      if (typeof options.height === 'function') {
        offsets = [0];
        data.forEach((value,i) => offsets.push(offsets[i] + options.height(value,i)));
      }
      pinned = Number(!!options.pinFirst);
      if (pinned) host.replaceChildren(create(0), above, below);
      else host.replaceChildren(above, below);
      position(top, follow);
      if (selector) {
        const match = options.key ? values.findIndex(value => options.key(value) === prior) : index;
        focus(Math.min(match < 0 ? index : match,data.length-1), selector);
      }
    }
    const observer = new ResizeObserver(() => {
      if (host.isConnected) scroll();
      else observer.disconnect();
    });
    const list = {
      render, reveal, clear:() => render([]),
      configure(config) {
        options = config;
        selectors = options.focus ? options.focus.split(/\s*,\s*/) : [];
        observer.observe(host);
      },
      destroy() {
        observer.disconnect();
        host.removeEventListener('scroll',scroll);
        host.removeEventListener('keydown',navigate,true);
        mounted.delete(host);
        render([]);
      }
    };
    host.style.overflowAnchor = 'none';
    host.addEventListener('scroll',scroll,{passive:true});
    host.addEventListener('keydown',navigate,true);
    list.configure(options);
    mounted.set(host,list);
    return list;
  }
  // Driven by an already verified in-page drag. No listeners on the body
  // or dataTransfer access: each host decides which drops it can accept.
  function dragEdge(host, highlight) {
    let frame, x, y, speed, last;
    function stop() {
      if (frame != null) cancelAnimationFrame(frame);
      frame = null;
      highlight(null);
    }
    function tick(time) {
      if (!host.isConnected || !host.clientHeight) return stop();
      const previous = host.scrollTop;
      // The first frame can share a timestamp with dragenter. Round away
      // from zero so WebKit cannot mistake a subpixel step for the end.
      const pixels = Math.max(1, Math.round(Math.abs(speed) * Math.min(35,time - last)));
      host.scrollTop += Math.sign(speed) * pixels;
      last = time;
      frame = host.scrollTop === previous ? null : requestAnimationFrame(tick);
      const el = document.elementFromPoint(x,y);
      highlight(host.contains(el) ? el : null);
    }
    function update(event) {
      if (!host.contains(event.target)) return stop();
      const {top,bottom,height} = host.getBoundingClientRect();
      const edge = Math.min(48,height / 3);
      x = event.clientX;
      y = event.clientY;
      const distance = Math.min(bottom-y,y-top);
      if (distance >= edge || !edge) {
        if (frame != null) stop();
      } else {
        speed = (y < top + edge ? -1 : 1) * (1 - distance / edge) * .85;
        if (frame == null) {
          last = performance.now();
          frame = requestAnimationFrame(tick);
        }
      }
      highlight(event.target);
    }
    return {update,stop};
  }
  window.StellaFileScroll = {attach,dragEdge};
})();
