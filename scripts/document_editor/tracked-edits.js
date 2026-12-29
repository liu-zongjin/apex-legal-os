import {collectReviewItems,findNode,revisionItemsOf} from '@docx-editor.dev/core/store';

// Public EditorModule.review contract. Keep Stella's own review pane and use
// the same canonical decisions for a full load and the typing hot path.
export const reviewModules=[{id:'stella-text-revisions',review:{
  displayModes:['proposed','all-markup','simple-markup','original'],
  pane:{opening:'manual'},
  collectReviewItems,
  revisionItemsOfParagraph(part,id){
    const root=findNode(part,id);
    return root?.kind==='paragraph'?revisionItemsOf({...part,root}):[];
  }
}}];

// Revision numbers may repeat across authors. Missing dates must match too.
export function sameRevision(a,b){
  return a.id===b.id&&(a.author||'')===(b.author||'')&&(a.date||'')===(b.date||'');
}

// A selection may move into the pane while the user writes. Restore only
// the exact paragraph captured at this document revision, never a text match.
export function editTrackedRange(ed,original,command){
  const {blockId,offset}=original.target;
  const end=offset+original.selected_text.length;
  if(ed.getParagraphText(blockId)?.text.slice(offset,end)!==original.selected_text)
    throw Error('选区已变化，请重新选择原文。');
  const range={scope:{kind:'body'},anchor:{blockId,offset},head:{blockId,offset:end}};
  if(!ed.exec({type:'setSelection',range}).ok||!ed.exec(command).ok)
    throw Error('无法修改此处，请检查文档保护、已有修订或选区。');
}
