
/* 设置 · 本机自动备份 */
let backupSettingsDraft = null;
let backupFilesCache = [];
let backupScheduleAvailable = false;
let backupScheduleSaving = false;
let backupVisibleCount = 40;
let backupRequestId = 0;
let backupSelection = new Set();

function setBackupFrequency(value) {
  if (!backupSettingsDraft) return;
  captureBackupNumberFields();
  backupSettingsDraft.frequency = value;
  renderBackupSettings();
}

function setBackupWeekday(value) {
  if (!backupSettingsDraft) return;
  captureBackupNumberFields();
  backupSettingsDraft.weekday = value;
  renderBackupSettings();
}

function captureBackupNumberFields() {
  if (!backupSettingsDraft) return;
  for (const [field, id] of [['hour', 'backup-hour'], ['minute', 'backup-minute'], ['retention_days', 'backup-retention']]) {
    const input = document.getElementById(id);
    if (input) backupSettingsDraft[field] = input.value === '' ? '' : Number(input.value);
  }
}

function toggleBackupEnabled() {
  if (!backupSettingsDraft) return;
  captureBackupNumberFields();
  backupSettingsDraft.enabled = !backupSettingsDraft.enabled;
  renderBackupSettings();
}

function renderBackupSettings() {
  const draft = backupSettingsDraft;
  if (!draft) return;
  document.getElementById('backup-enabled-switch').setAttribute('aria-checked', String(draft.enabled !== false));
  document.querySelectorAll('[data-backup-frequency]').forEach(button => {
    const active = button.dataset.backupFrequency === draft.frequency;
    button.classList.toggle('active', active);
    button.setAttribute('aria-pressed', String(active));
  });
  document.getElementById('backup-weekday-field').hidden = draft.frequency !== 'weekly';
  document.querySelectorAll('[data-backup-weekday]').forEach(button => {
    const active = Number(button.dataset.backupWeekday) === draft.weekday;
    button.classList.toggle('active', active);
    button.setAttribute('aria-pressed', String(active));
  });
  document.getElementById('backup-hour').value = draft.hour;
  document.getElementById('backup-minute').value = draft.minute === '' ? '' : String(draft.minute).padStart(2, '0');
  document.getElementById('backup-retention').value = draft.retention_days;
}

function setBackupFormAvailability() {
  document.querySelectorAll('#backup-settings-form button, #backup-settings-form input').forEach(control => {
    control.disabled = !backupScheduleAvailable || backupScheduleSaving;
  });
}

function backupFileKey(file) {
  return file.category === 'rollback' ? file.path : `${file.category}/${file.name}`;
}

function backupTimeLabel(file) {
  return file.created_at ? `创建 ${file.created_at}` : `最后修改 ${String(file.modified_at || '未知').replace('T', ' ')}`;
}

async function loadBackupManagement({keepDraft = false} = {}) {
  const requestId = ++backupRequestId;
  const status = document.getElementById('backup-settings-status');
  const list = document.getElementById('backup-files-list');
  if (!keepDraft) {
    backupScheduleAvailable = false;
    setBackupFormAvailability();
    status.textContent = '正在读取备份设置…';
  }
  backupFilesCache = [];
  backupSelection = new Set();
  backupVisibleCount = 40;
  renderBackupFiles();
  list.textContent = '正在读取备份文件…';
  const [scheduled, rollback] = await Promise.allSettled([
    fetchStorageJson('/api/backup-management'),
    fetchStorageJson('/api/storage/history-backups?check_integrity=false'),
  ]);
  if (requestId !== backupRequestId) return;
  const scheduledData = scheduled.value;
  if (!keepDraft) {
    if (scheduledData) {
      backupSettingsDraft = {...scheduledData.settings};
      backupScheduleAvailable = scheduledData.schedule_available;
      renderBackupSettings();
      status.textContent = scheduledData.schedule_error
        ? `${scheduledData.schedule_error}${backupScheduleAvailable ? '。核对计划后可重新保存。' : ''}`
        : (backupScheduleAvailable
        ? `备份目录：${scheduledData.backup_dir}`
        : scheduledData.platform === 'win32'
          ? 'Windows 会在应用更新前创建回滚备份。定时备份计划由 Mac 私有服务提供。'
          : '尚未安装 Mac 私有服务的定时备份任务。此处仍可查看历史备份。');
    } else {
      backupSettingsDraft = null;
      status.textContent = `读取失败：${scheduled.reason.message}`;
    }
    setBackupFormAvailability();
  }
  backupFilesCache = [...(scheduledData?.files || []), ...(rollback.value?.files || [])]
    .sort((a, b) => Number(Boolean(b.created_at)) - Number(Boolean(a.created_at))
      || (b.created_at || b.modified_at || '').localeCompare(a.created_at || a.modified_at || ''));
  renderBackupFiles();
  const failed = [scheduled.status === 'rejected' && '定时备份', rollback.status === 'rejected' && '历史备份'].filter(Boolean);
  document.getElementById('backup-files-status').textContent = failed.length ? `无法读取${failed.join('和')}，请刷新重试。` : '';
}

