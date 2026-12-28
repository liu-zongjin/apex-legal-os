import React,{useId,useLayoutEffect,useRef,useState} from 'react';
import {useDocxEditor,useEditorCommand,useEditorState,useEditorValueCommand} from '@docx-editor.dev/react';
import {FONT_SIZE_PRESETS_PT,isComposingKeyEvent,listenForOutsidePress,toolbarPopupLeft,withToolbarInput} from '@docx-editor.dev/core/editor';
import {maxFontSizePt,sizes} from './font-sizes.js';
import './font-size.css';

const options = [...Array.from(sizes,([pt,name])=>({pt,name})),...FONT_SIZE_PRESETS_PT.map(pt=>({pt}))];
const readSize = snapshot=>snapshot.formatting?.fontSizePt??null;

function points(text){
  // Chinese input methods may emit full-width numbers and decimal points.
  const value=text.normalize('NFKC').trim().replace(/(?:pt|磅)$/i,'').trim();
  const pt=/^\d+(?:\.\d+)?$/.test(value)?Number(value):options.find(row=>row.name===value)?.pt;
  return pt>=1&&pt<=maxFontSizePt ? Math.round(pt*2)/2 : null;
}

// Keep the popup inside this editor even when the toolbar has moved the
// slot into its scrollable More panel. Fixed positioning escapes its clip.
function placeMenu(field,list){
  const rect=field.getBoundingClientRect();
  const left=toolbarPopupLeft({anchorLeft:rect.left,popupWidth:list.offsetWidth,viewportWidth:innerWidth});
  const above=innerHeight-rect.bottom<216 && rect.top>innerHeight-rect.bottom;
  const room=above?rect.top:innerHeight-rect.bottom;
  Object.assign(list.style,{
    left:left+'px',right:'auto',maxHeight:Math.min(490,room-12)+'px',
    top:above?'auto':rect.bottom+4+'px',bottom:above?innerHeight-rect.top+4+'px':'auto',
  });
}

