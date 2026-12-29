import React from 'react';
import {reviewModules} from './tracked-edits.js';
import {attachProofing} from './layout-check.js';
import {downloadCopy,printSnapshot} from './file-output.js';
import './layout-check.css';
import {exportDocument} from './word-package.js';
import {articleDocument,articleProof,encodeDocx} from './article-document.js';
import {attachQuickFormat} from './quick-format.js';
import {wordContextMenu} from './article-context-menu.jsx';
import {attachWordShortcuts,wordLabels} from './word-shortcuts.js';
import {attachArticleZoom} from './article-zoom.js';
import {captureEditorView,restoreEditorView} from './reload-view.js';
import {createRoot} from 'react-dom/client';
import {EditorView,attachPaperTools} from './editor-chrome.jsx';
import zhCN from '@docx-editor.dev/i18n/zh-CN';
import '@docx-editor.dev/core/styles/editor.css';
import {diffChars} from 'diff';
import {unzipSync} from 'fflate';
import {localFonts} from './local-fonts.js';
import {digest,paperOutput,renderPaper} from './paper.jsx';
import './local-fonts.css';
import './zoom-controls.css';

const $ = id=>document.getElementById(id);
const host = STELLA_EMBEDDED ? window.frameElement?.stellaDocument : null;
if(STELLA_EMBEDDED&&location.origin==='https://stella.invalid'&&window.stellaPaperHost?.paper){
  renderPaper(window.stellaPaperHost).catch(()=>{window.stellaPaperHost.paperResult={error:true}});
}else if(STELLA_EMBEDDED&&!host){
  $('status').textContent='请从 Stella 的起草文书页面打开编辑器。';
  document.querySelector('.tools').hidden=true;
  document.querySelector('.studio').hidden=true;
  document.querySelector('.work').append($('status'));
} else {
  start();
}

// The header and the React ribbon share one hint. Never wait for the OS title
// timer or take focus away from the current text selection.
function attachToolbarHint(){
  const hint=document.createElement('div');
  hint.className='wr-toolbar-hint';
  hint.setAttribute('role','tooltip');
  hint.hidden=true;
  document.querySelector('.work').append(hint);
  const controller=new AbortController();
  const options={capture:true,signal:controller.signal};
  // Hovering does not move keyboard focus from the host into this frame.
  const hostDocument=window.frameElement?.ownerDocument;
  let active;
  function hide(){
    if(!active)return;
    hostDocument?.removeEventListener('keydown',hide,true);
    active.removeEventListener('pointerleave',hide);
    active=null;
    hint.hidden=true;
  }
  function show(e){
    if(e.pointerType==='touch'||e.buttons)return;
    const button=e.target.closest('header.bar button,.wr-quick>button,.wr-extra>button');
    if(!button||button===active||button.contains(e.relatedTarget))return;
    hide();
    const text=button.getAttribute('aria-description')||button.getAttribute('aria-label');
    if(!text)return;
    active=button;
    hostDocument?.addEventListener('keydown',hide,true);
    button.addEventListener('pointerleave',hide);
    const rect=button.getBoundingClientRect();
    hint.textContent=text;
    hint.hidden=false;
    const width=hint.offsetWidth;
    hint.style.left=Math.max(8,Math.min(rect.left+(rect.width-width)/2,innerWidth-width-8))+'px';
    hint.style.top=(rect.bottom+6)+'px';
  }
  for(const bar of [document.querySelector('header.bar'),$('word-ribbon')])
    bar.addEventListener('pointerover',show,options);
  for(const type of ['pointerdown','pointercancel','keydown','visibilitychange'])
    document.addEventListener(type,hide,options);
  for(const type of ['blur','resize','pagehide'])window.addEventListener(type,hide,{signal:controller.signal});
  return ()=>{hide();controller.abort();hint.remove()};
}