function renderBackupFiles() {
  const files = backupFilesCache;
  const total = files.reduce((sum, file) => sum + (Number(file.size) || 0), 0);
  document.getElementById('backup-files-total').textContent = `${files.length} 个文件 · ${formatStorageBytes(total)}${backupSelection.size ? ` · 已选 ${backupSelection.size} 个` : ''}`;
  document.getElementById('backup-delete-selected').disabled = backupSelection.size === 0;
  const list = document.getElementById('backup-files-list');
  if (!files.length) { list.innerHTML = '<p class="backup-empty">暂无已载入的备份文件</p>'; return; }
  list.innerHTML = files.slice(0, backupVisibleCount).map((file, index) => {
    const title = file.display_name || (file.category === 'uploads' ? '上传文件备份' : '历史数据库备份');
    return `<div class="backup-file-row"><input type="checkbox" class="backup-select" data-file-index="${index}" aria-label="选择 ${escapeHtmlSafe(title)} ${escapeHtmlSafe(backupTimeLabel(file))}" ${backupSelection.has(backupFileKey(file)) ? 'checked' : ''}><div><strong>${escapeHtmlSafe(title)}</strong><small>${escapeHtmlSafe(file.file_type || '数据库备份')} · ${escapeHtmlSafe(backupTimeLabel(file))} · ${formatStorageBytes(file.size)}</small><small>${escapeHtmlSafe(file.backup_reason || '')} ${escapeHtmlSafe(file.retention_note || '请确认已有可用的恢复点。')}</small><small class="backup-original-name">原始文件名 ${escapeHtmlSafe(file.name)}</small></div><button type="button" class="backup-delete" data-file-index="${index}" aria-label="删除 ${escapeHtmlSafe(title)} ${escapeHtmlSafe(backupTimeLabel(file))}">删除</button></div>`;
  }).join('') + (files.length > backupVisibleCount ? '<button class="backup-more" type="button" onclick="showMoreBackupFiles()">显示更多备份</button>' : '');
  list.querySelectorAll('.backup-delete').forEach(button => button.addEventListener('click', () => {
    const file = backupFilesCache[Number(button.dataset.fileIndex)];
    if (file) showBackupDeletionDialog([file]);
  }));
  list.querySelectorAll('.backup-select').forEach(input => input.addEventListener('change', () => {
    const key = backupFileKey(backupFilesCache[Number(input.dataset.fileIndex)]);
    if (input.checked) backupSelection.add(key); else backupSelection.delete(key);
    document.getElementById('backup-files-total').textContent = `${files.length} 个文件 · ${formatStorageBytes(total)}${backupSelection.size ? ` · 已选 ${backupSelection.size} 个` : ''}`;
    document.getElementById('backup-delete-selected').disabled = backupSelection.size === 0;
  }));
}

function selectAllBackupFiles() {
  const allSelected = backupFilesCache.length > 0 && backupFilesCache.every(file => backupSelection.has(backupFileKey(file)));
  backupSelection = allSelected ? new Set() : new Set(backupFilesCache.map(backupFileKey));
  renderBackupFiles();
}

function confirmSelectedBackupDeletion() {
  const files = backupFilesCache.filter(file => backupSelection.has(backupFileKey(file)));
  if (files.length) showBackupDeletionDialog(files);
}

function showMoreBackupFiles() {
  backupVisibleCount += 40;
  renderBackupFiles();
}

async function saveBackupSettings() {
  if (!backupSettingsDraft || !backupScheduleAvailable || backupScheduleSaving) return;
  const settings = {...backupSettingsDraft,
    hour: document.getElementById('backup-hour').valueAsNumber,
    minute: document.getElementById('backup-minute').valueAsNumber,
    retention_days: document.getElementById('backup-retention').valueAsNumber};
  if (![settings.hour, settings.minute, settings.retention_days].every(Number.isInteger)
      || settings.hour < 0 || settings.hour > 23 || settings.minute < 0 || settings.minute > 59
      || settings.retention_days < 1 || settings.retention_days > 365) {
    showToast('请检查时间与保留天数：时间为 00:00–23:59，保留天数为 1–365 天', 'error');
    return;
  }
  backupScheduleSaving = true;
  setBackupFormAvailability();
  try {
    const result = await fetchStorageJson('/api/backup-management/settings', {
      method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(settings)
    });
    backupSettingsDraft = {...result.settings};
    renderBackupSettings();
    showToast('备份计划已保存', 'success');
  } catch (error) { showToast(`保存失败：${error.message}`, 'error'); }
  finally { backupScheduleSaving = false; setBackupFormAvailability(); }
}

