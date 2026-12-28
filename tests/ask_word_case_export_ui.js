const fs=require('fs'),assert=require('assert'),acorn=require('acorn'),{chromium}=require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const source=fs.readFileSync('frontend/app.js','utf8'),tree=acorn.parse(source,{ecmaVersion:'latest'});
const names=['openAskWordExportModal','exportAskAnswer','matchAskWordLayout'];
const code=names.map(name=>{const node=tree.body.find(n=>n.type==='FunctionDeclaration'&&n.id.name===name);assert(node);return source.slice(node.start,node.end)}).join('\n');
(async()=>{
 const browser=await chromium.launch({headless:true}),page=await browser.newPage();
 await page.setContent(`<div id="modal"><h3 id="ask-word-export-title"></h3><div class="ask-word-export-tip"></div><div class="ask-word-sample-status"></div><button class="ask-word-export-confirm"></button><fieldset class="ask-word-destination" hidden><label><input type="radio" name="ask-word-destination" value="case"><span data-case-label></span></label><label><input type="radio" name="ask-word-destination" value="other"></label></fieldset><section class="ask-word-layout-editor"></section><button data-layout></button></div>`);
 await page.addScriptTag({content:`let askWordExportState,askContext=null,askWordCustomLayouts=[];const record={id:'msg',role:'ai',content:'正文',askContext:{type:'combined',files:{caseId:7,caseTitle:'匿名案件'}}};function loadAskHistory(){return [record]}async function saveAskHistory(){}function ensureAskWordExportModal(){return document.querySelector('#modal')}async function loadAskWordCustomLayouts(){}function renderAskWordLayoutGrid(){}function showToast(x){window.notice=x}async function readExportBlob(){return new Blob(['doc'])}const ApexDownloads={fetch:async()=>({ok:true,headers:new Headers()}),saveBlobToCase:async(blob,id)=>{window.savedCase=id;return {destination:'匿名文件夹'}},objectURL:()=>{window.savedElsewhere=true;return 'data:text/plain,doc'}};\n`+code});
 await page.evaluate(()=>openAskWordExportModal('msg',null));
 assert.equal(await page.locator('[value=case]').isChecked(),true);assert((await page.locator('[data-case-label]').innerText()).includes('匿名案件'));
 await page.evaluate(()=>exportAskAnswer('msg','docx',null,'legal_standard',null,'case'));
 assert.equal(await page.evaluate(()=>window.savedCase),7);assert(!(await page.evaluate(()=>window.savedElsewhere)));
 await page.evaluate(async()=>{
   record.wordLayout='custom_saved';
   renderAskWordLayoutGrid=modal=>modal.querySelector('[data-layout]').classList.toggle('selected',askWordExportState.layout==='custom_saved');
   ApexDownloads.fetch=async route=>{window.route=route;return {ok:true,headers:new Headers()}};
   await openAskWordExportModal('msg',null);
   await exportAskAnswer('msg','docx',null,askWordExportState.layout,null,'case');
 });
 assert.equal(await page.evaluate(()=>new URL(window.route,'https://example.invalid').searchParams.get('layout')),'custom_saved');
 await page.evaluate(async()=>{record.wordLayout='custom_deleted';await openAskWordExportModal('msg',null)});
 assert.equal(await page.evaluate(()=>askWordExportState.layout),'legal_standard');
 const editor=await browser.newPage();
 await editor.addScriptTag({path:'frontend/app-source/ai-word-export.js'});
 const state=await editor.evaluate(()=>{
   const m=ensureAskWordExportModal();
   const layout={...ASK_WORD_DEFAULT_CUSTOM_LAYOUT, recognition_token:'token', document_type:'裁决书',
     sample:{version:3,body:{sz:24},page:{logoWidth:2400,useLogo:true}}};
   fillAskWordLayoutEditor(m,layout,{mode:'local',paragraphs:2});
   const fresh=readAskWordLayoutEditor(m);
   m.querySelector('[name=sample_logo]').click();
   const edited=readAskWordLayoutEditor(m);
   askWordCustomLayouts=[{id:'custom_test',document_type:'裁决书'}];
   return {local:!m.querySelector('.ask-word-sample-ai').checked,token:fresh.recognition_token,
     original:!fresh.use_stella_logo && fresh.sample.page.useLogo,override:edited.use_stella_logo,
     selected:matchAskWordLayout('', '某仲裁委员会\nARBITRATION\n裁\n决\n书')};
 });
 assert.deepStrictEqual(state,{local:true,token:'token',original:true,override:true,selected:'custom_test'});
 await browser.close();console.log('word case export default passed');
})().catch(error=>{console.error(error);process.exit(1)});
