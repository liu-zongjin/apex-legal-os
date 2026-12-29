import React,{useRef,useState} from 'react';

const cm=360000;
const display=emu=>String(Number((emu/cm).toFixed(3)));
const initialSize=img=>[img.widthEmu,img.heightEmu];
function textArea(box){
  if(!box)return [0,0];
  const m=box.marginsTwips;
  return [(box.pageWidthTwips-m.left-m.right)*635,(box.pageHeightTwips-m.top-m.bottom)*635];
}

// For insertions, bound both axes and never enlarge small originals. A tall
// scan that fits horizontally can otherwise spill straight into the footer.
export function insertedSize(box,picture){
  const [w,h]=textArea(box);
  const {naturalWidth:x,naturalHeight:y}=picture;
  if(!(w>0&&h>0&&x>0&&y>0))throw Error('无法读取图片或当前页尺寸，请重新插入图片。');
  const scale=Math.min(.75,w/12700/x,h/12700/y);
  return {widthPoints:x*scale,heightPoints:y*scale};
}

function SizeControls({image,box}){
  const original=initialSize(image);
  const [values,set]=useState(()=>original.map(display));
  const [linked,link]=useState(true);
  const ratio=useRef(original[0]/original[1]);
  // Keep exact drawing units separately. Repeated edits and reopening a
  // rounded field must not distort a locked picture by a few hundred EMU.
  const exact=useRef(original);
  const [width,height]=textArea(box);
  function change(index,value){
    const pair=[...values],dims=[...exact.current];
    pair[index]=value;
    dims[index]=Math.round(Number(value)*cm);
    if(linked&&dims[index]>0){
      dims[1-index]=Math.round(index?dims[1]*ratio.current:dims[0]/ratio.current);
      pair[1-index]=display(dims[1-index]);
    }
    exact.current=dims;
    set(pair);
  }
  function reset(){
    exact.current=original;
    ratio.current=original[0]/original[1];
    set(original.map(display));
  }
  function fit(){
    const [w,h]=exact.current;
    const factor=Math.min(width/w,height/h);
    exact.current=[Math.round(w*factor),Math.round(h*factor)];
    set(exact.current.map(display));
  }
  const valid=exact.current.every(x=>x>0&&Number.isFinite(x));
  return <div className="wr-picture-size">
    {image.intrinsic&&<p>原图 {image.intrinsic.pixelWidth} × {image.intrinsic.pixelHeight} 像素</p>}
    <div>{['宽','高'].map((label,index)=><label key={label}>{label}（厘米）
      <input type="number" required min=".001" max="55" step="any" value={values[index]}
        aria-label={label+'（厘米）'} onChange={e=>change(index,e.target.value)}/>
      <input type="hidden" name={index?'height':'width'} value={exact.current[index]}/>
    </label>)}</div>
    <fieldset><button type="button" aria-pressed={linked} disabled={image.locks.changeAspect||!valid}
      onClick={()=>{if(!linked)ratio.current=exact.current[0]/exact.current[1];link(!linked)}}>
      {linked?'✓ ':''}锁定纵横比</button>
      <button type="button" disabled={!valid||!(width>0&&height>0)} onClick={fit}>适应版心</button>
      <button type="button" onClick={reset}>还原尺寸</button>
    </fieldset>
    {image.locks.changeAspect&&<p>原文档已锁定这张图片的纵横比。</p>}
  </div>;
}

export function pictureSize(editor,dialog,apply){
  const image=editor.getSelectedImage(),handle=editor.getDocumentHandle();
  if(!image?.canResize)throw Error('请先选中可调整大小的图片。');
  dialog('图片大小',<SizeControls image={image} box={editor.getPageSetup()}/>,form=>{
    const current=editor.getDocumentHandle();
    if(current.loadId!==handle.loadId||current.revision!==handle.revision||editor.getSelectedImage()?.id!==image.id)
      throw Error('图片选区已变化，请重新选择图片。');
    const widthEmu=Number(form.width),heightEmu=Number(form.height);
    if(![widthEmu,heightEmu].every(x=>Number.isSafeInteger(x)&&x>0&&x<=55*cm))
      throw Error('图片尺寸超出范围，请调整宽度或高度。');
    if(widthEmu!==image.widthEmu||heightEmu!==image.heightEmu)
      apply('setImageProperties',{drawingNodeId:image.id,widthEmu,heightEmu});
  });
}