function showBackupDeletionDialog(files, onDone) {
  const total = files.reduce((sum, file) => sum + (Number(file.size) || 0), 0);
  if (document.getElementById('backup-delete-dialog')) return;
  if (files.length > 200) { showToast('每次最多删除 200 份备份，请缩小选择范围', 'error'); return; }
  const opener = document.activeElement;
  const overlay = document.createElement('div');
  overlay.id = 'backup-delete-dialog';
  overlay.className = 'backup-dialog-overlay';
  overlay.innerHTML = `<div class="backup-dialog" role="alertdialog" aria-modal="true" aria-labelledby="backup-delete-title" aria-describedby="backup-delete-description"><h3 id="backup-delete-title">删除 ${files.length} 份备份？</h3><p id="backup-delete-description">${files.length === 1 ? `${escapeHtmlSafe(files[0].display_name || '备份文件')} ${escapeHtmlSafe(backupTimeLabel(files[0]))}<br>` : ''}将释放约 ${formatStorageBytes(total)}。删除后无法用这些备份恢复历史数据。</p><div><button type="button" class="backup-cancel">取消</button><button type="button" class="backup-confirm">确认删除</button></div></div>`;
  document.body.appendChild(overlay);
  const cancelButton = overlay.querySelector('.backup-cancel');
  const confirmButton = overlay.querySelector('.backup-confirm');
  const close = () => {
    overlay.remove();
    if (opener?.isConnected) opener.focus({preventScroll: true});
  };
  cancelButton.addEventListener('click', close);
  overlay.addEventListener('click', event => { if (event.target === overlay && !confirmButton.disabled) close(); });
  overlay.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !confirmButton.disabled) close();
    if (event.key === 'Tab') {
      event.preventDefault();
      (document.activeElement === cancelButton ? confirmButton : cancelButton).focus();
    }
  });
  cancelButton.focus();
  confirmButton.addEventListener('click', async () => {
    confirmButton.disabled = cancelButton.disabled = true;
    confirmButton.textContent = '正在删除…';
    let deleted = 0;
    const rollback = files.filter(file => file.category === 'rollback');
    const errors = [];
    if (rollback.length) {
      try {
        const revisions = rollback.every(file => file.revision)
          ? Object.fromEntries(rollback.map(file => [file.path, file.revision])) : undefined;
        const result = await fetchStorageJson('/api/storage/cleanup', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({type: 'history_backup_files', paths: rollback.map(file => file.path), revisions}),
        });
        deleted += result.count || 0;
        if (!result.ok) errors.push(result.message);
      } catch (error) { errors.push(error.message); }
    }
    for (const file of files.filter(file => file.category !== 'rollback')) {
      try {
        const revision = file.revision ? `?revision=${encodeURIComponent(file.revision)}` : '';
        await fetchStorageJson(`/api/backup-management/files/${encodeURIComponent(file.category)}/${encodeURIComponent(file.name)}${revision}`, {method: 'DELETE'});
        deleted += 1;
      } catch (error) { errors.push(error.message); }
    }
    close();
    if (onDone) onDone();
    else await loadBackupManagement({keepDraft: backupScheduleAvailable});
    showToast(errors.length ? `已删除 ${deleted} 份，${files.length - deleted} 份未删除。请核对刷新后的列表。` : `已删除 ${deleted} 份备份`, errors.length ? 'error' : 'success');
  });
}

/* ─────────────────────────────────────────────
   设置 · 自动化立案案由目录
───────────────────────────────────────────── */
let causeDictLoaded = false;

