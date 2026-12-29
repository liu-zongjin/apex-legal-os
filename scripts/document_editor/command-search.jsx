import React,{useLayoutEffect,useRef,useState} from 'react';
import {Icon} from './ribbon-icons.jsx';
import {EditorDialog,showEditorModal} from './editor-dialog.jsx';
import './command-search.css';

const mac=/Mac/.test(navigator.platform);
export const keys=shortcut=>mac?'⌘'+shortcut:'Ctrl + '+shortcut;
const normalize=text=>text.normalize('NFKC').toLowerCase().trim();

// The search input temporarily owns native focus. Keep the model selection
// pinned until it is restored, before another command can open its own dialog.
export function CommandSearch({ed,commands,close,tell}){
  const dialog=useRef(),field=useRef(),origin=useRef();
  const [query,search]=useState(''),[active,setActive]=useState(0);
  const words=normalize(query).split(/\s+/);
  const list=words[0]?commands.filter(([name,group,,,aliases=''])=>{
    const label=normalize(name+group+aliases);
    return words.every(word=>label.includes(word));
  }).sort(([a],[b])=>Number(b.includes(words[0]))-Number(a.includes(words[0]))):commands.slice(0,7);
  const index=Math.min(active,list.length-1);
  useLayoutEffect(()=>{
    const box=dialog.current,pin=ed.retainSelection();
    origin.current={range:ed.getSelectionRange(),...ed.getDocumentHandle(),focus:document.activeElement};
    const cleanup=showEditorModal(box,field.current);
    return ()=>{cleanup?.();box.close();if(pin!=null)ed.releaseSelection(pin)};
  },[ed]);
  useLayoutEffect(()=>{
    dialog.current.querySelector('[aria-selected=true]')?.scrollIntoView({block:'nearest'});
  },[index,query]);
  function finish(command){
    const old=origin.current,now=ed.getDocumentHandle();
    const valid=old.loadId===now.loadId&&old.revision===now.revision;
    dialog.current.close();
    close();
    if(command&&!valid)tell('文档已变化，请重新选中原文后再执行。',true);
    if((!command||!valid)&&old.focus?.isConnected&&!old.focus.closest('.docx-pages')){
      old.focus.focus({preventScroll:true});
      return;
    }
    ed.focus();
    if(!valid)return;
    if(old.range?.scope.kind==='body'&&!ed.exec({type:'setSelection',range:old.range}).ok){
      if(command)tell('未能恢复原选区，请重新选择后再执行。',true);
      return;
    }
    command?.[3]();
  }
  function key(e){
    if(e.isComposing||e.keyCode===229||e.altKey||e.ctrlKey||e.metaKey)return;
    if(e.key==='Enter'){
      e.preventDefault();
      if(list[index]&&!e.repeat)finish(list[index]);
    }else if(list.length&&['ArrowDown','ArrowUp'].includes(e.key)){
      e.preventDefault();
      setActive((index+(e.key==='ArrowDown'?1:-1)+list.length)%list.length);
    }
  }
  return <EditorDialog className="wc-search" box={dialog} aria-label="搜索功能"
    onBackdrop={()=>finish()}
    onCancel={e=>{e.preventDefault();finish()}}>
    <div className="wc-field">
      <Icon name="search" size={19}/>
      <input ref={field} role="combobox" aria-label="搜索功能" aria-expanded="true" autoComplete="off"
        aria-controls="wc-options" aria-autocomplete="list" aria-activedescendant={list.length?'wc-'+index:undefined}
        value={query} placeholder="搜索功能，如缩进、页码、批注" onKeyDown={key}
        onChange={e=>{search(e.target.value);setActive(0)}}/>
      <button type="button" title="关闭功能搜索" onClick={()=>finish()}>Esc</button>
    </div>
    <div className="wc-meta" role="status">{words[0]?list.length+' 项结果':'常用功能'}</div>
    <div role="listbox" id="wc-options" aria-label="文档功能">
      {list.map(([name,group,icon,,,shortcut],i)=>
        <button type="button" key={name} id={'wc-'+i} role="option" tabIndex={-1} aria-selected={index===i}
          onMouseDown={e=>e.preventDefault()} onClick={()=>finish(list[i])}>
          <Icon name={icon} size={18}/><strong>{name}</strong><span>{group}</span>
          {shortcut&&<kbd>{keys(shortcut)}</kbd>}
        </button>)}
      {!list.length&&<p>未找到相关功能，请换个关键词。</p>}
    </div>
    <div className="wc-help"><span>↑ ↓ 选择</span><span>回车执行</span><span>Esc 关闭</span></div>
  </EditorDialog>;
}
