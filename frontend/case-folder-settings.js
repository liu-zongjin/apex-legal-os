(() => {
  const section = document.getElementById('settings-section-case-folder-names');
  if (!section) return;

  const form = document.getElementById('case-folder-names-form');
  const fields = document.getElementById('case-folder-names-fields');
  const save = document.getElementById('case-folder-names-save');
  const reset = document.getElementById('case-folder-names-reset');
  const retry = document.getElementById('case-folder-names-retry');
  const status = document.getElementById('case-folder-names-status');
  const pending = document.getElementById('case-folder-names-pending');
  let entries = [];
  let pendingCount = 0;
  let busy = false;

  const hasChanges = () => entries.some(({ folder, input }) => input.value !== folder.name);

  function updateControls() {
    const changed = hasChanges();
    save.disabled = busy || !(changed || pendingCount);
    save.textContent = !changed && pendingCount ? '重试未完成的重命名' : '保存并应用';
    reset.disabled = busy || !entries.some(({ folder, input }) => input.value !== folder.default_name);
    for (const { input } of entries) input.readOnly = busy;
  }

  function render(data) {
    const focusedName = fields.contains(document.activeElement) ? document.activeElement.name : '';
    entries = data.folders.map(folder => {
      const row = document.createElement('div');
      row.className = 'settings-case-folder-field';
      const copy = document.createElement('div');
      const label = document.createElement('label');
      label.htmlFor = `case-folder-name-${folder.key}`;
      label.textContent = folder.label;
      const description = document.createElement('small');
      description.id = `${label.htmlFor}-description`;
      description.textContent = folder.description;
      copy.append(label, description);

      const input = document.createElement('input');
      input.type = 'text';
      input.id = label.htmlFor;
      input.name = folder.key;
      input.value = folder.name;
      input.placeholder = folder.default_name;
      input.required = true;
      input.autocomplete = 'off';
      input.autocapitalize = 'off';
      input.spellcheck = false;
      input.className = 'pc-security-input';
      input.setAttribute('aria-describedby', description.id);
      row.append(copy, input);
      return { folder, input, row };
    });
    fields.replaceChildren(...entries.map(({ row }) => row));
    form.hidden = false;
    if (focusedName) entries.find(({ input }) => input.name === focusedName)?.input.focus();

    pendingCount = data.pending_count || 0;
    const reasons = (data.pending_cases || []).slice(0, 5).map(item => {
      const row = document.createElement('li');
      row.textContent = `${item.case_label || `案件 ${item.case_id}`} · ${item.reason}`;
      return row;
    });
    pending.replaceChildren(...reasons);
    pending.hidden = !reasons.length;
  }

  async function requestSettings(names) {
    const options = names ? {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ names }),
    } : {};
    const response = await fetch('/api/case-manager/folder-names', { cache: 'no-store', ...options });
    const data = await response.json().catch(() => ({}));
    if (!response.ok || !Array.isArray(data?.folders)) {
      throw new Error(typeof data?.detail === 'string' ? data.detail : `请求失败（${response.status}）`);
    }
    return data;
  }

  async function applySettings(names) {
    if (busy) return;
    busy = true;
    retry.hidden = true;
    status.textContent = names ? '正在保存并更新已绑定的案件文件夹…' : '正在读取文件夹名称…';
    updateControls();
    try {
      const data = await requestSettings(names);
      render(data);
      const saved = names ? '设置已保存。' : '';
      const renamed = data.renamed_count ? `已重命名 ${data.renamed_count} 个文件夹。` : '';
      const waiting = pendingCount ? `${pendingCount} 个案件的文件夹待处理。恢复访问或解决同名冲突后，可在此重试。` : '';
      status.textContent = `${saved}${renamed}${waiting}`;
    } catch (error) {
      status.textContent = `${names ? '保存失败' : '读取失败'}。${error instanceof TypeError ? '请检查与 Stella 的连接后重试。' : error.message}`;
      retry.hidden = Boolean(names);
    } finally {
      busy = false;
      updateControls();
    }
  }

  section.addEventListener('settings:opened', () => {
    if (!hasChanges()) applySettings();
  });
  retry.addEventListener('click', () => applySettings());
  form.addEventListener('input', () => {
    status.textContent = '';
    updateControls();
  });
  reset.addEventListener('click', () => {
    for (const { folder, input } of entries) input.value = folder.default_name;
    status.textContent = hasChanges() ? '已填入默认名称，保存后应用。' : '';
    updateControls();
  });
  form.addEventListener('submit', event => {
    event.preventDefault();
    if (save.disabled) return;
    const empty = entries.find(({ input }) => !input.value.trim());
    if (empty) {
      status.textContent = `请输入「${empty.folder.label}」的文件夹名称。`;
      empty.input.focus();
      return;
    }
    applySettings(Object.fromEntries(entries.map(({ folder, input }) => [folder.key, input.value])));
  });
})();
