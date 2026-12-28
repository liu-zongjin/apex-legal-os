import {isComposingKeyEvent} from '@docx-editor.dev/core/editor';
import {maxFontSizePt} from './font-sizes.js';

const mac = /Mac/.test(navigator.platform);
const copy = mac ? '⇧⌘C' : 'Ctrl+Shift+C';
const paste = mac ? '⇧⌘V' : 'Ctrl+Shift+V';
const brush = mac ? '⌥⌘C' : 'Ctrl+Alt+C';

export function wordLabels(zh) {
  return {
    ...zh,
    contextMenu: {
      ...zh.contextMenu, ariaLabel:'文书编辑菜单',
      ...(mac?{cutShortcut:'⌘X',copyShortcut:'⌘C',pasteShortcut:'⌘V',selectAllShortcut:'⌘A',
        insertLinkShortcut:'⌘K',insertPageBreakShortcut:'⌘↩',deleteShortcut:'⌫'}:{}),
      copyFormatting:'格式刷', pasteFormatting:'粘贴格式',
      copyFormattingShortcut:brush, pasteFormattingShortcut:paste,
      pasteWithoutFormatting:'只粘贴文本',
      pasteWithoutFormattingShortcut:mac ? '⌥⇧⌘V' : '',
    },
    formattingBar: {
      ...zh.formattingBar,
      formatPainterShortcut:'格式刷 '+brush+' · 单击使用一次，双击连续使用。复制格式 '+copy+'，粘贴格式 '+paste,
    },
  };
}

// Use editor commands rather than the clipboard. A capture stays with this
// document, even across multiple applications. Loading another version resets it.
export function attachWordShortcuts(editor, mount, host) {
  const feedback=document.createElement('div');
  feedback.className='word-format-notice';
  feedback.setAttribute('role','status');
  mount.parentElement.append(feedback);
  let timer;
  function hint(message) {
    clearTimeout(timer);
    feedback.textContent=message;
    timer=setTimeout(()=>{feedback.textContent=''}, 2600);
  }
  function inPaper() {
    return !mount.inert && !!document.activeElement?.closest('#mount .docx-pages');
  }
  function run(command, message) {
    if(!editor.can(command).ok || !editor.exec(command).ok) {
      hint('此处无法应用该格式，请检查选区和编辑模式。');
    } else if(message) hint(message);
  }
  function alignRight() {
    if(!inPaper())return false;
    run({type:'setAlignment',align:'right'});
    return true;
  }
  if(host)host.alignRight=alignRight;
  function shortcut(e) {
    if(e.defaultPrevented || isComposingKeyEvent(e) || e.metaKey===e.ctrlKey || !inPaper() ||
       (!e.metaKey && e.getModifierState?.('AltGraph') && !/^[cv]$/i.test(e.key)) ||
       e.target.closest?.('input,textarea,[role="menu"]'))return;
    const key=e.code || 'Key'+e.key.toUpperCase();
    function take() {
      e.preventDefault();
      e.stopPropagation();
    }
    if(e.altKey!==e.shiftKey && (key==='KeyC'||key==='KeyV')){
      const capture=key==='KeyC';
      // Keep the normal plain-text paste until the user has copied a format.
      if(!capture && e.shiftKey && (editor.snapshot().formatPainter?.level??'none')==='none')return;
      take();
      if(e.repeat)return;
      if(capture){
        run({type:'copyFormatting',arm:e.altKey}, e.altKey ?
          '格式刷已开启，拖选要套用格式的文字。按 Esc 取消。' : '已复制格式，选中文字后按 '+paste+' 套用。');
      }else{
        run({type:'pasteFormatting'},'已粘贴格式');
      }
      return;
    }
    if(e.altKey)return;
    if(e.shiftKey) {
      if(key==='KeyP'||key==='KeyF'){
        const selector=key==='KeyP'?'.stella-size input':'.docx-toolbar__font-family-trigger';
        const field=Array.from(mount.querySelectorAll(selector)).find(el=>el.offsetWidth&&!el.disabled);
        if(!field)return;
        take();
        if(key==='KeyP')field.focus();
        else field.click();
      }
      return;
    }
    if(key==='KeyR'){
      take();
      alignRight();
    }else if(key==='Backslash'){
      take();
      run({type:'clearFormatting'},'已清除格式');
    }else if(key==='BracketLeft'||key==='BracketRight'){
      take();
      const size=editor.snapshot().formatting?.fontSizePt;
      const grow=key==='BracketRight';
      if(size)run({type:'setMarkAttr',mark:'fontSize',attr:'val',
        value:2*Math.max(1,Math.min(maxFontSizePt,size+(grow?1:-1)))});
      else run({type:grow?'increaseFontSize':'decreaseFontSize'});
    }
  }
  document.addEventListener('keydown',shortcut,true);
  return ()=>{
    if(host)delete host.alignRight;
    document.removeEventListener('keydown',shortcut,true);
    clearTimeout(timer);
    feedback.remove();
  };
}
