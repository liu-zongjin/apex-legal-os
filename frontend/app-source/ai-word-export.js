
const ASK_WORD_LAYOUT_OPTIONS = [
  {
    id: 'legal_standard', title: '标准法律文档', badge: '默认',
    description: 'A4；正文/二级标题仿宋_GB2312；一级标题黑体；24磅行距',
    previewTitle: '法律问答', previewSubtitle: '一、核心结论', previewClass: 'legal',
  },
  {
    id: 'court_document', title: '法院文书', badge: '',
    description: '仿宋三号、黑体标题、28磅行距、法院文书页边距',
    previewTitle: '民事答辩状', previewSubtitle: '答辩人：×××', previewClass: 'court',
  },
  {
    id: 'official_document', title: '党政公文', badge: '',
    description: '小标宋标题、仿宋三号、楷体二级标题、规范页边距',
    previewTitle: '×××单位', previewSubtitle: '〔2026〕1号', previewClass: 'official',
  },
  {
    id: 'law_firm_report', title: '律所报告', badge: '',
    description: '微软雅黑、清晰标题层级、蓝色强调、适合研究报告',
    previewTitle: '法律意见书', previewSubtitle: '致：××公司', previewClass: 'report',
  },
];

let askWordExportState = null;
let askWordCustomLayouts = [];
let askWordBuiltinNames = {};

const ASK_WORD_DEFAULT_CUSTOM_LAYOUT = {
  name: '我的法律文档', description: '自定义 Word 排版格式',
  page_size_cm: [21, 29.7], margins_cm: [3, 2.5, 2.5, 2.5],
  body_font: '仿宋_GB2312', body_size: 12,
  heading1_font: '黑体', heading1_size: 14, heading1_bold: true,
  heading2_font: '仿宋_GB2312', heading2_size: 12, heading2_bold: true,
  title_font: '黑体', title_size: 20,
  first_line_chars: 2, line_spacing: 24,
  body_before: 0, body_after: 12,
  heading1_before: 24, heading1_after: 12,
  heading2_before: 0, heading2_after: 12,
  accent: [0, 0, 0],
};

async function loadAskWordCustomLayouts() {
  const response = await fetch('/api/preferences/word-export-layouts');
  if (!response.ok) throw new Error('无法读取已保存的 Word 格式');
  const data = await response.json();
  askWordCustomLayouts = Array.isArray(data.layouts) ? data.layouts : [];
  askWordBuiltinNames = data.builtin_names && typeof data.builtin_names === 'object' ? data.builtin_names : {};
  return askWordCustomLayouts;
}

function askWordLineDescription(fmt) {
  if (fmt?.lineRule==='exact') return '固定 ' + fmt.line/20 + ' 磅';
  if (fmt?.lineRule==='atLeast') return '最小 ' + fmt.line/20 + ' 磅';
  return Number(((fmt?.line ?? 240)/240).toFixed(3)) + ' 倍行距';
}

