/* App notifications remain an enhancement; the app always retains an update indicator. */
(() => {
  'use strict';
  if(window.top!==window)return;
  const sourcePrompt='请按 本机 docs/WINDOWS_SOURCE_DEPLOYMENT.md（可从 https://gitee.com/liuzongjin/apex-legal-os/blob/stella-stable/docs/WINDOWS_SOURCE_DEPLOYMENT.md 查阅，须独立核验稳定版提交） 检查当前 Stella 源码版桌面快捷方式、实际服务目录和对应的 .git。保留旧源码，备份案件、附件、数据库和设置。无法核实时在新目录完整克隆 stella-stable，勿用 ZIP 或直接 git init。用原快捷方式重开，核对原资料并再次点击检查更新。失败时保留原安装并说明原因。';
  let initialized=false,busy=false,lastCheck=0,button,availableVersion='',availableRevision='',sourceUpdate=false;
  async function init(){
    const bridge=window.StellaWindows||window.StellaBrowserUpdates;
    if(initialized||!bridge)return;
    const capabilities=await window.StellaPlatformReady?.catch(()=>null);
    if(initialized)return;
    const host=document.querySelector('.tab-bar-actions');if(!host)return;
    initialized=true;
    button=document.createElement('button');button.type='button';button.className='tab-bar-action-btn';
    button.id='stella-windows-update-btn';
    button.innerHTML='<svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M13.5 6A5.8 5.8 0 1 0 14 10M13.5 2.5V6H10" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>';
    const setStatus=(label, title=label)=>{button.setAttribute('aria-label',label);button.title=title;};
    const revisionKey=capabilities?.source_revision;
    const cacheKey=revisionKey&&bridge.source?`stella.source.update-check.v1:${revisionKey}`:'';
    const saveCheck=()=>{if(cacheKey)try{localStorage.setItem(cacheKey,JSON.stringify({lastCheck,availableVersion,availableRevision,sourceUpdate}));}catch{}};
    if(cacheKey)try{
      const saved=JSON.parse(localStorage.getItem(cacheKey)||'null');
      if(saved&&Date.now()-saved.lastCheck<24*60*60*1000){
        lastCheck=Number(saved.lastCheck)||0;availableVersion=String(saved.availableVersion||'');
        availableRevision=String(saved.availableRevision||'');sourceUpdate=!!saved.sourceUpdate;
      }
    }catch{}
    if(!lastCheck && bridge.browser && Number.isSafeInteger(bridge.firstInstallCheckedAt) &&
        bridge.firstInstallCheckedAt>0 && bridge.firstInstallCheckedAt<=Date.now()){
      lastCheck=bridge.firstInstallCheckedAt;
      saveCheck();
    }
    setStatus(availableVersion?`更新至 ${availableVersion}`:'检查更新');
    button.classList.toggle('active',!!availableVersion);host.prepend(button);
    let reportComponents,quitButton;
    const actions=document.querySelector('#settings-modal-overlay .settings-quick-actions');
    if(bridge.browser&&bridge.canQuit&&actions){
      quitButton=document.createElement('button');
      quitButton.type='button';quitButton.id='stella-windows-quit';quitButton.className='settings-manual-shortcut';
      quitButton.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v9M6 6.5a9 9 0 1 0 12 0"/></svg>退出 Stella';
      quitButton.onclick=()=>showDialog('退出 Stella？',
        '请先保存所有窗口中的工作。退出后，手机同步也会暂停。下次双击桌面上的「Stella」就能重新打开。',
        false,()=>bridge.invoke('quit_workspace'),'quit');
      actions.append(quitButton);
    }
    if(bridge.browser){
      let timer,preparing=false,active=true,request=0,failures=0;
      const repair=document.createElement('button');
      repair.id='stella-court-components';repair.type='button';repair.className=button.className;
      repair.style.width='auto';repair.style.paddingInline='8px';
      const render=data=>{
        if(!data)return;
        clearTimeout(timer);
        preparing=!!data.preparing;
        const detail=preparing?`${data.message} 已用 ${Number(data.seconds)||0} 秒。可以关闭此提示，继续使用工作台。`
          :data.message||'检查法院服务和扫描件识别。';
        repair.textContent=preparing?'一张网准备中':data.ready?'一张网已就绪':'修复一张网';
        repair.title=detail;
        repair.classList.toggle('active',!data.ready);
        repair.onclick=()=>{
          const description=preparing?detail:detail+(data.ready?' 正常使用时不需要重复检查。':'')+
            ' 点击“检查并修复”会用临时浏览器测试表单和识别，自动下载缺少的文件。不会登录或提交案件。';
          showDialog('法院服务和扫描件识别',description,false,async()=>{
            ++request;
            const result=await bridge.invoke('repair_components');render(result);return result;
          },'components');
          if(preparing)reportComponents?.(data,detail);
        };
        reportComponents?.(data,detail);
        if(!repair.isConnected)host.insertBefore(repair,button);
        if(preparing&&active&&!document.hidden)timer=setTimeout(refresh,2500);
      };
      const refresh=async()=>{
        const id=++request;
        try{
          const data=await bridge.invoke('component_status');
          if(id===request){failures=0;render(data);}
        }catch{
          if(id!==request||!active||document.hidden)return;
          if(++failures<3)timer=setTimeout(refresh,5000);
          else render({ready:false,message:'暂时无法读取进度。请重新打开 Stella 查看。'});
        }
      };
      const resume=()=>{clearTimeout(timer);if((preparing||!repair.isConnected)&&active&&!document.hidden)refresh();};
      document.addEventListener('visibilitychange',resume);
      window.addEventListener('pagehide',()=>{active=false;clearTimeout(timer);});
      window.addEventListener('pageshow',event=>{if(event.persisted){active=true;resume();}});
      refresh();
    }
    async function check(manual=false,restored=false){
      if(busy||document.hidden||(!manual&&Date.now()-lastCheck<24*60*60*1000))return;
      busy=true;lastCheck=Date.now();button.disabled=true;
      saveCheck();
      setStatus('正在检查更新');
      try{
        const result=await bridge.invoke('check_stella_update');
        availableVersion=result.available?result.version:'';availableRevision=result.available?String(result.build||''):'';sourceUpdate=!!result.source;
        saveCheck();
        button.classList.toggle('active',!!result.available);
        if(bridge.browser&&result.event==='repair'){
          setStatus('核对并修复版本记录','本地版本记录缺失，点击查看修复选项');
          if(manual)showDialog('源码目录缺少 Git 仓库信息',
            '可离线核对本机源码和桌面快捷方式。只有与安装版本完全一致时才补回 .git。修复后将联网检查更新，安装新版仍需另行确认。',
            true,async()=>{await bridge.invoke('repair_source',{expectedRevision:result.repairRevision});},true);
          return;
        }
        setStatus(result.available?`更新至 ${result.version}`:'检查更新',
          result.available?`Stella ${result.version} 已可用，点击查看`:'已是最新版本，点击重新检查');
        if(result.available){
          const noticeKey='stella.windows.update-notified.v1';let notified='';
          try{notified=localStorage.getItem(noticeKey)||'';}catch{}
          const revision=String(result.build);
          if(!bridge.browser&&notified!==revision)try{
            await bridge.invoke('notify_stella',{title:'Stella 有新版本',body:sourceUpdate?`${result.version} 已可用。保存工作后可从检查更新入口进行更新。`:`${result.version} 已可用。保存工作后可从更新入口进入维护界面。`});
            try{localStorage.setItem(noticeKey,revision);}catch{}
          }catch{}
        }
        if(manual&&result.available&&sourceUpdate)showAvailable();
        if(manual&&bridge.browser&&!result.available)showDialog('Stella 已是最新稳定版本',
          (restored?'已恢复本地版本记录。':'')+'已核对当前源码和稳定版本。',false);
      }catch(error){
        availableVersion='';availableRevision='';
        saveCheck();
        button.classList.remove('active');
        setStatus('重试检查更新','暂时无法检查更新，点击重试');
        button.disabled=false;
        if(manual&&(bridge.source||sourceUpdate)){
          const detail=typeof error==='string'?error:error?.message;
          showDialog('暂时无法检查源码更新',(restored?'已恢复本地版本记录。':'')+(detail||'更新检查未完成，请让 AI 检查本机源码安装。'),true);
        }
      }
      finally{busy=false;button.disabled=false;}
    }
    function showAvailable(){
      const description=sourceUpdate?'请先保存正在编辑的内容。继续后将关闭 Stella，在独立目录验证新版本并备份资料；'+(bridge.browser?'完成后将重新打开。真实资料和退出重启验收通过后，将清理可确认归属的旧源码及本次备份；这些副本删除后不能再用于回退。':'完成后请从桌面快捷方式重新打开。'):'请先保存正在编辑的内容。继续后将安全关闭本地服务并进入组件更新界面。';
      const isSource=sourceUpdate,revision=availableRevision;
      showDialog(`Stella ${availableVersion} 已可用`,description,isSource,async()=>{
        await bridge.invoke(isSource?'update_source':'return_to_installer',isSource?{expectedRevision:revision}:{});
      });
    }
    function showDialog(heading,description,offerCopy,update,repairing=false){
      if(document.getElementById('stella-windows-update-dialog'))return;
      const quitting=repairing==='quit';
      const mask=document.createElement('div');mask.className='stella-messages-mask';
      if(quitting)mask.classList.add('stella-quit-mask');
      const panel=document.createElement('section');panel.id='stella-windows-update-dialog';panel.className='stella-messages';panel.setAttribute('role','dialog');panel.setAttribute('aria-modal','true');panel.setAttribute('aria-label',heading);
      const head=document.createElement('header');head.className='stella-messages-head';
      const title=document.createElement('h2');title.textContent=heading;head.append(title);
      const content=document.createElement('p');content.style.padding='20px';content.textContent=description;
      const actions=document.createElement('div');actions.className='stella-messages-tools';actions.style.flexWrap='wrap';
      const cancel=document.createElement('button');cancel.textContent=quitting?'取消':update?'稍后':'关闭';
      const close=()=>{if(!cancel.disabled){reportComponents=null;mask.remove();
        (quitting?quitButton:repairing==='components'?document.getElementById('stella-court-components'):button)?.focus();
      }};cancel.onclick=close;
      actions.append(cancel);
      let manualCopy;
      if(offerCopy){
        const copy=document.createElement('button');copy.textContent='复制更新指令';
        copy.onclick=async()=>{
          try{
            await navigator.clipboard.writeText(sourcePrompt);
            copy.textContent='已复制更新指令';
          }catch{
            if(!manualCopy){
              manualCopy=document.createElement('textarea');manualCopy.readOnly=true;manualCopy.rows=5;
              manualCopy.setAttribute('aria-label','AI 更新指令');manualCopy.value=sourcePrompt;
              panel.insertBefore(manualCopy,actions);
            }
            copy.textContent='请手动复制已选指令';
            manualCopy.focus();manualCopy.select();
          }
        };
        actions.append(copy);
      }
      if(update&&sourceUpdate&&!repairing){
        const notes=document.createElement('button');notes.textContent='查看更新记录';
        notes.onclick=()=>window.open('https://github.com/liu-zongjin/apex-legal-os/blob/stella-stable/CHANGELOG.md','_blank','noopener,noreferrer');
        actions.append(notes);
      }
      if(update){
        const components=repairing==='components';
        const proceed=document.createElement('button');proceed.textContent=quitting?'已保存，退出':components?'检查并修复':repairing?'核对并修复':'已保存，前往更新';
        if(components)reportComponents=(data,detail)=>{
          cancel.textContent='关闭';content.textContent=detail;
          proceed.hidden=!!(data.preparing||data.ready);
          if(proceed.hidden&&document.activeElement===proceed)cancel.focus();
        };
        proceed.onclick=async()=>{
          proceed.disabled=true;
          if(repairing){cancel.disabled=true;busy=true;content.textContent=quitting?'正在退出 Stella…':components?'正在检查浏览器和中文识别，请稍候…':'正在核对安装版本和源码文件…';}
          try{
            const result=await update();
            if(quitting){
              if(!result?.quitting)throw Error('暂时无法退出，请稍后重试。');
              actions.remove();title.textContent='正在退出 Stella';
              content.textContent='可以关闭这个页面了。下次请双击桌面上的「Stella」。';
              content.tabIndex=-1;content.focus();
              for(let i=0;i<20;i++){
                await new Promise(resolve=>setTimeout(resolve,500));
                try{
                  const response=await fetch('/api/platform-capabilities',{cache:'no-store',signal:AbortSignal.timeout(2000)});
                  if(!response.ok)break;
                }catch(error){
                  if(error.name==='TypeError')title.textContent='Stella 已退出';
                  break;
                }
              }
              return;
            }
            if(components){
              busy=false;cancel.disabled=false;cancel.textContent='关闭';
              proceed.disabled=false;cancel.focus();
            }else if(repairing){
              cancel.disabled=false;busy=false;close();await check(true,true);
            }else content.textContent='更新已开始，请留意更新窗口。';
          }catch(error){
            content.textContent=(typeof error==='string'?error:error?.message)||'操作未完成，请重新检查。';
            if(repairing){busy=false;cancel.disabled=false;}
            proceed.disabled=false;
          }
        };
        actions.append(proceed);
      }
      panel.addEventListener('keydown',event=>{
        if(quitting)event.stopPropagation();
        if(event.key==='Escape')close();
        if(event.key==='Tab'){
          const controls=[...panel.querySelectorAll('button:not(:disabled):not([hidden]),textarea')];
          const index=controls.indexOf(document.activeElement);
          event.preventDefault();
          if(!controls.length)return;
          controls[(index+(event.shiftKey?-1:1)+controls.length)%controls.length].focus();
        }
      });
      panel.append(head,content,actions);mask.append(panel);document.body.append(mask);cancel.focus();
    }
    button.onclick=()=>availableVersion&&!bridge.browser?showAvailable():check(true);
    // Let the local workspace render first and count failed attempts for throttling.
    const startupCheck=setTimeout(()=>check(),3000);
    const scheduledCheck=()=>{if(!document.hidden && lastCheck)check();};
    document.addEventListener('visibilitychange',()=>{if(!document.hidden)check();});
    window.addEventListener('online',()=>check());
    window.addEventListener('focus',scheduledCheck);
    window.addEventListener('pagehide',event=>{
      if(!event.persisted)clearTimeout(startupCheck);
    });
    window.addEventListener('stella:system-messages',event=>{
      if(bridge.browser)return;
      const messages=event.detail?.messages||[];if(!messages.length)return;
      let seen=[];
      try{seen=JSON.parse(localStorage.getItem('stella.windows.notified.v1')||'[]');}catch{}
      const fresh=messages.filter(m=>!seen.includes(m.id));if(!fresh.length)return;
      const latest=fresh[0];
      bridge.invoke('notify_stella',{title:fresh.length>1?`Stella · ${fresh.length} 条系统消息`:latest.title,body:latest.body.slice(0,200)}).catch(()=>{});
      try{localStorage.setItem('stella.windows.notified.v1',JSON.stringify(messages.map(m=>m.id)));}catch{}
    });
  }
  async function attachBrowserBridge(){
    try{
      const capabilities=await window.StellaPlatformReady;
      if(capabilities?.platform!=='windows'||window.StellaWindows)return;
      const header={'X-Stella-Source-Update':'browser-v1'};
      const response=await fetch('/api/source-update/session',{headers:header,cache:'no-store',credentials:'same-origin'});
      if(!response.ok)return;
      const session=await response.json();
      if(!session.enabled||typeof session.token!=='string'||window.StellaWindows)return;
      const invoke=async(name,args={})=>{
        const components=name==='component_status'||name==='repair_components';
        const isQuit=name==='quit_workspace'&&session.canQuit===true;
        const isUpdate=isQuit||name==='repair_components'||name==='update_source'||name==='repair_source';
        if(!components&&!isUpdate&&name!=='check_stella_update')throw Error('不支持的操作');
        const url=isQuit?'/api/source-update/quit':components?'/api/source-update/components':name==='repair_source'?'/api/source-update/repair':isUpdate?'/api/source-update/install':'/api/source-update/status';
        const result=await fetch(url,{
          method:isUpdate?'POST':'GET',cache:'no-store',credentials:'same-origin',
          headers:{...header,'X-Stella-Source-Token':session.token,...(isUpdate?{'Content-Type':'application/json'}:{}),
                   ...(name==='repair_components'?{'Prefer':'respond-async'}:{})},
          ...(isUpdate?{body:JSON.stringify(args)}:{})
        });
        const data=await result.json().catch(()=>({}));
        if(!result.ok)throw Error(data.detail||'更新操作未完成');
        return data;
      };
      window.StellaBrowserUpdates={source:true,browser:true,invoke,canQuit:session.canQuit===true,firstInstallCheckedAt:session.firstInstallCheckedAt};
      window.dispatchEvent(new Event('stella:browser-updates-ready'));
    }catch{}
  }
  window.addEventListener('stella:windows-ready',init);
  window.addEventListener('stella:browser-updates-ready',init);
  init();attachBrowserBridge();
})();
