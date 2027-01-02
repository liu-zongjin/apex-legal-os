// The web client only sends material explicitly reviewed by the owner.
(() => {
  'use strict';
  const byId=id=>document.getElementById(id);
  const token=location.hash.slice(1);
  history.replaceState(null,'',location.pathname);
  byId('address').textContent='接收电脑 '+location.host;
  let device,db,key,sending=false;
  const status=text=>{byId('status').textContent=text;};
  const error=e=>{byId('error').textContent=e?.message||'';};

  async function post(action,data={}){
    const headers={'X-Stella-SMS':'send-v1'};
    if(device){
      headers['X-Stella-Device']=device.device;
      headers['X-Stella-Workspace']=device.workspace;
    }
    if(!(data instanceof Blob))headers['Content-Type']='application/json';
    const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),action==='preview'?60000:15000);
    try{
      const response=await fetch('/phone-sms/'+action,{method:'POST',headers,credentials:'same-origin',
        body:data instanceof Blob?data:JSON.stringify(data),cache:'no-store',redirect:'error',signal:controller.signal});
      const result=await response.json();
      if(!response.ok)throw new Error(result.detail||'投递未完成。');
      return result;
    }catch(e){
      if(e instanceof TypeError||e.name==='AbortError')throw new Error('暂未连上电脑。请检查本地网络和电脑是否已打开。');
      throw e;
    }finally{clearTimeout(timer);}
  }
  function request(store,mode,work){
    return new Promise((resolve,reject)=>{
      const tx=db.transaction(store,mode);
      const result=work(tx.objectStore(store));
      tx.oncomplete=()=>resolve(result.result);
      tx.onabort=()=>reject(new Error('本机存储失败，请保留原短信。'));
    });
  }
  async function open(){
    if(!window.isSecureContext||!crypto.subtle)throw new Error('请核对并信任电脑的本地证书，再连接。');
    db=await new Promise((resolve,reject)=>{
      const r=indexedDB.open('stella-sms-outbox',1);
      r.onupgradeneeded=()=>{r.result.createObjectStore('keys');r.result.createObjectStore('pending',{keyPath:'id'});};
      r.onerror=()=>reject(new Error('无法使用本地存储。'));
      r.onsuccess=()=>resolve(r.result);
    });
    key=await request('keys','readonly',s=>s.get('v1'));
    if(!key){
      const generated=await crypto.subtle.generateKey({name:'AES-GCM',length:256},false,['encrypt','decrypt']);
      try{await request('keys','readwrite',s=>s.add(generated,'v1'));}catch{}
      key=await request('keys','readonly',s=>s.get('v1'));
      if(!key)throw new Error('无法在本机保存密钥，请保留原短信。');
    }
  }
  const binding=()=>device.workspace+'/'+device.device;
  const encoder=new TextEncoder();
  async function counts(){
    const all=await request('pending','readonly',s=>s.getAll());
    const mine=all.filter(item=>item.owner===binding());
    byId('pending').textContent='待发 '+mine.length+' 条'+(mine.length===all.length?'':' · 另有 '+(all.length-mine.length)+' 条属于旧授权，不会转发');
    return mine;
  }
  const containsSecret=text=>/验证码|校验码|动态码|登录码|短信密码|一次性密码|口令|授权码|verificationcode|otp|切勿泄露|请勿转发/i
    .test(text.normalize('NFKC').replace(/[\s\p{Cf}]/gu,''));
  async function enqueue(item){
    const owner=binding(),iv=crypto.getRandomValues(new Uint8Array(12));
    const cipher=await crypto.subtle.encrypt({name:'AES-GCM',iv,additionalData:encoder.encode(owner+item.id)},
      key,encoder.encode(JSON.stringify(item)));
    await request('pending','readwrite',s=>s.add({id:item.id,owner,iv,cipher}));
  }
  async function flush(){
    if(sending||!device)return;
    sending=true;
    try{
      const pending=await counts();
      let held=false;
      for(const item of pending){
        const raw=await crypto.subtle.decrypt({name:'AES-GCM',iv:item.iv,
          additionalData:encoder.encode(item.owner+item.id)},key,item.cipher);
        const notice=JSON.parse(new TextDecoder().decode(raw));
        if(containsSecret(notice.body+notice.sender)){held=true;continue;}
        const ack=await post('send',notice);
        if(ack.workspace!==device.workspace||ack.device!==device.device||ack.id!==item.id||
          !/^[0-9a-f]{32}$/.test(ack.receipt))throw new Error('未收到匹配回执，将保留待发副本。');
        await request('pending','readwrite',s=>s.delete(item.id));
        await counts();
        error();status('已送达电脑 · '+new Date().toLocaleTimeString()+'，请在司法短信中核对。');
      }
      if(held)error(new Error('旧待发通知可能含验证码，已留在本机，请核对原短信。'));
    }catch(e){error(e);}
    finally{sending=false;}
  }
  function review(value){
    if(byId('review').children.length>=12)throw new Error('请先核对已有通知。');
    const card=document.createElement('article');
    function input(title,tag,type,text){
      const label=document.createElement('label'),node=document.createElement(tag);
      label.textContent=title;
      if(type)node.type=type;
      node.value=text;label.append(node);card.append(label);return node;
    }
    const body=input('核对完整通知','textarea','',value);
    const sender=input('发送方','input','text','截图转录');
    const when=input('原收件时间（不清楚可留空）','input','datetime-local','');
    const submit=document.createElement('button'),cancel=document.createElement('button');
    submit.textContent='确认并发送';cancel.textContent='移除';cancel.className='secondary';
    cancel.onclick=()=>card.remove();
    submit.onclick=async()=>{
      const text=body.value.trim(),from=sender.value.trim();
      if(!from||from.length>64||text.length<5||text.length>8192||
        containsSecret(text+from)||
        !/法院|法庭|仲裁委|12368|检察院|人民调解/.test(text)||
        !/开庭|送达|案件|立案|缴费|执行|调解|传票|举证|审理|裁决|应诉|庭审|诉讼|保全|受理|排期|退费|文书|阅卷|补正|裁判/.test(text)){
        error(new Error('请核对发送方和司法通知原文，不可包含验证码或无关信息。'));return;
      }
      submit.disabled=true;
      try{
        await enqueue({id:crypto.randomUUID(),sender:from,body:text,mode:'reviewed',
          received_at:when.value?new Date(when.value).toISOString():''});
        card.remove();error();status('已加密暂存，等待电脑收妥。');await flush();
      }catch(e){submit.disabled=false;error(e);}
    };
    card.append(submit,cancel);byId('review').append(card);
  }
  async function action(button,fn){
    button.disabled=true;error();
    try{await fn();}catch(e){error(e);}finally{button.disabled=false;}
  }
  byId('preview').onclick=e=>action(e.target,async()=>{
    const files=Array.from(byId('pictures').files);
    if(!files.length||files.length>6||files.some(f=>f.size>6*1024*1024))throw new Error('请选择 1 至 6 张截图，每张不超过 6 MB。');
    const failed=[];
    for(const [i,file] of files.entries()){
      status('本机识别中 '+(i+1)+' / '+files.length);
      try{review((await post('preview',file)).text);}catch{failed.push(i+1);}
    }
    byId('pictures').value='';status('请逐条核对，再确认发送。');
    if(failed.length)throw new Error('第 '+failed.join('、')+' 张未能识别，请裁剪后重试或录入文字。');
  });
  byId('add').onclick=e=>action(e.target,()=>review(''));
  byId('retry').onclick=()=>flush();
  async function test(){
    const ack=await post('test');
    if(ack.test&&ack.device===device.device&&ack.workspace===device.workspace)status('这台电脑已收到测试通知。');
  }
  byId('test').onclick=e=>action(e.target,test);
  async function ready(info){
    device=info;
    byId('device').textContent='手机 '+device.device.slice(-5)+' · 仅可发送';
    byId('pair').hidden=true;byId('send').hidden=false;byId('queue').hidden=false;
    status('已连接电脑。');
    window.addEventListener('online',flush);
    document.addEventListener('visibilitychange',()=>{if(!document.hidden)flush();});
    setInterval(()=>{if(!document.hidden)flush();},30000);
    await flush();
  }
  async function start(){
    await open();
    if(!token)return ready(await post('status'));
    status('请确认接收电脑。');byId('pair').hidden=false;
    byId('confirm').onclick=e=>action(e.target,async()=>{
      if(await request('pending','readonly',s=>s.count()) && !e.target.dataset.confirm){
        e.target.dataset.confirm='keep';
        status('旧授权尚有待发内容。新授权不能代发，请先保留原短信。');
        e.target.textContent='保留旧副本并连接新设备';
        return;
      }
      await ready(await post('pair',{token}));
      await test();
    });
  }
  start().catch(e=>{status('尚未连接');error(e);});
})();
