import {chordLetter,isComposingKeyEvent} from '@docx-editor.dev/core/editor';
import {tableContextAt} from '@docx-editor.dev/core/layout';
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
export function attachWordShortcuts(editor, mount, host, actions) {
  const feedback=document.createElement('div');
  feedback.className='word-format-notice';
  feedback.setAttribute('role','status');
  mount.parentElement.append(feedback);
  let timer,frame;
  function hint(message) {
    clearTimeout(timer);
    feedback.textContent=message;
    timer=setTimeout(()=>{feedback.textContent=''}, 2600);
  }
  function inPaper() {
    return !mount.closest('[inert]') && !!document.activeElement?.closest('#mount .docx-pages');
  }
  function currentTableId(){
    return editor.getTableCellSelection()?.tableId??editor.getSelectedTable()?.blockId;
  }
  function hoveredTable(){
    // Resolve hover only when the shortcut fires. A cached pointer target can
    // belong to another page after scrolling, zooming or repagination.
    const hovered=mount.querySelectorAll('.docx-pages .docx-table-fragment[data-table-id]:hover');
    if(hovered.length)return hovered[hovered.length-1];
    // Resize handles paint in a separate layer. Hit-test the visible part of
    // the divider, just inside the table for the right/bottom outer edges.
    const handle=mount.querySelector('.docx-table-furniture > :is(.docx-table-divider-handle,.docx-table-edge-handle-right,.docx-table-row-divider-handle):hover');
    if(!handle)return;
    const rect=handle.getBoundingClientRect();
    const clip=(handle.closest('.docx-editor__scroll-container')??mount).getBoundingClientRect();
    const x=(Math.max(rect.left,clip.left)+Math.min(rect.right,clip.right))/2;
    const y=(Math.max(rect.top,clip.top)+Math.min(rect.bottom,clip.bottom))/2;
    return document.elementsFromPoint(x-1,y-1).find(el=>el.matches('.docx-table-fragment[data-table-id]'));
  }
  function selectTable(e,take){
    const fragment=hoveredTable();
    const target=fragment&&!fragment.closest('.docx-hf:not([data-docx-hf-active]),.docx-page-content[contenteditable="false"]')
      ?fragment.dataset.tableId:null;
    const current=currentTableId();
    if(!current&&!target)return;
    take();
    if(e.repeat)return;
    const retry='请在表格中单击后再全选。';
    if(target&&target!==current){
      // The command operates on the caret's table. Anchor it in the hovered
      // fragment, checking the live layout before changing the selection.
      const paragraph=fragment.querySelector(':scope > .docx-table-row > .docx-table-cell > .docx-paragraph-fragment[data-paragraph-id]')
        ??fragment.querySelector('.docx-paragraph-fragment[data-paragraph-id]');
      const paragraphId=paragraph?.dataset.paragraphId;
      const surface=editor.surface;
      if(!surface||!paragraphId||tableContextAt(surface.publishedLayout(),paragraphId)?.tableId!==target)return hint(retry);
      const pos={paragraphId,offset:0};
      surface.setSelection({anchor:pos,head:pos},{preventScroll:true,flushPendingInput:true});
      if(currentTableId()!==target)return hint(retry);
    }
    // Select the logical table, including merged cells and rows on other pages.
    if(!editor.exec({type:'selectTableRegion',region:'table'}).ok)hint(retry);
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
  function focusFont(size){
    const selector=size?'.stella-size input':'.docx-toolbar__font-family-trigger';
    function open(){
      const field=Array.from(mount.querySelectorAll(selector)).find(el=>el.offsetWidth&&!el.disabled);
      if(!field)return false;
      field.scrollIntoView({block:'nearest',inline:'nearest'});
      if(size)field.focus({preventScroll:true});
      else field.click();
      return true;
    }
    if(open())return;
    // The full font controls mount only when Home is expanded. Keep the
    // current selection in the paper while React switches ribbon panels.
    actions.current?.home();
    cancelAnimationFrame(frame);
    frame=requestAnimationFrame(()=>{
      if(inPaper()&&!open())actions.current?.font();
    });
  }
  function shortcut(e) {
    if(e.defaultPrevented || e.keyCode===229 || isComposingKeyEvent(e) || e.metaKey===e.ctrlKey || !inPaper() ||
       (!e.metaKey && e.getModifierState?.('AltGraph') && !/^[cv]$/i.test(e.key)) ||
       e.target.closest?.('input,textarea,select,[role="menu"],[role="dialog"]'))return;
    const letter=chordLetter(e);
    const key=letter?'Key'+letter.toUpperCase():e.code;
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
        take();
        if(!e.repeat)focusFont(key==='KeyP');
      }
      return;
    }
    if(key==='KeyA'){
      selectTable(e,take);
    }else if(key==='KeyD'){
      // In editable WebKit content Ctrl+D can delete the current selection.
      // Both desktop modifiers should reach the same non-destructive dialog.
      take();
      if(!e.repeat)actions.current?.font();
    }else if(key==='KeyR'){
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
    cancelAnimationFrame(frame);
    feedback.remove();
  };
}
