import React from 'react';

// In macOS WebKit, showModal makes every paper inert. Native text input
// queries (firstRectForCharacterRangeAsync) then walk inaccessible lines for
// seconds, even with no DOM range left. Keep the paper out of the focus
// path using an overlay instead. Other engines retain their native modal.
export const overlay=/LegalKB-NativeShell/.test(navigator.userAgent)||
  (/Mac/.test(navigator.platform)&&navigator.vendor==='Apple Computer, Inc.');

export function EditorDialog({box,onCancel,onBackdrop,...props}){
  const dialog=<dialog {...props} ref={box} aria-modal="true" onCancel={onCancel}
    onClick={onBackdrop?e=>{if(e.target===e.currentTarget)onBackdrop()}:undefined}/>;
  if(!overlay)return dialog;
  return <div className="wr-modal-layer"
    onMouseDown={e=>{if(e.target===e.currentTarget)e.preventDefault()}}
    onClick={e=>{if(e.target===e.currentTarget)onBackdrop?.()}}>
    {dialog}
  </div>;
}

// Both callers pin the model selection before opening and restore it on
// dismissal. Move focus before detaching the DOM range so IME can commit.
export function showEditorModal(dialog,target){
  if(overlay)dialog.show();
  else dialog.showModal();
  target?.focus({preventScroll:true});
  const doc=dialog.ownerDocument,selection=doc.getSelection();
  const pages=doc.querySelector('#mount .docx-pages');
  if(selection?.rangeCount&&pages?.contains(selection.anchorNode)&&pages.contains(selection.focusNode)){
    selection.removeAllRanges();
  }
  if(overlay)return containEditorDialog(dialog);
}

export function containEditorDialog(dialog){
  const doc=dialog.ownerDocument;
  function contain(e){
    if(dialog.open&&dialog.isConnected&&!dialog.contains(e.target))dialog.focus({preventScroll:true});
  }
  function key(e){
    if(!dialog.open||e.defaultPrevented||e.isComposing||e.keyCode===229)return;
    if(e.key==='Escape'){
      e.preventDefault();
      dialog.dispatchEvent(new Event('cancel',{cancelable:true}));
    }else if(e.key==='Tab'&&!e.metaKey&&!e.altKey&&!e.ctrlKey){
      // Safari's tab order can skip buttons and leave the editor iframe.
      // Include the correct neighbour of a programmatically focused panel.
      e.preventDefault();
      const fields=[...dialog.querySelectorAll('button,input,textarea,select,a[href],[tabindex]')]
        .filter(el=>el.tabIndex>=0&&!el.matches(':disabled')&&el.getClientRects().length);
      if(e.shiftKey)fields.reverse();
      const stops=fields.filter(el=>{
        if(el.type!=='radio'||!el.name)return true;
        const group=fields.filter(r=>r.type==='radio'&&r.name===el.name);
        return el===(group.find(r=>r.checked)||group[0]);
      });
      const direction=e.shiftKey?Node.DOCUMENT_POSITION_PRECEDING:Node.DOCUMENT_POSITION_FOLLOWING;
      const next=stops.find(el=>doc.activeElement.compareDocumentPosition(el)&direction);
      (next||stops[0])?.focus();
    }
  }
  // The core TOC stops keydown at the dialog itself. Handle its Tab and
  // Escape there, leaving React menus and other dialogs first refusal.
  const keyRoot=dialog.matches('.docx-toc-dialog')?dialog:doc;
  doc.addEventListener('focusin',contain,true);
  keyRoot.addEventListener('keydown',key);
  return ()=>{
    doc.removeEventListener('focusin',contain,true);
    keyRoot.removeEventListener('keydown',key);
  };
}
