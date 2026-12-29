// Retain native DOCX bytes independently from the reader projection. Web
// articles keep their source wrappers and image mappings in the HTML codec.
import {blankDocumentBytes} from '@docx-editor.dev/core';
import {formatNumFmt} from '@docx-editor.dev/core/layout';
import {packDocx} from './docx-zip.js';
import {unzipSync,strFromU8,strToU8} from 'fflate';
import {articleImages} from './article-images.js';
import {maxFontSizePt} from './font-sizes.js';

const W='http://schemas.openxmlformats.org/wordprocessingml/2006/main';
const R='http://schemas.openxmlformats.org/officeDocument/2006/relationships';
const W14='http://schemas.microsoft.com/office/word/2010/wordml';
const main='word/document.xml', relFile='word/_rels/document.xml.rels';
const xmlHeader='<?xml version="1.0" encoding="UTF-8" standalone="yes"?>';
const escape=s=>String(s).replace(/[\x00-\x08\x0B-\x0C\x0E-\x1F\uFFFE\uFFFF]/g,'')
  .replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
const attr=(el,name='val')=>el?.getAttributeNS(W,name);
const child=(el,name)=>el&&Array.from(el.children).find(n=>n.localName===name);
const val=(el,name)=>attr(child(el,name));
const all=(el,name)=>Array.from(el.getElementsByTagNameNS(W,name));
const parseXML=xml=>{
  const tree=new DOMParser().parseFromString(xml,'application/xml');
  if(tree.querySelector('parsererror'))throw Error('无法解析正文，请导出 DOCX 保留修改。');
  return tree;
};
const parse=bytes=>parseXML(strFromU8(bytes));
const highlights={
  yellow:'FFF2A8',green:'00FF00',cyan:'00FFFF',magenta:'FF00FF',blue:'0000FF',red:'FF0000',
  darkBlue:'000080',darkCyan:'008080',darkGreen:'008000',darkMagenta:'800080',darkRed:'800000',
  darkYellow:'808000',darkGray:'808080',lightGray:'C0C0C0',black:'000000',white:'FFFFFF',
};
const hex=value=>/^[\da-f]{6}$/i.test(value||'')?value.toUpperCase():'';
const ctx=document.createElement('canvas').getContext('2d');
function color(value){
  if(!value||!ctx||!CSS.supports('color',value)||/^(var|currentColor|transparent)/i.test(value))return '';
  ctx.fillStyle='rgba(0,0,0,0)';
  ctx.fillStyle=value;
  return hex(ctx.fillStyle.slice(1));
}
function points(value){
  const n=parseFloat(value);
  if(!Number.isFinite(n))return 0;
  return n*({pt:1,px:.75,em:12,rem:12,cm:72/2.54,mm:7.2/2.54}[/[a-z]+$/i.exec(value)?.[0]]||0);
}
function textStyle(node,parent={},s=node.style){
  const tag=node.localName, run={...parent};
  if(tag==='strong'||tag==='b'||tag==='th'||s.fontWeight==='bold'||Number(s.fontWeight)>=600)run.b=true;
  if(s.fontWeight==='normal'||s.fontWeight==='400')run.b=false;
  if(tag==='em'||tag==='i'||s.fontStyle==='italic')run.i=true;
  if(s.fontStyle==='normal')run.i=false;
  if(s.letterSpacing)run.space=Math.round(points(s.letterSpacing)*20);
  if(tag==='u'||s.textDecorationLine.includes('underline'))run.u=true;
  if(tag==='del'||tag==='s'||s.textDecorationLine.includes('line-through'))run.strike=true;
  if(tag==='mark')run.bg='FFF2A8';
  if(tag==='sup'||tag==='sub')run.vertical=tag==='sup'?'superscript':'subscript';
  run.bg=color(s.backgroundColor)||run.bg;
  run.color=color(s.color||node.getAttribute('color'))||run.color;
  const family=(s.fontFamily||node.getAttribute('face')||'').split(',')[0].replace(/["']/g,'').trim();
  if(family)run.family=family.slice(0,100);
  const size=points(s.fontSize);
  if(size>0)run.size=Math.min(maxFontSizePt*2,Math.max(2,Math.round(2*size)));
  return run;
}
function runProperties(s){
  let xml='';
  if(s.family){
    const name=escape(s.family);
    xml+='<w:rFonts w:ascii="'+name+'" w:hAnsi="'+name+'" w:eastAsia="'+name+'"/>';
  }
  for(const key of ['b','i','strike'])if(s[key]!==undefined)xml+='<w:'+key+(s[key]?'':' w:val="0"')+'/>';
  if(s.color)xml+='<w:color w:val="'+s.color+'"/>';
  if(s.space)xml+='<w:spacing w:val="'+s.space+'"/>';
  if(s.size)xml+='<w:sz w:val="'+s.size+'"/>';
  if(s.bg==='FFF2A8'||s.bg==='FFFF00')xml+='<w:highlight w:val="yellow"/>';
  if(s.u)xml+='<w:u w:val="single"/>';
  if(s.bg&&!['FFF2A8','FFFF00'].includes(s.bg))xml+='<w:shd w:val="clear" w:fill="'+s.bg+'"/>';
  if(s.vertical)xml+='<w:vertAlign w:val="'+s.vertical+'"/>';
  return xml?'<w:rPr>'+xml+'</w:rPr>':'';
}
const allowedLink=href=>/^(https?:\/\/|mailto:|#|\/(?!\/))/i.test(href||'')&&!/[\u0000-\u001f\\]/.test(href);
const blocks='p,div,h1,h2,h3,h4,h5,h6,ul,ol,li,blockquote,pre,table,figure,figcaption,dl,dt,dd,hr';
const dims=['top','right','bottom','left'];
const unsupported=()=>{throw Error('文章格式超出知识库支持范围，请先导出 DOCX，或撤销后再保存。')};
function unsupportedSource(reason){
  throw Error('本文包含'+reason+'，暂不支持编辑。关闭编辑器可返回阅读页。');
}

// The renderer accepts self-contained snapshots only. Flatten links to their
// visible runs for proofing. Keep live links in the article and DOCX export.
export function articleProof(bytes){
  // Most articles need no rewrite. Avoid inflating their pictures and fonts
  // just to find out whether the document has external links.
  const relations=unzipSync(bytes,{filter:({name})=>name===relFile})[relFile];
  if(!relations)return bytes;
  const rels=parse(relations);
  const links=new Set();
  for(const rel of Array.from(rels.documentElement.children)){
    if(rel.getAttribute('Type')!==R+'/hyperlink')continue;
    links.add(rel.getAttribute('Id'));
    rel.remove();
  }
  if(!links.size)return bytes;
  const parts=unzipSync(bytes);
  const body=parse(parts[main]);
  for(const link of all(body,'hyperlink')){
    if(links.has(link.getAttributeNS(R,'id')))link.replaceWith(...link.childNodes);
  }
  const writer=new XMLSerializer();
  parts[main]=strToU8(writer.serializeToString(body));
  parts[relFile]=strToU8(writer.serializeToString(rels));
  return packDocx(parts);
}

export function encodeDocx(bytes){
  if(bytes.toBase64)return bytes.toBase64();
  let raw='';
  for(let start=0;start<bytes.length;start+=16384)raw+=String.fromCharCode(...bytes.subarray(start,start+16384));
  return btoa(raw);
}

function decodeDocx(encoded){
  if(Uint8Array.fromBase64)return Uint8Array.fromBase64(encoded);
  // Uint8Array.from(string, ...) collects the entire character iterator first.
  const raw=atob(encoded),bytes=new Uint8Array(raw.length);
  for(let i=0;i<raw.length;i++)bytes[i]=raw.charCodeAt(i);
  return bytes;
}

export async function articleDocument({html,id,margins,styles,imageSources,native,package:encoded}){
  const original=encoded?decodeDocx(encoded):null;
  if(original && native){
    // Reading HTML intentionally omits page furniture. It must never be used
    // to regenerate an imported Word file on the next load.
    return {bytes:original,placeholders:0,hasOutline:false,read:()=>({html,margins,native:true})};
  }
  const input=document.createElement('template');
  input.innerHTML=html;
  const root=input.content, dom=root.ownerDocument;
  if(root.querySelector('.pdf-page-gallery,.article-pdf-recovery'))unsupportedSource('扫描页');
  if(root.querySelector('input'))unsupportedSource('表单控件');
  if(root.querySelector('table table'))unsupportedSource('嵌套表格');
  // Sanitized HTML and its computed typography travel separately.
  const computed=new WeakMap();
  const elements=root.querySelectorAll('*');
  if(styles?.nodes.length===elements.length){
    elements.forEach((node,i)=>{
      const css=styles.nodes[i];
      if(css?.tag===node.localName)computed.set(node,css);
    });
  }
  const marks=(node,parent)=>textStyle(node,parent,computed.get(node));
  const normal=styles?.base?textStyle(dom.createElement('p'),{},styles.base):{};
  const parts=unzipSync(blankDocumentBytes({language:'zh-CN'}));
  const relations=[], sources=new Map(), lists=new Map(), tables=new Map(), nestedLists=new Set();
  const margin=k=>Math.round((margins[k]||2.54)*1440/2.54);
  const pageWidth=11906,pageHeight=16838; // A4 in twips, 15 per CSS pixel
  const images=await articleImages(root,parts,relation,{
    width:(pageWidth-margin('left')-margin('right'))/15,
    height:(pageHeight-margin('top')-margin('bottom'))/15,
  },imageSources);
  imageSources?.clear();
  function relation(type,target){
    const key='rId'+(relations.length+2);
    relations.push('<Relationship Id="'+key+'" Type="'+R+'/'+type+'" Target="'+escape(target)+'"'+
      (type==='hyperlink'?' TargetMode="External"':'')+'/>');
    return key;
  }
  function inline(node,style,pre){
    if(node.nodeType===3){
      const value=pre?node.data:node.data.replace(/[\r\n]+/g,' ');
      if(!value)return '';
      const body=value.split(/(\n|\t)/).filter(Boolean).map(t=>t==='\n'?'<w:br/>':t==='\t'?'<w:tab/>':
        '<w:t xml:space="preserve">'+escape(t)+'</w:t>').join('');
      return '<w:r>'+runProperties(style)+body+'</w:r>';
    }
    if(node.nodeType!==1)return '';
    if(node.localName==='img')return images.drawing(node);
    if(node.localName==='br')return '<w:r><w:br/></w:r>';
    const next=marks(node,style);
    const content=Array.from(node.childNodes,n=>inline(n,next,pre)).join('');
    const href=node.getAttribute('href');
    if(node.localName==='a'&&allowedLink(href)){
      return '<w:hyperlink r:id="'+relation('hyperlink',href)+'">'+content+'</w:hyperlink>';
    }
    return content;
  }
  // A web list can restart numbering on any item. Show its actual markers in
  // one Word paragraph, then retain the original HTML tree when it is intact.
  function nestedRuns(list,style,depth=0){
    const lines=[];
    const format={A:'upperLetter',a:'lowerLetter',I:'upperRoman',i:'lowerRoman'}[list.type]||'decimal';
    let number=list.reversed&&!list.hasAttribute('start')?list.children.length:list.start;
    for(const li of list.children){
      if(!li.matches('li')||li.querySelector('table,p+p'))unsupportedSource('复杂列表');
      if(li.hasAttribute('value'))number=li.value;
      const marker=li.dataset.listLabel||(list.localName==='ul'?'•':formatNumFmt(format,number)+'.');
      const item=marks(li,style);
      let line=inline(dom.createTextNode('　'.repeat(depth)+marker+' '),item);
      for(const n of li.childNodes){
        if(n.matches?.('ol,ul'))line+='<w:r><w:br/></w:r>'+nestedRuns(n,marks(n,item),depth+1);
        else{
          if(n.querySelector?.('ol,ul'))unsupportedSource('复杂列表');
          line+=inline(n,item);
        }
      }
      lines.push(line);
      number+=list.reversed?-1:1;
    }
    return lines.join('<w:r><w:br/></w:r>');
  }
  function paragraph(node,path,style,list){
    const key=(0x4a000001+sources.size).toString(16).toUpperCase();
    const tag=node.localName,s=computed.get(node)||node.style;
    const level=!list && (s.outline || (!computed.has(node) && /^h[1-6]$/.test(tag) && Number(tag[1])));
    const heading=level?'Heading'+Math.max(1,Math.min(6,level)):'';
    sources.set(key,{node,path,style,heading});
    let props=heading?'<w:pStyle w:val="'+heading+'"/>':'';
    if(list)props+='<w:numPr><w:ilvl w:val="0"/><w:numId w:val="'+list+'"/></w:numPr>';
    if(tag==='hr')props+='<w:pBdr><w:bottom w:val="single" w:sz="6" w:color="888888"/></w:pBdr>';
    const spacing=[];
    for(const [field,length] of [['before',s.marginTop],['after',s.marginBottom]]){
      if(length)spacing.push('w:'+field+'="'+Math.max(0,Math.round(20*points(length)))+'"');
    }
    // A fixed line box clips a tall inline drawing in Word and in the editor.
    const lineRule=node.querySelector('img')?'atLeast':'exact';
    if(points(s.lineHeight)>0)spacing.push('w:line="'+Math.round(20*points(s.lineHeight))+'" w:lineRule="'+lineRule+'"');
    else if(Number(s.lineHeight)>0)spacing.push('w:line="'+Math.round(240*Number(s.lineHeight))+'" w:lineRule="auto"');
    if(spacing.length)props+='<w:spacing '+spacing.join(' ')+'/>';
    const left=Math.round(20*(points(s.marginLeft)+points(s.paddingLeft)));
    const right=Math.round(20*(points(s.marginRight)+points(s.paddingRight)));
    const indent=Math.round(20*points(s.textIndent));
    if(left||right||indent)props+='<w:ind w:left="'+left+'" w:right="'+right+'" w:'+(indent<0?'hanging':'firstLine')+'="'+Math.abs(indent)+'"/>';
    const align={center:'center',left:'left',right:'right',justify:'both',end:'right'}[s.textAlign];
    if(align)props+='<w:jc w:val="'+align+'"/>';
    const runs=nestedLists.has(node)?nestedRuns(node,style)
      :node.childNodes.length===1&&node.firstChild.localName==='br'?''
      :Array.from(node.childNodes,n=>inline(n,style,tag==='pre')).join('');
    if(!runs)props+=runProperties(style);
    return '<w:p w14:paraId="'+key+'"><w:pPr>'+props+'</w:pPr>'+runs+'</w:p>';
  }
  function flow(container,path=[],style={}){
    let output='',loose=[];
    function flush(){
      if(loose.some(n=>n.nodeType===1||n.textContent.trim())){
        const p=dom.createElement('p');
        p.append(...loose);
        output+=paragraph(p,path,style);
      }
      loose=[];
    }
    for(const node of Array.from(container.childNodes)){
      if(node.nodeType!==1||!node.matches(blocks)){loose.push(node);continue}
      flush();
      const next=marks(node,style);
      if(node.localName==='table')output+=table(node,path,next);
      else if(node.matches('ul,ol')){
        if(node.querySelector('ol,ul')){
          nestedLists.add(node);
          output+=paragraph(node,path,next);
          continue;
        }
        const list=lists.size+1;
        lists.set(list,node);
        for(const li of node.children){
          if(!li.matches('li')||li.querySelector('p+p,table'))unsupportedSource('复杂列表');
          output+=paragraph(li,[...path,node],marks(li,next),list);
        }
      }else if(node.matches('div,figure,dl')||node.querySelector(blocks)){
        output+=flow(node,[...path,node],next);
      }else output+=paragraph(node,path,next);
    }
    flush();
    return output;
  }
  function table(node,path,style){
    const rows=Array.from(node.rows), spanning=[];
    // Keep the original cells, including cells containing bare text without a paragraph.
    // Imported layout tables may have a caption containing only <div><p><br>.
    // Keep that markup on the table without adding a blank Word paragraph.
    const cap=node.caption;
    const caption=cap&&(cap.textContent.trim()||cap.querySelector('img,hr'))?cap:null;
    const origin={node:node.cloneNode(true),path,caption};
    let title='';
    if(caption){
      const text=marks(caption,style);
      title=caption.querySelector(blocks)?flow(caption,[caption],text):paragraph(caption,[],text);
    }
    const start=sources.size;
    let cols=1;
    const data=rows.map(row=>{
      let index=0, cells='';
      function cell(span,merge,body){
        const tc=(span>1?'<w:gridSpan w:val="'+span+'"/>':'')+(merge?'<w:vMerge w:val="'+merge+'"/>':'');
        cells+='<w:tc><w:tcPr>'+tc+'</w:tcPr>'+(body||'<w:p/>')+'</w:tc>';
        index+=span;
      }
      function continuations(){
        while(spanning[index]?.left){
          const entry=spanning[index];entry.left--;
          cell(entry.width,'continue');
        }
      }
      for(const td of row.cells){
        continuations();
        if(td.colSpan>100||td.rowSpan===0)unsupportedSource('特殊合并单元格');
        if(td.rowSpan>1)spanning[index]={width:td.colSpan,left:td.rowSpan-1};
        cell(td.colSpan,td.rowSpan>1?'restart':'',flow(td,[],marks(td,style)));
      }
      continuations();cols=Math.max(cols,index);
      return '<w:tr>'+cells+'</w:tr>';
    }).join('');
    if(title&&start===sources.size)unsupportedSource('带表题的空表格');
    for(let i=start;i<sources.size;i++)tables.set((0x4a000001+i).toString(16).toUpperCase(),origin);
    // Web pages also use borderless tables to position illustrations.
    const border=rows.length&&rows.every(row=>Array.from(row.cells).every(td=>td.style.borderStyle==='none'))
      ?'w:val="nil"':'w:val="single" w:sz="4" w:color="B5B5B5"';
    const borders=['top','left','bottom','right','insideH','insideV'].map(side=>'<w:'+side+' '+border+'/>').join('');
    return title+'<w:tbl><w:tblPr><w:tblW w:w="5000" w:type="pct"/><w:tblBorders>'+borders+
      '</w:tblBorders></w:tblPr><w:tblGrid>'+('<w:gridCol w:w="'+Math.round(9000/cols)+'"/>').repeat(cols)+'</w:tblGrid>'+data+'</w:tbl>';
  }
  const body=flow(root,[],normal)||'<w:p/>';
  if(lists.size){
    let abstract='',instances='';
    for(const [n,node] of lists){
      const ordered=node.localName==='ol';
      abstract+='<w:abstractNum w:abstractNumId="'+n+'"><w:lvl w:ilvl="0"><w:start w:val="'+(ordered?node.start:1)+
        '"/><w:numFmt w:val="'+(ordered?'decimal':'bullet')+'"/><w:lvlText w:val="'+(ordered?'%1.':'•')+
        '"/><w:pPr><w:ind w:left="720" w:hanging="360"/></w:pPr></w:lvl></w:abstractNum>';
      instances+='<w:num w:numId="'+n+'"><w:abstractNumId w:val="'+n+'"/></w:num>';
    }
    relation('numbering','numbering.xml');
    parts['word/numbering.xml']=strToU8(xmlHeader+'<w:numbering xmlns:w="'+W+'">'+abstract+instances+'</w:numbering>');
    const key='[Content_Types].xml';
    parts[key]=strToU8(strFromU8(parts[key]).replace('</Types>','<Override PartName="/word/numbering.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"/></Types>'));
  }
  parts[relFile]=strToU8(strFromU8(parts[relFile]).replace('</Relationships>',relations.join('')+'</Relationships>'));
  const defaultSize=normal.size||24;
  parts['word/styles.xml']=strToU8(strFromU8(parts['word/styles.xml'])
    .replaceAll('Calibri',()=>escape(normal.family||'宋体'))
    .replaceAll('w:val="22"','w:val="'+defaultSize+'"'));
  const page=dims.map(k=>'w:'+k+'="'+margin(k)+'"').join(' ');
  parts[main]=strToU8(xmlHeader+'<w:document xmlns:w="'+W+'" xmlns:r="'+R+'" xmlns:w14="'+W14+'"><w:body>'+body+
    '<w:sectPr><w:pgSz w:w="'+pageWidth+'" w:h="'+pageHeight+'"/><w:pgMar '+page+' w:header="720" w:footer="720" w:gutter="0"/></w:sectPr></w:body></w:document>');

  function render(saved,tree,baseline,latest=false){
    const rels=new Map(Array.from(parse(saved[relFile]).documentElement.children,
      n=>[n.getAttribute('Id'),n.getAttribute('Target')]));
    const body=all(tree,'body')[0], page=all(body,'pgMar')[0];
    const layout={...margins};
    for(const side of dims){
      const twips=attr(page,side);
      if(twips!=null&&Number(twips)!==Math.round(margins[side]*1440/2.54)){
        const cm=Math.round(Number(twips)*2.54/14.4)/100;
        if(!(cm>=.5&&cm<=8))throw Error('知识库页边距支持 0.5 至 8 厘米，请调整后保存。');
        layout[side]=cm;
      }
    }
    const numbering=new Map();
    if(saved['word/numbering.xml']){
      const nums=parse(saved['word/numbering.xml']);
      const definitions=new Map(all(nums,'abstractNum').map(a=>[attr(a,'abstractNumId'),child(a,'lvl')]));
      for(const n of all(nums,'num')){
        const lvl=definitions.get(val(n,'abstractNumId'));
        const tag=val(lvl,'numFmt')==='bullet'?'ul':'ol';
        const key=attr(n,'numId'),old=lists.get(Number(key));
        const list=old?.localName===tag?old:dom.createElement(tag);
        if(list!==old&&tag==='ol'&&+val(lvl,'start')>1)list.start=+val(lvl,'start');
        numbering.set(key,list);
      }
    }
    function readRun(node,parent,base){
      const pr=child(node,'rPr');
      let target=parent;
      const wrap=tag=>{const n=dom.createElement(tag);target.append(n);target=n};
      const active=key=>child(pr,key)&&!['0','off','none','false'].includes(val(pr,key));
      if(active('b')&&!base.b)wrap('strong');
      if(active('i')&&!base.i)wrap('em');
      if(active('u'))wrap('u');
      if(active('strike')||active('dstrike'))wrap('s');
      const vertical=val(pr,'vertAlign');
      if(vertical==='superscript'||vertical==='subscript')wrap(vertical==='superscript'?'sup':'sub');
      const fg=hex(val(pr,'color')),bg=hex(highlights[val(pr,'highlight')])||hex(attr(child(pr,'shd'),'fill'));
      const fonts=child(pr,'rFonts'),family=attr(fonts,'eastAsia')||attr(fonts,'ascii');
      const size=Number(val(pr,'sz'));
      // Inherit CSS from the source block again after saving. Only intentional
      // overrides belong in the HTML, especially for theme-dependent colors.
      const changes={};
      if(base.b&&!active('b'))changes.fontWeight='normal';
      if(base.i&&!active('i'))changes.fontStyle='normal';
      if(fg&&fg!==base.color)changes.color='#'+fg;
      if(bg&&bg!==base.bg)changes.backgroundColor='#'+bg;
      if(family&&family!==base.family)changes.fontFamily=family;
      if(size>0&&size!==base.size)changes.fontSize=size/2+'pt';
      const tracking=Number(val(pr,'spacing'));
      if(tracking&&tracking!==base.space)changes.letterSpacing=tracking/20+'pt';
      if(Object.keys(changes).length){
        wrap('span');
        Object.assign(target.style,changes);
      }
      for(const n of node.children){
        switch(n.localName){
          case 't':case 'delText':target.append(n.textContent);break;
          case 'br':case 'cr':target.append(dom.createElement('br'));break;
          case 'tab':target.append('\t');break;
          case 'noBreakHyphen':target.append('\u2011');break;
          case 'softHyphen':target.append('\u00ad');break;
          case 'drawing':target.append(images.restore(n,saved,rels));break;
          case 'rPr':case 'fldChar':case 'instrText':case 'commentReference':case 'footnoteReference':case 'endnoteReference':case 'lastRenderedPageBreak':break;
          default:unsupported();
        }
      }
    }
    function readInline(node,parent,base){
      for(const n of node.children){
        if(n.localName==='r')readRun(n,parent,base);
        else if(['ins','del','moveTo','moveFrom'].includes(n.localName)){
          if(latest===['ins','moveTo'].includes(n.localName))readInline(n,parent,base);
        }else if(n.localName==='fldSimple')readInline(n,parent,base);
        else if(n.localName==='hyperlink'){
          const href=rels.get(n.getAttributeNS(R,'id'))||('#'+(attr(n,'anchor')||''));
          if(!allowedLink(href))unsupported();
          const a=dom.createElement('a');
          a.setAttribute('href',href);
          a.target='_blank';a.rel='noopener noreferrer';
          readInline(n,a,base);parent.append(a);
        }else if(!['pPr','proofErr','bookmarkStart','bookmarkEnd','commentRangeStart','commentRangeEnd'].includes(n.localName))unsupported();
      }
    }
    const keyFor=p=>p.getAttributeNS(W14,'paraId')?.toUpperCase();
    const pendingLists=new Set(nestedLists);
    const listChanged=()=>{throw Error('暂不支持修改嵌套列表，请撤销对列表的修改后再保存，或导出 DOCX。')};
    const captionMoved=()=>{throw Error('表题须与原表格相邻，请撤销对表题或表格位置的修改后再保存。')};
    const paragraphProperties=['textAlign','textIndent','marginLeft','marginRight','marginTop','marginBottom','lineHeight'];
    function readParagraph(p){
      const source=sources.get(keyFor(p)),original=source?.node;
      const pr=child(p,'pPr'),style=val(pr,'pStyle')||'';
      const list=numbering.get(val(child(pr,'numPr'),'numId'));
      const path=(source?.path||[]).filter(el=>!el.matches('ul,ol'));
      if(list)path.push(list);
      const heading=/^Heading([1-6])$/i.exec(style);
      const tag=list?'li':heading?(style===source?.heading?original.localName:'h'+heading[1]):original?.matches('pre,blockquote,dt,dd,figcaption,caption')?original.localName:'p';
      const out=dom.createElement(tag);
      const align=val(pr,'jc');
      if(align)out.style.textAlign=align==='both'?'justify':align;
      const spacing=child(pr,'spacing'),line=Number(attr(spacing,'line'));
      if(line>0)out.style.lineHeight=['exact','atLeast'].includes(attr(spacing,'lineRule'))?line/20+'pt':String(line/240);
      for(const [field,prop] of [['before','marginTop'],['after','marginBottom']]){
        const value=attr(spacing,field);
        if(value!=null)out.style[prop]=Number(value)/20+'pt';
      }
      const ind=child(pr,'ind');
      if(ind&&!list){
        const left=Number(attr(ind,'left')||attr(ind,'start')),indent=Number(attr(ind,'firstLine'))-Number(attr(ind,'hanging'));
        const right=Number(attr(ind,'right')||attr(ind,'end'));
        if(left)out.style.marginLeft=left/20+'pt';
        if(right)out.style.marginRight=right/20+'pt';
        if(indent)out.style.textIndent=indent/20+'pt';
      }
      readInline(p,out,original?.localName===tag?source.style:normal);
      if(!out.childNodes.length)out.append(dom.createElement('br'));
      if(!source)return {out,path};
      // Compare projections rather than raw XML. EigenPal can reorder run
      // properties on save without changing the source article's semantics.
      const fingerprint=style+'|'+out.outerHTML;
      if(baseline){
        source.fingerprint=fingerprint;
        source.layout=Object.fromEntries(paragraphProperties.map(key=>[key,out.style[key]]));
      }
      if(nestedLists.has(original)&&(!pendingLists.delete(original)||fingerprint!==source.fingerprint))listChanged();
      if(fingerprint===source.fingerprint)return {out:original.cloneNode(true),path};
      if(original.localName===tag){
        const keep=original.cloneNode(false);
        if(source.heading&&!heading)keep.classList.remove('body-heading','body-heading-secondary','body-label-heading');
        for(const prop of paragraphProperties){
          if(out.style[prop]===source.layout[prop])continue;
          if(prop==='marginLeft')keep.style.paddingLeft='0';
          if(prop==='marginRight')keep.style.paddingRight='0';
          keep.style[prop]=out.style[prop]||({textAlign:'left',lineHeight:'normal'}[prop]||'0');
        }
        keep.append(...out.childNodes);
        return {out:keep,path};
      }
      return {out,path};
    }
    function readTable(tbl,caption){
      const origin=all(tbl,'p').map(p=>tables.get(keyFor(p))).find(Boolean);
      if((origin?.caption||null)!==(caption?.node||null))captionMoved();
      const source=origin?.node;
      const out=source?.cloneNode(false)||dom.createElement('table');
      for(const group of source?.querySelectorAll(':scope > colgroup')||[])out.append(group.cloneNode(true));
      let above=[];
      const rows=Array.from(tbl.children).filter(n=>n.localName==='tr');
      let section,previous;
      for(const [r,tr] of rows.entries()){
        const row=source?.rows[r],wrapper=row?.parentElement;
        if(!section||previous!==wrapper){
          section=wrapper?.matches('thead,tbody,tfoot')?wrapper.cloneNode(false):dom.createElement('tbody');
          out.append(section);previous=wrapper;
        }
        const htmlRow=row?.cloneNode(false)||dom.createElement('tr');
        section.append(htmlRow);
        let column=0,cellIndex=0;
        const occupied=[];
        for(const tc of tr.children){
          if(tc.localName!=='tc')continue;
          const pr=child(tc,'tcPr'),span=Number(val(pr,'gridSpan'))||1,merge=child(pr,'vMerge');
          const continuation=merge&&attr(merge)!=='restart';
          let cell;
          if(continuation){
            cell=above[column];
            if(!cell||cell.colSpan!==span||all(tc,'t').length||all(tc,'drawing').length)unsupported();
            cell.rowSpan++;
          }else{
            cell=row?.cells[cellIndex++]?.cloneNode(false)||dom.createElement('td');
            cell.removeAttribute('rowspan');cell.removeAttribute('colspan');
            if(span>1)cell.colSpan=span;
            readFlow(tc,cell);
            htmlRow.append(cell);
          }
          occupied[column]=cell;
          column+=span;
        }
        above=occupied;
      }
      if(caption){
        if(baseline)origin.projectedCaption=caption.out.outerHTML;
        if(caption.out.outerHTML===origin.projectedCaption)caption.out=source.caption.cloneNode(true);
      }
      if(origin){
        if(baseline)origin.projected=out.outerHTML;
        if(origin.projected===out.outerHTML){
          const copy=source.cloneNode(true);
          if(caption)copy.caption.replaceWith(caption.out);
          return {out:copy,path:origin.path};
        }
      }
      if(source?.caption)out.prepend(caption?.out||source.caption.cloneNode(true));
      return {out,path:origin?.path||[]};
    }
    function readFlow(container,parent){
      const body={out:parent,stack:[]};
      let caption;
      for(const block of container.children){
        if(['sectPr','tcPr'].includes(block.localName))continue;
        const {out,path}=block.localName==='p'?readParagraph(block):block.localName==='tbl'?readTable(block,caption):unsupported();
        if(block.localName==='tbl')caption=null;
        // Rebuild a block caption in its own flow. Its paragraphs must remain
        // together immediately before the table that supplied them.
        if(path[0]?.localName==='caption'){
          const owner=path.shift();
          if(!caption)caption={node:owner,out:owner.cloneNode(false),stack:[]};
          if(caption.node!==owner)captionMoved();
        }else if(caption)captionMoved();
        const node=sources.get(keyFor(block))?.node;
        if(node?.localName==='caption'){
          if(block.nextElementSibling?.localName!=='tbl'||out.localName!=='caption')captionMoved();
          caption={node,out};
          continue;
        }
        const scope=caption||body;
        let target=scope.out;
        scope.stack=path.map((wrapper,i)=>{
          const prior=scope.stack[i];
          if(prior?.wrapper===wrapper&&prior.node.parentNode===target)target=prior.node;
          else{const node=wrapper.cloneNode(false);target.append(node);target=node}
          return {wrapper,node:target};
        });
        target.append(out);
      }
      if(caption)captionMoved();
    }
    const out=dom.createElement('div');
    readFlow(body,out);
    if(pendingLists.size)listChanged();
    return {out,margins:layout};
  }
  const projected=render(parts,parse(parts[main]),true).out.innerHTML;
  return {
    bytes:original||packDocx(parts),placeholders:images.placeholders,
    hasOutline:body.includes('<w:pStyle w:val="Heading'),
    async read(bytes){
      // The reader projection needs only body text, numbering and pictures.
      // The host still saves the complete original package, including fonts.
      const saved=unzipSync(bytes,{filter:({name})=>name===main||name===relFile||
        name==='word/numbering.xml'||name.startsWith('word/media/')});
      const xml=strFromU8(saved[main]);
      if(/<(?:\w+:)?sdt\b/.test(xml))return {html,margins,native:true};
      // Both projections read the same XML and build independent HTML trees.
      const tree=parseXML(xml);
      async function project(latest){
        const {out,margins:layout}=render(saved,tree,false,latest);
        const content=out.innerHTML;
        if(content===projected)return {html,margins:layout};
        const changed=await images.upload(out,id);
        return {html:(changed?out.innerHTML:content)||'<p><br></p>',margins:layout};
      }
      const confirmed=await project(false);
      if(/<(?:\w+:)?(?:ins|del|moveFrom|moveTo)\b/.test(xml))confirmed.readingHtml=(await project(true)).html;
      return confirmed;
    }
  };
}
