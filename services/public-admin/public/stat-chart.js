(() => {
  'use strict';

  const number = new Intl.NumberFormat('zh-CN').format;
  const rendered = new WeakMap();

  function node(tag, text = '', className = '') {
    const el = document.createElement(tag);
    el.textContent = text;
    el.className = className;
    return el;
  }

  function svgNode(tag, attributes) {
    const el = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [key, value] of Object.entries(attributes)) el.setAttribute(key, value);
    return el;
  }

  // Daily charts share the same slots, hit testing and table in both modes.
  // Draw separate paths across gaps so a missing value never implies zero.
  function drawLine(plot, points, height, id) {
    const gradient = svgNode('linearGradient', { id, x1: 0, x2: 0, y1: 0, y2: height, gradientUnits: 'userSpaceOnUse' });
    gradient.append(svgNode('stop', { offset: 0, 'stop-color': 'currentColor', 'stop-opacity': .24 }),
      svgNode('stop', { offset: 1, 'stop-color': 'currentColor', 'stop-opacity': .015 }));
    plot.append(gradient);
    for (let i = 0; i < points.length; i++) {
      if (!points[i]) continue;
      const first = points[i];
      let d = `M${first.x} ${first.y}`;
      while (points[i + 1]) {
        const a = points[i], b = points[++i];
        const middle = (a.x + b.x) / 2;
        d += ` C${middle} ${a.y} ${middle} ${b.y} ${b.x} ${b.y}`;
      }
      const last = points[i];
      if (first === last) {
        plot.append(svgNode('circle', { cx: first.x, cy: first.y, r: 3, fill: 'currentColor' }));
      } else {
        plot.append(svgNode('path', { d: d + ` V${height} H${first.x} Z`, fill: `url(#${id})` }),
          svgNode('path', { d, class: 'web-plot-line' }));
      }
    }
  }

  function renderPlot(target, rows, axisLabels, options) {
    const { peakLabel, unit, emptyText } = options;
    const controls = target.closest?.('section.panel')?.querySelector('.chart-switch');
    const collected = rows.filter(row => row.collected);
    const canPlotLine = collected.length > 1;
    const line = Boolean(controls && canPlotLine && controls.dataset.type !== 'bar');
    if (controls) {
      controls.hidden = !canPlotLine;
      for (const button of controls.children) {
        button.setAttribute('aria-pressed', String(button.dataset.chart === (line ? 'line' : 'bar')));
        button.onclick = () => {
          controls.dataset.type = button.dataset.chart;
          renderPlot(target, rows, axisLabels, options);
        };
      }
    }
    const signature = JSON.stringify([rows, axisLabels, peakLabel, unit, emptyText, line]);
    const previous = rendered.get(target);
    if (previous?.signature === signature) return;
    const restoreFocus = Boolean(previous && document.activeElement === previous.area);
    const peak = Math.max(0, ...collected.map(row => row.count));
    const peaks = collected.filter(row => row.count === peak);
    const summary = !collected.length ? '这段时间尚未开始采集。'
      : !peak ? emptyText
      : `${peakLabel} ${number(peak)} ${unit}（${peaks[0].label}${peaks.length > 1 ? '，有并列' : ''}）。`;
    const uncollected = rows.length - collected.length;
    const note = node('p', summary + (uncollected ? ' 图中浅灰色表示尚未采集。' : '') + ' 悬停或触摸查看数值。', 'web-chart-note');

    const width = 720, height = 160;
    const unitStep = 10 ** Math.max(0, Math.floor(Math.log10(peak / 4 || 1)));
    const step = Math.max(1, Math.ceil(peak / (4 * unitStep)) * unitStep);
    const ticks = peak <= 2 ? 2 : 4;
    const limit = step * ticks;
    const slot = width / rows.length;
    const barWidth = Math.min(52, slot * .73);
    const frame = node('div', '', 'web-plot-frame');
    const scale = node('div', '', 'web-plot-scale');
    const area = node('div', '', 'web-plot-area');
    const axis = node('div', '', 'web-plot-axis');
    const tooltip = node('div', '', 'web-plot-tooltip');
    const announcement = node('span', '', 'visually-hidden');
    area.tabIndex = 0;
    area.setAttribute('role', 'group');
    area.setAttribute('aria-label', '图表明细。使用左右方向键选择日期或时段。');
    announcement.setAttribute('role', 'status');
    announcement.setAttribute('aria-atomic', 'true');
    for (const item of [scale, axis, tooltip]) item.setAttribute('aria-hidden', 'true');
    tooltip.hidden = true;
    scale.append(...Array.from({ length: ticks + 1 }, (_, i) => node('span', number((ticks - i) * step))));
    axis.append(...axisLabels.map(value => node('span', value)));

    const plot = svgNode('svg', {
      viewBox: `0 0 ${width} ${height}`, preserveAspectRatio: 'none',
      class: 'web-plot', focusable: 'false', 'aria-hidden': 'true',
    });
    const cursor = svgNode('rect', { class: 'web-plot-cursor', y: '0', width: slot, height, visibility: 'hidden' });
    for (let i = 0; i < rows.length; i++) {
      if (rows[i].collected) continue;
      const first = i;
      while (i + 1 < rows.length && !rows[i + 1].collected) i++;
      plot.append(svgNode('rect', { x: first * slot, y: 0, width: (i - first + 1) * slot, height, class: 'web-plot-uncollected' }));
    }
    plot.append(cursor);
    for (let i = 0; i <= ticks; i++) {
      const y = i * height / ticks;
      plot.append(svgNode('line', { x1: 0, y1: y, x2: width, y2: y, class: 'web-plot-grid' }));
    }
    const points = rows.map((row, i) => row.collected ? { x: (i + .5) * slot, y: height * (1 - row.count / limit) } : null);
    if (line) drawLine(plot, points, height, target.id + '-tint');
    else points.forEach((point, i) => {
      if (!point || !rows[i].count) return;
      const barHeight = Math.max(1, height - point.y);
      plot.append(svgNode('rect', {
        x: point.x - barWidth / 2, y: height - barHeight, width: barWidth, height: barHeight,
        rx: Math.min(4, barWidth / 3, barHeight / 2), class: 'web-plot-bar',
      }));
    });
    area.append(plot, tooltip, announcement);
    const dot = node('span', '', 'web-plot-dot');
    dot.hidden = true;
    if (line) area.append(dot);
    frame.append(scale, area, axis);

    const state = { signature, area, index: rows.length - 1 };
    const restoredIndex = rows.findIndex(row => row.label === previous?.rowLabel);
    if (restoredIndex >= 0) state.index = restoredIndex;
    let mode = '';
    function positionTooltip(index) {
      const plotWidth = plot.getBoundingClientRect().width;
      if (!plotWidth) return;
      const tooltipWidth = tooltip.getBoundingClientRect().width;
      const center = (index + .5) / rows.length * plotWidth;
      const margin = 8;
      const nextToBar = center + tooltipWidth + 2 * margin <= plotWidth
        ? center + margin : center - tooltipWidth - margin;
      tooltip.style.left = Math.max(margin, nextToBar) + 'px';
    }

    function show(index, input) {
      if (mode === input && index === state.index && !tooltip.hidden) return;
      state.index = index;
      const row = rows[index];
      state.rowLabel = row.label;
      mode = input;
      const title = row.title || row.label;
      const values = !row.collected ? ['未采集']
        : row.values || [`${number(row.count)} ${unit}`];
      tooltip.replaceChildren(node('strong', title), ...values.map(value => node('span', value)));
      cursor.setAttribute('x', index * slot);
      cursor.setAttribute('visibility', 'visible');
      if (line) {
        dot.hidden = !points[index];
        if (points[index]) {
          dot.style.left = points[index].x / width * 100 + '%';
          dot.style.top = points[index].y / height * 100 + '%';
        }
      }
      tooltip.hidden = false;
      positionTooltip(index);
      if (mode === 'keyboard') announcement.textContent = [title, ...values].join('，');
    }

    function hide() {
      mode = '';
      dot.hidden = tooltip.hidden = true;
      cursor.setAttribute('visibility', 'hidden');
      announcement.textContent = '';
    }

    function indexAt(event) {
      const rect = plot.getBoundingClientRect();
      const ratio = (event.clientX - rect.left) / rect.width;
      return Math.max(0, Math.min(rows.length - 1, Math.floor(ratio * rows.length)));
    }

    area.addEventListener('pointerdown', event => {
      if (event.pointerType === 'touch' && event.isPrimary) {
        area.focus({ preventScroll: true });
        show(indexAt(event), 'touch');
      }
    });
    area.addEventListener('pointermove', event => {
      if (event.pointerType !== 'touch') show(indexAt(event), 'pointer');
      else if (event.isPrimary) show(indexAt(event), 'touch');
    });
    area.addEventListener('pointercancel', hide);
    area.addEventListener('pointerleave', () => { if (mode === 'pointer') hide(); });
    area.addEventListener('click', event => {
      if (event.detail) show(indexAt(event), event.pointerType === 'mouse' ? 'pointer' : 'touch');
    });
    area.addEventListener('focus', () => {
      if (area.matches(':focus-visible')) show(state.index, 'keyboard');
    });
    area.addEventListener('blur', hide);
    area.addEventListener('keydown', event => {
      if (event.key === 'Escape') {
        if (!tooltip.hidden) event.preventDefault();
        hide();
      } else if (['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) {
        event.preventDefault();
        let index = state.index;
        if (event.key === 'Home') index = 0;
        if (event.key === 'End') index = rows.length - 1;
        if (event.key === 'ArrowLeft') index = Math.max(0, index - 1);
        if (event.key === 'ArrowRight') index = Math.min(rows.length - 1, index + 1);
        show(index, 'keyboard');
      }
    });

    previous?.observer.disconnect();
    state.observer = new ResizeObserver(() => {
      if (!tooltip.hidden) positionTooltip(state.index);
    });
    rendered.set(target, state);
    target.replaceChildren(frame, note);
    state.observer.observe(area);
    if (restoreFocus) {
      area.focus({ preventScroll: true });
      if (previous.rowLabel && restoredIndex >= 0) show(restoredIndex, 'keyboard');
    }
  }

  window.renderStellaStatChart = renderPlot;
})();
