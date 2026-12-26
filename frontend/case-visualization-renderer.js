(() => {
  'use strict';

  const namespace = 'http://www.w3.org/2000/svg';
  const color = {
    paper: '#fff', ink: '#232325', secondary: '#4f5054', muted: '#626367',
    line: '#8b8b8f', border: '#cccdd0', grid: '#e9e9eb', soft: '#f6f6f7',
    focus: '#991b1b', focusPaper: '#f9e8e6', selection: '#365f96'
  };
  const bodyFont = '"PingFang SC", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif';
  const titleFont = '"Songti SC", "SimSun", "Noto Serif CJK SC", serif';
  const graphColors = {
    red: {stroke:'#a02c28', fill:'#f9e8e6', emphasis:'#f2cecb'}, blue: {stroke:'#315f91', fill:'#eaf1f8', emphasis:'#cddff1'},
    green: {stroke:'#367255', fill:'#eaf4ee', emphasis:'#cfe8d8'}, gold: {stroke:'#886820', fill:'#f8f2df', emphasis:'#eee2b9'},
    gray: {stroke:'#5f6268', fill:'#f0f1f2', emphasis:'#d9dce0'},
    black: {stroke:'#000000', fill:'#ffffff', emphasis:'#ededed'}
  };
  const labels = { claimed: '一方主张', disputed: '存在争议', uncertain: '待核实', manual: '人工提供',
    reported_claimed: '原标一方主张 · 待核实', reported_disputed: '原标存在争议 · 待核实',
    reported_claimed_hidden: '原标一方主张', reported_disputed_hidden: '原标存在争议' };
  const graphLayouts = new Set(['network', 'tree', 'flow']);
  const nodeTypes = Object.freeze({
    subject: '主体', event: '事件', project: '项目', object: '标的／财产',
    contract: '合同／协议', document: '文书', evidence: '证据', issue: '争点／要件',
    rule: '规则／依据', outcome: '结果', generic: '通用图元'
  });
  const partyNames = '原告|被告|第三人|案外人|上诉人|被上诉人|申请人|被申请人|申请执行人|被执行人|保全申请人|被保全人';
  const leadingPartyRole = new RegExp(
    `^(?:${partyNames})(?:[（(](?:${partyNames})[）)])?(?:、(?:${partyNames}))*(?=\\s*(?:[：:；;，,、\\n]|$))`, 'u');
  const relationshipRole = /^(?:原债权人|债权受让人|债权转让人|原出借人|出借人|借款人|债务人|保证人|实际控制人|出卖人|买受人|仲裁机构)$/u;
  const minimumWidth = 960;
  const margin = 46;
  const nonXml = /[\u0000-\u0008\u000b\u000c\u000e-\u001f\ud800-\udfff\ufffe\uffff]/gu;
  const graphemeSegmenter = typeof Intl.Segmenter === 'function' ? new Intl.Segmenter('zh', { granularity: 'grapheme' }) : null;
  let measuringContext;

  function isSourceColumn(label) {
    return /^(出处|来源|依据|材料出处|材料来源|证据来源|引用来源|证据出处|出处及页码|来源及页码|依据来源|证据及出处)$/
      .test(String(label || '').trim());
  }

  function sourceCellReferences(diagram, row, index) {
    const value = String(row.cells?.[index] || '').trim();
    const cellRefs = Object.values(row.cell_source_ids || {}).flat();
    if (!isSourceColumn(diagram.columns?.[index]?.label) ||
        !(/^p\d+(?:\s*[,，、;；]\s*p\d+)*$/i.test(value) || value === '见本行关联出处' ||
          value === '未关联出处' || (!value && (row.source_ids?.length || cellRefs.length)))) return null;
    const refs = new Set([...(row.source_ids || []), ...cellRefs]);
    return (diagram.sources || []).filter(source => refs.has(source.id)).map(source => ({
      id: source.id,
      lines: [String(source.path || '').split('/').pop(), source.locator].filter(Boolean)
    })).filter(source => source.lines.length);
  }

  function sourceCellText(diagram, row, index) {
    const sources = sourceCellReferences(diagram, row, index);
    if (sources === null) return null;
    return sources.length ? '本行关联材料\n' + sources.map(source => source.lines.join(' · ')).join('\n') : '出处待核对';
  }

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

  function emphasisFor(item) {
    const style = item.emphasis ? item.emphasis_style || 'both' : '';
    return {
      fill: style === 'fill' || style === 'both',
      border: style === 'outline' || style === 'both'
    };
  }

  function nodeEmphasisFor(node, type, layout) {
    if (layout === 'network' && type === 'subject' && !node.emphasis && !node.emphasis_override)
      return {fill:true, border:true};
    return emphasisFor(node);
  }

  function nodeTextAnchor(node) {
    return node.text_align === 'left' ? 'start' : node.text_align === 'right' ? 'end' : 'middle';
  }

  function emphasisBox(g, style, x, y, width, height, radius = 4) {
    if (!style.fill && !style.border) return;
    g.append(rectangle(x, y, width, height, {
      rx: radius, fill: style.fill ? color.focusPaper : 'none',
      stroke: style.border ? color.focus : 'none', 'stroke-width': 2.5, 'pointer-events': 'none'
    }));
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

  function nodeType(node, layout) {
    if (Object.hasOwn(nodeTypes, node.type)) return node.type;
    // Legacy graph nodes have no classification. Only use cues in their own text.
    if (layout === 'timeline') return 'event';
    if (layout !== 'network' && layout !== 'tree') return 'generic';
    const label = String(node.label || '').trim();
    const name = label.replace(/[）)》」』”]$/u, '');
    const detail = String(node.detail || '').trim();
    if (/(?:公司|事务所|人民法院|仲裁委员会|合作社|合伙企业)(?:[（(][^）)]*[）)])?$/.test(label) ||
        /^(?:原告|被告|第三人|案外人|申请人|被申请人|申请执行人|被执行人|上诉人|被上诉人|执行法院|[一二]审法院)$/.test(label) ||
        /^(?:原告|被告|第三人|申请人|被申请人|案外人)\s*[:：]/.test(detail)) return 'subject';
    if (/^(?:\d{4}年\d{1,2}月(?:\d{1,2}日)?|\d{4}[-/.]\d{1,2}[-/.]\d{1,2})/.test(label)) return 'event';
    if (/(?:项目|工程)(?:[（(][^）)]*[）)])?$/.test(label) || /^(?:案涉|涉案)(?:工程|项目)$/.test(detail)) return 'project';
    if (/(?:合同|协议)(?:\s*[（(][^）)]*)?$/.test(name)) return 'contract';
    if (/(?:判决书|裁定书|通知书|调解书|起诉状|答辩状|申请书|执行裁定)$/.test(name)) return 'document';
    if (/^(?:证据\s*[一二三四五六七八九十\d]+|付款凭证|验收单|银行流水)/.test(label)) return 'evidence';
    if (/(?:房产|设备|车辆|财产|货物|地块|写字楼|标的物)$/.test(name)) return 'object';
    if (node.date && !node.end_date) return 'event';
    return 'generic';
  }

  function typeCaption(type) {
    return type === 'generic' ? '' : nodeTypes[type];
  }

  function separateDate(node) {
    if (!node.date || node.end_date && node.end_date !== node.date) return dateLabel(node);
    const leadingDate = /^(\d{4}年\d{1,2}月\d{1,2}[日号]|\d{4}[-/.]\d{1,2}[-/.]\d{1,2}(?!\d))/.exec(node.label)?.[0];
    const day = strictDay(leadingDate);
    return day !== null && day === strictDay(node.date) ? '' : dateLabel(node);
  }

  function partyRole(detail) {
    return leadingPartyRole.exec((detail || '').trim())?.[0] || '';
  }

  function graphPartyRole(detail, layout) {
    if (layout !== 'network') return partyRole(detail);
    const clauses = (detail || '').trim().split(/[；;\n]/, 3).map(clause => clause.trim());
    const procedureRole = partyRole(detail);
    if (procedureRole && clauses[0] === procedureRole && relationshipRole.test(clauses[1])) {
      return `${procedureRole}；${clauses[1]}`;
    }
    return procedureRole || (relationshipRole.test(clauses[0]) ? clauses[0] : '');
  }

  function hasPartyContext(detail, role) {
    return (detail || '').split(/[；;\n]/).map(part => part.trim()).join('；') !== role;
  }

  function graphPartyDetail(node, type, layout) {
    const detail = (node.detail || '').trim();
    if (layout !== 'network' || type !== 'subject') return { positions: '', context: detail };
    const positions = [];
    const context = [];
    for (const line of detail.split(/\r?\n/)) {
      (/^(?:诉讼请求|答辩意见) · /.test(line) ? positions : context).push(line);
    }
    return { positions: positions.join('\n'), context: context.join('\n').trim() };
  }

  function graphMetadata(values, width) {
    const parts = values.filter(Boolean);
    const secondary = { fill: color.secondary };
    const inline = block(parts.join(' · '), width, 14, secondary);
    return parts.length < 2 || inline.lines.length <= 1 ? inline : block(parts.join('\n'), width, 14, secondary);
  }

  function networkName(name, width, size) {
    const style = { weight: '650' };
    const original = block(name, width, size, style);
    const suffix = /(?:股份有限公司|有限责任公司|有限公司|人民法院|仲裁委员会|律师事务所)$/.exec(name)?.[0];
    if (!suffix || original.lines.length < 2 || original.lines.at(-1).endsWith(suffix)) return original;
    // A line break may move the suffix as a unit while keeping the full legal name.
    const wrapped = block(name.slice(0, -suffix.length) + '\n' + suffix, width, size, style);
    return wrapped.lines.length <= original.lines.length ? wrapped : original;
  }

  function cards(nodes, width, layout, flowAnnotations) {
    return nodes.map(node => {
      const type = nodeType(node, layout);
      const compact = layout === 'network';
      const open = layout !== 'flow' && type === 'event';
      const leftPad = 17;
      const pad = layout === 'flow' && node.kind === 'decision' ? 27 : 17;
      const measure = open ? width - leftPad - 17 : width - pad * 2;
      const secondary = { fill: color.secondary };
      const { role, hint } = flowAnnotations?.get(node.id) || {};
      const shortRole = compact && type === 'subject' ? graphPartyRole(node.detail, layout) : '';
      const { positions, context } = graphPartyDetail(node, type, layout);
      const category = type === 'subject' ? shortRole : typeCaption(type);
      const status = labels[node.status];
      const parts = [
        compact ? networkName(node.label, measure, 17) : block(node.label, measure, 17, { weight: '650' }),
        compact ? graphMetadata([category !== node.label ? category.replace('；', ' · ') : '', status], measure) : block(status, measure, 14, secondary),
        block(compact ? '' : typeCaption(type), measure, 14, secondary),
        block(role, measure, 14, secondary),
        block(separateDate(node), measure, 14, secondary),
        block(compact ? positions : node.detail, measure, 14, secondary),
        block(hint, measure, 14, secondary)
      ].filter(part => part.height);
      const contentHeight = parts.reduce((sum, part) => sum + part.height, 0) + 3 * Math.max(0, parts.length - 1);
      const height = compact ? Math.max(62, 22 + contentHeight) : Math.max(74, 26 + contentHeight);
      return { node, type, open, leftPad, width, height, contentHeight, parts, role, hint,
        noteDetail: compact && hasPartyContext(context, shortRole) ? context : '' };
    });
  }

  function nodeShape(g, type, x, y, width, height, layout, kind, style, node = {}) {
    const fill = base => style.fill ? color.focusPaper : base;
    const stroke = base => style.border ? color.focus : base;
    const attrs = {
      fill: fill(color.paper),
      stroke: stroke(color.border),
      'stroke-width': style.border ? 2.5 : 1.25
    };
    const detailStroke = color.line;
    const right = x + width, bottom = y + height;
    if (layout === 'network') {
      const palette = graphColors[node.color];
      const radius = node.shape === 'rectangle' ? 0 : node.shape === 'pill' ? Math.min(height / 2, 40) : 8;
      g.append(rectangle(x, y, width, height, {
        rx: radius, ...attrs,
        fill: palette ? (style.fill ? palette.emphasis : palette.fill) : attrs.fill, stroke: palette?.stroke || attrs.stroke
      }));
    } else if (layout === 'flow' && kind === 'decision') {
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
    } else if (layout === 'flow') {
      g.append(rectangle(x, y, width, height, { rx: kind === 'terminal' ? Math.min(height / 2, 40) : 8,
        ...attrs, fill: fill(kind === 'terminal' ? color.soft : color.paper) }));
    } else if (type === 'event') {
      g.append(rectangle(x, y, width, height, { fill: 'transparent' }));
      emphasisBox(g, style, x, y, width, height);
    } else if (type === 'project' || type === 'object') {
      g.append(rectangle(x, y, width, height, { fill: color.paper }));
      emphasisBox(g, style, x, y, width, height, 1);
      const side = 8;
      g.append(element('path', {
        d: `M ${x + side} ${y} H ${x} V ${bottom} H ${x + side} M ${right - side} ${y} H ${right} V ${bottom} H ${right - side}`,
        fill: 'none', stroke: detailStroke, 'stroke-width': 1.4
      }));
    } else if (type === 'contract' || type === 'document' || type === 'evidence') {
      const fold = 14;
      g.append(element('path', {
        d: `M ${x} ${y} H ${right - fold} L ${right} ${y + fold} V ${bottom} H ${x} Z`, ...attrs
      }));
      g.append(element('path', {
        d: `M ${right - fold} ${y} V ${y + fold} H ${right}`,
        fill: 'none', stroke: detailStroke, 'stroke-width': 1
      }));
    } else if (type === 'rule' || type === 'issue' || type === 'outcome') {
      g.append(rectangle(x, y, width, height, { fill: color.soft }));
      emphasisBox(g, style, x, y, width, height, 1);
      g.append(type === 'issue'
        ? line(x, y, x, bottom, { stroke: detailStroke, 'stroke-width': 2 })
        : line(x, type === 'rule' ? y : bottom, right, type === 'rule' ? y : bottom, { stroke: detailStroke, 'stroke-width': 2 }));
    } else {
      const subject = type === 'subject';
      g.append(rectangle(x, y, width, height, {
        rx: subject ? 8 : 3, ...attrs,
        fill: fill(subject && layout !== 'network' ? color.soft : color.paper),
        stroke: stroke(subject && layout !== 'network' ? color.line : color.border)
      }));
    }
  }

  function drawCard(scene, parent, card, layout) {
    const { node, type, open, leftPad, x, y, width, height, role, hint } = card;
    const shapeText = role || (layout === 'flow' && node.kind === 'terminal' ? '起止节点' : '');
    const accessibility = [node.label, labels[node.status], typeCaption(type), shapeText,
      dateLabel(node), node.detail, hint, node.emphasis ? '重点' : ''];
    const g = target(scene, parent, 'node', node.id, accessibility.filter(Boolean).join('，'));
    g.setAttribute('data-node-type', type);
    nodeShape(g, type, x, y, width, height, layout, node.kind, nodeEmphasisFor(node, type, layout), node);
    outline(scene, g, x - 4, y - 4, width + 8, height + 8, 13);
    let baseline = y + (height - card.contentHeight) / 2;
    const anchor = layout === 'network' ? nodeTextAnchor(node) : open ? 'start' : 'middle';
    const textX = anchor === 'start' ? x + leftPad : anchor === 'end' ? x + width - leftPad : x + width / 2;
    for (const part of card.parts) {
      baseline = textBlock(g, part, textX, baseline, { anchor }) + 3;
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
    const columns = cards.length === 4 && cards.every(isPartyCard) ? 2 : Math.min(3, cards.length);
    const gap = 180;
    const cardWidth = cards[0].width;
    width = Math.max(width, columns * cardWidth + (columns - 1) * gap + margin * 2);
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

  function isPartyCard(card) {
    return card.type === 'subject' || (card.type === 'generic' && Boolean(partyRole(card.node.detail)));
  }

  function relationshipSpine(cards, edges, neighbors) {
    const subjects = new Map(cards.filter(isPartyCard).map(card => [card.node.id, card]));
    const pairs = new Map();
    for (const edge of edges) {
      const { from, to } = edge;
      if (from === to || !subjects.has(from) || !subjects.has(to)) continue;
      const key = JSON.stringify([from, to].sort());
      if (!pairs.has(key)) {
        pairs.set(key, { cards: [subjects.get(from), subjects.get(to)], links: 0,
          degree: neighbors.get(from).size + neighbors.get(to).size });
      }
      pairs.get(key).links += edge._groupIds?.length || 1;
    }
    const keyFor = pair => pair.cards.map(card => card.node.label).sort().join('\u0000');
    const strongest = [...pairs.values()].sort((a, b) => b.links - a.links || b.degree - a.degree ||
      keyFor(a).localeCompare(keyFor(b)))[0]?.cards;
    if (strongest) {
      const ordered = [...strongest].sort((a, b) => a.node.label.localeCompare(b.node.label));
      const [left, right] = ordered.map(card => card.node.id);
      const net = edges.reduce((sum, edge) => {
        if (edge.direction === 'none' || edge.direction === 'both') return sum;
        const weight = edge._groupIds?.length || 1;
        if (edge.from === left && edge.to === right) return sum + weight;
        if (edge.from === right && edge.to === left) return sum - weight;
        return sum;
      }, 0);
      return net < 0 ? ordered.reverse() : ordered;
    }
    const parties = [...subjects.values()].sort((a, b) => neighbors.get(b.node.id).size - neighbors.get(a.node.id).size ||
      a.node.label.localeCompare(b.node.label));
    return parties.length >= 2 ? parties.slice(0, 2) : null;
  }

  function placeRelationshipRows(rows, columns, width, top) {
    const cardWidth = rows[0].find(Boolean).width;
    const columnGap = columns === 2 ? 280 : 160;
    const span = columns * cardWidth + (columns - 1) * columnGap;
    width = Math.max(width, span + margin * 2);
    let y = top;
    for (const row of rows) {
      const height = Math.max(...row.filter(Boolean).map(card => card.height));
      row.forEach((card, index) => {
        if (!card) return;
        card.x = (width - span) / 2 + index * (cardWidth + columnGap);
        card.y = y + (height - card.height) / 2;
      });
      y += height + 110;
    }
    return width;
  }

  function placeRelationshipSpine(cards, spine, neighbors, width, top) {
    const placement = new Map(spine.map((card, index) => [card.node.id, { x: index * 2, y: 0 }]));
    const rows = new Map([[0, [spine[0], null, spine[1]]]]);
    const bounds = ({ x, y }) => ({ left: x - .38, right: x + .38, top: y - .34, bottom: y + .34 });
    const regularParties = cards.filter(isPartyCard).length <= 4;
    let pending = cards.filter(card => !placement.has(card.node.id));
    while (pending.length) {
      const candidates = pending.map(card => {
        const links = neighbors.get(card.node.id);
        return { card, attached: [...links].map(id => placement.get(id)).filter(Boolean), degree: links.size };
      });
      // Prioritize shared endpoints and other parties so branch nodes can be placed around them.
      const { card, attached } = candidates.sort((a, b) => Number(isPartyCard(b.card)) - Number(isPartyCard(a.card)) ||
        Number(['object', 'project'].includes(b.card.type) && b.attached.length > 0) -
          Number(['object', 'project'].includes(a.card.type) && a.attached.length > 0) ||
        b.attached.length - a.attached.length || b.degree - a.degree || a.card.node.label.localeCompare(b.card.node.label))[0];
      const occupied = [...placement.values()];
      const connections = [...placement].flatMap(([id, point]) => [...neighbors.get(id)]
        .filter(other => other > id && placement.has(other)).map(other => [point, placement.get(other)]));
      const otherPartyRow = regularParties && isPartyCard(card) ?
        [...placement].find(([id, point]) => point.y !== 0 && isPartyCard(cards.find(item => item.node.id === id)))?.[1].y : undefined;
      const first = Math.min(1, otherPartyRow ?? 1);
      const last = Math.max(Math.max(...rows.keys()) + 1, otherPartyRow ?? 1);
      let best;
      for (let y = first; y <= last; y++) {
        if (y === 0) continue; // Keep the direct relationship between the two main parties clear.
        for (let x = 0; x < 3; x++) {
          if (rows.get(y)?.[x]) continue;
          if (regularParties && isPartyCard(card)) {
            // Align the third party under a corner; the fourth completes that row.
            if (x === 1) continue;
            if (otherPartyRow !== undefined && y !== otherPartyRow) continue;
          }
          const point = { x, y };
          let cost = Math.abs(y) * .3;
          if (['object', 'project'].includes(card.type) && x !== 1) cost += 2;
          // Supporting requests, outcomes and documents read after the facts
          // they concern, not above the main parties or across their row.
          if (['issue', 'document', 'outcome'].includes(card.type) && attached.some(other => y <= other.y)) cost += 2;
          if (['document', 'outcome'].includes(card.type)) {
            const relatedParty = [...neighbors.get(card.node.id)].map(id => cards.find(item => item.node.id === id))
              .find(item => item && isPartyCard(item) && placement.has(item.node.id));
            if (relatedParty && x !== placement.get(relatedParty.node.id).x) cost += .75;
          }
          for (const neighbor of attached) {
            cost += Math.hypot((x - neighbor.x) * 1.35, y - neighbor.y);
            cost += occupied.filter(other => other !== neighbor && !segmentClearsBox(point, neighbor, bounds(other))).length * 3;
          }
          cost += connections.filter(([a, b]) => !segmentClearsBox(a, b, bounds(point))).length * 3;
          if (!best || cost < best.cost) best = { point, cost };
        }
      }
      const { point } = best;
      if (!rows.has(point.y)) rows.set(point.y, []);
      rows.get(point.y)[point.x] = card;
      placement.set(card.node.id, point);
      pending = pending.filter(other => other !== card);
    }
    return placeRelationshipRows([...rows].sort(([a], [b]) => a - b).map(([, row]) => row), 3, width, top);
  }

  function placeDirectedPartyChain(cards, edges, width, top) {
    if (cards.length < 3 || cards.length > 6 || !cards.every(isPartyCard)) return null;
    if (edges.some(edge => edge.from === edge.to || edge.direction && edge.direction !== 'forward')) return null;
    const following = new Map(cards.map(card => [card.node.id, new Set()]));
    const incoming = new Map(cards.map(card => [card.node.id, new Set()]));
    for (const { from, to } of edges) {
      following.get(from).add(to);
      incoming.get(to).add(from);
    }
    const roots = cards.filter(card => !incoming.get(card.node.id).size);
    if (roots.length !== 1) return null;
    const levels = [];
    let rank = roots;
    while (rank.length) {
      levels.push(rank);
      for (const card of rank) {
        for (const other of following.get(card.node.id)) incoming.get(other).delete(card.node.id);
        incoming.delete(card.node.id);
      }
      rank = cards.filter(card => incoming.get(card.node.id)?.size === 0);
    }
    if (incoming.size || levels.length !== 3 || levels[1].length !== 1) return null;
    const columnGap = 320;
    const rowGap = 72;
    const span = 3 * cards[0].width + 2 * columnGap;
    width = Math.max(width, span + margin * 2);
    const heights = levels.map(level => level.reduce((height, card) => height + card.height, (level.length - 1) * rowGap));
    const hasBypass = edges.some(edge => edge.from === roots[0].node.id && levels[2].some(card => card.node.id === edge.to));
    const chainTop = top + (hasBypass ? 88 : 26);
    const center = chainTop + Math.max(...heights) / 2;
    for (const [column, level] of levels.entries()) {
      let y = center - heights[column] / 2;
      for (const card of level) {
        card.x = (width - span) / 2 + column * (card.width + columnGap);
        card.y = y;
        card.chainColumn = column;
        card.chainTop = chainTop;
        y += card.height + rowGap;
      }
    }
    return width;
  }

  function relationshipNetwork(cards, edges, width, top) {
    const byId = new Map(cards.map(card => [card.node.id, card]));
    const neighbors = new Map(cards.map(card => [card.node.id, new Set()]));
    for (const { from, to } of edges) {
      if (from === to) continue;
      neighbors.get(from).add(to);
      neighbors.get(to).add(from);
    }
    const groups = [];
    const isolated = [];
    const seen = new Set();
    let y = top;
    for (const { node } of cards) {
      if (seen.has(node.id)) continue;
      if (!neighbors.get(node.id).size) {
        isolated.push(byId.get(node.id));
        continue;
      }
      const component = [node.id];
      seen.add(node.id);
      for (const id of component) {
        for (const linked of neighbors.get(id)) {
          if (seen.has(linked)) continue;
          seen.add(linked);
          component.push(linked);
        }
      }
      const connected = component.map(id => byId.get(id));
      const members = new Set(component);
      const links = edges.filter(edge => members.has(edge.from) && members.has(edge.to));
      const leaves = component.filter(id => neighbors.get(id).size === 1);
      const chain = leaves.length === 2 && component.every(id => neighbors.get(id).size <= 2);
      const spine = relationshipSpine(connected, links, neighbors);
      // Put the main relationship on the clear center row before placing its
      // surrounding facts, including triangles with a direct bypass edge.
      let groupWidth = spine && (!chain || connected.some(card => !isPartyCard(card)))
        ? placeRelationshipSpine(connected, spine, neighbors, width, y) : null;
      groupWidth ||= placeDirectedPartyChain(connected, links, width, y);
      if (!groupWidth && chain) {
        const ordered = [];
        let previous;
        let id = leaves.find(leaf => !links.some(edge => edge.from !== leaf && edge.to === leaf)) || leaves[0];
        while (id) {
          ordered.push(byId.get(id));
          const next = [...neighbors.get(id)].find(linked => linked !== previous);
          previous = id;
          id = next;
        }
        const columns = Math.min(3, ordered.length);
        const rows = [];
        for (let start = 0; start < ordered.length; start += columns) {
          const row = ordered.slice(start, start + columns);
          if (rows.length % 2) {
            row.length = columns;
            row.reverse();
          }
          rows.push(row);
        }
        groupWidth = placeRelationshipRows(rows, columns, width, y);
      } else if (!groupWidth) {
        groupWidth = spine ? placeRelationshipSpine(connected, spine, neighbors, width, y) : network(connected, links, width, y);
      }
      groups.push({ cards: connected, width: groupWidth });
      y = Math.max(...connected.map(card => card.y + card.height)) + 120;
    }
    if (isolated.length) groups.push({ cards: isolated, width: network(isolated, [], width, y) });
    width = Math.max(width, ...groups.map(group => group.width));
    for (const group of groups) {
      for (const card of group.cards) card.x += (width - group.width) / 2;
    }
    return width;
  }

  function segmentClearsBox(a, b, { left, right, top, bottom }) {
    if (Math.max(a.x, b.x) <= left || Math.min(a.x, b.x) >= right ||
        Math.max(a.y, b.y) <= top || Math.min(a.y, b.y) >= bottom) return true;
    let entry = 0, exit = 1;
    for (const [start, change, low, high] of [[a.x, b.x - a.x, left, right], [a.y, b.y - a.y, top, bottom]]) {
      if (!change) continue;
      const first = (low - start) / change, last = (high - start) / change;
      entry = Math.max(entry, Math.min(first, last));
      exit = Math.min(exit, Math.max(first, last));
      if (entry >= exit) return true;
    }
    return false;
  }

  function clearSegment(a, b, obstacle) {
    const pad = 7;
    return segmentClearsBox(a, b, { left: obstacle.x - pad, right: obstacle.x + obstacle.width + pad,
      top: obstacle.y - pad, bottom: obstacle.y + obstacle.height + pad });
  }

  function cardCenter(card) {
    return { x: card.x + card.width / 2, y: card.y + card.height / 2 };
  }

  function horizontalLink(dx, dy, layout) {
    return Math.abs(dy) < 44 || layout === 'network' && Math.abs(dx) > Math.abs(dy) * 1.25;
  }

  function straightLink(from, to, offset) {
    const a = cardCenter(from), b = cardCenter(to);
    const length = Math.hypot(b.x - a.x, b.y - a.y);
    if (!length) return null;
    const dx = (b.x - a.x) / length, dy = (b.y - a.y) / length;
    const shiftX = -dy * offset, shiftY = dx * offset;
    const distanceToBorder = (card, x, y) => Math.min(
      x ? (Math.sign(x) * card.width / 2 - shiftX) / x : Infinity,
      y ? (Math.sign(y) * card.height / 2 - shiftY) / y : Infinity
    );
    const start = distanceToBorder(from, dx, dy);
    const finish = distanceToBorder(to, -dx, -dy) + 4;
    if (start + finish + 8 >= length) return null;
    return [{ x: a.x + shiftX + dx * start, y: a.y + shiftY + dy * start },
      { x: b.x + shiftX - dx * finish, y: b.y + shiftY - dy * finish }];
  }

  function edgeRoute(from, to, cards, layout, offset, top, available = () => true, routed = []) {
    const a = cardCenter(from), b = cardCenter(to);
    if (from === to) {
      const rise = Math.max(24, 32 + offset);
      const apex = Math.max(top - 6, to.y - rise);
      const right = to.x + to.width + rise;
      return [{ x: to.x + to.width, y: a.y }, { x: right, y: a.y }, { x: right, y: apex },
        { x: a.x, y: apex }, { x: a.x, y: to.y - 4 }];
    }

    const dx = b.x - a.x, dy = b.y - a.y;
    const horizontal = horizontalLink(dx, dy, layout);
    const directions = horizontal ? [true, false] : [false, true];
    const blockers = cards.filter(card => card !== from && card !== to);
    const goesClear = points => available(points) && blockers.every(card =>
      points.slice(1).every((point, index) => clearSegment(points[index], point, card))
    );
    if (layout === 'network') {
      const straight = [];
      for (const sideToSide of directions) {
        const axis = sideToSide ? 'x' : 'y', across = sideToSide ? 'y' : 'x';
        const size = sideToSide ? 'height' : 'width', alongSize = sideToSide ? 'width' : 'height';
        const sign = Math.sign(b[axis] - a[axis]);
        const low = Math.max(from[across], to[across]) + 12;
        const high = Math.min(from[across] + from[size], to[across] + to[size]) - 12;
        if (!sign || low > high) continue;
        const common = Math.max(low, Math.min(high, (low + high) / 2 + offset));
        const start = {...a, [axis]: a[axis] + sign * from[alongSize] / 2, [across]: common};
        const end = {...b, [axis]: b[axis] - sign * (to[alongSize] / 2 + 4), [across]: common};
        if ((end[axis] - start[axis]) * sign > 8 && goesClear([start, end])) straight.push([start, end]);
      }
      if (straight.length) return straight[0];
    }
    // A single elbow is simpler than routing between matching sides with two bends.
    // Only use facing sides and verify that neither leg cuts through an endpoint.
    if (layout === 'network' && dx && dy) {
      const sx = Math.sign(dx), sy = Math.sign(dy);
      const xOffset = Math.max(-Math.min(from.width, to.width) / 2 + 17,
        Math.min(Math.min(from.width, to.width) / 2 - 17, offset));
      const yOffset = Math.max(-Math.min(from.height, to.height) / 2 + 12,
        Math.min(Math.min(from.height, to.height) / 2 - 12, offset));
      const oneBend = [
        [{x: a.x + sx * from.width / 2, y: a.y + yOffset},
          {x: b.x + xOffset, y: a.y + yOffset}, {x: b.x + xOffset, y: b.y - sy * (to.height / 2 + 4)}],
        [{x: a.x + xOffset, y: a.y + sy * from.height / 2},
          {x: a.x + xOffset, y: b.y + yOffset}, {x: b.x - sx * (to.width / 2 + 4), y: b.y + yOffset}],
      ];
      const inside = card => ({left: card.x + 1, right: card.x + card.width - 1,
        top: card.y + 1, bottom: card.y + card.height - 1});
      const simple = oneBend.filter(points => points.slice(1).every((point, index) =>
        Math.hypot(point.x - points[index].x, point.y - points[index].y) >= 22) && goesClear(points) && [from, to].every(card =>
        points.slice(1).every((point, index) => segmentClearsBox(points[index], point, inside(card)))))
        .sort((p, q) => p.slice(1).reduce((sum, point, i) => sum + Math.hypot(point.x - p[i].x, point.y - p[i].y), 0) -
          q.slice(1).reduce((sum, point, i) => sum + Math.hypot(point.x - q[i].x, point.y - q[i].y), 0));
      if (simple.length) return simple[0];
    }
    const ports = [];
    let preferred;
    for (const sideToSide of directions) {
      const start = { ...a }, end = { ...b };
      const sign = (sideToSide ? dx : dy) < 0 ? -1 : 1;
      const axis = sideToSide ? 'x' : 'y';
      const across = sideToSide ? 'y' : 'x';
      const limit = sideToSide ? Math.min(from.height, to.height) / 3 : from.width / 2 - 17;
      const clamped = Math.max(-limit, Math.min(limit, offset));
      const sizeAcross = sideToSide ? 'height' : 'width';
      const overlapStart = Math.max(from[across], to[across]) + 12;
      const overlapEnd = Math.min(from[across] + from[sizeAcross], to[across] + to[sizeAcross]) - 12;
      if (overlapStart <= overlapEnd) {
        const shared = Math.max(overlapStart, Math.min(overlapEnd, (overlapStart + overlapEnd) / 2 + clamped));
        start[across] = shared;
        end[across] = shared;
      } else {
        start[across] += clamped;
        end[across] += clamped;
      }
      if (sideToSide) {
        start.x += sign * from.width / 2;
        end.x -= sign * (to.width / 2 + 4);
      } else {
        start.y += sign * from.height / 2;
        end.y -= sign * (to.height / 2 + 4);
      }
      if (layout === 'network' && (end[axis] - start[axis]) * sign <= 8) continue;
      ports.push({ start, end, axis, sign });
      const middle = (start[axis] + end[axis]) / 2;
      const minimum = Math.min(start[axis], end[axis]);
      const maximum = Math.max(start[axis], end[axis]);
      const trials = [middle, (minimum + middle) / 2, (maximum + middle) / 2,
        ...routed.flatMap(({a, b}) => [a[axis] - 24, a[axis] + 24, b[axis] - 24, b[axis] + 24])
          .filter(value => value > minimum + 8 && value < maximum - 8)];
      for (const stop of trials) {
        const points = [start, { ...start, [axis]: stop }, { ...end, [axis]: stop }, end];
        preferred ||= points;
        if (layout === 'network' && Math.abs(end[across] - start[across]) > 0 &&
            Math.abs(end[across] - start[across]) < 22) continue;
        if (goesClear(points)) return points;
      }
    }

    for (const { start, end, axis, sign } of ports) {
      const across = axis === 'x' ? 'y' : 'x';
      const exit = layout === 'network' ? Math.min(26, Math.abs(end[axis] - start[axis]) / 3) : 19;
      if (layout === 'network' && exit < 22) continue;
      const first = { ...start, [axis]: start[axis] + sign * exit };
      const last = { ...end, [axis]: end[axis] - sign * exit };
      const midpoint = (start[across] + end[across]) / 2;
      const size = across === 'y' ? 'height' : 'width';
      const limit = across === 'y' ? top - 6 : 13;
      const lanes = [...new Set([
        ...blockers.flatMap(card => [card[across] - 22, card[across] + card[size] + 22]),
        ...routed.flatMap(({a, b}) => [a[across] - 24, a[across] + 24, b[across] - 24, b[across] + 24]),
        Math.min(...cards.map(card => card[across])) - 30,
        Math.max(...cards.map(card => card[across] + card[size])) + 30,
      ])]
        .filter(value => value >= limit)
        .sort((a, b) => Math.abs(a - midpoint) - Math.abs(b - midpoint));
      for (const stop of lanes) {
        const route = [start, first, { ...first, [across]: stop }, { ...last, [across]: stop }, last, end];
        if (layout === 'network' && route.slice(1).some((point, index) => {
          const length = Math.hypot(point.x - route[index].x, point.y - route[index].y);
          return length > 0 && length < 22;
        })) continue;
        if (goesClear(route)) return route;
      }
    }
    if (layout === 'network') {
      // If all facing ports are busy, reserve a separate outer lane instead of
      // squeezing another path alongside them or dropping the relationship.
      for (const vertical of [true, false]) for (const sign of [-1, 1]) {
        const axis = vertical ? 'y' : 'x', across = vertical ? 'x' : 'y';
        const alongSize = vertical ? 'height' : 'width', acrossSize = vertical ? 'width' : 'height';
        const maxOffset = Math.min(from[acrossSize], to[acrossSize]) / 2 - 17;
        const shift = Math.max(-maxOffset, Math.min(maxOffset, offset));
        const start = {...a, [axis]: a[axis] + sign * from[alongSize] / 2, [across]: a[across] + shift};
        const end = {...b, [axis]: b[axis] + sign * (to[alongSize] / 2 + 4), [across]: b[across] + shift};
        for (const clearance of [36, 60, 84]) {
          const lane = sign < 0 ? Math.min(from[axis], to[axis]) - clearance :
            Math.max(from[axis] + from[alongSize], to[axis] + to[alongSize]) + clearance;
          if (lane < (vertical ? top - 6 : 13)) continue;
          const route = [start, {...start, [axis]: lane}, {...end, [axis]: lane}, end];
          if (route.slice(1).every((point, i) => Math.hypot(point.x-route[i].x, point.y-route[i].y) >= 22) &&
              goesClear(route)) return route;
        }
      }
    }
    return layout === 'network' ? null : preferred;
  }

  function sharesConnector(points, routed, from, to, lookup) {
    // Avoid both crossings and shared segments: either can imply a false junction.
    return points.slice(1).some((end, index) => {
      const start = points[index];
      const length = Math.hypot(end.x - start.x, end.y - start.y);
      if (length < 1e-7) return false;
      const dx = (end.x - start.x) / length, dy = (end.y - start.y) / length;
      const perpendicular = point => (point.x - start.x) * dy - (point.y - start.y) * dx;
      const along = point => (point.x - start.x) * dx + (point.y - start.y) * dy;
      return routed.some(({ a, b, endpoints }) => {
        const ex = b.x - a.x, ey = b.y - a.y;
        if (Math.hypot(ex, ey) < 1e-7) return false;
        const denominator = (end.x - start.x) * ey - (end.y - start.y) * ex;
        if (Math.abs(denominator) > 1e-7) {
          const ax = a.x - start.x, ay = a.y - start.y;
          const t = (ax * ey - ay * ex) / denominator;
          const u = (ax * (end.y - start.y) - ay * (end.x - start.x)) / denominator;
          // Include touches at a bend or endpoint: they otherwise look like
          // a junction even when the two facts are unrelated.
          return t >= -1e-7 && t <= 1 + 1e-7 && u >= -1e-7 && u <= 1 + 1e-7;
        }
        // Keep long parallel runs visibly distinct, including near-coincident lanes.
        if (Math.abs(perpendicular(a)) >= 18 || Math.abs(perpendicular(b)) >= 18) return false;
        const first = along(a), last = along(b);
        const low = Math.max(0, Math.min(first, last)), high = Math.min(length, Math.max(first, last));
        if (high < low - 1e-7) return false;
        // Collinear contact, even a short overlap or a shared endpoint, must
        // not be mistaken for a connected relationship.
        if (Math.abs(perpendicular(a)) < 1e-7 && Math.abs(perpendicular(b)) < 1e-7) return true;
        if (high - low <= 8) return false;
        // Short port approaches at a common node may be close, but never merge.
        if (Math.abs(perpendicular(a)) >= 1.5 && endpoints) {
          const common = [from.node.id, to.node.id].filter(id => endpoints.includes(id));
          if (common.some(id => {
            const card = lookup.get(id), pad = 26;
            const inside = point => point.x >= card.x - pad && point.x <= card.x + card.width + pad &&
              point.y >= card.y - pad && point.y <= card.y + card.height + pad;
            return inside({x:start.x + dx * low, y:start.y + dy * low}) &&
              inside({x:start.x + dx * high, y:start.y + dy * high});
          })) return false;
        }
        return true;
      });
    });
  }

  function connectorPath(points, rounded) {
    const route = points.filter((point, index) => index === 0 || point.x !== points[index - 1].x || point.y !== points[index - 1].y);
    let data = `M ${route[0].x} ${route[0].y}`;
    if (!rounded) return { data: data + route.slice(1).map(point => ` L ${point.x} ${point.y}`).join(''), route };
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

  function labelPlacement(item, segments, cards, occupied, index, scene, width, otherLines, direct) {
    const textWidth = item.extent;
    const conflicts = (a, b) => a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;
    const blockers = cards.map(card => ({
      left: card.x + (card.open ? card.leftPad - 7 : -5), right: card.x + card.width + 5,
      top: card.y - 5, bottom: card.y + card.height + 5
    })).concat(occupied);
    const preferredFraction = index < 0 ? .35 : index > 0 ? .65 : .5;
    const fractions = [...new Set([preferredFraction, .5, .28, .72, .12, .88,
      ...(direct ? Array.from({length: 19}, (_, i) => (i + 1) / 20) : [])])];
    let best;
    for (const { a, b, length } of segments) {
      const dx = b.x - a.x, dy = b.y - a.y;
      const vertical = Math.abs(dx) < Math.abs(dy) * .45;
      if (direct) {
        // Center each caption on its own straight segment. Avoid other captions,
        // cards, and other connectors; the connector underneath is intentional.
        if (length < (vertical ? item.height : textWidth) + 12) continue;
        for (const fraction of fractions) {
          const cx = a.x + dx * fraction, cy = a.y + dy * fraction;
          const box = { left: cx - textWidth / 2 - 4, right: cx + textWidth / 2 + 4,
            top: cy - item.height / 2, bottom: cy + item.height / 2 };
          const crosses = blockers.filter(obstacle => conflicts(box, obstacle)).length +
            otherLines.filter(line => !(line.a === a && line.b === b) && !segmentClearsBox(line.a, line.b, box)).length;
          const outside = box.left < 8 || box.right > width - 8 || box.top < scene.top - 6;
          const score = crosses * 1000 + (outside ? 500 : 0) - Math.min(length, 85) + Math.abs(fraction - preferredFraction) * 27;
          if (!best || score < best.score) best = { x: cx, y: box.top, anchor: 'middle', box, score, fits: !crosses && !outside };
        }
        continue;
      }
      const gap = vertical ? Math.min(24, Math.abs(dx / dy) * item.height / 2) :
        Math.min(36, Math.abs(dy / dx) * textWidth / 2);
      for (const fraction of fractions) {
        const position = (vertical ? dy : dx) < 0 ? 1 - fraction : fraction;
        const cx = a.x + dx * position, cy = a.y + dy * position;
        for (const alternative of [false, true]) {
          for (const nudge of direct ? [0, 10, 22] : [0]) {
            const anchor = vertical ? (alternative ? 'end' : 'start') : 'middle';
            const x = cx + (vertical ? (alternative ? -1 : 1) * (8 + gap + nudge) : 0);
            const y = cy + (vertical ? -item.height / 2 : alternative ? 6 + gap + nudge : -item.height - 6 - gap - nudge);
            const left = x - (anchor === 'middle' ? textWidth / 2 : anchor === 'end' ? textWidth : 0);
            const box = { left: left - 3, right: left + textWidth + 3, top: y + 1, bottom: y + item.height };
            const crosses = blockers.filter(obstacle => conflicts(box, obstacle)).length +
              otherLines.filter(line => !segmentClearsBox(line.a, line.b, box)).length;
            const outside = box.left < 8 || box.right > width - 8 || box.top < scene.top - 6;
            const preferAlternative = vertical && index < 0;
            const score = crosses * 1000 + (outside ? 500 : 0) - Math.min(length, 85) + nudge +
              Math.abs(fraction - preferredFraction) * 27 + (alternative === preferAlternative ? 0 : 3);
            if (!best || score < best.score) best = { x, y, anchor, box, score, fits: !crosses && !outside };
          }
        }
      }
    }
    return best;
  }

  function arrowHead(tip, before, fill) {
    const length = Math.hypot(tip.x - before.x, tip.y - before.y);
    const dx = (tip.x - before.x) / length, dy = (tip.y - before.y) / length;
    const base = { x: tip.x - dx * 9, y: tip.y - dy * 9 };
    return element('path', {
      d: `M ${tip.x} ${tip.y} L ${base.x - dy * 4} ${base.y + dx * 4} L ${base.x + dy * 4} ${base.y - dx * 4} Z`,
      fill
    });
  }

  function edgeDirection(from, to, direction) {
    if (direction === 'both') return `${from} 与 ${to}（双向）`;
    return `${from}${direction === 'none' ? ' 与 ' : ' 至 '}${to}`;
  }

  // Group only presentation-equivalent facts; each saved edge remains separate.
  function networkEdgeCategory(edge) {
    const label = edge.label || '';
    if (!label || /[\n\r]|未|不|尚|应|将|请求|主张|争议|否认|拒绝|约定|承诺|如果|待|拟|可能|合计|总计|剩余|返还|退款|逾期|条件|但|除非/.test(label)) return '';
    if (/^(?:签订|签署)(?:《[^》]+》|[\u4e00-\u9fff\d]*(?:合同|协议|认购书))[\u4e00-\u9fff\d]*$/.test(label)) return 'contract';
    if (/^(?:已)?支付(?:购房款|价款|款项|工程款|货款|租金|首付款|尾款|第[一二三四五六七八九十\d]+期款)[\u4e00-\u9fff\d.,，元万元￥¥]*$/.test(label)) return 'payment';
    return '';
  }

  function groupNetworkEdges(edges, lookup) {
    const output = [], groups = new Map();
    for (const edge of edges) {
      const category = networkEdgeCategory(edge);
      const from = lookup.get(edge.from), to = lookup.get(edge.to);
      if (!category || !from || !to || from.type !== 'subject' || to.type !== 'subject' ||
          edge.from === edge.to || (edge.direction && edge.direction !== 'forward')) {
        output.push(edge); continue;
      }
      const key = JSON.stringify([edge.from, edge.to, category, edge._originalStatus || edge.status, edge.reported_status || '',
        edge.color || '', Boolean(edge.emphasis), edge.emphasis_style || '']);
      const previous = groups.get(key);
      if (previous && previous._groupIds.length < 3 && previous.label.length + edge.label.length + 1 <= 55) {
        previous.label += '\n' + edge.label;
        previous._groupLabels.push(edge.label);
        previous._groupIds.push(edge.id);
      } else {
        const display = {...edge, _groupIds:[edge.id], _groupLabels:[edge.label]};
        output.push(display); groups.set(key, display);
      }
    }
    for (const edge of output) if (edge._groupIds?.length > 1) {
      const status = labels[edge.status];
      edge.label = edge._groupLabels.map(label => [label, status].filter(Boolean).join(' · ')).join('\n');
    }
    return output;
  }

  function markEdgeGroup(scene, element, edge) {
    if (scene.interactive && edge._groupIds?.length > 1)
      element.setAttribute('data-diagram-edge-group', JSON.stringify(edge._groupIds));
  }

  function compactEdgeCaption(edge, from, to, direction) {
    // Only replace a literal repetition of the two endpoint names. The arrow
    // and the visible endpoint cards retain the same speaker and recipient.
    if (direction !== 'forward' || edge._groupIds?.length > 1 || !from || !to || from === to ||
        /[\r\n]/.test(edge.label || '')) return '';
    for (const [joiner, short] of [['向', '向对方'], ['与', '与对方']]) {
      const prefix = from + joiner + to;
      if (edge.label.startsWith(prefix) && edge.label.length > prefix.length) {
        return short + edge.label.slice(prefix.length);
      }
    }
    return '';
  }

  function drawEdge(scene, parent, connection, cards, occupied, width, notes, lineSegments, direct) {
    const { edge, points, direction, index, from, to, reason } = connection;
    const style = emphasisFor(edge);
    const status = edge._groupIds?.length > 1 ? '' : labels[edge.status];
    const label = [edge.label, status].filter(Boolean);
    const endpoints = edgeDirection(from.node.label, to.node.label, direction);
    const description = [endpoints, ...label, edge.emphasis ? '重点' : ''].filter(Boolean).join('，');
    if (!points) {
      notes.push({ edge, description, direction: endpoints,
        caption: direct ? label.join(' · ') : [...label, reason || '当前布局没有独立的连线路径'].join(' · '), unrouted: true });
      return;
    }
    const { data, route } = connectorPath(points, !direct);
    const end = route.at(-1), before = route.at(-2);
    let item, slot;
    if (label.length && before) {
      const segments = route.slice(1).map((b, i) => {
        const a = route[i];
        return { a, b, length: Math.hypot(b.x - a.x, b.y - a.y) };
      });
      const otherLines = lineSegments || [];
      // Try different wraps before considering a separate, fully labeled relationship.
      const measures = direct
        ? (segments.some(({a,b}) => a.y === b.y && Math.abs(a.x - b.x) > 310) ? [286, 176, 152, 118, 90, 70] : [176, 152, 118, 208, 90, 70])
        : [166];
      for (const measure of measures) {
        item = block(label.join(direct ? ' · ' : '\n'), measure, 14);
        if (direct && status && edge.label && !item.lines.at(-1)?.endsWith(status)) {
          item = block(`${edge.label}\n${status}`, measure, 14);
        }
        if (item.lines.length > 3) continue;
        slot = labelPlacement(item, segments, cards, occupied, index, scene, width, otherLines, direct);
        if (slot?.fits) break;
      }
      if (!slot?.fits && direct) {
        const compact = compactEdgeCaption(edge, from.node.label, to.node.label, direction);
        if (compact) {
          for (const measure of measures) {
            item = block([compact,status].filter(Boolean).join(' · '), measure, 14);
            if (item.lines.length > 3) continue;
            slot = labelPlacement(item, segments, cards, occupied, index, scene, width, otherLines, true);
            if (slot?.fits) {
              notes.push({edge, description, direction:endpoints, caption:label.join(' · '), shortened:true});
              break;
            }
          }
        }
      }
      if (!slot?.fits) {
        if (direct) {
          // Keep the actual relationship visible even if its full caption cannot
          // fit on the line. A short reference links it to the complete caption.
          const number = notes.filter(note => !note.shortened).length + 1;
          item = block(`[${number}]`, 60, 14, { fill: color.secondary });
          slot = labelPlacement(item, segments, cards, occupied, index, scene, width, otherLines, true);
          if (!slot?.fits) {
            notes.push({ edge, description, direction: endpoints, caption: label.join(' · '), unrouted: true });
            return;
          }
          notes.push({ edge, description, direction: `${slot?.fits ? `[${number}]  ` : ''}${endpoints}`,
            caption: label.join(' · '), unrouted: false });
        } else {
          const number = notes.length + 1;
          item = block(`[${number}]`, 60, 14, { fill: color.secondary });
          slot = labelPlacement(item, segments, cards, occupied, index, scene, width, otherLines);
          const prefix = slot?.fits ? `[${number}]  ` : '';
          notes.push({ edge, description, direction: prefix + endpoints, caption: label.join(' · ') });
        }
      }
    }
    const stroke = (direct && graphColors[edge.color]?.stroke) || (style.border ? color.focus : direct ? color.muted : color.line);
    const g = target(scene, parent, 'edge', edge.id, description);
    markEdgeGroup(scene, g, edge);
    if (style.fill) g.append(element('path', { d: data, fill: 'none', stroke: (direct && graphColors[edge.color]?.emphasis) || color.focusPaper, 'stroke-width': 8 }));
    g.append(element('path', { d: data, fill: 'none', stroke, 'stroke-width': style.border ? 3 : direct ? 1.8 : 1.65 }));
    if (direction !== 'none' && before) g.append(arrowHead(end, before, stroke));
    if (direction === 'both' && route[1]) {
      const start = route[0], after = route[1];
      const gap = Math.min(.5, 4 / Math.hypot(start.x - after.x, start.y - after.y));
      const tip = { x: start.x + (after.x - start.x) * gap, y: start.y + (after.y - start.y) * gap };
      g.append(arrowHead(tip, after, stroke));
    }
    if (scene.interactive) g.append(
      element('path', { d: data, fill: 'none', stroke: 'transparent', 'stroke-width': 18 }),
      element('path', {
        d: data, fill: 'none', stroke: color.selection, 'stroke-width': 3, 'stroke-dasharray': '4 4',
        'pointer-events': 'none', 'data-diagram-outline': '', visibility: 'hidden'
      })
    );
    if (slot?.fits) {
      occupied.push(slot.box);
      if (style.fill || direct) {
        const {left, right, top, bottom} = slot.box;
        g.append(rectangle(left, top, right - left, bottom - top, {
          rx: 3, fill: style.fill ? color.focusPaper : color.paper,
          'fill-opacity': direct ? 0.85 : undefined,
          'data-edge-label-background': direct ? '' : undefined
        }));
      }
      textBlock(g, item, slot.x, slot.y, { halo: !style.fill && !direct, anchor: slot.anchor });
    }
  }

  function drawEdgeNotes(scene, notes, width, y, direct, heading) {
    if (!notes.length) return y;
    const list = element('g');
    scene.svg.append(list);
    const measure = Math.min(width - margin * 2, 980);
    const x = (width - measure) / 2;
    list.append(line(x, y, x + measure, y, { stroke: color.border, 'stroke-width': 1 }));
    y = textBlock(list, block(heading || (direct ? '其余关系' : '连线说明'), measure, 16, { weight: '700' }), x, y + 11) + 8;
    for (const { edge, description, direction, caption, unrouted } of notes) {
      const g = target(scene, list, 'edge', edge.id, description);
      markEdgeGroup(scene, g, edge);
      if (scene.interactive && !unrouted) g.setAttribute('tabindex', '-1');
      const parts = [
        block(direction, measure - 20, 14, { weight: '650' }),
        block(caption, measure - 20, 14)
      ];
      const height = parts.reduce((total, part) => total + part.height, 12);
      g.append(rectangle(x, y, measure, height, { fill: 'transparent' }));
      emphasisBox(g, emphasisFor(edge), x, y, measure, height, 3);
      outline(scene, g, x, y, measure, height, 3);
      let baseline = y + 4;
      for (const part of parts) baseline = textBlock(g, part, x + 10, baseline);
      y += height;
    }
    return y + 18;
  }

  function describeFlow(nodes, edges) {
    const incoming = new Set();
    const outgoing = new Map();
    const annotate = (from, to) => {
      outgoing.set(from, (outgoing.get(from) || 0) + 1);
      incoming.add(to);
    };
    for (const edge of edges) {
      if (edge.direction === 'none') continue;
      annotate(edge.from, edge.to);
      if (edge.direction === 'both' && edge.from !== edge.to) annotate(edge.to, edge.from);
    }
    const descriptions = new Map();
    for (const node of nodes) {
      const exits = outgoing.get(node.id) || 0;
      if (node.kind === 'decision') {
        descriptions.set(node.id, { role: '判断', hint: exits === 1 ? '仅显示一个出口，请核对分支' : '' });
      } else if (node.kind === 'terminal' && Boolean(exits) !== incoming.has(node.id)) {
        descriptions.set(node.id, { role: exits ? '起点' : '终点' });
      }
    }
    return descriptions;
  }

  function drawGraph(scene, diagram, width, fallbackToRelationRows) {
    const allNodes = diagram.nodes || [];
    if (!allNodes.length) return { width, height: scene.top + 170 };
    const ids = new Set(allNodes.map(node => node.id));
    let edges = (diagram.edges || []).filter(edge => ids.has(edge.from) && ids.has(edge.to));
    const endpoints = new Set(edges.flatMap(edge => [edge.from, edge.to]));
    const unconnected = diagram.layout === 'network' ? allNodes.filter(node =>
      !endpoints.has(node.id) && !Number.isFinite(node.x) && !Number.isFinite(node.y)) : [];
    const unconnectedIds = new Set(unconnected.map(node => node.id));
    const documentNodes = allNodes.filter(node => !unconnectedIds.has(node.id));
    if (!documentNodes.length) return { width, height: drawNodeNotes(scene, unconnected, width, scene.top + 16,
      diagram.layout, new Set(), new Set(), '未连接的节点（请核对）') + margin, hasUnconnectedNodes:true };
    const flowAnnotations = diagram.layout === 'flow' ? describeFlow(documentNodes, edges) : undefined;
    const nodes = cards(documentNodes, 223, diagram.layout, flowAnnotations);
    const lookup = new Map(nodes.map(card => [card.node.id, card]));
    if (diagram.layout === 'network' && !nodes.some(({node}) => Number.isFinite(node.x) || Number.isFinite(node.y))) {
      nodes.sort((a, b) => a.node.label.localeCompare(b.node.label) || a.node.id.localeCompare(b.node.id));
      edges.sort((a, b) => lookup.get(a.from).node.label.localeCompare(lookup.get(b.from).node.label) ||
        lookup.get(a.to).node.label.localeCompare(lookup.get(b.to).node.label) ||
        (a.label || '').localeCompare(b.label || '') || a.id.localeCompare(b.id));
    }
    if (diagram.layout === 'network') edges = groupNetworkEdges(edges, lookup);
    if (diagram.layout === 'network') {
      const counts = new Map();
      for (const {from, to} of edges) {
        if (from === to) continue;
        const key = JSON.stringify([from, to].sort());
        counts.set(key, (counts.get(key) || 0) + 1);
      }
      for (const [key, count] of counts) {
        const height = 24 + (Math.min(count, 8) - 1) * 24;
        for (const id of JSON.parse(key)) lookup.get(id).height = Math.max(lookup.get(id).height, height);
      }
    }
    let tree = false;
    if (diagram.layout === 'network') {
      width = relationshipNetwork(nodes, edges, width, scene.top + 16);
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
    width = Math.max(width, ...nodes.map(card => card.x + card.width + margin));
    let height = Math.max(...nodes.map(card => card.y + card.height)) + margin;
    const directConnections = diagram.layout === 'network';
    const manualLayout = nodes.some(({node}) => Number.isFinite(node.x) || Number.isFinite(node.y));
    const orderedPairs = [...pairs.values()];
    if (directConnections && !manualLayout) {
      // Reserve the straight central corridor for the most significant pair of parties.
      const neighbors = new Map(nodes.map(card => [card.node.id, new Set()]));
      for (const {from, to} of edges) {
        if (from !== to) { neighbors.get(from).add(to); neighbors.get(to).add(from); }
      }
      orderedPairs.sort((a, b) => {
        const partyPair = group => Number(isPartyCard(lookup.get(group[0].from)) && isPartyCard(lookup.get(group[0].to)));
        const degree = group => neighbors.get(group[0].from).size + neighbors.get(group[0].to).size;
        const weight = group => group.reduce((total, edge) => total + (edge._groupIds?.length || 1), 0);
        const pairName = group => [lookup.get(group[0].from).node.label, lookup.get(group[0].to).node.label].sort().join('\u0000');
        return partyPair(b) - partyPair(a) || weight(b) - weight(a) || degree(b) - degree(a) || pairName(a).localeCompare(pairName(b));
      });
      orderedPairs.forEach(group => group.sort((a, b) => (a.label || '').localeCompare(b.label || '') ||
        a.id.localeCompare(b.id)));
    }
    function routeInOrder(groups) {
      const routes = [], routed = [], arrowBoxes = [];
      const arrowBounds = (points, direction) => {
        const route = points.filter((point, i) => !i || point.x !== points[i - 1].x || point.y !== points[i - 1].y);
        if (route.length < 2 || direction === 'none') return [];
        const triangle = (tip, before) => {
          const length = Math.hypot(tip.x - before.x, tip.y - before.y);
          const dx = (tip.x - before.x) / length, dy = (tip.y - before.y) / length;
          const base = {x:tip.x - dx * 9, y:tip.y - dy * 9};
          const vertices = [tip, {x:base.x - dy * 4, y:base.y + dx * 4},
            {x:base.x + dy * 4, y:base.y - dx * 4}];
          // Include the visible stroke and selection outline around a line.
          return {left:Math.min(...vertices.map(p => p.x)) - 2, right:Math.max(...vertices.map(p => p.x)) + 2,
            top:Math.min(...vertices.map(p => p.y)) - 2, bottom:Math.max(...vertices.map(p => p.y)) + 2};
        };
        const boxes = [triangle(route.at(-1), route.at(-2))];
        if (direction === 'both') {
          const start = route[0], after = route[1];
          const gap = Math.min(.5, 4 / Math.hypot(start.x - after.x, start.y - after.y));
          boxes.push(triangle({x:start.x + (after.x - start.x) * gap, y:start.y + (after.y - start.y) * gap}, after));
        }
        return boxes;
      };
      for (const group of groups) {
      const first = lookup.get(group[0].from), last = lookup.get(group[0].to);
      const radius = Math.max(0, Math.min(first.width, first.height, last.width, last.height) / 2 - 12);
      const capacity = directConnections && first !== last ? Math.min(group.length, 1 + Math.floor(2 * radius / 22)) : group.length;
      const spacing = Math.min(32, 2 * radius / Math.max(1, capacity - 1));
      const clear = points => points && nodes.every(card => card === first || card === last ||
        points.slice(1).every((point, index) => clearSegment(points[index], point, card)));
      group.forEach((edge, index) => {
        const offsetIndex = index - (capacity - 1) / 2;
        const offset = Math.max(-57, Math.min(57, offsetIndex * 22));
        const from = lookup.get(edge.from), to = lookup.get(edge.to);
        const direction = edge.direction || (!tree || to.y < from.y + from.height ? 'forward' : 'none');
        const available = points => !sharesConnector(points, routed, from, to, lookup) &&
          points.slice(1).every((point, i) => arrowBoxes.every(box => segmentClearsBox(points[i], point, box))) &&
          arrowBounds(points, direction).every(box => routed.every(({a, b}) => segmentClearsBox(a, b, box)));
        let points = null;
        if (!directConnections) {
          points = edgeRoute(from, to, nodes, diagram.layout, offset, scene.top);
        } else if (index < capacity) {
          if (from !== to) {
            const lane = (from === first ? 1 : -1) * spacing * offsetIndex;
            const alternative = Math.min(14, radius);
            if (!manualLayout && from.chainColumn === 0 && to.chainColumn === 2) {
              const y = from.chainTop - 23 + lane;
              const a = { x: cardCenter(from).x + lane, y: from.y };
              const b = { x: cardCenter(to).x + lane, y: to.y - 4 };
              const bypass = [a, {...a, y}, {...b, y}, b];
              if (clear(bypass) && available(bypass)) points = bypass;
            }
            for (const straightOffset of group.length === 1 && alternative ? [0, -alternative, alternative] : [lane]) {
              if (points) break;
              const direct = straightLink(from, to, straightOffset);
              if (direct && (Math.abs(direct[0].x - direct[1].x) < 0.01 || Math.abs(direct[0].y - direct[1].y) < 0.01) &&
                  clear(direct) && available(direct)) { points = direct; break; }
            }
          }
          if (!points) {
            const preferred = from === to ? offset : spacing * offsetIndex;
            for (const lane of [preferred, preferred - 12, preferred + 12, preferred - 24, preferred + 24,
              preferred - 36, preferred + 36, preferred - 48, preferred + 48]) {
              const detour = edgeRoute(from, to, nodes, diagram.layout, lane, scene.top, available, routed);
              if (clear(detour) && available(detour)) { points = detour; break; }
            }
          }
        }
        if (points) {
          points = points.filter((point, i) => !i || point.x !== points[i - 1].x || point.y !== points[i - 1].y);
          points = points.filter((point, i) => !i || i === points.length - 1 ||
            !((points[i - 1].x === point.x && point.x === points[i + 1].x &&
                (point.y - points[i - 1].y) * (points[i + 1].y - point.y) >= 0) ||
              (points[i - 1].y === point.y && point.y === points[i + 1].y &&
                (point.x - points[i - 1].x) * (points[i + 1].x - point.x) >= 0)));
          if (points.length < 2 || (directConnections && (!clear(points) || !available(points)))) points = null;
          if (directConnections && points) points.slice(1).forEach((b, index) => routed.push({
            a: points[index], b, endpoints: [from.node.id, to.node.id]
          }));
          if (directConnections && points) arrowBoxes.push(...arrowBounds(points, direction));
        }
        const reason = index >= capacity ? '同一对节点的其余关系' : '';
        routes.push({ edge, points, index: offsetIndex, from, to, direction, reason });
      });
      }
      return routes;
    }
    // Compare a bounded set of routing orders. Missing paths cost more than
    // bends, and bends cost more than length; each candidate obeys clearance.
    const candidates = [orderedPairs];
    if (directConnections && orderedPairs.length > 1) {
      candidates.push([...orderedPairs].reverse());
      const incidence = new Map(nodes.map(card => [card.node.id, 0]));
      for (const group of orderedPairs) for (const id of new Set([group[0].from, group[0].to]))
        incidence.set(id, incidence.get(id) + 1);
      // Reserve paths for leaves first in one candidate, so an unlucky routing
      // order does not leave a genuinely connected node visually isolated.
      candidates.push([...orderedPairs].sort((a, b) =>
        Math.min(incidence.get(a[0].from), incidence.get(a[0].to)) -
          Math.min(incidence.get(b[0].from), incidence.get(b[0].to))));
      const distance = group => {
        const a = cardCenter(lookup.get(group[0].from)), b = cardCenter(lookup.get(group[0].to));
        return Math.abs(a.x - b.x) + Math.abs(a.y - b.y);
      };
      candidates.push([...orderedPairs].sort((a, b) => distance(a) - distance(b)));
      candidates.push([...orderedPairs].sort((a, b) => distance(b) - distance(a)));
    }
    const scoreRoutes = (routes, inspectLabels = true) => {
      let missing = 0, bends = 0, length = 0;
      const hasRelation = new Set(), hasLine = new Set();
      for (const {points} of routes) {
        if (!points) { missing++; continue; }
        bends += Math.max(0, points.length - 2);
        length += points.slice(1).reduce((sum, point, index) => sum +
          Math.abs(point.x - points[index].x) + Math.abs(point.y - points[index].y), 0);
      }
      for (const {edge, points} of routes) {
        hasRelation.add(edge.from); hasRelation.add(edge.to);
        if (points) { hasLine.add(edge.from); hasLine.add(edge.to); }
      }
      // Measure actual caption placement, including collisions with other
      // connectors, before choosing among otherwise valid routes.
      let displaced = missing;
      if (directConnections && inspectLabels) {
        const lines = routes.flatMap(({points}) => points ? points.slice(1).map((b, i) => ({a:points[i], b})) : []);
        const occupied = [], notes = [], group = element('g');
        const dryScene = {...scene, interactive:false};
        const routeWidth = Math.max(width, ...routes.flatMap(({points}) => points ? points.map(point => point.x + margin) : []));
        routes.forEach(connection => drawEdge(dryScene, group, connection, nodes, occupied, routeWidth, notes, lines, true));
        displaced = notes.length;
        const hidden = new Set(notes.filter(note => note.unrouted).map(note => note.edge.id));
        hasLine.clear();
        for (const {edge, points} of routes) if (points && !hidden.has(edge.id)) {
          hasLine.add(edge.from); hasLine.add(edge.to);
        }
      }
      const isolated = [...hasRelation].filter(id => !hasLine.has(id)).length;
      return [isolated, displaced, missing, bends, length];
    };
    const better = (score, best) => score.some((value, index) => value < best[index] &&
      score.slice(0, index).every((v, i) => v === best[i]));
    const initial = nodes.map(card => ({x:card.x, y:card.y}));
    const layouts = [initial];
    if (directConnections && !manualLayout && nodes.length >= 5 && nodes.length <= 9 && edges.length <= 14) {
      const xs = [...new Set(nodes.map(card => card.x + card.width / 2))];
      const ys = [...new Set(nodes.map(card => card.y + card.height / 2))];
      const proposed = [];
      const firstPartyRow = Math.min(...nodes.filter(isPartyCard).map(card => card.y + card.height / 2));
      for (const [index, card] of nodes.entries()) {
        if (isPartyCard(card) || ['object', 'project'].includes(card.type)) continue;
        const linkedParties = new Set(edges.flatMap(edge => edge.from === card.node.id ? [edge.to] :
          edge.to === card.node.id ? [edge.from] : []).filter(id => isPartyCard(lookup.get(id))));
        // Keep a shared fact between the parties it connects.
        if (linkedParties.size > 1) continue;
        for (const x of xs) for (const y of ys) {
          const left = x - card.width / 2, top = y - card.height / 2;
          if (left < margin || top < scene.top + 16 || (left === card.x && top === card.y)) continue;
          if (y <= firstPartyRow) continue;
          if (['issue', 'document', 'outcome'].includes(card.type)) {
            const related = edges.flatMap(edge => edge.from === card.node.id ? [edge.to] :
              edge.to === card.node.id ? [edge.from] : []).map(id => lookup.get(id));
            if (related.some(other => y <= other.y + other.height / 2)) continue;
          }
          if (nodes.some((other, i) => i !== index && left < other.x + other.width + 20 &&
            left + card.width + 20 > other.x && top < other.y + other.height + 20 && top + card.height + 20 > other.y)) continue;
          const variant = initial.map(point => ({...point}));
          variant[index] = {x:left, y:top};
          const estimate = edges.reduce((sum, edge) => {
            const ai = nodes.indexOf(lookup.get(edge.from)), bi = nodes.indexOf(lookup.get(edge.to));
            const a = variant[ai], b = variant[bi], ac = nodes[ai], bc = nodes[bi];
            const dx = Math.abs(a.x + ac.width/2 - b.x - bc.width/2);
            const dy = Math.abs(a.y + ac.height/2 - b.y - bc.height/2);
            return sum + dx + dy + (dx > 1 && dy > 1 ? 100 : 0);
          }, 0);
          proposed.push({variant, estimate, name:card.node.label, x, y});
        }
      }
      proposed.sort((a, b) => a.estimate - b.estimate || a.name.localeCompare(b.name) || a.x - b.x || a.y - b.y);
      layouts.push(...proposed.slice(0, 6).map(item => item.variant));
    }
    let routes, bestScore, bestLayout;
    for (const layout of layouts) {
      nodes.forEach((card, i) => {card.x = layout[i].x; card.y = layout[i].y;});
      const small = edges.length <= 14 && nodes.length <= 9;
      const trialBudget = directConnections && !small && edges.length <= 24 && nodes.length <= 16;
      const choices = candidates.map(candidate => {
        const next = routeInOrder(candidate);
        return {routes:next, score:scoreRoutes(next, small)};
      });
      if (trialBudget) {
        // Preview labels for the two most promising large-graph routes, rather
        // than multiplying expensive text placement by every routing order.
        choices.sort((a, b) => better(a.score, b.score) ? -1 : better(b.score, a.score) ? 1 : 0);
        choices.splice(2);
        choices.forEach(choice => { choice.score = scoreRoutes(choice.routes, true); });
      }
      for (const {routes:next, score} of choices) {
        if (!bestScore || better(score, bestScore)) { routes = next; bestScore = score; bestLayout = layout; }
      }
    }
    nodes.forEach((card, i) => {
      card.x = bestLayout[i].x; card.y = bestLayout[i].y;
      if (!manualLayout) positions.set(card.node.id, {x:card.x - shiftX, y:card.y - shiftY, height:card.height, width:card.width});
    });
    for (const {points} of routes) if (points) {
      width = Math.max(width, ...points.map(point => point.x + margin));
      height = Math.max(height, ...points.map(point => point.y + margin));
    }
    const lineSegments = diagram.layout !== 'flow' ? routes.flatMap(({ points }) =>
      points ? points.slice(1).map((b, index) => ({ a: points[index], b }))
        .filter(({a, b}) => a.x !== b.x || a.y !== b.y) : []) : null;
    const occupied = [];
    const notes = [];
    for (const connection of routes) {
      drawEdge(scene, connections, connection, nodes, occupied, width, notes, lineSegments, directConnections);
    }
    const otherNotes = notes.filter(note => !note.shortened);
    const fullNotes = notes.filter(note => note.shortened);
    if (fallbackToRelationRows && otherNotes.length >= (directConnections ? 1 : 2)) {
      scene.positions.clear();
      return null;
    }
    scene.svg.append(connections, parties);
    for (const card of nodes) drawCard(scene, parties, card, diagram.layout);
    height = Math.max(height, ...occupied.map(box => box.bottom + margin));
    height = drawEdgeNotes(scene, otherNotes, width, height, directConnections);
    height = drawEdgeNotes(scene, fullNotes, width, height, directConnections, '连线完整说明');
    const nodeNotes = nodes.filter(card => card.noteDetail).map(card => ({ ...card.node, detail: card.noteDetail }));
    if (nodeNotes.length) {
      const shown = new Set(nodeNotes.map(node => node.id));
      height = drawNodeNotes(scene, nodeNotes, width, height, diagram.layout, shown, shown) + margin;
    }
    if (unconnected.length) height = drawNodeNotes(scene, unconnected, width, height, diagram.layout,
      new Set(), new Set(), '未连接的节点（请核对）') + margin;
    return { width, height, hasAdditionalRelations: directConnections && otherNotes.length > 0,
      hasUnconnectedNodes: unconnected.length > 0 };
  }

  function graphPresentation(diagram, edges, requested) {
    if (requested === 'relations' || requested === 'connections') return requested;
    if (diagram.layout === 'network') return 'connections';
    if (diagram.layout === 'tree' && diagram.nodes.some(node => Number.isFinite(node.x) || Number.isFinite(node.y))) {
      return 'connections';
    }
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
    const shownPositions = new Map();
    const full = width - margin * 2;
    const actorWidth = 226;
    const connectorWidth = 36;
    const relationWidth = full - 2 * (actorWidth + connectorWidth);
    const relationX = margin + actorWidth + connectorWidth;
    const destinationX = width - margin - actorWidth;
    const g = element('g');
    scene.svg.append(g);
    const headers = [
      ['关联项', margin + 10, 'start'],
      ['关系', relationX + relationWidth / 2, 'middle'],
      ['关联项', destinationX + 10, 'start']
    ];
    for (const [label, x, anchor] of headers) {
      textBlock(g, block(label, actorWidth, 14, { weight: '650', fill: color.secondary }), x, scene.top, { anchor });
    }
    let y = scene.top + 29;
    g.append(line(margin, y, width - margin, y, { stroke: color.border, 'stroke-width': 1 }));
    const endpoint = node => {
      const type = nodeType(node, diagram.layout);
      const measure = actorWidth - 20;
      const emphasis = node.emphasis && !highlighted.has(node.id);
      if (emphasis) highlighted.add(node.id);
      const category = type === 'subject' ? graphPartyRole(node.detail, diagram.layout) : typeCaption(type);
      let positions = '';
      if (!shownPositions.has(node.id)) {
        const detail = graphPartyDetail(node, type, diagram.layout);
        positions = detail.positions;
        shownPositions.set(node.id, detail.context);
      }
      const parts = [
        networkName(node.label, measure, 16),
        graphMetadata([category !== node.label ? category.replace('；', ' · ') : '', separateDate(node), labels[node.status]], measure),
        block(positions, measure, 14, { fill: color.secondary })
      ];
      return { node, type, parts, emphasis, positions, height: parts.reduce((total, part) => total + part.height, 0) };
    };

    function drawEndpoint(row, item, x, top, height) {
      const { node, type, parts, emphasis, positions } = item;
      const description = [node.label, typeCaption(type), dateLabel(node), labels[node.status], positions, emphasis ? '重点' : ''];
      const group = target(scene, row, 'node', node.id, description.filter(Boolean).join('，'));
      group.setAttribute('data-node-type', type);
      if (scene.interactive && named.has(node.id)) group.setAttribute('tabindex', '-1');
      named.add(node.id);
      if (diagram.layout === 'network') nodeShape(group, type, x, top + 2, actorWidth, height - 4,
        diagram.layout, node.kind, nodeEmphasisFor(node, type, diagram.layout), node);
      else {
        if (scene.interactive) group.append(rectangle(x, top + 2, actorWidth, height - 4, { fill: 'transparent' }));
        if (emphasis) emphasisBox(group, emphasisFor(node), x, top + 2, actorWidth, height - 4);
      }
      outline(scene, group, x, top + 2, actorWidth, height - 4, 6);
      let baseline = top + (height - item.height) / 2;
      const anchor = diagram.layout === 'network' ? nodeTextAnchor(node) : 'start';
      const textX = anchor === 'start' ? x + 10 : anchor === 'end' ? x + actorWidth - 10 : x + actorWidth / 2;
      for (const part of parts) baseline = textBlock(group, part, textX, baseline, {anchor});
    }

    const pairs = [];
    for (const edge of edges) {
      const previous = pairs.at(-1);
      if (diagram.layout === 'network' && previous?.[0].from === edge.from && previous[0].to === edge.to) previous.push(edge);
      else pairs.push([edge]);
    }
    for (const pair of pairs) {
      const row = element('g', { 'data-diagram-lane': scene.interactive ? '' : undefined });
      g.append(row);
      const from = lookup.get(pair[0].from), to = lookup.get(pair[0].to);
      const left = endpoint(from), right = endpoint(to);
      const lineEnd = destinationX - 6;
      const lineStart = margin + actorWidth + 6;
      const lanes = pair.map(edge => {
        const parts = [
          block(edge.label, relationWidth - 20, 16, { weight: '500' }),
          block(labels[edge.status], relationWidth - 20, 14, { fill: color.secondary })
        ];
        const contentHeight = parts.reduce((total, part) => total + part.height, 0);
        return { edge, parts, contentHeight, height: Math.max(52, contentHeight + 18) };
      });
      const lanesHeight = lanes.reduce((total, lane) => total + lane.height, 0);
      const groupTop = y;
      const groupHeight = Math.max(lanesHeight, left.height + 18, right.height + 18);
      drawEndpoint(row, left, margin, groupTop, groupHeight);
      y += (groupHeight - lanesHeight) / 2;
      for (const { edge, parts, contentHeight, height } of lanes) {
        const style = emphasisFor(edge);
        const middle = y + height / 2;
        const direction = edge.direction || (diagram.layout === 'tree' ? 'none' : 'forward');
        const description = [edgeDirection(from.label, to.label, direction), edge.label, labels[edge.status], edge.emphasis ? '重点' : ''];
        const relation = target(scene, row, 'edge', edge.id, description.filter(Boolean).join('，'));
        if (scene.interactive) relation.append(rectangle(lineStart, y + 2, lineEnd - lineStart, height - 4, { fill: 'transparent' }));
        emphasisBox(relation, {fill: style.fill}, lineStart, y + 4, lineEnd - lineStart, height - 8);
        const stroke = (diagram.layout === 'network' && graphColors[edge.color]?.stroke) || (style.border ? color.focus : color.line);
        const lineStyle = { stroke, 'stroke-width': style.border ? 3 : 1 };
        relation.append(line(lineStart, middle, contentHeight ? relationX - 6 : lineEnd, middle, lineStyle));
        if (contentHeight) relation.append(line(relationX + relationWidth + 6, middle, lineEnd, middle, lineStyle));
        if (direction !== 'none') relation.append(arrowHead({ x: lineEnd, y: middle }, { x: lineStart, y: middle }, stroke));
        if (direction === 'both') relation.append(arrowHead({ x: lineStart, y: middle }, { x: lineEnd, y: middle }, stroke));
        outline(scene, relation, lineStart - 2, y + 2, lineEnd - lineStart + 4, height - 4, 6);
        let baseline = y + (height - contentHeight) / 2;
        const relationCenter = relationX + relationWidth / 2;
        for (const part of parts) baseline = textBlock(relation, part, relationCenter, baseline, { anchor: 'middle' });
        y += height;
      }
      drawEndpoint(row, right, destinationX, groupTop, groupHeight);
      y = groupTop + groupHeight;
      g.append(line(margin, y, width - margin, y, { stroke: color.grid, 'stroke-width': 1 }));
    }

    const details = diagram.nodes.map(node => ({ ...node, detail: shownPositions.get(node.id) ?? node.detail })).filter(node =>
      !used.has(node.id) || hasPartyContext(node.detail,
        nodeType(node, diagram.layout) === 'subject' ? graphPartyRole(node.detail, diagram.layout) : ''));
    return { width, height: drawNodeNotes(scene, details, width, y + 16, diagram.layout, named, highlighted) + margin };
  }

  function drawNodeNotes(scene, nodes, width, y, layout, named, highlighted, heading = '节点说明') {
    if (!nodes.length) return y;
    const g = element('g');
    scene.svg.append(g);
    const full = width - margin * 2;
    const columnWidth = (full - 32) / 2;
    y = textBlock(g, block(heading, full, 16, { weight: '700' }), margin, y) + 10;
    for (let index = 0; index < nodes.length; index += 2) {
      let bottom = y;
      for (const [column, node] of nodes.slice(index, index + 2).entries()) {
        const x = margin + column * (columnWidth + 32);
        const type = nodeType(node, layout);
        const emphasis = node.emphasis && !highlighted.has(node.id);
        const name = block(node.label, columnWidth - 20, 14, { weight: '650' });
        const context = named.has(node.id) ? node.detail :
          [typeCaption(type), dateLabel(node), labels[node.status], node.detail].filter(Boolean).join('\n');
        const detail = block(context, columnWidth - 20, 14, { fill: color.secondary });
        const height = name.height + detail.height + 16;
        const group = target(scene, g, 'node', node.id, [node.label, context, emphasis ? '重点' : ''].filter(Boolean).join('，'));
        group.setAttribute('data-diagram-note', '');
        group.setAttribute('data-node-type', type);
        if (scene.interactive && named.has(node.id)) group.setAttribute('tabindex', '-1');
        if (scene.interactive) group.append(rectangle(x, y, columnWidth, height, { fill: 'transparent' }));
        if (emphasis) emphasisBox(group, emphasisFor(node), x, y + 1, columnWidth, height - 2);
        outline(scene, group, x - 2, y, columnWidth + 4, height, 6);
        const next = textBlock(group, name, x + 10, y + 3);
        textBlock(group, detail, x + 10, next);
        bottom = Math.max(bottom, y + height);
      }
      y = bottom;
    }
    return y;
  }

  function drawTimeline(scene, diagram, width) {
    const nodes = diagram.nodes || [];
    if (!nodes.length) return { width, height: scene.top + 170 };
    const rail = margin + 18;
    const textX = rail + 34;
    const measure = width - margin - textX;
    const g = element('g');
    scene.svg.append(g);
    const days = nodes.filter(node => !node.end_date).map(node => strictDay(node.date)).filter(day => day !== null);
    const outOfOrder = days.some((day, index) => index > 0 && day < days[index - 1]);
    const guideText = '按图中顺序阅读，间距不代表时长' +
      (outOfOrder ? '。部分日期未按先后排列。' : '');
    let y = textBlock(g, block(guideText, measure, 14, { fill: color.muted }),
      textX, scene.top) + 20;
    const guide = element('g');
    g.append(guide);
    const first = y + 18;
    let last = first;
    nodes.forEach((node, index) => {
      const rawDate = dateLabel(node);
      const date = rawDate ? separateDate(node) : '日期待核';
      const status = labels[node.status];
      const parts = [
        block(date, measure, 14, { fill: color.secondary }),
        block(node.label, measure, 17, { weight: '650' }),
        block(status, measure, 14, { fill: color.secondary }),
        block(node.detail, measure, 14, { fill: color.secondary })
      ].filter(part => part.height);
      const height = parts.reduce((sum, part) => sum + part.height + 3, 0) + 16;
      const event = target(scene, g, 'node', node.id,
        [String(index + 1), rawDate || date, node.label, status, node.detail, node.emphasis ? '重点' : ''].filter(Boolean).join('，'));
      event.setAttribute('data-node-type', nodeType(node, 'timeline'));
      if (scene.interactive) event.append(rectangle(margin, y, width - margin * 2, height, { fill: 'transparent' }));
      emphasisBox(event, emphasisFor(node), margin, y, width - margin * 2, height);
      outline(scene, event, margin - 2, y, width - margin * 2 + 4, height);
      last = y + 18;
      event.append(element('circle', {
        cx: rail, cy: last, r: 15, fill: color.paper, stroke: color.line, 'stroke-width': 1.5
      }));
      textBlock(event, block(String(index + 1), 32, 14, { weight: '650' }),
        rail, last - 11, { anchor: 'middle' });
      let baseline = y + 4;
      for (const part of parts) baseline = textBlock(event, part, textX, baseline) + 3;
      y += height + 8;
    });
    if (nodes.length > 1) guide.append(line(rail, first, rail, last, { stroke: color.border, 'stroke-width': 1.5 }));
    return { width, height: y + margin };
  }

  function strictDay(value) {
    const raw = String(value || '').trim();
    const match = /^(\d{4})([-/.])(\d{1,2})\2(\d{1,2})$/.exec(raw);
    const parts = match ? [match[1], match[3], match[4]] : /^(\d{4})年(\d{1,2})月(\d{1,2})[日号]?$/.exec(raw)?.slice(1);
    if (!parts) return null;
    const [year, month, day] = parts.map(Number);
    if (year < 1000 || month < 1 || month > 12 || day < 1 || day > 31) return null;
    const ms = Date.UTC(year, month - 1, day);
    const date = new Date(ms);
    return date.getUTCMonth() === month - 1 && date.getUTCDate() === day ? ms : null;
  }

  function drawPeriods(scene, diagram, width) {
    const rows = (diagram.nodes || []).map(node => {
      const type = nodeType(node, 'periods');
      const singleDateEvent = type === 'event' && !node.end_date;
      const from = strictDay(node.date), to = singleDateEvent ? from : strictDay(node.end_date);
      return { node, type, singleDateEvent, from, to, exact: from !== null && to !== null && to >= from };
    });
    if (!rows.length) return { width, height: scene.top + 170 };
    const dated = rows.filter(row => row.exact);
    const unplaced = rows.filter(row => !row.exact);
    const g = element('g');
    scene.svg.append(g);
    const axisStart = margin + 320;
    const axisEnd = width - margin;
    const start = dated.length ? Math.min(...dated.map(row => row.from)) : 0;
    const end = dated.length ? Math.max(...dated.map(row => row.to)) : 0;
    const coordinate = instant => start === end ? (axisStart + axisEnd) / 2 :
      axisStart + ((instant - start) / (end - start)) * (axisEnd - axisStart);
    const day = 86400000;
    const divisions = Math.min(5, Math.round((end - start) / day));
    const tickCandidates = Array.from({ length: dated.length ? divisions + 1 : 0 }, (_, index) => {
      const instant = start + (divisions ? Math.round((end - start) / day * index / divisions) * day : 0);
      const x = coordinate(instant);
      const label = block(new Date(instant).toISOString().slice(0, 10), 150, 14, { fill: color.secondary });
      const anchor = !divisions ? 'middle' : index === 0 ? 'start' : index === divisions ? 'end' : 'middle';
      const left = x - label.extent * ({ start: 0, middle: .5, end: 1 })[anchor];
      return { x, label, anchor, left, right: left + label.extent };
    });
    const ticks = [];
    for (const [index, tick] of tickCandidates.entries()) {
      if (index === 0 || index === divisions ||
          (tick.left >= ticks.at(-1).right + 12 && tick.right <= tickCandidates.at(-1).left - 12)) {
        ticks.push(tick);
      }
    }
    const axisY = scene.top + 34;
    if (dated.length) {
      textBlock(g, block('按日历间隔绘制', 280, 14, { fill: color.muted }), margin + 13, scene.top);
      g.append(line(axisStart, axisY, axisEnd, axisY, { stroke: color.border, 'stroke-width': 2 }));
      ticks.forEach(({ x, label, anchor }) => {
        textBlock(g, label, x, scene.top + 1, { anchor });
        g.append(line(x, axisY - 4, x, axisY + 5));
      });
    }
    let y = dated.length ? axisY + 14 : scene.top;
    for (const [index, row] of [...dated, ...unplaced].entries()) {
      const { node, type, singleDateEvent, from, to, exact } = row;
      if (index === dated.length) {
        y = textBlock(g, block('以下日期未绘入比例轴', width - margin * 2 - 26, 15, { weight: '650' }),
          margin + 13, y + (dated.length ? 12 : 0)) + 10;
      }
      let date = node.date && !node.end_date ? `${singleDateEvent ? '' : '起于 '}${node.date}` : dateLabel(node);
      if (exact && !singleDateEvent && from === to) date += '（同日期间）';
      const status = labels[node.status];
      const measure = exact ? axisStart - margin - 26 : width - margin * 2 - 26;
      const notice = exact ? '' : singleDateEvent ? '事件日期待核对' :
        from !== null && to !== null ? '起止日期顺序待核' :
        node.date && node.end_date ? '起止日期待核对' : '起止日期不完整';
      const parts = [
        block(node.label, measure, 16, { weight: '650' }),
        block([date, notice].filter(Boolean).join(' · '), measure, 14, { fill: color.secondary }),
        block(status, measure, 14, { fill: color.secondary }),
        block(node.detail, measure, 14, { fill: color.secondary }),
      ];
      const height = 22 + parts.reduce((sum, part) => sum + part.height, 0);
      const rowGroup = target(scene, g, 'node', node.id,
        [node.label, date, notice, status, node.detail, node.emphasis ? '重点' : ''].filter(Boolean).join('，'));
      rowGroup.setAttribute('data-node-type', type);
      rowGroup.append(rectangle(margin, y, width - margin * 2, height, { fill: index % 2 ? color.soft : color.paper }));
      emphasisBox(rowGroup, emphasisFor(node), margin + 1, y + 1, width - margin * 2 - 2, height - 2, 1);
      outline(scene, rowGroup, margin - 2, y, width - margin * 2 + 4, height, 2);
      let textY = y + 10;
      for (const part of parts) textY = textBlock(rowGroup, part, margin + 13, textY);
      const mid = y + height / 2;
      if (exact) {
        ticks.forEach(({ x }) => rowGroup.append(line(x, y, x, y + height, {
          stroke: color.grid, 'stroke-width': 1
        })));
        if (singleDateEvent) {
          rowGroup.append(element('circle', {
            cx: coordinate(from), cy: mid, r: 5, fill: color.secondary,
            stroke: color.paper, 'stroke-width': 1.5
          }));
        } else {
          const x = coordinate(from);
          const span = coordinate(to) - x;
          if (span > 0) rowGroup.append(rectangle(x, mid - 8, span, 16, { fill: color.secondary }));
          if (span < 2) rowGroup.append(line(x, mid - 8, x, mid + 8, { stroke: color.secondary }));
        }
      }
      rowGroup.append(line(margin, y + height, axisEnd, y + height, { stroke: color.grid, 'stroke-width': 1 }));
      y += height;
    }
    return { width, height: y + margin };
  }

  function numericTableHeading(label) {
    const heading = String(label || '').normalize('NFKC').trim().replace(/\s*\([^()]*\)$/, '');
    return /(?:金额|数额|本金|基数|单价|数量|比例|费率|工程量|天数|件数|笔数|费用|利息|价款|差额|合计)$/.test(heading) ||
      /^(?:应付|实付|认缴|实缴|退款|冲抵)额?$/.test(heading);
  }

  function numericTableValue(value) {
    return /^(?:人民币\s*|¥\s*)?[+−-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:\s*(?:%|‰|元|万元|亿元|天|日|人|项|笔|件|份|平方米|立方米|m[23]))?$/
      .test(value.normalize('NFKC').trim());
  }

  function drawTable(scene, diagram, width) {
    const columns = diagram.columns || [];
    if (!columns.length) return { width, height: scene.top + 170 };
    const comparison = diagram.layout === 'comparison';
    const sourceColumns = columns.map(column => isSourceColumn(column.label));
    const indexedRows = new Set(scene.citationIndex?.indexedRows);
    const sourceCount = sourceColumns.filter(Boolean).length;
    const compactSources = sourceCount < columns.length;
    const issueWidth = comparison && columns.length > 2 && columns.length - sourceCount > 1 && !sourceColumns[0] ? 210 : 0;
    const sourceWidth = 150;
    const fixedWidth = issueWidth + (compactSources ? sourceCount * sourceWidth : 0);
    const contentCount = columns.length - (compactSources ? sourceCount : 0) - Number(Boolean(issueWidth));
    width = Math.max(width, margin * 2 + fixedWidth + contentCount * 162);
    const full = width - margin * 2;
    const contentWidth = (full - fixedWidth) / contentCount;
    const widths = columns.map((_, index) => index === 0 && issueWidth ? issueWidth :
      compactSources && sourceColumns[index] ? sourceWidth : contentWidth);
    const numericColumns = columns.map(column => numericTableHeading(column.label));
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
      const anchor = numericColumns[index] ? 'end' : 'start';
      const x = offsets[index] + (anchor === 'end' ? widths[index] - 16 : 16);
      textBlock(columnGroup, heads[index], x, headY + (headHeight - heads[index].height) / 2 - 1, { anchor });
    }
    let y = headY + headHeight;
    for (const [index, row] of (diagram.rows || []).entries()) {
      const status = block(labels[row.status], widths[0] - 32, 14, { fill: color.secondary, weight: '600' });
      const cells = widths.map((cellWidth, cellIndex) => {
        const referencesForCell = sourceCellReferences(diagram,row,cellIndex);
        const indexedSource = scene.citationIndex && sourceColumns[cellIndex] &&
          (referencesForCell !== null || columns[cellIndex].label.trim() !== '依据');
        const value = indexedSource ? (indexedRows.has(row.id) ? '见出处索引' : '出处待核对') : String(row.cells?.[cellIndex] ?? '');
        const sources = indexedSource ? null : referencesForCell;
        const valuePresent = Boolean(value.trim());
        const displayValue = valuePresent ? value : '未填写';
        const sourceSummary = sources?.length ? '本行关联材料' : '出处待核对';
        const summary = sources === null ? displayValue : sourceSummary;
        const missing = indexedSource ? !indexedRows.has(row.id) : sources === null ? !valuePresent : !sources.length;
        const body = block(summary, cellWidth - 32, 15, {
          weight: cellIndex === 0 ? '650' : '400',
          fill: missing ? color.muted : undefined
        });
        const references = (sources || []).map(source => ({
          ...source, text: block(source.lines.join('\n'), cellWidth - 32, 15)
        }));
        const height = references.reduce((total, reference) => total + reference.text.height, body.height);
        return { body, references, height, rightAligned: numericColumns[cellIndex] && numericTableValue(value) };
      });
      const height = Math.max(49, ...cells.map((cell, cellIndex) =>
        cell.height + 23 + (cellIndex === 0 ? status.height : 0)
      ));
      const rowGroup = target(scene, g, 'row', row.id, [
        `第 ${index + 1} 行`, row.cells?.find(Boolean), labels[row.status], row.emphasis ? '重点' : ''
      ].filter(Boolean).join('，'));
      rowGroup.append(rectangle(margin, y, full, height, { fill: index % 2 ? color.soft : color.paper }));
      if (issueWidth) rowGroup.append(rectangle(margin, y, widths[0], height, { fill: index % 2 ? color.grid : color.soft }));
      emphasisBox(rowGroup, emphasisFor(row), margin + 1, y + 1, full - 2, height - 2, 1);
      cells.forEach((cell, cellIndex) => {
        const x = offsets[cellIndex];
        if (cellIndex) rowGroup.append(line(x, y, x, y + height, { stroke: color.grid, 'stroke-width': 1 }));
        const textX = x + (cell.rightAligned ? widths[cellIndex] - 16 : 16);
        let nextY = textBlock(rowGroup, cell.body, textX, y + 10, { anchor: cell.rightAligned ? 'end' : 'start' });
        for (const reference of cell.references) {
          const link = element('g', scene.interactive ? {role:'button', tabindex:'0', 'data-diagram-source':reference.id,
            'aria-label':`打开原文 ${reference.lines.join(' · ')}`, style:'cursor:pointer'} : {});
          if (scene.interactive) link.append(rectangle(x + 12, nextY, widths[cellIndex] - 24,
            reference.text.height, {fill:'transparent', 'pointer-events':'all'}));
          rowGroup.append(link);
          nextY = textBlock(link, reference.text, x + 16, nextY, {fill:scene.interactive ? color.selection : undefined});
        }
        if (cellIndex === 0) textBlock(rowGroup, status, x + 16, nextY);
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
        ((item.getAttribute('data-diagram-id') || '') === (selected?.id || '') ||
          selected?.kind === 'edge' && item.hasAttribute('data-diagram-edge-group') &&
          JSON.parse(item.getAttribute('data-diagram-edge-group')).includes(selected.id));
      item.setAttribute('aria-pressed', String(match));
      item.querySelector('[data-diagram-outline]')?.setAttribute('visibility', match ? 'visible' : 'hidden');
    }
  }

  function drawCitationIndex(scene, width, top) {
    const { items, sources, pending } = scene.citationIndex;
    const g = element('g');
    const measure = width - margin * 2;
    scene.svg.append(g);
    g.append(line(margin, top, width - margin, top, { stroke: color.border, 'stroke-width': 1 }));
    let y = textBlock(g, block('出处索引', measure, 19, { weight: '650' }), margin, top + 14) + 5;
    if (pending) {
      y = textBlock(g, block('本图含待核内容。出处对应和复核状态见下。', measure, 15,
        { fill: color.secondary }), margin, y) + 10;
    }
    for (const item of items) {
      const references = item.numbers.map(number => `〔${number}〕`).join('');
      const suffix = item.pending ? '（待核）' : '';
      y = textBlock(g, block(`${item.label}　${references}${suffix}`, measure, 14), margin, y) + 4;
    }
    y += items.length ? 12 : 0;
    for (const source of sources) {
      const description = [`〔${source.number}〕${source.label}`, source.locator, source.warning].filter(Boolean).join(' · ');
      y = textBlock(g, block(description, measure, 14, { fill: color.secondary }), margin, y) + 4;
    }
    return y + margin;
  }

  function render(diagram, { selected, interactive = true, presentation = 'auto', citationIndex = null, showUncertain = false } = {}) {
    // This is a display preference only; never alter the saved facts.
    if (diagram.layout === 'network') {
      const display = item => {
        if (item.status !== 'uncertain') return item;
        const reported = ['claimed','disputed'].includes(item.reported_status) ? item.reported_status : '';
        const status = reported ? `reported_${reported}${showUncertain ? '' : '_hidden'}` : showUncertain ? 'uncertain' : '';
        return {...item, status, _originalStatus:'uncertain'};
      };
      diagram = { ...diagram, nodes: (diagram.nodes || []).map(display), edges: (diagram.edges || []).map(display) };
    }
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
    const scene = {
      svg, heading, interactive, top: 59 + title.height + subtitle.height,
      positions: new Map(), citationIndex
    };
    const graph = graphLayouts.has(diagram.layout);
    const ids = new Set((diagram.nodes || []).map(node => node.id));
    const relationEdges = diagram.layout === 'network' || diagram.layout === 'tree'
      ? (diagram.edges || []).filter(edge => ids.has(edge.from) && ids.has(edge.to)) : [];
    const supportsRelations = relationEdges.length > 0;
    let effectivePresentation = supportsRelations ? graphPresentation(diagram, relationEdges, presentation) : graph ? 'connections' : '';
    let bounds;
    if (effectivePresentation === 'relations') bounds = drawRelationRows(scene, diagram, relationEdges, minimumWidth);
    else if (graph) {
      const hasManualPositions = (diagram.nodes || []).some(node => Number.isFinite(node.x) || Number.isFinite(node.y));
      const fallbackToRelationRows = supportsRelations && presentation === 'auto' &&
        diagram.layout !== 'network' && !hasManualPositions;
      bounds = drawGraph(scene, diagram, minimumWidth, fallbackToRelationRows);
      if (!bounds) {
        effectivePresentation = 'relations';
        bounds = drawRelationRows(scene, diagram, relationEdges, minimumWidth);
      }
    } else if (diagram.layout === 'timeline') bounds = drawTimeline(scene, diagram, minimumWidth);
    else if (diagram.layout === 'periods') bounds = drawPeriods(scene, diagram, minimumWidth);
    else bounds = drawTable(scene, diagram, minimumWidth);
    const width = Math.ceil(bounds.width);
    const chartHeight = Math.max(500, bounds.height);
    const height = Math.ceil(citationIndex ? drawCitationIndex(scene, width, chartHeight) : chartHeight);
    if (!diagram.nodes?.length && !diagram.columns?.length) {
      textBlock(svg, block('图稿还没有可显示的元素', 500, 15, { fill: color.muted }), width / 2, scene.top + 72, { anchor: 'middle' });
    }
    drawHeader(scene, title, subtitle, width);
    svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
    svg.setAttribute('width', width);
    svg.setAttribute('height', height);
    if (interactive) setSelected(svg, selected);
    return { svg, positions: scene.positions, movable: graph && effectivePresentation !== 'relations',
      presentation: effectivePresentation, supportsRelations, hasAdditionalRelations: Boolean(bounds.hasAdditionalRelations),
      hasUnconnectedNodes: Boolean(bounds.hasUnconnectedNodes) };
  }

  function serialize(diagram, { presentation = 'auto', citationIndex = null, showUncertain = false } = {}) {
    return new XMLSerializer().serializeToString(render(diagram, { interactive: false, presentation, citationIndex, showUncertain }).svg);
  }

  async function exportBlob(doc, format, renderOptions) {
    const svg = new Blob([serialize(doc,renderOptions)], {type:'image/svg+xml;charset=utf-8'});
    if (format === 'svg') return svg;
    const url = URL.createObjectURL(svg);
    try {
      const image = new Image();
      await new Promise((resolve,reject) => {
        image.onload = resolve;
        image.onerror = () => reject(new Error('无法生成 PNG，请尝试导出 SVG'));
        image.src = url;
      });
      const width = image.naturalWidth;
      const height = image.naturalHeight;
      const scale = Math.min(2,8192 / Math.max(width,height),Math.sqrt(20000000 / (width * height)));
      const canvas = document.createElement('canvas');
      canvas.width = Math.max(1,Math.round(width * scale));
      canvas.height = Math.max(1,Math.round(height * scale));
      canvas.getContext('2d').drawImage(image,0,0,canvas.width,canvas.height);
      const blob = await new Promise(resolve => canvas.toBlob(resolve,'image/png'));
      if (!blob) throw new Error('无法生成 PNG，请尝试导出 SVG');
      return blob;
    } finally {
      URL.revokeObjectURL(url);
    }
  }

  window.StellaCaseVisualizationRenderer = { render, serialize, exportBlob, setSelected, isSourceColumn, sourceCellText, nodeType, nodeTypes };
})();
