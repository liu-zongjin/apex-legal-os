// Local task details only. Native case intake supplies its own editable review.
window.StellaTaskProgress = (() => {
  const agentNames = {workbuddy:'WorkBuddy', codex:'Codex', kimi:'Kimi', harness:'DeepSeek Harness'};
  function node(tag, text='', cls='') {
    const el = document.createElement(tag);
    if (tag === 'button') el.type = 'button';
    if (cls) el.className = cls;
    el.textContent = text;
    return el;
  }
  function button(label, click, cls='btn') {
    const b = node('button', label, cls);
    b.onclick = click;
    return b;
  }
  // A stable key keeps an unfinished answer intact through progress updates.
  function questionCard(question, answer) {
    const card = node('div','','task-question');
    const options = node('div','','task-question-options');
    const actions = node('div','','task-question-actions');
    const input = node('textarea');
    input.rows = 2;
    input.placeholder = question.plan ? '补充修改意见' : '输入答复';
    input.setAttribute('aria-label',input.placeholder);
    input.hidden = question.allow_text === false;
    const choices = new Set();
    const send = button(question.plan ? '确认方案' : '提交答复', () =>
      answer({key:question.key,choices:[...choices],text:input.value.trim()}),'btn-primary');
    const update = () => {
      send.disabled = !choices.size && !input.value.trim() && !(question.plan && !options.childElementCount);
      Array.from(options.children,(b,i)=>b.setAttribute('aria-pressed',String(choices.has(i))));
    };
    for (const [i,item] of (question.options || []).entries()) {
      const option = button(item.label || String(item),()=>{
        const remove = choices.has(i);
        if (!question.multiple) choices.clear();
        if (remove) choices.delete(i);
        else choices.add(i);
        update();
      },'btn-secondary');
      if (item.description) option.append(node('small',item.description));
      options.append(option);
    }
    input.oninput = update;
    const reject = button(question.plan ? '拒绝方案' : '拒绝回答',()=>{
      answer({key:question.key,choices:[],text:'',allow:false});
    },'btn-secondary');
    actions.append(reject,send);
    card.append(node('strong',question.plan ? '请审阅方案' : question.multiple ? '请回答（可多选）' : '请回答'),
      node('p',question.title),options,input,actions);
    update();
    return card;
  }
  const fieldLabels = {
    case_no:'案号', court:'法院', number_type:'性质', handler_contact:'承办人', party_type:'类型',
    document_type:'证件', identity_code:'证件号码', address:'地址', legal_representative:'法定代表人',
    contact_person:'联系人', phone:'电话', department:'部门', organization:'单位', email:'邮箱',
    notes:'备注', amount_text:'金额', currency:'币种', calculation_basis:'计算依据', legal_basis:'法律依据'
  };
  const contactTypes = {opponent:'当事人', litigation:'诉讼', enforcement:'执行', retrial:'再审', investigation:'调查'};
  function values(data) {
    return Object.entries(data).filter(([key,val]) => fieldLabels[key] && val)
      .map(([key,val]) => fieldLabels[key] + ' ' + val).join('　');
  }
  function renderReview(task, detail, actions, confirmDraft) {
    const draft = task.draft;
    detail.append(node('h3',draft.title), node('p',[draft.case_type || '案由待补充', draft.current_stage].filter(Boolean).join(' · ')));
    for (const row of draft.case_numbers || []) detail.append(node('p',values(row)));
    detail.append(node('strong','请选择我方委托人（可多选）'));
    const checks = node('div','','wb-choices');
    const extra = node('input');
    extra.type = 'text';
    extra.maxLength = 200;
    extra.placeholder = '另填委托人姓名或单位';
    extra.setAttribute('aria-label',extra.placeholder);
    const confirm = button('确认建案', () => confirmDraft({
      clients:parties.flatMap((p,i) => p.checked ? [i] : []), extra:extra.value.trim(), unassigned:none.checked
    }), 'btn-primary');
    confirm.disabled = true;
    function check(label, info) {
      const row = node('label'), box = node('input'), span = node('span',label);
      box.type = 'checkbox';
      if (info) span.append(node('small',info));
      row.append(box,span);
      checks.append(row);
      box.onchange = toggle;
      return box;
    }
    const parties = draft.parties.map(p => check([p.role,p.name].filter(Boolean).join(' · '), values(p)));
    const none = check('暂不指定委托人');
    function toggle(event) {
      if (event.target === none && none.checked) {
        for (const p of parties) p.checked = false;
        extra.value = '';
      } else if (extra.value.trim() || parties.some(p => p.checked)) none.checked = false;
      confirm.disabled = !(parties.some(p => p.checked) || extra.value.trim() || none.checked);
    }
    extra.oninput = toggle;
    detail.append(checks,extra);
    for (const item of draft.contacts || []) {
      detail.append(node('p',[contactTypes[item.category],item.role_type || '联系人',item.name,values(item)].filter(Boolean).join(' · ')));
    }
    if (draft.claims?.length) detail.append(node('strong','请求事项'));
    for (const c of draft.claims || []) detail.append(node('p',[c.claim_code,c.claim_text,values(c)].filter(Boolean).join(' ')));
    if (draft.memo) detail.append(node('p',draft.memo));
    detail.append(node('p','确认后会按以上信息新建案件。请核对我方委托人，选错会影响案件关联。不确认就不会建案，材料原件需另行归档。'));
    actions.append(confirm);
  }
  function approvalInfo(item) {
    const {native,fields,title} = item.approval;
    if (native && item.agent === 'harness') return {
      title, action:fields['操作'] || '执行本机操作', reason:fields['原因'], command:fields['内容'],
      risk:'请核对本次操作的目标、路径和命令。允许后可能读写本机文件或向外部发送数据。',
      refusal:'仅拒绝本次操作，已完成的操作不会撤销。', button:'仅允许这一次'
    };
    if (native) return fields['说明'] || {
      title:'是否允许这次操作？', action:title, risk:'无法核实完整影响。如不清楚用途，请拒绝。',
      refusal:'不会授予这项权限，依赖它的步骤可能无法完成。', button:'确认授权'
    };
    if (fields.filing_draft) return {
      title:'将立案草稿保存到本机？', action:'保存后可在立案页面继续修改，不会写入一张网。',
      risk:'识别结果可能有误，请核对当事人、金额和附件。', refusal:'这份草稿不会保存，需要重新交回才能使用。', button:'确认保存本地草稿'
    };
    const linked = fields.case_id && fields.case_id === item.case_id && item.subject ? '“'+item.subject+'”' : '下方案件';
    if (item.kind === 'add_todo') return {
      title:'添加这条待办？', action:'将在 Stella 新增一条待办'+(fields.case_id ? '，关联'+linked : '')+'。',
      risk:'请核对事项和提醒时间，以免遗漏期限或收到错误提醒。', refusal:'不会添加待办，也不会安排这次提醒。', button:'添加待办'
    };
    if (item.kind === 'archive') return {
      title:'将这份材料归档到案件？', action:'把下方文件保存到'+linked+'。',
      risk:'选错案件会把材料放入其他案件的档案。请核对案名和文件名。', refusal:'这份文件不会归档，已经归档的材料保留。', button:'确认归档'
    };
    if (item.kind === 'save_article' || item.kind === 'notes') {
      const visit = fields.url && !fields.source_id;
      const save = !visit || fields.content;
      if (visit) return {
        title:save?'访问网页并收录文章？':'允许读取这篇网页？',
        action:'Stella 会访问下方网址获取原文。'+(save?'若网页内容不完整，可能按提供的正文直接入库。':'保存到知识库前会另请你确认。'),
        risk:'网站会收到访问请求。请检查网址是否包含私人信息或登录凭证。',
        refusal:'不会访问这个网址，无法通过该链接收录文章。', button:save?'访问并收录':'读取网页'
      };
      return {title:'收录到知识库？', action:'将'+(fields.source_id?'刚读取的原文和下方分析':'下方内容')+'存入本机知识库。',
        risk:'收录后可被检索和引用。请核对来源，并确认内容适合留存。', refusal:'本次内容不会写入知识库。', button:'确认收录'};
    }
    return {title, action:'Stella 将保存下方内容。', risk:'请核对内容和保存位置。', refusal:'本次内容不会保存。', button:'确认保存'};
  }
  function approvalPreview(item, info=approvalInfo(item)) {
    const panel = node('div','','cx-decision');
    const row = (label,text) => {
      const part = node('div','','cx-decision-row');
      part.append(node('strong',label),node('span',text));
      panel.append(part);
    };
    if (info.scope) panel.append(node('small',info.scope));
    row('要做什么',info.action);
    if (info.targets?.length) {
      const list = node('ul');
      for (const target of info.targets) list.append(node('li',target));
      panel.append(list);
    }
    if (info.plugin) row('插件原话',info.plugin);
    if (info.reason) row((agentNames[item.agent] || 'Codex')+' 的说明',info.reason);
    row('可能的风险',info.risk);
    row('如果拒绝',info.refusal);
    if (item.approval.native) {
      if (info.command) {
        const command = node('code',info.command,'cx-command');
        command.tabIndex = 0;
        command.setAttribute('aria-label','实际请求内容');
        panel.append(command);
      }
      const more = node('details','','cx-request-details');
      panel.classList.add('cx-preview');
      const details = item.approval.fields['操作详情'];
      if (details) {
        more.append(node('summary','查看技术详情'),node('pre',details));
        panel.append(more);
      }
      return panel;
    }
    const filing = window.StellaFilingReview;
    const labels = {...fieldLabels, ...filing.labels, title:'标题', remind_at:'提醒时间', case_id:'关联案件编号',
      filename:'文件名', content:'正文', summary:'摘要', source:'来源', url:'网页链接', source_url:'来源链接',
      claims:'关联知识', toc:'智能目录', intent:'收录方式', source_id:'原文编号', offset:'原文位置', author:'作者',
      published_at:'发布时间', tags:'标签', no_claims_reason:'未提取结论的原因', level:'标题层级', issue_title:'法律问题',
      statement:'核心结论', claim_type:'结论类型', evidence:'依据', quote:'引文', paragraph_index:'原文段号',
      stance:'立场', domain:'专业领域', conditions:'适用条件', exceptions:'例外', procedural_stage:'程序阶段',
      jurisdiction:'管辖地区', court_level:'法院层级', authority_type:'依据类型', authority_level:'效力层级',
      valid_from:'生效日期', valid_to:'失效日期', error:'失败原因'};
    const options = {...filing.options, intent:{explicit:'明确收录',auto:'自动判断'},
      claim_type:{rule:'规则',exception:'例外',procedure:'程序',risk:'风险',practice:'实务'},
      stance:{supports:'支持',opposes:'反对',limits:'限定',background:'背景'}};
    const preview = node('div','','cx-preview');
    preview.tabIndex = 0;
    preview.setAttribute('role','region');
    preview.setAttribute('aria-label',item.approval.title);
    const draft = item.approval.fields.filing_draft;
    function empty(value) {
      if (value && typeof value === 'object') return Object.values(value).every(empty);
      return value == null || (typeof value === 'string' && !value.trim());
    }
    function field(parent,key,value,caption) {
      if (draft && empty(value)) return;
      const label = caption || (Object.hasOwn(labels,key) ? labels[key] : key);
      if (value && typeof value === 'object' && Object.keys(value).length) {
        if (Array.isArray(value)) {
          value.forEach((entry,i) => field(parent,key,entry,label + (value.length > 1 ? ' ' + (i+1) : '')));
          return;
        }
        const group = node('div','','cx-group');
        const file = Number.isInteger(value.file_id) && item.names?.[value.file_id-1];
        if (file) group.append(node('strong','材料 ' + value.file_id + ' · ' + file));
        else if (key !== 'filing_draft') group.append(node('strong',label));
        for (const [name,part] of Object.entries(value)) {
          if (name === 'file_id' && file) continue;
          field(group,name,part,name === 'title' && key === 'legal_representative' ? '职务' : '');
        }
        parent.append(group);
        return;
      }
      let text = value == null || value === '' ? '未填写' : typeof value === 'object' ? '无' : String(value);
      if (typeof value === 'boolean') text = value ? '是' : '否';
      if (Object.hasOwn(options,key) && Object.hasOwn(options[key],text)) text = options[key][text];
      if (key === 'review_notes') text = filing.note(text);
      if (key === 'nationality' && filing.isEthnicity(text)) text += '（这是民族，请核对国别或地区）';
      const row = node('div','','cx-field');
      row.append(node('span',label),node('span',text));
      parent.append(row);
    }
    for (const [key,value] of Object.entries(item.approval.fields)) {
      if (key !== 'filing_draft') {
        if (key !== 'source_id' && key !== 'offset') field(preview,key,value);
        continue;
      }
      const {review_notes=[], ...details} = value;
      const decisions = [...new Set(review_notes.map(note => note.trim()).filter(Boolean))];
      if (decisions.length) field(preview,'review_notes',decisions);
      field(preview,key,details);
    }
    panel.append(preview);
    return panel;
  }

  const retryText = '请沿用本次材料，按上次校验结果修正并重新交回立案草稿，供我核对。';
  function retryFiling(task) {
    return {text:retryText, retry_filing:task.revision};
  }
  function describe(task, agent) {
    const filing = task.kind === 'filing';
    const files = task.files || (task.names || []).map(name => ({name}));
    const total = files.reduce((n,file) => n + (file.total || 0),0);
    const read = files.reduce((n,file) => n + (file.read || 0),0);
    const complete = files.filter(f => f.total && f.total === f.read).length;
    const attachments = files.filter(f => f.attachment_only).length;
    const counts = attachments ? '已提供 ' + complete + ' / ' + (files.length - attachments) + ' 份 · 仅作附件 ' + attachments + ' 份' :
      total ? (filing || task.whole ? '已提供 ' : '已读取 ') + complete + ' / ' + files.length + ' 份材料' : files.length ? '已选 ' + files.length + ' 份材料' : '文字任务';
    const last = files[task.last_file-1];
    const material = last ? '最近读取 · ' + last.name :
      task.search_count ? '已检索材料文字，正在核对原文。' : task.directory_read ? '已查看材料目录，等待读取原文。' : counts;
    const progress = {files, counts, read, total, material};
    function stage(title, text, busy=false) { return {...progress, title, text, busy}; }
    if (task.state === 'preparing') return stage('正在准备立案材料',counts + '，正在核对所选文件和立案类型。',true);
    if (task.state === 'failed') return stage('任务未完成',task.result || '请在任务中心查看详情。');
    if (task.state === 'cancelled') return stage('任务已取消','已停止本次任务，已保存的记录保留。');
    if (task.state === 'done') return stage(filing ? '正在打开本地立案草稿' : '案件已创建', '正在读取已保存的记录。');
    if (task.approval) return stage(approvalInfo(task).title,'请核对下方内容后再决定。');
    if (task.question) return stage(task.question.plan ? '请审阅方案' : '等待答复','请在下方作出选择。');
    if (task.state === 'review') return stage('请核对建案草稿','请核对我方委托人，选错会影响案件关联。不确认就不会创建案件。');
    if (filing && task.phase === '未收到草稿') return stage('未收到可核对的立案草稿',
      '本轮已结束。点「重新交回草稿」沿用本次材料。如需补充信息，可返回本次任务回复。');
    if (filing && task.phase === '已拒绝保存') return stage('未保存立案草稿','你已拒绝保存。本次没有写入一张网。');
    if (filing && task.phase === '正在重新交回草稿') return stage(task.phase,agent+' 正在原会话中处理，无需重新选择材料。',true);
    if (filing && task.phase === '正在重连') return stage(agent+' 正在重连','本轮尚未结束，恢复连接后将自动继续。',true);
    if (task.phase === '等待回复') return stage('等待你的回复','请返回本次对话补充信息，回复后可继续在这里查看。');
    if (task.state === 'waiting') return agent === 'WorkBuddy'
      ? stage('等待 WorkBuddy 领取','请在 WorkBuddy 点击发送。已发送时请稍候，领取后这里会自动更新。')
      : stage(task.phase || '正在连接 '+agent,counts,true);
    const subject = filing ? '立案材料' : '建案材料';
    if (task.phase?.startsWith('正在整理' + subject)) return stage(task.phase,
      '正在合并正文和页图，送达后更新进度。',true);
    if (task.phase?.startsWith('正在核对' + subject)) return stage(task.phase,
      read < total ? counts + '，下一批将自动提供。' : '待识别材料已全部提供，等待 '+agent+' 交回草稿。',true);
    if (task.phase === '正在准备下一批' + subject) return stage(task.phase,counts,true);
    if (task.phase === '交回处理结果') return stage('正在交回识别结果','Stella 正在核对草稿内容。',true);
    if (task.whole && total && read === total) return stage('已提供整份材料',counts+'，等待 '+agent+' 核对原文并交回草稿。',true);
    if (total && read < total) return stage('正在阅读' + (filing ? '立案' : '案件') + '材料',material,true);
    return stage(filing ? '正在提取立案信息' : '正在整理案件信息',
      (total ? filing ? '待识别材料已全部提供，仍需核对原文。' : '所选材料已全部读取。' : '') + '等待 ' + agent + ' 交回' + (filing ? '立案数据。' : '当事人、案号及建案草稿。'), true);
  }

  function watch(host, {update, complete, dispose, reviewCase}) {
    const frame = window.frameElement;
    const ref = frame.stellaTask;
    if (!Object.hasOwn(agentNames,ref.agent)) throw new Error('请返回任务中心核对本次任务。');
    const agent = agentNames[ref.agent];
    const back = button(ref.id ? '返回本次任务' : '返回任务中心', () => parent.StellaReturnToTask(ref));
    const actions = node('div','','task-controls');
    const message = node('p','','task-feedback');
    message.setAttribute('role','status');
    const review = node('div','','task-review');
    const list = node('details','','task-files');
    const summary = node('summary');
    const rows = node('ol');
    list.append(summary,rows);
    const updates = node('section','','task-updates');
    const heading = node('div','','task-agent');
    const logo = node('img');
    logo.src = '/static/' + ref.agent + '-brand.png';
    logo.alt = '';
    const name = node('strong',agent);
    heading.append(logo,name,back);
    host.classList.add('task-native');
    host.append(heading,list,updates,review,actions,message);
    let timer, stopped=false, saving=false, loading=false, known='', previous='', fileKey='', delay=1000;
    let version=0, whole=false, files=[], filesVersion='', pending=null;
    const current = () => !stopped && frame.stellaTask === ref && host.isConnected;
    function stop() {
      if (stopped) return;
      stopped=true;
      clearTimeout(timer);
      unsubscribe();
      if (frame.stellaTask === ref) delete frame.stellaTask;
      dispose?.();
    }
    const unsubscribe = ApexLifecycle.onChange(active => {
      clearTimeout(timer);
      if (active) void poll();
    });
    async function request(op,fields) {
      const res = await fetch('/api/'+ref.agent+'/tasks/'+op,{method:'POST',cache:'no-store',
        headers:{'X-Stella-Tasks':'1','Content-Type':'application/json'},body:JSON.stringify({id:ref.id,...fields})});
      const data = await res.json().catch(()=>null);
      if (!res.ok || !data) throw Object.assign(new Error(typeof data?.detail === 'string' ? data.detail : '暂时无法读取任务。'),{status:res.status});
      return data;
    }
    async function act(op, fields) {
      if (!current() || saving) return;
      ++version;
      saving=true;
      clearTimeout(timer);
      host.inert=true;
      message.textContent = op === 'confirm' ? '正在建案…' : op === 'reply' ? '正在请求重新交回…' : '正在提交选择…';
      try {
        const updated = await request(op,fields);
        if (!current()) return;
        if (op === 'reply') parent.StellaTrackWorkBuddy?.(updated);
        message.textContent='';
        // A reply or approval must be checked against a fresh server snapshot.
        previous='';
      } catch (err) {
        if (current()) {
          message.textContent=err.message;
          if (op === 'confirm') message.scrollIntoView({block:'nearest'});
        }
      } finally {
        saving=false;
        host.inert=false;
        if (current()) void poll();
      }
    }
    function cancelTask() {
      const original = Array.from(actions.children);
      actions.replaceChildren(button('确认取消任务',()=>act('cancel',{})),button('继续保留',()=>{
        actions.replaceChildren(...original);
        message.textContent='';
      }));
      message.textContent='取消后停止本次交接，未保存的结果可能丢失。已读取的内容和已保存的记录无法撤回。选择继续保留，任务会维持原状。';
    }
    function showControls(task,key) {
      if (known === key) return;
      known=key;
      actions.replaceChildren();
      review.replaceChildren();
      message.textContent='';
      if (task.approval) {
        const info = approvalInfo(task);
        review.append(approvalPreview(task,info));
        const decide = allow => act('approve',{key:task.approval.key, allow});
        actions.append(button('拒绝',()=>decide(false)), button(info.button,()=>decide(true),'primary'));
      } else if (task.question) {
        review.append(questionCard(task.question,fields=>act('answer',fields)));
      } else if (task.state === 'review' && task.draft) {
        reviewCase(task.draft,review,fields=>act('confirm',fields));
      } else if (task.kind === 'filing' && task.phase === '未收到草稿') {
        actions.append(button('重新交回草稿',()=>act('reply',retryFiling(task)),'primary'));
      }
      if (!task.approval && ['waiting','reading','review'].includes(task.state)) {
        actions.prepend(button('取消任务',cancelTask));
      }
    }
    function renderFiles() {
      if (!list.open) return;
      const existing = rows.children;
      for (const [i,file] of files.entries()) {
        let row = existing[i];
        if (!row) {
          row = node('li');
          row.append(node('span',(i+1)+'　'+file.name),node('small'));
          rows.append(row);
        }
        const status = file.attachment_only ? 'attachment' : String(file.read);
        if (row.dataset.read === status) continue;
        row.dataset.read = status;
        row.lastChild.textContent = file.attachment_only ? '仅作附件' : !file.total ? '已选择' : file.read === file.total ? (ref.kind === 'filing' || whole ? '已提供' : '已读取') :
          file.read ? file.read+' / '+file.total+' 段' : '待读取';
        row.classList.toggle('read', !!file.read);
      }
    }
    list.ontoggle = renderFiles;
    function paint(task) {
      whole=!!task.whole;
      const info = describe(task,agent);
      if (task.state === 'waiting' && ref.launchError) {
        info.title='打开 '+agent+' 失败';
        info.text=ref.launchError+' 请返回本次任务重试。';
      }
      const model = task.requested_model ? '预选 ' + task.requested_model : task.model;
      name.textContent = task.state==='review' ? '由 '+agent+' 生成' : [agent,model].filter(Boolean).join(' · ');
      logo.hidden = task.state==='review';
      const key = task.file_version || 'empty';
      if (key !== fileKey) {
        summary.textContent = info.counts;
        list.hidden = !info.files.length;
        if (!fileKey) list.open = info.files.length <= 6;
        fileKey=key;
        if (list.hidden) rows.replaceChildren();
        else renderFiles();
      }
      if (task.state==='review') list.hidden=true;
      const lines = (task.updates || task.chat || []).filter(x=>x.who===ref.agent && x.text.trim()).slice(-2);
      updates.replaceChildren(...lines.map(x=>node('p',x.text)));
      updates.hidden=!lines.length || task.state==='review' || (task.kind==='filing' && task.phase!=='未收到草稿');
      const retry = task.kind === 'filing' && task.phase === '未收到草稿';
      const next = task.approval_key || task.approval?.key || task.question?.key || (retry ? 'retry-'+task.revision : task.state);
      if (known !== next) {
        if (next === 'review' || task.approval || task.question || retry) list.open=false;
        showControls(task,next);
      }
      update(info,task,agent);
    }
    async function poll() {
      if (!current()) return stop();
      if (loading || saving || !ApexLifecycle.active) return;
      clearTimeout(timer);
      loading=true;
      const expected = version;
      try {
        if (ref.ready) {
          const pending = {kind:ref.kind,filing_kind:ref.type,files:ref.names.map(name=>({name,read:0}))};
          files = pending.files;
          paint({...pending,state:'preparing'});
          const result = await ref.ready;
          if (!current()) return stop();
          if (result.error) {
            paint({...pending,state:'failed',result:result.error});
            return stop();
          }
          delete ref.ready;
          delete ref.names;
          back.textContent = '返回本次任务';
          if (!ApexLifecycle.active) return;
        }
        const task=await request('details',{progress:true,known,known_files:filesVersion});
        if (!current() || expected !== version) return;
        if (task.kind !== ref.kind || task.id !== ref.id || (task.agent || 'workbuddy') !== ref.agent)
          throw Object.assign(new Error('任务已变更，请返回任务中心核对。'),{status:409});
        if (task.file_version && !task.files) task.files=files;
        else {
          files=task.files || [];
          filesVersion=task.file_version || '';
        }
        if (task.approval_key && !task.approval && pending?.key === task.approval_key) task.approval=pending;
        pending=task.approval || null;
        const signature = JSON.stringify([ref.launchError,task.state,task.phase,task.file_version,task.last_file,task.search_count,task.directory_read,task.model,task.revision,task.approval?.key,task.question?.key]);
        if (message.dataset.retry) { message.textContent=''; delete message.dataset.retry; }
        if (signature !== previous) {
          paint(task);
          previous=signature;
        }
        if (['done','cancelled','failed'].includes(task.state)) parent.StellaTaskResultSeen?.(frame);
        if (task.state === 'done') {
          await complete(task.receipt);
          return stop();
        }
        if (['failed','cancelled'].includes(task.state)) return stop();
        delay = task.state === 'review' || task.approval || task.question || task.phase === '等待回复' ? 3000 : 950;
      } catch (err) {
        if (!current() || expected !== version) return;
        if ([401,403,404,409,422].includes(err.status)) {
          paint({kind:ref.kind,state:'failed',result:err.message});
          return stop();
        }
        message.dataset.retry='1';
        message.textContent='暂时无法更新，正在重试。'+err.message;
        delay=3500;
      } finally {
        loading=false;
        if (!current()) stop();
        else if (!saving && ApexLifecycle.active) timer=setTimeout(poll,expected === version ? delay : 0);
      }
    }
    void poll();
    return {stop};
  }
  function entries(info,task) {
    const statuses=(task.updates || task.chat || []).filter(line=>line.who==='status').map(line=>line.text);
    const rows=[info.title];
    const events = (task.read_events || []).slice().reverse();
    if (task.last_file && info.files.length && events[0]?.file !== task.last_file) rows.push(info.material);
    for (const {time,file} of events) {
      if (info.files[file-1]) rows.push(time+(task.kind==='filing'||task.whole?'　已提供 · ':'　已读取 · ')+info.files[file-1].name);
    }
    if (task.search_count) rows.push('已检索材料文字 · '+task.search_count+' 批');
    if (task.directory_read) rows.push('已查看材料目录');
    rows.push(...statuses.reverse());
    const attachments = info.files.filter(f=>f.attachment_only).length;
    if (attachments) rows.push(attachments+' 份执行依据仅作附件，未将正文或页图交给 AI');
    if (info.files.length) rows.push('已选择 '+info.files.length+' 份材料');
    return rows.filter((text,i) => text!==rows[i-1]);
  }
  return {agentNames,watch,questionCard,renderReview,approvalInfo,approvalPreview,entries,retryFiling};
})();
