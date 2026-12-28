// This build is intentionally separate from the application shell. Vendor code loads only in the editor frame.
const {build} = require('esbuild');
const path = require('node:path');
const fs = require('node:fs');
const outdir = path.resolve(__dirname, '../../frontend/document-editor');

// The locked EigenPal 2.46.0 renderer preserves w:ind/@*Chars on disk but
// only measures twips. Adapt its resolved paragraph properties at layout
// time, after style inheritance and before measuring or paginating. Never
// patch node_modules. Stop the build if an upgrade changes this integration.
const wordIndent = {
  name: 'word-character-indents',
  setup(builder) {
    let patched = false, indentWriter = false;
    builder.onLoad({filter:/[/\\]@docx-editor\.dev[/\\]core[/\\]dist[/\\]chunk-SJMBL5PZ\.js$/}, ({path:file}) => {
      const src = fs.readFileSync(file, 'utf8');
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
      const src = fs.readFileSync(file, 'utf8');
      const before = 't>=0?(n.firstLine=String(t),n.hanging="0"):(n.hanging=String(-t),n.firstLine="0")';
      if (src.split(before).length !== 2) throw Error('Review the DOCX special indent command.');
      indentWriter = true;
      return {contents:src.replace(before,
        't>=0?(n.firstLine=String(t),t===0?n.hanging="0":delete n.hanging):(n.hanging=String(-t),delete n.firstLine)'),loader:'js'};
    });
    builder.onEnd(() => {
      if (!patched || !indentWriter) throw Error('The DOCX layout integration was not applied.');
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
      if (src.split(before).length !== 2 || !src.includes('rulers:De=true}=t;')) {
        throw Error('Check the DOCX toolbar integration after dependency changes.');
      }
      patched = true;
      return {contents:src.replace(before,'t.toolbarChildren??'+before),loader:'js'};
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
compile().catch(error=>{console.error(error);process.exitCode=1;});
