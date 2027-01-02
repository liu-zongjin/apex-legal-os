// Shared court login float. Host pages provide API, notifications and status refresh.
window.StellaCourtLogin = {
  create({ api, toast, escapeHtml: esc, getStatus, onSuccess }) {
    const CO_API = '/api/case-manager/court-online';
    const $ = id => document.getElementById(id);
// ---- 法院官网登录浮窗：页内小浮窗实时展示自动登录过程 ----
let courtLoginFrameSeq = 0, courtLoginFrameTimer = null, courtLoginStatusTimer = null;
let courtLoginFloatSuppressed = false, courtLoginFloatClosing = false, courtLoginStarting = false;
function courtOpenLoginFloat() {
  let float = $('courtLoginFloat');
  if (!float) {
    document.body.insertAdjacentHTML('beforeend', `
      <div class="court-login-float" id="courtLoginFloat" role="dialog" aria-label="法院官网自动登录浮窗">
        <div class="court-login-float-head">
          <span class="court-status-dot pending" id="courtLoginFloatDot"></span>
          <strong>人民法院在线服务网 · 自动登录</strong>
          <button class="court-float-close" type="button" title="收起浮窗（登录会在后台继续）" onclick="courtCloseLoginFloat(true)" aria-label="收起浮窗（登录会在后台继续）"><i class="apex-close-icon" aria-hidden="true"></i></button>
        </div>
        <div class="court-login-float-stage" id="courtLoginFloatStage">正在启动自动登录…</div>
        <div class="court-login-float-body">
          <img id="courtLoginFrame" alt="人民法院在线服务网实时画面" hidden>
          <div class="court-login-float-empty" id="courtLoginFloatEmpty">正在启动受控浏览器…<br>登录全程在本机后台自动完成，不会弹出其他窗口。</div>
        </div>
        <div class="court-login-float-foot">
          <button class="btn" type="button" onclick="courtRevealLoginWindow()">打开原生窗口</button>
          <button class="btn" type="button" id="courtLoginRetryBtn" onclick="courtLoginRetry()" hidden>重试</button>
          <span class="court-float-note" id="courtLoginFloatNote">自动登录中</span>
        </div>
      </div>`);
  } else {
    courtResetLoginFloat('正在启动自动登录…');
  }
  courtLoginFloatSuppressed = false;
  courtLoginFloatClosing = false;
  if (!courtLoginFrameTimer) courtLoginFrameTimer = (window.ApexLifecycle?.interval || window.setInterval)(courtRefreshLoginFrame, 700);
  if (!courtLoginStatusTimer) courtLoginStatusTimer = (window.ApexLifecycle?.interval || window.setInterval)(courtPollLoginFloat, 1500);
  courtRefreshLoginFrame();
  courtPollLoginFloat();
}
function courtResetLoginFloat(stageText) {
  courtLoginFloatClosing = false;
  const dot = $('courtLoginFloatDot'); if (dot) dot.className = 'court-status-dot pending';
  const stage = $('courtLoginFloatStage'); if (stage) stage.textContent = stageText || '自动登录中…';
  const note = $('courtLoginFloatNote'); if (note) note.textContent = '自动登录中';
  const retry = $('courtLoginRetryBtn'); if (retry) retry.hidden = true;
  const empty = $('courtLoginFloatEmpty'); if (empty) empty.hidden = false;
  const img = $('courtLoginFrame'); if (img) img.hidden = true;
}
function courtStopLoginFloatTimers() {
  if (courtLoginFrameTimer) { clearInterval(courtLoginFrameTimer); courtLoginFrameTimer = null; }
  if (courtLoginStatusTimer) { clearInterval(courtLoginStatusTimer); courtLoginStatusTimer = null; }
}
function courtCloseLoginFloat(manual = false) {
  if (manual) courtLoginFloatSuppressed = true;
  courtStopLoginFloatTimers();
  $('courtLoginFloat')?.remove();
}
function courtRefreshLoginFrame() {
  const img = $('courtLoginFrame'); if (!img) return;
  const probe = new Image();
  probe.onload = () => {
    if (!$('courtLoginFrame')) return;
    img.src = probe.src; img.hidden = false;
    const empty = $('courtLoginFloatEmpty'); if (empty) empty.hidden = true;
  };
  probe.onerror = () => {
    if (!$('courtLoginFrame')) return;
    img.hidden = true;
    const empty = $('courtLoginFloatEmpty');
    if (empty) { empty.hidden = false; empty.innerHTML = '受控浏览器正在启动或未打开…<br>点击“重试”可再次发起自动登录。'; }
  };
  // clip=root：只截取官网页面主内容区，去掉四周空白
  probe.src = `${CO_API}/browser/frame?frame=${++courtLoginFrameSeq}&clip=root`;
}
function courtLogFresh(created_at) {
  const ts = new Date(String(created_at || '').replace(' ', 'T')).getTime();
  return Number.isFinite(ts) && Date.now() - ts < 120000;
}
async function courtPollLoginFloat() {
  if (courtLoginFloatClosing || courtLoginStarting) return;
  const float = $('courtLoginFloat');
  if (!float) { courtStopLoginFloatTimers(); return; }
  let status;
  try { status = await api(`${CO_API}/status`); } catch (e) { return; }
  if (!$('courtLoginFloat') || courtLoginFloatClosing) return;
  const dot = $('courtLoginFloatDot'), stage = $('courtLoginFloatStage'), note = $('courtLoginFloatNote');
  if (status.session_active && !status.login_in_progress) {
    courtLoginFloatClosing = true;
    courtStopLoginFloatTimers();
    if (dot) dot.className = 'court-status-dot active';
    if (stage) stage.textContent = '登录成功，正在刷新一张网登录状态…';
    if (note) note.textContent = '完成';
    onSuccess();
    // 状态文字更新后停留约 1 秒，再淡出关闭（纯 CSS 过渡，无额外资源）。
    setTimeout(() => {
      const floatEl = $('courtLoginFloat');
      if (!floatEl) { toast('法院官网登录成功，一张网登录状态已刷新'); return; }
      floatEl.classList.add('closing');
      setTimeout(() => { courtCloseLoginFloat(); toast('法院官网登录成功，一张网登录状态已刷新'); }, 300);
    }, 1500);
    return;
  }
  if (status.login_in_progress) {
    if (dot) dot.className = 'court-status-dot pending';
    if (note) note.textContent = status.needs_personal_verification ? '需要本人验证' : '自动登录中';
    if (status.needs_personal_verification) {
      if (stage) stage.textContent = '请在法院官网窗口完成验证，Stella 会继续等待登录结果。';
      return;
    }
    let stageText = '';
    try {
      const logs = await api(`${CO_API}/logs`);
      const item = (logs.items || []).find(it => /登录|验证码|浏览器|会话/.test(it.message || '') && courtLogFresh(it.created_at));
      if (item) stageText = item.message;
    } catch (e) { }
    if (stage && stageText) stage.textContent = stageText;
    return;
  }
  // 登录任务已结束但没有有效会话：展示错误并允许重试。
  courtLoginFloatClosing = true;
  courtStopLoginFloatTimers();
  const message = status.last_error || '登录未完成';
  if (dot) dot.className = 'court-status-dot error';
  if (stage) stage.textContent = message;
  if (note) note.textContent = '待处理';
  const retry = $('courtLoginRetryBtn'); if (retry) retry.hidden = false;
  const empty = $('courtLoginFloatEmpty');
  if (empty) { empty.hidden = false; empty.innerHTML = `自动登录未完成：<br>${esc(message)}`; }
}
function courtLoginRetry() {
  const retry = $('courtLoginRetryBtn'); if (retry) retry.hidden = true;
  courtResetLoginFloat('正在重新发起自动登录…');
  courtLoginFloatClosing = false;
  courtLoginFloatSuppressed = false;
  if (!courtLoginFrameTimer) courtLoginFrameTimer = (window.ApexLifecycle?.interval || window.setInterval)(courtRefreshLoginFrame, 700);
  if (!courtLoginStatusTimer) courtLoginStatusTimer = (window.ApexLifecycle?.interval || window.setInterval)(courtPollLoginFloat, 1500);
  courtLogin().catch(() => { });
}
async function courtRevealLoginWindow() {
  try {
    const r = await api(`${CO_API}/browser/reveal`, { method: 'POST' });
    if (r?.ok) toast('已在原生 Chrome 窗口打开官网，完成登录后浮窗会自动收起');
    else toast('无法唤出原生窗口，请在浮窗中重试');
  } catch (e) { toast(e.message || '无法唤出原生窗口'); }
}
async function courtLogin() {
  try {
    if (getStatus()?.session_active) {
      courtCloseLoginFloat(true);
      try {
        const opened = await api(`${CO_API}/browser/reveal`, { method: 'POST' });
        if (opened?.ok) return;
        throw new Error('一张网窗口已恢复，但未能切到前台，请检查 Chrome 窗口');
      } catch (e) {
        if (e?.status !== 409) throw e;
      }
    }
    courtLoginStarting = true;
    courtOpenLoginFloat();
    const r = await api(`${CO_API}/login`, { method: 'POST' });
    courtLoginStarting = false;
    courtPollLoginFloat();
    toast(r.message || '正在浮窗中自动登录官网');
  } catch (e) {
    courtLoginStarting = false;
    if (!$('courtLoginFloat')) { toast(e.message || '无法打开法院官网'); return; }
    courtLoginFloatClosing = true;
    courtStopLoginFloatTimers();
    const dot = $('courtLoginFloatDot'), stage = $('courtLoginFloatStage'), note = $('courtLoginFloatNote');
    if (dot) dot.className = 'court-status-dot error';
    if (stage) stage.textContent = e.message || '无法启动登录';
    if (note) note.textContent = '待处理';
    const retry = $('courtLoginRetryBtn'); if (retry) retry.hidden = false;
    toast(e.message || '无法启动登录');
  }
}
    return {
      login: courtLogin, open: courtOpenLoginFloat, close: courtCloseLoginFloat,
      reveal: courtRevealLoginWindow, retry: courtLoginRetry,
      get suppressed() { return courtLoginFloatSuppressed; },
      set suppressed(value) { courtLoginFloatSuppressed = value; }
    };
  }
};