function matchAskWordLayout(question,answer) {
  const normalized=value=>String(value||'').replace(/\s+/g,'').toLowerCase();
  const lines=String(answer||'').slice(0,2000).split('\n').filter(s=>s.trim()).slice(0,6);
  const cover=[];
  let vertical='';
  for (const line of lines) {
    const value=normalized(line.replace(/^\s*(?:#{1,10}|[-*•>])\s+/, '').replace(/\*\*|__/g,''));
    if (value.length===1) { vertical+=value; continue; }
    if (vertical) cover.push(vertical);
    vertical='';
    if (value.length<=60 && !/[。！？；]/.test(value)) cover.push(value);
  }
  if (vertical) cover.push(vertical);
  const titles=cover.flatMap(line=>askWordCustomLayouts.filter(l=>l.document_type &&
    (line.endsWith(normalized(l.document_type)) || (l.document_type==='质证意见' && /质证意见.{0,24}[：:]$/.test(line))))
    .map(l=>normalized(l.document_type)));
  for (const text of [(lines[0]||'').slice(0,100),...titles.sort((a,b)=>b.length-a.length),question]) {
    const candidates=askWordCustomLayouts.filter(l=>l.document_type && normalized(text).includes(normalized(l.document_type)));
    if (candidates.length) return candidates.sort((a,b)=>b.document_type.length-a.document_type.length)[0].id;
  }
  return 'legal_standard';
}

function wordSampleReport(form,layout,report) {
  const panel=form.querySelector('.ask-word-sample-summary');
  panel.replaceChildren();
  const sample=layout.sample;
  panel.hidden=!sample;
  if (!sample) return;
  const line=(tag,text,parent=panel)=>{
    const item=document.createElement(tag);
    item.textContent=text;
    parent.append(item);
    return item;
  };
  const names={title:'主标题',party:'当事人',partyDetail:'身份信息',partyEnd:'当事人组末行',
    heading1:'一级标题',heading2:'二级标题',heading3:'三级标题',heading4:'四级标题',heading5:'五级标题',
    heading6:'六级标题',heading7:'七级标题',heading8:'八级标题',heading9:'九级标题',
    request:'请求项',requestNote:'请求附注',basis:'依据段',
    factsHeading:'事实与理由标题',body:'正文',conclusion:'结语',salutation:'致送语',addressee:'受文单位',
    signature:'落款',representative:'签署人',date:'日期',attachment:'附件说明'};
  const roles=Object.keys(names).filter(key=>sample[key]);
  const pages=[sample.page,...(sample.sections||[]).map(s=>s.page)];
  const parts=pages.map(p=>p?.furniture || {});
  const slots=parts.flatMap(part=>Object.entries(part).filter(([,rows])=>Array.isArray(rows)));
  const stats=[report && (report.mode==='ai'?'AI 辅助识别':'本机识别'), report && report.paragraphs+' 个段落',
    roles.length+' 种段落格式',sample.headingNumbers && '标题自动编号',sample.toc && '目录至 '+sample.toc.levels+' 级',
    pages.length>1 && pages.length+' 个分节',parts.some(p=>p.first) && '首页不同',parts.some(p=>p.even) && '奇偶页不同',
    slots.some(([k])=>k.endsWith('header')) && '页眉',slots.some(([k])=>k.endsWith('footer')) && '页脚',
    sample.number && '请求自动编号', sample.table && sample.table.widths.length+' 列表格'];
  line('strong',stats.filter(Boolean).join(' · '));
  const align={both:'两端对齐',center:'居中',right:'右对齐',end:'右对齐',distribute:'分散对齐',left:'左对齐'};
  const priority=['title','party','request','body','signature'];
  const describe=role=>{
    const fmt=sample[role];
    const indent=fmt.firstLineChars!=null ? fmt.firstLineChars/100+' 字符' : fmt.firstLine/20+' 磅';
    return [names[role], fmt.eastAsia||fmt.ascii||'宋体',fmt.ascii!==fmt.eastAsia && fmt.ascii,
      (fmt.sz||22)/2+' 磅', fmt.b && '加粗',align[fmt.jc] || '左对齐',askWordLineDescription(fmt),
      (fmt.firstLineChars || fmt.firstLine) && '首行 '+indent, fmt.right && '右缩进 '+fmt.right/20+' 磅',
      fmt.tailTabs && '末尾 '+fmt.tailTabs+' 个制表符',fmt.blankBefore && '前空 '+fmt.blankBefore+' 行'
    ].filter(Boolean).join(' · ');
  };
  for (const role of priority) if (sample[role]) line('div',describe(role));
  const more=roles.filter(r=>!priority.includes(r));
  if (more.length || sample.table) {
    const toggle=line('button','展开其余版式');
    toggle.type='button';
    toggle.className='ask-word-layout-create';
    toggle.setAttribute('aria-expanded','false');
    const details=line('div','');
    details.hidden=true;
    more.forEach(role=>line('div',describe(role),details));
    if (sample.table) {
      const table=sample.table;
      line('div',['附表',table.cells.eastAsia||table.cells.ascii, table.cells.sz && table.cells.sz/2+' 磅',
        '列宽按范本',table.mergeFirst && '首列空白单元格合并',table.total && '合计行合并'].filter(Boolean).join(' · '),details);
    }
    toggle.onclick=()=>{
      details.hidden=!details.hidden;
      toggle.setAttribute('aria-expanded',String(!details.hidden));
      toggle.textContent=details.hidden?'展开其余版式':'收起其余版式';
    };
  }
  const learned=layout.recognition_token || layout.template_revision;
  if (sample.page?.logoWidth || sample.page?.useLogo) {
    const label=line('label','');
    label.className='check';
    const logo=document.createElement('input');
    logo.type='checkbox';
    logo.name='sample_logo';
    logo.checked=learned ? !!layout.use_stella_logo : sample.page.useLogo;
    label.append(logo,learned?'改用 Stella 设置中的律所标识':'页眉使用 Stella 设置中的律所标识，未设置时留空');
  }
  for (const [kind,name] of [['header','页眉'],['footer','页脚']]) {
    if (!slots.some(([key,rows])=>key.endsWith(kind) && rows.some(row=>row.runs.some(r=>r.label)))) continue;
    const label=line('label',name+'固定文字（可选，随版式保存，各节共用）');
    const input=line('input','',label);
    input.name=kind+'_text';
    input.maxLength=120;
    input.placeholder=learned?'留空沿用适用的范本内容':'留空不显示固定文字';
    input.value=layout[input.name] || '';
  }
  if (!learned) line('small','旧版式仍可使用。要补齐版头、图形等细节，请点「重新识别」并选择原范本。');
  if (learned) line('small','版式图文保存在本机，删除版式时一并移除。新稿可沿用通用版头，原脚注及与原稿绑定的图文仅在正文一致时恢复。');
  if (report?.warnings?.length) line('small',report.warnings.join(' '));
}

function editedWordSample(original,next) {
  if (!original?.sample) return;
  if (original.recognition_token) next.recognition_token=original.recognition_token;
  const sample=next.sample=JSON.parse(JSON.stringify(original.sample));
  const changed=key=>next[key]!==original[key];
  for (const role of ['body','heading1','heading2','title']) {
    if (!sample[role] && !Object.keys(next).some(k=>k.startsWith(role+'_') && changed(k))) continue;
    const fmt=sample[role] ??= {};
    if (changed(role+'_font')) fmt.eastAsia=next[role+'_font'];
    if (changed(role+'_size')) fmt.sz=Math.round(2*next[role+'_size']);
    if (role.startsWith('heading') && changed(role+'_bold')) fmt.b=next[role+'_bold'];
    for (const key of ['before','after']) if (role!=='title' && changed(role+'_'+key)) {
      fmt[key]=Math.round(next[role+'_'+key]*20);
      delete fmt[key+'Lines'];
    }
  }
  if (changed('first_line_chars')) {
    delete sample.body.hanging;
    delete sample.body.hangingChars;
    sample.body.firstLineChars=Math.round(next.first_line_chars*100);
    sample.body.firstLine=Math.round(next.first_line_chars*next.body_size*20);
  }
  if (changed('line_spacing')) {
    sample.body.lineRule='exact';
    sample.body.line=Math.round(next.line_spacing*20);
  }
}

function attachWordSampleImport(modal) {
  const file=modal.querySelector('.ask-word-sample-file');
  const upload=modal.querySelector('.ask-word-sample-import');
  const status=modal.querySelector('.ask-word-sample-status');
  modal.chooseWordSample=layout=>{
    if (upload.disabled) return;
    file.replaceLayout=layout;
    file.click();
  };
  upload.onclick=()=>modal.chooseWordSample(null);
  file.onchange=async()=>{
    const sample=file.files[0];
    const existing=file.replaceLayout;
    file.replaceLayout=null;
    file.value='';
    if (!sample) return;
    if (!/\.docx?$/i.test(sample.name) || !sample.size || sample.size>16*1024*1024) {
      status.textContent='请选择 16 MiB 以内的非空 .doc 或 .docx 范本。';
      return;
    }
    const state=askWordExportState;
    const mode=modal.querySelector('.ask-word-sample-ai').checked?'ai':'local';
    upload.disabled=true;
    status.textContent=/\.doc$/i.test(sample.name)?'正在本机转换旧版 Word 范本并识别版式…':
      mode==='ai'?'正在读取 Word 参数并判断段落层级…':'正在本机读取 Word 参数…';
    try {
      const response=await fetch('/api/preferences/word-export-layouts/recognize',{
        method:'POST',body:sample,headers:{'X-Stella-Word-Sample':mode}
      });
      const data=await response.json().catch(()=>({}));
      if (state!==askWordExportState) return;
      if (!response.ok) throw new Error(data.detail||'识别未完成，请另存为 DOCX 后重试。');
      status.textContent='';
      if (existing) {
        data.layout.id=existing.id;
        data.layout.name=existing.name;
        data.layout.document_type=existing.document_type||'';
        for (const key of ['header_text','footer_text']) data.layout[key]=existing[key] || '';
        if (existing.use_stella_logo) data.layout.use_stella_logo=true;
      }
      fillAskWordLayoutEditor(modal,data.layout,data);
    } catch(e) {
      if (state===askWordExportState) status.textContent=e.message;
    } finally {upload.disabled=false;}
  };
}

function askWordLayoutDescription(layout) {
  if(layout.sample) return [layout.document_type && '自动用于'+layout.document_type,
    layout.body_font+' '+layout.body_size+' 磅',askWordLineDescription(layout.sample.body),
    layout.sample.toc && '自动目录',layout.sample.sections && '多分节',
    !layout.template_revision && '旧版范本，建议重新识别'].filter(Boolean).join(' · ');
  const margins = layout.margins_cm || [];
  return `页面 ${Number(layout.page_size_cm?.[0] || 21)}×${Number(layout.page_size_cm?.[1] || 29.7)}cm；${layout.body_font || '仿宋'}；${Number(layout.line_spacing || 24)}磅行距；页边距 ${margins.map(Number).join('/')}cm`;
}

function renderAskWordLayoutGrid(modal) {
  const grid = modal.querySelector('.ask-word-export-grid');
  const options = [
    ...(askWordExportState?.manage ? [{id:'auto',title:'按文书类型自动匹配',badge:'推荐',description:'优先匹配文书标题和任务要求，未匹配时用标准法律文档。',previewTitle:'自动匹配',previewSubtitle:'根据已保存的版式选择',previewClass:'legal'}] : []),
    ...ASK_WORD_LAYOUT_OPTIONS.map(item => ({ ...item, title: askWordBuiltinNames[item.id] || item.title, custom: false })),
    ...askWordCustomLayouts.map(item => ({
      ...item, custom: true, title: item.name, badge: '自定义',
      description: askWordLayoutDescription(item), previewTitle: item.name,
      previewSubtitle: '自定义排版', previewClass: 'custom',
    })),
  ];
  grid.innerHTML = options.map(option => `
    <div class="ask-word-layout-card${askWordExportState?.layout === option.id ? ' selected' : ''}" data-layout="${escapeHtml(option.id)}" role="button" tabindex="0" aria-pressed="${askWordExportState?.layout === option.id ? 'true' : 'false'}">
      <div class="ask-word-layout-copy">
        <strong>${escapeHtml(option.title)}${option.badge ? `<em>${escapeHtml(option.badge)}</em>` : ''}</strong>
        <small>${escapeHtml(option.description)}</small>
        <span class="ask-word-layout-selected">✓ 已选择</span>
        <span class="ask-word-layout-manage">
          ${option.id==='auto' ? '' : option.custom ? `<button type="button" data-edit-layout="${escapeHtml(option.id)}">编辑</button>${option.sample ? `<button type="button" data-relearn-layout="${escapeHtml(option.id)}">重新识别</button>` : ''}<button type="button" data-delete-layout="${escapeHtml(option.id)}">删除</button>` : `<button type="button" data-rename-layout="${escapeHtml(option.id)}" data-current-name="${escapeHtml(option.title)}">重命名</button>`}
        </span>
      </div>
      <div class="ask-word-layout-preview ${escapeHtml(option.previewClass || 'custom')}">
        <b>${escapeHtml(option.previewTitle || option.title)}</b><i>${escapeHtml(option.previewSubtitle || 'Word 文档')}</i><span></span><span></span><span></span>
      </div>
    </div>`).join('');
}

function fillAskWordLayoutEditor(modal, layout = ASK_WORD_DEFAULT_CUSTOM_LAYOUT, report = null) {
  const form = modal.querySelector('.ask-word-layout-editor-form');
  const value = { ...ASK_WORD_DEFAULT_CUSTOM_LAYOUT, ...layout };
  form.dataset.layoutId = layout.id || '';
  form.originalLayout=layout;
  wordSampleReport(form,layout,report);
  const toggle=form.querySelector('.ask-word-adjust');
  toggle.hidden=!layout.sample;
  toggle.setAttribute('aria-expanded',String(!layout.sample));
  form.classList.toggle('ask-word-compact',!!layout.sample);
  toggle.textContent='核对或微调参数';
  form.querySelector('[type=submit]').textContent=report?(layout.id?'确认更新此版式':'保存为常用版式'):'保存格式';
  for (const field of form.querySelectorAll('input[type=number]')) {
    field.dataset.bounds ??= JSON.stringify([field.min,field.max,field.step]);
    [field.min,field.max,field.step]=JSON.parse(field.dataset.bounds);
    if (layout.sample) {
      field.step='any';
      if (field.name.startsWith('margin_')) {field.min=0;field.max=20;}
      else if (!field.name.startsWith('page_')) {
        field.min=field.name.endsWith('_size')?1:0;
        field.max=field.name.endsWith('_size')?200:1584;
      }
    }
  }
  const spacing=form.elements.namedItem('line_spacing');
  spacing.parentElement.firstChild.nodeValue=layout.sample && layout.sample.body.lineRule!=='exact' ? '改为固定行距（可留空）':'固定行距';
  const set = (name, inputValue) => {
    const field = form.elements.namedItem(name);
    if (!field) return;
    if (field.type === 'checkbox') field.checked = Boolean(inputValue);
    else field.value = inputValue;
  };
  ['name', 'body_font', 'body_size', 'heading1_font', 'heading1_size', 'heading2_font', 'heading2_size',
    'title_font', 'title_size', 'first_line_chars', 'line_spacing', 'body_before', 'body_after',
    'heading1_before', 'heading1_after', 'heading2_before', 'heading2_after', 'heading1_bold', 'heading2_bold']
    .forEach(key => set(key, value[key]));
  set('document_type',value.document_type||'');
  form.elements.namedItem('document_type').oninput();
  spacing.required=!layout.sample || layout.sample.body.lineRule==='exact';
  if(!spacing.required) spacing.value='';
  spacing.placeholder=layout.sample ? askWordLineDescription(layout.sample.body) : '';
  set('page_width', value.page_size_cm?.[0] ?? 21);
  set('page_height', value.page_size_cm?.[1] ?? 29.7);
  ['margin_top', 'margin_bottom', 'margin_left', 'margin_right'].forEach((key, index) => set(key, value.margins_cm?.[index] ?? [3, 2.5, 2.5, 2.5][index]));
  modal.querySelector('.ask-word-layout-editor-title').textContent = report ? '核对范本版式' : layout.id ? '编辑自定义格式' : '新建导出格式';
  modal.querySelector('.ask-word-layout-editor').hidden = false;
  form.elements.namedItem('name')?.focus({preventScroll:true});
  modal.querySelector('.ask-word-layout-editor').scrollIntoView({block:'start'});
}

function readAskWordLayoutEditor(modal) {
  const form = modal.querySelector('.ask-word-layout-editor-form');
  const number = name => Number(form.elements.namedItem(name).value);
  const text = name => String(form.elements.namedItem(name).value || '').trim();
  const next = {
    document_type:text('document_type'), name: text('name'), description: '用户自定义 Word 排版格式',
    page_size_cm: [number('page_width'), number('page_height')],
    margins_cm: [number('margin_top'), number('margin_bottom'), number('margin_left'), number('margin_right')],
    body_font: text('body_font'), body_size: number('body_size'),
    heading1_font: text('heading1_font'), heading1_size: number('heading1_size'), heading1_bold: form.elements.namedItem('heading1_bold').checked,
    heading2_font: text('heading2_font'), heading2_size: number('heading2_size'), heading2_bold: form.elements.namedItem('heading2_bold').checked,
    title_font: text('title_font'), title_size: number('title_size'),
    first_line_chars: number('first_line_chars'), line_spacing: number('line_spacing'),
    body_before: number('body_before'), body_after: number('body_after'),
    heading1_before: number('heading1_before'), heading1_after: number('heading1_after'),
    heading2_before: number('heading2_before'), heading2_after: number('heading2_after'),
    accent: form.originalLayout?.accent || [0, 0, 0],
  };
  if(!text('line_spacing')) next.line_spacing=form.originalLayout.line_spacing;
  editedWordSample(form.originalLayout,next);
  for (const key of ['header_text','footer_text']) if (form.elements.namedItem(key)) next[key]=text(key);
  const logo=form.elements.namedItem('sample_logo');
  if (logo && next.sample?.page) {
    if (next.recognition_token || form.originalLayout.template_revision) next.use_stella_logo=logo.checked;
    else next.sample.page.useLogo=logo.checked;
  }
  return next;
}

function ensureAskWordExportModal() {
  let modal = document.getElementById('ask-word-export-modal');
  if (modal) return modal;
  modal = document.createElement('div');
  modal.id = 'ask-word-export-modal';
  modal.className = 'ask-word-export-modal';
  modal.hidden = true;
  modal.setAttribute('role', 'dialog');
  modal.setAttribute('aria-modal', 'true');
  modal.setAttribute('aria-labelledby', 'ask-word-export-title');
  modal.innerHTML = `
    <div class="ask-word-export-dialog">
      <div class="ask-word-export-header">
        <h3 id="ask-word-export-title">选择 Word 排版格式</h3>
        <button type="button" class="ask-word-export-close" aria-label="关闭"><i class="apex-close-icon" aria-hidden="true"></i></button>
      </div>
      <div class="ask-word-export-tip">
        选择格式后生成新的 Word 文件，不会修改当前回答。自定义格式保存后，可在所有 AI 增强页面重复使用。
      </div>
      <div class="ask-word-export-toolbar">
        <input type="file" class="ask-word-sample-file" accept=".doc,.docx" hidden>
        <button type="button" class="ask-word-layout-create ask-word-sample-import">上传 Word 范本</button>
        <button type="button" class="ask-word-layout-create ask-word-new">手动新建</button>
        <label><input type="checkbox" class="ask-word-sample-ai"> AI 辅助识别层级</label>
        <small>支持 .doc 和 .docx，最多 16 MiB。默认在本机识别并保存版式图文。开启 AI 辅助后仅将匿名排版特征发给 Stella 默认模型，可能产生费用。</small>
        <small class="ask-word-sample-status" role="status"></small>
      </div>
      <div class="ask-word-export-grid"></div>
      <section class="ask-word-layout-editor" hidden>
        <div class="ask-word-layout-editor-head"><strong class="ask-word-layout-editor-title">新建导出格式</strong><button type="button" class="ask-word-layout-editor-hide">收起</button></div>
        <form class="ask-word-layout-editor-form">
          <div class="ask-word-field wide ask-word-sample-summary" hidden></div>
          <label>版式名称<input name="name" maxlength="40" required></label>
          <label>同类文书匹配词（留空仅手选）<input name="document_type" placeholder="例如 民事答辩状" minlength="2" maxlength="40"></label>
          <small class="ask-word-field wide ask-word-match-note" role="status"></small>
          <button type="button" class="ask-word-layout-create ask-word-adjust" hidden>核对或微调参数</button>
          <fieldset><legend>页面尺寸与页边距（厘米）</legend>
            <label>页面宽度<input name="page_width" type="number" min="10" max="50" step="0.1" required></label><label>页面高度<input name="page_height" type="number" min="10" max="50" step="0.1" required></label>
            <label>上边距<input name="margin_top" type="number" min="0.5" max="8" step="0.1" required></label><label>下边距<input name="margin_bottom" type="number" min="0.5" max="8" step="0.1" required></label><label>左边距<input name="margin_left" type="number" min="0.5" max="8" step="0.1" required></label><label>右边距<input name="margin_right" type="number" min="0.5" max="8" step="0.1" required></label>
          </fieldset>
          <fieldset><legend>字体与字号（磅）</legend>
            <label>文档标题字体<input name="title_font" required></label><label>文档标题字号<input name="title_size" type="number" min="8" max="54" step="0.5" required></label>
            <label>一级标题字体<input name="heading1_font" required></label><label>一级标题字号<input name="heading1_size" type="number" min="8" max="48" step="0.5" required></label><label class="check"><input name="heading1_bold" type="checkbox"> 一级标题加粗</label>
            <label>二级标题字体<input name="heading2_font" required></label><label>二级标题字号<input name="heading2_size" type="number" min="8" max="42" step="0.5" required></label><label class="check"><input name="heading2_bold" type="checkbox"> 二级标题加粗</label>
            <label>正文字体<input name="body_font" required></label><label>正文字号<input name="body_size" type="number" min="8" max="36" step="0.5" required></label>
          </fieldset>
          <fieldset><legend>缩进、行距与段落间距（磅）</legend>
            <label>正文首行缩进（字符）<input name="first_line_chars" type="number" min="0" max="10" step="0.5" required></label><label>固定行距<input name="line_spacing" type="number" min="10" max="72" step="0.5" required></label>
            <label>正文段前<input name="body_before" type="number" min="0" max="72" step="0.5" required></label><label>正文段后<input name="body_after" type="number" min="0" max="72" step="0.5" required></label>
            <label>一级标题段前<input name="heading1_before" type="number" min="0" max="72" step="0.5" required></label><label>一级标题段后<input name="heading1_after" type="number" min="0" max="72" step="0.5" required></label>
            <label>二级标题段前<input name="heading2_before" type="number" min="0" max="72" step="0.5" required></label><label>二级标题段后<input name="heading2_after" type="number" min="0" max="72" step="0.5" required></label>
          </fieldset>
          <div class="ask-word-layout-editor-actions"><button type="button" class="ask-word-layout-editor-cancel">取消</button><button type="submit">保存格式</button></div>
        </form>
      </section>
      <fieldset class="ask-word-destination" hidden><legend>保存位置</legend><label><input type="radio" name="ask-word-destination" value="case"> <span data-case-label>绑定的案件文件夹</span></label><label><input type="radio" name="ask-word-destination" value="other"> 选择其他位置</label></fieldset>
      <div class="ask-word-export-footer">
        <span>输出格式：.docx · 页面与页码按所选版式生成</span>
        <div><button type="button" class="ask-word-export-cancel">取消</button><button type="button" class="ask-word-export-confirm">生成 Word</button></div>
      </div>
    </div>`;
  const grid = modal.querySelector('.ask-word-export-grid');
  grid.addEventListener('click', event => {
    const renameButton = event.target.closest('[data-rename-layout]');
    if (renameButton) {
      event.stopPropagation();
      const name = prompt('请输入新的格式名称', renameButton.dataset.currentName || '');
      if (name === null) return;
      fetch(`/api/preferences/word-export-layouts/builtin/${encodeURIComponent(renameButton.dataset.renameLayout)}/name`, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: name.trim() }),
      }).then(async response => {
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.detail || '重命名失败');
        await loadAskWordCustomLayouts(); renderAskWordLayoutGrid(modal); showToast('系统格式名称已更新', 'success');
      }).catch(error => showToast(error.message || '重命名失败', 'error'));
      return;
    }
    const relearn = event.target.closest('[data-relearn-layout]');
    if (relearn) {
      event.stopPropagation();
      const layout=askWordCustomLayouts.find(item=>item.id===relearn.dataset.relearnLayout);
      if (layout) modal.chooseWordSample(layout);
      return;
    }
    const editButton = event.target.closest('[data-edit-layout]');
    if (editButton) {
      event.stopPropagation();
      const layout = askWordCustomLayouts.find(item => item.id === editButton.dataset.editLayout);
      if (layout) fillAskWordLayoutEditor(modal, layout);
      return;
    }
    const deleteButton = event.target.closest('[data-delete-layout]');
    if (deleteButton) {
      event.stopPropagation();
      if (!confirm('确定删除这个自定义 Word 格式吗？')) return;
      fetch(`/api/preferences/word-export-layouts/${encodeURIComponent(deleteButton.dataset.deleteLayout)}`, { method: 'DELETE' })
        .then(response => { if (!response.ok) throw new Error('删除失败'); return loadAskWordCustomLayouts(); })
        .then(() => { if (askWordExportState?.layout === deleteButton.dataset.deleteLayout) askWordExportState.layout = 'legal_standard'; renderAskWordLayoutGrid(modal); showToast('已删除自定义格式', 'success'); })
        .catch(error => showToast(error.message || '删除失败', 'error'));
      return;
    }
    const card = event.target.closest('[data-layout]');
    if (!card) return;
    modal.querySelectorAll('[data-layout]').forEach(item => {
      const selected = item === card;
      item.classList.toggle('selected', selected);
      item.setAttribute('aria-pressed', selected ? 'true' : 'false');
    });
    if (askWordExportState) askWordExportState.layout = card.dataset.layout;
  });
  grid.addEventListener('keydown', event => {
    if ((event.key === 'Enter' || event.key === ' ') && event.target.matches('[data-layout]')) event.target.click();
  });
  attachWordSampleImport(modal);
  const adjust=modal.querySelector('.ask-word-adjust');
  adjust.onclick=()=>{
    const compact=adjust.form.classList.toggle('ask-word-compact');
    adjust.textContent=compact?'核对或微调参数':'收起详细参数';
    adjust.setAttribute('aria-expanded',String(!compact));
  };
  adjust.form.addEventListener('invalid',()=>{
    if (adjust.form.classList.contains('ask-word-compact')) adjust.click();
  },true);
  const type=modal.querySelector('[name=document_type]');
  type.oninput=()=>{
    const other=askWordCustomLayouts.find(l=>l.document_type && l.document_type===type.value.trim() && l.id!==type.form.dataset.layoutId);
    modal.querySelector('.ask-word-match-note').textContent=other ? '保存后将替代「'+other.name+'」作为该类型默认版式，原版式仍可手选。' : '';
  };
  modal.querySelector('.ask-word-new').addEventListener('click', () => fillAskWordLayoutEditor(modal));
  const hideEditor = () => { modal.querySelector('.ask-word-layout-editor').hidden = true; };
  modal.querySelector('.ask-word-layout-editor-hide').addEventListener('click', hideEditor);
  modal.querySelector('.ask-word-layout-editor-cancel').addEventListener('click', hideEditor);
  modal.querySelector('.ask-word-layout-editor-form').addEventListener('submit', async event => {
    event.preventDefault();
    const form = event.currentTarget;
    if (!form.reportValidity()) return;
    const id = form.dataset.layoutId;
    const submit=form.querySelector('[type=submit]');
    if(submit.disabled) return;
    const state=askWordExportState;
    submit.disabled=true;
    try {
      const response = await fetch(`/api/preferences/word-export-layouts${id ? `/${encodeURIComponent(id)}` : ''}`, {
        method: id ? 'PUT' : 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(readAskWordLayoutEditor(modal)),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) { showToast(data.detail || '保存格式失败', 'error'); return; }
      await loadAskWordCustomLayouts();
      if(!state || state!==askWordExportState) return;
      askWordExportState.layout = data.layout.id;
      hideEditor();
      renderAskWordLayoutGrid(modal);
      if(state.manage) {
        closeAskWordExportModal();
        await state.onExport(data.layout.id);
      } else modal.querySelector('[data-layout].selected')?.focus();
      showToast('已保存常用版式，任务中心和 AI 增强均可使用', 'success');
    } catch(error) {
      if (state===askWordExportState) showToast(error.message || '版式未保存，请重试。','error');
    } finally {submit.disabled=false;}
  });
  const close = () => closeAskWordExportModal();
  modal.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !event.isComposing) { event.stopPropagation(); close(); }
  });
  modal.querySelector('.ask-word-export-close').addEventListener('click', close);
  modal.querySelector('.ask-word-export-cancel').addEventListener('click', close);
  modal.addEventListener('click', event => { if (event.target === modal) close(); });
  modal.querySelector('.ask-word-export-confirm').addEventListener('click', async () => {
    const state = askWordExportState;
    if (!state) return;
    const destination = modal.querySelector('input[name="ask-word-destination"]:checked')?.value || 'other';
    closeAskWordExportModal();
    if (state.onExport) await state.onExport(state.layout, destination);
    else if (state.kind === 'research-single') await exportResearchQuestion(state.targetId, 'docx', state.buttonEl, state.layout);
    else if (state.kind === 'research-all') await exportAllResearchQuestions(state.targetId, 'docx', state.buttonEl, state.layout);
    else await exportAskAnswer(state.messageId, 'docx', state.buttonEl, state.layout, null, destination);
  });
  document.body.appendChild(modal);
  return modal;
}

