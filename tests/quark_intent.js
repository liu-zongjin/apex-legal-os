// Run with node tests/quark_intent.js. No browser, drive, or application profile.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const parse = vm.runInThisContext(fs.readFileSync('frontend/app-source/ai-quark-intent.js', 'utf8') + '\nparseAskQuarkIntent');

function check(query, targets, active = false) {
  assert.deepEqual(parse(query, active), {query, targets: targets.map(([name, kind]) => ({name, kind}))}, query);
}

check('请查阅我的夸克网盘中“项目甲（1）”文件夹，梳理履行情况。', [['项目甲（1）', 'folder']]);
check('帮我在夸克云盘里查找名为“证据（续）”的文件夹，列明日期。', [['证据（续）', 'folder']]);
check('请从夸克网盘的甲项目资料文件夹中查一下交付日期。', [['甲项目资料', 'folder']]);
check('请查看夸克中的项目甲 2026 文件夹里的往来函件', [['项目甲 2026', 'folder']]);
check('请阅读夸克网盘上的合同（修订版）.docx，说明第3条', [['合同（修订版）.docx', 'file']]);
check('请打开夸克网盘文件夹「材料 A」，总结其中的争议。', [['材料 A', 'folder']]);
check('@夸克 搜索《付款汇总》', [['付款汇总', 'any']]);
check('@夸克 请读取“项目甲”文件夹，帮我分析其中的往来邮件。', [['项目甲', 'folder']]);
check('＠夸克网盘：找一下“验收单.PDF”，回答“谁签了字”', [['验收单.PDF', 'file']]);
check('请对比夸克网盘的“项目甲”和“项目乙”两个文件夹', [['项目甲', 'folder'], ['项目乙', 'folder']]);
check('请到夸克网盘里帮我搜索竣工记录，分析其中的验收日期。', [['竣工记录', 'any']]);
check('请阅读夸克云盘中《文件一.pdf》《文件二.pdf》', [['文件一.pdf', 'file'], ['文件二.pdf', 'file']]);
check('请查阅夸克云盘的文件1.pdf', [['文件1.pdf', 'file']]);
check('请查阅夸克网盘里的甲资料、乙资料文件夹', [['甲资料', 'folder'], ['乙资料', 'folder']]);
check('请查看夸克云盘中“项目甲”目录和《结算单.xlsx》', [['项目甲', 'folder'], ['结算单.xlsx', 'file']]);
check('在夸克网盘里找一下文稿一.pdf、文稿二.pdf', [['文稿一.pdf', 'file'], ['文稿二.pdf', 'file']]);
check('请用夸克网盘回答付款日期是什么时候？', []);
check('@夸克 谁签署了合同？', []);
check('改查“新材料”文件夹，签署时间有变吗？', [['新材料', 'folder']], true);
check('换成复函.pdf，重新总结', [['复函.pdf', 'file']], true);

for (const query of ['请根据夸克网盘指定的文件夹答复', '查找夸克网盘“未闭合的文件夹', '请查看夸克中的“甲”和另一个文件夹']) {
  assert.deepEqual(parse(query), {query, targets: [], needsTarget: true}, query);
}
for (const query of [
  '', '夸克网盘又出故障了。', '请查一下夸克网盘为什么打不开', '请分析夸克网盘和其他云盘的区别',
  '夸克网盘搜索失败怎么办？', '夸克网盘检索结果不对，帮我看看问题', '请分析夸克网盘出现的故障', '看看夸克网盘连接失败的原因', '请介绍夸克网盘的功能',
  '请不要用夸克网盘查找“合同”', '请在夸克网盘里不要查“文件”',
  '不要调用夸克', '他说“请查阅我的夸克网盘里的甲文件夹”', '“@夸克 读取甲.pdf”', '把“请查夸克网盘”翻译成英文',
  '请帮我查看本地文件夹', '我把文件放在夸克网盘里了', '夸克网盘是什么？', '改查“新材料”文件夹',
]) assert.equal(parse(query), null, query);
for (const query of ['那付款期限呢？', '请继续。', '再查一下“工程量”是否重复计算', '查找“验收日期”的依据', '再看看这份文件', '请总结刚才的文件', '请分析“违约金”条款', '说明“甲”是什么意思？', '请查看本地文件夹']) {
  assert.equal(parse(query, true), null, query);
}
console.log('Quark explicit commands, folder and file references, follow-ups and non-commands passed');
