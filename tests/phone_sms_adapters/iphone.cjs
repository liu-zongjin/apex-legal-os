// Exercise the exact signed inline source against Scriptable's documented surface.
// No phone, files, credentials, or external requests. Python drives the real gateway.
'use strict';
const readline = require('node:readline');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const lines = readline.createInterface({input:process.stdin})[Symbol.asyncIterator]();
const output = data => process.stdout.write(JSON.stringify(data)+'\n');
const read = async () => JSON.parse((await lines.next()).value);
const files = new Map(), secrets = new Map();
class Data {
  constructor(bytes){this.raw = Buffer.from(bytes);}
  static fromBytes(bytes){return new Data(bytes);}
  static fromString(text){return new Data(text);}
  static fromBase64String(text){return new Data(Buffer.from(text,'base64'));}
  toBase64String(){return this.raw.toString('base64');}
  toRawString(){return this.raw.toString();}
  getBytes(){return Array.from(this.raw);}
}
let attempts = 0;
const runtime = {
  Data,
  UUID:{string:()=>crypto.randomUUID()},
  Keychain:{contains:n=>secrets.has(n),get:n=>secrets.get(n),set:(n,x)=>secrets.set(n,x)},
  WebView:class {
    async loadHTML(html){assert.ok(html.includes('default-src'));}
    async evaluateJavaScript(code){
      assert.equal(code,'Array.from(crypto.getRandomValues(new Uint8Array(32)))');
      return Array.from(crypto.randomBytes(32));
    }
  },
  FileManager:{ local:()=>({
    joinPath:(a,b)=>a+'/'+b, libraryDirectory:()=>'/private',
    listContents:path=>[...files.keys()].map(k=>k.substring(path.length+1)),
    readString:k=>files.get(k),writeString:(k,v)=>files.set(k,v),
    fileExists:k=>k==='/private/stella.court.iphone.v1'||files.has(k),
    move:(a,b)=>{files.set(b,files.get(a));files.delete(a);},remove:k=>files.delete(k)
  })},
  Request:class {
    constructor(url){assert.equal(url,'https://192.168.23.10:18867/phone-sms/iphone');}
    async loadString(){
      assert.equal(this.onRedirect({}),null);
      assert.equal(this.method,'POST');
      attempts++;
      output({wire:JSON.parse(this.body)});
      const result = await read();
      if (!result) throw Error('offline');
      this.response = {statusCode:result.code};
      return JSON.stringify(result.body);
    }
  }
};
(async()=>{
  const AsyncFunction = Object.getPrototypeOf(async()=>{}).constructor;
  const app = new AsyncFunction('args',...Object.keys(runtime),(await read()).source);
  for (;;) {
    const msg = await read();
    if (!msg) return;
    if (msg.reset) {files.clear();secrets.clear();}
    const result = await app({shortcutParameter:msg.input},...Object.values(runtime));
    output({result,attempts,files:[...files.values()]});
  }
})().catch(()=>{process.exitCode=1;});
