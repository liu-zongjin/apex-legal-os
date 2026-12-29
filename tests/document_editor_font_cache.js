// Run with node --test tests/document_editor_font_cache.js
const test = require('node:test');
const assert = require('node:assert/strict');
const {localFonts,isLocalFontData} = require('../scripts/document_editor/local-fonts.js');

test('one resident TTC backs distinct faces after the wrapper is collected',async t=>{
  const original=global.WeakRef;
  t.after(()=>{global.WeakRef=original});
  global.WeakRef=class {
    constructor(value){this.data=value instanceof Uint8Array?value:undefined}
    deref(){return this.data}
  };
  let reads=0;
  const faces=[400,700].map((weight,i)=>({family:'示例',i,weight,faceIndex:i}));
  const catalogue=localFonts(faces,async()=>{
    reads++;
    return new Response(new Uint8Array(1024*1024));
  },async()=> 'identical');
  const {sources:[normal,bold]}=await catalogue.resolve({faces});
  assert.equal(normal.bytes,bold.bytes);
  assert.ok(isLocalFontData(normal.bytes));
  assert.equal(isLocalFontData(normal.bytes.slice()),false);
  assert.equal(bold.faceIndex,1);
  assert.equal(normal.request.weight,400);
  const again=await catalogue.resolve({faces:[faces[1]]});
  assert.equal(again.sources[0].bytes,bold.bytes);
  assert.equal(again.sources[0].request.weight,700);
  assert.equal(reads,2);
});

test('large faces share in-flight reads and retain their admission after collection', async t => {
  // Simulate collection deterministically, without depending on V8's GC schedule.
  const weak = global.WeakRef;
  let epoch = 0;
  t.after(() => { global.WeakRef = weak; });
  global.WeakRef = class {
    constructor(value) { this.value = value; this.epoch = epoch; }
    deref() { return this.epoch === epoch ? this.value : undefined; }
  };
  const face = {family:'Alias Test', weight:400, i:1, alias:['仿宋示例']};
  let reads = 0;
  const bytes = new Uint8Array(1024 * 1024);
  const {resolve,paperFace} = localFonts([face],async () => {
    reads++;
    return {headers:{get: () => String(bytes.length)},arrayBuffer:async () => bytes.slice().buffer};
  }, async data => String(data[0]));
  const request = () => resolve({families:['仿宋示例','Alias Test']});
  for (let i = 0; i < 3; i++) {
    const [a,b] = await Promise.all([request(), request()]);
    assert.equal(a.sources.length,1);
    assert.equal(a.sources[0],b.sources[0]);
    assert.equal(reads,i + 1);
    epoch++;
  }
  assert.deepEqual(paperFace('仿宋示例',false,false),['Alias Test',0,'sha256:0',false]);
  // A different file cannot silently take over an existing hash and font id.
  bytes[0]=42;
  assert.equal((await request()).sources.length,0);
  assert.deepEqual(paperFace('仿宋示例',false,false),['Alias Test',0,'sha256:0',true]);
  bytes[0]=0;
  assert.equal((await request()).sources.length,1);
});