function start(){
const article=host?.article;
const releaseHint=attachToolbarHint();
let releaseRestore;
let paper,proofing,automatic=false,openedBytes,openedHandle,codec,releaseQuick,releaseFonts,releaseZoom,releasePaper,releaseShortcuts;
const mime = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document';
const prefix = '/api/document-editor';
const root = createRoot($('mount'));
const layoutPanel=document.createElement('section');
layoutPanel.id='layout-report';
layoutPanel.hidden=true;
layoutPanel.setAttribute('aria-label','排版核对结果');
$('paper-tools').before(layoutPanel);
const reportRoot=createRoot(layoutPanel);
const layoutButton=$('word-layout');
layoutButton.setAttribute('aria-controls',layoutPanel.id);
layoutButton.setAttribute('aria-expanded','false');
const actions=React.createRef();
const review=()=>actions.current?.review?.();
const unsavedReview=()=>review()?.dirty||review()?.pending;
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
  host.hasChanges=()=>!!(hasEdits()||unsavedReview()||pending||busy||proof||transient);
  host.canReload=()=>{
    if(!ready||busy)return !host.hasChanges();
    try{ed.surface?.flushPendingInput()}catch(e){fail(e);return false}
    return !host.hasChanges();
  };
  host.reloadState=()=>ready&&!host.hasChanges()?{
    articleId:article?.id, task:host.reloadReference?.(current.info),
    position:captureEditorView(ed,$('mount'),actions.current?.beforeOriginal?.())
  }:null;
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
  $('save').setAttribute('aria-description',(temporary?(draft?'保存到本机文稿':'仅暂存在本窗口'):'保留原稿，另存新版')
    +'（'+(/Mac/.test(navigator.platform)?'⌘ S':'Ctrl + S')+'）');
  $('retention').title=temporary
    ?draft?'保存后可在本机文稿中继续编辑。':'临时副本仅保留在本窗口，最多 10 版、合计 64 MiB。关闭前请导出 DOCX。'
    :host?'新版本将保存到'+(host.local?'本机文稿':'本案')+'。定稿前请核对分页和签章位置。'
    :'副本保存在本机，关闭前请另存新版。';
  $('retention').textContent=temporary
    ?draft?'关闭前请保存到本机':'关闭前请导出 DOCX'
    :'PDF 沿用编辑稿版式，DOCX 请另行核对';
  $('dirty').title=temporary?$('retention').title:'另存新版后仍保留原稿。';
  if(host?.continueRevision && ownerName){
    $('continue-label').textContent='交给 '+ownerName+' 续改';
    $('continue').setAttribute('aria-label',$('continue-label').textContent);
    $('continue').setAttribute('aria-description',(temporary?'先保存到本机':'有修改时先另存新版')+'，再填写续改要求。确认后才会发送给 '+ownerName+'。');
    $('continue').hidden=false;
  }
}

