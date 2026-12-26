// A small panel in a desktop window must never opt its iframe into phone UI.
(() => {
  'use strict';
  const host = window.top;
  try {
    if (host.location.origin !== location.origin) return;
  } catch {
    return; // A cross-origin embed does not own the Stella workspace.
  }
  const device = host.navigator;
  if (/LegalKB-NativeShell|Windows NT/i.test(device.userAgent)) return;
  if (!(device.standalone || /iPhone|iPod|iPad|Android|Mobile/i.test(device.userAgent)
      || host.matchMedia('(pointer: coarse) and (hover: none)').matches)) return;

  const { page, sheet } = document.currentScript.dataset;
  // The offline shell caches these styles at the loader's version.
  const revision = new URL(document.currentScript.src).search;
  const root = document.documentElement;
  const compact = host.matchMedia('(max-width: 760px)');
  const landscape = host.matchMedia('(orientation: landscape) and (max-width: 1024px) and (max-height: 540px)');
  function update() {
    const active = compact.matches || landscape.matches;
    root.classList.toggle('stella-mobile', active);
    if (!active || root.dataset.mobilePage) return;
    root.dataset.mobilePage = page;
    for (const name of ['layout', sheet].filter(Boolean)) {
      const link = document.createElement('link');
      link.rel = 'stylesheet';
      link.media = 'screen';
      link.href = '/static/mobile-' + name + '.css' + revision;
      document.head.append(link);
    }
  }
  function watch() {
    compact.addEventListener('change', update);
    landscape.addEventListener('change', update);
    update();
  }
  watch();
  window.addEventListener('pagehide', () => {
    compact.removeEventListener('change', update);
    landscape.removeEventListener('change', update);
  });
  window.addEventListener('pageshow', event => { if (event.persisted) watch(); });
})();