async function openAskWordExportModal(messageId, buttonEl, task = null) {
  const modal = ensureAskWordExportModal();
  const manage=!!task?.manage;
  askWordExportState = { kind: task ? 'task' : 'ask', manage, messageId, buttonEl, layout: task?.layout || 'auto', onExport: task?.onExport };
  modal.querySelector('#ask-word-export-title').textContent=manage?'常用文书版式':'选择 Word 排版格式';
  modal.querySelector('.ask-word-export-tip').textContent=manage?'上传满意的样稿，核对后保存。以后生成同类文书时自动选用，也可在下方指定本次版式。':'选择格式后生成新的 Word 文件。可上传范本，保存后供任务中心和 AI 增强共同使用。';
  modal.querySelector('.ask-word-export-confirm').textContent=manage?'用于本次任务':'生成 Word';
  modal.querySelector('.ask-word-sample-status').textContent='';
  const record = task ? {caseLink:task} : loadAskHistory().find(item => item.id === messageId && item.role === 'ai');
  if (record?.wordLayout) askWordExportState.layout=record.wordLayout;
  const caseId = Number(record?.caseLink?.caseId || record?.askContext?.files?.caseId || record?.askContext?.caseId || record?.focus_case_id || record?.case_id || 0);
  const destination = modal.querySelector('.ask-word-destination');
  destination.hidden = manage;
  const caseOption = destination.querySelector('[value="case"]');
  caseOption.disabled = !(caseId > 0);
  destination.querySelector('[data-case-label]').textContent = caseId > 0 ? `绑定的案件文件夹 · ${record?.caseLink?.caseTitle || record?.askContext?.files?.caseTitle || '当前案件'}` : '绑定的案件文件夹（当前回答未关联案件）';
  destination.querySelector(`[value="${(!task || task.destination === 'case') && caseId > 0 ? 'case' : 'other'}"]`).checked = true;
  try { await loadAskWordCustomLayouts(); } catch (error) { showToast(error.message, 'error'); }
  if(!manage && askWordExportState.layout==='auto') {
    const history=task?[]:loadAskHistory();
    const index=history.findIndex(item=>item.id===messageId && item.role==='ai');
    const question=task?.question || (index>0 ? history.slice(0,index).reverse().find(item=>item.role==='user')?.content : '');
    askWordExportState.layout=matchAskWordLayout(question,task?.answer || record?.content);
  }
  renderAskWordLayoutGrid(modal);
  if (!modal.querySelector('[data-layout].selected')) {
    askWordExportState.layout = 'legal_standard';
    renderAskWordLayoutGrid(modal);
  }
  modal.querySelector('.ask-word-layout-editor').hidden = true;
  modal.hidden = false;
  requestAnimationFrame(() => modal.classList.add('open'));
  modal.querySelector('[data-layout].selected')?.focus();
}