if(article){
  document.title='Stella · 文章编辑';
  document.body.classList.add('article-mode');
  $('paper-tools').hidden=false;
  const title=$('article-title');
  title.hidden=false;
  title.value=title.title=article.title;
  title.oninput=()=>{title.title=title.value;if(!dirty){dirty=true;sync()}};
  $('save').textContent='保存文章';
  $('save').setAttribute('aria-description','保存文章（'+(/Mac/.test(navigator.platform)?'⌘ S':'Ctrl + S')+'）');
  $('mount').setAttribute('aria-description','选中文字可快捷标记。');
  $('image-note').setAttribute('aria-label','图片占位说明');
  $('retention').hidden=true;
  $('retention').textContent='部分图片在 Word 编辑、预览和导出副本中显示为占位图。保存文章时保留原图。';
  $('image-note').after($('retention'));
  document.querySelector('.studio').before($('status'));
  document.querySelector('.assist').remove();
}else{
  $('filename').hidden=$('ver').hidden=$('assistant').hidden=$('paper-tools').hidden=false;
  $('filename').textContent=$('filename').title=host?.title||'文书编辑';
  if(host?.toggleTheme){
    $('switch-mode').onclick=host.toggleTheme;
    $('switch-mode').hidden=false;
  }
  storageLabels();
  $('assistant').setAttribute('aria-description','请 AI 改写选段');
  $('assistant').onclick=()=>showAssistant($('assistant-pane').hidden);
  $('fold').onclick=()=>{showAssistant(false);ed?.focus()};
}
$('article-more').hidden=false;
for(const button of article?[$('image-note'),$('article-more')]:[$('article-more')]){
  const panel=$(button.getAttribute('aria-controls'));
  const isNote=panel.id==='retention';
  const expanded=()=>button.getAttribute('aria-expanded')==='true';
  const toggle=open=>{
    button.setAttribute('aria-expanded',String(open));
    if(isNote)panel.hidden=!open;
    if(open){
      const rect=button.getBoundingClientRect();
      panel.style.setProperty('--trigger-x',rect.left+rect.width/2+'px');
    }
  };
  const outside=e=>!button.contains(e.target)&&!panel.contains(e.target);
  button.onclick=()=>toggle(!expanded());
  document.addEventListener('pointerdown',e=>{if(expanded()&&outside(e))toggle(false)});
  document.addEventListener('focusin',e=>{if(expanded()&&outside(e))toggle(false)});
  window.addEventListener('resize',()=>toggle(false));
  if(!isNote)panel.addEventListener('click',e=>{if(e.target.closest('button'))toggle(false)});
  document.addEventListener('keydown',e=>{
    if(e.isComposing||e.keyCode===229||e.defaultPrevented)return;
    if(e.key==='Escape'&&expanded()){
      e.preventDefault();
      toggle(false);
      button.focus();
    }else if(!isNote&&button.offsetWidth&&!outside(e)&&['ArrowDown','ArrowUp'].includes(e.key)){
      e.preventDefault();
      if(!expanded())toggle(true);
      const items=[...panel.querySelectorAll('button:enabled:not([hidden])')];
      const index=items.indexOf(document.activeElement);
      const next=e.key==='ArrowDown'?index+1:(index<0?items.length:index)-1;
      if(items.length)items[(next+items.length)%items.length].focus();
    }
  },true);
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
    // Only a rejected signed PDF invalidates the preview. A cancelled print,
    // transport error or unrelated access denial must leave it available.
    if(res.status===403 && extra['X-Preview-Ticket'] && /预览/.test(info?.detail)){
      paper?.expire(data);
      proofing?.expire(data);
      throw Error(proof?.pdf===data
        ?'预览凭证已失效，请返回编辑器，重新打开定稿预览或打印。'
        :'预览凭证已失效，请重新预览或打印。');
    }
    throw Error(info?.detail||info?.error||'未能读取文书，请重新打开。');
  }
  return res;
}
const json=async(...args)=>(await api(...args)).json();
let noticeTimer;
function tell(s='',err=false,brief=false){
  const status=$('status');
  clearTimeout(noticeTimer);
  if(status.textContent!==s)status.textContent=s;
  status.classList.toggle('err',err);
  status.classList.toggle('brief',brief);
  if(brief)noticeTimer=setTimeout(()=>tell(),3200);
}
const fail=e=>tell(e.message||String(e),true);

function setInert(element,value){
  if(element&&element.inert!==value)element.inert=value;
}
function sync(){
  for(const id of ['pick','ver','download','save','continue','preview','office']){
    $(id).disabled=!!busy||(!ready&&id!=='pick');
  }
  $('close').disabled=!!busy&&busy!=='load';
  const disabled=!!proof||!!busy||!ready;
  setInert($('word-ribbon'),disabled);
  setInert($('mount'),!!proof||!!busy&&busy!=='ai');
  setInert(document.querySelector('.wr-rail'),$('mount').inert);
  setInert($('article-zoom'),disabled);
  setInert(layoutPanel,disabled);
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
  syncSelection();
  $('rewrite').textContent=busy==='ai'?'正在修改…':'提交给 '+names[agent];
  $('privacy').textContent=available[agent]
    ?'仅在提交后发送上方原文和修改要求。'+names[agent]+' 可能使用云端模型。'
    :'请先在 AI 扩展任务中心连接 '+names[agent]+'。手动编辑和导出不受影响。';
  $('entry').hidden=!!pending;$('review').hidden=!pending;
  if(current){
    if($('filename').textContent!==item.title)$('filename').textContent=$('filename').title=item.title;
    $('version').textContent=current.label;
  }
  $('dirty').classList.toggle('unsaved',dirty);
  const state=busy==='save'?'保存中…':dirty?'未保存':!ready?'':host?.temporary?'临时副本':'已保存';
  if($('dirty').textContent!==state)$('dirty').textContent=state;
}
function syncSelection(){
  const disabled=!ready||!!busy||!choice||!$('request').value.trim()||!available[agent];
  if($('rewrite').disabled!==disabled)$('rewrite').disabled=disabled;
  const text=(pending||choice)?.original||selectionHint||'选中要修改的文字，或将光标放在段内，点击「选用当前段落」。';
  if($('source').textContent!==text)$('source').textContent=text;
  $('source').classList.toggle('empty',!(pending||choice));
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
    return parts.has('word/comments.xml');
  }catch{throw Error('请使用未加密且完整的普通 DOCX，移除宏或嵌入对象后再试。')}
}

