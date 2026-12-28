import React from 'react';
import {attachProofing} from './layout-check.js';
import {exportDocument} from './word-package.js';
import {articleDocument,articleProof,encodeDocx} from './article-document.js';
import {attachQuickFormat} from './quick-format.js';
import {wordContextMenu} from './article-context-menu.jsx';
import {attachWordShortcuts,wordLabels} from './word-shortcuts.js';
import {attachArticleZoom} from './article-zoom.js';
import {createRoot} from 'react-dom/client';
import {EditorView,attachPaperTools} from './editor-chrome.jsx';
import zhCN from '@docx-editor.dev/i18n/zh-CN';
import '@docx-editor.dev/core/styles/editor.css';
import {diffChars} from 'diff';
import {unzipSync} from 'fflate';
import {localFonts} from './local-fonts.js';
import './local-fonts.css';

const $ = id=>document.getElementById(id);
const host = STELLA_EMBEDDED ? window.frameElement?.stellaDocument : null;
if(STELLA_EMBEDDED&&!host){
  $('status').textContent='请从 Stella 的起草文书页面打开编辑器。';
  document.querySelector('.tools').hidden=true;
  document.querySelector('.studio').hidden=true;
  document.querySelector('.work').append($('status'));
} else {
  start();
}

function start(){
const article=host?.article;
let proofing,automatic=false,openedBytes,openedRevision,codec,releaseQuick,releaseFonts,releaseZoom,releasePaper,releaseShortcuts;
const mime = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document';
const prefix = '/api/document-editor';
const root = createRoot($('mount'));
const token = {'X-Stella-Tasks':'1'};
const names = {codex:'Codex',workbuddy:'WorkBuddy',harness:'DeepSeek Harness'};
const choices = Object.keys(names);
// Whole-document revision always belongs to the delivering AI, even if a
// different one was selected in the paragraph assistant.
const ownerName=host?.agentKey==='kimi'?'Kimi':names[host?.agentKey];
const chips = document.querySelectorAll('.chips button');
let docs=[], fonts=[], item, current, baseline, ed, choice, pending, proof;
let selectionHint='';
let ready=false, dirty=false, transient=false, busy='', serial=0, epoch=0;
// Change notifications may arrive a frame after the underlying edit. The
// document revision is current even if Save or Close runs in that same frame.
let savedRevision;
const hasEdits=()=>dirty||(ready&&ed.getDocumentHandle().revision!==savedRevision);
let agent=choices.includes(host?.agentKey)?host.agentKey:'codex', available={};
if(STELLA_EMBEDDED){
  host.ready=true;
  host.hasChanges=()=>!!(hasEdits()||pending||busy||proof||transient);
  if(article)host.isSaving=()=>busy==='save';
  if(!article)host.requestClose=()=>{
    if(busy||proof)return false;
    guard(()=>exit(),true);
    return true;
  };
  $('preview').hidden=$('close').hidden=$('workbuddy').hidden=false;
} else {
  // Standalone local harness. Never accept its token inside a Stella task.
  const key=location.hash.slice(1)||sessionStorage.getItem('stella-proto');
  if(key){sessionStorage.setItem('stella-proto',key);history.replaceState(null,'','/')}
  token['X-Stella-Prototype']=key||'';
  $('pick').hidden=false;
}
function storageLabels(){
  const temporary=host?.temporary, draft=host?.taskDraft;
  const label=temporary?(draft?'保存到本机':'暂存新版'):'另存新版';
  $('save').textContent=label;
  $('save').title=(temporary?(draft?'保存到本机文稿':'仅暂存在本窗口'):'保留原稿，另存新版')
    +'（'+(/Mac/.test(navigator.platform)?'⌘ S':'Ctrl + S')+'）';
  $('retention').title=temporary
    ?draft?'保存后可在本机文稿中继续编辑。':'临时副本仅保留在本窗口，最多 10 版、合计 64 MiB。关闭前请导出 DOCX。'
    :host?'新版本将保存到'+(host.local?'本机文稿':'本案')+'。定稿前请核对分页和签章位置。'
    :'副本保存在本机，关闭前请另存新版。';
  $('retention').textContent=temporary
    ?draft?'关闭前请保存到本机':'关闭前请导出 DOCX'
    :'编辑分页仅供参考，定稿前请核对';
  $('dirty').title=temporary?$('retention').title:'另存新版后仍保留原稿。';
  if(host?.continueRevision && ownerName){
    $('continue-label').textContent='交给 '+ownerName+' 续改';
    $('continue').title=(temporary?'先保存到本机':'有修改时先另存新版')+'，再填写续改要求。确认后才会发送给 '+ownerName+'。';
    $('continue').hidden=false;
  }
}

if(article){
  document.title='Stella · 文章编辑';
  document.body.classList.add('article-mode');
  const brand=document.querySelector('.brand');
  brand.replaceChildren(brand.querySelector('svg'));
  brand.title='知识库文章';
  $('ver').hidden=true;
  $('paper-tools').hidden=false;
  const title=$('article-title');
  title.hidden=false;
  title.value=title.title=article.title;
  title.oninput=()=>{title.title=title.value;dirty=true;sync()};
  $('save').textContent='保存文章';
  $('dirty').setAttribute('role','status');
  $('article-actions').setAttribute('aria-label','文件操作');
  $('article-actions').setAttribute('role','group');
  $('save').title='保存文章（'+(/Mac/.test(navigator.platform)?'⌘ S':'Ctrl + S')+'）';
  $('mount').setAttribute('aria-description','选中文字可快捷标记。');
  $('image-note').before($('dirty'));
  $('image-note').setAttribute('aria-label','图片占位说明');
  $('retention').hidden=true;
  $('retention').textContent='部分图片在 Word 编辑、预览和导出副本中显示为占位图。保存文章时保留原图。';
  $('image-note').after($('retention'));
  document.querySelector('.studio').before($('status'));
  document.querySelector('.assist').remove();
}else{
  $('current').hidden=$('assistant').hidden=$('paper-tools').hidden=false;
  $('filename').textContent=$('filename').title=host?.title||'文书编辑';
  $('paper-tools').append($('article-zoom'));
  if(host?.toggleTheme){
    $('switch-mode').onclick=host.toggleTheme;
    $('switch-mode').hidden=false;
  }
  storageLabels();
  $('assistant').title='请 AI 改写选段';
  $('assistant').onclick=()=>showAssistant($('assistant-pane').hidden);
  $('fold').onclick=()=>{showAssistant(false);ed?.focus()};
}
$('article-actions').append($('preview'),$('office'),$('download'));
$('article-actions').hidden=$('article-more').hidden=false;
for(const button of article?[$('image-note'),$('article-more')]:[$('article-more')]){
  const panel=$(button.getAttribute('aria-controls'));
  const toggle=open=>{
    button.setAttribute('aria-expanded',String(open));
    if(panel.id==='retention'){
      panel.hidden=!open;
      if(open)panel.style.setProperty('--note-x',button.offsetLeft+button.offsetWidth/2+'px');
    }
  };
  button.onclick=()=>toggle(button.getAttribute('aria-expanded')!=='true');
  document.addEventListener('click',e=>{if(!button.contains(e.target))toggle(false)});
  window.addEventListener('resize',()=>toggle(false));
  document.addEventListener('keydown',e=>{
    if(e.key==='Escape'&&button.getAttribute('aria-expanded')==='true'){
      toggle(false);button.focus();
    }
  });
}
function showAssistant(show){
  $('assistant-pane').hidden=!show;
  $('assistant').setAttribute('aria-expanded',String(show));
  if(show && !pending && ready)selection();
}


async function api(path,data,extra={}){
  const res=await fetch(path,{method:data?'POST':'GET',cache:'no-store',headers:{...token,...extra},body:data});
  if(!res.ok){
    const info=await res.json().catch(()=>null);
    throw Error(info?.detail||info?.error||'未能读取文书，请重新打开。');
  }
  return res;
}
const json=async(...args)=>(await api(...args)).json();
async function digest(bytes){
  const hash=await crypto.subtle.digest('SHA-256',bytes);
  return Array.from(new Uint8Array(hash),n=>n.toString(16).padStart(2,'0')).join('');
}
function tell(s='',err=false){$('status').textContent=s;$('status').classList.toggle('err',err)}
const fail=e=>tell(e.message||String(e),true);

function sync(){
  for(const id of ['pick','ver','download','save','continue','preview','office']){
    $(id).disabled=!!busy||(!ready&&id!=='pick');
  }
  $('close').disabled=!!busy&&busy!=='load';
  $('word-ribbon').inert=!!proof||!!busy||!ready;
  $('mount').inert=!!proof||!!busy&&busy!=='ai';
  $('article-zoom').inert=!!busy||!ready||!!proof;
  if(article){
    const state=busy==='save'?'保存中':dirty?'未保存':ready?'已保存':'';
    if($('dirty').textContent!==state)$('dirty').textContent=state;
    $('dirty').classList.toggle('unsaved',dirty);
    $('rulers').disabled=$('pagination').disabled=!!busy||!ready;
    $('article-title').disabled=!!busy||!ready;
    return;
  }
  $('rulers').disabled=!ready||!!busy;
  $('pagination').disabled=!ready||!!busy;
  $('assistant').disabled=!ready;
  $('assistant').classList.toggle('has-review',!!pending);
  $('take').disabled=!!busy||!ready||!!pending;
  $('apply').disabled=$('refuse').disabled=!!busy||!ready;
  $('request').disabled=!!busy;
  for(const button of chips) button.disabled=!!busy;
  $('harness').hidden=!available.harness;
  for(const id of choices){
    $(id).disabled=!!busy||!!pending;
    $(id).setAttribute('aria-pressed',String(id===agent));
  }
  $('rewrite').disabled=!ready||!!busy||!choice||!$('request').value.trim()||!available[agent];
  $('rewrite').textContent=busy==='ai'?'正在修改…':'提交给 '+names[agent];
  $('privacy').textContent=available[agent]
    ?'仅在提交后发送上方原文和修改要求。'+names[agent]+' 可能使用云端模型。'
    :'请先在 AI 扩展任务中心连接 '+names[agent]+'。手动编辑和导出不受影响。';
  $('source').textContent=(pending||choice)?.original||selectionHint||'选中要修改的文字，或将光标放在段内，点击「选用当前段落」。';
  $('source').classList.toggle('empty',!(pending||choice));
  $('entry').hidden=!!pending;$('review').hidden=!pending;
  if(current){
    if($('filename').textContent!==item.title)$('filename').textContent=$('filename').title=item.title;
    $('version').textContent=current.label;
  }
  $('dirty').classList.toggle('unsaved',dirty);
  $('dirty').textContent=busy==='save'?'保存中…':dirty?'未保存':!ready?'':host?.temporary?'临时副本':'已保存';
}
async function locked(action,fn){
  if(busy||proof) return;
  busy=action;sync();
  try{await fn()}catch(e){fail(e)}finally{busy='';sync()}
}

function validatePackage(bytes){
  // Bound the package before parsing. The editor resolves the fonts used by actual runs.
  const parts=new Set();
  let total=0;
  try{
    const xml=unzipSync(bytes,{filter:({name,originalSize})=>{
      if(parts.size>=3000||parts.has(name)||(total+=originalSize)>128*1024**2||
        /vbaProject\.bin$|\/embeddings\//i.test(name)) throw Error();
      parts.add(name);
      if(!/^word\/(document|styles|fontTable|header\d+|footer\d+)\.xml$/.test(name)) return false;
      if(originalSize>16*1024**2) throw Error();
      return true;
    }});
    if(!xml['word/document.xml']||!parts.has('[Content_Types].xml')) throw Error();
  }catch{throw Error('请使用未加密且完整的普通 DOCX，移除宏或嵌入对象后再试。')}
}

const single=text=>text.trim()&&!/[\u0000-\u0008\u000a-\u001f\u0085\u2028\u2029\ufffc\ufffe\uffff]/.test(text);
function selection(whole=false){
  if(!ready||busy||pending||proof) return;
  const s=ed.getSelectionRange();
  choice=null;selectionHint='';
  if(s&&s.head.blockId===s.anchor.blockId){
    const blockId=s.head.blockId,p=ed.getParagraphText(blockId);
    if(p&&p.text===p.acceptedText){
      const start=whole?0:Math.min(s.head.offset,s.anchor.offset);
      const length=whole?p.text.length:Math.abs(s.head.offset-s.anchor.offset);
      const original=p.text.slice(start,start+length);
      if(single(original)&&original.length<=12000) choice={blockId,start,length,original,para:p.text,epoch,serial};
    }
  }
  if(!choice&&(whole||s&&(s.head.blockId!==s.anchor.blockId||s.head.offset!==s.anchor.offset))){
    selectionHint='AI 每次可改写一段。请在同一段内选择 1 至 12000 字，避开换行、域和已有修订。';
  }
  sync();
}
function valid(target){
  const p=ed?.getParagraphText(target.blockId);
  return epoch===target.epoch&&serial===target.serial&&p?.text===target.para&&p.acceptedText===target.para;
}
const label=v=>v==='v0000'?'原始副本':'版本 '+Number(v.slice(1));
async function openDoc(d,version){
  closeMenu();
  const start=serial;
  tell('正在读取文书和本机字体…');
  let data;
  if(article){
    codec=await articleDocument(article);
    data={bytes:codec.bytes,label:'知识库文章'};
  }else if(STELLA_EMBEDDED){
    data=await host.read(version);
    data.bytes=new Uint8Array(data.bytes);
  }else{
    const v=version?.v||d.versions[0].v;
    const res=await api('/doc/'+d.id+'/'+v);
    const stamp=res.headers.get('X-Version-Stamp');
    if(stamp!==d.versions.find(row=>row.v===v)?.stamp) throw Error('版本已变化，请刷新版本列表。');
    data={v,label:label(v),bytes:new Uint8Array(await res.arrayBuffer())};
  }
  const {bytes,...meta}=data;
  validatePackage(bytes);
  openedBytes=bytes;
  const catalog=localFonts(fonts,i=>api((STELLA_EMBEDDED?prefix+'/fonts/':'/font/')+i),digest,!!article);
  if(serial!==start) throw Error('读取时文书出现新修改，已停止切换。');
  const id=++epoch;
  proofing?.close();
  releaseQuick?.();
  releaseFonts?.();
  releaseZoom?.();
  releasePaper?.();
  releaseShortcuts?.();
  ready=false;ed=null;item=d;current=meta;baseline=d.versions?.[0];
  host?.onVersion?.(current.info);
  selectionHint='';pending=choice=null;dirty=!!article?.dirty;serial=0;if(!article)$('request').value='';tell('正在排版…');sync();
  const labels=wordLabels(zhCN);
  const actions=React.createRef();
  root.render(<EditorView key={id} article={!!article} document={bytes} fonts={catalog.resolve} fontShaping={{maxFontBytes:24*1024**2}} mode="edit" title={d.title}
    ribbon={{article,tell,fail,exportCopy,proof:()=>$('preview').click(),exportPDF,layoutCheck,actions}}
    navigation={{defaultOpen:!!article && codec.hasOutline && window.innerWidth>900, paneWidth:230}}
    contextMenu={wordContextMenu(!!article,actions)}
    i18n={article?{...labels,contextMenu:{...labels.contextMenu,ariaLabel:'正文编辑菜单'},navigation:{...labels.navigation,title:'文档大纲',ariaLabel:'文档大纲',
      openTitle:'文档大纲',openAriaLabel:'打开文档大纲',closeAriaLabel:'收起文档大纲',closeTitle:'收起文档大纲'}}:labels} locale="zh-CN" menu={false} onSave={save} onOpen={pick}
    onReady={editor=>{
      if(id!==epoch)return;
      ed=editor;openedRevision=savedRevision=editor.getDocumentHandle().revision;ready=true;
      proofing=attachProofing(ed,{api,json,prefix,mime,source:proofBytes,automatic,button:$('word-layout'),show:()=>$('preview').click()});
      releaseFonts=catalog.attach(ed,$('mount'),fail);
      releaseZoom=attachArticleZoom(ed,$('mount'),$('article-zoom'));
      releaseQuick=attachQuickFormat(ed, article?null:()=>{showAssistant(true);$('request').focus()});
      if(article){
        $('image-note').hidden=!codec.placeholders;
        ed.focus();
      }
      releasePaper=attachPaperTools(ed);
      releaseShortcuts=attachWordShortcuts(ed,$('mount'),host);
      if(!article){
        ed.on('selectionChange',()=>{
          if(id===epoch)selection();
        });
      }
      sync();tell();
    }}
    onChange={change=>{
      if(!ready||epoch!==id||change.revision<=savedRevision)return;
      serial++;dirty=true;
      if(!pending&&!busy){
        choice=null;
        if(article)tell();
      }
      sync();
    }}
    onError={e=>{if(id===epoch)fail(e)}}/>);
}

function closeMenu(){
  $('shelf').hidden=true;
  if($('office').hasAttribute('aria-expanded'))$('office').setAttribute('aria-expanded','false');
  $('ver').setAttribute('aria-expanded','false');
}
function menu(list,kind){
  const box=$('shelf');
  const versions=kind==='versions',office=kind==='office';
  box.classList.toggle('office',office);
  if(office){
    $('office').setAttribute('aria-expanded','true');
    box.style.setProperty('--office-right',innerWidth-$('office').getBoundingClientRect().right+'px');
  }
  box.style.setProperty('--bar-height',document.querySelector('header').offsetHeight+'px');
  box.classList.toggle('versions',versions);
  $('ver').setAttribute('aria-expanded',String(versions));
  if(versions)box.style.setProperty('--version-left',$('ver').getBoundingClientRect().left+'px');
  box.replaceChildren();
  for(const [title,click] of list){
    const b=document.createElement('button');b.textContent=title;
    b.onclick=()=>{closeMenu();if(!busy)click()};
    box.append(b);
  }
  box.hidden=false;
  box.firstElementChild?.focus();
}
function guard(go,closing=false){
  if(!hasEdits()&&!pending&&!(closing&&transient)) return go();
  if(article){
    menu([['继续编辑',()=>ed?.focus()],['放弃未保存的修改并关闭',go]]);
    return;
  }
  menu([['继续编辑',()=>{}],[closing?'放弃未导出的改稿和建议并关闭':'放弃未保存的修改和建议并切换',go]]);
}
function pick(){
  if(STELLA_EMBEDDED||busy)return;
  menu([['＋　打开其他 DOCX 副本',()=>$('file').click()],
    ...docs.map(d=>[d.title,()=>guard(()=>locked('load',()=>openDoc(d)))])]);
}
$('pick').onclick=pick;
$('file').onchange=()=>{
  const f=$('file').files[0];$('file').value='';if(!f||STELLA_EMBEDDED)return;
  guard(()=>locked('load',async()=>{
    if(f.size>32*1024**2||!f.name.toLowerCase().endsWith('.docx'))throw Error('请选择 32 MiB 以内的 DOCX。');
    const d=await json('/import',f,{'X-Title':encodeURIComponent(f.name.slice(0,-5))});
    docs.push(d);await openDoc(d);
  }));
};
$('ver').onclick=()=>{
  if($('ver').getAttribute('aria-expanded')==='true')return closeMenu();
  return locked('menu',async()=>{
  const d=STELLA_EMBEDDED?item:(await json('/catalog')).docs.find(r=>r.id===item.id);
  if(!d) throw Error('未找到原副本。');
  const rows=STELLA_EMBEDDED?await host.versions():d.versions;
  if(!rows.length)throw Error('未找到可用版本。');
  menu(rows.map(row=>[(row.v===current.v?'✓　':'')+(row.label||label(row.v))+'　'+(row.time||''),
    ()=>guard(()=>locked('load',()=>openDoc(d,row)))]),'versions');
  });
};
document.addEventListener('pointerdown',e=>{if(!e.target.closest('#shelf,#ver,#pick,#office'))closeMenu()});
window.addEventListener('resize',()=>{if($('shelf').classList.contains('office'))closeMenu()});
document.addEventListener('keydown',async e=>{
  if(e.key==='Escape'){
    if(proof) hidePreview();
    else if(!$('shelf').hidden){
      if($('shelf').classList.contains('versions'))$('ver').focus();
      if($('shelf').classList.contains('office'))($('office').offsetWidth?$('office'):$('article-more')).focus();
      else if(article)$('close').focus();
      closeMenu();
    }else if(!article&&$('assistant-pane').contains(e.target)){
      $('fold').click();
    }
  }
  if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='s'){
    e.preventDefault();e.stopPropagation();
    if(!ready||busy||proof||e.isComposing||e.repeat)return;
    const input=document.activeElement;
    const size=input?.matches('.stella-size input');
    const resume=size||input?.isContentEditable;
    if(size){
      if(input.getAttribute('aria-invalid')==='true')return;
      // Blur commits the typed size before save() captures the DOCX bytes.
      input.blur();
    }
    await save();
    // The busy state makes the editor inert and clears keyboard focus.
    // Do not take focus back from a control the user has since selected.
    if(ready&&!busy&&document.hasFocus()&&document.activeElement===document.body){
      if(resume)ed.focus();
      else if(input===$('article-title'))input.focus();
    }
  }
},true);
function save(continueRevision=false){
  if(!ready||busy||proof)return;
  if(pending){showAssistant(true);return tell('请先采纳建议或保留原文，再保存或切换。',true)}
  const needsSave=!host?.taskDraft||host.temporary||hasEdits();
  if(!needsSave&&!continueRevision)return tell('当前版本已保存。');
  return locked(needsSave?'save':'continue',async()=>{
    if(needsSave)await saveCurrent();
    if(!continueRevision||dirty)return;
    busy='continue';sync();
    tell('正在打开续改要求…');
    try{
      await host.continueRevision(current);
      tell();
    }catch(error){
      tell('当前版本已保存。'+(error.message||'未能打开续改要求，请重试。'),true);
    }
  });
}
async function saveCurrent(){
  tell(article?'':'正在保存副本…');
  // save() flushes pending input before returning its snapshot promise.
  // Capture the revision after that flush, before yielding to other edits.
  const snapshot=host?.taskDraft&&!hasEdits()?null:ed.save();
  const stamp=ed.getDocumentHandle().revision;
  const serialized=snapshot?new Uint8Array(await snapshot):null;
  const bytes=serialized&&stamp===openedRevision?openedBytes:serialized;
  if(article){
    const data=await codec.read(bytes);
    const title=$('article-title').value.trim()||'未命名知识';
    const saved=await article.save({...data,title,package:encodeDocx(bytes)});
    $('article-title').value=$('article-title').title=saved;
    savedRevision=stamp;
    dirty=stamp!==ed.getDocumentHandle().revision;
    tell(dirty?'保存期间有新修改，请再保存一次。':'');
    return;
  }
  if(STELLA_EMBEDDED){
    current=await host.save(bytes,current,bytes?await digest(bytes):current.hash);
    host.onVersion?.(current.info);
    storageLabels();
    transient||=host.temporary;
  }else{
    const d=await json('/save/'+item.id,bytes,{'X-Base':baseline.v,'X-Base-Stamp':baseline.stamp});
    docs=docs.map(x=>x.id===d.id?d:x);item=d;baseline=d.versions[0];
    current={v:baseline.v,label:label(baseline.v)};
  }
  savedRevision=stamp;
  dirty=stamp!==ed.getDocumentHandle().revision;
  tell(dirty?'保存期间有新修改，请再保存一次。':host?.temporary?'已暂存在本窗口，关闭前请导出 DOCX。':
    host?.local?'已保存到本机文稿 · '+current.label:'已另存为'+current.label+'，先前版本保留。');
}
$('save').onclick=()=>save();
$('continue').onclick=()=>save(true);
function download(blob,ext){
  const a=document.createElement('a');
  a.href=URL.createObjectURL(blob);a.download=(article&&$('article-title').value.trim()||item.title)+'-编辑副本.'+ext;
  document.body.append(a);a.click();a.remove();
  setTimeout(()=>URL.revokeObjectURL(a.href),60000);
}
async function documentBytes(){
  const snapshot=ed.save(),stamp=ed.getDocumentHandle().revision;
  const bytes=new Uint8Array(await snapshot);
  return stamp===openedRevision?openedBytes:bytes;
}
function exportCopy(include=true){
  return locked('export',async()=>{
    const notes=include&&article?await article.notes():[];
    const {bytes,detached}=exportDocument(await documentBytes(),notes,include);
    download(new Blob([bytes],{type:mime}),'docx');
    tell(detached?detached+' 条笔记未定位，已保留引文附在文首。':include?'已请求导出 DOCX，请核对下载结果。':'已请求导出无批注副本，保留修订和原稿。');
  });
}
$('download').onclick=()=>exportCopy(true);


if(!article)bindRevisionPanel();
function bindRevisionPanel(){
  $('request').oninput=sync;
  $('take').onclick=()=>selection(true);
  for(const id of choices) $(id).onclick=()=>{agent=id;sync()};
  for(const b of chips) b.onclick=()=>{
    $('request').value=b.textContent+'，保持原意、事实、数字、编号及引文不变，不补充新事实。';
    sync();
  };
  function redraw(){
    const out=$('diff');out.replaceChildren();
    const before=pending.original,after=$('revision').value;
    const alerts=[];
    function compareTokens(pattern,label){
      const a=before.match(pattern)||[],b=after.match(pattern)||[];
      if(JSON.stringify(a)===JSON.stringify(b))return;
      alerts.push(JSON.stringify(a.sort())===JSON.stringify(b.sort())
        ?label+'的出现顺序有调整，请核对对应关系':label+'有增删或替换');
    }
    compareTokens(/[0-9０-９]+(?:[,.，．][0-9０-９]+)*[%％]?/g,'数字或编号');
    compareTokens(/“[^”]*”|《[^》]*》|「[^」]*」/g,'引文或文件名');
    if(before.length>=60&&after.length<before.length/2) alerts.push('篇幅缩短过半，请核对有无遗漏');
    $('review-note').hidden=!alerts.length;
    $('review-note').textContent=alerts.join('。');
    const changes=diffChars(before,after,{maxEditLength:2500,timeout:100})||
      [{removed:true,value:pending.original},{added:true,value:$('revision').value}];
    for(const c of changes){
      const el=document.createElement(c.added?'ins':c.removed?'del':'span');
      el.textContent=c.value;out.append(el);
    }
  }
  $('revision').oninput=redraw;
  $('rewrite').onclick=()=>locked('ai',async()=>{
    const target=choice;if(!target)return;
    if(!valid(target))throw Error('文书已改变，请重新选择。');
    tell('正在请 '+names[agent]+' 修改选段，可继续浏览文书。');
    const body={text:target.original,instruction:$('request').value.trim()};
    if(STELLA_EMBEDDED)body.agent=agent;
    const r=await json((STELLA_EMBEDDED?prefix:'')+'/rewrite',JSON.stringify(body),{'Content-Type':'application/json'});
    pending=target;$('revision').value=r.text;redraw();
    if(!valid(target))tell('修改期间文书已变化，请核对建议并重新选择。',true);
    else tell(r.text===target.original?names[agent]+' 保留了原文。':'建议尚未写入。请核对事实、引文和结论后再采纳。');
  });
  function dismiss(){
    pending=choice=null;$('revision').value='';$('diff').replaceChildren();sync();tell('已保留原文。');
  }
  $('refuse').onclick=dismiss;
  $('apply').onclick=()=>{
    const t=pending,value=$('revision').value;
    if(!t||busy)return;
    if(value.length>24000||!single(value))return tell('请保留 1 至 24000 字的单段纯文本。',true);
    if(value===t.original)return dismiss();
    if(!valid(t))return tell('底稿已改变，未覆盖手改。请保留原文后重新选择。',true);
    const r=ed.exec({type:'replaceAcceptedText',
      match:{blockId:t.blockId,start:t.start,length:t.length,expectedText:t.original},text:value});
    if(!r.ok)return tell('选段已变化或受保护，未写入。',true);
    dirty=true;dismiss();tell('已采纳，可撤销。'+(host?.temporary?$('retention').textContent+'。':'另存新版后保留修改。'));
  };
}
async function proofBytes(){
  const doc=await documentBytes();
  return article?articleProof(new Uint8Array(doc)):doc;
}
function exportPDF(){
  return locked('export', async()=>{
    tell('正在生成 PDF…');
    const result=await proofing.request();
    download(result.pdf,'pdf');
    tell('已请求导出 '+result.engine+' 排版的 PDF。'+(result.fontWarning||''),!!result.fontWarning);
  });
}
function layoutCheck(){
  return locked('check',async()=>{
    tell('正在核对当前版本…');
    const result=await proofing.request();
    const status=$('word-layout');
    if(!result.layout)return tell('仅生成了 '+result.engine+' 预览，未完成逐行核对。',true);
    tell(status.textContent,status.hasAttribute('data-warning'));
  });
}
async function showPage(number){
  const state=proof;
  if(!state||state.loading)return;
  if(!Number.isInteger(number)||number<1||number>state.pages){
    $('number').value=state.page;
    return;
  }
  state.loading=true;
  $('prev').disabled=$('next').disabled=$('number').disabled=true;
  $('sheet').hidden=true;
  $('progress').textContent='正在排版第 '+number+' 页…';
  try{
    const row=state.cache.get(number)||await json(prefix+'/page/'+number,await state.pdf.arrayBuffer(),{
      'Content-Type':'application/pdf','X-Preview-Ticket':state.ticket
    });
    if(state!==proof)return;
    state.page=number;
    state.pages=row.pages;
    state.cache.set(number,row);
    if(state.cache.size>3)state.cache.delete(state.cache.keys().next().value);
    $('number').value=number;
    $('pages').textContent=row.pages;
    $('sheet').src='data:image/jpeg;base64,'+row.image_jpeg;
    $('sheet').alt='定稿预览第 '+number+' 页，共 '+row.pages+' 页';
    $('sheet').hidden=false;
    $('progress').textContent='';
    $('paper').scrollTo(0,0);
  }catch(e){
    if(state===proof){
      $('number').value=state.page;
      $('progress').textContent=e.message+' 可导出 PDF 核对。';
    }
  }finally{
    if(state===proof){
      state.loading=false;
      $('prev').disabled=state.page<=1;
      $('next').disabled=state.page>=state.pages;
      $('number').disabled=false;
    }
  }
}
$('preview').onclick=()=>locked('preview',async()=>{
  tell(article?'正在用本机排版软件生成 PDF…':'正在用本机排版软件生成 PDF，未采纳的建议不会写入。');
  const result=await proofing.request();
  proof={...result,page:1,pages:1,cache:new Map()};
  $('engine').textContent=result.engine+' 后台预览 · '+(result.fontWarning?result.fontWarning+'，请用桌面版复核':'分页可能与桌面版不同');
  $('proof').hidden=false;
  $('paper-tools').inert=true;
  $('word-ribbon').inert=true;
  document.querySelector('.studio').inert=true;
  document.querySelector('header').inert=true;
  $('back').focus();tell();
  showPage(1);
});
function hidePreview(){
  if(!proof)return;
  proof.cache.clear();proof=null;
  $('sheet').removeAttribute('src');$('sheet').classList.remove('large');
  $('zoom').textContent='放大';
  $('number').value='1';$('pages').textContent='';
  $('proof').hidden=true;
  $('paper-tools').inert=false;
  document.querySelector('.studio').inert=false;
  document.querySelector('header').inert=false;
  sync();($('preview').getClientRects().length?$('preview'):$('article-more')).focus();
}
$('prev').onclick=()=>showPage(proof.page-1);
$('next').onclick=()=>showPage(proof.page+1);
$('number').onkeydown=e=>{if(e.key==='Enter')showPage(Number(e.target.value))};
$('zoom').onclick=()=>{$('zoom').textContent=$('sheet').classList.toggle('large')?'适应宽度':'放大'};
$('pdf').onclick=()=>download(proof.pdf,'pdf');
$('back').onclick=hidePreview;
function setupOffice(available){
  const button=$('office');
  const names={word:'Microsoft Word',wps:'WPS'};
  const apps=Object.keys(names).filter(id=>available.includes(id));
  if(!apps.length){
    $('download').title='导出后可用 Microsoft Word 或 WPS 核对';
    return;
  }
  const open=id=>locked('office',async()=>{
    tell('正在用 '+names[id]+' 打开只读核对副本…');
    await api(prefix+'/'+id,await proofBytes(),{'Content-Type':mime});
    tell('已请求 '+names[id]+' 打开只读副本，30 分钟后尝试清理，占用时自动重试。请回到 Stella 修改。');
  });
  button.hidden=false;
  button.title='用 '+apps.map(id=>names[id]).join(' 或 ')+' 打开只读核对副本，30 分钟后尝试清理';
  if(apps.length===1){
    button.querySelector('span').textContent=apps[0]==='word'?'用 Word 核对':'用 WPS 核对';
    button.onclick=()=>{closeMenu();open(apps[0])};
  }else{
    button.setAttribute('aria-controls','shelf');
    button.setAttribute('aria-expanded','false');
    button.onclick=()=>{
      if(button.getAttribute('aria-expanded')==='true')return closeMenu();
      menu(apps.map(id=>['用 '+names[id]+' 核对',()=>open(id)]),'office');
    };
  }
}
function exit(){
  window.onbeforeunload=null;
  proofing?.close();
  releaseQuick?.();
  releaseFonts?.();
  releaseZoom?.();
  releasePaper?.();
  releaseShortcuts?.();
  ++epoch;ready=false;ed=null;root.unmount();host.close();
}
$('close').onclick=()=>guard(()=>exit(),true);
window.onbeforeunload=e=>{if(hasEdits()||pending||transient||busy){e.preventDefault();e.returnValue=''}};
locked('load',async()=>{
  if(STELLA_EMBEDDED){
    const [faces,agents]=await Promise.all([
      api(prefix+'/fonts').then(res=>{
        automatic=res.headers.get('X-Stella-Layout')==='wps';
        return res.json();
      }).catch(()=>({fonts:[]})),
      article?{}:json('/api/ai-task-center/recognition').catch(()=>({}))
    ]);
    fonts=faces.fonts;available=agents;
    setupOffice(faces.office_apps??[]);
    await openDoc({title:host.title});
  }else{
    const catalog=await json('/catalog');
    ({docs,fonts,agents:available}=catalog);
    if(docs.length)await openDoc(docs[0]);
    else tell(catalog.skipped?'未能读取部分副本，请打开完整 DOCX。':'请打开一份 DOCX。');
  }
});

}
