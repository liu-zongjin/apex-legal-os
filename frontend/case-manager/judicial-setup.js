// Keep the welcome tour and the SMS tab on the same setup flow.
function judicialManualOnly() {
  return window.StellaPlatform?.judicial_message_input === 'manual' || window.StellaPlatform?.platform === 'windows';
}

function judicialSourceStatus(health) {
  if (!health) return '';
  if (health.source_status) return health.source_status;
  // A freshly updated page can briefly be served by the previous local service.
  if (health.permission_granted) return 'ready';
  if (health.database_exists === false) return 'missing';
  if (health.permission_granted === false) return /denied|not authorized|not permitted/i.test(health.permission_error) ? 'permission' : 'unavailable';
  return '';
}

function judicialInterval(health) {
  return Math.max(1, Math.round(Number(health.settings?.poll_interval_seconds || 300) / 60));
}

function judicialSetupWelcome() {
  return `<section class="jm-page">
    <div class="jm-hero-top jm-setup-top"><h2>司法短信</h2>
      <button class="jm-ghost-btn" onclick="openJudicialSettings()">设置</button></div>
    <div class="jm-setup-intro">
      <span class="jm-setup-symbol">${caseHomeIcon('chat', 32)}</span>
      <h2>让司法短信自动出现在这里</h2>
      <p>Stella 会从 Mac 的「信息」里找出司法短信，帮你关联案件。点下面的按钮，一步步完成设置。</p>
      <button type="button" class="btn primary" id="jmStartSetup" onclick="openJudicialPermissionGuide()">开始设置 ${caseHomeIcon('right')}</button>
      <p>只想导入几条？不用授权，直接粘贴短信或选择截图。</p>
      <button type="button" class="btn" onclick="openManualJudicialImport()">手动导入</button>
    </div>
  </section>`;
}

function openJudicialSyncGuide() {
  switchTab('judicialMessages');
  return openJudicialPermissionGuide({automatic:true});
}

function judicialPhoneHelp(expanded) {
  return `<details class="matter-block" id="jmPhoneHelp" ${expanded ? 'open' : ''}>
    <summary>${caseHomeIcon('phone')}手机上有短信，Mac 上看不到？</summary>
    <ol>
      <li>让 iPhone 保持开机、联网。打开 Mac 的「信息」，点屏幕左上角「信息」→「设置」→「iMessage 信息」，确认和 iPhone 登录的是同一个 Apple 账户。</li>
      <li>在 iPhone 上打开「设置」→「App」→「信息」→「短信转发」，打开这台 Mac 旁边的开关。两台设备都已使用「iCloud 云端信息」时可跳过这一步。</li>
      <li>等短信出现在 Mac 的「信息」里，再回到这里扫描。</li>
    </ol>
    <a href="https://support.apple.com/zh-cn/102545" target="_blank" rel="noopener noreferrer">查看 Apple 图解 ${caseHomeIcon('jump', 14)}</a>
  </details>`;
}

function judicialPermissionSteps(name) {
  return `<p>点下方「打开设置并找到程序」，Stella 会帮你打开这两个窗口。</p>
    <div class="jm-setup-example" aria-hidden="true">
      <div><small>访达 · 已选中</small><span>${caseHomeIcon('file')}${name}</span></div>
      <b>拖到 ${caseHomeIcon('right')}</b>
      <div><small>完全磁盘访问权限</small><span>${name}<i></i></span></div>
    </div>
    <ol>
      <li>打开 <strong>${name}</strong> 右边的开关。如果列表里没有它，先把左边选中的程序拖进列表。</li>
      <li>按提示用指纹或开机密码确认。能选择文件夹时，优先只选「信息」文件夹。</li>
      <li>回到 Stella，助手会自动检查是否成功。</li>
    </ol>
    <p class="jm-setup-note">完全磁盘访问权限允许程序读写其他私人文件。${/python/i.test(name) ? '使用同一 Python 的其他脚本也可能获得这项权限。' : ''}</p>`;
}

function judicialPermissionHelp(target, name) {
  return `<details class="matter-block" id="jmAccessHelp">
    <summary>${caseHomeIcon('find')}没打开正确的页面，或者拖不进去？</summary>
    <p>如果看到「隐私与安全性」，在右侧点「完全磁盘访问权限」。找不到时，点屏幕左上角的苹果菜单 →「系统设置」，搜索「完全磁盘访问权限」。</p>
    <div class="jm-setup-tools"><button type="button" class="btn" data-setup="permissions">只打开权限页</button>
      <button type="button" class="btn" data-setup="reveal">在访达中选中程序</button></div>
    ${target ? `<p>也可以复制下方路径，点权限列表下的「＋」，同时按 ⇧ Shift、⌘ Command 和 G，粘贴并回车。选中 <strong>${name}</strong> 后点「打开」。</p>
      <code>${esc(target)}</code><button type="button" class="btn" data-setup="copy">${caseHomeIcon('copy')}复制程序路径</button>` : ''}
    <p>系统让你选择文件夹？在选择窗口同时按 ⇧ Shift、⌘ Command 和 G，粘贴下方路径并回车。</p>
    <code>~/Library/Messages</code><button type="button" class="btn" data-setup="folder">${caseHomeIcon('copy')}复制信息文件夹路径</button>
    <p>开关已经打开但仍读不到？保存手头的工作，完全退出 Stella 再打开，然后重新检测。</p>
  </details>`;
}

