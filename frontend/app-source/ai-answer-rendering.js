
// ── 渲染历史记录到聊天区 ───────────────────────

function currentAskWelcomeText() {
  // 根据上下文生成不同的欢迎语（称呼与首页侧边栏顶部一致）
  let userName = '新用户';
  try { userName = localStorage.getItem('greeting_username') || '新用户'; } catch (e) {}
  userName = escapeHtml(userName);
  let welcomeText = `${_getTimeGreeting()}${userName}，我可以为你做什么？`;
  if (askContext?.type === 'public_web_cases') {
    welcomeText = '输入法律争议即可按所选来源检索，无需选择案件或文件。核对裁判原文后，可生成标准版、紧凑版或专题版 Word 报告。';
  } else if (askContext?.caseHub) {
    welcomeText = '可以直接围绕本案提问，也可以从预置问题开始。回答会标注来源，方便回到原文核对。';
  } else if (askContext?.type === 'combined') {
    welcomeText = `${userName}，当前同时基于 ${escapeHtml(askCombinedSummary(askContext))} 回答。同一争点上不同来源的说法会并列标注并注明出处，点击回答依据可回到原文。`;
  } else if (askContext?.type === 'fada') {
    welcomeText = `${userName}，当前仅基于法答网「${escapeHtml(askContext.title || '全部答问')}」回答，可点击回答依据返回原文。`;
  } else if (askContext?.type === 'case_database') {
    welcomeText = askContext.caseId ? `${userName}，当前围绕“${escapeHtml(askContext.caseTitle || '所选案件')}”查询。可以了解进展、核对一张网资料，并从回答整理待办。` : `${userName}，可以查询全部案件及一张网已同步资料，包括案件细节、跨案件统计、开庭、待办、费用和送达消息。`;
  } else if (askContext && askContext.type === 'article') {
    welcomeText = `${userName}，当前仅针对文章《${escapeHtml(askContext.title)}》回答，请提问。`;
  } else if (askContext && askContext.type === 'tag') {
    welcomeText = `${userName}，当前仅针对标签「${escapeHtml(askContext.tag)}」下的文章回答，请提问。`;
  } else if (askContext && askContext.type === 'category') {
    welcomeText = `${userName}，当前仅针对「${escapeHtml(askContext.catName)}」目录下的文章回答，请提问。`;
  } else if (askContext && askContext.type === 'domain') {
    welcomeText = `${userName}，当前仅针对领域「${escapeHtml(askContext.domain)}」下的文章回答，请提问。`;
  } else if (askContext && askContext.type === 'author') {
    welcomeText = `${userName}，当前仅针对作者「${escapeHtml(askContext.author)}」的文章回答，请提问。`;
  } else if (askContext && askContext.type === 'section') {
    const sectionLabels = { allDomain: '全部专业领域', allAuthor: '全部作者', allCustomLib: '自定义库' };
    welcomeText = `${userName}，当前基于「${escapeHtml(sectionLabels[askContext.section] || askContext.section)}」下的所有文章回答，请提问。`;
  } else if (askContext && askContext.type === 'case_files') {
    const scope = askCaseScopeLabel(askContext) || `所选 ${Number(askContext.files?.length || 0)} 个本地文件`;
    welcomeText = `${userName}，当前回答范围为“${escapeHtml(askContext.caseTitle || '当前案件')}”的${scope}。${askContext.includeAuthoritative ? ' 已启用权威法律来源。' : ''}${askContext.includePublicWeb ? ' 已启用一般互联网。' : ''}`;
  } else if (askContext && askContext.type === 'local_attachments') {
    welcomeText = `${userName}，当前基于选中的 ${Number(askContext.files?.length || 0)} 个本地文件回答；需要外部检索时请在问题中说明。`;
  }

  const files = askContext?.type === 'combined' ? askContext.files : askContext;
  if (files?.type === 'case_files' && askCaseReadMode(files)) {
    const hint = askCaseReadMode(files) === 'full'
      ? '全卷审阅会分批向所选模型发送材料，耗时和费用可能较高。'
      : '智能检索会向所选模型发送候选文件的相对路径和相关片段，按需查阅，未必覆盖全卷。';
    return askContext?.caseHub ? `可围绕本案提问，也可选择预置问题。${hint}` : `${welcomeText}<br>${hint}`;
  }
  return welcomeText;
}

window.addEventListener('apex:appearance-changed',()=>{
  const welcome=document.querySelector('#ask-chat-area .ask-welcome p');
  if(welcome)welcome.innerHTML=currentAskWelcomeText();
});

function renderAskHistory() {
  const chatArea = document.getElementById('ask-chat-area');
  if (!chatArea) return;
  closeCaseHubPresetPicker();
  chatArea.innerHTML = '';
  syncAskConversationView(false);
  renderCaseHubQuestions();

  const history = loadAskHistory();

  const welcomeText = currentAskWelcomeText();

  if (history.length === 0) {
    chatArea.innerHTML = `
      <div class="ask-welcome">
        <div class="ask-welcome-badge">
          <img class="ask-welcome-logo" id="ask-welcome-brand-logo" alt="" aria-hidden="true" />
        </div>
        <p>${welcomeText}</p>
        ${askContext?.type === 'case_database' ? renderCaseAiShortcuts() : askContext?.type === 'public_web_cases' ? `
        <div class="ask-suggestion-grid">
          <button type="button" onclick="useAskSuggestion('请对照支持与反向裁判，说明认定标准有何区别。')">对照正反裁判</button>
          <button type="button" onclick="useAskSuggestion('请优先查找最高人民法院和高级人民法院的裁判。')">优先检索高层级法院</button>
          <button type="button" onclick="useAskSuggestion('请检索近三年作出的相关裁判，逐案列明案号和关键理由。')">限定近三年</button>
        </div>` : askContext?.caseHub ? '' : `
        <div class="ask-suggestion-grid">
          <button type="button" onclick="useAskSuggestion('请总结当前知识范围内的核心法律规则，并列出主要依据。')">总结核心规则</button>
          <button type="button" onclick="useAskSuggestion('请梳理当前问题可能涉及的法律依据、司法解释和裁判要点。')">梳理法律依据</button>
          <button type="button" onclick="useAskSuggestion('请列出当前知识范围内可能存在的争议观点与实务风险。')">分析争议与风险</button>
        </div>`}
      </div>`;
    updateCaseAiShortcutToolbar();
    renderBrandLogo();
    return;
  }

  // 渲染所有历史消息
  history.forEach(record => {
    _renderOneMessage(chatArea, record);
  });
  updateCaseAiShortcutToolbar();
  syncAskConversationView();
  chatArea.scrollTop = chatArea.scrollHeight;
}


/** Only hide a source block when its downloadable artifact can actually render. */
function getAskArtifactPresentation(content, artifacts) {
  const validFormats = new Set(['html', 'svg', 'md', 'txt', 'csv', 'json']);
  const valid = Array.isArray(artifacts) ? artifacts.filter(item =>
    item && validFormats.has(item.format) && typeof item.filename === 'string' &&
    typeof item.content === 'string' && item.content.trim()) : [];
  let display = String(content || '');
  for (const item of valid) if (typeof item.source === 'string' && item.source) display = display.replace(item.source, '');
  return {artifacts: valid, display: display.trim() || (valid.length ? '已生成可下载文件。' : '未收到有效回答或可下载文件，请重新生成。')};
}

function setAskCitationsExpanded(citedEl, expanded) {
  const more = citedEl?.querySelector('.ask-cited-more');
  const toggle = citedEl?.querySelector('.ask-cited-label');
  if (!more || !toggle) return Promise.resolve();
  const startHeight = more.getBoundingClientRect().height;
  more.getAnimations().forEach(animation => animation.cancel());
  citedEl.classList.toggle('collapsed', !expanded);
  toggle.setAttribute('aria-expanded', String(expanded));
  toggle.querySelector('span').textContent = expanded ? '收起' : '展开';
  more.inert = !expanded;
  more.setAttribute('aria-hidden', String(!expanded));
  const endHeight = more.getBoundingClientRect().height;
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches || startHeight === endHeight) return Promise.resolve();
  const animation = more.animate([{height: `${startHeight}px`}, {height: `${endHeight}px`}], {
    duration: 260, easing: 'cubic-bezier(.2, .8, .2, 1)',
  });
  return animation.finished.catch(() => {});
}

