// Local recommendations must work without a model, OCR or a case-content API.
const assert=require('node:assert/strict');
global.window={};
require('../frontend/pleading-goals.js');
const {stage,recommend,suggested} = window.StellaPleadingGoals;
function proposed(role,phase,files=[],notes='') {
  return recommend(role,phase,files,notes).filter(row=>row.selected).map(row=>row.id);
}
assert.equal(stage({case_type:'仲裁'},'申请人'),'仲裁');
assert.equal(stage({current_stage:'二审'},'一审被告'),'二审');
for(const [role,phase,main] of [
  ['原告','一审','complaint'],['被告','一审','defence'],
  ['仲裁申请人','仲裁','arbitration'],['仲裁被申请人','仲裁','arb_defence'],
  ['上诉人','二审','appeal'],['被上诉人','二审','response'],['再审申请人','再审','retrial']
]) assert.deepEqual(proposed(role,phase),[main]);
assert.deepEqual(proposed('一审被告','二审',['一审判决书.pdf']),[]);
assert.deepEqual(proposed('原告、被告','一审'),[]);
assert.deepEqual(proposed('上诉人及被上诉人','二审'),['appeal','response']);
assert.deepEqual(proposed('被上诉人','二审',[],'只做质证意见，暂不写答辩状'),['challenge']);
assert.deepEqual(proposed('被告','一审',['对方民事上诉状.docx']),['response']);
assert.deepEqual(proposed('','',[],'起草上诉状，准备二审答辩'),['appeal','response']);
assert.deepEqual(proposed('一审原告','一审',[],'对方提起上诉'),['response']);
assert.deepEqual(proposed('被上诉人','二审',[],'对方提起上诉，我方也上诉'),['appeal','response']);
assert.deepEqual(proposed('被上诉人','二审',[],'双方均上诉'),['appeal','response']);
assert.deepEqual(proposed('被上诉人','二审',[],'对方已上诉，只做质证意见'),['challenge']);
assert.deepEqual(proposed('上诉人','二审',[],'我方决定不上诉'),[]);
assert.deepEqual(proposed('被告','一审',[],'对方提起诉讼'),['defence']);
assert.deepEqual(proposed('','',[],'对方申请仲裁'),['arb_defence']);
assert.deepEqual(proposed('被告','一审',[],'只做证据清单'),['list']);
// A named deliverable should not silently include the rest of a filing packet.
function outputs(notes,phase='',role='') {
  return [...suggested(recommend(role,phase,[],notes),notes)];
}
for(const [request,...expected] of [
  ['帮我写一份答辩状，重点回应工程款','defence'],
  ['写一份民事上诉状','appeal'],
  ['对方已上诉，替我方起草二审答辩状','response'],
  ['请起草答辩状和质证意见','defence','challenge'],
  ['做一份民事起诉状，并附上证据目录','complaint','list'],
  ['起草《民事起诉状》、我方证据清单和证据合集','complaint','list','folder'],
  ['帮我做证据清单','list'],
  ['起草反诉状','counterclaim'],
  ['请准备仲裁反请求申请书','arb_counter'],
  ['请代拟一份仲裁申请书','arbitration'],
  ['仲裁答辩状','arb_defence'],
  ['对照民事上诉状写二审答辩状，不写代理词','response'],
  ['请参考之前的代理词和质证意见，起草庭审提纲','hearing'],
  ['参照一审答辩状，写一份二审答辩状','response'],
  ['只写管辖权异议申请书','jurisdiction'],
  ['请起草确认仲裁协议效力申请书','agreement'],
  ['请拟一份再审申请书','retrial']
]) assert.deepEqual(outputs(request),expected,request);
assert.deepEqual(outputs('帮我写答辩状','二审','一审被告'),['response']);
assert.deepEqual(outputs('帮我写答辩状','仲裁','被申请人'),['arb_defence']);
assert.deepEqual(outputs('我方收到仲裁通知，请写一份答辩状'),['arb_defence']);
assert.deepEqual(outputs('起草答辩状但不要写代理词'),['defence']);
assert.deepEqual(outputs('对方已上诉，请写一份答辩状','一审','原告'),['response']);
assert.deepEqual(outputs('写一份答辩状','再审','再审被申请人'),[]);
assert.deepEqual(outputs('写撤诉申请书和延期举证申请书','一审','原告'),[]);
assert.deepEqual(outputs('帮我起草一份财产调查令申请书','一审','被告'),[]);
assert.deepEqual(outputs('双方均上诉','二审'),['appeal','response','list','folder']);
for(const text of ['参考我方起诉状','已提交一审答辩状','对方提交了代理词和质证意见','请阅读二审答辩状',
  '不要替我方写民事起诉状','参考旧案代理词','对方要求写仲裁申请书','注意引用证据清单中的原文','上诉人已出庭']) {
  assert.deepEqual(outputs(text),[],text);
}
assert.deepEqual(outputs('不必起草一审答辩状','一审','被告'),[]);
const other=recommend('甲公司 · 原告','一审',[],'帮我写一份财产保全申请书');
assert.deepEqual(other.filter(row=>row.selected).map(row=>[row.id,row.title]),[['custom','财产保全申请书']]);
const plaintiff=recommend('甲公司 · 原告','一审',['民事起诉状.docx','一审判决书.pdf','庭审笔录.pdf'],'');
assert.ok(!plaintiff.some(r=>r.id==='defence'||r.id==='jurisdiction'));
assert.deepEqual([...suggested(plaintiff,'')],['complaint','list','folder']);
assert.deepEqual([...suggested(plaintiff,'只写民事起诉状')],['complaint']);
assert.deepEqual([...suggested(plaintiff,'不做证据合集')],['complaint','list']);
assert.ok(!recommend('甲公司 · 仲裁申请人','仲裁',['仲裁申请书.docx'],'').some(r=>r.id==='arb_defence'||r.id==='agreement'));
assert.ok(recommend('','',['庭审笔录.pdf'],'').some(row=>row.id==='brief'));
assert.ok(recommend('被告','一审',[],'').some(row=>row.id==='jurisdiction'&&!row.selected));
assert.ok(recommend('仲裁被申请人','仲裁',[],'').some(row=>row.id==='agreement'&&!row.selected));
console.log('Pleading recommendations passed');
