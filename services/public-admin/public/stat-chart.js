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

  function renderPlot(target, rows, axisLabels, { peakLabel, unit, emptyText }) {
    const signature = JSON.stringify([rows, axisLabels, peakLabel, unit, emptyText]);
    const previous = rendered.get(target);
    if (previous?.signature === signature) return;
    const restoreFocus = Boolean(previous && document.activeElement === previous.area);
    const collected = rows.filter(row => row.collected);
    const peak = Math.max(0, ...collected.map(row => row.count));
    const peaks = collected.filter(row => row.count === peak);
    const summary = !collected.length ? '这段时间尚未开始采集。'
      : !peak ? emptyText
      : `${peakLabel} ${number(peak)} ${unit}（${peaks[0].label}${peaks.length > 1 ? '，有并列' : ''}）。`;
    const uncollected = rows.length - collected.length;
    const note = node('p', summary + (uncollected ? ' 图中浅灰色表示尚未采集。' : '') + ' 悬停或点按查看精确数字。', 'web-chart-note');

    const width = 720, height = 140, half = Math.max(1, Math.ceil(peak / 2));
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
    scale.append(...[half * 2, half, 0].map(value => node('span', number(value))));
    axis.append(...axisLabels.map(value => node('span', value)));

    const plot = svgNode('svg', {
      viewBox: `0 0 ${width} ${height}`, preserveAspectRatio: 'none',
      class: 'web-plot', focusable: 'false', 'aria-hidden': 'true',
    });
    const cursor = svgNode('rect', { class: 'web-plot-cursor', y: '0', width: slot, height, visibility: 'hidden' });
    if (uncollected) plot.append(svgNode('rect', { x: 0, y: 0, width: uncollected * slot, height, class: 'web-plot-uncollected' }));
    plot.append(cursor);
    for (const y of [0, height / 2, height]) plot.append(svgNode('line', { x1: 0, y1: y, x2: width, y2: y, class: 'web-plot-grid' }));
    rows.forEach((row, index) => {
      if (!row.collected || !row.count) return;
      const barHeight = Math.max(1, row.count / (half * 2) * height);
      plot.append(svgNode('rect', {
        x: (index + .5) * slot - barWidth / 2, y: height - barHeight, width: barWidth, height: barHeight, class: 'web-plot-bar',
      }));
    });
    area.append(plot, tooltip, announcement);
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
      tooltip.hidden = false;
      positionTooltip(index);
      if (mode === 'keyboard') announcement.textContent = [title, ...values].join('，');
    }

    function hide() {
      mode = '';
      tooltip.hidden = true;
      cursor.setAttribute('visibility', 'hidden');
      announcement.textContent = '';
    }

    function indexAt(event) {
      const rect = plot.getBoundingClientRect();
      const ratio = (event.clientX - rect.left) / rect.width;
      return Math.max(0, Math.min(rows.length - 1, Math.floor(ratio * rows.length)));
    }

    area.addEventListener('pointermove', event => {
      if (event.pointerType !== 'touch') show(indexAt(event), 'pointer');
    });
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
    if (restoreFocus) area.focus({ preventScroll: true });
  }

  window.renderStellaStatChart = renderPlot;
})();