function escapeHtmlSafe(text) {
  return String(text ?? '').replace(/[&<>"']/g, c => ({ '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;' }[c]));
}

async function renderCauseDictSettings() {
  const statusEl = document.getElementById('cause-dict-status');
  const subtitleEl = document.getElementById('cause-dict-subtitle');
  const listEl = document.getElementById('cause-dict-list');
  const refreshBtn = document.getElementById('cause-dict-refresh-btn');
  if (!listEl) return;
  listEl.innerHTML = '<div class="cause-dict-empty">正在读取案由目录…</div>';
  try {
    const data = await apiFetch('/api/automated-filing/cause-dict');
    if (statusEl) statusEl.textContent = data.refreshed ? '案由目录已就绪' : '案由目录未探测（可点击下方按钮从官网获取）';
    if (subtitleEl) subtitleEl.textContent = `共缓存 ${data.count} 个案由词条${data.refreshed ? ' · 来源官网' : ''}`;
    const items = (data.items || []).slice();
    if (!items.length) {
      listEl.innerHTML = '<div class="cause-dict-empty">尚未缓存案由。点击「更新官网案由目录」从官网拉取完整目录。</div>';
      if (refreshBtn) refreshBtn.disabled = false;
      return;
    }
    listEl.innerHTML = items.map(item =>
      `<div class="cause-dict-item"><span class="cause-dict-label">${escapeHtmlSafe(item.label)}</span><code class="cause-dict-code">${escapeHtmlSafe(item.code)}</code></div>`
    ).join('');
    if (refreshBtn) refreshBtn.disabled = false;
    causeDictLoaded = true;
  } catch (e) {
    if (statusEl) statusEl.textContent = '案由目录读取失败';
    if (subtitleEl) subtitleEl.textContent = e.message || '请检查后端连接';
    listEl.innerHTML = '<div class="cause-dict-empty">读取案由目录失败，请稍后重试。</div>';
    if (refreshBtn) refreshBtn.disabled = false;
  }
}

async function refreshCauseDictNow() {
  const refreshBtn = document.getElementById('cause-dict-refresh-btn');
  const hintEl = document.getElementById('cause-dict-hint');
  const statusEl = document.getElementById('cause-dict-status');
  const subtitleEl = document.getElementById('cause-dict-subtitle');
  if (refreshBtn) { refreshBtn.disabled = true; const label = refreshBtn.textContent; refreshBtn.textContent = '正在探测官网案由…'; refreshBtn.dataset.origLabel = label; }
  if (hintEl) hintEl.textContent = '正在从官网拉取案由目录，请稍候…';
  try {
    const result = await apiFetch('/api/automated-filing/cause-dict/refresh', { method: 'POST' });
    if (statusEl) statusEl.textContent = result.ok ? '案由目录已更新（来源官网）' : '案由目录更新未生效';
    if (subtitleEl) subtitleEl.textContent = result.ok ? `本次拉取 ${result.count} 个案由词条` : (result.error || '官网未返回');
    if (hintEl) hintEl.textContent = result.ok ? '探测完成，现已立即可用于自动化立案匹配。' : '探测失败，可能未登录官网，请先在人民法院在线服务登录后重试。';
    await renderCauseDictSettings();
  } catch (e) {
    if (statusEl) statusEl.textContent = '探测官网案由失败';
    if (hintEl) hintEl.textContent = e.message || '请先登录人民法院在线服务后重试。';
    if (subtitleEl) subtitleEl.textContent = '未能从官网拉取案由';
  } finally {
    if (refreshBtn) { refreshBtn.disabled = false; refreshBtn.textContent = refreshBtn.dataset.origLabel || '更新官网案由目录'; }
  }
}

/* ─────────────────────────────────────────────
   设置 · 个人中心安全（密码与指纹）
───────────────────────────────────────────── */
let personalCenterSecurityState = { password_set: false, biometric_enabled: false, remember_session: true, protected: false, needs_setup: true };
let personalCenterBiometricMode = 'enable'; // enable | disable

function isNativeShellBiometricAvailable() {
  return !!(window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.biometric);
}

function callNativeBiometric(action, timeoutMs = 90000) {
  return new Promise((resolve, reject) => {
    if (!isNativeShellBiometricAvailable()) { reject(new Error('当前环境不支持指纹验证')); return; }
    const requestId = 'pcset' + Date.now() + Math.floor(Math.random() * 1e6);
    window.__pcSettingsBiometricReply = function(replyId, payload) {
      if (replyId === requestId) resolve(payload || {});
    };
    window.webkit.messageHandlers.biometric.postMessage({ action, requestId });
    setTimeout(() => reject(new Error('指纹验证超时')), timeoutMs);
  });
}

async function renderPersonalCenterSecurity() {
  const descPassword = document.getElementById('pc-security-password-desc');
  const descBiometric = document.getElementById('pc-security-biometric-desc');
  const btnPassword = document.getElementById('pc-security-password-btn');
  const btnBiometric = document.getElementById('pc-security-biometric-btn');
  const sessionDesc = document.getElementById('pc-security-session-desc');
  const sessionSwitch = document.getElementById('pc-security-session-switch');
  const sessionNote = document.getElementById('pc-security-session-note');
  try {
    const res = await fetch('/api/personal-center/security/status');
    const data = await res.json();
    personalCenterSecurityState = data || personalCenterSecurityState;
  } catch (e) {
    personalCenterSecurityState = { password_set: false, biometric_enabled: false, remember_session: true, protected: false, needs_setup: true };
  }
  const state = personalCenterSecurityState;
  const rememberSession = state.remember_session !== false;
  const nativeAvailable = isNativeShellBiometricAvailable();
  if (descPassword) descPassword.textContent = state.password_set ? '已设置访问密码，可随时修改' : '尚未设置访问密码';
  if (btnPassword) btnPassword.textContent = state.password_set ? '修改密码' : '设置密码';
  if (descBiometric) {
    descBiometric.textContent = state.biometric_enabled
      ? '指纹已录入，可使用 Touch ID 快速解锁个人中心'
      : (nativeAvailable ? '通过 Mac 的 Touch ID 快速解锁个人中心' : '当前浏览器环境不支持指纹，请使用密码验证');
  }
  if (btnBiometric) {
    if (state.biometric_enabled) {
      btnBiometric.textContent = '关闭指纹';
      personalCenterBiometricMode = 'disable';
      btnBiometric.disabled = false;
    } else {
      btnBiometric.textContent = '录入指纹';
      personalCenterBiometricMode = 'enable';
      btnBiometric.disabled = !nativeAvailable;
    }
  }
  if (sessionDesc) {
    sessionDesc.textContent = rememberSession
      ? '验证后 30 分钟内再次进入个人中心无需重复验证'
      : '关闭后不保存解锁状态；每次重新进入个人中心都需要验证';
  }
  if (sessionSwitch) sessionSwitch.setAttribute('aria-checked', String(rememberSession));
  if (sessionNote) {
    sessionNote.textContent = rememberSession
      ? '访问密码经过安全哈希后仅保存在本机数据库；验证通过后 30 分钟内无需重复验证，个人中心页面右上角可随时手动锁定。浏览器环境不支持指纹时请使用密码。'
      : '访问密码经过安全哈希后仅保存在本机数据库；已关闭 30 分钟内免密码，重新进入个人中心时需再次通过密码或 Touch ID 验证。';
  }
  const oldField = document.getElementById('pc-security-old-field');
  if (oldField) oldField.style.display = state.password_set ? '' : 'none';
  const biometricPasswordField = document.getElementById('pc-security-biometric-password-field');
  if (biometricPasswordField) biometricPasswordField.style.display = state.password_set ? '' : 'none';
  const biometricNote = document.getElementById('pc-security-biometric-note');
  if (biometricNote) {
    biometricNote.textContent = state.biometric_enabled
      ? '关闭指纹后，进入个人中心只能使用密码验证。'
      : '点击「开始录入」后，先验证访问密码，再弹出系统 Touch ID 提示，按提示触摸指纹即可完成录入。';
  }
  const biometricSave = document.getElementById('pc-security-biometric-save');
  if (biometricSave) biometricSave.textContent = state.biometric_enabled ? '确认关闭' : '开始录入';
}

async function togglePersonalCenterSessionPreference() {
  const nextValue = personalCenterSecurityState.remember_session === false;
  const control = document.getElementById('pc-security-session-switch');
  if (control) control.disabled = true;
  try {
    const res = await fetch('/api/personal-center/security/session-preference', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ remember_session: nextValue }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || '保存失败');
    personalCenterSecurityState.remember_session = !!data.remember_session;
    if (!personalCenterSecurityState.remember_session) {
      try { localStorage.removeItem('pc_session_token'); } catch (e) {}
    }
    await renderPersonalCenterSecurity();
    showToast(nextValue ? '已启用 30 分钟内免密码' : '已关闭 30 分钟内免密码');
  } catch (error) {
    showToast(error.message || '保存失败', 'error');
  } finally {
    if (control) control.disabled = false;
  }
}

function togglePersonalCenterPasswordForm() {
  const form = document.getElementById('pc-security-password-form');
  if (!form) return;
  const opening = form.style.display === 'none';
  form.style.display = opening ? '' : 'none';
  if (opening) {
    document.getElementById('pc-security-new-password').value = '';
    document.getElementById('pc-security-confirm-password').value = '';
    document.getElementById('pc-security-old-password').value = '';
    renderPersonalCenterSecurity();
  }
}

async function savePersonalCenterPassword() {
  const newPassword = document.getElementById('pc-security-new-password')?.value || '';
  const confirmPassword = document.getElementById('pc-security-confirm-password')?.value || '';
  const oldPassword = document.getElementById('pc-security-old-password')?.value || '';
  if (!newPassword) { showToast('请输入新密码', 'error'); return; }
  if (newPassword.length < 4) { showToast('密码至少需要 4 位', 'error'); return; }
  if (newPassword !== confirmPassword) { showToast('两次输入的密码不一致', 'error'); return; }
  const saveButton = document.getElementById('pc-security-password-save');
  if (saveButton) { saveButton.disabled = true; saveButton.textContent = '保存中…'; }
  try {
    const res = await fetch('/api/personal-center/security/set-password', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ password: newPassword, old_password: oldPassword }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || '保存失败');
    showToast(data.message || '访问密码已保存');
    togglePersonalCenterPasswordForm();
    await renderPersonalCenterSecurity();
  } catch (error) {
    showToast(error.message || '保存失败', 'error');
  } finally {
    if (saveButton) { saveButton.disabled = false; saveButton.textContent = '保存密码'; }
  }
}

