import React,{useEffect,useState} from 'react';
import {reviewData,revise,addComment,resolveChange} from './word-package.js';
export {wordList} from './word-package.js';

import {bodyParagraphs,compact,selectedQuote} from './note-ranges.js';
import {editTrackedRange,sameRevision} from './tracked-edits.js';
import {Menu} from './word-home.jsx';
import './revision-pane.css';

// Work with document offsets. The same fragment may occur many times, and
// the deleted side of a replacement precedes its insertion in the model.
function fromCaret(ed,changes,direction){
  const range=ed.getSelectionRange();
  const rows=bodyParagraphs(ed);
  const order=new Map(rows.map((row,i)=>[row.blockId,i]));
  const cursor=range?.scope.kind==='body'&&range.head;
  const row=order.get(cursor?.blockId);
  const reverse=direction<0;
  const match=c=>{
    const start=c.originalPosition||c.position;
    if(!start||row==null)return false;
    const line=order.get(start.blockId);
    if(line!==row)return reverse?line<row:line>row;
    return reverse?start.start<cursor.offset:c.position.start+c.position.length>cursor.offset;
  };
  const index=reverse?changes.findLastIndex(match):changes.findIndex(match);
  return index>=0?index:reverse?changes.length-1:0;
}

function deletionIndex(changes,address){
  const matches=changes.filter(c=>c.action!=='插入'&&sameRevision(c.addresses[0],address));
  return matches.length===1?matches[0].key:null;
}

