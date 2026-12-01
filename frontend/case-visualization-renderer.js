(() => {
  'use strict';

  const namespace = 'http://www.w3.org/2000/svg';
  const color = {
    paper: '#fff', ink: '#232325', secondary: '#4f5054', muted: '#626367',
    line: '#8b8b8f', border: '#cccdd0', grid: '#e9e9eb', soft: '#f6f6f7',
    focus: '#991b1b', selection: '#365f96'
  };
  const bodyFont = '"PingFang SC", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif';
  const titleFont = '"Songti SC", "SimSun", "Noto Serif CJK SC", serif';
  const labels = { claimed: '一方主张', disputed: '存在争议', uncertain: '待核实', manual: '人工提供' };
  const graphLayouts = new Set(['network', 'tree', 'flow']);
  const minimumWidth = 960;
  const margin = 46;
  const nonXml = /[\u0000-\u0008\u000b\u000c\u000e-\u001f\ud800-\udfff\ufffe\uffff]/gu;
  const graphemeSegmenter = typeof Intl.Segmenter === 'function' ? new Intl.Segmenter('zh', { granularity: 'grapheme' }) : null;
  let measuringContext;

  function xmlText(value) {
    return String(value).replace(nonXml, '\ufffd');
  }

  function element(tag, attributes = {}, contents) {
    const result = document.createElementNS(namespace, tag);
    for (const [key, value] of Object.entries(attributes)) {
      if (value !== undefined) result.setAttribute(key, xmlText(value));
    }
    if (contents !== undefined) result.textContent = xmlText(contents);
    return result;
  }

  function charWidth(character) {
    if (/\s/.test(character)) return .33;
    if (/[ilI.,:;!|']/u.test(character)) return .32;
    if (/[mwMW@%]/u.test(character)) return .88;
    return /^[\x00-\xff]$/.test(character) ? .62 : 1.05;
  }

  function wrap(value, width, measure) {
    if (!value) return [];
    const closing = /^[，。、：；）》】」』!?！？…]/u;
    const opening = /[（《【「『]$/u;
    const word = /^[A-Za-z0-9_./%+-]$/;
    return xmlText(value).split(/\r\n?|\n/).flatMap(paragraph => {
      const lines = [];
      let line = [];
      let used = 0;
      const complex = /[\p{Mark}\u200d\p{Emoji_Modifier}\p{Regional_Indicator}]/u.test(paragraph);
      const letters = complex && graphemeSegmenter
        ? Array.from(graphemeSegmenter.segment(paragraph), part => part.segment) : Array.from(paragraph);
      const tokens = [];
      for (const letter of letters) {
        const last = tokens.at(-1);
        if (last && word.test(last[0]) && word.test(letter)) last.push(letter);
        else tokens.push([letter]);
      }
      for (const token of tokens) {
        const cost = token.reduce((sum, character) => sum + measure(character), 0);
        if (line.length && used + cost > width && cost <= width && word.test(token[0]) && !opening.test(line.at(-1))) {
          lines.push(line.join('').trimEnd());
          line = [];
          used = 0;
        }
        for (const character of token) {
          const weight = measure(character);
          if (line.length && used + weight > width) {
            // Carry the adjacent glyph across when punctuation would become detached.
            const last = line.at(-1);
            const carry = line.length > 1 && measure(last) + weight <= width &&
              (opening.test(last) || closing.test(character) && !closing.test(last) && !/^\s$/u.test(last));
            if (carry) line.pop();
            lines.push(line.join('').trimEnd());
            line = carry ? [last] : [];
            used = carry ? measure(last) : 0;
          }
          if (line.length || !/^\s$/u.test(character)) {
            line.push(character);
            used += weight;
          }
        }
      }
      lines.push(line.join('').trimEnd());
      return lines;
    });
  }

  function block(value, width, size, options = {}) {
    const weight = options.weight || '400', font = options.font || bodyFont;
    if (measuringContext === undefined) {
      measuringContext = document.createElement?.('canvas')?.getContext?.('2d') || null;
    }
    if (measuringContext) measuringContext.font = `${weight} ${size}px ${font}`;
    const measured = new Map();
    const measure = character => {
      if (!measured.has(character)) {
        measured.set(character, measuringContext?.measureText(character).width ?? charWidth(character) * size);
      }
      return measured.get(character);
    };
    const lines = wrap(value, width - 3, measure);
    const leading = Math.ceil(size * 1.48);
    const extent = Math.max(0, ...lines.map(line =>
      measuringContext?.measureText(line).width ?? Array.from(line).reduce((sum, character) => sum + measure(character), 0)
    ));
    return {
      lines, size, leading, extent, height: lines.length * leading,
      weight, fill: options.fill || color.ink, font
    };
  }

  function textBlock(group, item, x, y, options = {}) {
    if (!item.lines.length) return y;
    const node = element('text', {
      'font-family': item.font, 'font-size': item.size, 'font-weight': item.weight,
      'text-anchor': options.anchor || 'start', fill: options.fill || item.fill,
      'paint-order': options.halo ? 'stroke' : undefined, stroke: options.halo ? color.paper : undefined,
      'stroke-width': options.halo ? 5 : undefined, 'stroke-linejoin': options.halo ? 'round' : undefined
    });
    node.setAttributeNS('http://www.w3.org/XML/1998/namespace', 'xml:space', 'preserve');
    item.lines.forEach((line, index) => node.append(element('tspan', {
      x, y: y + item.size + index * item.leading
    }, line)));
    group.append(node);
    return y + item.height;
  }

  function rectangle(x, y, width, height, attributes = {}) {
    return element('rect', { x, y, width, height, ...attributes });
  }

  function line(x1, y1, x2, y2, attributes = {}) {
    return element('line', { x1, y1, x2, y2, stroke: color.line, 'stroke-width': 1.5, ...attributes });
  }

  function target(scene, parent, kind, id, label) {
    const g = element('g');
    if (scene.interactive) {
      g.setAttribute('data-diagram-kind', kind);
      if (id !== undefined) g.setAttribute('data-diagram-id', id);
      g.setAttribute('role', 'button');
      g.setAttribute('tabindex', '0');
      g.setAttribute('aria-label', label);
    }
    parent.append(g);
    return g;
  }

  function outline(scene, g, x, y, width, height, radius = 8) {
    if (!scene.interactive) return;
    g.append(rectangle(x, y, width, height, {
      rx: radius, fill: 'none', stroke: color.selection, 'stroke-width': 2,
      'stroke-dasharray': '4 3', 'pointer-events': 'none', 'data-diagram-outline': '',
      visibility: 'hidden'
    }));
  }

  function marked(scene, item) {
    return scene.emphasis.has(item);
  }

  function drawHeader(scene, name, subtitle, width) {
    const g = target(scene, scene.heading, 'document', undefined, `编辑图稿标题，${name.lines.join('')}`);
    if (scene.interactive) g.append(rectangle(margin, 20, width - margin * 2, scene.top - 42, {
      fill: 'transparent'
    }));
    outline(scene, g, margin, 20, width - margin * 2, scene.top - 42);
    const y = textBlock(g, name, width / 2, 29, { anchor: 'middle' });
    textBlock(g, subtitle, width / 2, y + 4, { anchor: 'middle' });
  }

  function dateLabel(node) {
    if (!node.end_date || node.end_date === node.date) return node.date;
    return node.date ? `${node.date} 至 ${node.end_date}` : `止于 ${node.end_date}`;
  }

  function cards(nodes, width, flow = false) {
    return nodes.map(node => {
      const pad = flow && node.kind === 'decision' ? 27 : 17;
      const measure = width - pad * 2;
      const label = block(node.label, measure, 17, { weight: '650' });
      const date = block(dateLabel(node), measure, 13, { weight: '600', fill: color.secondary });
      const detail = block(node.detail, measure, 14, { fill: color.secondary });
      const status = block(labels[node.status], measure, 12, { weight: '600', fill: color.secondary });
      const parts = [date, label, detail, status].filter(part => part.height);
      const contentHeight = parts.reduce((sum, part) => sum + part.height, 0) + 3 * Math.max(0, parts.length - 1);
      return { node, width, height: Math.max(74, 28 + contentHeight), contentHeight, parts };
    });
  }

  function drawCard(scene, parent, card, graphKind) {
    const { node, x, y, width, height } = card;
    const accent = marked(scene, node);
    const shapeText = graphKind === 'flow' && { decision: '判断节点', terminal: '起止节点' }[node.kind];
    const g = target(scene, parent, 'node', node.id, [node.label, shapeText, dateLabel(node), node.detail, labels[node.status]]
      .filter(Boolean).join('，'));
    const attrs = {
      fill: accent ? color.focus : color.soft,
      stroke: accent ? color.focus : color.border,
      'stroke-width': 1.25
    };
    if (graphKind === 'flow' && node.kind === 'decision') {
      const inset = 19;
      g.append(element('path', {
        d: `M ${x + inset + 2} ${y} H ${x + width - inset - 2}
          Q ${x + width - inset} ${y} ${x + width - inset + 1} ${y + 2}
          L ${x + width - 1} ${y + height / 2 - 2}
          Q ${x + width} ${y + height / 2} ${x + width - 1} ${y + height / 2 + 2}
          L ${x + width - inset + 1} ${y + height - 2}
          Q ${x + width - inset} ${y + height} ${x + width - inset - 2} ${y + height}
          H ${x + inset + 2} Q ${x + inset} ${y + height} ${x + inset - 1} ${y + height - 2}
          L ${x + 1} ${y + height / 2 + 2} Q ${x} ${y + height / 2} ${x + 1} ${y + height / 2 - 2}
          L ${x + inset - 1} ${y + 2} Q ${x + inset} ${y} ${x + inset + 2} ${y} Z`,
        ...attrs
      }));
    } else {
      const pill = graphKind === 'flow' && node.kind === 'terminal';
      g.append(rectangle(x, y, width, height, { rx: pill ? Math.min(height / 2, 40) : 10, ...attrs }));
    }
    outline(scene, g, x - 4, y - 4, width + 8, height + 8, 13);
    let baseline = y + (height - card.contentHeight) / 2;
    for (const part of card.parts) {
      baseline = textBlock(g, part, x + width / 2, baseline, {
        anchor: 'middle', fill: accent ? color.paper : undefined
      }) + 3;
    }
    return g;
  }

  function hierarchy(cards, edges, width, top, tree) {
    const outgoing = new Map(cards.map(card => [card.node.id, []]));
    const inbound = new Map(cards.map(card => [card.node.id, 0]));
    for (const { from, to } of edges) {
      outgoing.get(from).push(to);
      inbound.set(to, inbound.get(to) + 1);
    }
    const roots = cards.filter(card => inbound.get(card.node.id) === 0).map(card => card.node.id);
    const queue = [...roots];
    const depths = new Map(roots.map(id => [id, 0]));
    const genuineTree = tree && [...inbound.values()].every(count => count < 2);
    for (let index = 0; index < queue.length; index++) {
      const id = queue[index];
      for (const next of outgoing.get(id)) {
        depths.set(next, Math.max(depths.get(next) || 0, depths.get(id) + 1));
        inbound.set(next, inbound.get(next) - 1);
        if (!inbound.get(next)) queue.push(next);
      }
    }
    if (queue.length !== cards.length) return null;

    const levels = [];
    for (const card of cards) {
      const depth = depths.get(card.node.id);
      (levels[depth] ||= []).push(card);
    }
    const gap = tree ? 55 : 68;
    const cardWidth = cards[0].width;
    const yByDepth = [];
    let y = top;
    for (const level of levels) {
      yByDepth.push(y);
      y += Math.max(...level.map(card => card.height)) + 79;
    }
    if (genuineTree) {
      const horizontal = new Map();
      let slots = 0;
      function place(id) {
        const children = outgoing.get(id).map(place);
        const middle = children.length ? (children[0] + children.at(-1)) / 2 : slots++;
        horizontal.set(id, middle);
        return middle;
      }
      roots.forEach(place);
      width = Math.max(width, margin * 2 + slots * cardWidth + (slots - 1) * gap);
      for (const card of cards) {
        card.x = width / 2 - cardWidth / 2 + (horizontal.get(card.node.id) - (slots - 1) / 2) * (cardWidth + gap);
        card.y = yByDepth[depths.get(card.node.id)];
      }
      return width;
    }
    const widest = Math.max(...levels.map(level => level.length));
    width = Math.max(width, margin * 2 + widest * cardWidth + (widest - 1) * gap);
    for (const [depth, level] of levels.entries()) {
      const occupied = level.length * cardWidth + (level.length - 1) * gap;
      level.forEach((card, index) => {
        card.x = (width - occupied) / 2 + index * (cardWidth + gap);
        card.y = yByDepth[depth];
      });
    }
    return width;
  }

  function network(cards, edges, width, top) {
    const neighbors = new Map(cards.map(card => [card.node.id, new Set()]));
    for (const { from, to } of edges) {
      if (from === to) continue;
      neighbors.get(from).add(to);
      neighbors.get(to).add(from);
    }
    const degree = card => neighbors.get(card.node.id).size;
    const hub = cards.reduce((best, card) => degree(card) > degree(best) ? card : best, cards[0]);
    const leaves = cards.filter(card => card !== hub);
    if (leaves.length >= 2 && leaves.length <= 9 && degree(hub) === leaves.length) {
      const widest = hub.width;
      const tallest = Math.max(...cards.map(card => card.height));
      let rx = Math.max(270, widest * leaves.length / 8);
      let ry = Math.max(135, tallest * leaves.length / 8);
      // Grow the ellipse until adjacent labels and node cards have breathing room.
      const positions = [{ card: hub, cx: 0, cy: 0 }, ...leaves.map((card, index) => ({
        card, angle: -Math.PI / 2 + (index + (leaves.length === 2 ? .5 : 0)) * Math.PI * 2 / leaves.length
      }))];
      for (let attempt = 0; attempt < 12; attempt++) {
        for (const point of positions.slice(1)) {
          point.cx = rx * Math.cos(point.angle);
          point.cy = ry * Math.sin(point.angle);
        }
        const clash = positions.some((a, index) => positions.slice(index + 1).some(b =>
          Math.abs(a.cx - b.cx) < widest + 42 && Math.abs(a.cy - b.cy) < (a.card.height + b.card.height) / 2 + 54
        ));
        if (!clash) break;
        rx *= 1.14;
        ry *= 1.14;
      }
      const left = Math.min(...positions.map(point => point.cx - widest / 2));
      const right = Math.max(...positions.map(point => point.cx + widest / 2));
      const first = Math.min(...positions.map(point => point.cy - point.card.height / 2));
      width = Math.max(width, right - left + margin * 2);
      const center = (width - right - left) / 2;
      for (const { card, cx, cy } of positions) {
        card.x = center + cx - card.width / 2;
        card.y = top + cy - first - card.height / 2;
      }
      return width;
    }

    // Keep adjacent parties together on the same rows in large or disconnected networks.
    const byId = new Map(cards.map(card => [card.node.id, card]));
    const ordered = [];
    const seen = new Set();
    for (const { node } of cards) {
      if (seen.has(node.id)) continue;
      const queue = [node.id];
      seen.add(node.id);
      for (let index = 0; index < queue.length; index++) {
        const id = queue[index];
        ordered.push(byId.get(id));
        for (const neighbor of neighbors.get(id)) {
          if (seen.has(neighbor)) continue;
          seen.add(neighbor);
          queue.push(neighbor);
        }
      }
    }
    const columns = Math.min(3, cards.length);
    const gap = 90;
    const cardWidth = cards[0].width;
    const x0 = (width - columns * cardWidth - (columns - 1) * gap) / 2;
    let y = top;
    for (let start = 0; start < ordered.length; start += columns) {
      const row = ordered.slice(start, start + columns);
      row.forEach((card, index) => {
        card.x = x0 + index * (cardWidth + gap);
        card.y = y;
      });
      y += Math.max(...row.map(card => card.height)) + 84;
    }
    return width;
  }

  function clearSegment(a, b, obstacle) {
    const pad = 7;
    const left = obstacle.x - pad, right = obstacle.x + obstacle.width + pad;
    const top = obstacle.y - pad, bottom = obstacle.y + obstacle.height + pad;
    if (a.x === b.x) return a.x <= left || a.x >= right || Math.max(a.y, b.y) <= top || Math.min(a.y, b.y) >= bottom;
    return a.y <= top || a.y >= bottom || Math.max(a.x, b.x) <= left || Math.min(a.x, b.x) >= right;
  }

  function edgeRoute(from, to, cards, layout, offset, top) {
    const a = { x: from.x + from.width / 2, y: from.y + from.height / 2 };
    const b = { x: to.x + to.width / 2, y: to.y + to.height / 2 };
    if (from === to) {
      const rise = Math.max(24, 32 + offset);
      const apex = Math.max(top - 6, to.y - rise);
      const right = to.x + to.width + rise;
      return [{ x: to.x + to.width, y: a.y }, { x: right, y: a.y }, { x: right, y: apex },
        { x: a.x, y: apex }, { x: a.x, y: to.y - 4 }];
    }

    const dx = b.x - a.x, dy = b.y - a.y;
    const horizontal = Math.abs(dy) < 44 || (layout === 'network' && Math.abs(dx) > Math.abs(dy) * 1.25);
    const directions = horizontal ? [true, false] : [false, true];
    const blockers = cards.filter(card => card !== from && card !== to);
    const goesClear = points => blockers.every(card =>
      points.slice(1).every((point, index) => clearSegment(points[index], point, card))
    );
    const ports = [];
    let preferred;
    for (const sideToSide of directions) {
      const start = { ...a }, end = { ...b };
      const sign = (sideToSide ? dx : dy) < 0 ? -1 : 1;
      if (sideToSide) {
        const shift = Math.max(-Math.min(from.height, to.height) / 3, Math.min(Math.min(from.height, to.height) / 3, offset));
        start.x += sign * from.width / 2;
        end.x -= sign * (to.width / 2 + 4);
        start.y += shift;
        end.y += shift;
      } else {
        start.y += sign * from.height / 2;
        end.y -= sign * (to.height / 2 + 4);
        start.x += offset;
        end.x += offset;
      }
      const axis = sideToSide ? 'x' : 'y';
      ports.push({ start, end, axis, sign });
      const middle = (start[axis] + end[axis]) / 2;
      const minimum = Math.min(start[axis], end[axis]);
      const maximum = Math.max(start[axis], end[axis]);
      const trials = [middle, (minimum + middle) / 2, (maximum + middle) / 2];
      for (const stop of trials) {
        const points = [start, { ...start, [axis]: stop }, { ...end, [axis]: stop }, end];
        preferred ||= points;
        if (goesClear(points)) return points;
      }
    }

    for (const { start, end, axis, sign } of ports) {
      const across = axis === 'x' ? 'y' : 'x';
      const first = { ...start, [axis]: start[axis] + sign * 19 };
      const last = { ...end, [axis]: end[axis] - sign * 19 };
      const midpoint = (start[across] + end[across]) / 2;
      const size = across === 'y' ? 'height' : 'width';
      const limit = across === 'y' ? top - 6 : 13;
      const lanes = [...new Set(blockers.flatMap(card => [card[across] - 22, card[across] + card[size] + 22]))]
        .filter(value => value >= limit)
        .sort((a, b) => Math.abs(a - midpoint) - Math.abs(b - midpoint));
      for (const stop of lanes) {
        const route = [start, first, { ...first, [across]: stop }, { ...last, [across]: stop }, last, end];
        if (goesClear(route)) return route;
      }
    }
    return preferred;
  }

  function roundedPath(points) {
    const route = points.filter((point, index) => index === 0 || point.x !== points[index - 1].x || point.y !== points[index - 1].y);
    let data = `M ${route[0].x} ${route[0].y}`;
    const toward = (current, next) => {
      const length = Math.hypot(next.x - current.x, next.y - current.y);
      const ratio = Math.min(2.5, length / 2) / length;
      return { x: current.x + (next.x - current.x) * ratio, y: current.y + (next.y - current.y) * ratio };
    };
    for (let index = 1; index + 1 < route.length; index++) {
      const point = route[index];
      const start = toward(point, route[index - 1]), end = toward(point, route[index + 1]);
      data += ` L ${start.x} ${start.y} Q ${point.x} ${point.y} ${end.x} ${end.y}`;
    }
    const last = route.at(-1);
    return { data: `${data} L ${last.x} ${last.y}`, route };
  }

  function labelPlacement(item, segments, cards, occupied, index, scene, width) {
    const textWidth = item.extent;
    const conflicts = (a, b) => a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;
    const blockers = cards.map(card => ({
      left: card.x - 5, right: card.x + card.width + 5,
      top: card.y - 5, bottom: card.y + card.height + 5
    })).concat(occupied);
    const preferredFraction = index < 0 ? .35 : index > 0 ? .65 : .5;
    const fractions = [...new Set([preferredFraction, .5, .28, .72, .12, .88])];
    let best;
    for (const { a, b, length } of segments) {
      const vertical = a.x === b.x;
      for (const fraction of fractions) {
        const cx = Math.min(a.x, b.x) + Math.abs(a.x - b.x) * fraction;
        const cy = Math.min(a.y, b.y) + Math.abs(a.y - b.y) * fraction;
        for (const alternative of [false, true]) {
          const anchor = vertical ? (alternative ? 'end' : 'start') : 'middle';
          const x = cx + (vertical ? (alternative ? -8 : 8) : 0);
          const y = cy + (vertical ? -item.height / 2 : alternative ? 6 : -item.height - 6);
          const left = x - (anchor === 'middle' ? textWidth / 2 : anchor === 'end' ? textWidth : 0);
          const box = { left: left - 3, right: left + textWidth + 3, top: y + 1, bottom: y + item.height };
          const crosses = blockers.filter(obstacle => conflicts(box, obstacle)).length;
          const outside = box.left < 8 || box.right > width - 8 || box.top < scene.top - 6;
          const preferAlternative = vertical && index < 0;
          const score = crosses * 1000 + (outside ? 500 : 0) - Math.min(length, 85) +
            Math.abs(fraction - preferredFraction) * 27 + (alternative === preferAlternative ? 0 : 3);
          if (!best || score < best.score) best = { x, y, anchor, box, score, fits: !crosses && !outside };
        }
      }
    }
    return best;
  }

  function drawEdge(scene, parent, connection, cards, occupied, width, notes) {
    const { edge, points, arrow, index, from, to } = connection;
    const { data, route } = roundedPath(points);
    const emphasis = marked(scene, edge);
    const stroke = emphasis ? color.focus : color.line;
    const status = labels[edge.status];
    const label = [edge.label, status].filter(Boolean);
    const direction = `${from.node.label} 至 ${to.node.label}`;
    const description = [direction, ...label].join('，');
    const g = target(scene, parent, 'edge', edge.id, description);
    g.append(element('path', {
      d: data, fill: 'none', stroke, 'stroke-width': emphasis ? 2.4 : 1.65,
      'stroke-dasharray': edge.status === 'uncertain' ? '5 4' : undefined
    }));
    const end = route.at(-1), before = route.at(-2);
    if (arrow && before) {
      const length = Math.hypot(end.x - before.x, end.y - before.y);
      const dx = (end.x - before.x) / length, dy = (end.y - before.y) / length;
      const base = { x: end.x - dx * 9, y: end.y - dy * 9 };
      g.append(element('path', {
        d: `M ${end.x} ${end.y} L ${base.x - dy * 4} ${base.y + dx * 4}
          L ${base.x + dy * 4} ${base.y - dx * 4} Z`, fill: stroke
      }));
    }
    if (scene.interactive) g.append(
      element('path', { d: data, fill: 'none', stroke: 'transparent', 'stroke-width': 18 }),
      element('path', {
        d: data, fill: 'none', stroke: color.selection, 'stroke-width': 3, 'stroke-dasharray': '4 4',
        'pointer-events': 'none', 'data-diagram-outline': '', visibility: 'hidden'
      })
    );
    if (label.length && before) {
      const segments = route.slice(1).map((b, i) => {
        const a = route[i];
        return { a, b, length: Math.hypot(b.x - a.x, b.y - a.y) };
      });
      const style = { weight: '650', fill: emphasis ? color.focus : color.secondary };
      let item = block(label.join('\n'), 166, 13, style);
      let slot = item.lines.length <= 3 ? labelPlacement(item, segments, cards, occupied, index, scene, width) : null;
      if (!slot?.fits) {
        const number = notes.length + 1;
        item = block(`[${number}]`, 60, 12, style);
        slot = labelPlacement(item, segments, cards, occupied, index, scene, width);
        const prefix = slot.fits ? `[${number}]  ` : '';
        notes.push({ edge, description, direction: prefix + direction, caption: label.join(' · '), style });
      }
      if (slot.fits) {
        occupied.push(slot.box);
        textBlock(g, item, slot.x, slot.y, { halo: true, anchor: slot.anchor });
      }
    }
  }

  function drawEdgeNotes(scene, notes, width, y) {
    if (!notes.length) return y;
    const list = element('g');
    scene.svg.append(list);
    const measure = Math.min(width - margin * 2, 980);
    const x = (width - measure) / 2;
    list.append(line(x, y, x + measure, y, { stroke: color.border, 'stroke-width': 1 }));
    y = textBlock(list, block('连线说明', measure, 16, { weight: '700' }), x, y + 11) + 8;
    for (const { edge, description, direction, caption, style } of notes) {
      const g = target(scene, list, 'edge', edge.id, description);
      if (scene.interactive) g.setAttribute('tabindex', '-1');
      const heading = block(direction, measure - 20, 13, { weight: '650' });
      const detail = block(caption, measure - 20, 13, style);
      const height = heading.height + detail.height + 12;
      g.append(rectangle(x, y, measure, height, { fill: 'transparent' }));
      outline(scene, g, x, y, measure, height, 3);
      const bottom = textBlock(g, heading, x + 10, y + 4);
      textBlock(g, detail, x + 10, bottom);
      y += height;
    }
    return y + 18;
  }

  function drawGraph(scene, diagram, width) {
    const nodes = cards(diagram.nodes || [], 223, diagram.layout === 'flow');
    if (!nodes.length) return { width, height: scene.top + 170 };
    const lookup = new Map(nodes.map(card => [card.node.id, card]));
    const edges = (diagram.edges || []).filter(edge => lookup.has(edge.from) && lookup.has(edge.to));
    let tree = false;
    if (diagram.layout === 'network') {
      width = network(nodes, edges, width, scene.top + 16);
    } else {
      const layeredWidth = hierarchy(nodes, edges, width, scene.top + 16, diagram.layout === 'tree');
      tree = diagram.layout === 'tree' && layeredWidth !== null && new Set(edges.map(edge => edge.to)).size === edges.length;
      width = layeredWidth ?? network(nodes, edges, width, scene.top + 16);
    }
    const positions = scene.positions;
    for (const card of nodes) {
      if (Number.isFinite(card.node.x)) card.x = card.node.x;
      if (Number.isFinite(card.node.y)) card.y = card.node.y;
      const { x, y, height, width: boxWidth } = card;
      positions.set(card.node.id, { x, y, height, width: boxWidth });
    }
    // Keep the paper heading and its hit area separate from editable graph coordinates.
    const shiftX = Math.max(0, margin - Math.min(...nodes.map(card => card.x)));
    const shiftY = Math.max(0, scene.top + 16 - Math.min(...nodes.map(card => card.y)));
    for (const card of nodes) {
      card.x += shiftX;
      card.y += shiftY;
    }
    const pairs = new Map();
    for (const edge of edges) {
      const key = JSON.stringify([edge.from, edge.to].sort());
      if (!pairs.has(key)) pairs.set(key, []);
      pairs.get(key).push(edge);
    }
    const connections = element('g');
    const parties = element('g');
    scene.svg.append(connections, parties);
    width = Math.max(width, ...nodes.map(card => card.x + card.width + margin));
    let height = Math.max(...nodes.map(card => card.y + card.height)) + margin;
    const routes = [];
    for (const group of pairs.values()) {
      group.forEach((edge, index) => {
        const offsetIndex = index - (group.length - 1) / 2;
        const offset = Math.max(-57, Math.min(57, offsetIndex * 22));
        const from = lookup.get(edge.from), to = lookup.get(edge.to);
        const points = edgeRoute(from, to, nodes, diagram.layout, offset, scene.top);
        width = Math.max(width, ...points.map(point => point.x + margin));
        height = Math.max(height, ...points.map(point => point.y + margin));
        routes.push({ edge, points, index: offsetIndex, from, to, arrow: !tree || to.y < from.y + from.height });
      });
    }
    const occupied = [];
    const notes = [];
    for (const connection of routes) {
      drawEdge(scene, connections, connection, nodes, occupied, width, notes);
    }
    for (const card of nodes) drawCard(scene, parties, card, diagram.layout);
    height = Math.max(height, ...occupied.map(box => box.bottom + margin));
    return { width, height: drawEdgeNotes(scene, notes, width, height) };
  }

  function graphPresentation(diagram, edges, requested) {
    if (requested === 'relations' || requested === 'connections') return requested;
    if (diagram.nodes.some(node => Number.isFinite(node.x) || Number.isFinite(node.y))) return 'connections';
    const parallel = new Map();
    for (const { from, to } of edges) {
      const key = JSON.stringify([from, to].sort());
      parallel.set(key, (parallel.get(key) || 0) + 1);
    }
    const dense = edges.length >= 12 ||
      (edges.length >= 8 && diagram.nodes.length >= 8) ||
      (edges.length >= 8 && edges.length >= diagram.nodes.length + 2) ||
      [...parallel.values()].some(count => count >= 3) ||
      (edges.length >= 6 && edges.filter(edge => edge.label?.length > 30).length >= 3) ||
      (edges.length >= 5 && diagram.nodes.filter(node => node.detail?.length > 45 || node.label.length > 24).length >= 3);
    return dense ? 'relations' : 'connections';
  }

  function drawRelationRows(scene, diagram, edges, width) {
    const lookup = new Map(diagram.nodes.map(node => [node.id, node]));
    const used = new Set(edges.flatMap(edge => [edge.from, edge.to]));
    const named = new Set();
    const highlighted = new Set();
    const full = width - margin * 2;
    const actorWidth = 238;
    const connectorWidth = 48;
    const relationWidth = full - 2 * (actorWidth + connectorWidth);
    const relationX = margin + actorWidth + connectorWidth;
    const destinationX = width - margin - actorWidth;
    const g = element('g');
    scene.svg.append(g);
    const headers = [['起点', margin + actorWidth / 2], ['关系', relationX + relationWidth / 2], ['终点', destinationX + actorWidth / 2]];
    for (const [label, x] of headers) {
      textBlock(g, block(label, actorWidth, 14, { weight: '650', fill: color.secondary }), x, scene.top, { anchor: 'middle' });
    }
    let y = scene.top + 28;
    const actorPart = node => block(node.label, actorWidth - 30, 16, { weight: '650' });

    function drawActor(row, node, part, x, top, height) {
      const group = target(scene, row, 'node', node.id, [node.label, labels[node.status]].filter(Boolean).join('，'));
      if (scene.interactive && named.has(node.id)) group.setAttribute('tabindex', '-1');
      named.add(node.id);
      const accent = marked(scene, node) && !highlighted.has(node.id);
      if (accent) highlighted.add(node.id);
      group.append(rectangle(x, top, actorWidth, height, {
        rx: 7, fill: accent ? color.focus : color.soft, stroke: accent ? color.focus : color.border, 'stroke-width': 1
      }));
      outline(scene, group, x - 2, top - 2, actorWidth + 4, height + 4, 8);
      textBlock(group, part, x + actorWidth / 2, top + (height - part.height) / 2, {
        anchor: 'middle', fill: accent ? color.paper : undefined
      });
    }

    for (const edge of edges) {
      const row = element('g', { 'data-diagram-lane': scene.interactive ? '' : undefined });
      g.append(row);
      const from = lookup.get(edge.from), to = lookup.get(edge.to);
      const left = actorPart(from), right = actorPart(to);
      const label = block(edge.label, relationWidth - 20, 15, { weight: '650' });
      const status = block(labels[edge.status], relationWidth - 20, 12, { fill: color.secondary });
      const height = Math.max(50, left.height + 22, right.height + 22, label.height + status.height + 20);
      const middle = y + height / 2;
      const accent = marked(scene, edge);
      const stroke = accent ? color.focus : color.line;
      const arrow = destinationX - 6;
      const lineStart = margin + actorWidth + 6;
      const unlabeled = !label.height && !status.height;
      const description = [from.label + ' 至 ' + to.label, edge.label, labels[edge.status]].filter(Boolean).join('，');
      drawActor(row, from, left, margin, y, height);
      const relation = target(scene, row, 'edge', edge.id, description);
      relation.append(rectangle(lineStart, y + 1, arrow - lineStart, height - 2, { fill: 'transparent' }));
      relation.append(line(lineStart, middle, unlabeled ? arrow - 1 : relationX - 6, middle, { stroke }));
      if (!unlabeled) relation.append(line(relationX + relationWidth + 6, middle, arrow - 1, middle, { stroke }));
      relation.append(element('path', {
        d: `M ${arrow} ${middle} L ${arrow - 9} ${middle - 4} L ${arrow - 9} ${middle + 4} Z`,
        fill: stroke
      }));
      if (accent && !unlabeled) {
        relation.append(rectangle(relationX, y, relationWidth, height, { rx: 6, fill: color.focus }));
      }
      outline(scene, relation, lineStart - 2, y - 2, arrow - lineStart + 4, height + 4, 8);
      const baseline = y + (height - label.height - status.height) / 2;
      const relationCenter = relationX + relationWidth / 2;
      const style = { anchor: 'middle', fill: accent ? color.paper : undefined };
      const afterLabel = textBlock(relation, label, relationCenter, baseline, style);
      textBlock(relation, status, relationCenter, afterLabel, style);
      drawActor(row, to, right, destinationX, y, height);
      y += height + 16;
      g.append(line(margin, y - 8, width - margin, y - 8, { stroke: color.grid, 'stroke-width': 1 }));
    }

    const details = diagram.nodes.filter(node =>
      node.detail || labels[node.status] || node.date || node.end_date || !used.has(node.id));
    if (details.length) {
      const columnWidth = (full - 32) / 2;
      y = textBlock(g, block('节点说明', full, 16, { weight: '700' }), margin, y + 14) + 12;
      for (let index = 0; index < details.length; index += 2) {
        let bottom = y;
        for (const [column, node] of details.slice(index, index + 2).entries()) {
          const x = margin + column * (columnWidth + 32);
          const name = block(node.label, columnWidth - 20, 14, { weight: '650' });
          const context = [dateLabel(node), node.detail, labels[node.status]].filter(Boolean).join('\n');
          const detail = block(context, columnWidth - 20, 13, { fill: color.secondary });
          const height = name.height + detail.height + 19;
          const group = target(scene, g, 'node', node.id, [node.label, context].filter(Boolean).join('，'));
          if (scene.interactive && named.has(node.id)) group.setAttribute('tabindex', '-1');
          group.append(rectangle(x, y, columnWidth, height, { fill: 'transparent' }));
          outline(scene, group, x - 2, y, columnWidth + 4, height, 6);
          const next = textBlock(group, name, x + 10, y + 3);
          textBlock(group, detail, x + 10, next);
          bottom = Math.max(bottom, y + height);
        }
        y = bottom;
      }
    }
    return { width, height: y + margin };
  }

  function drawTimeline(scene, diagram, width) {
    const nodes = cards(diagram.nodes || [], 336);
    if (!nodes.length) return { width, height: scene.top + 170 };
    const rail = width / 2;
    const start = scene.top + 38;
    const next = [start, start + 18];
    let previous = start - 48;
    for (const [index, card] of nodes.entries()) {
      const side = index % 2;
      card.x = side ? rail + 52 : rail - 52 - card.width;
      card.cy = Math.max(previous + 50, next[side] + card.height / 2);
      card.y = card.cy - card.height / 2;
      next[side] = card.y + card.height + 24;
      previous = card.cy;
    }
    const g = element('g');
    scene.svg.append(g);
    textBlock(g, block('按事件顺序排列', width / 2, 13, { fill: color.muted }), rail, scene.top, { anchor: 'middle' });
    g.append(line(rail, nodes[0].cy, rail, nodes.at(-1).cy, { stroke: color.border, 'stroke-width': 2 }));
    nodes.forEach((card, index) => {
      g.append(line(rail, card.cy, index % 2 ? card.x : card.x + card.width, card.cy, { stroke: color.border }));
      const event = drawCard(scene, g, card);
      const focus = marked(scene, card.node);
      event.append(element('circle', {
        cx: rail, cy: card.cy, r: 14, fill: focus ? color.focus : color.ink, stroke: color.paper, 'stroke-width': 2
      }));
      textBlock(event, block(String(index + 1), 30, 11, { weight: '650', fill: color.paper }),
        rail, card.cy - 9, { anchor: 'middle' });
    });
    return { width, height: Math.max(...nodes.map(card => card.y + card.height)) + margin };
  }

  function strictDay(value) {
    const raw = String(value || '').trim();
    const match = /^(\d{4})([-/.])(\d{1,2})\2(\d{1,2})$/.exec(raw);
    const parts = match ? [match[1], match[3], match[4]] : /^(\d{4})年(\d{1,2})月(\d{1,2})日?$/.exec(raw)?.slice(1);
    if (!parts) return null;
    const [year, month, day] = parts.map(Number);
    if (year < 1000 || month < 1 || month > 12 || day < 1 || day > 31) return null;
    const ms = Date.UTC(year, month - 1, day);
    const date = new Date(ms);
    return date.getUTCMonth() === month - 1 && date.getUTCDate() === day ? ms : null;
  }

  function drawPeriods(scene, diagram, width) {
    const rows = (diagram.nodes || []).map(node => {
      const from = strictDay(node.date), to = strictDay(node.end_date);
      return { node, from, to, exact: from !== null && to !== null && to >= from };
    });
    if (!rows.length) return { width, height: scene.top + 170 };
    const dated = rows.filter(row => row.exact);
    const g = element('g');
    scene.svg.append(g);
    const axisStart = margin + 292;
    const axisEnd = width - margin;
    const start = dated.length ? Math.min(...dated.map(row => row.from)) : 0;
    const end = dated.length ? Math.max(...dated.map(row => row.to)) : 0;
    const coordinate = instant => start === end ? (axisStart + axisEnd) / 2 :
      axisStart + ((instant - start) / (end - start)) * (axisEnd - axisStart);
    const day = 86400000;
    const divisions = Math.min(5, Math.round((end - start) / day));
    const ticks = Array.from({ length: divisions + 1 }, (_, index) =>
      start + (divisions ? Math.round((end - start) / day * index / divisions) * day : 0));
    const axisY = scene.top + 34;
    if (dated.length) {
      textBlock(g, block('按日历间隔绘制', 250, 13, { fill: color.muted }), margin + 13, scene.top);
      g.append(line(axisStart, axisY, axisEnd, axisY, { stroke: color.border, 'stroke-width': 2 }));
      ticks.forEach((instant, index) => {
        const x = coordinate(instant);
        const anchor = divisions === 0 ? 'middle' : index === 0 ? 'start' : index === divisions ? 'end' : 'middle';
        textBlock(g, block(new Date(instant).toISOString().slice(0, 10), 150, 12, { fill: color.secondary }),
          x, scene.top + 1, { anchor });
        g.append(line(x, axisY - 4, x, axisY + 5));
      });
    } else {
      textBlock(g, block('起止日期待核，列示现有日期', 430, 13, { fill: color.muted }), margin + 13, scene.top);
    }
    let y = axisY + 14;
    for (const [index, row] of rows.entries()) {
      const { node, from, to, exact } = row;
      const emphasis = marked(scene, node);
      const date = node.date && !node.end_date ? `起于 ${node.date}` : dateLabel(node);
      const status = labels[node.status];
      const main = block(node.label, 255, 16, { weight: '650' });
      const detail = block([node.detail, status].filter(Boolean).join(' · '), 255, 13, { fill: color.secondary });
      const dates = block(date, 255, 13, { fill: color.secondary });
      const height = 26 + main.height + detail.height + dates.height;
      const rowGroup = target(scene, g, 'node', node.id, [node.label, date, status].filter(Boolean).join('，'));
      rowGroup.append(rectangle(margin, y, width - margin * 2, height, { fill: index % 2 ? color.soft : color.paper }));
      outline(scene, rowGroup, margin - 2, y, width - margin * 2 + 4, height, 2);
      const fill = emphasis ? color.focus : undefined;
      let textY = textBlock(rowGroup, main, margin + 13, y + 10, { fill });
      textY = textBlock(rowGroup, dates, margin + 13, textY, { fill });
      textBlock(rowGroup, detail, margin + 13, textY, { fill });
      const mid = y + height / 2;
      if (exact) {
        ticks.forEach(instant => rowGroup.append(line(coordinate(instant), y, coordinate(instant), y + height, {
          stroke: color.grid, 'stroke-width': 1
        })));
        if (from === to) {
          rowGroup.append(line(coordinate(from), mid - 12, coordinate(from), mid + 12, {
            stroke: emphasis ? color.focus : color.secondary, 'stroke-width': 2.5
          }));
        } else {
          rowGroup.append(rectangle(coordinate(from), mid - 8, coordinate(to) - coordinate(from), 16, {
            fill: emphasis ? color.focus : color.secondary,
            'fill-opacity': node.status === 'uncertain' || node.status === 'disputed' ? .52 : 1
          }));
        }
      } else {
        const notice = node.date && node.end_date ? '起止日期待核对' : '起止日期不完整';
        textBlock(rowGroup, block(notice, 250, 13, { fill: color.muted }), axisStart, mid - 11);
      }
      rowGroup.append(line(margin, y + height, axisEnd, y + height, { stroke: color.grid, 'stroke-width': 1 }));
      y += height;
    }
    return { width, height: y + margin };
  }

  function drawTable(scene, diagram, width) {
    const columns = diagram.columns || [];
    if (!columns.length) return { width, height: scene.top + 170 };
    width = Math.max(width, margin * 2 + columns.length * 162);
    const full = width - margin * 2;
    const comparison = diagram.layout === 'comparison' && columns.length > 2;
    const first = comparison ? Math.min(218, full * .23) : full / columns.length;
    const rest = (full - first) / Math.max(1, columns.length - 1);
    const widths = columns.map((_, index) => index === 0 ? first : rest);
    const offsets = widths.reduce((positions, columnWidth, index) => {
      positions.push(index ? positions.at(-1) + widths[index - 1] : margin);
      return positions;
    }, []);
    const g = element('g');
    scene.svg.append(g);
    const headY = scene.top + 8;
    const heads = columns.map((column, index) => block(column.label, widths[index] - 32, 15, {
      fill: color.paper, weight: '650'
    }));
    const headHeight = Math.max(48, ...heads.map(item => item.height + 24));
    for (const [index, column] of columns.entries()) {
      const columnGroup = target(scene, g, 'column', column.id, column.label);
      columnGroup.append(rectangle(offsets[index], headY, widths[index], headHeight, { fill: color.ink }));
      if (index) columnGroup.append(line(offsets[index], headY + 10, offsets[index], headY + headHeight - 10, { stroke: '#65656a' }));
      outline(scene, columnGroup, offsets[index] + 3, headY + 3, widths[index] - 6, headHeight - 6, 3);
      textBlock(columnGroup, heads[index], offsets[index] + 16, headY + (headHeight - heads[index].height) / 2 - 1);
    }
    let y = headY + headHeight;
    for (const [index, row] of (diagram.rows || []).entries()) {
      const status = block(labels[row.status], widths[0] - 32, 12, { fill: color.secondary, weight: '600' });
      const accent = marked(scene, row);
      const cells = widths.map((cellWidth, cell) => block(row.cells?.[cell], cellWidth - 32, 15, { weight: cell === 0 ? '650' : '400' }));
      const height = Math.max(49, ...cells.map((cell, cellIndex) =>
        cell.height + 23 + (cellIndex === 0 ? status.height : 0)
      ));
      const rowGroup = target(scene, g, 'row', row.id, [`第 ${index + 1} 行`, row.cells?.find(Boolean), labels[row.status]].filter(Boolean).join('，'));
      rowGroup.append(rectangle(margin, y, full, height, { fill: index % 2 ? color.soft : color.paper }));
      if (accent) rowGroup.append(rectangle(margin, y, widths[0], height, { fill: color.focus }));
      cells.forEach((cell, cellIndex) => {
        const x = offsets[cellIndex], fill = cellIndex === 0 && accent ? color.paper : undefined;
        if (cellIndex) rowGroup.append(line(x, y, x, y + height, { stroke: color.grid, 'stroke-width': 1 }));
        const nextY = textBlock(rowGroup, cell, x + 16, y + 10, { fill });
        if (!cellIndex) textBlock(rowGroup, status, x + 16, nextY, { fill });
      });
      rowGroup.append(line(margin, y + height, margin + full, y + height, { stroke: color.grid, 'stroke-width': 1 }));
      outline(scene, rowGroup, margin - 2, y, full + 4, height, 2);
      y += height;
    }
    return { width, height: y + margin };
  }

  function setSelected(svg, selected) {
    for (const item of svg.querySelectorAll('[data-diagram-kind]')) {
      const match = item.getAttribute('data-diagram-kind') === selected?.kind &&
        (item.getAttribute('data-diagram-id') || '') === (selected?.id || '');
      item.setAttribute('aria-pressed', String(match));
      item.querySelector('[data-diagram-outline]')?.setAttribute('visibility', match ? 'visible' : 'hidden');
    }
  }

  function render(diagram, { selected, interactive = true, presentation = 'auto' } = {}) {
    const svg = element('svg', {
      role: interactive ? 'group' : 'img',
      'aria-label': diagram.title || '诉讼图稿', 'font-family': bodyFont
    });
    svg.append(element('title', {}, diagram.title || '诉讼图稿'));
    if (diagram.subtitle) svg.append(element('desc', {}, diagram.subtitle));
    const paper = rectangle(0, 0, '100%', '100%', { fill: color.paper });
    const heading = element('g');
    svg.append(paper, heading);
    const title = block(diagram.title || '未命名图稿', minimumWidth - margin * 2, 32, { font: titleFont, weight: '700' });
    const subtitle = block(diagram.subtitle, minimumWidth - margin * 2 - 68, 15, { fill: color.secondary });
    const emphasis = (diagram.nodes || []).concat(diagram.edges || [], diagram.rows || [])
      .filter(item => item.emphasis).slice(0, 2);
    const scene = {
      svg, heading, interactive, top: 59 + title.height + subtitle.height,
      emphasis: new Set(emphasis), positions: new Map()
    };
    const graph = graphLayouts.has(diagram.layout);
    const ids = new Set((diagram.nodes || []).map(node => node.id));
    const relationEdges = diagram.layout === 'network' || diagram.layout === 'tree'
      ? (diagram.edges || []).filter(edge => ids.has(edge.from) && ids.has(edge.to)) : [];
    const supportsRelations = relationEdges.length > 0;
    const effectivePresentation = supportsRelations ? graphPresentation(diagram, relationEdges, presentation) : graph ? 'connections' : '';
    const movable = graph && effectivePresentation !== 'relations';
    let bounds;
    if (effectivePresentation === 'relations') bounds = drawRelationRows(scene, diagram, relationEdges, minimumWidth);
    else if (graph) bounds = drawGraph(scene, diagram, minimumWidth);
    else if (diagram.layout === 'timeline') bounds = drawTimeline(scene, diagram, minimumWidth);
    else if (diagram.layout === 'periods') bounds = drawPeriods(scene, diagram, minimumWidth);
    else bounds = drawTable(scene, diagram, minimumWidth);
    const width = Math.ceil(bounds.width);
    const height = Math.ceil(Math.max(500, bounds.height));
    if (!diagram.nodes?.length && !diagram.columns?.length) {
      textBlock(svg, block('图稿还没有可显示的元素', 500, 15, { fill: color.muted }), width / 2, scene.top + 72, { anchor: 'middle' });
    }
    drawHeader(scene, title, subtitle, width);
    svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
    svg.setAttribute('width', width);
    svg.setAttribute('height', height);
    if (interactive) setSelected(svg, selected);
    return { svg, positions: scene.positions, movable, presentation: effectivePresentation, supportsRelations };
  }

  function serialize(diagram, { presentation = 'auto' } = {}) {
    return new XMLSerializer().serializeToString(render(diagram, { interactive: false, presentation }).svg);
  }

  window.StellaCaseVisualizationRenderer = { render, serialize, setSelected };
})();