const single=text=>text.trim()&&!/[\u0000-\u0008\u000a-\u001f\u0085\u2028\u2029\ufffc\ufffe\uffff]/.test(text);
function selection(whole=false){
  if(!ready||busy||pending||proof) return;
  const s=ed.getSelectionRange();
  choice=null;selectionHint='';
  if(s&&s.head.blockId===s.anchor.blockId&&(whole||s.head.offset!==s.anchor.offset)){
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
  syncSelection();
}
function valid(target){
  const p=ed?.getParagraphText(target.blockId);
  return epoch===target.epoch&&serial===target.serial&&p?.text===target.para&&p.acceptedText===target.para;
}
const label=v=>v==='v0000'?'原始副本':'版本 '+Number(v.slice(1));
async function openDoc(d,version){
  closeMenu();
  const start=serial,session=epoch;
  tell('正在读取文书和本机字体…');
  let data;
  if(article){
    codec=await articleDocument(article);
    data={bytes:codec.bytes,label:'知识库文章'};
  }else if(STELLA_EMBEDDED){
    data=await host.read(version);
    // The host hands off its own read buffer (including copies for history).
    // Rebind a cross-frame byte view without duplicating the DOCX.
    const raw=data.bytes;
    data.bytes=ArrayBuffer.isView(raw)?new Uint8Array(raw.buffer,raw.byteOffset,raw.byteLength):new Uint8Array(raw);
  }else{
    const v=version?.v||d.versions[0].v;
    const res=await api('/doc/'+d.id+'/'+v);
    const stamp=res.headers.get('X-Version-Stamp');
    if(stamp!==d.versions.find(row=>row.v===v)?.stamp) throw Error('版本已变化，请刷新版本列表。');
    data={v,label:label(v),bytes:new Uint8Array(await res.arrayBuffer())};
  }
  if(epoch!==session)return;
  const {bytes,...meta}=data;
  const hasComments=validatePackage(bytes);
  const catalog=localFonts(fonts,i=>api((STELLA_EMBEDDED?prefix+'/fonts/':'/font/')+i),digest,!!article);
  if(serial!==start) throw Error('读取时文书出现新修改，已停止切换。');
  openedBytes=bytes;
  const id=++epoch;
  releaseRestore?.();
  paper?.close();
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
  root.render(<EditorView key={id} article={!!article} document={bytes} fonts={catalog.resolve} fontShaping={{maxFontBytes:24*1024**2}} mode="edit" reviewDisplayMode="proposed" author="Stella" modules={reviewModules} title={d.title}
    ribbon={{article,hasComments,tell,fail,exportCopy,proof:()=>$('preview').click(),exportPDF,printDocument,layoutCheck,actions}}
    navigation={{defaultOpen:!!article && codec.hasOutline && window.innerWidth>900, paneWidth:230}}
    contextMenu={wordContextMenu(!!article,actions)}
    i18n={article?{...labels,contextMenu:{...labels.contextMenu,ariaLabel:'正文编辑菜单'},navigation:{...labels.navigation,title:'文档大纲',ariaLabel:'文档大纲',
      openTitle:'文档大纲',openAriaLabel:'打开文档大纲',closeAriaLabel:'收起文档大纲',closeTitle:'收起文档大纲'}}:labels} locale="zh-CN" menu={false} onSave={save} onOpen={pick}
    onReady={editor=>{
      if(id!==epoch)return;
      ed=editor;openedHandle=editor.getDocumentHandle();savedRevision=openedHandle.revision;ready=true;
      // The composed editor defaults to editing. Respect a source document
      // that requests tracking, without changing the original settings part.
      const settings=editor.surface.session.trackingSettings();
      const restored=host?.reloadPosition;
      if(host)delete host.reloadPosition;
      if(settings.restrictedToTrackedChanges||(typeof restored?.tracking==='boolean'?restored.tracking:settings.trackRevisions)){
        const enabled=editor.exec({type:'setEditingMode',mode:'suggesting'});
        if(enabled.ok)editor.exec({type:'setReviewDisplayMode',mode:'all-markup'});
      }
      // A document can contain pending deletions with recording switched off.
      // Show them without changing the document's tracking setting.
      else if(!restored?.display&&editor.surface.session.reviewItems().some(item=>
        item.kind==='revision'&&['delete','replace'].includes(item.revisionKind))){
        editor.exec({type:'setReviewDisplayMode',mode:'all-markup'});
      }
      if(['all-markup','simple-markup','proposed'].includes(restored?.display)){
        editor.exec({type:'setReviewDisplayMode',mode:restored.display});
      }
      paper=paperOutput(ed,{article,source:proofBytes,api,prefix,mime,catalog});
      proofing=attachProofing(ed,{api,json,prefix,mime,source:proofBytes,automatic,button:layoutButton,
        show:()=>layoutPanel.hidden?layoutCheck():hideReport(),
        onReport:report=>{if(!layoutPanel.hidden)report?showReport(report):hideReport()}});
      releaseRestore=restoreEditorView(ed,$('mount'),restored);
      releaseFonts=catalog.attach(ed,$('mount'),fail);
      releaseZoom=attachArticleZoom(ed,$('mount'),$('article-zoom'));
      releaseQuick=attachQuickFormat(ed, article?null:()=>{showAssistant(true);$('request').focus()});
      if(article){
        $('image-note').hidden=!codec.placeholders;
        ed.focus();
      }
      releasePaper=attachPaperTools(ed);
      releaseShortcuts=attachWordShortcuts(ed,$('mount'),host,actions);
      if(!article){
        ed.on('selectionChange',()=>{
          if(id===epoch&&!$('assistant-pane').hidden)selection();
        });
      }
      sync();tell();
    }}
    onChange={change=>{
      if(!ready||epoch!==id||change.revision<=savedRevision)return;
      const wasDirty=dirty;
      serial++;dirty=true;
      if(!pending&&!busy){
        if(choice){
          choice=null;
          if(wasDirty&&!article)syncSelection();
        }
        if(article||$('status').classList.contains('brief'))tell();
      }
      if(!wasDirty)sync();
    }}
    onError={e=>{if(id===epoch)fail(e)}}/>);
}

function closeMenu(){
  $('shelf').hidden=true;
  if($('office').hasAttribute('aria-expanded'))$('office').setAttribute('aria-expanded','false');
  $('ver').setAttribute('aria-expanded','false');
}
function menu(list,kind){
  closeMenu();
  const box=$('shelf');
  const versions=kind==='versions',office=kind==='office';
  box.classList.toggle('office',office);
  if(office){
    $('office').setAttribute('aria-expanded','true');
    const anchor=$('article-more').offsetWidth?$('article-more'):$('office');
    box.style.setProperty('--office-right',innerWidth-anchor.getBoundingClientRect().right+'px');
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
  if(review()?.pending)return tell('正在提交批注或修订，请稍候。');
  if(review()?.dirty)return menu([
    ['继续编辑',()=>document.querySelector('.wr-rail textarea')?.focus()],
    [closing?'放弃所有未保存的修改和批注并关闭':'放弃所有未保存的修改和批注并切换',go]
  ]);
  try{if(ready)ed.surface?.flushPendingInput()}catch(e){return fail(e)}
  if(!hasEdits()&&!pending&&!(closing&&transient)) return go();
  if(article){
    menu([['继续编辑',()=>ed?.focus()],['放弃未保存的修改并关闭',go]]);
    return;
  }
  menu([['继续编辑',()=>ed?.focus()],[closing?'放弃未导出的改稿和建议并关闭':'放弃未保存的修改和建议并切换',go]]);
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
$('shelf').onkeydown=e=>{
  if(e.isComposing||e.metaKey||e.ctrlKey||e.altKey||e.shiftKey)return;
  const items=Array.from(e.currentTarget.children),index=items.indexOf(e.target);
  const next={ArrowDown:index+1,ArrowUp:index-1,Home:0,End:items.length-1}[e.key];
  if(index<0||!Number.isInteger(next))return;
  e.preventDefault();
  items[(next+items.length)%items.length].focus();
};
for(const event of ['pointerdown','focusin']){
  document.addEventListener(event,e=>{
    if(!$('shelf').hidden&&!e.target.closest('#shelf,#ver,#pick,#office'))closeMenu();
  });
}
window.addEventListener('resize',()=>{
  const box=$('shelf');
  if(box.hidden)return;
  if(box.matches('.versions,.office'))closeMenu();
  else box.style.setProperty('--bar-height',document.querySelector('header').offsetHeight+'px');
});
const ribbonInput='.stella-size input,.wr-margins input,.hf-distance input';
// The toolbar and its narrow overflow both dismiss on document pointerdown.
// Keep the draft mounted until the actual save click validates and commits it.
window.addEventListener('pointerdown',e=>{
  if(e.button===0&&e.target.closest('#save,#continue')&&document.activeElement?.matches(ribbonInput)){
    e.preventDefault();
    e.stopPropagation();
  }
},true);
document.addEventListener('keydown',async e=>{
  if(e.isComposing||e.keyCode===229)return;
  if((e.metaKey||e.ctrlKey)&&!e.altKey&&!e.shiftKey&&e.key.toLowerCase()==='p'){
    e.preventDefault();e.stopPropagation();
    if(!ready||busy||e.repeat||document.querySelector('dialog[open],[role=dialog][aria-modal=true]'))return;
    if(!$('shelf').hidden)closeMenu();
    printDocument();
    return;
  }
  if(e.key==='Escape'&&!e.defaultPrevented){
    if(proof){
      e.preventDefault();
      hidePreview();
    }else if(!$('shelf').hidden){
      e.preventDefault();
      if($('shelf').classList.contains('versions'))$('ver').focus();
      else if($('shelf').classList.contains('office'))($('office').offsetWidth?$('office'):$('article-more')).focus();
      else if(!$('close').hidden)$('close').focus();
      closeMenu();
    }else if(!article&&$('assistant-pane').contains(e.target)){
      e.preventDefault();
      $('fold').click();
    }
  }
  if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='s'){
    e.preventDefault();e.stopPropagation();
    // The narrow toolbar's overflow panel also has role=dialog. It is
    // non-modal and contains the same editable font size control.
    if(!ready||busy||proof||e.repeat||document.querySelector('dialog[open],.docx-editor [role=dialog][aria-modal=true]'))return;
    if(!$('shelf').hidden)closeMenu();
    const input=document.activeElement;
    const resume=input?.matches(ribbonInput)||input?.isContentEditable;
    await save();
    // The busy state makes the editor inert and clears keyboard focus.
    // Do not take focus back from a control the user has since selected.
    if(ready&&!busy&&document.hasFocus()&&document.activeElement===document.body){
      if(resume)ed.focus();
      else if(input?.isConnected&&(input===$('article-title')||input.matches('.wf-pane input,.wr-rail textarea')))input.focus({preventScroll:true});
    }
  }
},true);
function save(continueRevision=false){
  if(!ready||busy||proof)return;
  const field=document.activeElement;
  if(field?.matches(ribbonInput)){
    if(field.getAttribute('aria-invalid')==='true'){
      field.select();
      return tell('请修正字号后再保存。',true);
    }
    if(!field.validity.valid){
      const message=field.validity.customError?field.validationMessage:
        field.getAttribute('aria-label')+'应为 '+field.min+' 至 '+field.max+' 厘米，最多保留两位小数。';
      tell(message+' 请修正后再保存。',true);
      field.select();
      return;
    }
    field.blur();
  }
  if(unsavedReview()){
    document.querySelector('.wr-rail textarea')?.focus();
    return tell('请先在侧栏提交或取消批注、修订，再保存文档。',true);
  }
  if(pending){showAssistant(true);return tell('请先采纳建议或保留原文，再保存或切换。',true)}
  // A keyboard save can run in the same frame as the last typed character.
  try{if(host?.taskDraft)ed.surface?.flushPendingInput()}catch(e){return fail(e)}
  const needsSave=!host?.taskDraft||host.temporary||hasEdits();
  if(!needsSave&&!continueRevision)return tell('当前版本已保存。',false,true);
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
function atOpenedDocument(){
  const handle=ed.getDocumentHandle();
  return handle.loadId===openedHandle.loadId&&handle.revision===openedHandle.revision;
}
async function documentSnapshot(){
  if(atOpenedDocument()&&ed.surface?.saveSteps){
    // The surface runs flushPendingInput, form validation and REF updates at
    // saveSteps() call time. ZIP serialization starts on the first next().
    // Only reuse the original package if that preflight committed no edits.
    try{
      ed.surface.saveSteps().return();
      if(atOpenedDocument())return {bytes:openedBytes,stamp:openedHandle.revision};
    }catch(e){
      // The asynchronous save can wait for an active input gesture to finish.
      if(e.code!=='invalidState')throw e;
    }
  }
  const snapshot=ed.save();
  // Capture this snapshot's revision before yielding to any further edits.
  const stamp=ed.getDocumentHandle().revision;
  return {bytes:new Uint8Array(await snapshot),stamp};
}
async function saveCurrent(){
  tell(article?'':'正在保存副本…');
  const {bytes,stamp}=host?.taskDraft&&!hasEdits()
    ?{bytes:null,stamp:ed.getDocumentHandle().revision}:await documentSnapshot();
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
  if(dirty)tell('保存期间有新修改，请再保存一次。');
  else if(host?.temporary)tell('已暂存在本窗口，关闭前请导出 DOCX。');
  else tell(host?.local?'已保存到本机文稿 · '+current.label:'已另存为'+current.label+'，先前版本保留。',false,true);
}
$('save').onclick=()=>save();
$('continue').onclick=()=>save(true);
function download(data,ext){
  downloadCopy(data,(article&&$('article-title').value.trim()||item.title)+'-编辑副本.'+ext,ext==='pdf');
}
async function documentBytes(){
  return (await documentSnapshot()).bytes;
}
function exportCopy(include=true){
  const draft=review();
  if(draft?.pending||include&&draft?.dirty){
    document.querySelector('.wr-rail textarea')?.focus();
    return tell(draft.pending?'正在提交批注或修订，请稍后再导出。':'请先在侧栏提交或取消批注、修订，再导出带批注的文档。',true);
  }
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
  $('request').oninput=syncSelection;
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
async function proofBytes(background=false){
  // A background check must not force pending input to commit.
  const original=background&&!dirty&&atOpenedDocument();
  const doc=original?openedBytes:await documentBytes();
  return article?articleProof(doc):doc;
}
function exportPDF(){
  return locked('export', async()=>{
    tell('正在生成 PDF…');
    const result=await paper.request();
    download(result.pdf,'pdf');
    tell('已按编辑稿版式导出 PDF。',false,true);
  });
}
async function printDocument(){
  if($('print').disabled)return;
  if(!proof)return locked('print',async()=>{
    tell('正在生成打印稿…');
    const result=await paper.request();
    tell('正在打开系统打印窗口…');
    tell(await printSnapshot(result,json,prefix),false,true);
  });
  const snapshot=proof;
  $('print').disabled=true;
  try{
    await printSnapshot(snapshot,json,prefix);
  }catch(e){
    if(proof===snapshot)$('progress').textContent=e.message;
    else fail(e);
  }finally{$('print').disabled=false}
}
function hideReport(){
  layoutPanel.hidden=true;
  layoutButton.setAttribute('aria-expanded','false');
  reportRoot.render(null);
}
function showReport(report){
  const {summary,progress,issues=[],more}=report;
  if(layoutPanel.hidden)layoutPanel.scrollTop=0;
  layoutPanel.hidden=false;
  layoutButton.setAttribute('aria-expanded','true');
  reportRoot.render(<>
    <div className="lc-header">
      <strong>排版核对</strong>
      <span role="status">{summary} {progress}</span>
      <button onClick={()=>previewAt(1,true)}>查看外部排版</button>
      <button onClick={()=>{hideReport();layoutButton.focus()}} aria-label="收起排版核对结果">收起</button>
    </div>
    <p>自动核对只比较正文，页眉、图片和脚注请打开外部排版查看。定稿预览、打印和导出 PDF 均采用 Stella 编辑稿版式。{more}</p>
    {issues.map(({page,reason})=><div className="lc-row" key={page}>
      <b>第 {page} 页</b><span>{reason}</span>
      <button onClick={()=>ed.scrollToPage(page)} aria-label={'定位正文第 '+page+' 页'}>定位正文</button>
      <button onClick={()=>previewAt(page,true)} aria-label={'查看外部排版第 '+page+' 页'}>外部排版</button>
    </div>)}
  </>);
}
function layoutCheck(){
  return locked('check',async()=>{
    tell('正在对照编辑稿与外部排版结果…');
    const result=await proofing.request();
    tell();
    showReport(result.report||{summary:'已生成 '+result.engine+' 预览，未能自动核对正文。请打开预览检查换行与分页。'});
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
    const row=state.cache.get(number)||await json(prefix+'/page/'+number,state.pdf,{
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
$('preview').onclick=()=>previewAt(1);
const previewAt=(number,external=false)=>locked('preview',async()=>{
  tell(external?'正在读取外部核对样稿…':'正在按编辑稿版式生成 PDF…');
  const result=await (external?proofing:paper).request();
  proof={...result,page:1,pages:result.layout?.total||1,cache:new Map()};
  $('engine').textContent=external?result.engine+' 核对样稿 · 外部排版可能不同':'定稿预览 · 与导出 PDF 使用同一份排版';
  $('pdf').textContent=external?'下载外部核对样稿':'导出 PDF';
  $('print').textContent=external?'打印外部样稿…':'打印…';
  $('proof').hidden=false;
  $('paper-tools').inert=true;
  $('word-ribbon').inert=true;
  document.querySelector('.studio').inert=true;
  document.querySelector('header').inert=true;
  $('back').focus();tell();
  showPage(number<=proof.pages?number:1);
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
$('print').onclick=printDocument;
$('back').onclick=hidePreview;
function setupOffice(available){
  const button=$('office');
  const names={word:'Microsoft Word',wps:'WPS'};
  const apps=Object.keys(names).filter(id=>available.includes(id));
  if(!apps.length){
    $('download').setAttribute('aria-description','导出后可用 Microsoft Word 或 WPS 核对');
    return;
  }
  const open=id=>locked('office',async()=>{
    tell('正在用 '+names[id]+' 打开只读核对副本…');
    await api(prefix+'/'+id,await proofBytes(),{'Content-Type':mime});
    tell('已请求 '+names[id]+' 打开只读副本，30 分钟后尝试清理，占用时自动重试。请回到 Stella 修改。');
  });
  button.hidden=false;
  button.setAttribute('aria-label',apps.length===1?'用 '+(apps[0]==='word'?'Word':'WPS')+' 核对':'外部核对');
  button.setAttribute('aria-description','用 '+apps.map(id=>names[id]).join(' 或 ')+' 打开只读核对副本，30 分钟后尝试清理');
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
  releaseHint();
  releaseRestore?.();
  paper?.close();
  proofing?.close();
  releaseQuick?.();
  releaseFonts?.();
  releaseZoom?.();
  releasePaper?.();
  releaseShortcuts?.();
  ++epoch;ready=false;ed=null;reportRoot.unmount();root.unmount();host.close();
}
$('close').onclick=()=>guard(()=>exit(),true);
window.onbeforeunload=e=>{if(hasEdits()||unsavedReview()||pending||transient||busy){e.preventDefault();e.returnValue=''}};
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