export function ReviewPane({ed,article,rail,inspect,switchPane,tell,links,review,display,target,decisions,selectChange}){
  const [data,set]=useState(null),[pending,wait]=useState(false),[error,warn]=useState('');
  const reviseMode=rail==='修订选段',creating=reviseMode||rail==='新建批注',comments=rail==='批注';
  const [original]=useState(()=>creating?selectedQuote(ed,article&&!reviseMode):null);
  const [expected]=useState(()=>ed.getDocumentHandle());
  const [draft,write]=useState(reviseMode?original?.selected_text||'':'');
  const busy=pending||comments&&links.busy;
  const [editing,edit]=useState(null);
  const previous=React.useRef('');
  const dirty=creating?draft!==(reviseMode?original?.selected_text||'':''):editing!=null&&draft!==previous.current;
  React.useImperativeHandle(review,()=>({dirty,pending}));
  useEffect(()=>{
    if(original||editing!=null)document.querySelector('.wr-rail textarea')?.focus();
  },[original,editing]);
  const load=async(index=0,reveal=false,initial=null)=>{
    if(comments)return links.reload();
    const {changes,expected,complex}=await reviewData(ed,{positions:true});
    if(initial?.address){
      index=deletionIndex(changes,initial.address);
      if(index==null)throw Error('无法单独定位这处删除，请刷新列表或切换为嵌入方式核对。');
    }else if(initial?.previous){
      const prev=initial.previous;
      const matches=changes.filter(c=>c.action===prev.action&&c.content===prev.content&&c.before===prev.before&&
        c.addresses.length===prev.addresses.length&&c.addresses.every((a,i)=>sameRevision(a,prev.addresses[i])));
      index=matches.length===1?matches[0].key:-1;
    }else if(initial?.created){
      const {index:paragraph,offset}=initial.created;
      const blockId=bodyParagraphs(ed)[paragraph]?.blockId;
      index=changes.findIndex(c=>{
        const position=c.originalPosition||c.position;
        return position?.blockId===blockId&&position?.start===offset&&position?.expectedText===initial.quote;
      });
    }else if(initial?.direction){
      index=fromCaret(ed,changes,initial.direction);
      if(changes.length&&initial.preview)tell('请核对当前修订，再选择接受或拒绝。',false,true);
    }
    set({changes,expected,complex,index:Math.min(index,changes.length-1),reveal});
  };
  const run=async fn=>{
    wait(true);warn('');
    try{await fn()}catch(e){warn(e.message)}finally{wait(false)}
  };
  useEffect(()=>{
    if(!creating&&!comments)run(()=>load(0,!!target,target));
    const pin=ed.retainSelection();
    return ()=>{if(pin!=null)ed.releaseSelection(pin)};
  },[]);
  const linked=comments?links.items.filter(i=>i.ranges.length):[];
  const current=linked.findIndex(i=>i.key===links.active);
  function step(delta){
    const index=current<0?(delta>0?0:linked.length-1):(current+delta+linked.length)%linked.length;
    links.jump(linked[index]);
  }
  async function submit(){
    if(!original&&reviseMode)throw Error('请先选中一段正文。');
    if(original&&original.selected_text.length>2400)throw Error('选区过长，请缩小范围。');
    if(ed.getDocumentHandle().revision!==expected.revision)throw Error('文档已变化，请重新选择原文。');
    if(ed.snapshot().editingMode==='suggesting'&&(reviseMode||!article)){
      editTrackedRange(ed,original,reviseMode?{type:'replaceText',text:draft}:
        {type:'addComment',text:draft.trim(),author:ed.getConfiguredAuthor()||'Stella'});
    }else if(reviseMode)await revise(ed,original,draft,expected);
    else{
      const note={...original,content:draft.trim()};
      if(article)await article.createNote(note);
      else await addComment(ed,{...note,author:ed.getConfiguredAuthor()||'Stella'},expected);
    }
    if(reviseMode&&ed.snapshot().reviewDisplayMode==='proposed')
      ed.exec({type:'setReviewDisplayMode',mode:'all-markup'});
    if(reviseMode)switchPane('修订',{created:original.target,quote:original.selected_text});
    else switchPane('批注');
    tell(reviseMode?'修订已加入正文，可撤销。':article?'已保存至阅读笔记。':'批注已添加，请保存文稿。',false,reviseMode||!!article);
  }
  const collected=comments?new Set(links.notes.map(n=>n.selection_anchor?.word_comment).filter(Boolean)):null;
  async function collect(items){
    for(const item of items){
      if(collected.has(item.key)||!item.content.trim())continue;
      await article.createNote({...item,selection_anchor:{...item.selection_anchor,version:1,word_comment:item.key,
        word_author:item.author,word_created_at:item.created_at,quote:compact(item.selected_text).slice(0,2400)}});
    }
    await load();tell('已收录到「我的笔记」。');
  }
  function resolve(key,accept){
    return ()=>run(async()=>{
      await resolveChange(ed,key,accept,data.expected,data.changes);
      // The next change now occupies this index. If the last one was
      // resolved, keep the preceding item visible instead.
      await load(typeof key==='number'?key:0,typeof key==='number');
      tell('已处理文字修订，可撤销。',false,true);
    });
  }
  // These callbacks depend on the immutable review snapshot. Changes of
  // unrelated ribbon state or selection cannot invalidate the snapshot.
  const revisions=React.useMemo(()=>data&&<RevisionPane {...{ed,data,busy,resolve,display,decisions,selectChange}} refresh={previous=>run(()=>load(0,data.reveal,{previous}))}
    move={index=>set({...data,index,reveal:true})}/>,[ed,rail,data,busy,display,tell]);
  return <>
    {(error||comments&&links.error)&&<p role="alert">{error||links.error}</p>}
    {creating?<><p>{original?.selected_text||'未选中文字'}</p>
      <textarea disabled={!original} readOnly={pending} aria-label={reviseMode?'修订内容':'批注内容'} value={draft} onChange={e=>write(e.target.value)} maxLength={6000}/>
      <button className="wr-primary" disabled={busy||display==='original'||(reviseMode?(!original||draft===original.selected_text||/[\r\n]/.test(draft)):!draft.trim()||!original)} onClick={()=>run(submit)}>{reviseMode?'应用文字修订':article?'保存批注并收录笔记':'添加批注'}</button>
      {!original&&<p>请在正文中选中一段文字，再点功能区的「{rail}」。</p>}
    </>:<>
      {comments?<><div className="wr-note-tools">
        <div>
          <button className="wr-primary" onClick={()=>inspect('新建批注')}>新建批注</button>
          <button disabled={busy||editing!=null} onClick={()=>run(load)}>刷新列表</button>
        </div>
        {article&&links.comments.length>0&&<button disabled={busy||links.comments.every(c=>collected.has(c.key))} onClick={()=>run(()=>collect(links.comments))}>全部收录到我的笔记</button>}
        {!!links.items.length&&<div>
          <span role="status">{links.items.length} 条批注{linked.length!==links.items.length?' · '+linked.length+' 条已定位':''}</span>
          <button aria-label="上一条批注" title="上一条批注" disabled={!linked.length} onClick={()=>step(-1)}>↑</button>
          <button aria-label="下一条批注" title="下一条批注" disabled={!linked.length} onClick={()=>step(1)}>↓</button>
        </div>}
      </div>
        {links.items.map(item=>{
          const {source:n,word,key,number}=item,located=item.ranges.length>0;
          const changing=!word&&editing===n.id;
          const jump=()=>links.jump(item);
          return <article key={key} className="wr-note-card" data-note-key={key}
            data-active={links.active===key||undefined} data-linked={located&&!changing||undefined}
            onClick={e=>{
              if(!located||changing||e.target.closest('button,textarea'))return;
              const selection=document.getSelection();
              if(selection?.isCollapsed||!e.currentTarget.contains(selection?.anchorNode))jump();
            }}>
            <header><b>{number}</b><strong>{word?n.author||'文档批注':'阅读笔记'}</strong>
              {!located&&<small>{n.selected_text?'原文未定位':'全文笔记'}</small>}</header>
            {changing?<><textarea readOnly={pending} aria-label="编辑笔记内容" value={draft} onChange={e=>write(e.target.value)}/>
              <div><button disabled={busy||!draft.trim()} onClick={()=>run(async()=>{await article.editNote(n.id,draft);edit(null);await load()})}>保存</button>
                <button disabled={busy} onClick={()=>edit(null)}>取消</button></div></>:<>
              <span>{n.content}</span>
              {n.selected_text&&<button className="wr-note-quote" title={n.selected_text}
                aria-label={'定位批注 '+number+' 的原文'} disabled={!located} onClick={jump}>{n.selected_text}</button>}
              {article&&(word?<button disabled={busy||collected.has(n.key)} onClick={()=>run(()=>collect([n]))}>{collected.has(n.key)?'已收录':'收录到我的笔记'}</button>:
                <button disabled={busy||editing!=null} onClick={()=>{previous.current=n.content;write(n.content);edit(n.id)}}>编辑笔记</button>)}
            </>}
          </article>;
        })}
        {!links.items.length&&!busy&&!links.error&&<p>暂无批注</p>}
      </>:revisions||
        <button disabled={busy} onClick={()=>run(load)}>{busy?'正在读取修订…':'刷新列表'}</button>}
    </>}
  </>;
}

