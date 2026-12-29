// Keep custom settings out of the editor's public command schema.
export const tocOptions=Symbol('Stella TOC');
export function isInlineNumber(instruction){
  return /\\p\s+" "/i.test(instruction.raw);
}

// Never flatten split fields, imported markup or a nested field. Settings
// changes are supported for our own simple TOC header, not arbitrary fields.
export function changeTocCode(paragraph,toc,code){
  if(!code||code===toc.instruction.raw)return paragraph;
  const index=paragraph.children.findIndex(item=>item.kind==='run'&&
    item.children[0]?.id===toc.beginNodeId);
  const run=paragraph.children[index],node=run?.children[1],value=node?.children?.[0];
  if(node?.localName!=='instrText'||node.children.length!==1||value?.kind!=='textValue'||
     value.value.trim()!==toc.instruction.raw||run.children[2]?.localName!=='fldChar')
    throw new Error('该目录包含特殊域，请使用“更新目录”保留原有设置。');
  const children=paragraph.children.slice(),parts=run.children.slice();
  parts[1]={...node,children:[{...value,value:code}]};
  children[index]={...run,children:parts};
  return {...paragraph,children};
}
