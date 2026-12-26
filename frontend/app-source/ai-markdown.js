
function escapeHtml(str) {
  return String(str || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;');
}

/**
 * 安全渲染 AI 回答中的常用 Markdown。
 * 原始 HTML 一律转义，仅生成这里明确允许的结构，适合原生壳离线使用。
 */
function renderAskMarkdown(text, standalone = false) {
  const source = String(text || '').replace(/\r\n?/g, '\n').trim();
  if (!source) return '';

  const renderInline = rawValue => {
    let value = String(rawValue || '').replace(/\u0000/g, '');
    const protectedParts = [];
    const protect = html => {
      const token = `\u0000ASKMD${protectedParts.length}\u0000`;
      protectedParts.push(html);
      return token;
    };

    value = value.replace(/`([^`\n]+)`/g, (_, code) => protect(`<code>${escapeHtml(code)}</code>`));
    value = value.replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/gi, (_, label, url) => {
      const safeUrl = escapeHtml(url);
      if (!standalone && label === '查看原文' && getWikiCaseSource(url)) {
        return protect(`<button type="button" class="btn-secondary" data-wiki-url="${safeUrl}" onclick="openAskWebSource(this.dataset.wikiUrl)">查看原文</button> <a href="${safeUrl}" target="_blank" rel="noopener noreferrer">维基文库原站</a>`);
      }
      return protect(`<a href="${safeUrl}" target="_blank" rel="noopener noreferrer">${escapeHtml(label)}</a>`);
    });
    // Task reports often include bare URLs with underscores and Chinese punctuation.
    if (standalone) value = value.replace(/https?:\/\/[^\s<>"'\x60\u0000，。；：、！？（）【】《》“”*]+/gi, match => {
      const url = match.replace(/[.,;!?)\]]+$/, '');
      const safe = escapeHtml(url);
      return protect('<a href="' + safe + '" target="_blank" rel="noopener noreferrer">' + safe + '</a>') + match.slice(url.length);
    });
    value = escapeHtml(value)
      .replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>')
      .replace(/__([^_\n]+)__/g, '<strong>$1</strong>')
      .replace(/~~([^~\n]+)~~/g, '<del>$1</del>')
      .replace(/(^|[^*])\*([^*\n]+)\*/g, '$1<em>$2</em>')
      .replace(/(^|[^_])_([^_\n]+)_/g, '$1<em>$2</em>');
    if (!standalone) value = value
      .replace(/\[FILE:(\d+)\]/gi, '<span class="ask-file-ref" role="button" tabindex="0" data-file-kind="FILE" data-file-n="$1" title="点击定位到对应引用来源">[文件 $1]</span>')
      .replace(/【依据(\d+)】/g, '<span class="ask-file-ref" role="button" tabindex="0" data-file-kind="DB" data-file-n="$1" title="查看回答依据">依据 $1</span>')
      .replace(/\[WEB:(\d+)\]/gi, '<span class="ask-file-ref" role="button" tabindex="0" data-file-kind="WEB" data-file-n="$1" title="点击定位到对应网页来源">[网页 $1]</span>');
    return value.replace(/\u0000ASKMD(\d+)\u0000/g, (_, index) => protectedParts[index]);
  };

  const splitTableRow = line => {
    let value = line.trim();
    if (value.startsWith('|')) value = value.slice(1);
    if (value.endsWith('|')) value = value.slice(0, -1);
    // Match the Word writer: escaped pipes and pipes inside code are cell content.
    const cells = [''];
    for (const match of value.matchAll(/\x60[^\x60]*\x60|\\.|\||[^\x60\\|]+|./g)) {
      const token = match[0];
      if (token === '|') cells.push('');
      else cells[cells.length - 1] += token === '\\|' ? '|' : token;
    }
    return cells.map(cell => cell.trim());
  };
  const isTableDivider = line => {
    if (!line.includes('|')) return false;
    const cells = splitTableRow(line);
    return cells.length <= 63 && cells.every(cell => /^:?-+:?$/.test(cell));
  };
  const isBlockStart = (lines, index) => {
    const line = lines[index] || '';
    if (!line.trim()) return true;
    if (/^\s*```/.test(line) || /^\s{0,3}#{1,6}\s+/.test(line) || /^\s{0,3}>/.test(line)) return true;
    if (/^\s{0,3}([-+*•])\s+/.test(line) || /^\s{0,3}\d+[.)、]\s+/.test(line)) return true;
    if (/^\s{0,3}((\*\s*){3,}|(-\s*){3,}|(_\s*){3,})$/.test(line)) return true;
    return line.includes('|') && index + 1 < lines.length && isTableDivider(lines[index + 1]);
  };

  const lines = source.split('\n');
  const output = [];
  let index = 0;
  while (index < lines.length) {
    const rawLine = lines[index];
    const trimmed = rawLine.trim();
    if (!trimmed) { index += 1; continue; }

    const fence = rawLine.match(/^\s*```\s*([\w+-]*)\s*$/);
    if (fence) {
      const codeLines = [];
      index += 1;
      while (index < lines.length && !/^\s*```\s*$/.test(lines[index])) {
        codeLines.push(lines[index]);
        index += 1;
      }
      if (index < lines.length) index += 1;
      const language = fence[1] ? ` data-language="${escapeHtml(fence[1])}"` : '';
      output.push(`<pre><code${language}>${escapeHtml(codeLines.join('\n'))}</code></pre>`);
      continue;
    }

    const heading = rawLine.match(/^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$/);
    if (heading) {
      const level = heading[1].length;
      output.push(`<h${level}>${renderInline(heading[2])}</h${level}>`);
      index += 1;
      continue;
    }

    if (/^\s{0,3}((\*\s*){3,}|(-\s*){3,}|(_\s*){3,})$/.test(rawLine)) {
      output.push('<hr>');
      index += 1;
      continue;
    }

    if (rawLine.includes('|') && index + 1 < lines.length && isTableDivider(lines[index + 1]) &&
        splitTableRow(rawLine).length === splitTableRow(lines[index + 1]).length) {
      const headers = splitTableRow(rawLine);
      const alignments = splitTableRow(lines[index + 1]).map(cell => {
        if (cell.startsWith(':') && cell.endsWith(':')) return 'center';
        if (cell.endsWith(':')) return 'right';
        return 'left';
      });
      index += 2;
      const rows = [];
      while (index < lines.length && lines[index].trim() && lines[index].includes('|')) {
        const row = splitTableRow(lines[index]);
        if (row.length !== headers.length) break;
        rows.push(row);
        index += 1;
      }
      const headerHtml = headers.map((cell, cellIndex) => `<th style="text-align:${alignments[cellIndex] || 'left'}">${renderInline(cell)}</th>`).join('');
      const rowsHtml = rows.map(row => `<tr>${headers.map((_, cellIndex) => `<td style="text-align:${alignments[cellIndex] || 'left'}">${renderInline(row[cellIndex] || '')}</td>`).join('')}</tr>`).join('');
      output.push(`<div class="ask-markdown-table-wrap"><table><thead><tr>${headerHtml}</tr></thead><tbody>${rowsHtml}</tbody></table></div>`);
      continue;
    }

    if (/^\s{0,3}>/.test(rawLine)) {
      const quoteLines = [];
      while (index < lines.length && /^\s{0,3}>/.test(lines[index])) {
        quoteLines.push(lines[index].replace(/^\s{0,3}>\s?/, ''));
        index += 1;
      }
      output.push(`<blockquote>${quoteLines.map(renderInline).join('<br>')}</blockquote>`);
      continue;
    }

    const unordered = rawLine.match(/^\s{0,3}[-+*•]\s+(.+)$/);
    const ordered = rawLine.match(/^\s{0,3}\d+[.)、]\s+(.+)$/);
    if (unordered || ordered) {
      const tag = unordered ? 'ul' : 'ol';
      const startNumber = ordered ? Number(rawLine.match(/^\s*(\d+)/)[1]) : 1;
      const startAttribute = Number.isSafeInteger(startNumber) && startNumber > 1 ? ` start="${startNumber}"` : '';
      const items = [];
      const itemPattern = unordered ? /^\s{0,3}[-+*•]\s+(.+)$/ : /^\s{0,3}\d+[.)、]\s+(.+)$/;
      while (index < lines.length) {
        const match = lines[index].match(itemPattern);
        if (!match) break;
        items.push(`<li>${renderInline(match[1])}</li>`);
        index += 1;
      }
      output.push(`<${tag}${startAttribute}>${items.join('')}</${tag}>`);
      continue;
    }

    const paragraphLines = [trimmed];
    index += 1;
    while (index < lines.length && lines[index].trim() && !isBlockStart(lines, index)) {
      paragraphLines.push(lines[index].trim());
      index += 1;
    }
    output.push(`<p>${paragraphLines.map(renderInline).join('<br>')}</p>`);
  }
  return output.join('');
}
