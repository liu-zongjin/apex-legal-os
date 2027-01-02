// This build is intentionally separate from the application shell. Vendor code loads only in the editor frame.
const {build} = require('esbuild');
const path = require('node:path');
const fs = require('node:fs');
const toc = require('./toc-engine.cjs');
const resources = require('./resource-engine.cjs');
const outdir = path.resolve(__dirname, '../../frontend/document-editor');

// Only coalesce the final writes of already validated border, shading
// and vertical alignment operations. Preserve their original effects.
function tableCellWriter(src){
  src=require('./table-position.cjs').writer(src);
  for(const [from,to] of [
    ['u.push(N=>re(N,g,O,n))','u.push(O)'],
    ['return W(en(e,u,n),x)','return W(batchTableCells(e,a.topology.table,u,n,re,en),x)'],
    ['c.push(y=>re(y,x,h,n))','c.push(h)'],
    ['return W(en(e,c,\nn),p)','return W(batchTableCells(e,a.topology.table,c,n,re,en),p)'],
    ['c.push(h=>re(h,p,g,n))','c.push(g)'],
    ['return W(en(e,c,n),f)}function YT','return W(batchTableCells(e,a.topology.table,c,n,re,en),f)}function YT']
  ]){
    if(src.split(from).length!==2)throw Error('Check the DOCX table cell write integration.');
    src=src.replace(from,to);
  }
  const batch = JSON.stringify(path.join(__dirname,'table-design.js'));
  return 'import {batchTableCells} from '+batch+';\n'+src;
}

// Reuse the live surface's page records, registered font aliases and validated
// image handles. The public painter alone has no access to those resources.
function snapshotSurface(src) {
  const anchor = 'publishedLayout:()=>Re,drawingSelectionIntent:';
  const hooks = [anchor, 'pt(),Fn.finish(),Re),completeOpen:()=>ya(Se)',
    'D(H,Re,{scale:g$1', 'serifHangulFace:x$1,...n.defaultFontFamily',
    'drawingStrings:Go$1,...s7(d,c)', 'revisionMarkup:bd.current(),facingPages:S7(Ag$1(c.currentPackage()))',
    'changeBars:Vh$1()', '...Gh?{imageUrlPort:Gh}:{}', 'bi.get().value),lt?.syncDom()', 'Jn.dispose(),x(H)'];
  if (hooks.some(hook=>src.split(hook).length!==2)) throw Error('Review the DOCX print snapshot integration.');
  // Finish progressive opening and the offscreen layout pass. Omit the viewport
  // materialization filter and paint at 100% into a separate, caller-owned root.
  return src.replace(anchor,()=>`
    snapshotLayout(){ya(Se);pt();Fn.finish();return Re},
    paintSnapshot(root,layout){
      D(root,layout,{scale:96/72,fontAlias:n.fontAlias,defaultFontFamily:n.defaultFontFamily,
        serifHangulFace:x$1,drawingStrings:Go$1,...s7(d,c),imageUrlPort:Gh??undefined,
        revisionStyles:ps,revisionMarkup:bd.current(),facingPages:S7(Ag$1(c.currentPackage())),
        changeBars:Vh$1(),showParagraphMarks:false,fieldShading:"never",shadeFormFields:false},
        bi.get().value,"text");
    },
    releaseSnapshot(root){x(root)},
    ${anchor}`);
}