function judicialSetupContent(health, result, automatic = false) {
  const source = judicialSourceStatus(health);
  const settings = health.settings || {};
  const target = health.python_executable || '';
  const name = esc(target.split('/').pop() || 'Stella 的读取程序');
  const local = ['localhost','127.0.0.1','[::1]'].includes(location.hostname);
  const schedule = settings.enabled ? `Stella 运行时，每 ${judicialInterval(health)} 分钟自动读取一次。` : '定时读取已关闭，可以先扫描一次。';
  const processing = [
    settings.ai_enabled && health.ai_ready ? '候选短信会送往已选 AI 模型分析。' : '',
    health.automation?.sms_write ? '按当前设置，匹配的短信可自动关联案件并添加开庭提醒。' : '',
    health.automation?.sms_write && health.automation?.sms_downloads ? '自动下载文书可能产生签收回执。' : '',
  ].join('');
  let title, body, help = '', action, label;
  if (!local && source !== 'ready') {
    title = '请在运行 Stella 的 Mac 上设置';
    body = '<p>打开那台 Mac 上的 Stella，进入「案件系统」→「司法短信」开始设置。现在也可以直接手动导入。</p>';
  } else if (source === 'permission') {
    title = '允许 Stella 读取 Mac 上的短信';
    body = judicialPermissionSteps(name);
    help = judicialPermissionHelp(target, name);
    action = 'access'; label = '打开设置并找到程序';
  } else if (source === 'missing' || source === 'empty') {
    title = source === 'empty' ? '已获授权，Mac 上还没有短信' : '先在 Mac 上打开「信息」';
    body = '<p>点下方「打开 Mac 信息」。如果提示登录，请使用 iPhone 上的 Apple 账户。看一下手机收到的短信有没有出现在里面。</p>';
    help = judicialPhoneHelp(source === 'empty');
    action = 'messages'; label = '打开 Mac 信息';
  } else if (source === 'ready' && automatic && local && !result &&
      [0, 1, true, false].includes(settings.enabled) && !settings.last_error) {
    // The Mac can use its existing Messages reader. Keep a one-off import
    // separate from consenting to future scans, even after granting access.
    const enabled = !!settings.enabled;
    title = enabled ? '已开启自动收件' : '这台 Mac 可以自动收件';
    body = `<p>Stella 运行时，每 ${judicialInterval(health)} 分钟从 Mac 的「信息」里查找司法短信。无需在 iPhone 上设置快捷指令。</p>`;
    if (!settings.initial_scan_completed) body += `<p>首次会检查最近 ${Number(settings.backfill_days || 90)} 天的短信。</p>`;
    if (processing) body += `<p class="jm-setup-note">${processing}</p>`;
    body += `<details class="matter-block" id="jmMoreActions"><summary>其他操作</summary>
      <div class="jm-setup-tools">
        <button type="button" class="btn" data-setup="scan">${enabled ? '立即扫描并导入' : '只扫描这一次'}</button>
        <button type="button" class="btn" data-setup="settings">调整短信设置</button>
        <button type="button" class="btn" data-setup="messages">查看 Mac 信息</button>
      </div></details>`;
    help = judicialPhoneHelp(false);
    action = enabled ? 'done' : 'enable';
    label = enabled ? '查看司法短信' : '开启自动收件';
  } else if (source === 'ready') {
    title = result ? (result.candidates ? `已导入 ${Number(result.candidates)} 条新司法短信` : '扫描完成，没有新的司法短信') : 'Stella 可以读取 Mac 上的短信了';
    body = `<p>${schedule}${!result && !settings.initial_scan_completed ? `首次扫描会查找最近 ${Number(settings.backfill_days || 90)} 天的司法短信。` : ''}</p>`;
    if (!result && settings.last_success_at && settings.last_error) body += '<p>上次扫描没有完成，可以重新扫描。</p>';
    if ((!result || !settings.enabled) && processing) body += `<p class="jm-setup-note">${processing}</p>`;
    if (result?.auto_written) body += `<p>已按设置自动写入 ${Number(result.auto_written)} 条记录，请在短信列表中核对。</p>`;
    if (result && !result.candidates) body += '<p>已导入过的短信不会重复新增。漏掉某条通知时，可以直接粘贴原文或导入截图。</p>';
    body += `<div class="jm-setup-tools">
      ${!settings.enabled && local ? `<button type="button" class="btn" data-setup="enable">开启定时读取</button>` : ''}
      <button type="button" class="btn" data-setup="settings">调整短信设置</button>
      ${local ? '<button type="button" class="btn" data-setup="messages">查看 Mac 信息</button>' : ''}
    </div>`;
    help = judicialPhoneHelp(false);
    action = result ? 'done' : 'scan';
    label = result ? '返回短信列表' : '立即扫描并导入';
  } else {
    title = '暂时读不到 Mac 上的短信';
    body = '<p>请先打开「信息」，等它加载完成后再回来检测。如果刚完成授权，请按系统提示重新打开 Stella。</p>';
    action = 'messages'; label = '打开 Mac 信息';
  }
  const details = [
    ['信息最近更新', fmt(health.database_mtime)], ['上次成功扫描', fmt(settings.last_success_at)],
    ['本次检测', health.permission_error], ['上次扫描错误', settings.last_error],
  ].filter(([, value]) => value);
  const info = details.length ? `<details class="matter-block" id="jmSetupDetails"><summary>查看检测详情</summary>
    ${details.map(([key, value]) => `<p><strong>${key}</strong>　${esc(value)}</p>`).join('')}</details>` : '';
  return { action, label, html: `<section class="matter-block">
    <h3 tabindex="-1">${caseHomeIcon(source === 'ready' ? 'check' : 'chat', 20)}${title}</h3>${body}
    ${source === 'permission' && settings.enabled ? `<p class="jm-setup-note">授权后每 ${judicialInterval(health)} 分钟自动读取。${processing}<button type="button" class="jm-setup-link" data-setup="settings">调整设置</button></p>` : ''}
    </section>${help}${info}` };
}