// Keep the form outside the source button. Never use the active conversation as its destination.
function appendAskCitationReview(parent, record, citation) {
  const historyKey = record.contextUsage.history_key;
  const panel = document.createElement('div');
  panel.className = 'ask-citation-review';
  panel.innerHTML = '<button type="button" aria-expanded="false">纠正依据</button>';
  parent.appendChild(panel);
  const toggle = panel.firstElementChild;
  toggle.onclick = () => {
    const open = toggle.getAttribute('aria-expanded') !== 'true';
    toggle.setAttribute('aria-expanded', String(open));
    toggle.textContent = open ? '收起纠正' : '纠正依据';
    const existing = panel.querySelector('form');
    if (existing) { existing.hidden = !open; return; }
    const form = document.createElement('form');
    form.noValidate = true;
    form.innerHTML = `
      <fieldset><legend>需要核对的内容</legend>
        <div class="ask-review-reasons">
          <label><input type="radio" name="reason" value="obligation">约定与实际履行</label>
          <label><input type="radio" name="reason" value="speaker">当事人陈述与法院认定</label>
          <label><input type="radio" name="reason" value="date">落款与送达</label>
          <label><input type="radio" name="reason" value="event">合同或期次不符</label>
          <label><input type="radio" name="reason" value="other" checked>其他</label>
        </div>
        <label>纠正意见（必填，最多 300 字）<textarea name="note" rows="3" maxlength="300" required></textarea></label>
        <label class="user-memory-request-toggle"><input type="checkbox" name="repeat">本案再次使用同一原文时核对</label>
        <div>默认仅标注本条。意见保存在本机「案件背景」，不会发给模型。开启后，原文一致时仅向模型提供核对类型。</div>
        <div class="user-memory-actions"><button type="submit" class="btn-primary" disabled>保存纠正</button></div>
      </fieldset><div role="status" aria-live="polite"></div>`;
    panel.appendChild(form);
    const fields = form.querySelector('fieldset');
    const status = form.querySelector('[role="status"]');
    const save = form.querySelector('button[type="submit"]');
    const note = form.elements.note;
    note.oninput = () => { save.disabled = !note.value.trim() || Array.from(note.value).length > 300; };
    form.onsubmit = async event => {
      event.preventDefault();
      if (fields.disabled || save.disabled) return;
      const repeat = form.elements.repeat.checked;
      const body = JSON.stringify({history_key:historyKey, message_id:record.id, review_key:citation.review_key,
        reason:form.elements.reason.value, note:note.value.trim(), repeat});
      toggle.disabled = fields.disabled = true;
      status.textContent = '正在保存…';
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 12000);
      try {
        await askHistorySaveQueues.get(historyKey);
        if (!panel.isConnected || getAskHistoryKey(askContext) !== historyKey) {
          status.textContent = '对话已切换，请回到原回答再保存。';
          return;
        }
        const response = await fetch('/api/ai-context/citation-review', {
          method:'POST', headers:{'Content-Type':'application/json'}, body, signal:controller.signal
        });
        const data = await response.json();
        if (!response.ok) {
          status.textContent = typeof data.detail === 'string' ? data.detail : '未保存纠正，请核对后重试。';
          return;
        }
        if (!data.id || !data.version) throw new Error();
        status.textContent = (repeat ? '已保存，本案再次使用同一原文时会核对。' : '已保存，仅标注本条。')
          + '可在「长期记忆」的「案件背景」中停用或删除。';
        panel.replaceChildren(status);
      } catch {
        status.textContent = '未能确认保存结果，请先在「长期记忆」的「案件背景」中查看。';
      } finally {
        clearTimeout(timer);
        toggle.disabled = fields.disabled = false;
      }
    };
  };
}

