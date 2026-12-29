// The pinned core has a fixed default TOC instruction. Route the options
// through its checked insert / refresh path, retaining bookmarks, history,
// page recalculation and the editor's native style writer. Fail closed if a
// vendor update changes a hook, rather than silently dropping settings.
const options=JSON.stringify(require('node:path').join(__dirname,'toc-options.js'));

function patch(source,hooks) {
  for(const [old,next] of hooks) {
    if(source.indexOf(old)<0||source.indexOf(old)!==source.lastIndexOf(old))
      throw Error('Check TOC integration: '+old);
    source=source.replace(old,()=>next);
  }
  return 'import {tocOptions,isInlineNumber,changeTocCode} from '+options+';\n'+source;
}
// Direct paragraph outline levels override heading styles. Level 9 denotes
// body text. Reuse the core outline's field filtering, text bounds and cache.
exports.outline=src=>patch(src,[
  ['function Xt(e,t){let n=yt(t);if(n.size===0)return [];let r=[];',
   'function Xt(e,t){let n=yt(t);let r=[];'],
  ['let i=ht(o);if(i===void 0)continue;let c=n.get(i);if(c===void 0)continue;',
   'let props=Ke(o,"pPr"),level=props&&Ke(props,"outlineLvl"),value=level&&q(level,"val");'+
   'let c=/^[0-9]$/.test(value)?Number(value):n.get(ht(o));if(c===void 0||c===9)continue;']
]);
exports.surface=src=>patch(src,[
  ['case "insertToc":if(!e.insertToc())','case "insertToc":if(!e.insertToc(t[tocOptions]))'],
  ['function l(){if(e.hasTableOfContents())','function l(opts){if(e.hasTableOfContents())'],
  ['if(!s())return  false;let c=i();if(!c)return  false;let d=new Set(Vi$1(',
   'if(!s())return  false;let c=i(opts);if(!c)return  false;let d=new Set(Vi$1('],
  ['let i=()=>yY(','let i=opts=>yY('],
  ['{session:t,head:e.selection().head,lineFirst:e.lineFirst,suggesting:',
   '{opts,session:t,head:e.selection().head,lineFirst:e.lineFirst,suggesting:'],
  ['function yY(e){let t=Qi$1(hY)','function yY(e){let t=Qi$1(e.opts?.instruction??hY)'],
  ['instruction:hY,alias:e.alias','instruction:t.raw,alias:e.alias'],
  ['e.applyBodyOps([c],e.selectionMark())','e.applyBodyOps([c],e.selectionMark(),opts?.styles)'],
  ['applyBodyOps:(v,A)=>Od(v,A,void 0,sy),commit:',
   'applyBodyOps:(v,A,Z)=>Od(v,A,void 0,sy,void 0,Z),commit:'],
  ['case "refreshToc":if(!e.refreshToc(t.tocId,t.mode))',
   'case "refreshToc":if(!e.refreshToc(t.tocId,t.mode,void 0,t[tocOptions]?.styles,t[tocOptions]?.instruction))'],
  ['function n(r,o="entire",a,i){let s=e.target(r);',
   'function n(r,o="entire",a,i,code){let s=e.target(r);'],
  ['d=ej$2(t.part(),c,s.instruction)','instruction=code?Qi$1(code):s.instruction,d=ej$2(t.part(),c,instruction)'],
  ['Ak$1(t.part(),c,S.instruction,_k(l,u)','Ak$1(t.part(),c,instruction,_k(l,u)'],
  ['op:"replaceTocResult",tocId:S.id,entries:k.entries',
   'op:"replaceTocResult",tocId:S.id,[tocOptions]:code,entries:k.entries']
]);
exports.writer=src=>patch(src,[
  ['return e2e(i,a,l,n)}function t2e(','return e2e(i,a,l,n,t[tocOptions])}function t2e('],
  ['function e2e(e,t,n,r){let o=S(e,t.containerId);','function e2e(e,t,n,r,code){let o=S(e,t.containerId);'],
  ['EN(s,v,t.instruction,f.get(v.level))','EN(s,v,code?Jc(code):t.instruction,f.get(v.level))'],
  ['h=ea(x,t,"before"),y=ea(g,t,"after")','h=changeTocCode(ea(x,t,"before"),t,code),y=ea(g,t,"after")'],
  // The outline switch alone does not request hyperlinks. Respect the
  // separate hyperlink flag for the TOC entry and its PAGEREF field.
  ['return !r&&/\\\\o\\b/i.test(t)&&(r=true),{keyword:"TOC",hyperlink:r',
   'return {keyword:"TOC",hyperlink:r'],
  ['case "\\\\h":case "\\\\z":case "\\\\n":break;',
   'case "\\\\p":if(t[++l]!==" ")return null;break;case "\\\\h":case "\\\\z":case "\\\\n":break;'],
  ['l&&a.push(E0e(e,!!r?.stop),...S0e(e,t));',
   'l&&a.push(isInlineNumber(n)?uS(e," "):E0e(e,!!r?.stop),...S0e(e,t,n.hyperlink));'],
  ['function S0e(e,t){','function S0e(e,t,links){'],
  ['$H(e,`PAGEREF ${t.bookmarkName} \\\\h`)','$H(e,`PAGEREF ${t.bookmarkName}${links?" \\\\h":""}`)'],
  ['function t2e(e,t,n,r,o){let i=[],a=false,',
   'function t2e(e,t,n,r,o){let i=[],a=isInlineNumber(r.instruction)&&KH(ea(e,r,"result"))!==void 0,']
]);
