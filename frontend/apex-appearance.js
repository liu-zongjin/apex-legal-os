(() => {
  'use strict';
  const defaults = {
    user_name: '新用户', firm_name: '', firm_logo: '', firm_code: '', firm_address: '', firm_phone: '',
    firm_credit_code: '', firm_bank: '', firm_account: '',
  };
  const editedFields = new Set();
  let profile={...defaults},pendingLogo=null,loadGeneration=0;
  let logoGeneration = 0;
  let readingLogo = false;
  let savingProfile = false;
  let profileLoaded = false;
  const fields = document.querySelectorAll('.appearance-fields input');
  const saveButton = document.getElementById('appearance-save');
  const logoUpload = document.getElementById('appearance-logo-upload');
  const logoClear = document.getElementById('appearance-logo-clear');
  const status = document.getElementById('appearance-status');
  const statusHelp = status?.textContent;
  const unavailable = '暂时无法读取律所资料，请重新打开品牌标识设置后重试';
  const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  function apply(value) {
    profileLoaded = true;
    if (saveButton) syncEditorControls();
    if (status?.textContent === unavailable) status.textContent = statusHelp;
    profile={...defaults,...value};window.ApexAppearance.profile=profile;
    try{localStorage.setItem('greeting_username',profile.user_name);}catch{}
    const greeting=document.getElementById('greetingUsername');if(greeting)greeting.textContent=profile.user_name;
    for(const key of Object.keys(defaults)){
      const input=document.getElementById('appearance-'+key);
      if(input && !editedFields.has(key) && document.activeElement!==input)input.value=profile[key];
    }
    const preview=document.getElementById('appearance-logo-preview');
    if(preview && pendingLogo===null){preview.hidden=!profile.firm_logo;if(profile.firm_logo)preview.src=profile.firm_logo;else preview.removeAttribute('src');}
    const note=document.getElementById('appearance-document-note');if(note)note.hidden=Boolean(profile.firm_name && profile.firm_logo);
    // The same preview functions and document CSS are used in local/public builds.
    if(document.querySelector('.preview-document')){
      try{window.updatePreview?.();}catch{}
    }
    if(document.getElementById('previewDocument')){try{window.renderPreview?.();}catch{}}
    window.dispatchEvent(new CustomEvent('apex:appearance-changed',{detail:{user_name:profile.user_name}}));
  }
  async function load() {
    const generation=++loadGeneration;
    try{const response=await fetch('/api/appearance',{cache:'no-store'});if(!response.ok)throw new Error();const value=await response.json();if(generation===loadGeneration)apply(value);}
    catch{if(status && generation===loadGeneration && !savingProfile && !readingLogo)status.textContent=unavailable;}
  }
  async function save(changes, fromEditor = false) {
    ++loadGeneration;
    const response=await fetch('/api/appearance',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(changes)});
    const data=await response.json();if(!response.ok)throw new Error(data.detail || '保存失败');
    if (fromEditor) {
      pendingLogo = null;
      editedFields.clear();
    }
    ++loadGeneration;apply(data);try{localStorage.setItem('stella.appearance.changed',String(Date.now()));}catch{}return data;
  }
  window.ApexAppearance={profile,escape:esc,save,load};
  for (const input of fields) input.addEventListener('input', () => {
    const key = input.id.slice('appearance-'.length);
    if (input.value === profile[key]) editedFields.delete(key);
    else editedFields.add(key);
    syncEditorControls();
  });

  function syncEditorControls() {
    saveButton.disabled = !profileLoaded || savingProfile || readingLogo || (pendingLogo === null && !editedFields.size);
    for (const input of [...fields, logoUpload, logoClear]) input.disabled = !profileLoaded || savingProfile;
  }

  saveButton?.addEventListener('click', async () => {
    if (saveButton.disabled) return;
    savingProfile = true;
    syncEditorControls();
    try {
      const changes = {};
      for (const key of editedFields) {
        const input = document.getElementById('appearance-' + key);
        if (input) changes[key] = input.value;
      }
      if (pendingLogo !== null) changes.firm_logo = pendingLogo;
      await save(changes, true);
      status.textContent = '已保存，姓名与律所资料已同步至相关页面';
    } catch (error) {
      status.textContent = error.message;
    } finally {
      savingProfile = false;
      syncEditorControls();
    }
  });

  logoUpload?.addEventListener('change', () => {
    const file = logoUpload.files?.[0];
    logoUpload.value = '';
    if (!file || savingProfile) return;
    const generation = ++logoGeneration;
    readingLogo = ['image/png', 'image/webp'].includes(file.type) && file.size <= 1572864;
    syncEditorControls();
    if (!readingLogo) {
      status.textContent = '请上传不超过 1.5 MB 的 PNG 或 WebP';
      return;
    }
    status.textContent = '正在读取律所 Logo…';
    const reader = new FileReader();
    reader.addEventListener('load', () => {
      if (generation !== logoGeneration) return;
      const logo = reader.result;
      pendingLogo = logo === profile.firm_logo ? null : logo;
      const preview = document.getElementById('appearance-logo-preview');
      preview.src = logo;
      preview.hidden = false;
      status.textContent = pendingLogo === null ? '该图片已是当前律所 Logo' : 'Logo 已选中，点击保存后生效';
    });
    reader.addEventListener('error', () => {
      if (generation === logoGeneration) status.textContent = '无法读取该图片，请重新选择';
    });
    reader.addEventListener('loadend', () => {
      if (generation !== logoGeneration) return;
      readingLogo = false;
      syncEditorControls();
    });
    reader.readAsDataURL(file);
  });

  logoClear?.addEventListener('click', () => {
    if (savingProfile) return;
    ++logoGeneration;
    readingLogo = false;
    pendingLogo = profile.firm_logo ? '' : null;
    document.getElementById('appearance-logo-preview').hidden = true;
    status.textContent = pendingLogo === null ? '未设置律所 Logo' : '点击保存后清空律所 Logo';
    syncEditorControls();
  });
  window.addEventListener('storage',event=>{if(event.key==='stella.appearance.changed')load();});
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)load();});
  window.addEventListener('message',event=>{
    if(event.origin!==location.origin || event.data?.type!=='apex:open-appearance-settings')return;
    const frames=[...document.querySelectorAll('iframe')];if(!frames.some(frame=>frame.contentWindow===event.source))return;
    window.openSettingsModal?.('appearance');
  });
  if(new URLSearchParams(location.search).get('settings')==='appearance')window.openSettingsModal?.('appearance');
  if (saveButton) {
    syncEditorControls();
    document.getElementById('settings-section-brand')?.addEventListener('settings:opened', () => {
      if (!profileLoaded) load();
    });
  }
  load();
})();