function togglePersonalCenterBiometric() {
  const form = document.getElementById('pc-security-biometric-form');
  if (!form) return;
  const opening = form.style.display === 'none';
  form.style.display = opening ? '' : 'none';
  if (opening) {
    const input = document.getElementById('pc-security-biometric-password');
    if (input) input.value = '';
    renderPersonalCenterSecurity();
  }
}

async function confirmPersonalCenterBiometric() {
  const state = personalCenterSecurityState;
  const password = document.getElementById('pc-security-biometric-password')?.value || '';
  if (state.password_set && !password) { showToast('请先输入当前访问密码', 'error'); return; }
  const saveButton = document.getElementById('pc-security-biometric-save');
  const biometricButton = document.getElementById('pc-security-biometric-btn');
  if (saveButton) { saveButton.disabled = true; saveButton.textContent = '处理中…'; }
  try {
    if (personalCenterBiometricMode === 'disable') {
      const proof = state.password_set ? null : await callNativeBiometric('verify');
      if (proof && !proof.token) throw new Error(proof.error || '指纹验证未通过');
      const res = await fetch('/api/personal-center/security/biometric/disable', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...(proof?.token ? { 'X-PC-Token': proof.token } : {}) },
        body: JSON.stringify({ password }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || '关闭失败');
      showToast('指纹验证已关闭');
      togglePersonalCenterBiometric();
      await renderPersonalCenterSecurity();
      return;
    }
    if (!isNativeShellBiometricAvailable()) { showToast('当前环境不支持指纹验证', 'error'); return; }
    saveButton.textContent = '等待 Touch ID…';
    const proof = await callNativeBiometric('enroll');
    if (!proof.ticket) throw new Error(proof.error || '指纹验证未通过');
    const res = await fetch('/api/personal-center/security/biometric/enable', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ password, ticket: proof.ticket }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || '录入失败');
    showToast('指纹已录入，可使用 Touch ID 解锁个人中心');
    togglePersonalCenterBiometric();
    await renderPersonalCenterSecurity();
  } catch (error) {
    showToast(error.message || '操作失败', 'error');
  } finally {
    if (saveButton) {
      saveButton.disabled = false;
      saveButton.textContent = personalCenterBiometricMode === 'disable' ? '确认关闭' : '开始录入';
    }
  }
}

