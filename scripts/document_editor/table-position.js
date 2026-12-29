// Positions are strings in centimetres while editing. Do not rewrite untouched
// coordinates: a displayed hundredth of a centimetre spans several WML twips.
export const horizontal={left:'左侧',center:'居中',right:'右侧',inside:'内侧',outside:'外侧',offset:'绝对位置'};
export const vertical={top:'顶部',center:'居中',bottom:'底部',inside:'内侧',outside:'外侧',offset:'绝对位置'};
export const distances={topFromText:'上',leftFromText:'左',bottomFromText:'下',rightFromText:'右'};
export const centimeters=n=>String(Math.round(Number(n)*254/1440)/100);
function length(value,signed=false){
  const twips=Math.round(Number(value)*1440/2.54);
  if(!String(value).trim()||!Number.isInteger(twips)||twips<(signed?-31680:0)||twips>31680)
    throw Error(signed?'请输入 −55.88 至 55.88 厘米之间的位置。':'请输入 0 至 55.88 厘米之间的正文间距。');
  return String(twips);
}
export function readTablePosition(table){
  const w=table.namespaceUri;
  const child=(node,key)=>node?.children.find(n=>n.namespaceUri===w&&n.localName===key);
  const attr=(node,key)=>node?.attributes.find(a=>a.namespaceUri===w&&a.localName===key)?.value;
  const pr=child(table,'tblPr'),floating=child(pr,'tblpPr'),indent=child(pr,'tblInd');
  const val=key=>attr(child(pr,key),'val');
  const pos=key=>attr(floating,key);
  return {
    width:'',rowHeight:'',columnWidth:'',align:val('jc')||'left',
    indent:attr(indent,'type')==='dxa'?centimeters(attr(indent,'w')||0):'0',
    wrap:!!floating,overlap:val('tblOverlap')!=='never',
    xAnchor:pos('horzAnchor')||'text',yAnchor:pos('vertAnchor')||(floating?'margin':'text'),
    xMode:pos('tblpXSpec')||(pos('tblpX')!=null?'offset':'left'),
    yMode:pos('tblpYSpec')||'offset',x:centimeters(pos('tblpX')||0),y:centimeters(pos('tblpY')||0),
    ...Object.fromEntries(Object.keys(distances).map(key=>[key,centimeters(pos(key)||0)])),
    caption:val('tblCaption')||'',description:val('tblDescription')||''
  };
}

export function placementPatch(before,data){
  const patch={};
  const changed=key=>before[key]!==data[key];
  if(!data.wrap&&data.align==='left'&&changed('indent'))patch.indent=length(data.indent,true);
  for(const key of ['caption','description'])if(changed(key)){
    if(typeof data[key]!=='string'||/[\x00-\x08\x0b\x0c\x0e-\x1f]/.test(data[key]))throw Error('替代文字包含无效字符。');
    patch[key]=data[key];
  }
  if(!data.wrap){
    if(before.wrap)patch.floating=null;
  }else{
    const attrs={};
    const edit=key=>!before.wrap||changed(key);
    for(const [axis,modes,anchor] of [['x',horizontal,'horzAnchor'],['y',vertical,'vertAnchor']]){
      const base=axis+'Anchor',mode=axis+'Mode',offset='tblp'+axis.toUpperCase();
      if(edit(base)){
        if(!['text','margin','page'].includes(data[base]))throw Error('请选择定位基准。');
        attrs[anchor]=data[base];
      }
      if(edit(mode)||(data[mode]==='offset'&&edit(axis))){
        if(!Object.hasOwn(modes,data[mode]))throw Error('请选择有效的定位方式。');
        if(data[mode]==='offset')attrs[offset]=length(data[axis],true);
        else attrs[offset+'Spec']=data[mode];
      }
    }
    for(const key of Object.keys(distances))if(edit(key))attrs[key]=length(data[key]);
    if(Object.keys(attrs).length)patch.floating=attrs;
    if(edit('overlap'))patch.overlap=data.overlap?'overlap':'never';
  }
  return Object.keys(patch).length?patch:undefined;
}

export function writeTablePosition(table,patch,{child,make,merge,put,ns}){
  const remove=name=>{
    const pr=child(table,'tblPr'),node=child(pr,name);
    if(node)table={...table,children:table.children.map(c=>c===pr?
      {...pr,children:pr.children.filter(p=>p!==node)}:c)};
  };
  const set=(key,attrs,omit=[])=>{
    const node=merge(child(table,'tblPr')??make('tblPr'),key,attrs);
    table=put(table,'tblPr',{...node,attributes:node.attributes.filter(a=>
      a.namespaceUri!==ns||!omit.includes(a.localName))});
  };
  if(patch.indent!==undefined)set('tblInd',{type:'dxa',w:patch.indent});
  for(const [field,name] of [['caption','tblCaption'],['description','tblDescription']]){
    if(patch[field]!==undefined)patch[field]?set(name,{val:patch[field]}):remove(name);
  }
  if(patch.floating===null){
    remove('tblpPr');
    remove('tblOverlap');
  }else{
    const attrs=patch.floating;
    if(attrs){
      const omit=[];
      for(const offset of ['tblpX','tblpY']){
        if(offset in attrs)omit.push(offset+'Spec');
        if(offset+'Spec' in attrs)omit.push(offset);
      }
      set('tblpPr',attrs,omit);
    }
    if(patch.overlap)set('tblOverlap',{val:patch.overlap});
  }
  return table;
}
