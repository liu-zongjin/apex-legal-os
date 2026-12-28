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