/* ─────────────────────────────────────────────
   设置 · 登录用户管理
───────────────────────────────────────────── */
let accessUserSecurityState = { username: '', biometric_login_enabled: false };

async function renderAccessUserSettings() {
  const name = document.getElementById('access-user-name');
  const passwordButton = document.getElementById('access-user-password-btn');
  const passwordNote = document.getElementById('access-user-password-note');
  const biometricDesc = document.getElementById('access-user-biometric-desc');
  const biometricButton = document.getElementById('access-user-biometric-btn');
  const biometricNote = document.getElementById('access-user-biometric-note');
  const biometricSave = document.getElementById('access-user-biometric-save');
  try {
    const res = await fetch('/api/access-user/settings', { cache: 'no-store' });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || '读取登录用户信息失败');
    accessUserSecurityState = data;
  } catch (error) {
    accessUserSecurityState = { username: '', biometric_login_enabled: false };
  }
  const enabled = !!accessUserSecurityState.biometric_login_enabled;
  const nativeAvailable = isNativeShellBiometricAvailable();
  const loginAvailable = Boolean(accessUserSecurityState.username) && accessUserSecurityState.login_settings_available !== false;
  if (passwordButton) passwordButton.disabled = !loginAvailable;
  if (passwordNote) passwordNote.textContent = loginAvailable
    ? '重置后，其他设备需要使用新密码重新登录'
    : '此安装尚未配置可在此修改的登录密码。';
  if (name) name.textContent = accessUserSecurityState.username || '当前会话不可用';
  if (biometricDesc) {
    biometricDesc.textContent = enabled
      ? '已开启；登录页可使用 Mac 的 Touch ID'
      : (nativeAvailable ? '已关闭；开启后可用 Mac 的 Touch ID 登录' : '已关闭；仅可在 Stella 桌面端开启');
  }
  if (biometricButton) {
    biometricButton.textContent = enabled ? '关闭指纹登录' : '开启指纹登录';
    biometricButton.disabled = !loginAvailable || (!enabled && !nativeAvailable);
  }
  if (biometricNote) {
    biometricNote.textContent = enabled
      ? '关闭后，登录页将不再显示 Touch ID 登录入口。'
      : '开启时将验证当前密码，并要求完成一次本机 Touch ID 验证。';
  }
  if (biometricSave) biometricSave.textContent = enabled ? '确认关闭' : '验证并开启';
}

function toggleAccessUserPasswordForm() {
  const form = document.getElementById('access-user-password-form');
  if (!form) return;
  const opening = form.style.display === 'none';
  form.style.display = opening ? '' : 'none';
  ['access-user-current-password', 'access-user-new-password', 'access-user-confirm-password'].forEach(id => {
    const field = document.getElementById(id);
    if (field) field.value = '';
  });
  if (opening) document.getElementById('access-user-current-password')?.focus();
}

