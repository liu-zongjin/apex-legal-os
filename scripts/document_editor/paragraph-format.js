// Only the local dialog can add these properties to the native paragraph command.
export const paragraphProperties = Symbol('Stella paragraph properties');
export const twipsPerCm = 1440 / 2.54;
export const presets = {single:1, half:1.5, double:2};
const eastAsian = ['adjustRightInd','snapToGrid','kinsoku','wordWrap','overflowPunct',
  'topLinePunct','autoSpaceDE','autoSpaceDN'];
const enabled = val => !['0','false','off'].includes(val);
const round = n => Number(n.toFixed(3));

// A header rule is the bottom child of w:pBdr. The engine normally writes
// scalar properties only. Retain other edges and the container's attributes.
export function headerRule(edit,id,previous,create){
  const line=edit.attributes.bottom;
  const attributes=line==='nil'?{val:'nil'}:{val:line,sz:line==='thick'?'12':'6',space:'3',color:'auto'};
  const children=(previous?.children||[]).filter(n=>n.localName!=='bottom');
  const index=children.findIndex(n=>['right','between','bar'].includes(n.localName));
  children.splice(index<0?children.length:index,0,create({localName:'bottom',attributes},id+'.bottom'));
  return {...(previous||create({localName:'pBdr'},id)),children};
}

export function initialParagraph(ed, size) {
  const format = ed.surface.formatting();
  const {indent, disagrees={}, lineSpacing:line, paragraphFlags} = format;
  // These are the resolved properties of exactly the paragraphs the engine
  // will edit, including inherited styles and selections across table cells.
  const props = format[paragraphProperties].map(row =>
    new Map(row.map(p => [p.localName,p.attributes || {}])));
  function common(read) {
    if (!props.length) return null;
    const first = read(props[0]);
    return props.every(row => read(row) === first) ? first : null;
  }
  const model = {
    alignment:common(p=>p.get('jc')?.val==='distribute'?'distribute':null) ||
      (disagrees.alignment ? '' : format.alignment || 'left'),
    direction:disagrees.direction ? '' : format.direction || 'ltr',
    outlineLvl:common(p=>p.get('outlineLvl')?.val ?? '9') ?? '',
    textAlignment:common(p=>p.get('textAlignment')?.val || 'auto') ?? '',
    rule:disagrees.lineSpacing ? '' : (!line?'single':line.rule==='multiple' ?
      Object.keys(presets).find(k=>presets[k]===line.value) || 'multiple' : line.rule),
    line:disagrees.lineSpacing ? '' : line?.value ?? 1,
    tabStops:disagrees.tabStops ? null : format.tabStops || [],
    ...paragraphFlags
  };
  for (const key of eastAsian) {
    model[key] = common(p=>{
      const on = p.has(key) ? enabled(p.get(key).val) : key!=='topLinePunct';
      return key==='wordWrap' ? !on : on;
    });
  }
  for (const key of ['left','right','firstLine']) {
    const alt = {left:'start',right:'end',firstLine:'hanging'}[key];
    const special = key==='firstLine';
    const chars = common(p=>{
      const a=p.get('ind') || {};
      if (a[alt+'Chars']!=null) return Number(a[alt+'Chars'])*(special?-1:1);
      return a[key+'Chars']!=null ? Number(a[key+'Chars']) : undefined;
    });
    const length = indent ? (indent.mixed[key] ? null : indent[key]) : common(p=>{
      const a=p.get('ind') || {};
      return a[alt]!=null ? Number(a[alt])*(special?-1:1) : Number(a[key] || 0);
    });
    const offset = chars!=null ? chars/100 : length==null ? '' : round(length/(size*20));
    model[key] = special && offset!=='' ? Math.abs(offset) : offset;
    model[key+'Unit'] = '字符';
    if (special) model.indent = offset==='' ? '' : offset>0 ? 'first' : offset<0 ? 'hang' : 'none';
  }
  for (const key of ['before','after']) {
    const prop = key==='before' ? 'spaceBeforePt' : 'spaceAfterPt';
    const lines = common(p=>p.get('spacing')?.[key+'Lines']);
    model[key+'Unit'] = lines!=null ? '行' : '磅';
    model[key] = lines!=null ? Number(lines)/100 : lines===null || disagrees[prop] ? '' : format[prop] ?? 0;
  }
  return model;
}

export function unitPoints(unit, size, draft) {
  if (unit==='字符') return size;
  if (unit==='厘米') return twipsPerCm/20;
  if (unit==='行') return ['exact','atLeast'].includes(draft.rule) ?
    Number(draft.line) || size : size * (Number(draft.line) || 1);
  return 1;
}

export function paragraphCommand(original, draft, size) {
  const changed = key => draft[key]!=='' && draft[key]!==original[key];
  const result = {}, extra = [];
  const add = (localName, val) => extra.push({localName,attributes:{val:String(val)}});
  if (changed('alignment')) {
    if (draft.alignment==='distribute') add('jc','distribute');
    else result.alignment=draft.alignment;
  }
  for (const key of ['direction','keepLines','keepNext','widowControl','pageBreakBefore','contextualSpacing','tabStops']) {
    if (changed(key)) result[key]=draft[key];
  }
  for (const key of ['outlineLvl','textAlignment']) if (changed(key)) add(key,draft[key]);
  for (const key of eastAsian) {
    if (changed(key)) add(key, Number(key==='wordWrap' ? !draft[key] : draft[key]));
  }
  const spacing={};
  for (const key of ['before','after']) {
    if (draft[key]==='' || !(changed(key)||changed(key+'Unit'))) continue;
    if (draft[key+'Unit']==='行') {
      spacing[key+'Lines']=String(Math.round(draft[key]*100));
      spacing[key+'Autospacing']='0';
      spacing[key]=null;
    } else result[key==='before'?'spaceBeforePt':'spaceAfterPt']=Number(draft[key]);
  }
  if (Object.keys(spacing).length) extra.push({localName:'spacing',attributes:spacing,mergeAttributes:true});
  if (changed('rule')||changed('line')) {
    if (!draft.rule || !Number(draft.line)) throw Error('请选择行距类型并填写大于零的设置值。');
    result.lineSpacing = presets[draft.rule] ? {rule:'multiple',value:presets[draft.rule]} :
      {rule:draft.rule,value:Number(draft.line)};
  }
  const ind={};
  for (const key of ['left','right','firstLine']) {
    const special=key==='firstLine';
    if (!changed(key) && !changed(key+'Unit') && !(special && changed('indent'))) continue;
    if (special && !draft.indent) continue;
    if (special && draft.indent==='none') { result.indentFirstLineTwips=0; continue; }
    if (draft[key]==='') {
      if (special && changed('indent')) throw Error('请填写首行或悬挂缩进的度量值。');
      continue;
    }
    const unit=draft[key+'Unit'], hang=special && draft.indent==='hang';
    const twips=Math.round(draft[key]*unitPoints(unit,size,draft)*20);
    const name={left:'indentLeftTwips',right:'indentRightTwips',firstLine:'indentFirstLineTwips'}[key];
    result[name]=hang ? -twips : twips;
    // The native writer clears stale character attributes first. Keep the
    // chosen Word unit as well as the physical fallback for other readers.
    if (unit==='字符' && twips) ind[(hang?'hanging':key)+'Chars']=String(Math.round(draft[key]*100));
  }
  if (Object.keys(ind).length) extra.push({localName:'ind',attributes:ind,mergeAttributes:true});
  if (extra.length) result[paragraphProperties]=extra;
  return Reflect.ownKeys(result).length ? result : null;
}
