// Register the local panel before settings-accordion collects its sections.
(() => {
  'use strict';
  if (window.top !== window || !['127.0.0.1', 'localhost'].includes(location.hostname)) return;
  const overlay = document.getElementById('settings-modal-overlay');
  const nav = overlay?.querySelector('#phone-sync-navigation');
  const panel = overlay?.querySelector('#phone-sync-panel');
  if (!nav || !panel) return;
  nav.replaceWith(nav.content);
  panel.replaceWith(panel.content);
  const section = overlay.querySelector('#settings-section-phone-sync');
  const get = name => section.querySelector('#phone-sync-' + name);
  const action = name => section.querySelector('[data-action="' + name + '"]');
  let smsPlatform = 'android';
  let preferShortcut = true;
  let expiredDownload = null;
  const rememberAppleFile = ticket => ticket.repair ? {apple:true, repair:true} : {apple:true};
  let appleMode = true;
  let repairing = false;
  let fromDownloadPage = false;
  const selectors = section.querySelectorAll('[data-sms-os]');
  function selectSmsPlatform(name) {
    smsPlatform = name;
    for (const option of selectors) option.setAttribute('aria-pressed', String(option.dataset.smsOs === name));
    for (const guide of section.querySelectorAll('[data-sms-steps]')) guide.hidden = guide.dataset.smsSteps !== name;
    action('sms-auto').hidden = name !== 'android';
    if (state) render(state);
  }
  let platformChosen = false;
  for (const option of selectors) option.onclick = () => {
    platformChosen = true;
    selectSmsPlatform(option.dataset.smsOs);
  };
  function showMacSync(cap) {
    const mac = ['darwin', 'macos'].includes(cap?.platform) && cap.judicial_message_input !== 'manual';
    get('sms-mac').hidden = !mac;
    get('sms-old-mac').hidden = !mac;
    // A Mac with Messages needs neither a LAN invitation nor Shortcuts.
    // Keep advanced pairing available without presenting two setup paths.
    const direct = get('sms-apple-resume');
    if (mac) get('sms-direct-title').after(direct);
    else get('sms-trial').before(direct);
    get('sms-direct-title').textContent = mac ? '改用 iPhone 快捷指令或手动补录' : '其他方式';
    get('sms-ios-limit').textContent = mac
      ? '手机提示连接不安全时请停止，改用上方「设置自动收件」。'
      : '手机提示连接不安全时请停止，不用更改手机设置。';
    if (mac && !platformChosen) selectSmsPlatform('ios');
  }
  get('sms-trial').ontoggle = () => { if (state && smsPlatform === 'ios') render(state); };
  for (const name of ['sms-legacy', 'sms-older']) {
    get(name).ontoggle = () => {
      if (get(name).open) {
        const legacy = name === 'sms-legacy';
        get(legacy ? 'sms-older' : 'sms-legacy').open = false;
        if (step < 0 && !state?.sms?.shortcut) appleMode = legacy;
      }
      if (state && smsPlatform === 'ios') render(state);
    };
  }
  action('sms-mac').onclick = () => {
    if (!window.StellaWelcome?.openSmsSync || window.StellaOffline?.offline) {
      get('sms-ios-status').textContent = '暂时打不开，请稍后到「案件系统」的「司法短信」页点「同步助手」。';
      return;
    }
    closeSettingsModal();
    window.StellaWelcome.openSmsSync();
  };

  // One instruction at a time. A successful GET is not proof of installation,
  // and pairing succeeds only after a check from this invitation's phone.
  const steps = [
    {title:'先在 iPhone 上安装 Scriptable', text:'用「相机」扫下面的码，在 App Store 点「获取」。装好后打开一次，再回到这里。',
      note:'免费使用，不用购买。这个工具会在手机上处理选中的短信。只添加你信任的指令和脚本。',
      help:'没有看到二维码？',hint:'在 iPhone 上打开 App Store，搜索 Scriptable。装好后点电脑上的「装好了，下一步」。'},
    {title:'准备连接这台电脑', text:'请让 iPhone 和电脑连上同一个 Wi-Fi。点下方按钮会开启手机同步，只允许这部 iPhone 投递司法短信，不能查看案件。',
      note:'请确认添加的是「Stella 法院短信」。在你自己的电脑上操作，不要把连接码发给别人。',next:'显示连接码',
      help:'还没有添加新版？',hint:'点「上一步」，按提示装好 Scriptable。再点「装好了，下一步」。如果看到系统安全警告，请停止下载。'},
    {title:'请用「Stella 法院短信」扫码', text:'在 iPhone 上打开「快捷指令」，点「Stella 法院短信」卡片。允许相机和本地网络访问，对准这个码。',
      note:'这次请从卡片里扫码。电脑收到手机确认后，会自动进入下一步。',next:'刷新连接码',
      help:'看到了「如果」「显示」，或者没打开相机？',hint:'不用改内容。看到很多操作时，点屏幕右下角的 ▶。卡片右上角有 ▶ 时也可以直接点它。已经连过旧地址的，提示连不上时，在一分钟内再点一次，选择重新扫码。'},
    {title:'电脑已收到连接确认',text:'还需要在 iPhone 上选一次，哪些短信可以发给这台电脑。',next:'设置自动收件',
      note:'这一步只确认了连接。等电脑实际收到通知后，才会显示收件时间。'},
    {title:'在 iPhone 上点「自动化」',text:'打开「快捷指令」，点屏幕底部的「自动化」。',next:'我点了「自动化」',
      help:'没看到「自动化」？',hint:'如果还在指令内容页，点「完成」或返回箭头。下面的内容不用改。'},
    {title:'选择「信息」',text:'点右上角的「＋」，再点绿色的「信息」。',note:'第一次使用，没有「＋」？点「新建自动化」或「创建个人自动化」。',next:'我看到了「发件人」'},
    {title:'只选发件人 12368',text:'点「发件人」旁的「选取」，选 12368，再点「完成」。「信息包含」留空。',next:'选好了',
      help:'找不到 12368？',hint:'先把 12368 存成手机联系人，只保留这一个号码，再回来选它。不要选其他联系人。'},
    {title:'选择「立即运行」',text:'点「立即运行」，再点右上角的「下一步」。',next:'我点了「下一步」',
      help:'没有「立即运行」？',hint:'请先停止设置，保留手机原短信。需要每次询问的系统版本还不能保证自动收件。'},
    {title:'点「Stella 法院短信」',text:'直接点这个名字。如果右上角有「完成」，再点一下。不用新建空白指令。',next:'设置定时补发',
      note:'以后收到符合条件的新短信时，手机会尝试发送。电脑不在身边时，手机会先保留一份加密副本。'},
    {title:'选一个电脑通常开着的时间',text:'回到「自动化」，点「＋」→「特定时间」。选一个你通常在律所的时间，选「每天」。',next:'时间选好了',
      note:'如果电脑当时没开或没连同一个 Wi-Fi，手机还会在下次收件或定时运行时重试。'},
    {title:'让手机每天自动补发',text:'选「立即运行」，点「下一步」，再选一次「Stella 法院短信」。如果有「完成」，点一下。',next:'我已设置'},
    {title:'去「司法短信」看收件结果',text:'请让电脑开着 Stella。以后收到 12368 的法院通知，可以在「案件系统 → 司法短信」中查看。',next:'完成',
      note:'电脑无法检查手机上的两条自动化。内测期间请保留原短信，核对是否漏收。'}
  ];
  const appleSteps = {
    2: {title:'点刚添加的指令右上角 ▶',text:'如果弹出菜单，点「扫码连接电脑」。用弹出的相机扫下面的连接码。',
        note:'只扫自己的电脑。允许相机和本地网络访问。旧连接下待发的短信会留在手机上。',next:'刷新连接码'},
    3: {title:'iPhone 已连接',text:'点「Stella 司法收件」卡片中间，找到提示的栏目，点蓝色 ❯ 展开。',
        note:'已打开的不用关。电脑看不到开关状态，请在「司法短信」核对新通知，保留手机原件。'}
  };
  let step = -1, attempt = '', storeQR = '', checkUntil = 0;
  const linkedPhone = sms => sms?.devices?.find(d => d.iphone && (d.test || d.received));
  let checkingApple = null;
  let appleId = '';
  let appleCheck = null;
  function appleReceipt(device) {
    const format = t => new Date(t * 1000).toLocaleString('zh-CN', {hour12:false});
    const times = [];
    if (device.delivered_at) times.push('新短信已送达 ' + format(device.delivered_at));
    if (device.retried_at) times.push('待发短信已补发 ' + format(device.retried_at));
    return times.length ? times.join('。') + '。请到「案件系统 → 司法短信」核对。' : '';
  }
  const appleDevices = sms => sms?.devices?.filter(d => d.apple) || [];
  const awaitingApple = (sms, id) => id && sms?.devices?.find(d => d.apple && !d.test && d.pending_attempt === id);
  const confirmedAt = d => new Date(d.test * 1000).toLocaleString('zh-CN', {hour12:false});
  const switchWords = ['法', '仲裁', '债', '平台', '审判流程', '12368', '号'];
  let switchRequest = null;
  function clearSwitchGuide() {
    switchRequest?.abort();
    switchRequest = null;
    get('sms-switch-guide').hidden = true;
    get('sms-switch-example').hidden = true;
    get('sms-switch-title').textContent = get('sms-switch-reason').textContent = '';
    get('sms-switch-word').textContent = '法';
  }

  // Once per visible guide, never on startup or on each connection poll.
  // These are matches against past text, not the state of the phone's switches.
  async function showSwitchGuide() {
    if (switchRequest) return;
    const current = switchRequest = new AbortController();
    const guide = get('sms-switch-guide');
    const anchor = step === 3 ? get('sms-step-text') : get('sms-automation').querySelector('summary');
    anchor.after(guide);
    const title = get('sms-switch-title'), reason = get('sms-switch-reason');
    title.textContent = '正在用电脑里的司法短信帮你选…';
    // Don't show the first filter while a different one may be recommended.
    get('sms-switch-example').hidden = true;
    guide.hidden = false;
    const timeout = setTimeout(() => current.abort(), 3500);
    let plan;
    try {
      const response = await fetch('/api/case-manager/judicial-messages/setup/iphone-switches', {
        headers:{'X-Stella-Desktop':'1'}, credentials:'same-origin', cache:'no-store', signal:current.signal
      });
      if (response.ok) plan = await response.json();
    } catch (_) {
      // Older or unavailable desktop service: leave all seven rules available.
    } finally {
      clearTimeout(timeout);
    }
    if (switchRequest !== current) return;
    get('sms-switch-example').hidden = false;
    const {total, matched, positions} = plan || {};
    const valid = Number.isInteger(total) && total > 0 && total <= 200 &&
      Number.isInteger(matched) && matched >= 0 && matched <= total;
    if (valid && matched === total && Array.isArray(positions) && positions.length &&
        positions.length < switchWords.length &&
        positions.every((n, i) => Number.isInteger(n) && n > (positions[i-1] || 0) && n <= switchWords.length)) {
      const lines = positions.map(n => '第 ' + n + ' 栏「' + switchWords[n-1] + '」');
      title.textContent = (lines.length === 1 ? '先开这一栏' : '先开这 ' + lines.length + ' 栏') + '\n' + lines.join('、');
      get('sms-switch-word').textContent = switchWords[positions[0]-1];
      reason.textContent = '对照电脑里 ' + total + ' 条旧短信，每条都含' +
        (lines.length === 1 ? '这个词' : '其中一个词') + '。新短信可能用别的词，想尽量收全请开前 7 项。';
    } else if (valid) {
      title.textContent = '想尽量收全，打开前 7 项';
      reason.textContent = matched < total
        ? '对照电脑里 ' + total + ' 条旧短信，有 ' + (total - matched) + ' 条不含这些词。全开也可能漏收，请核对手机原件。'
        : '对照电脑里 ' + total + ' 条旧短信，建议按顺序逐项打开。看到「上午 10:00」就停。';
    } else {
      title.textContent = '先开第 1 栏「法」';
      reason.textContent = (total === 0 ? '还没有可对照的旧短信。' : '暂时无法对照旧短信。') +
        '只开这一栏，只会检查含「法」的新短信，可能漏收仲裁等通知。想尽量收全请开前 7 项。';
    }
  }
  get('sms-automation').ontoggle = () => { if (active && state) render(state); };
  function continueApple(device) {
    // The visible list may be one poll behind. Don't count an older CHECK
    // which arrived before this user asked to verify the saved connection.
    if (device.test) return request('status', {}, device.id);
    appleMode = true;
    attempt = device.pending_attempt;
    checkUntil = Date.now() + 130000;
    goToStep(2);
    request('status');
  }
  function stepImage(src) {
    const image = get('sms-step-code');
    const examples = !!src && appleMode && step === 2;
    get('sms-run-help').hidden = !examples || repairing;
    get('sms-run-examples').hidden = !examples;
    image.hidden = !src;
    if (!src) image.removeAttribute('src');
    else if (image.getAttribute('src') !== src) image.src = src;
  }
  async function storeImage() {
    try {
      if (!storeQR) {
        const res = await fetch('/api/phone-sync/sms-iphone-store', {
          credentials:'same-origin', cache:'no-store', headers:{'X-Stella-Desktop':'1'}
        });
        if (!res.ok) throw Error();
        storeQR = (await res.json()).qr;
      }
      if (active && step === 0 && smsPlatform === 'ios') stepImage(storeQR);
    } catch (_) {
      if (step === 0) get('sms-step-text').textContent = '在 iPhone 上打开 App Store，搜索 Scriptable，点「获取」。';
    }
  }
  function goToStep(index, next = state) {
    const wasPairing = step === 2;
    step = index;
    if (step !== 3) appleCheck = null;
    clearSwitchGuide();
    if (step !== 2) repairing = fromDownloadPage = false;
    get('sms-repair-help').open = get('sms-run-help').open = false;
    get('sms-repair-help').hidden = true;
    if (wasPairing && step !== 2) {
      const ticket = next?.sms?.pairing;
      if (attempt && ticket?.iphone && !!ticket.apple === appleMode && ticket.attempt === attempt) {
        request('sms-iphone-close', {attempt, apple:appleMode});
      }
      attempt = '';
      checkingApple = null;
    }
    get('sms-ios-status').textContent = '';
    const guide = get('sms-ios-guide');
    guide.hidden = step < 0;
    const current = appleMode ? appleSteps[step] : steps[step];
    const scriptHelp = get('sms-script-help');
    scriptHelp.open = false;
    scriptHelp.hidden = !appleMode || step !== 2;
    get('sms-rescan').open = get('sms-verify').open = false;
    get('sms-rescan').hidden = true;
    const trouble = get('sms-trouble');
    trouble.open = false;
    trouble.hidden = !current?.help;
    if (current) {
      trouble.querySelector('summary').textContent = current.help || '';
      trouble.querySelector('p').textContent = current.hint || '';
      get('sms-step').textContent = step < 3 ? '连接 iPhone' : step === 3 ? '连接确认' :
        step < 9 ? '自动收件 · 第 ' + (step-3) + ' 步，共 5 步' : step < 11 ? '定时补发' : '设置指引结束';
      get('sms-step-title').textContent = current.title;
      get('sms-step-text').textContent = current.text;
      get('sms-step-note').textContent = current.note || '';
      action('sms-next').textContent = current.next || '';
    }
    get('sms-step-time').textContent = '';
    stepImage('');
    if (step === 0) storeImage();
    action('sms-shortcut').hidden = step !== 0;
    action('sms-next').hidden = step === 0;
    action('sms-back').hidden = appleMode || step === 3;
    action('sms-exit').hidden = !appleMode && step === steps.length - 1;
    action('sms-exit').textContent = appleMode && step === 3 ? '完成' : '退出引导';
    if (next) render(next);
    const entry = !get('sms-mac').hidden && !get('sms-trial').open ? 'sms-mac' :
      action('sms-apple-added').hidden ? 'sms-apple-repair' : 'sms-apple-added';
    (step >= 0 ? get('sms-step-title') : action(appleMode ? entry : 'sms-start')).focus({preventScroll:true});
    (step >= 0 ? guide : get('sms-ios-start')).scrollIntoView({block:'nearest'});
  }
  function startGuide() {
    if (appleMode) return request('sms-apple-pair');
    goToStep(1);
    if (state?.sms?.shortcut) request('sms-shortcut-close');
  }
  action('sms-probe').onclick = () => {
    get('sms-older').open = get('sms-legacy').open = false;
    request('sms-shortcut', {probe:true});
  };
  action('sms-apple').onclick = action('sms-apple-update').onclick = action('sms-apple-compact').onclick = () => {
    appleMode = true;
    request('sms-shortcut', {apple:true});
  };
  action('sms-apple-added').onclick = () => {
    if (state?.sms?.apple_error) return request('sms-apple-retry');
    const phones = appleDevices(state?.sms);
    if (phones.length === 1) return continueApple(phones[0]);
    if (phones.length > 1) return get('sms-list').querySelector('[data-apple-check]')?.focus();
    appleMode = true;
    startGuide();
  };
  action('sms-apple-new').onclick = () => { appleMode = true; startGuide(); };
  action('sms-apple-repair').onclick = action('sms-apple-fix').onclick = async () => {
    if (saving || !active || smsPlatform !== 'ios') return;
    // A confirmed current phone can launch the scanner itself. Never
    // replace an outstanding invitation or promote an incomplete check.
    if (step < 0 && canScanDirectly(state?.sms)) {
      appleMode = true;
      return startGuide();
    }
    if (step === 2) {
      const current = attempt;
      const ticket = state?.sms?.pairing;
      if (ticket?.apple && ticket.attempt === current) {
        await request('sms-iphone-close', {attempt:current, apple:true});
        if (!active || smsPlatform !== 'ios' || step !== 2 || attempt !== current ||
            state?.sms?.pairing || awaitingApple(state?.sms, current)) return;
      }
      goToStep(-1);
    }
    appleMode = true;
    return request('sms-shortcut', {apple:true});
  };
  action('sms-apple-rescan').onclick = () => request('sms-apple-pair');
  action('sms-start').onclick = () => { appleMode = false; goToStep(linkedPhone(state?.sms) ? 4 : 0); };
  action('sms-added').onclick = () => { appleMode = false; startGuide(); };
  action('sms-qr-added').onclick = () => {
    if (!state?.sms?.shortcut?.probe) startGuide();
  };
  action('sms-qr-updated').onclick = async () => {
    if (!state?.sms?.shortcut?.apple) return;
    const phones = appleDevices(state.sms);
    // Close only the download ticket. Updating a paired phone must never
    // replace an invitation, grant new access or choose among several phones.
    await request('sms-shortcut-close', {}, phones.length === 1 ? phones[0].id : '');
    if (active && smsPlatform === 'ios' && step < 0 && !state?.sms?.shortcut) {
      (get('sms-list').querySelector('[data-apple-check]') || action('sms-apple-added')).focus();
    }
  };
  action('sms-next').onclick = () => {
    if (appleMode) {
      if (state?.sms?.apple_error) return request('sms-apple-retry');
      if (step === 3) {
        const device = appleDevices(state?.sms).find(d => d.id === appleId);
        if (!device) return goToStep(-1);
        if (!device.notice_ready) return request('sms-shortcut', {apple:true});
        return goToStep(-1);
      }
      if (checkingApple || awaitingApple(state?.sms, attempt)) return request('status');
      return request('sms-apple-pair');
    }
    if (step === 1 || step === 2) return request('sms-pair', {automatic:true, iphone:true, ip:state?.ip || undefined});
    goToStep(step === steps.length-1 ? -1 : step+1);
  };
  action('sms-back').onclick = () => goToStep(step === 4 || appleMode ? -1 : step-1);
  action('sms-exit').onclick = () => goToStep(-1);
  action('sms-android-file').onclick = () => saveMobileFile(true);
  action('sms-shortcut-file').onclick = () => saveMobileFile(false);
  async function saveMobileFile(android) {
    const status = get(android ? 'sms-android-status' : 'sms-ios-status');
    const save = action(android ? 'sms-android-file' : 'sms-shortcut-file');
    save.disabled = true;
    status.textContent = android ? '正在检查安装包…' : '正在检查快捷指令文件…';
    try {
      const downloads = window.ApexDownloads;
      const ticket = state?.sms?.shortcut;
      const probe = ticket ? ticket.probe : state?.sms?.probe_available && !get('sms-legacy').open && !get('sms-older').open;
      const apple = ticket ? ticket.apple : get('sms-legacy').open;
      const name = android ? 'Stella 短信助手.apk' : ticket?.repair ? 'Stella 重新连接.shortcut' :
        probe ? 'Stella 连接测试.shortcut' : apple ? 'Stella 司法收件.shortcut' : 'Stella 法院短信.shortcut';
      const path = '/api/phone-sync/' + (android ? 'sms-android-file' : ticket?.repair ? 'sms-repair-file' :
        probe ? 'sms-probe-file' : apple ? 'sms-apple-file' : 'sms-inbox-file');
      const options = {credentials: 'same-origin', cache: 'no-store', headers: {'X-Stella-Desktop': '1'}};
      const response = downloads ? await downloads.fetch(path, options, {
        name, category: 'settings', source: '司法短信', purpose: 'other', case_id: 0
      }) : await fetch(path, options);
      if (!response.ok) throw new Error((await response.json()).detail || '未找到内测文件。');
      const blob = await response.blob();
      if (android) {
        if (blob.type !== 'application/vnd.android.package-archive' || await blob.slice(0, 2).text() !== 'PK') {
          throw new Error('安装包不完整，请勿安装。');
        }
      } else if (blob.type !== 'application/octet-stream' || await blob.slice(0, 4).text() !== 'AEA1') {
        throw new Error('文件格式异常，请勿添加。');
      }
      const link = document.createElement('a');
      link.href = downloads ? downloads.objectURL(blob) : URL.createObjectURL(blob);
      link.download = name;
      document.body.append(link);
      link.click();
      link.remove();
      if (link.href.startsWith('blob:')) setTimeout(() => URL.revokeObjectURL(link.href), 30000);
      status.textContent = android ? '请把下载的「' + name + '」用数据线传到手机，点开安装。装好后回到这里，点「显示自动收件码」。'
        : !get('sms-mac').hidden ? '在 Mac 的「下载」里找到「' + name + '」，点「共享」→「隔空投送」，选自己的 iPhone。'
        : '请在下载目录找到「' + name + '」，传到 iPhone 后点开添加。';
    } catch (error) {
      status.textContent = '无法下载。' + error.message;
    } finally {
      save.disabled = false;
    }
  }

  let bluetoothOpened = false;
  function showAndroid(install, connecting = false, now = 0, ready = false, bluetooth = false) {
    const sending = bluetooth && bluetoothOpened && !connecting && !install;
    const options = get('sms-android-options');
    const transfer = action('sms-android-bluetooth');
    transfer.hidden = !bluetooth || connecting;
    transfer.className = install || sending || ready ? 'btn-secondary' : 'btn-primary';
    transfer.textContent = sending ? '重新选择手机' : '用蓝牙发安装包';
    get('sms-android-start').textContent = bluetooth
      ? '手机和电脑先配对蓝牙。装好助手后，允许接收新短信。已安装的手机直接点「显示自动收件码」。'
      : '先用数据线安装助手并允许接收新短信，再点「显示自动收件码」。';
    options.hidden = connecting;
    if (!bluetooth && options.dataset.available !== 'false') options.open = true;
    options.dataset.available = String(bluetooth);
    if (install && !get('sms-android-image').hasAttribute('src')) options.open = true;
    action('sms-android-pair-close').hidden = !connecting;
    get('sms-android-send').hidden = !sending;
    get('sms-android-intro').hidden = !!install || connecting || ready || sending;
    get('sms-android-ready').hidden = !ready || sending;
    get('sms-android-connect').hidden = !connecting;
    const invite = get('sms-invite');
    const guide = get('sms-android-connect');
    if (connecting && invite.parentElement !== guide) guide.append(invite);
    if (!connecting && invite.parentElement === guide) get('sms-list').before(invite);
    get('sms-android-panel').hidden = !install;
    const image = get('sms-android-image');
    if (!install) image.removeAttribute('src');
    else if (image.getAttribute('src') !== install.qr) image.src = install.qr;
    get('sms-android-countdown').textContent = install ? '安装码还剩 ' + Math.ceil(install.expires_at-now) + ' 秒。只用于下载安装包。' : '';
    get('sms-android-progress').textContent = install?.downloaded ? '装好了吗？允许接收新短信后，点「显示自动收件码」。' : '';
    action('sms-android-close').hidden = !install;
    action('sms-android').textContent = install ? '刷新安装码' : '扫码安装短信助手';
    action('sms-auto').className = install || sending || (!bluetooth && !connecting && !ready) ? 'btn-primary' : 'btn-secondary';
  }
  const toggle = get('switch');
  const heading = get('state');
  const qr = get('image');
  const devices = get('list');
  const durations = get('duration').querySelectorAll('button');
  let active = false, saving = false, state = null, timer, controller;
  let actionError = '';

  function button(label, run) {
    const node = document.createElement('button');
    node.type = 'button';
    node.className = 'btn-secondary';
    node.textContent = label;
    node.addEventListener('click', run);
    return node;
  }

  function updateDevices(items, enabled) {
    get('authorized').hidden = !enabled && !items.length;
    get('count').textContent = items.length;
    get('revoke-note').textContent = items.length
      ? '同一手机的不同地址或独立浏览器可能分别授权。解除授权后，该入口下次连接会移除案件缓存，保留未发送的内容。'
      : '暂无已绑定设备。用手机扫码确认后，设备会显示在这里。';
    // Keep the focused button stable while the phone is in use.
    const existing = new Map([...devices.children].map(row => [row.dataset.id, row]));
    for (const item of items) {
      let row = existing.get(item.id);
      if (!row) {
        row = document.createElement('div');
        row.className = 'phone-sync-row';
        row.dataset.id = item.id;
        row.innerHTML = `<div class="phone-sync-device-icon" aria-hidden="true">
          <svg class="phone-sync-icon" viewBox="0 0 24 24"><rect x="5.5" y="2" width="13" height="20" rx="3"/><path d="M10 5h4m-3 14h2"/></svg>
        </div>
          <div class="phone-sync-device"><strong dir="auto"></strong><span></span><span class="phone-sync-host"></span></div>
        <div class="phone-sync-recent">最近使用<time></time></div>`;
        const revoke = button('解除授权', () => request('revoke', {id: item.id}));
        revoke.classList.add('phone-sync-danger');
        const info = row.querySelector('.phone-sync-device');
        info.id = 'phone-sync-device-' + item.id;
        revoke.setAttribute('aria-describedby', info.id);
        row.append(revoke);
        devices.append(row);
      }
      const created = new Date((item.bound_at || item.created_at) * 1000).toLocaleString('zh-CN');
      const used = item.last_seen ? new Date(item.last_seen * 1000).toLocaleString('zh-CN') : '尚未使用';
      row.querySelector('strong').textContent = item.name;
      row.querySelector('span').textContent = '绑定于 ' + created + (item.expires_at
        ? ' · ' + new Date(item.expires_at * 1000).toLocaleDateString('zh-CN') + ' 到期' : '');
      const host = row.querySelector('.phone-sync-host');
      host.hidden = !item.host;
      host.textContent = item.host ? (item.host.endsWith('.local') ? '名称入口 · ' : '临时 IP · ') + item.host : '';
      host.style.overflowWrap = 'anywhere';
      row.querySelector('time').textContent = used;
      existing.delete(item.id);
    }
    for (const row of existing.values()) row.remove();
  }

  function showPairing(pairing, now) {
    get('pair').hidden = get('instructions').hidden = !pairing;
    get('visual').hidden = get('note').hidden = !!pairing;
    action('pair').querySelector('span').textContent = pairing ? '刷新二维码' : '扫码连接手机';
    if (!pairing) return qr.removeAttribute('src');
    if (qr.getAttribute('src') !== pairing.qr) qr.src = pairing.qr;
    get('countdown').textContent = Math.ceil(pairing.expires_at - now) + ' 秒后失效';
  }

  function clearSmsInvite() {
    get('sms-invite').hidden = true;
    get('sms-image').removeAttribute('src');
    get('sms-hint').textContent = '';
  }

  function showShortcut(ticket, now, phones = []) {
    const image = get('sms-shortcut-image');
    const title = get('sms-shortcut-state');
    const countdown = get('sms-shortcut-countdown');
    const button = action('sms-shortcut');
    const file = action('sms-shortcut-file');
    const retry = action('sms-shortcut-refresh');
    const extras = get('sms-download-help');
    extras.hidden = !ticket?.apple;
    if (extras.hidden) {
      extras.open = false;
      if (extras.contains(retry)) get('sms-shortcut-actions').insertBefore(retry, action('sms-shortcut-close'));
      if (extras.contains(file)) get('sms-file-actions').append(file);
    } else {
      if (!extras.contains(file)) get('sms-download-actions').append(retry, file);
      const help = get('sms-shortcut-help');
      const alternate = ticket.can_switch ? '点「换个码再扫」，或' : '';
      const send = get('sms-mac').hidden ? '把文件传给自己的 iPhone' : '用「隔空投送」发到自己的 iPhone';
      const hint = '先确认手机和电脑连着同一个 Wi-Fi。' + alternate + '点「保存到电脑」，' + send + '。遇到安全警告请停止。';
      if (help.textContent !== hint) help.textContent = hint;
    }
    get('sms-shortcut').hidden = !ticket;
    button.setAttribute('aria-expanded', String(!!ticket));
    get('sms-ios-start').hidden = !!ticket || step >= 0;
    const showFile = get('sms-trial').open && (get('sms-legacy').open || get('sms-older').open || !get('sms-probe-panel').hidden);
    get('sms-ios-options').hidden = step >= 0 || (!ticket && !showFile) || !!ticket?.checked || !!ticket?.apple;
    get('sms-probe-help').hidden = !ticket?.probe;
    if (!ticket) {
      image.removeAttribute('src');
      title.textContent = countdown.textContent = '';
      return;
    }
    image.hidden = !!ticket.checked;
    if (image.hidden) image.removeAttribute('src');
    else if (image.getAttribute('src') !== ticket.qr) image.src = ticket.qr;
    const updating = ticket.apple && !ticket.repair && phones.some(d => d.test);
    const update = action('sms-qr-updated');
    update.hidden = !updating;
    update.textContent = phones.length > 1 ? '沿用连接，选择手机' : '沿用已有连接';
    update.className = 'btn-secondary';
    action('sms-qr-added').hidden = !!ticket.probe;
    action('sms-shortcut-refresh').hidden = !!ticket.checked;
    action('sms-shortcut-refresh').textContent = ticket.probe ? '刷新测试码' : ticket.can_switch ? '换个码再扫' : '刷新添加码';
    action('sms-shortcut-close').textContent = ticket.checked ? '完成' : ticket.probe ? '结束测试' : '关闭添加码';
    if (ticket.probe) {
      image.alt = '用 iPhone 扫码添加「Stella 连接测试」，再用它扫同一个码';
      const heading = ticket.checked ? '电脑收到了测试' : ticket.downloaded
        ? '打开「Stella 连接测试」，点 ▶ 扫同一个码' : '用 iPhone 相机扫这个码';
      const hint = ticket.checked ? '只确认了连接。没有读取短信，也没有开启自动收件。' : ticket.downloaded
        ? '打开下载的文件，点「添加快捷指令」。点卡片右上角的 ▶。如果已打开指令，点右下角的 ▶。'
        : '点「下载」，打开「Stella 连接测试」，点「添加快捷指令」。已添加过？直接点这条指令的 ▶ 扫这个码。';
      if (title.textContent !== heading) title.textContent = heading;
      const tip = hint + (ticket.checked ? '' : ' 如提示连接不安全，请点「结束测试」。');
      if (get('sms-shortcut-tip').textContent !== tip) get('sms-shortcut-tip').textContent = tip;
      countdown.textContent = ticket.checked ? '' : '测试码 ' + Math.ceil(ticket.expires_at - now) + ' 秒后失效';
      return;
    }
    appleMode = !!ticket.apple;
    if (ticket.repair) {
      image.alt = '用 iPhone 相机扫码添加「Stella 重新连接」';
      const heading = ticket.downloaded ? '在手机上打开「Stella 重新连接」' :
        ticket.opened ? '请在手机上点「下载『Stella 重新连接』」' : image.alt;
      if (title.textContent !== heading) title.textContent = heading;
      const tip = (ticket.downloaded ? '点 Safari 的下载箭头，打开文件，点「添加快捷指令」。' :
        '下载后打开文件，点「添加快捷指令」。遇到安全警告请停止。') + '这是旧版入口。需要新版时请关闭添加码，再点「扫码连接 iPhone」。';
      if (get('sms-shortcut-tip').textContent !== tip) get('sms-shortcut-tip').textContent = tip;
      countdown.textContent = '添加码 ' + Math.ceil(ticket.expires_at - now) + ' 秒后失效';
      action('sms-qr-added').textContent = '已添加，显示连接码';
      action('sms-qr-added').className = 'btn-primary';
      return;
    }
    image.alt = appleMode ? '用 iPhone 相机扫码打开「Stella 司法收件」' : '用 iPhone 相机扫码添加「Stella 法院短信」';
    action('sms-qr-added').textContent = appleMode ? '显示连接码' : '我已添加';
    action('sms-qr-added').className = 'btn-primary';
    const text = ticket.downloaded ? '在 iPhone 上点「添加快捷指令」' :
      ticket.opened ? '在手机上添加「Stella 司法收件」' :
      appleMode ? '用 iPhone 相机扫码打开「Stella 司法收件」' : '再用「相机」扫码添加「Stella 法院短信」';
    const tip = appleMode ? (ticket.downloaded
      ? '点 Safari 的下载箭头，打开文件，点「添加快捷指令」。'
      : '在手机上点「下载」，打开文件，点「添加快捷指令」。已经添加过就跳过下载。遇到安全警告请停止。') +
      (updating ? ' 只更新指令，点「' + update.textContent + '」，不用解绑。要绑定新手机，点「显示连接码」。'
        : ' 添加后在电脑点「显示连接码」，这会开启手机同步。') : ticket.downloaded
      ? '如果先看到「下载」，点它，再打开「Stella 法院短信」。添加好后，点电脑上的「我已添加」。'
      : '手机和电脑要连同一个 Wi-Fi。点相机里出现的链接，下载并打开文件。添加后再点「我已添加」。';
    if (get('sms-shortcut-tip').textContent !== tip) get('sms-shortcut-tip').textContent = tip;
    if (title.textContent !== text) title.textContent = text;
    countdown.textContent = '添加码 ' + Math.ceil(ticket.expires_at - now) + ' 秒后失效';
  }

  function canScanDirectly(sms) {
    const phones = appleDevices(sms);
    return sms?.apple_scanner && !sms.pairing && !sms.apple_error &&
      phones.length === 1 && phones[0].test && phones[0].notice_ready;
  }

  function showAppleStart(sms, running, blocked) {
    const phones = appleDevices(sms);
    const [only] = phones;
    const multiple = phones.length > 1;
    const start = action('sms-apple-added');
    const title = get('sms-apple-title');
    const note = get('sms-apple-note');
    const newPhone = action('sms-apple-new');
    newPhone.textContent = only ? '连接另一部 iPhone' : '已添加「Stella 司法收件」，直接扫码';
    const available = !!sms.apple_scanner;
    get('sms-legacy').hidden = !available;
    const repair = action('sms-apple-repair');
    repair.hidden = !available || !!sms.apple_error;
    start.hidden = !only && !sms.apple_error;
    repair.textContent = canScanDirectly(sms) ? '显示新连接码' : only ? '重新扫码连接' : '扫码连接 iPhone';
    repair.className = only ? 'btn-secondary' : 'btn-primary';
    repair.disabled = blocked || (!!only && !running);
    const update = action('sms-apple-update');
    update.hidden = !available || !phones.some(d => d.test && !d.notice_ready);
    update.disabled = blocked || !running;
    action('sms-apple-compact').disabled = !available || blocked || !running || !!sms.apple_error;
    start.disabled = newPhone.disabled = blocked || (!!only && !running);
    title.textContent = multiple ? '已添加 ' + phones.length + ' 部 iPhone' :
      only?.test ? 'iPhone 已配对' : only ? '等待 iPhone 确认' : '让 iPhone 和电脑连上同一个 Wi-Fi';
    start.textContent = sms.apple_error ? '重试接收' : multiple ? '选择手机' : only?.test ? '检查连接' : '继续连接';
    const message = blocked ? '请先连接 Wi-Fi，并在上方恢复手机同步。' :
      sms.apple_error ? '电脑暂时无法接收。请点「重试接收」，不用重新扫码。' :
      !available && !only ? '请重新打开电脑上的 Stella，再回来扫码。手机上不用改设置。' :
      only && !running ? '正在等待电脑恢复连接。' :
      multiple ? '请在下方查看每部手机的收件记录。' :
      only?.test && !only.notice_ready ? (only.content_ready ? '这部手机还在用旧指令。' : '旧版只收 12368。') +
        '点「更新收件指令」，不用解绑。已经更新的，点新版卡片右上角的 ▶。' :
      only?.test ? appleReceipt(only) || '正在等第一条司法短信。还没开收件？点「查看手机设置方法」，不用重新扫码。' :
      only ? '电脑已收到扫码。点「继续连接」，不用重新添加。' :
      '手机按内容筛选，只向这台电脑发送疑似司法短信和号码。首次连接或重新连接都用下方按钮。';
    if (note.textContent !== message) note.textContent = message;
  }

  function showAppleConnection(next, code, blocked, now) {
    const sms = next.sms;
    const pending = awaitingApple(sms, attempt);
    const saved = checkingApple && appleDevices(sms).find(d => d.id === checkingApple.id);
    const waiting = pending || saved;
    const offline = blocked || !next.enabled || !next.running;
    const scan = !offline && !sms.apple_error && !waiting && code;
    const initial = fromDownloadPage ? appleSteps[2] : {
      ...appleSteps[2],
      title:'用「Stella 司法收件」扫这个码',
      text:'在 iPhone 的「快捷指令」里，点「Stella 司法收件」右上角的 ▶。如有选项，点「扫码连接电脑」。'
    };
    const title = get('sms-step-title');
    const repairingNow = repairing && !offline && !sms.apple_error;
    get('sms-repair-help').hidden = !sms.apple_scanner || repairing || offline || !!sms.apple_error;
    get('sms-script-help').hidden = offline || !!sms.apple_error || (!scan && !waiting);
    const heading = offline ? '请先恢复手机同步' : sms.apple_error ? '电脑暂时无法接收' :
      repairing && pending ? '最后一步，点原来「Stella 自动收件」的 ▶' :
      repairing && scan ? '点「Stella 重新连接」的 ▶，扫这个新码' :
      pending ? '已收到扫码，正在等 iPhone 确认' : saved ? '在手机上点一次 ▶' :
      scan ? initial.title : '连接码已失效';
    if (title.textContent !== heading) title.textContent = heading;
    get('sms-step-text').textContent = offline ? '请让手机和电脑连上同一个 Wi-Fi，并在上方开启手机同步。' :
      sms.apple_error ? '点「重试接收」，原来的授权会保留。' :
      repairing && pending ? '等手机提示「新连接已保存」，回到「所有快捷指令」，点「Stella 自动收件」右上角的 ▶。名字后面有数字也可以。' :
      repairing && scan ? '打开 iPhone 的「快捷指令」。这次请点「Stella 重新连接」右上角的 ▶，用弹出的相机扫码。' :
      repairing ? '点「刷新连接码」，再点「Stella 重新连接」的 ▶。' :
      pending ? '请稍等。如果手机已停止运行，点「Stella 司法收件」的 ▶，选「检查连接并补发」。' :
      saved ? '点收件指令右上角的 ▶，如有选项就点「检查连接并补发」。不用扫码。' :
      scan ? initial.text : '还没有收到手机确认。请在电脑点「刷新连接码」，再用手机扫新码。';
    get('sms-step-note').textContent = repairingNow && scan ? '只扫自己的电脑。扫码会替换手机上的旧连接，不读取短信。旧连接下未发出的短信不会转到新连接。' :
      repairingNow && pending ? '电脑收到确认后会自动进入下一步。无需重复扫码。' : scan ? initial.note : waiting
      ? '只连接自己的电脑。如果手机里有待发通知，运行指令时也会尝试补发。' : '';
    get('sms-script-return').textContent = '3. 回到收件指令，点 ▶ 继续。码已失效时，在电脑点「刷新连接码」。';
    get('sms-trouble').hidden = true;
    get('sms-rescan').hidden = !waiting || offline || !!sms.apple_error;
    const fingerprint = scan?.fingerprint || pending?.fingerprint;
    if (!offline && fingerprint) {
      get('sms-verify').hidden = false;
      get('sms-verify-code').textContent = (scan?.address || next.ip) + ' · ' + fingerprint;
    }
    stepImage(scan?.qr);
    get('sms-card-name').textContent = repairing ? 'Stella 重新连接' : 'Stella 司法收件';
    get('sms-editor-label').textContent = repairing ? '点右下角 ▶' : '我收到信息时';
    const button = action('sms-next');
    button.hidden = offline || !!scan || (!!waiting && !sms.apple_error);
    button.disabled = false;
    button.className = 'btn-primary';
    button.textContent = sms.apple_error ? '重试接收' : initial.next;
    get('sms-step-time').textContent = scan ? '连接码还剩 ' + Math.ceil(scan.expires_at-now) + ' 秒。请勿分享。' :
      saved && !offline && !sms.apple_error ? '上次确认 ' + confirmedAt(saved) + '，正在等手机再次确认。' : '';
  }

  function render(next) {
    const {enabled, ip, url, fingerprint, devices: items, addresses} = next;
    // An existing iPhone-only setup should reopen its own tab on Windows.
    // Don't switch tabs during polling, a new pairing or a manual selection.
    if (!state && !platformChosen && !next.pairing && !next.sms?.pairing && !next.sms?.android &&
        next.sms?.devices?.length && next.sms.devices.every(d => d.apple && d.test)) {
      selectSmsPlatform('ios');
    }
    const running = next.running && addresses.includes(ip);
    const noNetwork = !addresses.length;
    const canReceive = enabled && running && !next.sms?.apple_error;
    if (appleCheck && (!canReceive || appleCheck.ip !== ip)) appleCheck.current = false;
    const now = Date.now() / 1000;
    const ios = smsPlatform === 'ios';
    const android = smsPlatform === 'android';
    const install = android && next.sms?.android?.expires_at > now ? next.sms.android : null;
    get('sms-probe-panel').hidden = !next.sms?.probe_available;
    get('sms-ios-limit').hidden = !!next.sms?.probe_available;
    const guiding = ios && step >= 0;
    const visibleType = t => t?.inbox || t?.apple || t?.probe;
    const shortcut = ios && !guiding && preferShortcut && visibleType(next.sms?.shortcut) && next.sms.shortcut.expires_at > now
      ? next.sms.shortcut : null;
    if (shortcut || guiding || !preferShortcut) expiredDownload = null;
    if (ios && !guiding && preferShortcut && visibleType(state?.sms?.shortcut) && !shortcut &&
        (state.sms.shortcut.apple || state.sms.shortcut.expires_at <= now || next.sms?.shortcut?.expires_at <= now)) {
      const previous = state.sms.shortcut;
      if (previous.apple) expiredDownload = rememberAppleFile(previous);
      get('sms-ios-status').textContent = previous.apple
        ? '旧码已失效。要下载「' + (previous.repair ? 'Stella 重新连接' : 'Stella 司法收件') + '」，请点「重新显示添加码」。' :
        previous.checked ? '电脑已收到测试。未开启自动收件。' : previous.probe
        ? '测试码已过期。点「测试连接」获取新码。已经添加的，直接点 ▶ 扫新码。'
        : '添加码已过期。已经添加的，点「已添加」继续。没有添加的，请重新获取添加码。';
    }
    action('sms-show-again').hidden = !ios || !expiredDownload;
    if (ios && expiredDownload && !get('sms-ios-status').textContent) {
      get('sms-ios-status').textContent = '要继续下载「' + (expiredDownload.repair ? 'Stella 重新连接' : 'Stella 司法收件') + '」，请重新显示添加码。';
    }
    showShortcut(shortcut, now, appleDevices(next.sms));
    const automation = get('sms-automation');
    const directVisible = get('sms-mac').hidden || get('sms-trial').open;
    automation.hidden = !ios || !!shortcut || (step === 3 && !canReceive) ||
      !((step < 0 && directVisible) || (appleMode && step === 3)) ||
      !appleDevices(next.sms).some(d => d.test && d.notice_ready && (step < 0 || d.id === appleId));
    const helpTitle = step < 0 ? '查看手机设置方法' : '还要收仲裁、破产等通知，或设置离线补发？';
    const summary = automation.querySelector('summary');
    if (summary.textContent !== helpTitle) summary.textContent = helpTitle;
    if (automation.hidden) automation.open = false;
    const currentApple = appleDevices(next.sms).find(d => d.id === appleId);
    if (active && !automation.hidden && (step < 0 ? automation.open : !appleReceipt(currentApple))) {
      showSwitchGuide();
    } else if (switchRequest) clearSwitchGuide();
    action('sms-shortcut').disabled = noNetwork;
    action('sms-apple').disabled = noNetwork;
    action('sms-probe').disabled = noNetwork;
    if (step === 0) get('sms-step-time').textContent = noNetwork ? '电脑还没连上 Wi-Fi。连好后才能进行下一步。' : '';
    section.querySelector('.sms-privacy').hidden = ios;
    const sending = android && bluetoothOpened && !!next.sms?.bluetooth_install;
    const pairing = !guiding && !shortcut && !install && !sending && running && next.pairing?.expires_at > now ? next.pairing : null;
    section.dataset.state = running ? 'running' : enabled ? 'waiting' : 'off';
    toggle.setAttribute('aria-checked', String(enabled));
    toggle.disabled = !enabled && noNetwork;
    for (const option of durations) {
      option.disabled = false;
      option.setAttribute('aria-pressed', String(Number(option.dataset.days) === (next.grant_days ?? 0)));
    }
    const title = running ? '手机同步已开启' : !enabled ? '开启手机同步'
      : noNetwork ? '等待网络连接' : '正在重新连接';
    if (heading.textContent !== title) heading.textContent = title;
    get('note').textContent = noNetwork
      ? enabled ? '网络恢复后会自动重连，无需重新授权。' : '请先接入局域网或连接手机热点。'
      : enabled && next.hostname ? '换网后请打开 ' + next.hostname + ' 的主屏幕图标。已绑定的浏览器无需重复扫码。'
      : enabled ? '请保持电脑唤醒并运行 Stella。关闭同步会保留手机授权。'
        : '授权后，手机可查看和编辑案件、待办和知识笔记。';
    get('error').textContent = actionError || next.error || '';
    action('status').hidden = !noNetwork && !actionError && !next.error;
    showPairing(pairing, now);
    get('connection').hidden = get('cert').hidden = !running;
    if (get('url').textContent !== url) get('url').textContent = url;
    const named = running && next.hostname && new URL(url).hostname === next.hostname;
    get('fallback').hidden = !named;
    if (pairing) {
      get('instructions').querySelector('p').textContent = (named ? '电脑名称入口，换网后可沿用。' : '临时 IP 入口，换网后可能失效。') +
        '扫码后点「确认连接」，请勿分享二维码。';
    }
    if (pairing && next.hostname && !named) {
      action('pair').querySelector('span').textContent = '改用电脑名称扫码';
    }
    get('address-note').textContent = named ? '换网后可沿用此地址。' : '电脑 IP 地址变化后，备用入口可能需要重新扫码。';
    // Wrap at eight-byte boundaries without modifying the fingerprint or interrupting selection.
    const cert = get('fingerprint');
    if (cert.textContent !== fingerprint) {
      cert.replaceChildren(...(fingerprint.match(/.{1,24}/g) || []).map(text => {
        const span = document.createElement('span');
        span.textContent = text;
        return span;
      }));
    }
    updateDevices(items, enabled);
    get('networks').hidden = !enabled || addresses.length < 2;
    if (state?.url !== url || running !== state?.running || addresses.join() !== state?.addresses.join()) {
      get('ips').replaceChildren(...addresses.map(address => {
        const node = button(address, () => request('pair', {ip: address, use_ip: true}));
        node.disabled = running && address === new URL(url).hostname;
        return node;
      }));
    }
    const sms=next.sms||{}, ticket=running && sms.pairing?.expires_at>now ? sms.pairing : null;
    const invite=!guiding && !shortcut && !install && !sending && !ticket?.iphone ? ticket : null;
    const connecting = android && !!invite?.automatic;
    action('sms-pair').hidden = guiding || !!shortcut || !!install || connecting || sending ||
      (ios && !get('sms-trial').open && !invite);
    action('sms-android').disabled = noNetwork;
    if (android && !install && !invite && state?.sms?.android &&
        (state.sms.android.expires_at <= now || next.sms?.android?.expires_at <= now)) {
      get('sms-android-status').textContent = '安装码已过期。没下载的请重新扫码，已安装的请点「显示自动收件码」。';
    }
    get('sms').hidden=!next.sms;
    const resumeNeeded=!enabled && (items.length || sms.devices?.length);
    action('sms-pair').disabled=noNetwork || !!resumeNeeded;
    action('sms-auto').disabled=noNetwork || !!resumeNeeded;
    const phone = linkedPhone(sms);
    showAppleStart(sms, running, noNetwork || !!resumeNeeded);
    action('sms-start').textContent = phone ? '查看自动收件设置' : '连接 iPhone';
    action('sms-added').textContent = phone ? '重新连接' : '已添加「Stella 法院短信」';
    get('sms-direct-note').textContent = phone
      ? !enabled ? '手机同步已暂停。请先在上方恢复。'
        : phone.received ? '已收到 iPhone 投递的司法短信。请到「案件系统 → 司法短信」查看。'
        : '电脑已确认连接，尚未收到司法短信。请确认手机已设置自动收件和定时补发。'
      : '只收 12368 发来的法院通知。第一次需要安装免费工具 Scriptable，并允许「快捷指令」自动运行。内测期间请保留原短信。';
    get('sms-verify').hidden = true;
    get('sms-verify-code').textContent = '';
    if (!ios) stepImage('');
    else if (step === 0) stepImage(storeQR);
    else if (step === 2 && appleMode) {
      const paired = appleDevices(sms).find(d => checkingApple
        ? d.id === checkingApple.id && d.test > checkingApple.test
        : attempt && d.confirmed === attempt && d.test);
      if (paired && enabled) {
        appleId = paired.id;
        appleCheck = {ip, test:paired.test, current:canReceive};
        return goToStep(3, next);
      }
      if (checkingApple && !appleDevices(sms).some(d => d.id === checkingApple.id)) return goToStep(-1, next);
      const code = ticket?.apple && ticket.attempt === attempt ? ticket : null;
      showAppleConnection(next, code, !running || !!resumeNeeded, now);
    } else if (appleMode && step === 3) {
      const device = appleDevices(sms).find(d => d.id === appleId);
      if (!device?.test) return goToStep(-1, next);
      const button = action('sms-next');
      button.disabled = !running || !enabled;
      button.hidden = button.disabled || (device.notice_ready && !sms.apple_error);
      button.textContent = sms.apple_error ? '重试接收' : '更新收件指令';
      action('sms-exit').textContent = canReceive ? '完成' : '返回';
      const title = get('sms-step-title'), instruction = get('sms-step-text');
      if (!canReceive) {
        title.textContent = !enabled ? '手机同步已暂停' : noNetwork ? '等待网络连接' :
          !running ? '正在重新连接' : '电脑暂时无法接收';
        instruction.textContent = !enabled ? '打开上方的「手机同步」开关，原来的配对会保留。' :
          !running ? '让手机和电脑连上同一个 Wi-Fi。网络恢复后，这里会自动更新。' :
            '点「重试接收」，不用重新扫码。';
        get('sms-step-note').textContent = '';
      } else {
        // The current shortcut stores the address from the original scan.
        // Restoring a listener alone cannot confirm that the phone reached it.
        if (appleCheck && device.test > appleCheck.test) appleCheck = {ip, test:device.test, current:true};
        title.textContent = !device.notice_ready ? '这次运行的是旧指令' :
          appleCheck?.current ? 'iPhone 已连接' : 'iPhone 已配对';
        const receipt = appleReceipt(device);
        instruction.textContent = device.notice_ready ? receipt || appleSteps[3].text :
          '点「更新收件指令」，保留原来的连接。已经添加的，请点新版右上角的 ▶。';
        const moved = appleCheck?.ip && appleCheck.ip !== ip;
        get('sms-step-note').textContent = device.notice_ready && moved
          ? '换过 Wi-Fi 后收不到？先让手机和电脑连回原来的 Wi-Fi，点手机上的 ▶，选「检查连接并补发」。旧连接的待发短信不会转到新连接。'
          : device.notice_ready && !receipt ? appleSteps[3].note : '';
      }
    } else if (step === 1 || step === 2) {
      const paired = attempt && sms.devices?.some(d => d.iphone && d.confirmed === attempt && d.test);
      if (step === 2 && paired && enabled) return goToStep(3, next);
      const code = step === 2 && ticket?.iphone && !ticket.apple && ticket.attempt === attempt ? ticket : null;
      stepImage(code?.qr);
      action('sms-next').disabled = noNetwork || !!resumeNeeded;
      action('sms-next').className = code ? 'btn-secondary' : 'btn-primary';
      get('sms-step-time').textContent = resumeNeeded ? '请先用上面的开关恢复手机同步。' :
        noNetwork ? '请让电脑和手机连上同一个 Wi-Fi。' :
        code ? '连接码还剩 ' + Math.ceil(code.expires_at-now) + ' 秒。请勿分享。' :
        step === 2 ? '还没有收到手机确认。请稍等，或刷新连接码后重新扫码。' : '';
    } else if (ios) {
      action('sms-next').className = 'btn-primary';
      action('sms-next').disabled = false;
    }
    const automatic=(sms.devices||[]).filter(item=>item.automatic && !item.iphone && !item.apple);
    const connected=automatic.some(item=>item.test);
    const arrived=automatic.some(item=>item.received);
    showAndroid(install, connecting, now, android && !install && !invite && running && (connected || arrived), !!sms.bluetooth_install);
    const tip=noNetwork && android?'可以先安装助手。连接时，请让手机和电脑连上同一个 Wi-Fi，无需外网。':
      noNetwork?'请连接局域网后再配对。':resumeNeeded?'手机同步已暂停，恢复后可继续收件。':
      install || sending?'安装不会开启手机同步或授权收件。':
      !running && enabled?'等待电脑重新连接局域网。':
      invite?.automatic?'':invite?'等待手机浏览器扫码补录。':
      arrived?'已收到手机投递，可在「司法短信」查看。':
      connected?'连接测试通过，等待第一条司法通知。':
      automatic.length?'已配对，等待手机完成连接测试。':'';
    const text = ios && (!invite || invite.automatic)
      ? guiding || shortcut ? '' : noNetwork && !get('sms-ios-options').hidden ? '电脑暂时无法生成二维码，可先保存到电脑。'
      : ''
      : smsPlatform==='android'||noNetwork||resumeNeeded||invite ? tip : '可用手机浏览器连接电脑。';
    get('sms-state').hidden = !text;
    if (get('sms-state').textContent!==text) get('sms-state').textContent=text;
    action('sms-auto').textContent=resumeNeeded?'请先恢复手机同步':invite?.automatic?'刷新自动收件码':
      automatic.length && !install && !sending?'配对另一台手机':install?'已安装，显示自动收件码':'显示自动收件码';
    action('sms-pair').textContent=invite && !invite.automatic?'刷新补录码':'网页手动补录';
    get('sms-invite').hidden=!invite || (invite.automatic && smsPlatform!=='android');
    if(invite && !get('sms-invite').hidden){
      if(get('sms-image').getAttribute('src')!==invite.qr)get('sms-image').src=invite.qr;
      const instruction=invite.automatic
        ? '电脑地址　'+invite.address+'\n证书指纹　'+invite.pin_hint+'\n两行都和手机上一样，才点「一致，允许自动收件」。\n浏览器无法自动收件。'
        : '用手机浏览器扫码，可手动补录文字或截图。';
      get('sms-hint').textContent=instruction+'配对码 '+Math.ceil(invite.expires_at-now)+' 秒内有效。';
    }else clearSmsInvite();
    const multiApple = ios && !guiding && !shortcut && appleDevices(sms).length > 1;
    if(JSON.stringify(sms.devices)!==JSON.stringify(state?.sms?.devices) || get('sms-list').dataset.pick !== String(multiApple)){
      get('sms-list').dataset.pick = String(multiApple);
      get('sms-list').replaceChildren(...(sms.devices||[]).map(item=>{
        const line=document.createElement('p');
        const time=item.apple && item.notice_ready ? appleReceipt(item) || '已连接，等待第一条司法短信'
          : item.received ? '上次收件 '+new Date(item.received*1000).toLocaleString()
          : item.apple ? item.test ? '上次确认 '+confirmedAt(item)+'，尚未收件' : '等待手机确认'
          : item.test?'连接测试通过':'等待连接测试';
        line.append((item.apple?'iPhone 自动收件 ':item.iphone?'iPhone ':item.automatic?'自动收件端 ':'手机 ')+item.id.slice(-5)+' · '+time+' ');
        if (item.apple && multiApple) {
          if (item.test && !item.notice_ready) line.append(item.content_ready ? '请更新收件指令 ' : '旧版只收 12368 ');
          const check = button(item.test ? '检查连接' : '继续连接', () => continueApple(item));
          check.dataset.appleCheck = '';
          line.append(check);
        }
        line.append(button('解除短信授权',()=>request('sms-revoke',{id:item.id})));
        return line;
      }));
    }
    state = next;
  }

  async function request(command, data = {}, checkDevice = '') {
    if (!active || saving) return;
    clearTimeout(timer);
    controller?.abort();
    const current = controller = new AbortController();
    const write = command !== 'status';
    saving = write;
    if (write) section.setAttribute('aria-busy', 'true');
    const timeout = setTimeout(() => current.abort(), 15000);
    try {
      const response = await fetch('/api/phone-sync/' + command, {
        method: write ? 'POST' : 'GET', credentials: 'same-origin', cache: 'no-store',
        headers: {'X-Stella-Desktop': '1', ...(write && {'Content-Type': 'application/json'})},
        signal: current.signal, body: write ? JSON.stringify(data) : undefined
      });
      const payload = await response.json();
      const enabledHere = command === 'enable' || command === 'pair' || command === 'sms-pair' || command === 'sms-apple-pair';
      if (response.ok && enabledHere) window.dispatchEvent(new Event('stella:phone-sync-enabled'));
      if (controller !== current || !active) return;
      if (!response.ok) throw new Error(payload.detail || '无法完成操作，请重新检查。');
      if (write) actionError = '';
      if (command === 'sms-android' && !payload.sms?.android?.qr) throw new Error('请更新本机 Stella 后再试。');
      if (command === 'sms-android-bluetooth') {
        bluetoothOpened = true;
        get('sms-android-options').open = false;
      } else if (enabledHere || command === 'sms-android') bluetoothOpened = false;
      if (command.startsWith('sms-android') || enabledHere) get('sms-android-status').textContent = '';
      if (command === 'sms-shortcut-close') preferShortcut = false;
      if (command === 'sms-shortcut-close' || payload.sms?.shortcut?.checked) get('sms-ios-status').textContent = '';
      if (checkDevice && smsPlatform === 'ios' && step < 0) {
        const saved = appleDevices(payload.sms).find(d => d.id === checkDevice && d.test);
        if (saved && payload.enabled && payload.running) {
          appleMode = true;
          attempt = '';
          checkingApple = saved;
          checkUntil = Date.now() + 130000;
          return goToStep(2, payload);
        }
      }
      if (command === 'sms-shortcut') {
        if ((data.probe && !payload.sms?.shortcut?.probe) || (data.repair && !payload.sms?.shortcut?.repair)) {
          preferShortcut = false;
          throw new Error('请更新本机 Stella 后再试。');
        }
        preferShortcut = true;
        step = -1;
        get('sms-ios-guide').hidden = true;
        stepImage('');
        get('sms-ios-status').textContent = '';
      } else if (enabledHere) preferShortcut = false;
      if ((command === 'sms-apple-pair' || (command === 'sms-pair' && data.iphone)) && payload.sms?.pairing?.iphone) {
        if (step !== 2) fromDownloadPage = command === 'sms-apple-pair' &&
          !get('sms-shortcut').hidden && !!state?.sms?.shortcut?.apple && !state.sms.shortcut.repair;
        repairing = command === 'sms-apple-pair' &&
          (step === 2 ? repairing : !get('sms-shortcut').hidden && !!state?.sms?.shortcut?.repair);
        checkingApple = null;
        attempt = payload.sms.pairing.attempt;
        checkUntil = Date.now() + 130000;
        return goToStep(2, payload);
      }
      render(payload);
      if (command === 'sms-android-bluetooth' && smsPlatform === 'android') get('sms-android-send').parentElement.scrollIntoView({block:'nearest'});
      if (command === 'sms-android' && smsPlatform === 'android') get('sms-android-panel').parentElement.scrollIntoView({block:'nearest'});
      if (command === 'sms-shortcut') get('sms-shortcut').scrollIntoView({block:'nearest'});
      else if (command === 'sms-pair') get(data.automatic && !data.iphone ? 'sms-android-connect' : 'sms-invite').scrollIntoView({block:'nearest'});
      else if (enabledHere) body.scrollTo({top: 0, behavior: 'instant'});
    } catch (error) {
      if (controller !== current || !active) return;
      showPairing(null);
      clearSmsInvite();
      showShortcut(null);
      bluetoothOpened = false;
      showAndroid(null, false, 0, false, !!state?.sms?.bluetooth_install);
      if (command === 'sms-android-bluetooth') get('sms-android-options').open = true;
      if (state?.sms) {
        state = {...state, pairing:null, sms:{...state.sms, pairing:null, shortcut:null, android:null}};
        get('sms-state').textContent = '未能确认当前收件状态，请重新检查连接。';
      }
      get('error').textContent = current.signal.aborted ? '连接超时，请重新检查。' : error.message;
      if (command.startsWith('sms-android') || (command === 'sms-pair' && data.automatic && !data.iphone)) {
        get('sms-android-status').textContent = get('error').textContent;
      }
      if (command === 'sms-shortcut' || data.iphone || command === 'sms-apple-pair') get('sms-ios-status').textContent = get('error').textContent;
      if (step === 2) stepImage('');
      if (command === 'status' && appleMode && (step === 2 || step === 3)) {
        if (appleCheck) appleCheck.current = false;
        clearSwitchGuide();
        for (const name of ['automation', 'verify', 'rescan', 'script-help', 'repair-help']) {
          get('sms-' + name).hidden = true;
        }
        get('sms-verify-code').textContent = get('sms-step-note').textContent = get('sms-step-time').textContent = '';
        get('sms-step-title').textContent = '暂时无法确认连接';
        get('sms-step-text').textContent = '电脑会自动重试，请稍等。暂时不用扫码。';
        action('sms-next').hidden = true;
        if (step === 3) action('sms-exit').textContent = '返回';
      }
      if (write) actionError = get('error').textContent;
      action('status').hidden = false;
      if (!state) heading.textContent = '暂时无法检查连接';
    } finally {
      clearTimeout(timeout);
      if (controller === current) {
        controller = null;
        saving = false;
        section.removeAttribute('aria-busy');
        const ticking = state?.pairing || state?.sms?.pairing || state?.sms?.shortcut?.expires_at > Date.now()/1000
          || state?.sms?.android?.expires_at > Date.now()/1000
          || (step === 2 && smsPlatform === 'ios' && Date.now() < checkUntil);
        if (active) timer = setTimeout(() => request('status'), ticking ? 1000 : 8000);
      }
    }
  }

  toggle.onclick = () => request(state?.enabled ? 'disable' : 'enable');
  for (const option of durations) option.onclick = () => {
    const days = Number(option.dataset.days);
    if (days !== (state?.grant_days ?? 0)) request('duration', {days});
  };
  action('status').onclick = () => { actionError = ''; request('status'); };
  action('ip-pair').onclick = () => request('pair', {ip: state.addresses[0], use_ip: true});
  action('sms-shortcut').onclick = () => request('sms-shortcut', {inbox:true});
  action('sms-show-again').onclick = () => expiredDownload && request('sms-shortcut', expiredDownload);
  action('sms-shortcut-refresh').onclick = () => {
    const ticket = state?.sms?.shortcut;
    if (!ticket) return;
    const data = ticket.repair ? {apple:true, repair:true} :
      ticket.probe ? {probe:true} : ticket.apple ? {apple:true} : {inbox:true};
    if (ticket.apple && ticket.can_switch) data.use_ip = !ticket.using_ip;
    return request('sms-shortcut', data);
  };
  action('sms-shortcut-close').onclick = () => request('sms-shortcut-close');
  action('sms-android').onclick = () => request('sms-android');
  action('sms-android-bluetooth').onclick = () => request('sms-android-bluetooth');
  action('sms-android-close').onclick = () => request('sms-android-close', {attempt:state?.sms?.android?.attempt});
  action('sms-android-pair-close').onclick = () => request('sms-android-pair-close', {attempt:state?.sms?.pairing?.attempt});
  action('sms-pair').onclick = () => request('sms-pair');
  action('sms-auto').onclick = () => request('sms-pair', {automatic:true, ip:state?.ip || undefined});
  action('pair').onclick = () => request('pair');
  window.addEventListener('message',event=>{
    if(event.origin!==location.origin || event.data?.type!=='apex:open-phone-sms' || event.data.version!==1)return;
    if(![...document.querySelectorAll('iframe')].some(frame=>{
      if(frame.contentWindow!==event.source)return false;
      try{return frame.contentWindow.location.pathname==='/case-manager';}catch{return false;}
    }))return;
    if(typeof openSettingsModal==='function'){
      openSettingsModal('phone-sync');
      requestAnimationFrame(()=>get('sms').scrollIntoView({block:'nearest'}));
    }
  });
  const body = overlay.querySelector('.settings-modal-body');
  function syncVisibility() {
    const selected = overlay.classList.contains('open') && !body.classList.contains('is-searching')
      && section.classList.contains('active');
    const visible = selected && !document.hidden;
    if (!selected) expiredDownload = null;
    if (selected && document.hidden) heading.textContent = '回到 Stella 后自动检查连接';
    if (visible === active) return;
    active = visible;
    if (visible) {
      heading.textContent = '正在检查连接…';
      return request('status');
    }
    clearTimeout(timer);
    // Stop polling immediately. Let an explicit user action finish and wake
    // desktop change notifications even if the panel has just closed.
    if (!saving) {
      controller?.abort();
      controller = null;
    }
    // Keep only the kind of file during an interruption. Never reuse the
    // previous code, address or connection ticket after returning to Stella.
    if (selected && step < 0 && preferShortcut && state?.sms?.shortcut?.apple) {
      expiredDownload = rememberAppleFile(state.sms.shortcut);
    }
    state = null;
    clearSwitchGuide();
    actionError = '';
    action('sms-show-again').hidden = true;
    toggle.disabled = true;
    for (const option of durations) option.disabled = true;
    if (!selected) heading.textContent = '正在检查连接…';
    delete section.dataset.state;
    showPairing(null);
    clearSmsInvite();
    stepImage('');
    showShortcut(null);
    bluetoothOpened = false;
    showAndroid(null);
    get('sms-android-options').open = false;
    delete get('sms-android-options').dataset.available;
    action('sms-android').disabled = action('sms-auto').disabled = true;
    get('sms-android-status').textContent = '';
    action('sms-shortcut').disabled = true;
    action('sms-apple-added').disabled = true;
    get('sms-ios-status').textContent = '';
    get('sms-state').textContent = '';
    get('sms-list').replaceChildren();
    get('connection').hidden = get('cert').hidden = get('authorized').hidden = true;
    action('status').hidden = get('networks').hidden = get('fallback').hidden = true;
    get('error').textContent = '';
    devices.replaceChildren();
  }
  const observer = new MutationObserver(syncVisibility);
  for (const el of [overlay, section, body]) observer.observe(el, {attributes: true, attributeFilter: ['class']});
  document.addEventListener('visibilitychange', syncVisibility);
  window.addEventListener('pageshow', syncVisibility);
  window.addEventListener('focus', syncVisibility);
  section.addEventListener('click', syncVisibility, true);
  showMacSync(window.StellaPlatform);
  window.StellaPlatformReady?.then(showMacSync, () => {});
  syncVisibility();
})();