/** 渲染单条消息（含删除按钮） */
function _renderOneMessage(chatArea, record) {
  const { id, role, content, sources, citedSources, askContext: ctx, reasoning, isReasoningModel } = record;
  const msgEl = document.createElement('div');
  msgEl.className = `ask-msg ask-msg-${role}`;
  msgEl.dataset.msgId = id;

  // 上下文标签（AI 消息才显示）
  if (role === 'ai' && ctx) {
    const ctxTag = document.createElement('div');
    ctxTag.className = 'ask-msg-article-tag';
    if (ctx.type === 'article') {
      ctxTag.textContent = `针对《${ctx.title || ''}》`;
    } else if (ctx.type === 'tag') {
      ctxTag.textContent = `标签「${ctx.tag || ''}」`;
    } else if (ctx.type === 'category') {
      ctxTag.textContent = `目录「${ctx.catName || ''}」`;
    }
    msgEl.appendChild(ctxTag);
  }

  // 创建内容容器，包含气泡和引用来源
  const contentContainer = document.createElement('div');
  contentContainer.className = 'ask-msg-content';

  if (role === 'ai' && record.contextUsage) {
    const contextButton = document.createElement('button');
    contextButton.className = 'ask-capability-map-btn ai-context-usage';
    contextButton.type = 'button';
    const used = record.contextUsage.items || [];
    contextButton.textContent = `上下文：${used.filter(i => i.type === 'memory').length} 条记忆 · ${used.filter(i => i.type === 'summary').length} 份摘要 · ${used.filter(i => i.type === 'recall').length} 条历史`;
    contextButton.onclick = () => window.openAiContext(record.contextUsage);
    contentContainer.appendChild(contextButton);
  }
  const bubble = document.createElement('div');
  bubble.className = `ask-msg-bubble${role === 'ai' ? ' ask-markdown' : ''}`;
  const presentation = role === 'ai' ? getAskArtifactPresentation(content, record.artifacts) : null;
  bubble.innerHTML = role === 'ai'
    ? renderAskMarkdown(ctx?.type === 'case_database' ? cleanCaseAiContent(presentation.display) : presentation.display)
    : escapeHtml(content || '').replace(/\r?\n/g, '<br>');
  contentContainer.appendChild(bubble);
  if (role === 'ai') renderAskArtifacts(contentContainer, {...record, artifacts: presentation.artifacts});

  if (role === 'ai') {
    const actions = document.createElement('div');
    actions.className = 'ask-msg-actions';
    const addAction = (label, run, className = '', parent = actions) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = className;
      button.textContent = label;
      button.addEventListener('click', () => run(button));
      parent.appendChild(button);
    };
    const judgments = (citedSources?.length ? citedSources : sources) || [];
    const savedCases = ctx?.type === 'public_web_cases' && judgments.some(item => item?.source_type === 'public_case');
    if (savedCases) {
      bubble.querySelectorAll('button[data-wiki-url],a[href]').forEach(link => {
        if (link.textContent.trim() !== '查看原文') return;
        const url = link.dataset.wikiUrl || link.getAttribute('href');
        const position = judgments.findIndex(item => item?.source_type === 'public_case' && item.url === url);
        if (position < 0) return;
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'btn-secondary';
        button.textContent = '查看原文';
        button.onclick = () => openSavedPublicCase(record, position, button);
        link.replaceWith(button);
      });
    }
    if (judgments.some(item => item?.report_case) || (savedCases && content.includes('法院说理：\n> ') && content.includes('[查看原文]('))) {
      const createReport = button => openAskCaseReport(record, button);
      if (content.length > 900) {
        const header = document.createElement('div');
        header.className = 'ask-msg-actions ask-report-heading';
        addAction('生成检索报告', createReport, 'ask-report-action', header);
        header.append('可选取本次检索的裁判原文');
        contentContainer.insertBefore(header, bubble);
      }
      addAction('生成检索报告', createReport, 'ask-report-action');
    } else if (ctx?.type === 'public_web_cases' && record.contextEligible !== false) {
      const notice = document.createElement('div');
      notice.className = 'ask-report-note';
      notice.textContent = '本次没有通过报告核验的引文。检索与核验记录可查看已查来源和待核线索。';
      contentContainer.appendChild(notice);
    }
    addAction('复制回答', button => copyAskAnswer(id, button));
    addAction('导出 MD', button => exportAskAnswer(id, 'md', button));
    addAction('导出 Word', button => openAskWordExportModal(id, button));
    addAction('重新生成', () => regenerateAskAnswer(id));
    if (ctx?.type === 'public_web_cases' && record.contextEligible !== false) {
      addAction('MCP 补查', () => offerAskCaseSupplement(id));
    }
    const caseId = Number(record.caseLink?.caseId || 0);
    if (caseId) {
      addAction(`已关联 · ${record.caseLink.caseTitle || '案件'}`, () => openCaseResearchForCase(caseId, 'qa'), 'ask-case-linked');
    } else {
      addAction('关联案件', () => openAskCaseLinkModal(id));
    }
    if (ctx?.type === 'case_database') addAction('整理为待办', () => openCaseAiWorkModal('todo', id));
    contentContainer.appendChild(actions);
  }

  // ── 可审计的检索与核验记录（不展示模型内部思维链）─────────
  if (role === 'ai' && reasoning) {
    const reasoningEl = document.createElement('div');
    reasoningEl.className = 'ask-reasoning';
    reasoningEl.innerHTML = `
      <div class="ask-reasoning-toggle" onclick="toggleReasoning(this)">
        <svg width="12" height="12" viewBox="0 0 12 12"><path d="M4 2l4 4-4 4" stroke="currentColor" stroke-width="1.5" fill="none"/></svg>
        检索与核验记录
      </div>
      <div class="ask-reasoning-content">${escapeHtml(reasoning)}</div>`;
    contentContainer.appendChild(reasoningEl);
  }

  // ── 引用来源卡片（AI 消息，有 cited_sources 时显示）─────────
  const cited = citedSources || [];
  if (role === 'ai' && cited.length > 0) {
    const citedEl = document.createElement('div');
    citedEl.className = `ask-cited-sources${cited.length > 1 ? ' collapsed' : ''}`;
    const label = document.createElement(cited.length > 1 ? 'button' : 'div');
    label.className = 'ask-cited-label';
    const candidateOnly = cited.every(item => item.citation_status === 'candidate');
    const groupName = candidateOnly ? '检索所得材料' : cited.some(item => item.citation_status === 'cited') ? '文中引用' : '回答依据';
    const verified = !candidateOnly && cited.every(item => item.verified);
    label.textContent = `${groupName}（${cited.length} 条${verified ? '已核验原文' : ''}）`;
    if (cited.length > 1) {
      const toggleText = document.createElement('span');
      toggleText.textContent = '展开';
      label.appendChild(toggleText);
      label.type = 'button';
      label.setAttribute('aria-expanded', 'false');
      label.onclick = () => setAskCitationsExpanded(citedEl, citedEl.classList.contains('collapsed'));
    }
    citedEl.appendChild(label);
    const more = document.createElement('div');
    more.className = 'ask-cited-more';
    more.inert = true;
    more.setAttribute('aria-hidden', 'true');
    cited.forEach((source, citedIdx) => {
      const cs = normaliseCaseDatabaseCitation(source);
      const card = document.createElement('div');
      card.className = 'ask-cited-card';
      card.dataset.citeIndex = String(citedIdx);
      if (cs.id) card.dataset.citeId = cs.id;
      if (cs.verified) card.classList.add('verified');
      const titleLine = document.createElement('div');
      titleLine.className = 'ask-cited-card-title';
      const caseFile = cs.source_type === 'local_file';
      const wordFile = caseFile && /\.docx$/i.test(cs.source);
      const heading = wordFile && /^提取文本片段\s*\d+（未取得原件页码或段落位置）$/.test(cs.heading || cs.locator)
        ? (cs.citation_span_version >= 2 ? 'Word 原文' : '已保存的片段') : cs.heading || cs.locator;
      const location = heading
        ? ` · ${heading}`
        : (cs.paragraph_index ? ` · 第 ${cs.paragraph_index} 段` : '');
      titleLine.textContent = `${(caseFile && cs.source) || cs.title || '知识库文章'}${location}`;
      titleLine.title = titleLine.textContent;
      card.appendChild(titleLine);
      const caseDetails = [cs.case_number, cs.court, cs.judgment_date || cs.year, cs.source_note].filter(Boolean);
      if (caseDetails.length) {
        const detailLine = document.createElement('div');
        detailLine.className = 'ask-cited-card-excerpt';
        detailLine.textContent = caseDetails.join(' · ');
        card.appendChild(detailLine);
      }
      if (cs.search_provider) {
        const providerLine = document.createElement('div');
        providerLine.className = 'ask-cited-card-excerpt';
        providerLine.textContent = `搜索来源：${cs.search_provider}`;
        card.appendChild(providerLine);
      }
      if (cs.verified) {
        const verifiedLine = document.createElement('div');
        verifiedLine.className = 'ask-cited-card-verified';
        verifiedLine.innerHTML = '<svg viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M3.5 8.5 6.5 11.5 12.5 5" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/></svg> 已与知识库原文核验';
        card.appendChild(verifiedLine);
      }
      if (ctx?.type === 'case_database' && Number(ctx.caseId) > 0 && !cs.scope_case_ids
          && cs.case_links?.some(link => Number(link.case_id) !== Number(ctx.caseId))) {
        const warning = document.createElement('div');
        warning.className = 'ask-cited-card-excerpt';
        warning.textContent = '旧回答的此来源涉及多个案件，请重新生成后核对聚焦范围。';
        card.appendChild(warning);
      }
      const citeText = cs.quote || cs.excerpt || '';
      if (citeText) {
        const excerptLine = document.createElement('div');
        excerptLine.className = 'ask-cited-card-excerpt';
        excerptLine.textContent = citeText;
        card.appendChild(excerptLine);
      }
      if (Array.isArray(cs.evidence_roles) && cs.evidence_roles.length) {
        const roles = document.createElement('div');
        roles.className = 'ask-citation-roles';
        roles.textContent = '原文线索 · ' + cs.evidence_roles.join('、');
        roles.title = '仅提示引文中的表述类型，仍需核对事实。';
        card.appendChild(roles);
      }
      if (cs.review_check) {
        const check = document.createElement('div');
        check.className = 'ask-citation-check';
        check.textContent = '核对提示 · ' + cs.review_check;
        card.appendChild(check);
      }
      if (cs.source_type === 'case_database' && cs.case_links?.length) {
        const links = document.createElement('div');
        links.className = 'ask-case-citation-links';
        cs.case_links.forEach((link, linkIndex) => {
          const button = document.createElement('button');
          button.type = 'button';
          button.hidden = linkIndex >= 8;
          button.className = 'ask-source-tag';
          button.textContent = link.case_title || `案件 ${link.case_id}`;
          button.title = '打开此案件详情';
          button.onclick = event => { event.stopPropagation(); openCaseDatabaseCitationCase(link.case_id); };
          links.appendChild(button);
        });
        if (cs.case_links.length > 8) {
          const more = document.createElement('button');
          more.type = 'button'; more.className = 'ask-source-tag';
          more.textContent = `展开其余 ${cs.case_links.length - 8} 个案件`;
          more.onclick = event => { event.stopPropagation(); [...links.children].forEach(button => { button.hidden = false; }); more.remove(); };
          links.appendChild(more);
        }
        card.appendChild(links);
      }
      card.onclick = () => {
        if (ctx?.type === 'public_web_cases' && source.source_type === 'public_case') return openSavedPublicCase(record, citedIdx, card);
        if (cs.source_type === 'case_database' && cs.case_links?.length > 1) { card.querySelector('.ask-case-citation-links button')?.focus(); return; }
        // Older cards may only have the beginning of a long span. Pass the
        // associated statement as a location hint, never as a saved quotation.
        let ref;
        if (wordFile && !(cs.citation_span_version >= 2) && cs.citation_status !== 'candidate') {
          const fileIndex = String(cs.id || '').match(/^file-(\d+)$/)?.[1];
          ref = bubble.querySelector(`.ask-file-ref[data-file-kind="DB"][data-file-n="${citedIdx + 1}"]`);
          if (!ref && fileIndex) ref = bubble.querySelector(`.ask-file-ref[data-file-kind="FILE"][data-file-n="${fileIndex}"]`);
        }
        openAskCitationSource(cs, ref ? getAskCitationClaim(ref) : null);
      };
      const wikiSource = getWikiCaseSource(cs.url || (cs.source_type === 'public_web' ? cs.source : ''));
      if (wikiSource || caseFile || source.source_type === 'public_case') {
        card.tabIndex = 0;
        card.setAttribute('role', 'button');
        card.onkeydown = event => {
          if (event.key === 'Enter' || event.key === ' ') {
            event.preventDefault();
            card.click();
          }
        };
      }
      card.title = caseFile ? '打开案件原件核对引用' : wikiSource ? '在 Stella 查看文书并定位卡片节选' : cs.url ? '点击打开原网页' : cs.source_type === 'case_database' ? '查看案件或一张网资料' : cs.char_start !== null && cs.char_start !== undefined
        ? '点击精确跳转到文章对应段落'
        : '点击打开文章并定位原文';
      const parent = citedIdx === 0 ? citedEl : more;
      parent.appendChild(card);
      if (cs.review_key && record.id && record.contextUsage?.history_key && record.contextUsage.enabled
          && !record.contextUsage.private_context && !record.noMemory) {
        appendAskCitationReview(parent, record, cs);
      }
    });
    if (cited.length > 1) citedEl.appendChild(more);
    contentContainer.appendChild(citedEl);
  }
  const additionalSources = cited.length ? (sources || []).filter(source => source.url && !cited.some(item => item.url === source.url)) : (sources || []);
  if (role === 'ai' && additionalSources.length > 0) {
    // 网络结果保留未被模型引用的来源，避免把检索结果误当成模型引用。
    const sourcesEl = document.createElement('div');
    sourcesEl.className = 'ask-sources';
    additionalSources.forEach(s => {
      const localFile = s.source_type === 'local_file' || s.source_type === 'local_attachment';
      const publicCase = ctx?.type === 'public_web_cases' && s.source_type === 'public_case' && !cited.length;
      const tag = document.createElement(localFile || publicCase ? 'button' : 'span');
      if (localFile || publicCase) tag.type = 'button';
      tag.className = 'ask-source-tag';
      tag.title = localFile ? [s.source_type === 'local_file' ? s.source : s.title, s.locator].filter(Boolean).join(' · ')
        : s.search_provider ? `${s.title} · ${s.search_provider}` : s.title;
      tag.innerHTML = (s.url
        ? '<svg viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M6.5 9.5 9.5 6.5M5.2 8.2 3.9 9.5a2.3 2.3 0 0 0 3.2 3.2l1.3-1.3M10.8 7.8l1.3-1.3a2.3 2.3 0 0 0-3.2-3.2L7.6 4.6" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>'
        : '<svg viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M9 1.8H4.5A1.5 1.5 0 0 0 3 3.3v9.4a1.5 1.5 0 0 0 1.5 1.5h7A1.5 1.5 0 0 0 13 12.7V5.8z" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/><path d="M9 1.8v4h4" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/></svg>') + ' ' + escapeHtml(s.title) + (s.search_provider ? ' · ' + escapeHtml(s.search_provider) : '');
      tag.onclick = () => {
        if (publicCase) return openSavedPublicCase(record, sources.indexOf(s), tag);
        if (s.source_type === 'case_mcp' && !s.url) return showToast('请凭案号在对应数据库核对原文', 'info');
        if (s.url) {
          openAskWebSource(s.url);
          return;
        }
        if (localFile || s.source_type === 'case_database') { openAskCitationSource(s); return; }
        closeAskPanel();
        openDetailWithHighlight(s.id, s.excerpt || '');
      };
      sourcesEl.appendChild(tag);
    });
    contentContainer.appendChild(sourcesEl);
  }

  // 将内容容器添加到消息元素
  msgEl.appendChild(contentContainer);

  // Word 和公共文书的文中引用携带当前陈述，其他引用保留卡片定位。
  let citationJumpSequence = 0;
  bubble.addEventListener('click', async event => {
    const ref = event.target.closest('.ask-file-ref');
    if (!ref) return;
    const jumpSequence = ++citationJumpSequence;
    const kind = ref.dataset.fileKind;
    const n = Number(ref.dataset.fileN);
    let target = null;
    if (kind === 'FILE' && Number.isFinite(n)) {
      // Standalone file numbers refer to the original spans. Only a sparse subset is cited.
      target = contentContainer.querySelector(`.ask-cited-card[data-cite-id="file-${n}"]`);
      if (!target) return showToast('未找到该编号对应的文件引用，请核对原文。', 'warning');
    } else if (kind === 'WEB' && cited.some(item => ['local_file', 'local_attachment'].includes(item.source_type))) {
      // A web lookup has its own numbering and several lookups can each return WEB:1.
      const matches = contentContainer.querySelectorAll(`.ask-cited-card[data-cite-id="web-${n}"]`);
      if (matches.length !== 1) return showToast('无法唯一确定该网页来源，请核对引用列表。', 'warning');
      target = matches[0];
    } else if (Number.isFinite(n)) {
      target = contentContainer.querySelector(`.ask-cited-card[data-cite-index="${n - 1}"]`);
    }
    if (target) {
      const citation = cited[Number(target.dataset.citeIndex)];
      if ((citation?.source_type === 'local_file' && /\.docx$/i.test(citation.source)) ||
          getWikiCaseSource(citation?.url || (citation?.source_type === 'public_web' ? citation.source : ''))) {
        openAskCitationSource(citation, getAskCitationClaim(ref));
        return;
      }
      const group = target.closest('.ask-cited-sources');
      if (target.closest('.ask-cited-more') && group?.classList.contains('collapsed')) {
        await setAskCitationsExpanded(group, true);
      } else if (target.closest('.ask-cited-more')) {
        await Promise.all(target.closest('.ask-cited-more').getAnimations().map(animation => animation.finished.catch(() => {})));
      }
      if (jumpSequence !== citationJumpSequence || !target.isConnected || (group?.classList.contains('collapsed') && target.closest('.ask-cited-more'))) return;
      target.scrollIntoView({ behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'center' });
      target.classList.add('ask-cited-flash');
      setTimeout(() => target.classList.remove('ask-cited-flash'), 1800);
    }
  });
  bubble.addEventListener('keydown', event => {
    const ref = event.target.closest('.ask-file-ref');
    if (ref && (event.key === 'Enter' || event.key === ' ')) {
      event.preventDefault();
      ref.click();
    }
  });

  // 删除按钮（hover 消息时显示）
  const delBtn = document.createElement('button');
  delBtn.className = 'ask-msg-del-btn';
  delBtn.title = '删除';
  delBtn.innerHTML = `<svg viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg>`;
  delBtn.onclick = async (e) => {
    e.stopPropagation();
    if (await deleteAskRecord(id) === false) return;
    msgEl.remove();
    // 如果聊天区没有消息了，显示欢迎语
    const remaining = chatArea.querySelectorAll('.ask-msg');
    if (remaining.length === 0) renderAskHistory();
  };
  msgEl.appendChild(delBtn);

  chatArea.appendChild(msgEl);
}