// Deletions are hidden on the page. Mark their location at the edge of the
// next (or preceding) visible character, without colouring adjacent text.
function changeMark(row,position,removed){
  if(!removed)return {range:position};
  const {start,length,blockId}=position;
  const next=row.acceptedSpans.find(span=>span.start>=start+length);
  const prev=row.acceptedSpans.findLast(span=>span.start+span.length<=start);
  if(!next&&!prev)return {};
  const edge=next?'before':'after';
  const offset=next?next.start:prev.start+prev.length-1;
  const code=row.text.charCodeAt(offset);
  const from=!next&&code>=0xdc00&&code<=0xdfff?offset-1:offset;
  const char=String.fromCodePoint(row.text.codePointAt(from));
  return {edge,range:{blockId,start:from,length:char.length,expectedText:char}};
}

const pageSize=60;
function RevisionPane({ed,data,busy,resolve,refresh,move,display,decisions,selectChange}){
  const {changes:all,expected,reveal}=data;
  const [action,kind]=useState(''),[author,by]=useState(''),[query,search]=useState('');
  const needle=query.trim().toLowerCase();
  const authors=React.useMemo(()=>[...new Set(all.map(c=>c.author).filter(Boolean))], [all]);
  const filtered=!!action||!!author||!!needle;
  const changes=React.useMemo(()=>!filtered?all:all.filter(c=>
    (!action||action===c.action)&&(!author||author===c.author)&&
    (!needle||c.content.toLowerCase().includes(needle)||c.before?.toLowerCase().includes(needle))),
    [all,action,author,needle,filtered]);
  const total=changes.length;
  const match=changes===all?data.index:changes.findIndex(c=>c.key>=data.index);
  const index=data.index<0?-1:match<0?total-1:match,active=changes[index];
  const selected=React.useMemo(()=>filtered?new Set(changes.map(c=>c.key)):null,[filtered,changes]);
  const original=display==='original';
  const first=Math.floor(Math.max(0,index)/pageSize)*pageSize;
  const list=React.useRef();
  const [stale,markStale]=useState(false);
  const [notice,notify]=useState('');
  // A click outside the filter must not leave the previous card actionable.
  // Keep only its index; never retain a stale, potentially large review list.
  const [outside,setOutside]=useState(undefined);
  const missed=outside!==undefined;
  React.useLayoutEffect(()=>setOutside(undefined),[data,changes]);
  React.useLayoutEffect(()=>{
    const container=list.current;
    const resize=new ResizeObserver(()=>{
      container.querySelector('[aria-current]')?.scrollIntoView({block:'nearest'});
    });
    resize.observe(container);
    return ()=>resize.disconnect();
  },[]);
  React.useLayoutEffect(()=>{
    const check=()=>{
      const handle=ed.getDocumentHandle();
      markStale(handle.revision!==expected.revision||handle.loadId!==expected.loadId);
    };
    check();
    return ed.on('change',check);
  },[ed,expected]);
  React.useLayoutEffect(()=>{
    notify('');
    if(stale||missed||!active)return;
    const position=original&&active.originalPosition||active.position;
    list.current.querySelector('[aria-current]')?.scrollIntoView({block:'nearest'});
    if(!position)return;
    const row=ed.getParagraphText(position.blockId);
    if(row?.text.slice(position.start,position.start+position.length)!==position.expectedText){
      markStale(true);return;
    }
    const invisible=original&&(active.action==='插入'||active.action==='替换'&&!active.originalPosition);
    const {edge,range}=invisible?{}:changeMark(row,position,active.action==='删除'&&!original&&display!=='all-markup');
    const name='stellaChange';
    if(range)ed.setHighlights(name,[range],{
      className:'wr-change-mark'+(edge?' wr-change-'+edge:''),
      color:edge?'transparent':'var(--wr-change-fill)',priority:5
    });
    // Preserve the edit caret, including when a virtual page needs mounting.
    const frame=(reveal||filtered)&&requestAnimationFrame(()=>{
      const mark=()=>document.querySelector('#mount .wr-change-mark');
      const scroll=()=>mark()?.scrollIntoView({block:'center',inline:'nearest'});
      if(mark())scroll();
      else if(ed.scrollToBlock(row.blockId,{block:'center'})){
        if(!range)notify('已定位到此修订所在段落。');
        else after=requestAnimationFrame(scroll);
      }else notify('暂时无法显示该段。');
    });
    let after;
    return ()=>{
      if(frame)cancelAnimationFrame(frame);
      cancelAnimationFrame(after);
      if(range)ed.clearHighlights(name);
    };
  },[ed,data,stale,missed,active,display,filtered]);
  const disabled=busy||stale;
  const step=by=>{
    if(!disabled&&total)move(changes[index<0?(by<0?total-1:0):(index+by+total)%total].key);
  };
  function clear(index=active?.key){
    kind('');by('');search('');
    if(index!=null)move(index);
  }
  const navigable=!disabled&&total>0;
  React.useLayoutEffect(()=>{
    selectChange({navigable,active:navigable&&!missed?active:null});
    return ()=>selectChange(null);
  },[active,navigable,missed,selectChange]);
  React.useImperativeHandle(decisions,()=>({
    step,
    locate(address){
      if(disabled)return;
      const key=address&&deletionIndex(all,address);
      if(key==null||!changes.some(c=>c.key===key))return setOutside(key);
      move(key);
    },
    decide(accept){
      if(!disabled&&!original&&!missed&&active)resolve(active.key,accept)();
    }
  }));
  const blocked=disabled||original;
  return <section className="wr-changes" aria-label="文字修订">
    <div className="wr-changes-meta">
      <span>正文中的文字修订 · {all.length} 处</span>
      <button disabled={busy} onClick={()=>refresh(active)}>刷新列表</button>
    </div>
    {(filtered||all.length>1)&&<div className="wr-rev-filters">
      <Menu title="筛选修订类型" label={<span>{action||'全部类型'}</span>} className="wr-rev-filter"
        items={['','插入','删除','替换'].map(a=>[a||'全部类型',()=>kind(a),action===a])}/>
      {authors.length<=60?<Menu title="筛选修订人" label={<span>{author||'全部修订人'}</span>} className="wr-rev-filter"
        menuClass="wr-rev-menu" items={['',...authors].map(a=>[
          <span className="wr-filter-label">{a||'全部修订人'}</span>,()=>by(a),author===a])}/>:
        <input aria-label="筛选修订人" type="search" placeholder="修订人全名" value={author} onChange={e=>by(e.target.value)}/>}
    </div>}
    {(filtered||all.length>1)&&<div className="wr-change-search">
      <input type="search" placeholder="搜索原文或修订内容" aria-label="搜索修订" value={query}
        onChange={e=>search(e.target.value)} onKeyDown={e=>{
          if(e.nativeEvent.isComposing)return;
          if(e.key==='Escape'&&query){e.preventDefault();search('')}
          if(e.key==='Enter'){e.preventDefault();step(e.shiftKey?-1:1)}
        }}/>
      {filtered&&total>0&&<button type="button" onClick={()=>clear()}>清除筛选</button>}
    </div>}
    {total>0&&<div className="wr-changes-nav">
      <button disabled={disabled} aria-label="上一处修订" onClick={()=>step(-1)}>↑ 上一处</button>
      <strong role="status">{missed||!active?'–':index+1} / {total}</strong>
      <button disabled={disabled} aria-label="下一处修订" onClick={()=>step(1)}>下一处 ↓</button>
    </div>}
    {stale?<p role="status">正文已修改，请刷新列表后再处理。</p>:
      missed?<p role="status">{outside==null?'无法单独定位这处删除，请切换为嵌入方式核对。':
        <>这处删除不在筛选结果中。<button onClick={()=>clear(outside)}>清除筛选并定位</button></>}</p>:
      total>0&&!active?<p role="status">原修订已变化，请重新选择一处修订。</p>:
      notice&&<p role="status">{notice}</p>}
    {data.complex&&!stale&&<p>含复杂修订。这里只处理列表中的文字修订，其他修订请在桌面办公软件中核对。</p>}
    {original&&<p>只读预览，返回编辑后可处理修订。</p>}
    {!total&&!stale&&(filtered?<button onClick={()=>clear()}>无匹配项，清除筛选</button>:
      !data.complex&&<p>暂无待处理的文字修订。</p>)}
    <div className="wr-change-list" ref={list}>
      {first>0&&<button disabled={disabled} onClick={()=>move(changes[first-1].key)}>查看前 {pageSize} 处</button>}
      {changes.slice(first,first+pageSize).map(c=>
        <article className="wr-change-card" key={c.key} aria-current={c===active&&!stale&&!missed||undefined} data-action={c.action}>
          <header><b>{c.action}</b><span>{c.author||'未知作者'}</span><small>第 {c.key+1} 处</small></header>
          <button className="wr-change-text" disabled={disabled||!c.position}
            aria-label={'定位第 '+(c.key+1)+' 处修订'} onClick={()=>move(c.key)}>
            {c.before?<><span>原文</span><del>{c.before}</del><span>改为</span><ins>{c.content}</ins></>:
              c.action==='删除'?<del>{c.content}</del>:<ins>{c.content}</ins>}
          </button>
          {!c.position&&<p>原文未定位</p>}
          <div><button disabled={blocked} onClick={resolve(c.key,true)}>接受</button>
            <button disabled={blocked} onClick={resolve(c.key,false)}>拒绝</button></div>
        </article>)}
      {first+pageSize<total&&<button disabled={disabled} onClick={()=>move(changes[first+pageSize].key)}>查看后续修订</button>}
    </div>
    {!!total&&!missed&&<footer>
      <button disabled={blocked} onClick={resolve(selected,true)}>{filtered?'接受筛选结果':'全部接受'}</button>
      <span>{total} 处</span>
      <button disabled={blocked} onClick={resolve(selected,false)}>{filtered?'拒绝筛选结果':'全部拒绝'}</button>
    </footer>}
  </section>;
}
