import {containEditorDialog,overlay} from './editor-dialog.jsx';

const opened=new WeakMap();
// Keep the engine's own dialog in its React tree. On WebKit, manual popovers
// bring the shield and dialog above isolated editor panes without making the
// entire document inert. The engine still owns the selection and initial focus.
export function showEngineDialog(dialog){
  if(!overlay)return dialog.showModal();
  // A React effect can reopen the same node before mutation delivery.
  opened.get(dialog)?.();
  const doc=dialog.ownerDocument,shield=doc.createElement('div');
  const topLayer=typeof dialog.showPopover==='function';
  const studio=dialog.closest('.studio'),previous=studio?.style.zIndex;
  shield.className='wr-modal-layer';
  shield.setAttribute('aria-hidden','true');
  Object.assign(shield.style,{width:'auto',height:'auto',margin:'0',padding:'0',border:'0'});
  dialog.setAttribute('aria-modal','true');
  shield.onmousedown=e=>e.preventDefault();
  // React distinguishes outside clicks by coordinates. Let its own handlers
  // decide which dialogs may dismiss, particularly destructive confirmations.
  shield.onclick=e=>dialog.dispatchEvent(new MouseEvent('click',{
    bubbles:true,cancelable:true,clientX:e.clientX,clientY:e.clientY,
  }));
  // React closes before unmounting. Core table-of-contents and form controls
  // also remove open nodes directly. Watch only the ancestor chain, not pages.
  const observer=new MutationObserver(()=>{
    if(!dialog.open||!dialog.isConnected)cleanup();
  });
  const release=containEditorDialog(dialog);
  function cleanup(){
    opened.delete(dialog);
    observer.disconnect();
    release();
    shield.remove();
    if(topLayer)dialog.removeAttribute('popover');
    else if(studio)studio.style.zIndex=previous;
    if(dialog.open)dialog.close();
  }
  try{
    if(topLayer){
      shield.popover=dialog.popover='manual';
      doc.body.append(shield);
      shield.showPopover();
    }else{
      // Older WebKit has <dialog> but no top layer API for nonmodal UI.
      if(studio)studio.style.zIndex='1000';
      dialog.before(shield);
      Object.assign(dialog.style,{position:'fixed',inset:'0',zIndex:'1001'});
    }
    dialog.show();
    if(topLayer)dialog.showPopover();
  }catch(error){
    cleanup();
    throw error;
  }
  opened.set(dialog,cleanup);
  observer.observe(dialog,{attributeFilter:['open']});
  for(let node=dialog.parentNode;node;node=node.parentNode)observer.observe(node,{childList:true});
}