function openCaseDatabaseCitationCase(value) {
  const caseId = Number(value);
  if (!Number.isInteger(caseId) || caseId <= 0) return;
  const existing = tabState.tabs.find(tab => tab.type === TAB_TYPES.CASE_MANAGER && Number(tab.data?.viewState?.caseId) === caseId);
  if (existing) switchTab(existing.id); else openCaseManagerTab({caseId});
}

function normaliseCaseDatabaseCitation(source) {
  if (source?.source_type !== 'case_database') return source;
  const result = {...source};
  const raw = String(source.excerpt || '');
  if (!raw.trim().startsWith('[')) return result;
  // Older saved answers contain clipped JSON. Recover only explicit case IDs,
  // never IDs belonging to hearings or other records.
  const links = new Map((source.case_links || []).map(link => [Number(link.case_id), link]));
  const matcher = /"(?:case_id|linked_case_id|matched_case_id)"\s*:\s*(\d+)([\s\S]*?)(?="(?:case_id|linked_case_id|matched_case_id)"\s*:|$)/g;
  for (const match of raw.matchAll(matcher)) {
    const caseId = Number(match[1]);
    const title = match[2].match(/"case_title"\s*:\s*("(?:[^"\\]|\\.)*")/);
    if (caseId > 0 && !links.has(caseId)) {
      let name = `案件 ${caseId}`;
      if (title) { try { name = JSON.parse(title[1]); } catch (_) {} }
      links.set(caseId, {case_id:caseId, case_title:name});
    }
  }
  result.case_links = [...links.values()];
  result.excerpt = `${source.snapshot_at ? '查询时间：' + source.snapshot_at + '；' : ''}本次返回 ${Number(source.record_count || 0)} 条记录。${links.size ? '下方可打开对应案件详情。' : '此依据为汇总查询。'}`;
  return result;
}

function cleanCaseAiContent(value) {
  const labels = {court_contact:'案件联系人', current_stage:'当前阶段', hearing_at:'开庭时间', hearingat:'开庭时间',
    remind_at:'提醒时间', remindat:'提醒时间', case_kind:'案件类别', case_id:'案件编号', pending:'未完成',
    hearings:'开庭记录', source_status:'案件状态', updated_at:'更新时间', status:'状态'};
  let text = String(value || '');
  // Restore old saved JSON envelopes as well as newly returned Markdown.
  for (let depth = 0; depth < 3; depth++) {
    const candidate = text.trim().replace(/^```(?:json)?\s*|\s*```$/g, '');
    try {
      const parsed = JSON.parse(candidate);
      if (typeof parsed?.answer === 'string') text = parsed.answer;
      else if (typeof parsed === 'string') text = parsed;
      else break;
    } catch (_) { break; }
  }
  text = text.replace(/\[citation:(\d+)\]/gi, '【依据$1】')
    .replace(/has_?more\s*=\s*false/gi, '结果已完整返回').replace(/has_?more\s*=\s*true/gi, '结果为部分记录');
  Object.entries(labels).forEach(([key,label]) => { text = text.replace(new RegExp('\\b'+key+'\\b','g'),label); });
  return text;
}

function getWikiCaseSource(rawUrl) {
  if (!rawUrl) return null;
  try {
    const url = new URL(rawUrl);
    if (url.protocol !== 'https:' || url.host !== 'zh.wikisource.org' || url.username || url.password
        || url.search || !url.pathname.startsWith('/wiki/')) return null;
    const title = decodeURIComponent(url.pathname.slice('/wiki/'.length)).replace(/_/g, ' ');
    return title.trim() && title.length <= 512 && !/[\u0000-\u001f\u007f]/.test(title) ? {title, url: url.href} : null;
  } catch (_) { return null; }
}

function openAskWebSource(rawUrl, excerpt = '', claim = null) {
  const wiki = getWikiCaseSource(rawUrl);
  if (wiki) return openWikiCasePreview(wiki, excerpt, claim);
  let url;
  try { url = new URL(rawUrl); }
  catch (_) { return; }
  if (url.protocol === 'http:' || url.protocol === 'https:') {
    window.open(url.href, '_blank', 'noopener,noreferrer');
  }
}

function openAskCitationSource(citation, claim = null) {
  if (citation?.source_type === 'fada' || /^fada-[a-f0-9]{8}$/.test(String(citation?.id || ''))) {
    if (/^fada-[a-f0-9]{8}$/.test(String(citation.id || ''))) openFadaNoteInTab(citation.id);
    return;
  }
  if (citation?.source_type === 'case_database') {
    citation = normaliseCaseDatabaseCitation(citation);
    if (citation.case_links?.length === 1) { openCaseDatabaseCitationCase(citation.case_links[0].case_id); return; }
    if (citation.target === 'court_online') openCourtOnlineService(); else openCaseManagerTab();
    return;
  }
  if (citation?.url || (citation?.source_type === 'public_web' && citation?.source)) {
    openAskWebSource(citation.url || citation.source, citation.quote || citation.excerpt || '', claim);
    return;
  }
  if (citation?.source_type === 'local_file') {
    const contextCaseId = Number(citation.case_id || askContext?.caseId || 0);
    if (!contextCaseId || !citation.source) return;
    openAskCaseCitationPreview(contextCaseId, citation, claim);
    return;
  }
  if (citation?.source_type === 'local_attachment') {
    fetch('/api/ai-ask/local-files/open', {
      method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({session_id: citation.session_id || askContext?.sessionId, file_id: citation.source})
    }).then(async response => {
      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new Error(data.detail || '无法打开本地文件');
      }
    }).catch(error => showToast(error.message || '无法打开本地文件', 'error'));
    return;
  }
  const articleId = Number(citation?.article_id || citation?.id || 0);
  if (!articleId) return;
  const quote = citation?.quote || citation?.excerpt || '';
  const charStart = Number(citation?.char_start);
  if (askContext?.type === 'combined' && !citation?.citation_span_version && quote.trim()) {
    showToast('旧回答保存的是来源片段开头，未必对应当前观点；请核对全文或重新生成。', 'warning');
  }

  // AI 回答依据属于主工作区导航：始终复用文章标签页，避免落入无导航栏的旧版详情页。
  state.pendingScrollOffset = null;
  state.pendingCitationQuote = null;
  state.pendingHighlight = null;
  if (citation?.char_start !== null && citation?.char_start !== undefined && Number.isFinite(charStart)) {
    state.pendingScrollOffset = charStart;
    state.pendingCitationQuote = quote || null;
  } else if (quote.trim()) {
    state.pendingScrollOffset = -1;
    state.pendingCitationQuote = quote.trim();
  }

  const askPanel = document.getElementById('ask-panel');
  const sourceTab = currentAskWorkspaceTab();
  if (sourceTab) syncAskContextToActiveTab();
  const returnState = {
    tabId: sourceTab?.id || null,
    context: askContext ? JSON.parse(JSON.stringify(askContext)) : null,
    historyOpen: !!askPanel?.classList.contains('history-open'),
    fullscreen: !!askPanel?.classList.contains('fullscreen'),
    tabbed: !!askPanel?.classList.contains('ask-tabbed'),
    chatScrollTop: document.getElementById('ask-chat-area')?.scrollTop || 0,
    historyScrollTop: document.getElementById('ask-history-list')?.scrollTop || 0,
    expandedCitations: Array.from(document.querySelectorAll('#ask-chat-area .ask-msg')).filter(message =>
      message.querySelector('.ask-cited-label[aria-expanded="true"]')
    ).map(message => message.dataset.msgId),
  };

  if (!sourceTab) closeAskPanel();
  openArticleInTab(articleId, citation?.title || '文章详情');
  const articleTab = tabState.tabs.find(tab =>
    tab.type === TAB_TYPES.ARTICLE && Number(tab.data?.articleId) === articleId
  );
  if (articleTab) askCitationReturnByTabId.set(articleTab.id, returnState);
}

