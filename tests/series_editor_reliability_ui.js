/* Anonymous browser regressions; never connects to the live service. */
const fs = require('fs'), path = require('path'), assert = require('node:assert/strict'), acorn = require('acorn');
const { chromium, webkit } = require(process.env.STELLA_PLAYWRIGHT_MODULE || 'playwright');
const root = path.resolve(__dirname, '..');
const source = fs.readFileSync(path.join(root, 'frontend/case-manager.js'), 'utf8');
const names = new Set(['seriesNumberRowHtml', 'seriesNumberEditorHtml', 'collectSeriesNumberEditor',
  'openSeriesChildEditor', 'openSeriesChildDetail', 'saveSeriesChild', 'addSeriesInlineRow',
  'persistSeriesColumns', 'persistSeriesPublicUpdate', 'applySavedSeriesPublicValues', 'discardSeriesPublicEditor',
  'updateSeriesPublicFieldLabel', 'toggleSeriesPublicFieldHidden', 'renderSeriesPublicFieldOrderPanel',
  'seriesPublicValue', 'seriesPublicChanges', 'seriesFieldOrderValues', 'showSeriesSide', 'closeSeriesSide',
  'beginSeriesSideRequest', 'isCurrentSeriesSideRequest', 'saveSeriesInlineCell',
  'seriesBatchChoiceHtml', 'selectSeriesBatchChoice', 'openSeriesBatchPanel', 'renderSeriesBatchFields',
  'toggleSeriesBatchStage', 'seriesBatchDraft', 'seriesBatchNotice', 'seriesBatchHasChanges',
  'renderSeriesBatchFooter', 'renderSeriesBatchPreview', 'moveSeriesBatchPage', 'editSeriesBatch',
  'runSeriesBatch', 'confirmSeriesBatch',
  'persistSeriesCellBatch','persistSeriesCellFormatBatch','seriesColumnDrop']);
const constants = new Set(['SERIES_BATCH_OPERATIONS','SERIES_BATCH_FIELDS','SERIES_BATCH_STATUSES']);
const code = acorn.parse(source, { ecmaVersion: 'latest' }).body
  .filter(n => n.type === 'FunctionDeclaration' && names.has(n.id.name)
    || n.type === 'VariableDeclaration' && n.declarations.some(d=>constants.has(d.id.name)))
  .map(n => source.slice(n.start, n.end)).join('\n');
