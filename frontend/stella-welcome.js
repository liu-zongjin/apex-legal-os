/* Local Stella screen recordings. Cue times use the source media clock, in seconds. */
(() => {
  'use strict';
  // The desktop lessons and SMS demo assume desktop controls and permissions.
  // Keep old manual links harmless without changing the desktop dismissal flag.
  const root = document.documentElement;
  if (root.dataset.phoneSync === 'lan' || root.classList.contains('stella-mobile') || navigator.standalone) {
    document.getElementById('settings-welcome-shortcut')?.remove();
    window.StellaWelcome = {open() {}};
    return;
  }
  const key = 'stella.welcome.dismissed.v1';
  const videoURL = name => '/static/welcome-videos/' + name + '.mp4?v=' + (name === 'model' ? '3' : '2');
  const drawer = {frame: '#drawer.show'};
  const settingsDrawer = {frame: '#drawerBackdrop.open'};
  const mail = account => () => {
    const frame = document.querySelector('.mcp-manager-frame');
    if (frame?.contentDocument?.querySelector('.mail-mode #drawerBackdrop.open')) {
      switchTab(frame.closest('.tab-page').id);
      return frame.contentWindow.switchMailAccount(account);
    }
    openMailConfigFromSettings(account);
  };

  const captions = {
    'model': [
      [0, '选择服务商', '在「设置」中打开「AI API 管理」。只需接入一家，这里以 DeepSeek 为例。'],
      [3.4, '登录官网', '点「去 DeepSeek 创建密钥」，在官网注册或登录账号。'],
      [7.09, '创建并复制密钥', '在官网点「创建 API key」，名称可填 Stella。创建后立即复制完整密钥。'],
      [10.78, '回到 Stella', '把密钥粘贴到第 2 步的输入框。演示使用模拟密钥，请勿在聊天中发送密钥。'],
      [14.44, '检测连接', '点「检测并启用为默认」。检测会发送一句“回复 OK”，服务商可能按用量收费。'],
      [19.43, '打开 AI 增强', '看到「已连接」后，模型已设为全局默认。直接点「打开 AI 增强」，无需再保存。'],
      [23.33, '开始提问', '右上角显示当前模型。在下方输入问题，首次发送时按提示确认。'],
    ],
    'workbuddy': [
      [0, '验证 stella-local 是否可用', '回到 Stella，点「连接图解」里的「复制测试指令」。在 WorkBuddy 新建任务，粘贴并发送，查看调用是否成功。无需附上案件材料。'],
    ],
    'folder': [
      [0, '打开效率中心', '先确认 AI 模型可用，再展开右上角的「效率中心」。'],
      [2.37, '进入案件管理', '在「案件系统」下点「案件管理」。'],
      [4.43, '从材料建案', '先接入 AI 模型，再到案件首页点「新建」。'],
      [6.96, '选择案件文件夹', '点「选择案件材料」，选取存放本案文书的文件夹。'],
      [9.05, '勾选关键文书', '只勾选需要交给模型的材料。这里选起诉状和受理通知书。'],
      [11.65, '开始识别', '确认材料可交给所选模型后，点「开始识别所选材料」。'],
      [15.25, '标明委托关系', '对照原件核对名称和诉讼地位，选出委托人和对方。'],
      [20.09, '核对案号和案由', '逐项查看「原识别依据」，无误后点「确认填入」。'],
      [24.78, '保存案件', '点「填入并继续创建案件」。信息齐全时将自动保存。'],
      [26.43, '查看建案结果', '核对案名与文件夹，点「案号」查看已录入的记录。'],
    ],
    'spark': [
      [0, '打开 AI 增强', '先接入模型并绑定案件文件夹。展开「效率中心」，选「AI 增强」。'],
      [2.29, '按整案提问', '点「添加文件」，选「整个案件文件夹」。'],
      [4.46, '选择案件', '通过案名、案号或当事人查找，选中要问的案件。'],
      [5.68, '说清要查的事实', '写下问题，请 AI 标明所依据的文件名和页码，方便复核。'],
      [8.81, '确认后再发送', '智能检索会向模型发送候选文件的相对路径和相关片段。确认可分享后再发送。'],
    ],
    'manual': [
      [0, '打开效率中心', '手动建案无需配置 AI。将鼠标移到右上角的「效率中心」。'],
      [2.4, '进入案件管理', '在「案件系统」下点「案件管理」。'],
      [4.47, '新建案件', '在案件首页右上角点「新建」。'],
      [6.88, '手动录入', '点「添加客户」，输入或选择委托客户。'],
      [10.62, '先保存客户', '点「客户信息」右侧的「保存」，再填写基础信息。'],
      [12.84, '填写案由', '点「基础信息」旁的铅笔，选择或输入案由。'],
      [16.53, '核对案件名称', '案名会自动生成，可以直接修改。核对后点「保存」。'],
      [19.92, '建案完成', '详情页顶部出现案名，之后可随时补充当事人和案号。'],
    ],
    'book': [
      [0, '打开添加知识', '点知识库右上角的「添加知识」，选择「上传文件」。'],
      [2.52, '选择文件', '点虚线框选择一份文件，或将文件拖到框内。'],
      [4.32, '核对文件名', '确认文件无误，点右下角的「导入文件」。'],
      [5.38, '确认收录成功', '回到「全部知识」，就能按标题找到这份文件。'],
    ],
    'search': [
      [0, '输入案件关键词', '在案件首页的速查框里输入案名、案号或当事人。'],
      [3.24, '速查联系方式', '只匹配到一个案件时，点「书记员电话」查看已登记的号码。'],
      [6.17, '进入案件中台', '点案件名称右侧的「案件中台」，直接打开这起案件。'],
      [7.99, '返回速查结果', '在中台查看时间轴，也可点左上角「返回」回到刚才的案件。'],
    ],
    'grid': [
      [0, '编辑案件首页', '在「手头案件」右侧点「布局」。'],
      [2.61, '切换详情样式', '试试「双栏名片」，并排查看当事人和联系人。'],
      [4.94, '更换卡片', '找到要换掉的卡片，点「替换」。'],
      [7.0, '选一张常用卡片', '选择「待办清单」，在首页就能查看待办。'],
      [8.99, '保存布局', '点「完成」。下次打开首页会保留这套布局。'],
    ],
    'inbox': [
      [0, '查看全部收件', '在案件首页找到「收件与送达」，点「查看全部」。'],
      [2.65, '按来源筛选', '点左侧「一张网」，筛选电子送达和消息。'],
      [4.49, '打开送达记录', '点「举证通知书」，核对案号、法院和案件名称。'],
      [6.68, '定位关联案件', '记录已关联案件时，点「速查本案」就能直接查看。'],
      [8.59, '继续查看详情', '点「案件详情」，查看案号、当事人和日程。'],
    ],
    'court': [
      [0, '打开一张网', '悬停在「效率中心」，再点「一张网」。'],
      [2.53, '进入设置', '点右上角的齿轮。'],
      [4.28, '填写登录信息', '输入法院诉讼服务网的账号和密码。'],
      [7.22, '保存设置', '核对选项，点「保存设置」。'],
      [9.04, '前往官网', '点「法院诉讼服务网」，按官网提示完成登录。'],
    ],
    'sms': [
      [0, '打开导入窗口', '在案件首页点「司法短信」，再点右上角的「新增司法短信」。'],
      [2.88, '粘贴短信原文', '也可选文本或截图，再点「读取并填入」。'],
      [5.62, '确认导入', '点「确认导入并分析」。'],
      [7.37, '核对识别结果', '对照原文，核对案号和建议关联的案件。'],
    ],
    'sms-win': [
      [0, '打开导入窗口', '在案件首页点「司法短信」，再点右上角的「导入短信」。'],
      [2.88, '粘贴短信原文', '也可选文本或截图，再点「读取并填入」。'],
      [5.54, '确认导入', '点「确认导入并分析」。'],
      [7.3, '核对识别结果', '对照原文，核对案号和建议关联的案件。'],
    ],
    'sync-setup': [
      [0, '打开同步助手', '在「司法短信」里点「开始设置」或「同步助手」。'],
      [2.4, '让 Stella 找到程序', '阅读权限说明，点「打开设置并找到程序」。'],
      [5.9, '核对程序名称', '如果权限列表里没有这个程序，把访达选中的程序拖进去。'],
      [9.4, '在系统设置里授权', '打开程序右侧的开关，按 Mac 提示确认。'],
      [11.8, '切回 Stella', '助手会自动检测。看到「可以读取」就已完成授权。'],
      [14.3, '导入司法短信', '核对自动处理选项，点「立即扫描并导入」。'],
      [17.5, '查看结果', '这里显示新增条数，点「返回短信列表」查看内容。'],
    ],
    'contacts': [
      [0, '打开案件列表', '点「手头案件」右侧的「全部案件」。'],
      [1.75, '选择一个案件', '点案件名称打开详情。'],
      [3.36, '找到联系人', '点顶部的「联系与备忘」。'],
      [5.3, '同步到通讯录', '核对后点行首的通讯录图标，首次使用按提示授权。'],
    ],
    'mail': [
      [0, '打开邮箱配置', '点左下角的「设置」，再点「邮箱配置」。'],
      [3.02, '选择邮箱', '在顶部选择邮箱类型，这里以 QQ 邮箱为例。'],
      [4.71, '获取授权码', '按页面指引打开网页版，开启 IMAP/SMTP 服务并生成授权码。'],
      [7.92, '填写账号和授权码', '输入完整邮箱地址，在「IMAP 授权码」里粘贴授权码。'],
      [12.85, '保存邮箱配置', '普通收发邮件可跳过 Cookie，直接点底部的「保存配置」。'],
      [15.7, '确认连接', '回到顶部，点「检测连接」，看到「连接正常」就可以收信了。'],
    ],
    'keys': [
      [0, '找到快捷键', '点左下角的「设置」，选择「工作效率」，展开「快捷键」。'],
      [4.4, '选一个空白键', '在键盘上找还未绑定的按键，这里点 H。'],
      [6.95, '指定动作', '点「执行动作」，搜索并选择「返回首页」。'],
      [11.97, '保存组合键', '保留 Option（⌥）并点「保存」。Windows 上对应 Alt。'],
      [14.75, '查看绑定结果', '键帽显示「返回首页」。退出设置后，按 Option + H 或 Alt + H 返回首页。'],
    ],
  };

  // Brief close-ups of dense controls, timed to the recorded clicks.
  // Start, end, scale, horizontal and vertical origin (% of the full frame).
  const closeUps = {
    model: [[2.3, 6.95, 1.45, 98, 40], [10.95, 18.8, 1.48, 98, 58]],
    folder: [[6.7, 26.5, 1.55, 57, 47]],
    manual: [[6.8, 20.2, 1.55, 57, 46]],
    spark: [[6, 13, 1.34, 98, 93]],
    search: [[.9, 7.4, 1.55, 12, 12]],
    court: [[4, 7.4, 1.4, 50, 38]],
    inbox: [[5, 8.5, 1.38, 53, 54]],
    contacts: [[3.8, 9, 1.52, 58, 13]],
    keys: [[4.2, 17.5, 1.36, 82, 23]],
    book: [[2, 8.5, 1.25, 69, 54]],
  };

  function lessons() {
    const manualSms = window.StellaPlatform?.judicial_message_input === 'manual' || window.StellaPlatform?.platform === 'windows';
    const inCases = document.querySelector('.tab-page.active[data-tab-type="case_manager"] iframe')?.contentWindow?.isCaseHomeAvailable?.();
    const newCase = [['新建案件', () => openCaseGuide(page => page.openNewCaseDetail()), drawer],
      ['打开案件首页', () => activateCaseHome()]];
    const topics = [
      {group:'AI 快速上手', icon:'model', label:'接入 AI', title:'接入 AI 模型', menu:'配置与帮助',
        actions:[['打开 DeepSeek 配置', () => {
          openAiApiManagerFromSettings();
          atWorkspaceFrame('/ai-api-manager', page => page.openDeepSeekSetup());
        }], ['查看所有服务商', () => {
          openAiApiManagerFromSettings();
          atWorkspaceFrame('/ai-api-manager', page => page.openProviderList());
        }],
          ['为什么要接入 AI？', 'help'], ['前往 DeepSeek 创建密钥', 'https://platform.deepseek.com/api_keys'],
          ['查看官方计费', 'https://api-docs.deepseek.com/zh-cn/quick_start/pricing']]},
      {icon:'workbuddy', label:'连接 WorkBuddy', title:'连接 WorkBuddy',
        actions:[['打开任务中心', () => openWorkbuddyTaskCenter()]]},
      {icon:'folder', label:'AI 识别建案', title:'用案件材料自动建案', menu:'前往建案',
        actions:newCase},
      {icon:'spark', label:'整案问答', title:'围绕整个案件文件夹提问',
        actions:[['打开 AI 增强', () => {
          const existing = tabState.tabs.find(tab => tab.type === TAB_TYPES.AI_ASK);
          if (existing) switchTab(existing.id);
          else openRegisteredLegalTool('ai_ask');
        }]]},
      {group:'常用操作', icon:'manual', label:'手动建案', title:'手动建案，无需 AI', menu:'前往建案',
        actions:newCase},
      {icon:'book', label:'收录文件', title:'把文件存入知识库',
        actions:[['打开添加知识', () => openSubmitModal(), {host:'#submit-modal.open'}]]},
      {icon:'search', label:'案件速查', title:'查找案件和经办人',
        actions:[['打开案件速查', () => { activateCaseHome(); openCaseHomeLookup(); }]]},
      {icon:'grid', label:'调整首页', title:'把待办清单放到首页',
        actions:[['打开案件首页', () => activateCaseHome()]]},
      {icon:'inbox', label:'收件与送达', title:'从送达通知找到案件',
        actions:[['打开案件首页', () => activateCaseHome()]]},
      {group:'连接与偏好', icon:'court', label:'一张网', title:'登录法院一张网',
        actions:[['打开登录设置', () => {
          openCourtOnlineService();
          atWorkspaceFrame('/case-manager', page => page.openCourtLoginSetup());
        }, {frame:'#courtSettingsModal'}]]},
      {icon:'sms', label:'导入司法短信', title:'手动导入司法短信', menu:'打开司法短信', clip:manualSms ? 'sms-win' : 'sms',
        actions:[['打开短信导入', () => openCaseGuide(page => {
          page.switchTab('judicialMessages');
          page.openManualJudicialImport();
        }), drawer], ['打开司法短信设置', smsSettings, drawer]]},
      {icon:'sync', label:'同步司法短信', title:'从 Mac 的「信息」同步短信', menu:'前往设置', mac:true, clip:'sync-setup',
        actions:[['打开同步助手', openSmsSync, drawer],
          ['打开司法短信设置', smsSettings, drawer]]},
      {icon:'contacts', label:'同步联系人', title:'把案件联系人存到通讯录', mac:true,
        actions:[['选择案件', () => openCaseGuide(page => page.openContactSyncGuide()), drawer]]},
      {icon:'mail', label:'电子邮箱', title:'连接电子邮箱', menu:'选择邮箱',
        actions:[['QQ 邮箱', mail('qq_mail'), settingsDrawer], ['腾讯企业邮箱', mail('qq_exmail'), settingsDrawer],
          ['网易企业邮箱', mail('netease_exmail'), settingsDrawer]]},
      {icon:'keys', label:'快捷键', title:'给常用操作设置快捷键',
        actions:[['打开快捷键设置', () => {
          openSettingsModal('shortcuts');
          requestAnimationFrame(() => document.getElementById('settings-shortcuts-title')?.scrollIntoView({block:'start'}));
        }, {host:'#settings-modal-overlay.open'}]]},
    ].filter(lesson => (!manualSms || !lesson.mac) &&
      (lesson.icon !== 'workbuddy' || document.getElementById('workbuddy-task-btn')?.hidden === false));
    return topics.map(topic => {
      const clip = topic.clip || topic.icon;
      const skipMenu = inCases && topic.actions === newCase;
      return {...topic, clip, cues: skipMenu ? captions[clip].slice(2) : captions[clip]};
    });
  }

  function smsSettings() {
    openCaseGuide(page => { page.switchTab('judicialMessages'); return page.openJudicialSettings(); });
  }

  let resumeVisit;
  function showOverlay(overlay) {
    overlay.hidden = false;
    overlay.showPopover?.();
    overlay.querySelector('h2').focus({preventScroll:true});
  }

  function startVisit(overlay, run, {host, frame: frameSelector} = {}) {
    const origin = tabState.activeTabId;
    overlay.hidePopover?.();
    overlay.hidden = true;
    try {
      if (host !== '#settings-modal-overlay.open' && document.querySelector('#settings-modal-overlay.open')) closeSettingsModal();
      run();
    } catch (error) {
      showOverlay(overlay);
      throw error;
    }
    const destination = tabState.activeTabId;
    const screen = document.getElementById(destination);
    const frame = frameSelector && screen?.querySelector('iframe');
    let dialogWasOpen = Boolean(host && document.querySelector(host));
    const observers = [];
    let frameObserver;
    const resume = () => {
      observers.forEach(observer => observer.disconnect());
      frameObserver?.disconnect();
      frame?.removeEventListener('load', observeFrame);
      resumeVisit = null;
      showOverlay(overlay);
    };
    function check() {
      const current = tabState.activeTabId;
      const hasTab = !host && destination !== 'main';
      if (hasTab && (!tabState.tabs.some(tab => tab.id === destination) || current === 'main')) {
        resume();
        return;
      }
      const doc = host ? document : frame?.contentDocument;
      const selector = host || frameSelector;
      const open = Boolean(selector && doc?.querySelector(selector));
      if (open) dialogWasOpen = true;
      else if (dialogWasOpen && (host || current === destination)) resume();
    }
    function observe(element, config) {
      if (!element) return;
      const observer = new MutationObserver(check);
      observer.observe(element, config);
      observers.push(observer);
    }
    function observeFrame() {
      if (!resumeVisit) return;
      frameObserver?.disconnect();
      const body = frame.contentDocument?.body;
      if (body) {
        frameObserver = new MutationObserver(check);
        frameObserver.observe(body, {subtree: true, childList: true, attributes: true, attributeFilter: ['class']});
      }
      check();
    }
    resumeVisit = resume;
    observe(document.body, {attributes:true, attributeFilter:['class']});
    observe(document.getElementById('tab-content-area'), {childList:true});
    if (screen) observe(screen, {attributes:true, attributeFilter:['class']});
    if (host) observe(document.getElementById(host.split('.')[0].slice(1)), {attributes:true,attributeFilter:['class']});
    if (frame) {
      frame.addEventListener('load', observeFrame);
      observeFrame();
    }
    if (!host && destination === origin && !screen) resume();
  }

  // A workspace can already exist or can be loading in an iframe.
  function atWorkspaceFrame(path, openTarget) {
    const page = document.getElementById(tabState.activeTabId);
    const frame = page?.querySelector('iframe');
    if (!frame) { showToast('设置页面未能打开，请重试。', 'warning'); return; }
    const open = async () => {
      if (!frame.isConnected || tabState.activeTabId !== page.id) return;
      try {
        if (frame.contentWindow.location.pathname !== path ||
            await openTarget(frame.contentWindow) === false) throw new Error();
      } catch (_) { showToast('暂时无法打开配置，请在当前页面重试。', 'warning'); }
    };
    if (frame.contentDocument?.readyState === 'complete' &&
        frame.contentDocument.location.pathname === path) return open();
    frame.addEventListener('load', open, {once: true});
  }

  function openCaseGuide(openTarget) {
    openCaseManagerTab();
    return atWorkspaceFrame('/case-manager', openTarget);
  }

  function openSmsSync() {
    return openCaseGuide(page => page.openJudicialSyncGuide());
  }

  const paths = {
    compass:'M21.5 12a9.5 9.5 0 1 1-19 0 9.5 9.5 0 0 1 19 0ZM16.5 7.5l-2.8 6.2-6.2 2.8 2.8-6.2Z',
    manual:'M13 5H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8M18 3l3 3-10 10-4 1 1-4Z',
    folder:'M2.5 7V6a2 2 0 0 1 2-2h5l2.6 2.6h7.4a2 2 0 0 1 2 2v9.2a2 2 0 0 1-2 2h-15a2 2 0 0 1-2-2V7ZM2.5 10h19',
    book:'M12 6c-3-2-6-2-10-1v14c4-1 7-1 10 1 3-2 6-2 10-1V5c-4-1-7-1-10 1v14',
    search:'M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0ZM15 15l6 6',
    grid:'M3 5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2ZM3 11h18M11 11v10',
    spark:'M10 3c1 6.5 2.5 8 9 9-6.5 1-8 2.5-9 9-1-6.5-2.5-8-9-9 6.5-1 8-2.5 9-9ZM19 2v6m-3-3h6',
    model:'M6 8V5a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v3m-12 0h12a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2Zm3 5v2m6-2v2M2 12v4m20-4v4',
    inbox:'M3 13l3-9h12l3 9v5a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Zm0 0h5l1.5 2h5l1.5-2h5',
    court:'M2.5 8 12 3l9.5 5v1h-19ZM5 12v5m4.7-5v5m4.6-5v5M19 12v5M3 20h18',
    sms:'M3 11a9 8 0 1 1 4.5 7L3 20l1-5Z M8 10h8m-8 3h5',
    sync:'M4 10a8.2 8.2 0 0 1 14-4l2 3m0-5v5h-5m5 5a8.2 8.2 0 0 1-14 4l-2-3m0 5v-5h5',
    contacts:'M6 3h12a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2ZM2 8h4m-4 8h4m9-7a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0Zm-7 8a4.7 4.7 0 0 1 9 0',
    mail:'M2 6a1.5 1.5 0 0 1 1.5-1.5h17A1.5 1.5 0 0 1 22 6v12a1.5 1.5 0 0 1-1.5 1.5h-17A1.5 1.5 0 0 1 2 18ZM2 6l10 7L22 6',
    keys:'M2 6a1 1 0 0 1 1-1h18a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1ZM6 9h.1m3.9 0h.1m3.9 0h.1m3.9 0h.1M6 12h.1m3.9 0h.1m3.9 0h.1m3.9 0h.1M8 15h8',
    prev:'M15 5l-7 7 7 7', next:'M9 5l7 7-7 7',
    down:'M5 9l7 7 7-7', jump:'M5 19 19 5H7m12 0v12', check:'M5 12l5 5L20 6',
    zoom:'M4 9V4h5m6 0h5v5m0 6v5h-5m-6 0H4v-5', replay:'M4 10a8.5 8.5 0 1 1 1.5 7M4 4v6h6',
    play:'M6.5 4v16l13-8Z', pause:'M7 5h3v14H7Zm7 0h3v14h-3Z',
  };
  function icon(name) {
    if (name === 'workbuddy') return '<img src="/static/workbuddy-brand.png" alt="" width="21" height="21">';
    return `<svg aria-hidden="true" viewBox="0 0 24 24"><path d="${paths[name]}"/></svg>`;
  }

  let launchTimer;
  function open(initialClip) {
    clearTimeout(launchTimer);
    if (resumeVisit) { resumeVisit(); return; }
    if (document.getElementById('stella-welcome')) return;
    const previousFocus = document.activeElement;
    const topics = lessons();
    const overlay = document.createElement('div');
    overlay.id = 'stella-welcome';
    overlay.className = 'welcome-overlay';
    overlay.hidden = true;
    if (typeof overlay.showPopover === 'function') overlay.setAttribute('popover', 'manual');
    overlay.innerHTML = `
      <section class="welcome-dialog" role="dialog" aria-modal="true" aria-labelledby="welcome-title">
        <aside class="welcome-rail">
          <div class="welcome-brand">${icon('compass')}新手引导</div>
          <button type="button" class="welcome-picker" aria-controls="welcome-nav" aria-expanded="false">
            ${icon('compass')}新手引导<span>选择主题</span>${icon('down')}
          </button>
          <nav class="welcome-nav" id="welcome-nav" aria-label="引导主题">${topics.map(t => `
            ${t.group ? '<div class="welcome-group">' + t.group + '</div>' : ''}
            <button type="button" class="welcome-topic" data-topic="${t.icon}">${icon(t.icon)}<span>${t.label}</span>${t.icon === 'manual' ? '<small>无需 AI</small>' : ''}</button>`).join('')}</nav>
        </aside>
        <label class="welcome-pref" title="可随时从设置顶部重新打开新手引导">
          <input id="welcome-dismiss" type="checkbox">${icon('check')}下次不再提示
        </label>
        <div class="welcome-main">
          <header class="welcome-head">
            <h2 id="welcome-title" tabindex="-1"></h2>
            <span class="welcome-sample">实机录屏 · 示例数据</span>
            <div class="welcome-jump">
              <button class="welcome-visit" type="button"></button>
              <div class="welcome-options" id="welcome-options" hidden></div>
            </div>
            <button class="welcome-close" type="button" aria-label="关闭引导"><i class="apex-close-icon" aria-hidden="true"></i></button>
          </header>
          <div class="welcome-connector welcome-text" hidden>
            <p>先登录 WorkBuddy 桌面版。打开任务中心，选择 WorkBuddy，点「连接管理」里的「连接 WorkBuddy」。看到「本机已配置」后，按图启用。</p>
          </div>
          <div class="welcome-stage">
            <video muted playsinline disablepictureinpicture preload="auto"></video>
            <button class="welcome-surface" type="button" tabindex="-1" aria-label="播放演示"></button>
            <div class="welcome-missing" hidden>
              <span>暂时无法播放。可按下方说明逐步操作。</span>
              <button type="button" class="welcome-retry">重新加载</button>
            </div>
          </div>
          <div class="welcome-track">
            <button class="welcome-back" type="button" aria-label="上一步" title="上一步（←）">${icon('prev')}</button>
            <button class="welcome-play" type="button" aria-label="播放演示"></button>
            <button class="welcome-forward" type="button" aria-label="下一步" title="下一步（→）">${icon('next')}</button>
            <input class="welcome-seek" type="range" min="0" max="1" value="0" step="0.01" aria-label="演示进度">
            <span class="welcome-count"></span>
            <select class="welcome-rate" aria-label="播放速度" title="播放速度">
              <option value="0.75">0.75×</option><option value="1" selected>1×</option>
              <option value="1.25">1.25×</option><option value="1.5">1.5×</option>
              <option value="2">2×</option>
            </select>
            <button class="welcome-expand" type="button" aria-label="放大观看" aria-pressed="false" title="放大观看">${icon('zoom')}</button>
          </div>
          <footer class="welcome-foot">
            <div class="welcome-text" aria-live="polite" aria-atomic="true">
              <h3 class="welcome-step-title"></h3><p></p>
            </div>
            <div class="welcome-controls">
              <button class="welcome-next" type="button"></button>
            </div>
          </footer>
        </div>
        <section class="welcome-detail" role="dialog" aria-modal="true" aria-labelledby="welcome-detail-title" hidden>
          <header><h3 id="welcome-detail-title">为什么要接入 AI？</h3>
            <button type="button" aria-label="返回引导"><i class="apex-close-icon" aria-hidden="true"></i></button></header>
          <div class="welcome-help" tabindex="0">
            <p>用材料自动建案前，请先配置可用的模型。可以直接使用全局默认模型，也可以在「各功能默认模型」里单独设置「新建案件智能识别」。只想手动登记或收录文件，可以跳过这一步。</p>
            <h4>从一个具体问题开始</h4><p>打开「AI 增强」，添加一份合同，问“付款条件写在哪一条？请给出页码和原文”。再打开引用的文件核对。</p>
            <h4>整理案件和知识</h4><p>可以在案件中台梳理时间轴，也可以为收录的文章生成摘要，或围绕知识库中的资料提问。</p>
            <h4>扫描件与隐私</h4><p>支持视觉输入的模型可以阅读图片和扫描页。需要云端 OCR 时，请先查看授权提示。在线服务会收到所选内容，也可能计费。使用前请确认材料可以分享。</p>
          </div>
        </section>
      </section>`;
    document.body.append(overlay);
    const find = sel => overlay.querySelector(sel);
    const heading = find('h2'), pref = find('#welcome-dismiss');
    const picker = find('.welcome-picker');
    const nav = [...overlay.querySelectorAll('.welcome-topic')];
    const visit = find('.welcome-visit'), options = find('.welcome-options');
    const dialog = find('.welcome-dialog'), detail = find('.welcome-detail');
    const video = find('video'), surface = find('.welcome-surface');
    const play = find('.welcome-play'), seek = find('.welcome-seek'), rate = find('.welcome-rate');
    const back = find('.welcome-back'), forward = find('.welcome-forward'), next = find('.welcome-next');
    const expand = find('.welcome-expand'), missing = find('.welcome-missing');
    const clock = find('.welcome-count');
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
    let topic, index, start, source, request, animate, autoPlay, dragging = false;
    try { pref.checked = localStorage.getItem(key) === '1'; } catch (_) { /* Private browsing. */ }

    function release() {
      request?.abort();
      seek.disabled = true;
      pause();
      video.style.transform = '';
      video.removeAttribute('src');
      video.load();
      if (source) URL.revokeObjectURL(source);
      source = null;
    }
    function close() {
      release();
      document.removeEventListener('visibilitychange', pause);
      try {
        if (pref.checked) localStorage.setItem(key, '1');
        else localStorage.removeItem(key);
      } catch (_) { showToast('无法保存新手引导偏好，请检查本机存储空间。', 'warning'); }
      overlay.remove();
      previousFocus?.focus({preventScroll:true});
    }

    function time(seconds) {
      return Math.floor(seconds / 60) + ':' + String(Math.floor(seconds % 60)).padStart(2, '0');
    }
    function setCue(n) {
      if (n === index) return;
      index = n;
      find('.welcome-step-title').textContent = topic.cues[n][1];
      find('.welcome-foot .welcome-text p').textContent = topic.cues[n][2];
      back.disabled = n === 0;
      forward.disabled = n === topic.cues.length - 1;
    }
    function frameView(t) {
      const shot = closeUps[topic.clip]?.find(([from, to]) => t >= from && t < to);
      if (!shot || reduced.matches || dialog.classList.contains('expanded')) {
        if (video.style.transform) video.style.transform = '';
        return;
      }
      const [from, to, zoom, x, y] = shot;
      const progress = Math.min(1, (t - from) / .85, (to - t) / .85);
      const scale = 1 + (zoom - 1) * progress ** 2 * (3 - 2 * progress);
      video.style.transformOrigin = x + '% ' + y + '%';
      video.style.transform = 'scale(' + scale + ')';
    }
    function sync() {
      if (seek.disabled) return;
      const total = video.duration - start;
      frameView(video.currentTime);
      const elapsed = Math.max(0, video.currentTime - start);
      const upcoming = topic.cues.findIndex(cue => cue[0] > video.currentTime + .015);
      setCue(upcoming < 0 ? topic.cues.length - 1 : Math.max(0, upcoming - 1));
      seek.value = elapsed;
      seek.style.setProperty('--played', 100 * elapsed / total + '%');
      const stamp = time(elapsed) + ' / ' + time(total);
      if (clock.textContent !== stamp) {
        clock.textContent = stamp;
        seek.setAttribute('aria-valuetext', stamp);
      }
    }
    function stopTick() {
      if (animate == null) return;
      if (video.cancelVideoFrameCallback) video.cancelVideoFrameCallback(animate);
      else cancelAnimationFrame(animate);
    }
    function tick() {
      sync();
      if (!video.paused && !video.ended) {
        animate = video.requestVideoFrameCallback ? video.requestVideoFrameCallback(tick) : requestAnimationFrame(tick);
      }
    }
    function updatePlay() {
      const [name, label] = !video.paused ? ['pause','暂停'] : video.ended ? ['replay','重播'] : ['play','播放演示'];
      play.innerHTML = icon(name);
      play.classList.toggle('replay', name === 'replay');
      play.title = label;
      play.setAttribute('aria-label', label);
      surface.setAttribute('aria-label', label);
      stopTick();
      tick();
    }
    function pause() {
      autoPlay = false;
      video.pause();
      stopTick();
    }
    function resume() {
      if (seek.disabled || overlay.hidden || document.hidden) return;
      if (video.ended || video.currentTime < start) video.currentTime = start;
      video.playbackRate = Number(rate.value);
      video.play().catch(() => { if (overlay.isConnected) updatePlay(); });
    }
    function togglePlayback() {
      if (video.paused) resume();
      else pause();
    }
    function move(n) {
      if (n < 0 || n >= topic.cues.length) return;
      pause();
      if (seek.disabled) { setCue(n); return; }
      video.currentTime = topic.cues[n][0];
      sync();
    }
    function fail() {
      pause();
      seek.disabled = play.disabled = surface.disabled = true;
      missing.hidden = false;
      clock.textContent = '';
    }
    // Each short clip is requested once as a complete asset. A blob URL allows
    // native WebKit to seek without asking an offline cache for byte ranges.
    async function loadClip() {
      release();
      index = -1;
      start = topic.cues[0][0];
      setCue(0);
      if (dialog.classList.contains('expanded')) expand.click();
      const connector = find('.welcome-connector');
      connector.hidden = topic.icon !== 'workbuddy';
      find('.welcome-stage').hidden = find('.welcome-track').hidden = !connector.hidden;
      if (!connector.hidden) {
        if (!connector.querySelector('figure')) connector.append(window.StellaWorkBuddyGuide.diagram());
        return;
      }
      missing.hidden = true;
      seek.disabled = play.disabled = surface.disabled = true;
      seek.value = 0;
      seek.style.setProperty('--played', '0%');
      clock.textContent = '';
      video.setAttribute('aria-label', topic.title + '操作录屏');
      updatePlay();
      autoPlay = !reduced.matches && !document.hidden;
      request = new AbortController();
      const {signal} = request;
      try {
        const result = await fetch(videoURL(topic.clip), {signal});
        if (!result.ok) throw new Error('Missing recording');
        const blob = await result.blob();
        if (signal.aborted) return;
        source = URL.createObjectURL(blob);
        video.src = source;
      } catch (_) {
        if (!signal.aborted) fail();
      }
    }
    video.muted = true;
    video.onloadedmetadata = () => {
      if (!source || video.currentSrc !== source) return;
      if (!Number.isFinite(video.duration) || video.duration <= start) { fail(); return; }
      seek.max = video.duration - start;
      seek.disabled = play.disabled = surface.disabled = false;
      video.playbackRate = Number(rate.value);
      if (topic.cues[index][0]) video.currentTime = topic.cues[index][0];
      sync();
      if (autoPlay) resume();
    };
    video.onerror = () => { if (source && video.src === source) fail(); };
    video.onplay = video.onpause = video.onended = updatePlay;
    video.ontimeupdate = video.onseeked = sync;
    document.addEventListener('visibilitychange', pause);
    find('.welcome-retry').onclick = loadClip;
    surface.onclick = play.onclick = togglePlayback;
    rate.onchange = () => { video.playbackRate = Number(rate.value); };
    seek.onpointerdown = () => { dragging = !video.paused; pause(); };
    seek.oninput = () => { video.currentTime = start + Number(seek.value); sync(); };
    seek.onpointerup = seek.onpointercancel = () => {
      if (dragging) resume();
      dragging = false;
    };
    back.onclick = () => move(index - 1);
    forward.onclick = () => move(index + 1);
    expand.onclick = () => {
      const expanded = dialog.classList.toggle('expanded');
      expand.setAttribute('aria-pressed', String(expanded));
      expand.title = expanded ? '还原大小' : '放大观看';
      expand.setAttribute('aria-label', expand.title);
      expand.focus({preventScroll:true});
      sync();
    };
    function toggleOptions(show) {
      options.hidden = !show;
      if (topic.actions.length > 1) visit.setAttribute('aria-expanded', String(show));
      if (show) { pause(); options.firstElementChild.focus(); }
    }
    function launch([, run, target]) {
      pause();
      toggleOptions(false);
      if (run === 'help') { detail.hidden = false; find('.welcome-detail button').focus(); }
      else startVisit(overlay, run, target);
    }
    function select(i) {
      topic = topics[i];
      nav.forEach((button, n) => {
        if (n === i) button.setAttribute('aria-current', 'true');
        else button.removeAttribute('aria-current');
      });
      heading.textContent = topic.title;
      find('.welcome-sample').hidden = topic.icon === 'workbuddy';
      const multiple = topic.actions.length > 1;
      const label = topic.menu || topic.actions[0][0];
      visit.innerHTML = label + icon(multiple ? 'down' : 'jump');
      visit.removeAttribute('aria-expanded');
      visit.removeAttribute('aria-controls');
      options.replaceChildren();
      if (multiple) {
        visit.setAttribute('aria-controls', options.id);
        topic.actions.forEach(action => {
          const [title, run] = action;
          const external = typeof run === 'string' && run !== 'help';
          const item = document.createElement(external ? 'a' : 'button');
          item.innerHTML = title + (run === 'help' ? '' : icon('jump'));
          if (external) {
            item.href = run;
            item.target = '_blank';
            item.rel = 'noopener';
            item.onclick = () => toggleOptions(false);
          } else {
            item.type = 'button';
            item.onclick = () => launch(action);
          }
          options.append(item);
        });
      }
      toggleOptions(false);
      visit.onclick = () => multiple ? toggleOptions(options.hidden) : launch(topic.actions[0]);
      const following = topics[i + 1];
      next.innerHTML = following ? '下一节 · ' + following.label + icon('next') : '完成' + icon('check');
      next.onclick = following ? () => {
        select(i + 1);
        if (!picker.offsetWidth) nav[i + 1].scrollIntoView({block:'nearest'});
        heading.focus({preventScroll:true});
      } : close;
      find('.welcome-main').scrollTop = 0;
      loadClip();
    }
    function closeDetail() {
      detail.hidden = true;
      visit.focus({preventScroll:true});
    }
    function pickTopic(show) {
      if (picker.getAttribute('aria-expanded') === String(show)) return;
      picker.setAttribute('aria-expanded', String(show));
      if (show) {
        pause();
        toggleOptions(false);
        find('.welcome-topic[aria-current]').focus();
      }
    }
    picker.onclick = () => pickTopic(picker.getAttribute('aria-expanded') !== 'true');
    nav.forEach((button, i) => button.onclick = () => {
      select(i);
      if (picker.offsetWidth) {
        pickTopic(false);
        heading.focus({preventScroll:true});
        find('.welcome-main').scrollTop = 0;
      }
    });
    find('.welcome-close').onclick = close;
    find('.welcome-detail button').onclick = closeDetail;
    function dismissMenus(event) {
      if (!options.hidden && !event.target.closest('.welcome-jump')) toggleOptions(false);
      if (!event.target.closest('.welcome-rail')) pickTopic(false);
    }
    overlay.addEventListener('focusin', dismissMenus);
    overlay.addEventListener('click', event => {
      // WebKit pointer clicks can leave focus on the underlying document.
      if (overlay.isConnected && !overlay.hidden && !overlay.contains(document.activeElement)) {
        (dialog.classList.contains('expanded') ? expand : heading).focus({preventScroll:true});
      }
      dismissMenus(event);
    });
    overlay.addEventListener('keydown', event => {
      event.stopPropagation();
      if (event.key === 'Escape') {
        event.preventDefault();
        if (!detail.hidden) closeDetail();
        else if (!options.hidden) { toggleOptions(false); visit.focus(); }
        else if (picker.offsetWidth && picker.getAttribute('aria-expanded') === 'true') { pickTopic(false); picker.focus(); }
        else if (dialog.classList.contains('expanded')) expand.click();
        else close();
        return;
      }
      if (event.key === 'Tab') {
        const root = detail.hidden ? overlay : detail;
        const controls = [...root.querySelectorAll('button:enabled:not([tabindex="-1"]),a[href],input:enabled,select,[tabindex="0"]')]
          .filter(control => control.getClientRects().length && !control.closest('[hidden]'));
        const n = controls.indexOf(document.activeElement);
        if (n === -1 || (event.shiftKey ? n === 0 : n === controls.length - 1)) {
          event.preventDefault();
          controls[event.shiftKey ? controls.length - 1 : 0].focus();
        }
      } else if (event.target === rate || event.target === seek) {
        return;
      } else if (event.code === 'Space' && event.target === heading) {
        event.preventDefault();
        togglePlayback();
      } else if (detail.hidden && options.hidden && ['ArrowRight','ArrowLeft'].includes(event.key)) {
        event.preventDefault();
        move(index + (event.key === 'ArrowRight' ? 1 : -1));
      }
    });
    const initial = Math.max(0, topics.findIndex(item => item.clip === initialClip));
    select(initial);
    showOverlay(overlay);
    if (initial) nav[initial].scrollIntoView({block:'nearest'});
  }

  window.StellaWelcome = {open, openSmsSync, openSmsSetup: () => open('sync-setup')};
  window.addEventListener('load', () => {
    try {
      if (!localStorage.getItem(key) && !document.getElementById('stella-welcome')) launchTimer = setTimeout(open, 800);
    } catch (_) { /* Only open on request if local storage is unavailable. */ }
  });
})();