async function openAskCaseCitationPreview(caseId, citation, claim = null) {
  const previousFocus = document.activeElement;
  const path = citation.source;
  const filename = path.split(/[\\/]/).pop() || path;
  const locator = String(citation.locator || citation.heading || '');
  const savedQuote = String(citation.quote || citation.excerpt || '');
  const quote = savedQuote.trim();
  const visual = citation.vision || citation.ocr || /视觉识读|OCR/i.test(locator);
  const pageMatch = locator.match(/(?:第\s*)?(\d+)\s*页|\bpage\s*(\d+)/i);
  const pageNumber = Number(pageMatch?.[1] || pageMatch?.[2]);
  const recordedPage = Number.isSafeInteger(pageNumber) && pageNumber > 0 ? pageNumber : null;
  const endpoint = `/api/case-manager/cases/${caseId}/local-files`;
  const originalUrl = `${endpoint}/preview-content?path=${encodeURIComponent(path)}`;
  const controller = new AbortController();
  let pageImageUrl = '';

  const dialog = document.createElement('dialog');
  dialog.className = 'ask-case-source-preview';
  dialog.setAttribute('aria-label', `案件材料原文 · ${filename}`);
  dialog.innerHTML = `<header><h2></h2><button type="button" class="btn-secondary" data-close autofocus>关闭</button></header>
    <p data-note role="status">正在读取原文…</p>
    <div data-body tabindex="0" aria-label="原件预览"></div>
    <footer><details data-fragment><summary></summary><p data-quote></p></details>
      <button type="button" class="btn-secondary" data-open>用默认应用打开原件</button></footer>`;
  const heading = dialog.querySelector('h2');
  heading.textContent = filename;
  heading.title = path;
  const fragment = dialog.querySelector('[data-fragment]');
  fragment.hidden = !quote;
  fragment.querySelector('summary').textContent = visual ? '查看识读文字（待核对）' : '查看回答保存的片段';
  fragment.querySelector('[data-quote]').textContent = quote;
  const body = dialog.querySelector('[data-body]');
  const note = dialog.querySelector('[data-note]');
  document.body.appendChild(dialog);
  dialog.addEventListener('close', () => {
    controller.abort();
    if (pageImageUrl) URL.revokeObjectURL(pageImageUrl);
    dialog.remove();
    previousFocus?.focus({preventScroll:true});
  }, {once:true});
  dialog.querySelector('[data-close]').onclick = () => dialog.close();
  dialog.querySelector('[data-open]').onclick = async () => {
    try {
      const response = await fetch(`${endpoint}/open`, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({path})});
      if (!response.ok) throw Error((await response.json()).detail || '无法打开原件');
    } catch (error) { showToast(error.message || '无法打开原件', 'error'); }
  };
  dialog.showModal();

  async function readPreview(operation, options = {}) {
    const response = await fetch(`${endpoint}/${operation}`, {
      method:'POST', headers:{'Content-Type':'application/json'}, signal:controller.signal,
      body:JSON.stringify({path, ...options}),
    });
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw Error(typeof data.detail === 'string' ? data.detail : '无法读取原文');
    }
    return response;
  }

  if (/\.pdf$/i.test(path)) {
    body.dataset.paper = '';
    const createPdfFrame = page => {
      const frame = document.createElement('iframe');
      frame.title = 'PDF 原件预览';
      frame.src = originalUrl + (page ? `#page=${page}` : '');
      return frame;
    };
    try {
      const locatingQuote = quote.slice(0, 700);
      const response = await readPreview('citation-page', {page:recordedPage || 1, quote:locatingQuote, text_only:true});
      const actualPage = Number(response.headers.get('X-Stella-Citation-Page'));
      if (!Number.isSafeInteger(actualPage) || actualPage < 1) throw Error('未能核验原件页码');
      const matchStatus = response.headers.get('X-Stella-Citation-Status');
      const position = response.headers.get('X-Stella-Citation-Y');
      const ratio = position === null ? NaN : Number(position);
      const located = (matchStatus === 'exact_text' || matchStatus === 'partial_text') && ratio >= 0 && ratio <= 1;
      const pageBlob = await response.blob();
      if (!dialog.open) return;
      const image = document.createElement('img');
      image.alt = `原件第 ${actualPage} 页`;
      pageImageUrl = URL.createObjectURL(pageBlob);
      image.src = pageImageUrl;
      await image.decode();
      if (!dialog.open) return;
      body.replaceChildren(image);
      const pageStatus = recordedPage === null ? '引用未记录页码。' : recordedPage !== actualPage ? `引用记录为第 ${recordedPage} 页。` : '';
      note.textContent = `${pageStatus}当前显示原件第 ${actualPage} 页。`;
      if (located) {
        const fullMatch = matchStatus === 'exact_text' && locatingQuote === quote;
        note.textContent += fullMatch ? '已在文字层定位引用片段。' : '文字层仅定位到片段的一部分，请对照原件核对。';
        body.scrollTop = Math.max(0, image.offsetHeight * ratio - body.clientHeight / 2);
      } else if (quote) {
        note.textContent += matchStatus === 'ambiguous' ? '存在多处文字匹配，具体位置待核对。' : '未在文字层定位引用片段，请对照原页核对。';
      }
      const citationStatus = note.textContent;
      const toggle = document.createElement('button');
      toggle.type = 'button';
      toggle.className = 'btn-secondary';
      toggle.textContent = '查看完整 PDF';
      let fullPdf, citationScroll;
      toggle.onclick = () => {
        if (fullPdf && !fullPdf.hidden) {
          fullPdf.hidden = true;
          image.hidden = false;
          body.scrollTop = citationScroll;
          note.textContent = citationStatus;
          toggle.textContent = '查看完整 PDF';
        } else {
          citationScroll = body.scrollTop;
          image.hidden = true;
          if (!fullPdf) {
            fullPdf = createPdfFrame(actualPage);
            body.append(fullPdf);
          }
          fullPdf.hidden = false;
          note.textContent = `完整 PDF 预览。引用页为原件第 ${actualPage} 页。`;
          toggle.textContent = '返回引用页';
        }
      };
      dialog.querySelector('[data-open]').before(toggle);
    } catch (error) {
      if (!dialog.open) return;
      if (pageImageUrl) { URL.revokeObjectURL(pageImageUrl); pageImageUrl = ''; }
      body.replaceChildren(createPdfFrame(recordedPage));
      note.textContent = '暂未能核验原件页码和引用位置，可在 PDF 原件中核对。';
    }
    return;
  }

  if (/\.(png|jpe?g)$/i.test(path)) {
    body.dataset.paper = '';
    const image = document.createElement('img');
    image.alt = '图像原件';
    image.addEventListener('load', () => { note.textContent = '当前显示图像原件，引用位置待核对。'; }, {once:true});
    image.addEventListener('error', () => { note.textContent = '无法读取图像，可用默认应用打开原件。'; }, {once:true});
    image.src = originalUrl;
    body.append(image);
    return;
  }

  try {
    const wordOptions = /\.docx$/i.test(path) ? {
      quote: savedQuote.slice(0, 4000),
      claim: String(claim || '').slice(-500),
      citation_span_version: Number(citation.citation_span_version) || 0,
      word_quotes: Array.isArray(citation.word_quotes)
        ? citation.word_quotes.filter(text => typeof text === 'string' && text.length <= 600).slice(0, 5) : [],
    } : {};
    const data = await (await readPreview('citation-preview', wordOptions)).json();
    if (!dialog.open) return;
    if (data.kind === 'docx') {
      body.dataset.word = '';
      let status = data.match_status, location = data.location || '';
      if (typeof data.word_html === 'string') {
        // WordPreview.html escapes document text and emits only reading markup.
        const template = document.createElement('template');
        template.innerHTML = data.word_html;
        for (const el of template.content.querySelectorAll('*')) {
          if (!/^(SECTION|HEADER|SMALL|P|MARK|DIV|TABLE|CAPTION|TBODY|TR|TH|TD)$/.test(el.tagName)
              || el.getAttributeNames().some(name => !['class', 'scope', 'colspan', 'rowspan'].includes(name))) {
            throw Error('原文预览格式异常，请使用默认应用打开原件核对。');
          }
        }
        body.replaceChildren(template.content);
        if (data.matched_quote && wordOptions.word_quotes.includes(data.matched_quote)) {
          fragment.querySelector('[data-quote]').textContent = data.matched_quote;
          fragment.hidden = false;
        }
      } else {
        // An older server may return just the ordered blocks or paragraphs.
        // Match the whole fragment across rows without joining separate numbers.
        const blocks = data.blocks?.length ? data.blocks : data.paragraphs || [];
        const compact = text => text.replace(/(\d)\s+(?=\d)/g, '$1\0').replace(/\s+/g, '');
        const needle = compact(quote);
        let offset = 0, digits = false;
        const parts = [];
        const rows = blocks.map(block => {
          const line = compact(block.text);
          if (digits && /^\d/.test(line)) { parts.push('\0'); offset++; }
          const start = offset;
          parts.push(line);
          offset += line.length;
          digits = /\d$/.test(line);
          return {start, end: offset, label:block.location || `第${block.number}段`, text:block.text};
        });
        const full = parts.join('');
        const start = needle.length >= 4 && /\p{L}/u.test(needle) ? full.indexOf(needle) : -1;
        status = start < 0 ? 'missing' : full.indexOf(needle, start + 1) >= 0 ? 'ambiguous' : 'excerpt';
        if (start >= 0 && ((/^\d/.test(needle) && /\d/.test(full[start - 1])) ||
            (/\d$/.test(needle) && /\d/.test(full[start + needle.length])))) status = 'missing';
        for (const row of rows) {
          const p = document.createElement('p'), label = document.createElement('small');
          label.textContent = row.label;
          p.append(label, document.createElement('br'), document.createTextNode(row.text));
          if (status === 'excerpt' && row.start < start + needle.length && row.end > start) {
            p.className = 'match';
            if (!location) location = row.label;
          }
          body.appendChild(p);
        }
      }
      const where = location ? location + '。' : '';
      if (status === 'exact') note.textContent = where + '已定位引用文字，请结合上下文核对。';
      else if (status === 'related') note.textContent = where + '旧回答保存的片段未包含该字段。高亮处为相邻原文，请核对。';
      else if (status === 'excerpt') note.textContent = where + '已定位保存的片段，具体陈述仍需核对。';
      else if (status === 'ambiguous') note.textContent = where + '原文有多处匹配，无法确定引用的具体位置。';
      else note.textContent = quote ? '未在当前 Word 原文中定位到保存的片段，请核对原件。' : 'Word 原文预览。';
      if (data.truncated) note.textContent += '预览未包含全部原文。';

      const focus = body.querySelector('mark') || body.querySelector('.match');
      if (focus && status !== 'ambiguous') {
        const rect = focus.getClientRects()[0];
        const table = focus.closest('.word-table');
        if (rect && table && table.scrollWidth > table.clientWidth) {
          table.scrollLeft = rect.left - table.getBoundingClientRect().left + (rect.width - table.clientWidth) / 2;
        }
        if (rect) body.scrollTop = rect.top - body.getBoundingClientRect().top + (Math.min(rect.height, body.clientHeight / 2) - body.clientHeight) / 2;
      }
    } else note.textContent = '此格式暂不支持段落预览，请使用默认应用打开原件核对。';
  } catch (error) { if (dialog.open) note.textContent = error.message || '无法读取原文'; }
}

