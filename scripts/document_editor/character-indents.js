// Word's *Chars attributes measure hundredths of a character. The layout
// engine reads twentieths of a point. Supply lengths only to the line breaker,
// leaving the original XML, undo operations and exported DOCX untouched.
const fields = ['firstLine', 'hanging', 'left', 'right', 'start', 'end'];

export function characterIndents(properties, getSize) {
  let size, result;
  for (const [index, prop] of properties.entries()) {
    if (prop.localName !== 'ind' || !prop.attributes) continue;
    const attrs = prop.attributes;
    let lengths;
    for (const key of fields) {
      const value = attrs[key + 'Chars'];
      if (value === undefined || !/^-?\d+$/.test(value)) continue;
      // A matching non-zero physical length has already been resolved by
      // the authoring application (including custom document grid widths).
      if (Number(attrs[key])) continue;
      size ??= getSize();
      if (!(size > 0)) return properties;
      lengths ??= {...attrs};
      lengths[key] = String(Math.round(Number(value) * size / 5));
    }
    if (lengths) {
      result ??= properties.slice();
      result[index] = {...prop, attributes:lengths};
    }
  }
  return result || properties;
}

// Synthetic bold changes the stroke, not the advance of these fixed-pitch
// Chinese faces. Widening every glyph breaks justified headings one Han early.
export function fixedAdvance(font) {
  return /^(?:黑体|SimHei|仿宋|FangSong|宋体|SimSun|楷体|KaiTi)(?:_GB2312)?$/i.test(font);
}

// In legacy Chinese documents with explicit no-compression, hanging punctuation
// would place a full mark beyond the physical margin. Keep the prohibited
// line-start mark with its preceding glyph. Never change the stored w:pPr.
const hanLines = new WeakSet();
export function strictLineEnd(properties, settings) {
  return settings?.legacyLineEndPunctuation && settings.compression === 'doNotCompress' && hanLines.has(properties);
}
export function chineseLineEnd(properties, paragraph) {
  let han = false, mark = false, kana = false;
  function visit(node) {
    if (node.kind === 'textValue') {
      han ||= /\p{Script=Han}/u.test(node.value);
      mark ||= /[，。！？：；、）》】]/.test(node.value);
      kana ||= /[\u3040-\u30ff]/.test(node.value);
    } else if (node.kind !== 'deletedText') {
      node.children?.forEach(visit);
    }
  }
  visit(paragraph);
  if (!han || !mark || kana) return properties;
  if (!properties.some(p => p.localName === 'overflowPunct')) {
    return [...properties, {localName:'overflowPunct', attributes:{val:'0'}}];
  }
  const resolved = properties.slice();
  hanLines.add(resolved);
  return resolved;
}