export function FontSize(){
  const editor=useDocxEditor();
  const size=useEditorState(readSize);
  const command=useEditorValueCommand('font.size');
  const smaller=useEditorCommand({type:'decreaseFontSize'});
  const larger=useEditorCommand({type:'increaseFontSize'});
  const id=useId();
  const root=useRef(null),field=useRef(null),list=useRef(null),highlight=useRef(null);
  const dismissing=useRef(false);
  const [open,setOpen]=useState(false),[draft,setDraft]=useState(null),[active,setActive]=useState(-1);
  const selected=options.findIndex(row=>row.pt===size);
  const expanded=open&&command.isEnabled;
  const name=sizes.get(size);
  const invalid=draft!==null&&points(draft)===null;
  useLayoutEffect(()=>{
    if(!expanded)return;
    const pin=editor.retainSelection();
    const input=field.current,menu=list.current;
    const move=()=>placeMenu(input,menu);
    move();
    input.select();
    menu.querySelector('[aria-selected=true]')?.scrollIntoView({block:'nearest'});
    const stop=listenForOutsidePress({popup:root.current,close:()=>input.blur()});
    const toolbar=root.current.closest('.docx-toolbar');
    toolbar?.addEventListener('scroll',move,true);
    window.addEventListener('resize',move);
    return ()=>{
      editor.releaseSelection(pin);
      stop();
      toolbar?.removeEventListener('scroll',move,true);
      window.removeEventListener('resize',move);
    };
  },[expanded,editor]);
  useLayoutEffect(()=>{if(invalid&&list.current)list.current.scrollTop=0},[invalid]);
  useLayoutEffect(()=>{highlight.current?.scrollIntoView({block:'nearest'})},[active]);

  function apply(pt){
    // The font.size command takes DOCX half-points, including fractional sizes.
    if(pt!==null)withToolbarInput(editor,()=>command.execute(pt*2));
  }
  function dismiss(){
    // Discard a pending numeric edit when picking from the list or cancelling.
    // The browser fires blur synchronously, before React commits state updates.
    dismissing.current=true;
    field.current.blur();
    dismissing.current=false;
  }
  function blur(){
    if(!dismissing.current&&draft!==null&&command.isEnabled)apply(points(draft));
    setOpen(false);
    setActive(-1);
    setDraft(null);
  }
  function finish(pt){
    dismiss();
    apply(pt);
    editor.focus();
  }
  function keydown(e){
    if(isComposingKeyEvent(e.nativeEvent))return;
    const key=e.key;
    if(key==='Escape'){
      e.preventDefault();e.stopPropagation();finish(null);
    }else if(key==='Enter'){
      e.preventDefault();
      if(active>=0)finish(options[active].pt);
      else if(!invalid)finish(draft===null?null:points(draft));
    }else if(key==='ArrowDown'||key==='ArrowUp'){
      e.preventDefault();
      const start=active>=0?active:selected;
      setActive(key==='ArrowDown'?(start+1)%options.length:start<=0?options.length-1:start-1);
    }else if((key==='Home'||key==='End')&&active>=0){
      e.preventDefault();
      setActive(key==='Home'?0:options.length-1);
    }
  }
  function step(action){
    dismiss();
    action.execute();
    editor.focus();
  }
  return <span className="docx-toolbar__font-size stella-size" data-slot="font.size" ref={root}>
    <span className="docx-toolbar__stepper" role="group" aria-label="字号">
      <button type="button" className="docx-toolbar__stepper-button" aria-label="减小字号" title="减小字号"
        disabled={!smaller.isEnabled||size===1} onMouseDown={e=>e.preventDefault()} onClick={()=>step(smaller)}>−</button>
      <span className="stella-size-field">
        <input ref={field} type="text" role="combobox" aria-label="字号" autoComplete="off"
          aria-description="输入中文字号或磅值，按回车应用。按上下方向键选择。"
          className="docx-toolbar__stepper-value docx-toolbar__stepper-value--boxed docx-toolbar__font-size-input"
          aria-haspopup="listbox" aria-expanded={expanded} aria-controls={expanded?id:undefined}
          aria-activedescendant={expanded&&active>=0?id+'-'+active:undefined} aria-invalid={invalid}
          title={command.disabledReason||(size?(name?name+' · ':'')+size+' 磅':'字号')}
          disabled={!command.isEnabled} value={draft??name??size??(expanded?'':'—')}
          onFocus={()=>setOpen(true)} onKeyDown={keydown}
          onChange={e=>{setDraft(e.target.value);setActive(-1)}}
          onBlur={blur}/>
      </span>
      <button type="button" className="docx-toolbar__stepper-button" aria-label="增大字号" title="增大字号"
        disabled={!larger.isEnabled||size===maxFontSizePt} onMouseDown={e=>e.preventDefault()} onClick={()=>step(larger)}>+</button>
    </span>
    {expanded&&<div id={id} ref={list} className="docx-toolbar__menu docx-toolbar__font-size-menu stella-size-menu"
      role="listbox" aria-label="字号列表" onMouseDown={e=>e.preventDefault()}>
      {invalid&&<div className="docx-toolbar__menu-label" role="status">请输入中文字号或 1–{maxFontSizePt} 磅</div>}
      {options.map(({pt,name},i)=><React.Fragment key={name??pt}>
        {i===sizes.size&&<div className="docx-toolbar__menu-label" role="presentation">数字字号 · 磅</div>}
        <button type="button" id={id+'-'+i} role="option" tabIndex={-1} aria-selected={selected===i}
          className="docx-toolbar__menu-item" data-size-name={name} data-size-pt={pt}
          ref={active===i?highlight:null} data-highlight={active===i?'':undefined} onClick={()=>finish(pt)}>
          <span>{name??pt}</span>{name&&<small>{pt} 磅</small>}
        </button>
      </React.Fragment>)}
    </div>}
  </span>;
}