async function saveAccessUserPassword() {
  const currentPassword = document.getElementById('access-user-current-password')?.value || '';
  const newPassword = document.getElementById('access-user-new-password')?.value || '';
  const confirmPassword = document.getElementById('access-user-confirm-password')?.value || '';
  if (!currentPassword) { showToast('请输入当前密码', 'error'); return; }
  if ([...newPassword].length < 8 || [...newPassword].length > 128 || /[\r\n\0]/.test(newPassword)) {
    showToast('新密码须为 8–128 位，不能含换行或空字符', 'error'); return;
  }
  if (newPassword !== confirmPassword) { showToast('两次输入的新密码不一致', 'error'); return; }
  const save = document.getElementById('access-user-password-save');
  if (save) { save.disabled = true; save.textContent = '保存中…'; }
  try {
    const res = await fetch('/api/access-user/password', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || '密码重置失败');
    toggleAccessUserPasswordForm();
    showToast(data.message || '登录密码已重置');
  } catch (error) {
    showToast(error.message || '密码重置失败', 'error');
  } finally {
    if (save) { save.disabled = false; save.textContent = '保存新密码'; }
  }
}

function toggleAccessUserBiometricForm() {
  const form = document.getElementById('access-user-biometric-form');
  if (!form) return;
  const opening = form.style.display === 'none';
  form.style.display = opening ? '' : 'none';
  const password = document.getElementById('access-user-biometric-password');
  if (password) password.value = '';
  if (opening) password?.focus();
}

async function saveAccessUserBiometric() {
  const enabled = !!accessUserSecurityState.biometric_login_enabled;
  const currentPassword = document.getElementById('access-user-biometric-password')?.value || '';
  if (!currentPassword) { showToast('请输入当前密码', 'error'); return; }
  const save = document.getElementById('access-user-biometric-save');
  if (save) { save.disabled = true; save.textContent = enabled ? '关闭中…' : '等待 Touch ID…'; }
  try {
    let ticket = '';
    if (!enabled) {
      if (!isNativeShellBiometricAvailable()) throw new Error('请在 Stella 桌面端开启指纹登录');
      const result = await callNativeBiometric('login');
      if (!result.ok || !result.ticket) throw new Error(result.error || 'Touch ID 验证未通过');
      ticket = result.ticket;
    }
    const res = await fetch('/api/access-user/biometric', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ enabled: !enabled, current_password: currentPassword, ticket }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || '保存失败');
    toggleAccessUserBiometricForm();
    await renderAccessUserSettings();
    showToast(!enabled ? '指纹识别登录已开启' : '指纹识别登录已关闭');
  } catch (error) {
    showToast(error.message || '保存失败', 'error');
  } finally {
    if (save) {
      save.disabled = false;
      save.textContent = accessUserSecurityState.biometric_login_enabled ? '确认关闭' : '验证并开启';
    }
  }
}

function logoutAccessUser() {
  if (!window.confirm('确定注销当前登录吗？')) return;
  window.location.assign('/logout');
}

function closeSettingsModal() {
  window.StellaTaskSettings?.close();
  const overlay = document.getElementById('settings-modal-overlay');
  overlay?.classList.remove('open');
  overlay?.querySelectorAll('input[type="password"]').forEach(input => { input.value = ''; });
  saveSettingsReloadState();
}

function openBackupFilesFromStorage() {
  closeStorageModal();
  openSettingsModal('backup-files');
}

function openStorageFromSettings() {
  closeSettingsModal();
  settingsStorageReturnPending = true;
  openStorageModal();
}

function openOfflineCacheFromSettings() {
  closeSettingsModal();
  settingsOfflineCacheReturnPending = true;
  openOfflineCacheManager();
}

function openOcrSettingsFromSettings() {
  closeSettingsModal();
  settingsReturnTabType = TAB_TYPES.OCR_SETTINGS;
  openTab(TAB_TYPES.OCR_SETTINGS, 'OCR 配置与测试');
}

function openAiApiManagerFromSettings() {
  closeSettingsModal();
  settingsReturnTabType = TAB_TYPES.AI_API_MANAGER;
  openAiApiManagerTab();
}

function openSearchApiManagerFromSettings() {
  closeSettingsModal();
  settingsReturnTabType = TAB_TYPES.SEARCH_API_MANAGER;
  openTab(TAB_TYPES.SEARCH_API_MANAGER, '搜索引擎 API');
}

function openMailConfigFromSettings(account = 'qq_exmail') {
  if (!['qq_exmail', 'netease_exmail', 'qq_mail'].includes(account)) return;
  closeSettingsModal();
  settingsReturnTabType = TAB_TYPES.MCP_MANAGER;
  openMcpManagerTab(account);
}

function openMcpManagerFromSettings() {
  closeSettingsModal();
  settingsReturnTabType = TAB_TYPES.MCP_MANAGER;
  openMcpManagerTab();
}

function openSkillManagerFromSettings() {
  closeSettingsModal();
  settingsReturnTabType = TAB_TYPES.SKILL_MANAGER;
  openSkillManagerTab();
}

