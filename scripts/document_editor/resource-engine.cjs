// Adapters for the locked EigenPal build. Only change copy/compression
// decisions, leaving validation, CRCs, cooperative yields and limits intact.
const path=require('node:path');
function patch(src,edits){
  for(const [from,to,count=1] of edits){
    if(src.split(from).length!==count+1)throw Error('Review the DOCX resource integration: '+from);
    src=src.replaceAll(from,()=>to);
  }
  return src;
}

exports.fonts=src=>{
  const file=JSON.stringify(path.join(__dirname,'local-fonts.js'));
  // Only accept the private local-font resolver's own single-byte arrays.
  // Keep the original ownership boundary for embedded or supplied fonts.
  return 'import {isLocalFontData} from '+file+';\n'+patch(src,[
    ['function H(e){let t=new Uint8Array(', 'function H(e){if(isLocalFontData(e))return e;let t=new Uint8Array(']
  ]);
};

exports.packageWriter=src=>{
  const file=JSON.stringify(path.join(__dirname,'docx-zip.js'));
  // o4 writes the common fields of both the local and central headers.
  return 'import {storedBitmap} from '+file+';\n'+patch(src,[
    ['function*i4(e,t,n=Qme){','function*i4(e,t,n=Qme,storeMedia=true){'],
    ['let p=yield*tfe(m),x=yield*n(m);i.push({name:f,',
     'let p=yield*tfe(m),stored=storeMedia&&storedBitmap(u),x=stored?m:yield*n(m);i.push({name:f,stored,'],
    // A bitmap may itself contain uncompressed data. If storing it would
    // breach the smaller host's limit, retry the original writer before
    // allocating the output. Its input is the package's repeatable part Map.
    ['let s=new Uint8Array(a+l+22),d=new DataView(s.buffer),c=a;',
     'if(a+l+22>16*1024**2&&i.some(part=>part.stored)){i.length=0;return yield*i4(e,t,n,false)}'+
     'let s=new Uint8Array(a+l+22),d=new DataView(s.buffer),c=a;'],
    ['e.setUint16(t+4,8,true),e.setUint32(t+6,r,true)','e.setUint16(t+4,n.stored?0:8,true),e.setUint32(t+6,r,true)']
  ]);
};

// The session memo is in addition to the original, decoded package, undo
// history and host versions. Keep it for small documents only. Each call
// still returns its own ZIP, including a fresh slice on a cache hit.
exports.session=src=>{
  const memo='function js(){let e=new WeakMap;function*t(n){let o=e.get(n);if(o)return o.slice();'+
    'let a=yield*th(n);return e=new WeakMap,a.byteLength<=Cc&&e.set(n,a.slice()),a}';
  return patch(src,[['var Cc=8*1024*1024;'+memo,'var Cc=1024*1024;'+memo]]);
};

exports.surface=src=>patch(src,[
  ['return (await Hz(o?await o:e.saveSteps(),t)).slice().buffer',
   'const zip=await Hz(o?await o:e.saveSteps(),t);return zip.byteLength===zip.buffer.byteLength?zip.buffer:zip.slice().buffer'],
  // Both browser constructors snapshot the supplied BufferSource. Preserve
  // byte offsets by passing the view itself, never its entire backing store.
  ['new Blob([new Uint8Array(n)],{type:r})','new Blob([n],{type:r})'],
  ['let o=new Uint8Array(r);return URL.createObjectURL(new Blob([o],{type:n}))',
   'return URL.createObjectURL(new Blob([r],{type:n}))'],
  ['new t(n,r.slice().buffer,o)','new t(n,r,o)',2]
]);