// The locked EigenPal 2.46.0 renderer preserves w:ind/@*Chars on disk but
// only measures twips. Adapt its resolved paragraph properties at layout
// time, after style inheritance and before measuring or paginating. Never
// patch node_modules. Stop the build if an upgrade changes this integration.
const wordIndent = {
  name: 'word-character-indents',
  setup(builder) {
    let patched = false, indentWriter = false, paragraphWriter = false, outline = false;
    const adapted=new Set();
    builder.onLoad({filter:/[/\\]@docx-editor\.dev[/\\]core[/\\]dist[/\\]chunk-(6DVHM3JU|I6UVGLW4)\.js$/}, ({path:file})=>{
      const transform=file.endsWith('6DVHM3JU.js')?resources.fonts:resources.session;
      adapted.add(transform);
      return {contents:transform(fs.readFileSync(file,'utf8')),loader:'js'};
    });
    builder.onLoad({filter:/[/\\]@docx-editor\.dev[/\\]core[/\\]dist[/\\]chunk-HXCH5ULC\.js$/}, ({path:file})=>{
      const contents = toc.outline(fs.readFileSync(file,'utf8'));
      outline = true;
      return {contents,loader:'js'};
    });
    // Additive properties only change when explicitly requested. In particular,
    // unrelated commands must not drop imported grid or CJK typography flags.
    builder.onLoad({filter:/[/\\]@docx-editor\.dev[/\\]core[/\\]dist[/\\]chunk-LT3DWIQO\.js$/}, ({path:file}) => {
      const src = resources.packageWriter(toc.writer(fs.readFileSync(file,'utf8')));
      const writer = 'Tf={authorable:new Set(bd),sequence:wa}';
      const accepted = 'H2e=new Set(bd)';
      const property = 'function Ho(e,t,n){';
      const pair = '[...t("PAGE"),n=>l9(n,s9),...t("NUMPAGES")]';
      const width = '1+s9.length+1';
      const table=',p=i;t.styleId!==void 0&&(p=f(p,"tblPr",';
      const row='let E=O,P=h.get(O.id);if(P==="clear"?';
      if ([writer,accepted,property,pair,width,table,row,'var s9=" of ";'].some(anchor=>src.split(anchor).length!==2)) {
        throw Error('Review DOCX paragraph and page field support.');
      }
      const names = JSON.stringify(['outlineLvl','textAlignment','adjustRightInd','snapToGrid','kinsoku',
        'wordWrap','overflowPunct','topLinePunct','autoSpaceDE','autoSpaceDN','pBdr']);
      paragraphWriter = true;
      const helper = JSON.stringify(path.join(__dirname,'paragraph-format.js'));
      // Use the same checked table topology, ordered WML writer and undo step
      // as grid changes. Never turn a minimum into an exact (clipped) height.
      const layout = JSON.stringify(path.join(__dirname,'table-layout.js'));
      return {contents:'import {headerRule} from '+helper+';\nimport {tableLayout} from '+layout+';\n'+tableCellWriter(src)
        .replace(table,',p=i;const align=t[tableLayout]?.align;'+
          'if(["left","center","right"].includes(align))p=f(p,"tblPr",m(j(p,"tblPr")??u("tblPr"),"jc",{val:align}));'+
          't.styleId!==void 0&&(p=f(p,"tblPr",')
        .replace(row,'let E=O,P=h.get(O.id);const height=t[tableLayout]?.rows?.get(O.id);'+
          'if(Number.isInteger(height)&&height>=20&&height<=31680)E=f(E,"trPr",m(j(E,"trPr")??u("trPr"),"trHeight",{val:String(height),hRule:"atLeast"}));'+
          'if(P==="clear"?')
        .replace('var s9=" of ";','var s9="页，共";')
        .replace(pair,'[n=>l9(n,"第"),...t("PAGE"),n=>l9(n,s9),...t("NUMPAGES"),n=>l9(n,"页")]')
        .replace(width,'2+s9.length+2')
        .replace(property,property+'if(e.localName==="pBdr"&&e.attributes?.bottom)return headerRule(e,t,n,Ho);')
        .replace(writer,'Tf={authorable:new Set(bd),additive:new Set('+names+'),sequence:wa}')
        .replace(accepted,'H2e=new Set([...bd,...Tf.additive])'),loader:'js'};
    });
    builder.onLoad({filter:/[/\\]@docx-editor\.dev[/\\]core[/\\]dist[/\\]chunk-SJMBL5PZ\.js$/}, ({path:file}) => {
      const src = require('./spread-engine.cjs').layout(fs.readFileSync(file, 'utf8'));
      const before = 'p=rg(u),g=0,h=0;if(r)g=r.indent.hanging,h=r.indent.firstLine;else for(let F of u)';
      if (src.split(before).length !== 2) throw Error('Check the DOCX layout integration after dependency changes.');
      const after = `lengths=characterIndents(u,()=>{
        const run=e.children.find(child=>child.kind==="run");
        return Je(run?Ti(run,f,(base,direct)=>On(base,direct,n)):[...f,...m]).fontSizePt;
      }),p=rg(lengths),g=0,h=0;if(r)g=r.indent.hanging,h=r.indent.firstLine;else for(let F of lengths)`;
      const helper = JSON.stringify(path.join(__dirname,'character-indents.js'));
      const linePolicy = 'return {props:u,indent:y,available:';
      if (src.split(linePolicy).length !== 2) throw Error('Review paragraph end punctuation defaults.');
      patched = true;
      const bold = 'function NUe(e,t){return e.bold===\ntrue&&!CC(t)}';
      const settings = 'let u=t?.eastAsianSpacing===false;';
      const gap = 'let s=n.settings?.balancedWidths===true?(UC(e.style,r)??NaN)/2:';
      if ([bold,settings,gap].some(anchor=>src.split(anchor).length!==2)) throw Error('Review font advances and Chinese line breaks.');
      const withPolicy = src.replace(linePolicy, 'return {props:chineseLineEnd(u,e),indent:y,available:')
        .replace(bold, 'function NUe(e,t){return e.bold===true&&!fixedAdvance(e.fontFamily)&&!CC(t)}')
        // Mirror the quarter-em gap before Latin text at its trailing edge.
        // A localized font alias may have no entry in the average-width table.
        .replace(gap, 'if(!n.settings?.balancedWidths&&fixedAdvance(e.style.fontFamily))return e.style.fontSizePt/4;'+gap)
        .replace(settings, 'if(strictLineEnd(e,t))a=false;'+settings);
      return {contents:'import {characterIndents,chineseLineEnd,fixedAdvance,strictLineEnd} from '+helper+';\n'+withPolicy.replace(before, after), loader:'js'};
    });
    // A nonzero first-line indent paired with hanging="0" renders
    // flush left in the desktop proof. They are mutually exclusive. Change
    // only the authoring command, never rewrite untouched imported XML.
    builder.onLoad({filter:/[/\\]@docx-editor\.dev[/\\]core[/\\]dist[/\\]chunk-IPZ5QBLV\.js$/}, ({path:file}) => {
      const src = resources.surface(require('./spread-engine.cjs').surface(snapshotSurface(toc.surface(fs.readFileSync(file, 'utf8')))));
      const before = 't>=0?(n.firstLine=String(t),n.hanging="0"):(n.hanging=String(-t),n.firstLine="0")';
      // Reuse the engine's cascade, multi-cell selection and single undo unit.
      // The public command omits several East Asian settings. A private symbol
      // carries just the dialog's edits through the same command checks.
      const read = 'paragraphFlags:{contextualSpacing:Y,keepNext:X(';
      const forward = 'case "setParagraphFormat":{if(!e.setParagraphFormat({';
      const write = 'let N=L.tabStops!==void 0,V=L.indentLeftTwips';
      // Composite PAGE formats combine text, field and alignment operations in
      // the same header/footer story. Route the field through the same history
      // token as the adjacent paste and alignment commands.
      const grouped='FMe=new Set(["resolveAllReviewChanges"';
      const caret = 't==="PAGE_X_OF_Y"?6:1';
      // Preserve hit testing and the normal selection teardown. Reset the
      // last-click timestamp (c) after a drag, never after a genuine click.
      const clicks = 'function H(j){let G=Date.now()-c;return Math.abs(j.clientX-d)<=4&&Math.abs(j.clientY-u)<=4&&G>=0&&G<=500}';
      const dragScope = 'let K=j=>{let G=i;!G||j.pointerId!==G.pointerId';
      const dragStart = 'a.addEventListener("pointermove",K),a.addEventListener("pointerup",T),a.addEventListener("pointercancel",T)';
      const dragEnd = 'a?.removeEventListener("pointermove",K),a?.removeEventListener("pointerup",T),a?.removeEventListener("pointercancel",T)';
      if ([clicks,dragScope,dragStart,dragEnd].some(anchor=>src.split(anchor).length!==2)) {
        throw Error('Review the DOCX pointer selection integration.');
      }
      // Scope replace-all at the match planner only. Keep the engine's
      // validation, protection, revision, story and undo handling intact.
      const validateFind='case "replaceAllMatches":return jm(P3(e$1))';
      const planFind='function R3(e,t){let n=e.session.findText(t.query,';
      const checkFind='stories:WT(e,"editing")});if(n.truncated)return';
      if([validateFind,planFind,checkFind].some(anchor=>src.split(anchor).length!==2))
        throw Error('Review the DOCX scoped replacement integration.');
      const find = JSON.stringify(path.join(__dirname,'find-batch.js'));
      const selection = JSON.stringify(path.join(__dirname,'word-selection.js'));
      const geometry = JSON.stringify(path.join(__dirname,'caret-geometry.js'));
      // Reuse the surface's preferred line at soft wraps and its DOM mapper.
      // Keep composition, rotated text, notes and drawing hosts on their native paths.
      const typingGuard='if(O&&N&&C){';
      const lineLookup='let{pageIndex:$,lineId:X}=K,Q=rb(_,D.head.paragraphId)?.find(q=>q.pageIndex===$&&q.line.id===X),Y=Q?.line;';
      const caretLeft='return {host:T,left:(K.x-(L?.x??0))*V,';
      const bodyHit='tg$1(J,ee,{x:B.x-se.contentBox.x-e.pageOffsetX(ee),y:B.y-se.contentBox.y},ne?{measurer:ne}:{})';
      const bodyDrag='function D(j,G){let J=i;if(!J)return;let B=y(j,G);';
      const fontReady='L.onFonts("loadingdone",()=>{lr||!wa$1(P)||(E$1+=1,Se.flushPendingInput(),hD());';
      if([typingGuard+lineLookup,caretLeft,'return '+bodyHit,bodyDrag,fontReady,'let q$1=Fee(H,','function ME(e,t){let{spans:n,spacers:r}=BV(e,t.paragraphId)'].some(h=>src.split(h).length!==2)){
        throw Error('Review the DOCX rendered caret and pointer integration.');
      }
      const dialogs = JSON.stringify(path.join(__dirname,'engine-dialog.js'));
      const controls = ['f.showModal(),f.querySelector("select")','i.showModal(),u.focus()','s.showModal(),f.focus()'];
      if (controls.some(anchor=>src.split(anchor).length!==2)||src.split('.showModal()').length!==4) {
        throw Error('Review the DOCX table of contents and form field dialogs.');
      }
      if ([before,read,forward,write,caret,grouped].some(anchor=>src.split(anchor).length !== 2)) {
        throw Error('Review the DOCX paragraph read and write integration.');
      }
      const helper = JSON.stringify(path.join(__dirname,'paragraph-format.js'));
      indentWriter = true;
      return {contents:'import {textCaretLeft,textHit} from '+geometry+';\nimport {confirmedFind,confirmedSubset} from '+find+';\nimport {paragraphProperties} from '+helper+';\nimport {bindSelectionDrag} from '+selection+';\nimport {showEngineDialog} from '+dialogs+';\n'+src
        .replace(typingGuard+lineLookup,()=>lineLookup+typingGuard)
        .replace(caretLeft,'const left=(K.x-(L?.x??0))*V;return {host:T,left:O&&!M&&!Qf(K)?textCaretLeft(T,Y,D.head,left,V,ME):left,')
        // A display face can finish loading without invalidating the layout
        // measurer. Refresh the existing insertion point through the editor's
        // managed listener, including when the user hasn't pressed a key.
        .replace(fontReady,()=>fontReady+'if(!lr&&!qe.isComposing()&&H.contains(H.ownerDocument.activeElement)&&H.ownerDocument.getSelection()?.isCollapsed)q$1.update();')
        .replace('return '+bodyHit,()=>`const hit=${bodyHit};
          if(!hit?.caret||!hit.position||Qf(hit.caret))return hit;
          const line=rb(J,hit.position.paragraphId)?.find(q=>q.pageIndex===ee&&q.line.id===hit.lineId)?.line;
          return textHit(n,hit,j,G,line,!!i,position=>_g$1(J,position,{measurer:ne,preferredPageIndex:ee,preferredLineId:hit.lineId}))`)
        .replace(validateFind,'case "replaceAllMatches":return jm(P3(e$1[confirmedFind]?{...e$1,query:e$1[confirmedFind].query}:e$1))')
        .replace(planFind,'function R3(e,t){const requested=t[confirmedFind];let n=e.session.findText(requested?.query??t.query,')
        .replace(checkFind,'stories:WT(e,"editing")});if(requested){n=confirmedSubset(n,requested.hits);if(!n)return {ok:false,code:"notFound",reason:"Confirmed matches changed"}}if(n.truncated)return')
        .replace('f.showModal()','showEngineDialog(f)')
        .replace('i.showModal()','showEngineDialog(i)')
        .replace('s.showModal()','showEngineDialog(s)')
        .replace(dragScope,'let releaseDrag;'+dragScope)
        .replace(dragStart,'releaseDrag=bindSelectionDrag(n,j,K,T,()=>{c=0})')
        .replace(dragEnd,'releaseDrag?.(),releaseDrag=null')
        .replace(grouped,grouped+',"insertPageField"')
        .replace(caret,'t==="PAGE_X_OF_Y"?7:1')
        .replace(read,'[paragraphProperties]:_,'+read)
        .replace(forward,forward+'[paragraphProperties]:t[paragraphProperties],')
        .replace(write,'if(L[paragraphProperties])W.push(...L[paragraphProperties]);'+write)
        .replace(before,
        't>=0?(n.firstLine=String(t),t===0?n.hanging="0":delete n.hanging):(n.hanging=String(-t),delete n.firstLine)'),loader:'js'};
    });
    builder.onEnd(() => {
      if (adapted.size!==2) throw Error('Review the DOCX font and save adapters.');
      if (!outline) throw Error('The DOCX outline integration was not applied.');
      if (!patched || !indentWriter || !paragraphWriter) throw Error('The DOCX layout integration was not applied.');
    });
  },
};
// The packaged shell has no toolbar renderer. Keep the vendor fallback while
// the document loads, then compose its public Toolbar within the editor context.
const toolbarSlots = {
  name: 'word-toolbar-slots',
  setup(builder) {
    let patched = false;
    builder.onLoad({filter:/[/\\]@docx-editor\.dev[/\\]react[/\\]dist[/\\]chunk-JYU5EZ2W\.mjs$/}, ({path:file}) => {
      const src = fs.readFileSync(file, 'utf8');
      const before = 'jsx(Wc,{t:ve,writeLockStatus:Be===false})';
      const paragraph = 'Ls=Object.assign(({icon:e,labelKey:t,className:o,hidden:n';
      const open = 'a(true),r.open("paragraph");';
      const dialogs = JSON.stringify(path.join(__dirname,'engine-dialog.js'));
      const modal = 'typeof D.showModal=="function"?D.showModal()';
      if(src.split(modal).length!==2||src.split('.showModal()').length!==2){
        throw Error('Review the DOCX React modal host.');
      }
      // The packaged vertical ruler lives *inside* the scrolling document.
      // Mount Stella's ruler beside the viewport instead, in the same context.
      const vertical = 'De&&d?jsx("div",{style:r2,dir:rt,children:jsx(Tf,{})})';
      const horizontal = 'jsx(Sf,{})';
      const viewport = ',Pe,jsx(Bf.Provider,{value:ve,children:jsx(Wf,{})})';
      if ([before,paragraph,open,vertical,horizontal,viewport,'rulers:De=true}=t;'].some(anchor=>src.split(anchor).length !== 2)) {
        throw Error('Check the DOCX toolbar integration after dependency changes.');
      }
      patched = true;
      return {contents:'import {showEngineDialog} from '+dialogs+';\n'+src.replace(before,'t.toolbarChildren??'+before)
        .replace(modal,'typeof D.showModal=="function"?showEngineDialog(D)')
        .replace(horizontal,'jsx(Sf,{},t.rulerEpoch)')
        .replace(vertical, '!t.verticalRuler&&'+vertical)
        .replace(viewport, ',De?t.verticalRuler:null'+viewport)
        .replace(paragraph,paragraph+',onSelect:openParagraph')
        .replace(open,'a(true),openParagraph?openParagraph():r.open("paragraph");'),loader:'js'};
    });
    builder.onEnd(() => {
      if (!patched) throw Error('The DOCX toolbar integration was not applied.');
    });
  },
};
async function compile(){
  await build({entryPoints: [path.join(__dirname,'main.jsx')], outdir, format: 'esm', bundle:true, minify:true,
    // Encode whitespace in parser strings so patch tools cannot trim it.
    supported: {'template-literal': false},
    plugins:[wordIndent,toolbarSlots], define: {STELLA_EMBEDDED:'true','process.env.NODE_ENV':'"production"'},
    nodePaths: process.env.NODE_PATH ? process.env.NODE_PATH.split(path.delimiter) : []});
  fs.copyFileSync(require.resolve('@docx-editor.dev/core/harfbuzz.wasm'), path.join(outdir, 'harfbuzz.wasm'));
}
module.exports={tableCellWriter};
if(require.main===module)compile().catch(error=>{console.error(error);process.exitCode=1;});