function openWorkbuddyTaskCenter(fromSettings = false) {
  if (!['localhost', '127.0.0.1', '[::1]'].includes(location.hostname)) {
    showToast('AI 任务中心仅支持在本机打开和配置。', 'warning');
    return;
  }
  if (fromSettings) {
    closeSettingsModal();
    settingsReturnTabType = TAB_TYPES.WORKBUDDY_MANAGER;
  } else if (settingsReturnTabType === TAB_TYPES.WORKBUDDY_MANAGER) {
    settingsReturnTabType = null;
  }
  openTab(TAB_TYPES.WORKBUDDY_MANAGER, window.StellaTaskCenter?.name || 'AI扩展任务中心');
  // Reuse the live frame, including its search and any unsaved permission choices.
  const frame = document.getElementById(tabState.activeTabId)?.querySelector('iframe');
  if (!frame) return;
  frame.toggleAttribute('data-task-entry', !fromSettings);
  const back = frame.contentDocument?.querySelector('.apex-settings-return');
  if (back) back.hidden = !fromSettings;
}

function openWorkbuddyFromSettings() {
  openWorkbuddyTaskCenter(true);
}

function handleExtensionSettingsReturn(event) {
  if (event.origin !== location.origin || event.data?.type !== 'apex:return-extension-settings' || event.data.version !== 1) return;
  const tab = tabState.tabs.find(item => item.id === tabState.activeTabId
    && (SETTINGS_TAB_TYPES.has(item.type) || item.type === TAB_TYPES.WORKBUDDY_MANAGER)
    && item.type !== TAB_TYPES.USER_MANUAL
    && document.getElementById(item.id)?.querySelector('iframe')?.contentWindow === event.source);
  if (!tab) return;
  settingsReturnTabType = tab.type;
  closeTab(tab.id);
}
window.addEventListener('message', handleExtensionSettingsReturn);

function openRequestedExtensionSettings() {
  const url = new URL(location.href);
  if (url.searchParams.get('settings') !== 'ai-extensions') return;
  url.searchParams.delete('settings');
  history.replaceState(null, '', url);
  openSettingsModal('manage');
}

function openUserManualFromSettings() {
  closeSettingsModal();
  openTab(TAB_TYPES.USER_MANUAL, '使用说明书');
}

function applyTheme() {
  const body = document.body;
  const root = document.documentElement;
  if (state.darkMode) {
    body.classList.add('dark-mode');
    root.classList.add('dark-mode');
  } else {
    body.classList.remove('dark-mode');
    root.classList.remove('dark-mode');
  }
  const themeMeta = document.querySelector('meta[name="theme-color"]');
  if (themeMeta) {
    themeMeta.setAttribute('content', state.darkMode ? '#0f172a' : '#f7f8fc');
  }
  if (brandLogoInitialized) syncBrandLogoAppearance();
  renderThemeModeOptions();
}

function saveTheme(persist = true) {
  if (persist) localStorage.setItem('theme', state.darkMode ? 'dark' : 'light');
  postWorkspaceAppearance({ type: 'theme', dark: state.darkMode });
  // 广播给其他标签页
  try {
    const channel = new BroadcastChannel('legal-kb-theme');
    channel.postMessage(state.darkMode ? 'dark' : 'light');
    channel.close();
  } catch(e) {}
}

function loadTheme() {
  state.darkMode = getPreferredDarkMode();
  applyTheme();
  // 清除 head 内联脚本打的早期标记
  document.documentElement.classList.remove('dark-mode-early');
}

let legalKbThemeSyncChannel = null;
function applyExternalTheme(value) {
  const dark = value === 'system' ? getSystemDarkMode() : value === 'dark';
  renderThemeModeOptions();
  if (state.darkMode === dark && document.body.classList.contains('dark-mode') === dark) return;
  state.darkMode = dark;
  applyTheme();
  postWorkspaceAppearance({ type: 'theme', dark });
}

function initThemeSync() {
  window.addEventListener('storage', event => {
    if (event.key === 'theme') applyExternalTheme(event.newValue || 'system');
  });
  try {
    legalKbThemeSyncChannel = new BroadcastChannel('legal-kb-theme');
    legalKbThemeSyncChannel.onmessage = event => applyExternalTheme(event.data);
  } catch (e) {}

  try {
    const systemThemeMedia = window.matchMedia?.(APEX_SYSTEM_THEME_QUERY);
    const syncSystemTheme = event => {
      try { if (['dark', 'light'].includes(localStorage.getItem('theme'))) return; } catch (e) {}
      const dark = !!event.matches;
      if (state.darkMode === dark && document.body.classList.contains('dark-mode') === dark) return;
      state.darkMode = dark;
      applyTheme();
      saveTheme(false);
    };
    if (systemThemeMedia?.addEventListener) {
      systemThemeMedia.addEventListener('change', syncSystemTheme);
    } else if (systemThemeMedia?.addListener) {
      systemThemeMedia.addListener(syncSystemTheme);
    }
  } catch (e) {}
}
