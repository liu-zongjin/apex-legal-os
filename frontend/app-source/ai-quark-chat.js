// Private drive selections live on the conversation. Before the first message
// only its existing empty tab draft needs a copy. Never read the old MCP default.
const askQuarkChats = new Map();
let askQuarkLookup = null;

function normalizeAskQuarkItems(items) {
  if (!Array.isArray(items) || items.length > 100) return null;
  const unique = new Map();
  for (const item of items) {
    if (typeof item?.fid !== 'string' || !item.fid.trim() || item.fid === '0' ||
        typeof item.name !== 'string' || !item.name.trim() || typeof item.is_folder !== 'boolean') return null;
    const key = quarkFidKey(item.fid);
    if (!unique.has(key)) unique.set(key, {fid:item.fid, name:item.name, is_folder:item.is_folder});
  }
  return [...unique.values()];
}

function readAskQuarkItems() {
  return askQuarkChats.get(getAskHistoryKey(askContext))?.items || [];
}

function restoreAskQuarkScope(key, scope) {
  if (!scope || !key.startsWith('ask_history_global')) return;
  const items = normalizeAskQuarkItems(scope.items);
  if (items) askQuarkChats.set(key, {items, sourceMode: String(scope.sourceMode || '')});
}

function activateAskQuarkChat(key) {
  closeAskQuarkSuggestions();
  const wasQuark = getSelectedAskMcpSources().includes('quark_drive');
  const mode = !askContext && askQuarkChats.get(key)?.sourceMode;
  if (wasQuark || mode) askLocalSourceMemory = null;
  if (mode && mode.startsWith('mcp:') && mode.slice(4).split(',').includes('quark_drive')) {
    askSourceMode = mode;
  } else if (wasQuark) {
    const sources = getSelectedAskMcpSources().filter(source => source !== 'quark_drive');
    askSourceMode = sources.length ? 'mcp:' + sources.join(',') : sourceModeForAskContext(askContext);
  }
  if (askSkillId === ASK_SKILL_QUARK_DRIVE_ID && !mode) {
    askSkillId = '';
    updateAskSkillUI();
  }
  if (wasQuark && !mode) {
    renderAskSelectedFiles();
    updateAskSourceModeUI();
  }
}

function syncAskQuarkMode(items = readAskQuarkItems()) {
  const key = getAskHistoryKey(askContext);
  const previous = askQuarkChats.get(key);
  const sourceMode = getSelectedAskMcpSources().includes('quark_drive') ? askSourceMode : '';
  if (askContext || (!previous && !sourceMode) ||
      (sourceMode === previous?.sourceMode && previous.items === items)) return;
  if (items.length || sourceMode) askQuarkChats.set(key, {items, sourceMode});
  else askQuarkChats.delete(key);
  const records = askHistoryCache.get(key);
  if (records?.length) {
    saveAskHistory(records, key, null).catch(error => showToast(error.message || '夸克网盘范围保存失败', 'error'));
  }
}

function canAskQuark() {
  return !askContext && askSourceMode !== 'public_web_cases' && getSelectableAskMcpSources().includes('quark_drive');
}

function applyAskQuarkItems(items) {
  const selection = normalizeAskQuarkItems(items);
  if (!selection) {
    showToast('请重新选择有效的文件或文件夹，一次最多 100 项。', 'warning');
    return false;
  }
  const key = getAskHistoryKey(askContext);
  if (askConversationTasks.has(key) || askPendingLocalFiles.length || askCaseFilePickerState.preparation) {
    showToast('请等本次回答或文件准备完成后再调整材料。', 'warning');
    return false;
  }
  if (selection.length && !canAskQuark()) {
    showToast('当前范围或平台不支持夸克网盘，请在普通 AI 增强对话中选择。', 'warning');
    return false;
  }
  const sources = getSelectedAskMcpSources().filter(source => source !== 'quark_drive');
  if (selection.length) sources.push('quark_drive');
  if (!setSelectedAskMcpSources(sources, selection)) return false;
  closeAskQuarkSuggestions();
  return true;
}

function renderAskQuarkChips() {
  if (!getSelectedAskMcpSources().includes('quark_drive')) return '';
  const items = readAskQuarkItems();
  const remove = index => `<button type="button" class="ask-selected-file-remove" aria-label="${index < 0 ? '停用夸克网盘' : '移除 ' + escapeHtml(items[index].name)}" onclick="removeAskQuarkItem(${index})"><i class="apex-close-icon-sm" aria-hidden="true"></i></button>`;
  return `<span class="ask-selected-file"><button type="button" class="ask-case-scope" onclick="openAskQuarkScopeModal(event)">夸克网盘 · ${items.length ? '本对话' : '按问题检索'} ▾</button>${items.length ? '' : remove(-1)}</span>` +
    items.map((item, index) => `<span class="ask-selected-file ask-quark-item" title="${escapeHtml(item.name)}">
      ${item.is_folder ? '<span class="ask-tree-icon" aria-label="文件夹">' + ApexFilePicker.folderIcon + '</span>' : ''}
      <span>${escapeHtml(item.name)}</span>${remove(index)}</span>`).join('');
}

