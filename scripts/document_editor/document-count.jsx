import React,{useEffect,useState} from 'react';
import {bodyParagraphs} from './note-ranges.js';
import './document-count.css';

// Count code points directly from UTF-16 lengths: subtract ignored characters
// and the second code unit of each pair. No intermediate string or array.
function characters(text){
  return text.length-matches(text,/[\s\u200b-\u200d\ufeff\ufffc]|[\ud800-\udbff][\udc00-\udfff]/g);
}

// Count accepted body text after typing has paused. Ruler and caret movement
// only update the selection, never rescan all paragraphs.
export function WordStats({ed,onClick}){
  const [total,update]=useState(null),[selected,set]=useState(0);
  useEffect(()=>{
    let timer,rangeTimer,stale=true,showingRange=false;
    const events=new AbortController();
    function request(){
      if(!stale||timer||showingRange||document.hidden)return;
      timer=setTimeout(()=>{
        timer=null;
        if(document.hidden||showingRange)return;
        const dialog=document.querySelector('dialog[open]');
        if(dialog){
          dialog.addEventListener('close',request,{once:true,signal:events.signal});
          return;
        }
        update(bodyParagraphs(ed).reduce((sum,p)=>sum+characters(p.acceptedText),0));
        stale=false;
      },450);
    }
    function selection(s){
      clearTimeout(rangeTimer);
      showingRange=!!s.selectionRange&&!s.selectionCollapsed;
      if(!showingRange){set(0);request();return}
      rangeTimer=setTimeout(()=>{
        const count=characters(ed.surface.selectedText()||'');
        set(count);
        if(!count){showingRange=false;request()}
      },90);
    }
    const off=ed.on('selectionChange',selection);
    const changed=ed.on('change',()=>{
      clearTimeout(timer);timer=null;stale=true;
      selection(ed.snapshot());
    });
    document.addEventListener('visibilitychange',request);
    request();
    return ()=>{
      clearTimeout(timer);clearTimeout(rangeTimer);events.abort();off();changed();
      document.removeEventListener('visibilitychange',request);
    };
  },[ed]);
  return <button id="wr-count" title="字数统计（不含空格）" onMouseDown={e=>e.preventDefault()} onClick={onClick}>
    {selected?'已选 '+selected+' 字':total==null?'字数统计':total+' 字'}</button>;
}

// Count matches without materializing arrays of every character of a long document.
function matches(text,re){
  let count=0;
  while(re.test(text))count++;
  return count;
}
function summary(text){
  return [
    characters(text),text.length-matches(text,/[\r\n\u200b-\u200d\ufeff\ufffc]|[\ud800-\udbff][\udc00-\udfff]/g),
    matches(text,/\p{Script=Han}/gu),
    matches(text,/\p{Script=Latin}+(?:['’-]\p{Script=Latin}+)*/gu),
    matches(text,/\p{Nd}/gu)
  ];
}
export function countDetails(ed){
  const paragraphs=bodyParagraphs(ed),selected=ed.surface.selectedText();
  const all=summary(paragraphs.map(p=>p.acceptedText).join('\n'));
  const range=selected&&summary(selected);
  return <div className="wc-count">
    <div><span>共 <b>{ed.getTotalPages()}</b> 页</span><span>正文 <b>{paragraphs.length}</b> 段</span></div>
    <table><thead><tr><th scope="col">统计项</th>{range&&<th scope="col">所选文字</th>}<th scope="col">全部正文</th></tr></thead>
      <tbody>{['字符数（不含空格）','字符数（含空格）','汉字','西文单词','数字字符'].map((name,i)=>
        <tr key={name}><th scope="row">{name}</th>{range&&<td>{range[i]}</td>}<td>{all[i]}</td></tr>)}</tbody>
    </table>
    <p>全部正文按接受修订后的文字统计，包含表格，不含页眉、页脚及脚注。</p>
  </div>;
}