function restoreAskCitationReturn(returnState) {
  askContext = returnState?.context || null;
  const panel = document.getElementById('ask-panel');
  const wasTabbed = !!returnState?.tabbed;
  let restoredTabId = null;

  if (wasTabbed) {
    const sourceTab = tabState.tabs.find(tab => tab.id === returnState.tabId && isAskWorkspaceTab(tab));
    if (sourceTab) switchTab(sourceTab.id);
    else openAskPanel({ noFresh: true });
    restoredTabId = currentAskWorkspaceTab()?.id || null;
  } else {
    // 恢复到浮动面板（非标签页）状态
    const existingAskTab = tabState.tabs.find(tab => tab.type === TAB_TYPES.AI_ASK);
    if (existingAskTab) closeTab(existingAskTab.id);
    panel?.classList.add('open');
    panel?.classList.remove('fullscreen', 'ask-tabbed', 'history-open');
    document.getElementById('ask-panel-overlay')?.classList.add('open');
  }

  if (wasTabbed) {
    panel?.classList.toggle('history-open', !!returnState?.historyOpen);
    const historyButton = document.getElementById('ask-history-btn');
    historyButton?.classList.toggle('active', !!returnState?.historyOpen);
    historyButton?.setAttribute('aria-expanded', returnState?.historyOpen ? 'true' : 'false');
    historyButton?.setAttribute('aria-label', returnState?.historyOpen ? '折叠历史问答' : '展开历史问答');
    historyButton?.setAttribute('title', returnState?.historyOpen ? '折叠历史问答' : '展开历史问答');
  }
  const fsBtn = document.getElementById('askFsBtn');
  if (fsBtn) {
    fsBtn.classList.toggle('active', wasTabbed);
    fsBtn.title = wasTabbed ? '退出标签页全屏' : '全屏显示';
  }

  ensureAskHistoryLoaded().then(() => requestAnimationFrame(() => {
    if (restoredTabId && tabState.activeTabId !== restoredTabId) return;
    const chatArea = document.getElementById('ask-chat-area');
    const historyList = document.getElementById('ask-history-list');
    chatArea?.querySelectorAll('.ask-msg').forEach(message => {
      if (returnState?.expandedCitations?.includes(message.dataset.msgId)) {
        setAskCitationsExpanded(message.querySelector('.ask-cited-sources'), true);
      }
    });
    if (chatArea) chatArea.scrollTop = Number(returnState?.chatScrollTop || 0);
    if (historyList) historyList.scrollTop = Number(returnState?.historyScrollTop || 0);
  })).catch(error => console.warn('恢复回答依据位置失败', error));
}

function getAskCitationClaim(ref) {
  const block = ref.closest('p, li, td, th, blockquote, h1, h2, h3, h4, h5, h6') || ref.parentElement;
  const range = document.createRange();
  range.selectNodeContents(block);
  range.setEndBefore(ref);
  const preceding = range.cloneContents();
  preceding.querySelectorAll('.ask-file-ref').forEach(marker => marker.replaceWith('\n'));
  const sentences = preceding.textContent.split('\n').reverse();
  return (sentences.find(line => /[\p{L}\p{N}]/u.test(line)) || '').trim().slice(-420);
}

