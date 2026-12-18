
// Shared context/memory drawers read the same active conversation as every workspace mode.
window.getAiContextLocation = () => {
  const key = getAskHistoryKey(askContext);
  const records = askHistoryCache.get(key) || [];
  const cases = new Set(records.map(r => Number(r.caseLink?.caseId || 0)).filter(Boolean));
  const focusedCase = Number(askContext?.caseId || 0);
  if (focusedCase > 0) cases.add(focusedCase);
  if (askContext?.type === 'combined' && askContext.kinds?.includes('files')
      && askContext.files?.type === 'case_files' && Number(askContext.files.caseId) > 0) {
    cases.add(Number(askContext.files.caseId));
  }
  const caseId = cases.size === 1 ? [...cases][0] : 0;
  return {historyKey:key, caseId, usage:[...records].reverse().find(r => r.contextUsage)?.contextUsage || null};
};
window.openAiContextSource = async (key,mid) => {
  await ensureAskHistoryLoaded();
  if (!askHistoryCache.has(key)) return showToast('原对话已删除','warning');
  openAskHistoryEntry(encodeURIComponent(key));
  const element = [...document.querySelectorAll('[data-msg-id]')].find(node => node.dataset.msgId === mid);
  if (element) { element.scrollIntoView({block:'center',behavior:'smooth'}); element.tabIndex=-1; element.focus(); }
  else showToast('原始消息已删除','warning');
};

async function readAskStream(response, task) {
  const reader = response.body.getReader(), decoder = new TextDecoder();
  let buffer = '', preview = null, text = '', result = null;
  let frame = null, rendered = 0;
  function show() {
    if (!text || frame !== null || task.cancelled || getAskHistoryKey(askContext) !== task.historyKey) return;
    frame = requestAnimationFrame(() => {
      frame = null;
      if (!text || task.cancelled || getAskHistoryKey(askContext) !== task.historyKey) return;
      const area = document.getElementById('ask-chat-area');
      if (!area) return;
      followAskLiveOutput(area, () => {
        if (!preview?.isConnected) {
          preview = document.createElement('div');
          preview.className = 'ask-stream-preview';
          preview.setAttribute('role', 'status');
          preview.textContent = '正在生成 · 完成后保存\n';
          rendered = 0;
          area.appendChild(preview);
        }
        followAskLiveOutput(preview, () => preview.firstChild.appendData(text.slice(rendered)));
        rendered = text.length;
      });
    });
  }
  task.showStreamPreview = show;
  try {
    while(true) {
      const {done,value}=await reader.read();
      buffer += decoder.decode(value||new Uint8Array(), {stream:!done});
      // A CRLF delimiter can be split across network chunks.
      buffer = buffer.replace(/\r\n/g, '\n');
      if (buffer.length>2000000) throw Error('回答数据超过显示上限');
      if(done && buffer.trim()) buffer+='\n\n';
      let at;
      while((at=buffer.indexOf('\n\n'))>=0) {
        const entry=buffer.slice(0,at);buffer=buffer.slice(at+2);
        const event=entry.split('\n').find(x=>x.startsWith('event:'))?.slice(6).trim();
        const raw=entry.split('\n').filter(x=>x.startsWith('data:')).map(x=>x.slice(5).trim()).join('\n');
        if(!event||!raw)continue;
        const data=JSON.parse(raw);
        if(event==='reset'){text='';preview?.remove();preview=null;}
        if(event==='delta'){text+=data.text||'';if(text.length>1000000)throw Error('回答超过显示上限');show();}
        if(event==='error') {
          const error=Error(data.message||'生成中断');error.askTerminal=true;error.status=data.status;
          throw error;
        }
        if(event==='result'){
          if(typeof data?.answer!=='string' || !data.answer.trim()) throw Error('未收到完整回答，正在恢复任务状态');
          result=data;
          return result;
        }
      }
      if(done)break;
    }
    if(!result)throw Error('生成连接已中断，正在恢复任务状态');
    return result;
  } finally {
    if (frame !== null) cancelAnimationFrame(frame);
    delete task.showStreamPreview;
    if (preview?.isConnected && getAskHistoryKey(askContext) === task.historyKey) {
      const area = preview.parentElement;
      task.readingTop = askReadingOffset(area);
      const previewTop = askReadingOffset(preview);
      const loading = document.getElementById('ask-loading-msg');
      if (task.readingTop === null && previewTop !== null && loading) {
        // The saved reply replaces both progress and preview in a single scroller.
        task.readingTop = area.scrollTop + loading.getBoundingClientRect().top - area.getBoundingClientRect().top + previewTop;
      }
    }
    preview?.remove();
    try { await reader.cancel(); } catch (_) {}
    reader.releaseLock();
  }
}