async function openResearchWordExportModal(scope, targetId, buttonEl) {
  if (!targetId) { showToast('未找到可导出的问答记录', 'error'); return; }
  const modal = ensureAskWordExportModal();
  modal.querySelector('.ask-word-sample-status').textContent='';
  modal.querySelector('.ask-word-destination').hidden = true;
  askWordExportState = { kind: scope === 'all' ? 'research-all' : 'research-single', targetId, buttonEl, layout: 'legal_standard' };
  try { await loadAskWordCustomLayouts(); } catch (error) { showToast(error.message, 'error'); }
  renderAskWordLayoutGrid(modal);
  modal.querySelector('.ask-word-layout-editor').hidden = true;
  modal.hidden = false;
  requestAnimationFrame(() => modal.classList.add('open'));
  modal.querySelector('[data-layout]')?.focus();
}

function closeAskWordExportModal() {
  const modal = document.getElementById('ask-word-export-modal');
  if (!modal) return;
  if (askWordExportState?.kind === 'task') askWordExportState.buttonEl?.focus({preventScroll:true});
  modal.classList.remove('open');
  modal.hidden = true;
  askWordExportState = null;
}

function renderAskArtifacts(container, record) {
  for (const artifact of (record.artifacts || []).slice(0, 8)) {
    if (!['html', 'svg', 'md', 'txt', 'csv', 'json'].includes(artifact.format)) continue;
    const card = document.createElement('section');
    card.className = 'ask-artifact-card';
    const header = document.createElement('div');
    header.className = 'ask-artifact-header';
    const name = document.createElement('strong');
    name.textContent = artifact.filename;
    header.appendChild(name);
    const download = document.createElement('button');
    download.type = 'button';
    download.className = 'btn-secondary';
    download.textContent = `下载 ${artifact.format.toUpperCase()}`;
    download.addEventListener('click', () => exportAskAnswer(record.id, artifact.format, download, 'legal_standard', artifact.index));
    header.appendChild(download);
    if (['md', 'txt'].includes(artifact.format)) {
      const word = document.createElement('button');
      word.type = 'button';
      word.className = 'btn-secondary';
      word.textContent = '下载 Word';
      word.addEventListener('click', () => exportAskAnswer(record.id, 'docx', word, record.wordLayout || 'auto', artifact.index));
      header.appendChild(word);
    }
    card.appendChild(header);
    if (['html', 'svg'].includes(artifact.format)) {
      const preview = document.createElement('iframe');
      preview.className = 'ask-artifact-preview';
      preview.title = `预览：${artifact.filename}`;
      preview.setAttribute('sandbox', '');
      preview.setAttribute('referrerpolicy', 'no-referrer');
      preview.setAttribute('loading', 'lazy');
      const policy = '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; img-src data:; font-src data:; form-action \'none\'; base-uri \'none\'">';
      // Preserve original download bytes; only the embedded preview is inert.
      const parsed = new DOMParser().parseFromString(artifact.content || '', 'text/html');
      parsed.querySelectorAll('script,iframe,frame,frameset,object,embed,base,meta[http-equiv],link,form').forEach(node => node.remove());
      parsed.querySelectorAll('a,area').forEach(node => { node.removeAttribute('href'); node.removeAttribute('target'); });
      const source = parsed.documentElement.outerHTML;
      preview.srcdoc = artifact.format === 'svg'
        ? `<!doctype html><html><head>${policy}<style>body{margin:0;min-height:280px;display:grid;place-items:center;background:white}svg{max-width:100%;max-height:280px}</style></head><body>${source}</body></html>`
        : `<!doctype html><html><head>${policy}</head><body>${source}</body></html>`;
      card.appendChild(preview);
    }
    const details = document.createElement('details');
    const summary = document.createElement('summary');
    summary.textContent = '查看文件内容';
    const code = document.createElement('pre');
    code.textContent = artifact.content || '';
    details.append(summary, code);
    card.appendChild(details);
    container.appendChild(card);
  }
}

