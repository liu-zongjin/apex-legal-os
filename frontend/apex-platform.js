/* Shared pages keep their business code; capabilities govern platform-only affordances. */
(() => {
  'use strict';
  const ready=fetch('/api/platform-capabilities',{credentials:'same-origin'}).then(r=>{if(!r.ok)throw Error('capabilities');return r.json();});
  window.StellaPlatformReady=ready;
  ready.then(cap=>{
    window.StellaPlatform=cap;
    if(cap.platform!=='windows')return;
    document.documentElement.classList.add('stella-windows');
    const css=document.createElement('style');
    css.textContent=`.stella-windows #tab-recording,.stella-windows #panel-recording,.stella-windows [id*="quark"],.stella-windows [data-mcp-source="quark_drive"],.stella-windows [id*="feishu"],.stella-windows .contact-sync-btn,.stella-windows .contact-detail-sync,.stella-windows .calendar-sync-entry,.stella-windows [data-tab="calendar"],.stella-windows [onclick*="syncContactToICloud"],.stella-windows [onclick*="openJudicialPermissionGuide"],.stella-windows [onclick*="biometric"]{display:none!important}`;
    document.head.append(css);
    // The SMS view handles platform-ready and checks judicialManualOnly on
    // render and click. A settings drawer opened before the reply may predate it.
    document.querySelector('#jmSmsSettings .jm-pref-source')?.remove();
    window.dispatchEvent(new CustomEvent('stella:platform-ready',{detail:cap}));
  }).catch(()=>{});
})();