function findWikiCasePassages(paragraphs, excerpt, claim) {
  const compact = value => value.replace(/\s+/g, '');
  const lines = paragraphs.map(compact);
  const decisionClaim = claim !== null && /判付|判令|判项|被判|(?:裁判|判决|裁定)(?:结论|结果|主文)|(?:法院|本院)(?:依法)?(?:判决|裁定)|(?:判决|裁定)(?:驳回|维持|撤销|改判)/.test(compact(claim));
  const withSections = (kind, matches) => {
    if (!matches.length) return {kind, matches, decisionClaim};
    const byIndex = new Map(matches.map(hit => [hit.index, hit]));
    const partyStatement = /^(?:当事人陈述(?:[：:]|$)|(?:一审|二审|原审)?(?:原告|被告|上诉人|被上诉人|(?:再审)?申请人|被申请人|第三人)[^，,。；;：:！？“”「」]{0,25}?(?:诉讼请求|上诉请求|反诉请求|诉称|辩称|上诉称|答辩称|申请称|主张|陈述|称)(?!的))/;
    const courtAnalysis = /^(本院(?:经审理)?(?:另)?查明|经审理查明|本院认定|本院认为)/;
    const courtDecision = /^(?:(?:本院)?(?:判决|裁定|决定)如下(?:[：:]|$)|(?:综上|依照|依据|根据|据此)[^“”「」：:]*[，,](?:本院)?(?:判决|裁定|决定)如下[：:])/;
    let sectionRole = 'unknown';
    let priorDecision = false;
    let quoteDepth = 0;
    for (const [index, line] of lines.entries()) {
      const hit = byIndex.get(index);
      for (const sentence of line.matchAll(/[^。！？；]+[。！？；]*/g)) {
        const value = sentence[0];
        let inlineParty = false;
        if (!quoteDepth) {
          const analysis = value.match(courtAnalysis);
          if (partyStatement.test(value)) sectionRole = 'party_statement';
          else if (analysis) {
            priorDecision = false;
            sectionRole = analysis[0] === '本院认为' ? 'court_reasoning' : 'court_facts';
            inlineParty = partyStatement.test(value.slice(analysis[0].length).replace(/^[，,：:]/, ''));
          } else if (/^(?:一审|二审|原审)(?:法院)?(?:认为|认定|查明|判决|裁定)/.test(value)) {
            priorDecision = true;
            if (sectionRole !== 'party_statement') sectionRole = 'unknown';
          } else if (!priorDecision && courtDecision.test(value)) {
            sectionRole = 'court_decision';
          } else if (/^(?:如不服本(?:判决|裁定)|本(?:判决|裁定)为终审|审判长|审判员|书记员)/.test(value)) {
            sectionRole = 'unknown';
          }
        }
        if (hit && sentence.index < hit.start + hit.length && sentence.index + value.length > hit.start) {
          const hitRole = inlineParty ? 'party_statement' : sectionRole;
          if (!hit.sectionRole || hitRole === 'party_statement') hit.sectionRole = hitRole;
        }
        // A decision heading quoted inside a statement is still that party's statement.
        for (const quote of value.matchAll(/[“”「」『』]/g)) {
          quoteDepth = Math.max(0, quoteDepth + ('“「『'.includes(quote[0]) ? 1 : -1));
        }
      }
      if (hit && !hit.sectionRole) hit.sectionRole = sectionRole;
    }
    if (decisionClaim && kind === 'facts') {
      matches.sort((a, b) => Number(b.sectionRole === 'court_decision') - Number(a.sectionRole === 'court_decision'));
    }
    return {kind, matches, decisionClaim};
  };
  const starts = new Map();
  let offset = 0;
  lines.forEach((line, index) => { starts.set(offset, index); offset += line.length + 1; });
  const documentText = lines.join('\n');
  const unique = (text, minLength) => {
    const needle = compact(text);
    if (needle.length < minLength) return null;
    const at = documentText.indexOf(needle);
    if (at < 0 || documentText.indexOf(needle, at + 1) >= 0) return null;
    const lineStart = documentText.lastIndexOf('\n', at) + 1;
    return {index: starts.get(lineStart), start: at - lineStart, length: needle.length};
  };
  if (claim === null) {
    const exact = unique(excerpt, 6);
    return withSections('excerpt', exact ? [exact] : []);
  }
  const exactQuotes = [...claim.matchAll(/“([^”]+)”|"([^"]+)"/g)]
    .map(quote => unique(quote[1] || quote[2], 8)).filter(Boolean);
  if (exactQuotes.length) return withSections('quoted', exactQuotes.filter((hit, i) =>
    exactQuotes.findIndex(other => other.index === hit.index) === i));

  // Preserve the original numbers in the displayed passage. Compare the date
  // and amount in the same paragraph, treating equivalent 元 and 万元 amounts alike.
  const factsIn = text => Array.from(text.matchAll(/\d{4}年\d{1,2}月\d{1,2}日|\d[\d,，]*(?:\.\d+)?(万元|元)/g), match => {
    const value = match[0];
    const unit = match[1];
    if (!unit) {
      return {key: value.replace(/([年月])0(?=\d)/g, '$1'), start: match.index, length: value.length, date: true};
    }
    const [integer, fraction = ''] = value.slice(0, -unit.length).replace(/[,，]/g, '').split('.');
    const shift = unit === '万元' ? 4 : 0;
    const yuan = (integer + fraction.slice(0, shift).padEnd(shift, '0')).replace(/^0+(?=\d)/, '');
    const decimals = fraction.slice(shift).replace(/0+$/, '');
    return {key: decimals ? `${yuan}.${decimals}` : yuan, start: match.index, length: value.length, date: false};
  });
  const facts = new Set(factsIn(compact(claim).normalize('NFKC')).map(fact => fact.key));
  if ([...facts].some(key => key.includes('年')) && [...facts].some(key => !key.includes('年'))) {
    const matches = [];
    lines.forEach((line, index) => {
      const values = factsIn(line.replace(/[０-９．，]/g, char => char.normalize('NFKC')))
        .filter(fact => facts.has(fact.key));
      const date = values.find(fact => fact.date);
      const amount = values.find(fact => !fact.date);
      if (date && amount && Math.abs(date.start - amount.start) < 140) {
        const start = Math.min(date.start, amount.start);
        const end = Math.max(date.start + date.length, amount.start + amount.length);
        matches.push({index, start, length: end - start});
      }
    });
    if (matches.length && matches.length <= 4) {
      return withSections('facts', matches);
    }
  }

  let bestLength = 0;
  let best = new Map();
  for (const phrase of compact(claim).split(/[，。；！？、：“”"（）(),;!?]+/)) {
    const width = 12;
    for (let start = 0; start + width <= phrase.length; start += 2) {
      const sample = phrase.slice(start, start + width);
      if (!/\p{L}{5}/u.test(sample)) continue;
      const hit = unique(sample, width);
      if (!hit) continue;
      const line = lines[hit.index];
      let length = width;
      while (phrase[start + length] && phrase[start + length] === line[hit.start + length]) length++;
      if (length < bestLength) continue;
      if (length > bestLength) { best = new Map(); bestLength = length; }
      if (!best.has(hit.index)) best.set(hit.index, {...hit, length});
    }
  }
  return withSections('wording', best.size <= 3 ? [...best.values()] : []);
}

function openSavedPublicCase(record, position, trigger) {
  const source = (record.citedSources?.length ? record.citedSources : record.sources)?.[position];
  if (source?.source_type !== 'public_case' || !/^https?:\/\//i.test(source.url)) return;
  const route = '/api/ai-ask/messages/' + encodeURIComponent(record.id) + '/case-source/' + position;
  return openWikiCasePreview(source, source.excerpt || source.report_case?.excerpt || '', null, route, trigger);
}

async function openWikiCasePreview(source, excerpt = '', claim = null, savedRoute = '', previousFocus = document.activeElement) {
  const overlay = document.createElement('div');
  overlay.className = 'modal-overlay open ask-wiki-preview-overlay';
  const panel = document.createElement('div');
  panel.className = 'ask-wiki-preview';
  panel.setAttribute('role', 'dialog');
  panel.setAttribute('aria-modal', 'true');
  panel.setAttribute('aria-label', '案例来源文本');
  const header = document.createElement('header');
  header.className = 'ask-wiki-preview-header';
  const heading = document.createElement('h2');
  heading.textContent = source.title;
  heading.title = source.title;
  const close = document.createElement('button');
  close.className = 'btn-secondary';
  close.type = 'button';
  close.textContent = '关闭';
  const body = document.createElement('div');
  body.className = 'ask-wiki-preview-body';
  body.tabIndex = 0;
  body.setAttribute('aria-label', '文书正文');
  const note = document.createElement('p');
  note.setAttribute('role', 'status');
  note.textContent = savedRoute ? '正在读取本机正文，缺失时回查公开来源…' : '正在读取本机缓存…';
  const meta = document.createElement('span');
  meta.className = 'ask-wiki-preview-meta';
  const link = document.createElement('a');
  link.href = source.url;
  link.target = '_blank';
  link.rel = 'noopener noreferrer';
  link.textContent = savedRoute ? '打开原站 ↗' : '打开维基文库原站';
  const next = document.createElement('button');
  next.className = 'btn-secondary';
  next.type = 'button';
  next.hidden = true;
  next.textContent = '下一处';
  const fullText = document.createElement('button');
  fullText.className = 'btn-secondary';
  fullText.type = 'button';
  fullText.hidden = true;
  fullText.textContent = '查看全文';
  fullText.onclick = () => {
    body.scrollTop = 0;
    body.focus();
  };
  const previewStatus = document.createElement('div');
  previewStatus.className = 'ask-wiki-preview-toolbar';
  const actions = document.createElement('div');
  actions.className = 'ask-wiki-preview-actions';
  actions.append(next, fullText, link);
  previewStatus.append(note, actions);
  const savedExcerpt = document.createElement('details');
  savedExcerpt.className = 'ask-wiki-preview-excerpt';
  const excerptLabel = document.createElement('summary');
  excerptLabel.textContent = '回答保存的引用片段';
  const excerptBody = document.createElement('p');
  excerptBody.textContent = excerpt;
  savedExcerpt.append(excerptLabel, excerptBody);
  savedExcerpt.hidden = !excerpt;
  const dismiss = () => { overlay.remove(); previousFocus?.focus({preventScroll:true}); };
  overlay.addEventListener('keydown', event => {
    if (event.key === 'Escape') {
      event.stopPropagation();
      event.preventDefault();
      dismiss();
    }
    if (event.key !== 'Tab') return;
    const last = savedExcerpt.isConnected && !savedExcerpt.hidden ? excerptLabel : body;
    if (event.shiftKey && event.target === close) { event.preventDefault(); last.focus(); }
    if (!event.shiftKey && event.target === last) { event.preventDefault(); close.focus(); }
  });
  close.addEventListener('click', dismiss);
  overlay.addEventListener('click', event => { if (event.target === overlay) dismiss(); });
  header.append(heading, close, meta);
  panel.append(header, previewStatus, body);
  overlay.append(panel); document.body.append(overlay); close.focus();
  try {
    const response = savedRoute
      ? await fetch(savedRoute, {method:'POST', credentials:'same-origin'})
      : await fetch('/api/public-case/cached-source?title=' + encodeURIComponent(source.title), {credentials:'same-origin'});
    if (!response.ok) throw new Error(response.status === 404 ? '本机没有缓存这篇文书的全文。' : '暂时无法读取本机缓存。');
    const data = await response.json();
    if (!overlay.isConnected) return;
    if (savedRoute && data.excerpt) {
      excerpt = data.excerpt;
      excerptBody.textContent = excerpt;
      savedExcerpt.hidden = false;
    }
    const provenance = data.excerpt_only ? '仅有已保存引文' : data.indexed_copy ? '公开索引留存正文 · 原站待核' : '公开存档';
    meta.textContent = [data.case_number, data.court, data.judgment_date || data.year, provenance].filter(Boolean).join(' · ');
    if (data.excerpt_only) throw new Error('暂未取得与案号、引文相符的正文，下方仅列回答保存的片段。');
    if (data.cached_at) meta.title = '本机缓存时间 ' + new Date(data.cached_at).toLocaleString();
    const paragraphs = String(data.body_text || data.source_text || '').split(/\r?\n/).map(text => text.trim()).filter(Boolean);
    const {kind, matches, decisionClaim} = findWikiCasePassages(paragraphs, excerpt, claim);
    const byIndex = new Map(matches.map(match => [match.index, match]));
    const marks = new Map();
    paragraphs.forEach((text, index) => {
      const paragraph = document.createElement('p');
      const label = text.replace(/[ \t\u3000]+/g, '');
      if (/^(?:[^，。！？]{2,30}人民法院|(?:民事|刑事|行政|执行|国家赔偿)?(?:判决书|裁定书|决定书))$/.test(label)) {
        paragraph.className = 'ask-wiki-preview-caption';
      } else if (/^[（(]\d{4}[）)][^，。！？]{2,36}号$/.test(label)) {
        paragraph.className = 'ask-wiki-preview-docket';
      } else if (/^(?:本院认为|本院查明|经审理查明|判决如下|裁定如下)[：:]?$/.test(label)) {
        paragraph.className = 'ask-wiki-preview-section';
      } else if (label.length <= 20 && /^(?:审判长|审判员|人民陪审员|书记员)[^，。！？]*$/.test(label)) {
        paragraph.className = 'ask-wiki-preview-signature';
      }
      const match = byIndex.get(index);
      if (match) {
        const positions = Array.from(text.matchAll(/\S/g), char => char.index);
        const start = positions[match.start];
        const end = positions[match.start + match.length - 1] + 1;
        const mark = document.createElement('mark');
        mark.className = 'ask-wiki-preview-match';
        mark.textContent = text.slice(start, end);
        marks.set(index, mark);
        paragraph.append(text.slice(0, start), mark, text.slice(end));
      } else paragraph.textContent = text;
      body.appendChild(paragraph);
    });
    if (!matches.length) {
      note.textContent = claim !== null ? '本处论述未能定位到明确段落，可查阅文书全文。'
        : excerpt ? '卡片节选未能唯一匹配，可查阅文书全文。' : '本机缓存全文';
      if (excerpt) body.prepend(savedExcerpt);
      return;
    }
    if (claim !== null && excerpt) body.prepend(savedExcerpt);
    const status = {
      excerpt: '已定位卡片所列的原文片段',
      quoted: '已定位本处引号内的原文',
      facts: '按本处论述相同的日期和金额定位，请核对上下文',
      wording: '按本处论述相同的文字定位，请核对上下文',
    }[kind];
    const partyOnly = claim !== null && matches.every(match => match.sectionRole === 'party_statement');
    let current = 0;
    const jump = () => {
      const match = matches[current];
      const mark = marks.get(match.index);
      const rect = mark.getClientRects()[0];
      if (rect) body.scrollTop += rect.top - body.getBoundingClientRect().top - 24;
      const currentStatus = match.sectionRole === 'party_statement'
        ? '当事人陈述｜' + (partyOnly || decisionClaim ? '裁判结论未定位' : status)
        : status;
      note.textContent = matches.length > 1 ? currentStatus + '（' + (current + 1) + '/' + matches.length + '）' : currentStatus;
    };
    next.hidden = matches.length < 2;
    fullText.hidden = !matches.some(match => match.sectionRole === 'party_statement');
    next.onclick = () => { current = (current + 1) % matches.length; jump(); };
    jump();
  } catch (error) {
    if (!overlay.isConnected) return;
    note.textContent = error.message || '暂时无法读取本机缓存。';
    if (excerpt) {
      savedExcerpt.open = true;
      body.replaceChildren(savedExcerpt);
    }
  }
}

/**
 * 安全渲染 AI 回答中的常用 Markdown。
 * 原始 HTML 一律转义，仅生成这里明确允许的结构，适合原生壳离线使用。
 */
function renderAskMarkdown(text) {
  const source = String(text || '').replace(/\r\n?/g, '\n').trim();
  if (!source) return '';

  const renderInline = rawValue => {
    let value = String(rawValue || '');
    const protectedParts = [];
    const protect = html => {
      const token = `\u0000ASKMD${protectedParts.length}\u0000`;
      protectedParts.push(html);
      return token;
    };

    value = value.replace(/`([^`\n]+)`/g, (_, code) => protect(`<code>${escapeHtml(code)}</code>`));
    value = value.replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/gi, (_, label, url) => {
      const safeUrl = escapeHtml(url);
      if (label === '查看原文' && getWikiCaseSource(url)) {
        return protect(`<button type="button" class="btn-secondary" data-wiki-url="${safeUrl}" onclick="openAskWebSource(this.dataset.wikiUrl)">查看原文</button> <a href="${safeUrl}" target="_blank" rel="noopener noreferrer">维基文库原站</a>`);
      }
      return protect(`<a href="${safeUrl}" target="_blank" rel="noopener noreferrer">${escapeHtml(label)}</a>`);
    });
    value = escapeHtml(value)
      .replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>')
      .replace(/__([^_\n]+)__/g, '<strong>$1</strong>')
      .replace(/~~([^~\n]+)~~/g, '<del>$1</del>')
      .replace(/(^|[^*])\*([^*\n]+)\*/g, '$1<em>$2</em>')
      .replace(/(^|[^_])_([^_\n]+)_/g, '$1<em>$2</em>')
      .replace(/\[FILE:(\d+)\]/gi, '<span class="ask-file-ref" role="button" tabindex="0" data-file-kind="FILE" data-file-n="$1" title="点击定位到对应引用来源">[文件 $1]</span>')
      .replace(/【依据(\d+)】/g, '<span class="ask-file-ref" role="button" tabindex="0" data-file-kind="DB" data-file-n="$1" title="查看回答依据">依据 $1</span>')
      .replace(/\[WEB:(\d+)\]/gi, '<span class="ask-file-ref" role="button" tabindex="0" data-file-kind="WEB" data-file-n="$1" title="点击定位到对应网页来源">[网页 $1]</span>');
    protectedParts.forEach((html, index) => {
      value = value.replace(`\u0000ASKMD${index}\u0000`, html);
    });
    return value;
  };

  const splitTableRow = line => {
    let value = line.trim();
    if (value.startsWith('|')) value = value.slice(1);
    if (value.endsWith('|')) value = value.slice(0, -1);
    return value.split('|').map(cell => cell.trim());
  };
  const isTableDivider = line => {
    const cells = splitTableRow(line);
    return cells.length > 0 && cells.every(cell => /^:?-{3,}:?$/.test(cell));
  };
  const isBlockStart = (lines, index) => {
    const line = lines[index] || '';
    if (!line.trim()) return true;
    if (/^\s*```/.test(line) || /^\s{0,3}#{1,6}\s+/.test(line) || /^\s{0,3}>/.test(line)) return true;
    if (/^\s{0,3}([-+*•])\s+/.test(line) || /^\s{0,3}\d+[.)、]\s+/.test(line)) return true;
    if (/^\s{0,3}((\*\s*){3,}|(-\s*){3,}|(_\s*){3,})$/.test(line)) return true;
    return line.includes('|') && index + 1 < lines.length && isTableDivider(lines[index + 1]);
  };

  const lines = source.split('\n');
  const output = [];
  let index = 0;
  while (index < lines.length) {
    const rawLine = lines[index];
    const trimmed = rawLine.trim();
    if (!trimmed) { index += 1; continue; }

    const fence = rawLine.match(/^\s*```\s*([\w+-]*)\s*$/);
    if (fence) {
      const codeLines = [];
      index += 1;
      while (index < lines.length && !/^\s*```\s*$/.test(lines[index])) {
        codeLines.push(lines[index]);
        index += 1;
      }
      if (index < lines.length) index += 1;
      const language = fence[1] ? ` data-language="${escapeHtml(fence[1])}"` : '';
      output.push(`<pre><code${language}>${escapeHtml(codeLines.join('\n'))}</code></pre>`);
      continue;
    }

    const heading = rawLine.match(/^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$/);
    if (heading) {
      const level = heading[1].length;
      output.push(`<h${level}>${renderInline(heading[2])}</h${level}>`);
      index += 1;
      continue;
    }

    if (/^\s{0,3}((\*\s*){3,}|(-\s*){3,}|(_\s*){3,})$/.test(rawLine)) {
      output.push('<hr>');
      index += 1;
      continue;
    }

    if (rawLine.includes('|') && index + 1 < lines.length && isTableDivider(lines[index + 1])) {
      const headers = splitTableRow(rawLine);
      const alignments = splitTableRow(lines[index + 1]).map(cell => {
        if (cell.startsWith(':') && cell.endsWith(':')) return 'center';
        if (cell.endsWith(':')) return 'right';
        return 'left';
      });
      index += 2;
      const rows = [];
      while (index < lines.length && lines[index].trim() && lines[index].includes('|')) {
        rows.push(splitTableRow(lines[index]));
        index += 1;
      }
      const headerHtml = headers.map((cell, cellIndex) => `<th style="text-align:${alignments[cellIndex] || 'left'}">${renderInline(cell)}</th>`).join('');
      const rowsHtml = rows.map(row => `<tr>${headers.map((_, cellIndex) => `<td style="text-align:${alignments[cellIndex] || 'left'}">${renderInline(row[cellIndex] || '')}</td>`).join('')}</tr>`).join('');
      output.push(`<div class="ask-markdown-table-wrap"><table><thead><tr>${headerHtml}</tr></thead><tbody>${rowsHtml}</tbody></table></div>`);
      continue;
    }

    if (/^\s{0,3}>/.test(rawLine)) {
      const quoteLines = [];
      while (index < lines.length && /^\s{0,3}>/.test(lines[index])) {
        quoteLines.push(lines[index].replace(/^\s{0,3}>\s?/, ''));
        index += 1;
      }
      output.push(`<blockquote>${quoteLines.map(renderInline).join('<br>')}</blockquote>`);
      continue;
    }

    const unordered = rawLine.match(/^\s{0,3}[-+*•]\s+(.+)$/);
    const ordered = rawLine.match(/^\s{0,3}\d+[.)、]\s+(.+)$/);
    if (unordered || ordered) {
      const tag = unordered ? 'ul' : 'ol';
      const startNumber = ordered ? Number(rawLine.match(/^\s*(\d+)/)[1]) : 1;
      const startAttribute = Number.isSafeInteger(startNumber) && startNumber > 1 ? ` start="${startNumber}"` : '';
      const items = [];
      const itemPattern = unordered ? /^\s{0,3}[-+*•]\s+(.+)$/ : /^\s{0,3}\d+[.)、]\s+(.+)$/;
      while (index < lines.length) {
        const match = lines[index].match(itemPattern);
        if (!match) break;
        items.push(`<li>${renderInline(match[1])}</li>`);
        index += 1;
      }
      output.push(`<${tag}${startAttribute}>${items.join('')}</${tag}>`);
      continue;
    }

    const paragraphLines = [trimmed];
    index += 1;
    while (index < lines.length && lines[index].trim() && !isBlockStart(lines, index)) {
      paragraphLines.push(lines[index].trim());
      index += 1;
    }
    output.push(`<p>${paragraphLines.map(renderInline).join('<br>')}</p>`);
  }
  return output.join('');
}