async function exportAskAnswer(messageId, format, buttonEl, layout = 'legal_standard', artifactIndex = null, destination = 'other', caseReport = null) {
  const originalText = buttonEl?.textContent || '';
  if (buttonEl) {
    buttonEl.disabled = true;
    buttonEl.textContent = '导出中...';
  }
  try {
    // 回答会先渲染、再异步持久化。导出前强制保存当前内存快照，避免用户
    // 在写库尚未完成时点击导出而得到“未找到对应的 AI 回答”。这也能修复
    // 因服务短暂重载而留在页面内存、尚未落库的回答。
    const history = loadAskHistory().slice();
    const record = history.find(item => item.id === messageId && item.role === 'ai');
    if (!record) throw new Error('当前页面中未找到对应的 AI 回答');
    const caseId = Number(record.caseLink?.caseId || record.askContext?.files?.caseId || record.askContext?.caseId || record.focus_case_id || record.case_id || 0);
    if (record.askContext?.type === 'case_database' || askContext?.type === 'case_database') {
      record.content = cleanCaseAiContent(record.content);
    }
    await saveAskHistory(history);

    const exportParams = new URLSearchParams({ format });
    if (Number.isInteger(artifactIndex)) exportParams.set('artifact_index', artifactIndex);
    if (format === 'docx') exportParams.set('layout', layout);
    const route = `/api/ai-ask/messages/${encodeURIComponent(messageId)}/`
      + (caseReport ? 'case-report' : 'export?' + exportParams.toString());
    const options = caseReport ? {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(caseReport)} : {};
    const download = () => ApexDownloads.fetch(route, options, {case_id:caseId});
    let response = await download();
    // 极少数情况下数据库连接刚恢复，立即重试一次即可读取刚保存的记录。
    if (response.status === 404) {
      await saveAskHistory(history);
      response = await download();
    }
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new Error(error.detail || `导出失败（${response.status}）`);
    }
    const blob = await readExportBlob(response, format);
    if (format === 'docx' && destination === 'case') {
      if (!caseId) throw new Error('当前回答未关联案件，请选择其他保存位置');
      const saved = await ApexDownloads.saveBlobToCase(blob, caseId);
      showToast(`已保存到案件文件夹：${saved.destination}`, 'success');
      return true;
    }
    const disposition = response.headers.get('Content-Disposition') || '';
    const utf8Match = disposition.match(/filename\*=UTF-8''([^;]+)/i);
    const filename = utf8Match ? decodeURIComponent(utf8Match[1]) : `AI法律问答.${format}`;
    const url = ApexDownloads.objectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
    showToast(`已导出 ${format === 'docx' ? 'Word' : format.toUpperCase()} 文件`, 'success');
    return true;
  } catch (error) {
    showToast(error.message || '导出失败', 'error');
    return false;
  } finally {
    if (buttonEl) {
      buttonEl.disabled = false;
      buttonEl.textContent = originalText;
    }
  }
}
