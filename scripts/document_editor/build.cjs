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
    let patched = false;
    builder.onLoad({filter:/[/\\]@docx-editor\.dev[/\\]core[/\\]dist[/\\]chunk-SJMBL5PZ\.js$/}, ({path:file}) => {
      const src = fs.readFileSync(file, 'utf8');
      const before = 'p=rg(u),g=0,h=0;if(r)g=r.indent.hanging,h=r.indent.firstLine;else for(let F of u)';
      if (src.split(before).length !== 2) throw Error('Check the DOCX layout integration after dependency changes.');
      const after = `lengths=characterIndents(u,()=>{
        const run=e.children.find(child=>child.kind==="run");
        return Je(run?Ti(run,f,(base,direct)=>On(base,direct,n)):[...f,...m]).fontSizePt;
      }),p=rg(lengths),g=0,h=0;if(r)g=r.indent.hanging,h=r.indent.firstLine;else for(let F of lengths)`;
      const helper = JSON.stringify(path.join(__dirname,'character-indents.js'));
      patched = true;
      return {contents:'import {characterIndents} from '+helper+';\n'+src.replace(before, after), loader:'js'};
    });
    builder.onEnd(() => {
      if (!patched) throw Error('The DOCX layout integration was not applied.');
    });
  },
};
// The 2.46.0 packaged shell mounts its public Toolbar without forwarding
// children. Expose just that prop so the host can use Toolbar.Slot in place.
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
      return {contents:src.replace(before,'jsx(Wc,{t:ve,writeLockStatus:Be===false,children:t.toolbarChildren})'),loader:'js'};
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