function removeAskQuarkItem(index) {
  applyAskQuarkItems(readAskQuarkItems().filter((_, i) => i !== index));
}

function returnToAskFromQuarkSetup() {
  if (resumeAskFromSetup()) document.getElementById('ask-input')?.focus();
}

function closeAskQuarkSuggestions() {
  if (!askQuarkLookup) return;
  clearTimeout(askQuarkLookup.timer);
  askQuarkLookup.controller.abort();
  askQuarkLookup.resolve?.(null);
  askQuarkLookup = null;
  const box = document.getElementById('ask-quark-suggestions');
  box.hidden = true;
  box.replaceChildren();
  const input = document.getElementById('ask-input');
  input.removeAttribute('aria-activedescendant');
  input.removeAttribute('aria-controls');
}

function beginAskQuarkLookup(input, mention = null) {
  closeAskQuarkSuggestions();
  const key = getAskHistoryKey(askContext);
  const value = input.value, tab = currentAskWorkspaceTab(), mode = askSourceMode;
  const lookup = {input, mention, controller:new AbortController(), choices:[], active:-1,
    current: () => lookup === askQuarkLookup && key === getAskHistoryKey(askContext) &&
      currentAskWorkspaceTab() === tab && input.value === value && mode === askSourceMode};
  askQuarkLookup = lookup;
  return lookup;
}

function showAskQuarkChoices(lookup, message, choices = [], setup = false) {
  if (!lookup.current()) return;
  lookup.choices = choices;
  lookup.active = -1;
  const box = document.getElementById('ask-quark-suggestions');
  box.hidden = false;
  lookup.input.setAttribute('aria-controls', box.id);
  lookup.input.removeAttribute('aria-activedescendant');
  box.innerHTML = `<div class="ask-quark-hint"><span role="status">${escapeHtml(message)}</span>
    ${setup ? '<button type="button" onclick="closeAskQuarkSuggestions();openMcpManagerTab(\'quark_drive\')">去配置</button>' : ''}
    <button type="button" onclick="closeAskQuarkSuggestions()" aria-label="收起夸克网盘候选"><i class="apex-close-icon-sm" aria-hidden="true"></i></button></div>
    <div class="ask-quark-options">${choices.map((item,i) => {
      const meta = [askQuarkScopeMeta(item), item.location, askQuarkScopeTime(item.updated_at)].filter(Boolean).join(' · ');
      return `<button type="button" data-quark-choice="${i}" id="ask-quark-option-${i}" title="${escapeHtml(item.name + '\n' + meta)}">
        <span>${escapeHtml(item.name)}</span><small>${escapeHtml(meta)}</small></button>`;
    }).join('')}</div>`;
  box.querySelectorAll('[data-quark-choice]').forEach((button,i) => {
    button.onclick = () => chooseAskQuarkResult(lookup, i);
  });
}

function chooseAskQuarkResult(lookup, index) {
  const item = lookup.choices[index];
  if (!item || !lookup.current()) return;
  if (!lookup.mention) {
    const resolve = lookup.resolve;
    lookup.resolve = null;
    lookup.choices = [];
    resolve?.(item);
    return;
  }
  const {input, mention} = lookup;
  if (!applyAskQuarkItems([...readAskQuarkItems(), item])) return;
  input.setRangeText('', mention.start, mention.end, 'end');
  autoResizeAskInput(input);
  saveAskDraft(input);
  input.focus({preventScroll:true});
}

