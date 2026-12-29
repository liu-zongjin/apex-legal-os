const test=require('node:test');
const assert=require('node:assert/strict');
const {confirmedFind,confirmedSubset}=require('../scripts/document_editor/find-batch.js');

const body={blockId:'/word/document.xml#1',start:1,length:2,text:'定金'};
const next={...body,start:9};
const header={...body,blockId:'/word/header1.xml#1',scope:{kind:'headerFooter',rId:'rId7'}};
const found={matches:[body,next,header],truncated:true};

test('only the exact confirmed occurrences reach the writer, including across stories',()=>{
  const result=confirmedSubset(found,[{...next},{...header}]);
  assert.deepEqual(result,{matches:[next,header],truncated:false});
  assert.equal(result.matches[1],header);
  assert.equal(found.truncated,true);
  assert.equal(found.matches.length,3);
});

test('never broaden empty, stale, duplicate or re-ordered sets',()=>{
  for(const hits of [[],[next,next],[next,body],[body,{...next,length:3}],
    [body,{...next,start:10}],[{...body,text:'订金'}],[{...body,blockId:'other'}]]){
    assert.equal(confirmedSubset(found,hits),null);
  }
  const command={type:'replaceAllMatches',query:'',text:'修改',[confirmedFind]:{query:'定金',hits:[next]}};
  const serialized=JSON.parse(JSON.stringify(command));
  assert.equal(serialized.query,'');
  assert.equal(serialized[confirmedFind],undefined);
});
