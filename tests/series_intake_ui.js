const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const context = vm.createContext({});
vm.runInContext(`
  const window = globalThis;
  const state = {seriesWorkspace:{id:7},seriesSideSession:null};
  const requests = [];
  const responses = [];
  let refreshCount = 0;
  const form = {fields:[], groups:[]};
  const elements = {
    seriesSideBody:{innerHTML:'',querySelectorAll(key){return key.includes('party') ? form.groups : form.fields;}},
    seriesSideFoot:{innerHTML:''},
    seriesSideSubtitle:{}, seriesIntakeCount:{}, seriesIntakeReadText:{},
    seriesIntakeText:{focus(){}},
    seriesIntakeName:{value:'匿名子案'}
  };
  const $ = id => elements[id];
  const seriesIcon = () => '', caseDetailIcon = () => '';
  const esc = value => String(value ?? '').replaceAll('<','&lt;');
  const requireOnlineAction = () => true;
  function showSeriesSide(){state.seriesSideSession = {workspace:state.seriesWorkspace};}
  function closeSeriesSide(){state.seriesSideSession = null;}
  async function api(url, options){requests.push({url, body:JSON.parse(options.body || '{}')}); return responses.shift();}
  async function reloadSeriesWorkspace(){refreshCount += 1;state.seriesWorkspace = {...state.seriesWorkspace};}
`, context);
vm.runInContext(fs.readFileSync(path.resolve(__dirname,'../frontend/apex-file-picker.js'),'utf8'),context);
vm.runInContext(fs.readFileSync(path.resolve(__dirname,'../frontend/case-manager/series-intake.js'),'utf8'),context);
const run = source => vm.runInContext(source, context);

(async () => {
  run('openSeriesIntake();');
  assert.equal(run('requests.length'), 0);
  assert.match(run("$('seriesSideBody').innerHTML"), /AI 识别立案/);
  assert.match(run("$('seriesSideBody').innerHTML"), /选择案件文件夹/);
  assert.match(run("$('seriesSideBody').innerHTML"), /上传 PDF、截图或 TXT/);
  run(`updateSeriesIntakeText('来件含案号'); responses.push({items:[{
    case_no:'（2026）匿名民初12号', match:{status:'new'}, court:'匿名人民法院',
    evidence:{case_no:'来件原文'}, parties:[{name:'共同当事人'},{name:'匿名乙',role:'申请人'}]
  }],common_names:['共同当事人'],series_case_type:'合同纠纷'});`);
  await run('previewSeriesIntakeText()');
  assert.equal(run('requests[0].url'), '/api/case-manager/series/7/intake-preview');
  assert.match(run("$('seriesSideBody').innerHTML"), /来件原文/);
  assert.doesNotMatch(run("$('seriesSideBody').innerHTML"), /共同当事人|<select/);
  assert.match(run("$('seriesSideFoot').innerHTML"), /确认新增子案/);

  run(`form.fields=[{value:' 匿名人民法院 ',dataset:{seriesIntakeField:'court'}}];
    form.groups=[{value:'other',dataset:{seriesIntakeParty:'0'}}];
    responses.push({status:'created',child_id:9,series_code:'003',display_name:'匿名子案'});`);
  await run('commitSeriesIntake()');
  assert.equal(run('requests[1].url'), '/api/case-manager/series/7/intake-commit');
  assert.equal(run('requests[1].body.parties[0].party_group'), 'other');
  assert.equal(run('requests[1].body.court'), '匿名人民法院');
  assert.equal(run('refreshCount'), 1);
  assert.match(run("$('seriesSideBody').innerHTML"), /子案 003 · 匿名子案/);
  assert.match(run("$('seriesSideFoot').innerHTML"), /openSeriesChildDetail\(9\)/);

  run(`resetSeriesIntakeReview();
    responses.push({session:'fixture',files:['阅读.pdf','无关.pdf']});`);
  await run('pickSeriesIntakeFolder()');
  await run('recognizeSeriesIntakeFiles(false)');
  assert.equal(run('requests.length'), 3);
  run(`selectSeriesIntakeFiles(['阅读.pdf'],true); responses.push({consent_required:['阅读.pdf']});`);
  await run('recognizeSeriesIntakeFiles(false)');
  assert.equal(run('requests.length'), 4);
  assert.equal(run('requests[3].body.allow_cloud_ocr'), false);
  assert.equal(run('requests[3].body.paths.join()'), '阅读.pdf');
  assert.match(run("$('seriesSideFoot').innerHTML"), /同意云端 OCR 并继续/);
  run(`responses.push({case_numbers:[{case_no:'(2026) 匿名民初 12 号',source:'第 1 页'}]},
    {items:[{case_no:'（2026）匿名民初12号',match:{status:'existing',id:9,missing:[]}}]});`);
  await run('recognizeSeriesIntakeFiles(true)');
  assert.equal(run('requests[4].body.allow_cloud_ocr'), true);
  assert.equal(run('requests[5].body.case_numbers[0]'), '（2026）匿名民初12号');
  assert.match(run("$('seriesSideBody').innerHTML"), /第 1 页/);
  assert.match(run("$('seriesSideFoot').innerHTML"), /查看子案/);
  assert.doesNotMatch(run("$('seriesSideFoot').innerHTML"), /确认新增子案/);
  run(`resetSeriesIntakeReview(); responses.push({consent_required:['阅读.pdf']})`);
  await run('recognizeSeriesIntakeFiles(false)');
  run(`selectSeriesIntakeFiles(['无关.pdf'],true)`);
  await run('recognizeSeriesIntakeFiles(true)');
  assert.equal(run('requests.length'), 7, 'a changed selection cannot reuse OCR consent');
  run(`clearSeriesIntakeFiles();selectSeriesIntakeFiles(Array.from({length:101},(_,i)=>i+'.pdf'),true)`);
  assert.equal(run('currentSeriesIntake().selected.size'), 0);
  assert.match(run("$('seriesSideBody').innerHTML"), /每次最多识别 100 份/);
  run(`switchSeriesIntakeMode('start');responses.push({items:[]})`);
  assert.equal(run('currentSeriesIntake().text'),'来件含案号');
  await run('previewSeriesIntakeText()');
  assert.match(run("$('seriesSideBody').innerHTML"), /未识别到完整案号/);
  assert.match(run("$('seriesSideBody').innerHTML"), /来件含案号/);
  run(`responses.push({items:[{case_no:'（2026）示仲012号',match:{status:'blocked',reason:'需核对归属'}}]})`);
  await run('previewSeriesIntakeText()');
  await run('commitSeriesIntake()');
  assert.equal(run('requests.length'), 9);
  assert.doesNotMatch(run("$('seriesSideFoot').innerHTML"), /commitSeriesIntake/);
  process.stdout.write('Series intake frontend flow passed\n');
})().catch(error => { console.error(error); process.exitCode = 1; });