async function lookupAskQuarkTarget(lookup, {name, kind}) {
  showAskQuarkChoices(lookup, '正在夸克网盘查找「' + name + '」…');
  const response = await fetch('/api/quark-drive/folders/search', {
    method:'POST', headers:{'Content-Type':'application/json'}, signal:lookup.controller.signal,
    body:JSON.stringify({keyword:name, category:kind === 'folder' ? 0 : null}),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail || '夸克网盘查找失败');
  if (!lookup.current()) return null;
  if (data.notice) showToast(data.notice, 'info');
  const items = data.folders.filter(item => kind === 'any' || item.is_folder === (kind === 'folder'));
  const exact = items.filter(item => item.name === name);
  const truncated = data.truncated || data.total_matched > data.folders.length;
  if (!lookup.mention && !truncated && exact.length === 1) return exact[0];
  const choices = exact.length && !lookup.mention ? exact : items;
  const message = !choices.length ? '没有找到「' + name + '」，请调整名称后再试'
    : lookup.mention ? '夸克网盘 · 选择后添加到本对话'
    : '请确认「' + name + '」对应的材料，选中后继续发送';
  showAskQuarkChoices(lookup, message, choices);
  if (!choices.length || lookup.mention) return null;
  return new Promise(resolve => { lookup.resolve = resolve; });
}

function showAskQuarkError(lookup, error) {
  if (lookup.current()) showAskQuarkChoices(lookup, error.message || '夸克网盘暂不可用，请检查连接', [], true);
}

function isAskQuarkMention(text, start) {
  const prefix = text.slice(0, start);
  return (!prefix || /[\s，,：:。]$/.test(prefix)) &&
    !/(?:别|不要|不得|无需|禁止|不使用|不用|避免|不查|不搜)[^。！？\n]*$/.test(prefix) &&
    !/[“「『《‘"'][^”」』》’"'\n]*$/.test(prefix);
}

function askQuarkMention(input) {
  const end = input.selectionStart ?? input.value.length;
  const match = input.value.slice(0, end).match(/[@＠]夸克(?:网盘)?[ \t]*([^@＠\n，。！？；,!?]{0,50})$/);
  if (!match || !isAskQuarkMention(input.value, match.index)) return null;
  return {start:match.index, end, name:match[1].trim(), kind:'any'};
}

function suggestAskQuarkItems(input) {
  closeAskQuarkSuggestions();
  const mention = askQuarkMention(input);
  if (!mention || !canAskQuark()) return;
  const lookup = beginAskQuarkLookup(input, mention);
  showAskQuarkChoices(lookup, mention.name ? '正在等待输入完成…' : '夸克网盘 · 输入文件或文件夹名称');
  if (mention.name) lookup.timer = setTimeout(() => {
    if (lookup.current()) lookupAskQuarkTarget(lookup, mention).catch(error => showAskQuarkError(lookup, error));
  }, 500);
}

function handleAskQuarkKey(event) {
  const lookup = askQuarkLookup;
  if (!lookup?.current() || event.shiftKey || !['Enter','Escape','ArrowUp','ArrowDown'].includes(event.key)) return false;
  if (askInputComposing || event.isComposing || event.keyCode === 229 || performance.now() - askInputCompositionEndedAt < 80) return false;
  const length = lookup.choices.length;
  if (!length && event.key.startsWith('Arrow')) return false;
  if (event.key === 'Enter' && !length && !lookup.mention && !lookup.searching) return false;
  event.preventDefault();
  if (event.key === 'Escape') closeAskQuarkSuggestions();
  else if (event.key === 'Enter') {
    if (lookup.active >= 0 || lookup.mention && length === 1) chooseAskQuarkResult(lookup, Math.max(0, lookup.active));
  } else {
    const previous = document.getElementById('ask-quark-option-' + lookup.active);
    previous?.classList.remove('active');
    const down = event.key === 'ArrowDown';
    lookup.active = lookup.active < 0 ? (down ? 0 : length - 1) : (lookup.active + (down ? 1 : -1) + length) % length;
    const option = document.getElementById('ask-quark-option-' + lookup.active);
    option.classList.add('active');
    option.scrollIntoView({block:'nearest'});
    lookup.input.setAttribute('aria-activedescendant', option.id);
  }
  return true;
}

// Resolve every target before changing a chat. An interrupted lookup, partial
// match or failed search must never turn into an unrestricted drive question.
async function prepareAskQuarkQuestion(input, intent) {
  if (askQuarkLookup?.current() && (askQuarkLookup.resolve || askQuarkLookup.searching)) return false;
  const lookup = beginAskQuarkLookup(input);
  if (!canAskQuark()) {
    showAskQuarkChoices(lookup, '当前来源不支持夸克网盘，请在普通 AI 增强对话中使用。');
    return false;
  }
  if (intent.needsTarget) {
    showAskQuarkChoices(lookup, '请用引号标出完整名称，或输入 @夸克 加关键词选择材料。');
    return false;
  }
  try {
    lookup.searching = true;
    const selected = [];
    for (const target of intent.targets) {
      const previous = readAskQuarkItems().filter(item => item.name === target.name &&
        (target.kind === 'any' || item.is_folder === (target.kind === 'folder')));
      const item = previous.length === 1 ? previous[0] : await lookupAskQuarkTarget(lookup, target);
      if (!item || !lookup.current()) return false;
      selected.push(item);
    }
    if (!lookup.current()) return false;
    closeAskQuarkSuggestions();
    if (selected.length) return applyAskQuarkItems(selected);
    return getSelectedAskMcpSources().includes('quark_drive') || setSelectedAskMcpSources(['quark_drive']);
  } catch (error) {
    showAskQuarkError(lookup, error);
    return false;
  } finally {
    lookup.searching = false;
  }
}

document.addEventListener('input', event => {
  if (event.target.id !== 'ask-input') return;
  if (event.isComposing || askInputComposing) closeAskQuarkSuggestions();
  else suggestAskQuarkItems(event.target);
});
document.addEventListener('compositionend', event => {
  if (event.target.id === 'ask-input') suggestAskQuarkItems(event.target);
});
document.addEventListener('pointerdown', event => {
  if (askQuarkLookup && !event.target.closest('#ask-quark-suggestions, #ask-input, #ask-send-btn')) closeAskQuarkSuggestions();
});
