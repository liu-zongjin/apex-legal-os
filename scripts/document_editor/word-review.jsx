import React,{useEffect,useState} from 'react';
import {reviewData,revise,addComment,resolveChange} from './word-package.js';
export {wordList} from './word-package.js';

const normalize=value=>value.replace(/[\s\u200b\ufeff]/g,'');
function selected(ed){
  const range=ed.getSelectionRange();
  if(!range||range.head.blockId!==range.anchor.blockId)return null;
  const paras=ed.getParagraphs().filter(p=>p.blockId.includes('/word/document.xml'));
  const block=paras.findIndex(p=>p.blockId===range.anchor.blockId);
  const p=paras[block];
  if(!p||p.acceptedText!==p.text)return null;
  const start=Math.min(range.anchor.offset,range.head.offset),end=Math.max(range.anchor.offset,range.head.offset);
  const quote=p.text.slice(start,end);
  if(!quote.trim())return null;
  return {selected_text:quote,selection_anchor:{version:1,quote:normalize(quote),block_index:block,
    block_start:normalize(p.text.slice(0,start)).length,block_end:normalize(p.text.slice(0,end)).length,
    prefix:normalize(p.text.slice(0,start)).slice(-64),suffix:normalize(p.text.slice(end)).slice(0,64)}};
}
export function ReviewPane({ed,article,rail,inspect,tell,fail}){
  const [data,set]=useState(null),[busy,wait]=useState(false),[error,warn]=useState('');
  const [original]=useState(()=>selected(ed)),[expected]=useState(()=>ed.getDocumentHandle());
  const reviseMode=rail==='修订选段',creating=reviseMode||rail==='新建批注';
  const [draft,write]=useState(reviseMode?original?.selected_text||'':'');
  const [editing,edit]=useState(null);
  const load=async()=>{const [review,notes]=await Promise.all([reviewData(ed),article?.notes()||[]]);set({...review,notes})};
  const run=async fn=>{
    wait(true);warn('');
    try{await fn()}catch(e){warn(e.message)}finally{wait(false)}
  };
  useEffect(()=>{
    if(!creating)run(load);
    const pin=ed.retainSelection();
    return ()=>{if(pin!=null)ed.releaseSelection(pin)};
  },[]);
  function jump(note){
    const matches=ed.findMatches(note.selected_text);
    if(!matches.length)return warn('原文已变更，批注内容仍保留。');
    const index=note.selection_anchor?.block_index;
    const block=ed.getParagraphs().filter(p=>p.blockId.includes('/word/document.xml'))[index];
    const target=matches.length===1?matches[0]:matches.find(m=>m.blockId===block?.blockId);
    if(!target)return warn('有多处相同原文，请先用查找定位。');
    ed.selectMatch(target);warn('');
  }
  async function submit(){
    if(!original&&reviseMode)throw Error('请先选中一段正文。');
    if(original&&original.selected_text.length>2400)throw Error('选区过长，请缩小范围。');
    if(ed.getDocumentHandle().revision!==expected.revision)throw Error('文档已变化，请重新选择原文。');
    if(reviseMode)await revise(ed,original,draft,expected);
    else{
      const note={...original,content:draft.trim()};
      if(article)await article.createNote(note);
      else await addComment(ed,note,expected);
    }
    inspect(reviseMode?'修订':'批注');
    tell(reviseMode?'修订已加入正文，可撤销。':article?'已保存至阅读笔记。':'批注已添加，请保存文稿。');
  }
  const collected=new Set(data?.notes.map(n=>n.selection_anchor?.word_comment).filter(Boolean));
  async function collect(items){
    for(const item of items){
      if(collected.has(item.key)||!item.content.trim())continue;
      await article.createNote({...item,selection_anchor:{version:1,word_comment:item.key,word_author:item.author,
        word_created_at:item.created_at,quote:normalize(item.selected_text).slice(0,1000)}});
    }
    await load();tell('已收录到「我的笔记」。');
  }
  function resolve(key,accept){
    return ()=>run(async()=>{await resolveChange(ed,key,accept,data.expected);await load();tell('已处理文字修订，可撤销。')});
  }
  return <>
    {error&&<p role="alert">{error}</p>}
    {creating?<><p>{original?.selected_text||'未选中单段文字'}</p>
      <textarea aria-label={reviseMode?'修订内容':'批注内容'} value={draft} onChange={e=>write(e.target.value)} maxLength={6000}/>
      <button className="wr-primary" disabled={busy||(reviseMode?(!original||draft===original.selected_text||/[\r\n]/.test(draft)):!draft.trim()||!original)} onClick={()=>run(submit)}>{reviseMode?'应用文字修订':article?'保存批注并收录笔记':'添加批注'}</button>
      {!original&&<p>请在正文中选中一段文字，再点功能区的「{rail}」。</p>}
    </>:<>
      <button disabled={busy} onClick={()=>run(load)}>刷新列表</button>
      {data&&rail==='批注'&&<>
        <button className="wr-primary" onClick={()=>inspect('新建批注')}>新建批注</button>
        {article&&data.comments.length>0&&<button disabled={busy||data.comments.every(c=>collected.has(c.key))} onClick={()=>run(()=>collect(data.comments))}>全部收录到我的笔记</button>}
        {data.comments.map(c=><article key={c.key}>
          <strong>{c.author||'文档批注'}</strong><span>{c.content}</span>
          {c.selected_text&&<button onClick={()=>jump(c)}>{c.selected_text}</button>}
          {article&&<button disabled={busy||collected.has(c.key)} onClick={()=>run(()=>collect([c]))}>{collected.has(c.key)?'已收录':'收录到我的笔记'}</button>}
        </article>)}
        {data.notes.filter(n=>!data.comments.some(c=>c.key===n.selection_anchor?.word_comment&&c.content.trim()===n.content.trim())).map(n=><article key={'note'+n.id}>
          <strong>阅读笔记</strong>
          {editing===n.id?<><textarea value={draft} onChange={e=>write(e.target.value)}/>
            <div><button disabled={busy||!draft.trim()} onClick={()=>run(async()=>{await article.editNote(n.id,draft);edit(null);await load()})}>保存</button><button onClick={()=>edit(null)}>取消</button></div></>:<>
          <span>{n.content}</span>{n.selected_text&&<button onClick={()=>jump(n)}>{n.selected_text}</button>}<button onClick={()=>{write(n.content);edit(n.id)}}>编辑笔记</button></>}
        </article>)}
        {!data.notes.length&&!data.comments.length&&<p>暂无批注</p>}
      </>}
      {data&&rail!=='批注'&&<>
        <p>正文中的文字修订 · {data.changes.length} 处</p>
        {!!data.changes.length&&<div>{rail!=='拒绝'&&<button disabled={busy} onClick={resolve(null,true)}>全部接受</button>}{rail!=='接受'&&<button disabled={busy} onClick={resolve(null,false)}>全部拒绝</button>}</div>}
        {data.changes.map(c=><article key={c.key}><strong>{c.author} · {c.action}</strong><span>{c.content}</span>
          <div><button disabled={busy} onClick={resolve(c.key,true)}>接受</button><button disabled={busy} onClick={resolve(c.key,false)}>拒绝</button></div></article>)}
      </>}
    </>}
  </>;
}