(async () => {
  for (const engine of [chromium, webkit]) {
    const executablePath = engine===webkit ? process.env.STELLA_WEBKIT_EXECUTABLE : process.env.STELLA_CHROMIUM_EXECUTABLE;
    const browser = await engine.launch({headless:true,executablePath});
    try {
      const page = await browser.newPage(), errors = [], failures = [];
      page.on('pageerror', error => errors.push(error.message));
      await page.setContent('<div id="seriesSide"><div id="seriesSideTitle"></div><div id="seriesSideSubtitle"></div><div id="seriesSideBody"></div><div id="seriesSideFoot"></div></div><div id="numbers"></div>');
      await page.addScriptTag({ content: `
        const $=id=>document.getElementById(id), state={}; let seriesEditorRowSeed=0;
        const workspace=id=>({id,case_type:'示例案由',children:[],stats:{total:0,active:0},profile:{}});
        let calls=[],reloads=[],drawers=[],pending=[],history=[],deferred=false,bulkReplies=[];
        function reset(){Object.keys(state).forEach(k=>delete state[k]);state.seriesWorkspace=workspace(1);state.seriesSelectedChildIds=new Set([101]);calls=[];reloads=[];drawers=[];pending=[];history=[];deferred=false;bulkReplies=[];}
        async function api(url,opts={}){
          calls.push({url,opts});
          if(deferred)return new Promise(resolve=>pending.push(resolve));
          if((url.endsWith('/bulk')||url.endsWith('/bulk-preview'))&&bulkReplies.length){
            const reply=bulkReplies.shift();
            if(reply instanceof Error)throw reply;
            return reply;
          }
          return {};
        }
        function bulkPreview(operation, ids=[101]){
          return {preview_token:'preview-1',operation,count:ids.length,changed_count:ids.length,series_changes:[],
            rows:ids.map(id=>({id,series_code:'子案 '+id,display_name:'匿名子案 <'+id+'>',
              changes:[{field:'source_status',label:'案件状态',before:'在办',after:'已归档'}]}))};
        }
        function esc(v){return String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
        function toast(){} function activateSeriesLookups(){} function requireOnlineAction(){return true}
        function isOfflineReadonly(){return false}function applySeriesDetailMappings(item){return item}function decorateSeriesWorkspaceChildren(item){return item}
        function seriesEditorTableFieldsHtml(){return ''}function seriesEditorColumnLabel(k,v){return v}function seriesEditorGroupLabel(k,v){return v}
        function seriesLookupInput(id,value,kind){return '<input id="'+id+'" data-series-lookup="'+kind+'" value="'+esc(value)+'">'}
        function seriesModeField(){return ''}function seriesPartyEditorHtml(){return ''}function childClaimEditorHtml(){return ''}function childMilestoneEditorHtml(){return ''}
        function collectChildForm(){return {display_name:'匿名子案'}} function currentSeriesSettings(){return {}}
        function renderSeriesWorkspace(){} function invalidateSeriesOverview(){} function currentSeriesColumns(){return state.seriesWorkspace.profile.table_columns||[]} function scheduleCaseOfflineSnapshot(){}
        function renderSeriesChildTable(){} function markApexReorderCommitted(){}
        function pushSeriesHistory(item){history.push(item)}
        function cloneSeriesCellFormat(v){return JSON.parse(JSON.stringify(v||{}))}function seriesCellValue(item,key){return item[key]}function seriesCellFormatHasContent(v){return Object.keys(v||{}).length>0}
        async function reloadSeriesWorkspace(){reloads.push(state.seriesWorkspace.id)} async function refreshAll(){}
        function openCaseDetailDrawer(item,id){drawers.push({item,id})}function confirm(){return true}
        ${code}
        reset();
      ` });
      const check = async (name, action) => { try { await page.evaluate(() => reset()); await action(); } catch (e) { failures.push(name + ': ' + e.message); } };
      await check('case-number dates survive editing and reordering', async () => {
        const result = await page.evaluate(() => {
          const dates = { first_filing_at: '2026-01-02', first_judgment_served_at: '2026-03-04', second_filing_at: '2026-05-06', second_judgment_effective_at: '2026-07-08' };
          $('numbers').innerHTML = seriesNumberEditorHtml([{ ...dates, case_no: '示例案号甲', court: '示例机构甲', handler_contact: '匿名经办人' }, { case_no: '示例案号乙', first_filing_at: '2026-09-01' }], 'numberList');
          const rows = $('numberList').querySelectorAll('[data-series-number-row]');
          rows[0].querySelector('[data-number-case-no]').value = '修改后的案号甲';
          $('numberList').prepend(rows[1]);
          return { dates, values: collectSeriesNumberEditor('numberList') };
        });
        assert.equal(result.values[0].first_filing_at, '2026-09-01');
        for (const [key, value] of Object.entries(result.dates)) assert.equal(result.values[1][key], value);
        assert.equal(result.values[1].case_no, '修改后的案号甲');
        assert.equal(result.values[1].handler_contact, '匿名经办人');
      });
      await check('late editor result cannot overwrite a newer child', async () => {
        const name = await page.evaluate(async () => {
          deferred = true; const a = openSeriesChildEditor(11), b = openSeriesChildEditor(12);
          pending[1]({ display_name: '子案乙' }); await b;
          pending[0]({ display_name: '子案甲' }); await a;
          return $('childFormName').value;
        });
        assert.equal(name, '子案乙');
      });
      await check('cancel invalidates loading editor', async () => {
        assert.equal(await page.evaluate(async () => {
          deferred = true; const load = openSeriesChildEditor(11); closeSeriesSide();
          pending[0]({ display_name: '已取消的子案' }); await load;
          return $('seriesSide').classList.contains('show');
        }), false);
      });
      await check('late detail cannot open in another series', async () => {
        const count = await page.evaluate(async () => {
          deferred = true; const load = openSeriesChildDetail(11);
          state.seriesWorkspace = workspace(2); pending[0]({ id: 11 }); await load; return drawers.length;
        });
        assert.equal(count, 0);
      });
      await check('repeated save creates one child and leaves a newer panel intact', async () => {
        const result = await page.evaluate(async () => {
          await openSeriesChildEditor(); deferred = true;
          const a = saveSeriesChild(0), b = saveSeriesChild(0);
          const count = calls.length;
          state.seriesWorkspace = workspace(2); showSeriesSide('新面板', '', '新内容');
          pending.forEach(resolve => resolve({ id: 101 })); await Promise.all([a, b]);
          return { count, title: $('seriesSideTitle').textContent, shown: $('seriesSide').classList.contains('show'), reloads };
        });
        assert.equal(result.count, 1); assert.equal(result.title, '新面板'); assert(result.shown); assert.deepEqual(result.reloads, []);
      });
      await check('ordinary child save still closes and refreshes its original series', async () => {
        const result = await page.evaluate(async () => {
          deferred = true; const load = openSeriesChildEditor(11); pending[0]({ display_name: '示例子案' }); await load;
          deferred = false; calls = []; await saveSeriesChild(11);
          return { calls, reloads, shown: $('seriesSide').classList.contains('show') };
        });
        assert.equal(result.calls[0].url, '/api/case-manager/series/1/children/11');
        assert.equal(result.calls[0].opts.method, 'PUT'); assert.deepEqual(result.reloads, [1]); assert.equal(result.shown, false);
      });
      await check('late inline add does not append to another series', async () => {
        const count = await page.evaluate(async () => {
          deferred = true; const add = addSeriesInlineRow(); state.seriesWorkspace = workspace(2);
          pending[0]({ id: 101 }); await add; return state.seriesWorkspace.children.length;
        });
        assert.equal(count, 0);
      });
      await check('late cell save does not enter another series undo history', async () => {
        const result = await page.evaluate(async () => {
          const input=document.createElement('input');input.defaultValue='旧值';input.value='新值';document.body.append(input);
          deferred=true;const save=saveSeriesInlineCell(input,101,'memo');
          state.seriesWorkspace=workspace(2);pending[0]({id:101,memo:'新值'});await save;input.remove();
          return {history,reloads,id:state.seriesWorkspace.id};
        });
        assert.deepEqual(result.history,[]);assert.deepEqual(result.reloads,[]);assert.equal(result.id,2);
      });
      await check('current cell save updates the row and records undo', async () => {
        const result=await page.evaluate(async()=>{
          const input=document.createElement('input');input.defaultValue='旧值';input.value='新值';
          state.seriesWorkspace.children=[{id:101,memo:'旧值'}];deferred=true;
          const save=saveSeriesInlineCell(input,101,'memo');pending[0]({id:101,memo:'新值'});await save;
          return {row:state.seriesWorkspace.children[0],history,defaultValue:input.defaultValue,saving:input.classList.contains('saving')};
        });
        assert.equal(result.row.memo,'新值');assert.equal(result.history.length,1);assert.equal(result.defaultValue,'新值');assert.equal(result.saving,false);
      });
      for(const format of [false,true])await check('late batch '+(format?'format':'value')+' save does not pollute another series',async()=>{
        const result=await page.evaluate(async(format)=>{
          state.seriesWorkspace.children=[{id:101,memo:'旧值'}];deferred=true;
          const save=format?persistSeriesCellFormatBatch([{childId:101,field:'memo',format:{align:'right'}}]):persistSeriesCellBatch([{childId:101,field:'memo',value:'新值'}]);
          state.seriesWorkspace=workspace(2);pending[0]({});await save;return {history,reloads};
        },format);
        assert.deepEqual(result.history,[]);assert.deepEqual(result.reloads,[]);
      });
      await check('late column reorder cannot roll back another series columns',async()=>{
        const columns=await page.evaluate(async()=>{
          state.seriesWorkspace.profile.table_columns=[{key:'a'},{key:'b'}];deferred=true;
          const save=seriesColumnDrop({preventDefault(){},currentTarget:document.createElement('div'),dataTransfer:{getData(){return 'a'}}},'b');
          state.seriesWorkspace=workspace(2);state.seriesWorkspace.profile.table_columns=[{key:'other'}];
          pending[0]({items:[{key:'b'},{key:'a'}]});await save;return state.seriesWorkspace.profile.table_columns;
        });
        assert.deepEqual(columns,[{key:'other'}]);
      });
      await check('late column save does not alter another table', async () => {
        const result = await page.evaluate(async () => {
          deferred = true; const save = persistSeriesColumns([{ key: 'memo' }]); state.seriesWorkspace = workspace(2);
          pending[0]({ items: [{ key: 'memo' }] }); const accepted = await save;
          return { accepted, columns: state.seriesWorkspace.profile.table_columns || [] };
        });
        assert.equal(result.accepted, false); assert.deepEqual(result.columns, []);
      });
      await check('late common-field save does not replace another series', async () => {
        const id = await page.evaluate(async () => {
          deferred = true; const save = persistSeriesPublicUpdate({title:{expected:'系列甲',value:'新名称'}}, '已保存');
          state.seriesWorkspace = workspace(2); pending[0]({values:{title:'新名称'}}); await save; return state.seriesWorkspace.id;
        });
        assert.equal(id, 2);
      });
      await check('current column and common-field saves still render their results', async () => {
        const result = await page.evaluate(async () => {
          deferred = true; const columns = persistSeriesColumns([{ key: 'memo' }]); pending[0]({ items: [{ key: 'memo' }] });
          const accepted = await columns, savedColumns = state.seriesWorkspace.profile.table_columns;
          const common = persistSeriesPublicUpdate({title:{expected:'系列甲',value:'更新的公共信息'}}, '已保存');
          pending[1]({values:{title:'更新的公共信息'}});
          await common; return { accepted, savedColumns, title: state.seriesWorkspace.title, request:calls[1] };
        });
        assert(result.accepted); assert.deepEqual(result.savedColumns, [{ key: 'memo' }]); assert.equal(result.title, '更新的公共信息');
        assert.equal(result.request.url,'/api/case-manager/series/1/public');
        assert.equal(result.request.opts.method,'PATCH');
        assert.deepEqual(JSON.parse(result.request.opts.body),{changes:{title:{expected:'系列甲',value:'更新的公共信息'}}});
      });
      await check('closing public field settings discards rename and hide drafts',async()=>{
        const result=await page.evaluate(()=>{
          const original=[{key:'title',label:'原名称',hidden:false}];
          state.seriesWorkspace.profile.public_field_settings=original;
          showSeriesSide('编辑字段','','');
          const settings=seriesPublicValue(state.seriesWorkspace,'public_field_settings');
          state.seriesSideSession.publicFields={initialOrder:['title'],order:['title'],removed:new Set(),settings};
          updateSeriesPublicFieldLabel('title','草稿名称');
          toggleSeriesPublicFieldHidden('title');
          const changes=seriesPublicChanges(state.seriesWorkspace,seriesFieldOrderValues(state.seriesSideSession.publicFields));
          closeSeriesSide();
          return {settings:state.seriesWorkspace.profile.public_field_settings,draft:state.seriesSideSession,changes,writes:calls.length};
        });
        assert.deepEqual(result.settings,[{key:'title',label:'原名称',hidden:false}]);
        assert.equal(result.draft,null);
        assert.equal(result.writes,0);
        assert.deepEqual(result.changes.public_field_settings.value,[{key:'title',label:'草稿名称',hidden:true}]);
      });
      await check('batch archive previews exact IDs before a single guarded commit', async () => {
        await page.evaluate(() => { bulkReplies=[bulkPreview('archive'),{ok:true}];openSeriesBatchPanel(); });
        const chooser = page.locator('#seriesBatchOperationLabel').locator('..').locator('summary');
        await chooser.press('Enter');
        await page.getByRole('button',{name:'结案归档'}).click();
        await page.evaluate(() => state.seriesSelectedChildIds.add(102));
        await page.locator('#seriesBatchReview').click();
        await page.locator('#seriesBatchPreviewTitle').waitFor();
        assert.equal(await page.locator('#seriesBatchPreview li').count(),1);
        assert.match(await page.locator('#seriesBatchPreview li').innerText(),/匿名子案 <101>/);
        assert.match(await page.locator('#seriesBatchPreview li').innerText(),/在办[\s\S]*已归档/);
        assert.equal(await page.evaluate(() => calls.length),1);
        await page.evaluate(async () => { await Promise.all([confirmSeriesBatch(),confirmSeriesBatch()]); });
        const result = await page.evaluate(() => ({requests:calls.map(call=>[call.url,JSON.parse(call.opts.body)]),selected:[...state.seriesSelectedChildIds],reloads}));
        assert.deepEqual(result.requests,[
          ['/api/case-manager/series/1/children/bulk-preview',{child_ids:[101],operation:'archive',payload:{}}],
          ['/api/case-manager/series/1/children/bulk',{child_ids:[101],operation:'archive',payload:{},preview_token:'preview-1'}],
        ]);
        assert.deepEqual(result.selected,[102]);
        assert.deepEqual(result.reloads,[1]);
      });
      await check('batch expiry retains the original form values', async () => {
        await page.evaluate(() => {
          bulkReplies=[bulkPreview('set_fields'),Object.assign(new Error('子案已变化，请重新预览'),{status:409})];
          openSeriesBatchPanel();$('seriesBatchStage').value='复核阶段';
        });
        await page.locator('#seriesBatchReview').click();
        await page.locator('#seriesBatchConfirm').click();
        await page.locator('#seriesBatchNotice').waitFor();
        assert.match(await page.locator('#seriesBatchNotice').innerText(),/子案已变化/);
        assert.equal(await page.locator('#seriesBatchStage').inputValue(),'复核阶段');
        assert.equal(await page.locator('#seriesBatchConfirm').count(),0);
        assert.equal(await page.locator('#seriesBatchReview').evaluate(el=>el===document.activeElement),true);
      });
      await check('batch retry reuses the approved token and pagination bounds the preview DOM', async () => {
        await page.evaluate(() => {
          const ids=Array.from({length:42},(_,i)=>i+101);
          state.seriesSelectedChildIds=new Set(ids);
          bulkReplies=[bulkPreview('set_fields',ids),new Error('网络超时'),{ok:true}];
          openSeriesBatchPanel();
        });
        await page.locator('#seriesBatchReview').click();
        await page.locator('#seriesBatchPreviewTitle').waitFor();
        assert.equal(await page.locator('#seriesBatchPreview li').count(),40);
        await page.getByRole('button',{name:'下一页'}).click();
        assert.equal(await page.locator('#seriesBatchPreview li').count(),2);
        assert.match(await page.locator('#seriesBatchPreview li').last().innerText(),/匿名子案 <142>/);
        await page.locator('#seriesBatchConfirm').click();
        await page.getByRole('button',{name:'重试本次提交'}).click();
        const bodies = await page.evaluate(() => calls.slice(1).map(call=>call.opts.body));
        assert.equal(bodies.length,2);
        assert.equal(bodies[0],bodies[1]);
      });
      assert.deepEqual(errors, []);
      assert.deepEqual(failures, []);
      console.log(engine.name() + ': dates, stale child/editor/columns/common saves, cancel, duplicate save and atomic batch passed');
    } finally { await browser.close(); }
  }
})().catch(error => { console.error(error); process.exit(1); });