async function openJudicialPermissionGuide({automatic: autoSetup = false} = {}) {
  if (judicialManualOnly()) return openManualJudicialImport();
  if (!requireOnlineAction()) return;
  const editor = state.editing = { tab:'judicialMessages', mode:'smsSetup' };
  matterTitle('message', '短信同步助手');
  $('drawerHeadActions').replaceChildren();
  if (window.frameElement && window.parent.StellaWelcome?.openSmsSetup && !window.parent.document.getElementById('stella-welcome')) {
    const demo = document.createElement('button');
    demo.type = 'button';
    demo.className = 'btn';
    demo.textContent = '看操作演示';
    demo.onclick = () => window.parent.StellaWelcome.openSmsSetup();
    $('drawerHeadActions').appendChild(demo);
  }
  $('drawerBody').innerHTML = `<div class="matter-sheet" id="jmSetup"><div id="jmSetupPage"></div><p id="jmSetupStatus" role="status">正在检查这台 Mac…</p></div>`;
  $('drawerFoot').innerHTML = `<button type="button" class="btn" id="jmSetupManual">手动导入</button>
    <button type="button" class="btn" id="jmSetupCheck">重新检测</button>
    <button type="button" class="btn primary" id="jmSetupPrimary" hidden></button>`;
  $('drawerMask').classList.add('show');
  $('drawer').classList.remove('edit-wide');
  $('drawer').classList.add('show','detail-mode');
  const page = $('jmSetupPage'), status = $('jmSetupStatus'), check = $('jmSetupCheck'), primary = $('jmSetupPrimary');
  const current = () => state.editing === editor && page.isConnected && $('drawer').classList.contains('show');
  let health, result, busy = false, checking = false, actionId = 0;
  function render(reset = false) {
    const view = judicialSetupContent(health, result, autoSetup);
    const opened = reset ? [] : Array.from(page.querySelectorAll('details[open]'), item => item.id);
    page.innerHTML = view.html;
    if (reset) $('drawerBody').scrollTop = 0;
    for (const id of opened) if ($(id)) $(id).open = true;
    primary.hidden = !view.action;
    primary.dataset.setup = view.action || '';
    primary.textContent = view.label || '';
  }
  function setBusy(value) {
    busy = value;
    for (const button of [check, primary, ...page.querySelectorAll('button')]) button.disabled = value;
  }
  async function refresh(automatic = false) {
    if (!current() || busy || checking) return;
    const priorAction = actionId;
    checking = true;
    if (!automatic) setBusy(true);
    if (!automatic) status.textContent = '正在检查这台 Mac…';
    try {
      const data = await api(JM_API + '/status', {bypassOffline:true});
      if (!current() || priorAction !== actionId) return;
      const changed = judicialSourceStatus(data) !== judicialSourceStatus(health) ||
        (autoSetup && (data.settings?.enabled !== health?.settings?.enabled ||
          !!data.settings?.last_error !== !!health?.settings?.last_error));
      if (!judicialSourceStatus(data)) throw new Error('没有收到检测结果');
      health = data;
      if (changed) result = null;
      if (changed || !automatic || primary.hidden) {
        render(changed);
        status.textContent = changed ? '' : data.source_status === 'permission'
          ? '还不能读取。若已打开开关，请保存工作，完全退出 Stella 后重新打开。' : '已重新检测，当前状态没有变化。';
        if (changed) page.querySelector('h3').focus({preventScroll:true});
      }
      if (changed && activeTab === 'judicialMessages') {
        state.judicialMessages.statusData = data;
        renderJudicialMessages(true);
      }
    } catch (error) {
      if (current() && priorAction === actionId) {
        primary.hidden = true;
        status.textContent = '暂时无法检测，请确认 Stella 正在运行，稍后点「重新检测」。';
      }
    } finally {
      checking = false;
      if (!automatic && current()) setBusy(false);
    }
  }
  async function act(action) {
    if (busy || !current()) return;
    if (action === 'done') return closeEditor();
    if (action === 'settings') { closeEditor(); return openJudicialSettings(); }
    actionId++;
    setBusy(true);
    status.textContent = '';
    const launch = key => api(JM_API + '/setup/' + key, {method:'POST'});
    try {
      if (action === 'copy' || action === 'folder') {
        const copied = await copyPlainText(action === 'copy' ? health.python_executable : '~/Library/Messages');
        status.textContent = copied ? '路径已复制。' : '请选中上面的路径，按 ⌘C 复制。';
      } else if (action === 'scan') {
        status.textContent = '正在扫描，首次读取可能需要几分钟…';
        result = await scanJudicialMessages(primary, true);
        if (!current()) return;
        if (!result) { status.textContent = ''; return; }
        health = state.judicialMessages.statusData || health;
        render(true);
        status.textContent = '';
      } else if (action === 'enable') {
        const enabled = await launch('enable');
        if (!current()) return;
        if (!enabled?.ok) throw new Error('未能开启自动收件');
        health.settings.enabled = 1;
        render();
        status.textContent = autoSetup ? '开启成功。以后到「司法短信」查看即可。' : '已开启定时读取。';
        if (activeTab === 'judicialMessages') await loadJudicialMessages(true);
      } else {
        status.textContent = '切回 Stella 后会自动检查，也可以点「重新检测」。';
        if (action === 'access') {
          // Put the settings window in front, with the selected file ready in Finder.
          const found = await launch('reveal').then(() => true, () => false);
          if (!current()) return;
          await launch('permissions');
          if (!found) throw new Error('没能自动选中程序。');
        } else await launch(action);
        // A desktop web view may stay visible while System Settings is in front.
        if (current() && judicialSourceStatus(health) !== 'ready') {
          clearTimeout(editor.timer);
          const until = Date.now() + 120000;
          function checkAgain() {
            if (!current() || Date.now() > until || judicialSourceStatus(health) === 'ready') return;
            resumeJudicialSetup();
            editor.timer = setTimeout(checkAgain, 4000);
          }
          editor.timer = setTimeout(checkAgain, 4000);
        }
      }
    } catch (error) {
      if (!current()) return;
      if (action === 'enable') {
        status.textContent = '没有确认开启成功，请点「重新检测」。';
      } else if (action === 'scan') {
        status.textContent = '扫描未完成，请重新检测。也可以先手动导入短信。';
      } else if ($('jmAccessHelp')) {
        $('jmAccessHelp').open = true;
        $('jmAccessHelp').scrollIntoView({block:'start'});
        status.textContent = '自动打开未完成，请按上面的步骤手动添加。';
      } else {
        status.textContent = action === 'messages' ? '请按 ⌘ 和空格键，输入「信息」，按回车打开。' : '操作未完成，请稍后重试。';
      }
    } finally { if (current()) setBusy(false); }
  }
  editor.recheck = () => refresh(true);
  $('jmSetupManual').onclick = () => { closeEditor(); openManualJudicialImport(); };
  check.onclick = () => refresh();
  primary.onclick = () => act(primary.dataset.setup);
  page.onclick = event => {
    const button = event.target.closest('button[data-setup]');
    if (button) act(button.dataset.setup);
  };
  await refresh();
}

function resumeJudicialSetup() {
  if (!document.hidden && window.ApexLifecycle?.active !== false && activeTab === 'judicialMessages' &&
      state.editing?.mode === 'smsSetup') state.editing.recheck();
}
window.addEventListener('focus', resumeJudicialSetup);
window.addEventListener('apex:page-visibility', resumeJudicialSetup);
document.addEventListener('visibilitychange', resumeJudicialSetup);
window.addEventListener('stella:platform-ready', () => {
  if (judicialManualOnly() && activeTab === 'judicialMessages') renderJudicialMessages(true);
});
