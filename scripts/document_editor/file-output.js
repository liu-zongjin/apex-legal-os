const desktop = /LegalKB-NativeShell/.test(navigator.userAgent);

export function downloadCopy(data, name, pdf) {
  // The macOS shell displays renderable responses in the initiating frame
  // even when the anchor has a download attribute. Ask for an attachment,
  // and never let a PDF viewer replace the editor or its undo history.
  const attachment = desktop && pdf;
  const blob = pdf ? new Blob([data], {type:attachment?'application/octet-stream':'application/pdf'}) : data;
  const frame = attachment ? document.createElement('iframe') : null;
  if(frame){
    frame.hidden=true;
    document.body.append(frame);
  }
  const doc = frame ? frame.contentDocument : document;
  const a = doc.createElement('a');
  const url = URL.createObjectURL(blob);
  a.download=name;
  a.href=url;
  doc.body.append(a);
  a.click();
  a.remove();
  setTimeout(()=>{ URL.revokeObjectURL(url); frame?.remove() },60000);
}

// Print the same complete snapshot used for preview, not a screenshot of
// the currently mounted pages. Keep at most one browser PDF frame alive.
let releasePrint;
function printInBrowser(pdf) {
  if(navigator.pdfViewerEnabled===false)throw Error('浏览器已停用 PDF 预览，请导出 PDF 后打印。');
  releasePrint?.();
  return new Promise((resolve,reject)=>{
    const frame = document.createElement('iframe');
    const url = URL.createObjectURL(new Blob([pdf], {type:'application/pdf'}));
    frame.title='文稿打印';
    frame.tabIndex=-1;
    frame.setAttribute('aria-hidden','true');
    frame.style.cssText='position:fixed;left:0;top:0;width:1px;height:1px;border:0;opacity:0;pointer-events:none';
    const release = () => {
      clearTimeout(timer);
      frame.remove();
      URL.revokeObjectURL(url);
      if(releasePrint===release)releasePrint=null;
    };
    const fail = () => {
      release();
      reject(Error('无法打开浏览器打印窗口，请导出 PDF 后打印。'));
    };
    let timer=setTimeout(fail,30000);
    releasePrint=release;
    frame.onerror=fail;
    frame.onload=()=>{
      clearTimeout(timer);
      frame.onload=null;
      try{
        const target=frame.contentWindow;
        target.addEventListener('afterprint',release,{once:true});
        // Built-in PDF viewers do not consistently emit afterprint.
        timer=setTimeout(release,60000);
        target.print();
        resolve('已请求浏览器打印。');
      }catch{fail()}
    };
    frame.src=url;
    document.body.append(frame);
  });
}

export async function printSnapshot({pdf,ticket}, json, prefix) {
  if(!desktop)return printInBrowser(pdf);
  const {submitted}=await json(prefix+'/print',pdf,{'Content-Type':'application/pdf','X-Preview-Ticket':ticket});
  return submitted?'已将文稿交给系统打印。':'已退出打印。';
}
