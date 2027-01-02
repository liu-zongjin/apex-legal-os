const SHELL_VERSION = '677';
const CACHE_PREFIX = 'legal-kb-app-shell-v';
const CACHE_NAME = `${CACHE_PREFIX}${SHELL_VERSION}`;
const STAGING_CACHE = `legal-kb-app-shell-staging-v${SHELL_VERSION}`;
const ARTICLE_IMAGE_CACHE = 'legal-kb-article-images-v1';
const SHELL_URL = '/case-manager';
const CACHE_READY_URL = `/__apex_shell_ready__/${SHELL_VERSION}`;
const SHELL_URLS = [
  SHELL_URL,
  '/static/mobile-layout.js?v=2026122703',
  '/static/mobile-layout.css?v=2026122703',
  '/static/mobile-cases.css?v=2026122703',
  '/static/navigation-glass.css?v=2026121301',
  '/static/navigation-glass.css?v=2026121301',
  '/static/navigation-glass.js?v=2026110702',
  '/static/apex-case-record-editor.js?v=2026102108',
  '/static/apex-case-record-editor.css?v=2026102108',
  '/static/apex-record-typography.css?v=2026121901',
  '/static/apex-platform.js?v=cf640bb11fbc130f',
  '/static/mobile-brand.js?v=3',
  '/static/brand-logo.js?v=2026100401',
  '/brand-logo.png?v=stella-20261007',
  '/static/judicial-document-glow.css?v=1',
  '/static/judicial-document-glow.js?v=1',
  '/static/summary-generation-glow.css?v=1',
  '/static/summary-generation-glow.js?v=1',
  '/static/dot-grid-loader.css?v=2',
  '/static/dot-grid-loader.js?v=3',
  '/static/case-intake-applying.css?v=2',
  '/static/case-manager.css?v=677&rev=3a7cae24617d39c4',
  '/static/apex-reorder.css?v=d7a2fa910630102f',
  '/static/apex-reorder.js?v=bdfdd42548991657',
  '/static/series-table-advanced.js?v=404',
  '/static/case-manager.js?v=677&rev=a182e141042b6e75',
  '/static/case-intake.js?v=22&rev=b5d69a3208d94673',
  '/static/apex-downloads.js?v=658707e71fc0ce71',
  '/static/apex-downloads.css?v=1',
  '/static/apex-attachment-preview.css?v=9441b49f41a850a3',
  '/static/apex-attachment-preview.js?v=8c066ba92bb345b4',
  '/static/color-theme.css?v=13',
  '/static/apex-design-tokens.css?v=4069aedb52d7d507',
  '/static/apex-components.css?v=2026121301',
  '/static/color-theme.js?v=10',
  '/static/apex-api.js?v=1',
  '/static/apex-client-picker.js?v=4',
  '/static/apex-glass-tabs.js?v=1',
  '/static/apex-glass-tabs.css?v=1',
  '/static/apex-case-picker.js?v=1b140c2cd9e617cd',
  '/static/apex-file-picker.js?v=20261217fp1',
  '/static/apex-file-picker.css?v=20261217fp1',
  '/static/apex-case-picker.css?v=35c1b1e219ca6958',
  '/static/apex-cause-picker.js?v=4',
  '/static/apex-case-stage-picker.js?v=2',
  '/static/apex-tribunal-picker.js?v=1',
  '/static/apex-tribunal-picker.css?v=1',
  '/static/apex-tribunal-arbitration.json?v=1',
  '/static/apex-case-stage-catalog.json?v=1',
  '/static/apex-cause-picker.css?v=2',
  '/static/apex-cause-catalog.json?v=1',
  '/static/apex-page-lifecycle.js?v=2026101601',
  '/static/apex-date-picker.js?v=2026121301',
  '/static/search-shortcut.js?v=2',
  '/manifest.webmanifest?v=stella-20261007'
];

// Public UI markup contains no business data; business APIs remain authenticated.
const HOME_URL = '/';
const HOME_SHELL_URL = '/app-shell';
const HOME_READY_URL = `/__stella_home_ready__/${SHELL_VERSION}`;
const HOME_RESOURCES = [
  '/static/apex-attachment-preview.css?v=9441b49f41a850a3',
  '/static/apex-attachment-preview.js?v=8c066ba92bb345b4',
  '/static/mobile-install.css?v=a7f2c2774e70c8f1',
  '/static/mobile-install.js?v=0d9739995e40ca77',
  '/static/mobile-workspace.css?v=2026122703',
  '/static/mail-cache.js?v=1',
  '/static/navigation-glass.js?v=20261218inbox',
  '/static/color-theme.js?v=10',
  '/static/apex-case-record-editor.js?v=2026102108',
  '/static/apex-case-record-editor.css?v=2026102108',
  '/static/apex-record-typography.css?v=2026121901',
  '/static/apex-platform.js?v=cf640bb11fbc130f',
  '/static/apex-windows-updates.js?v=20270102entry',
  '/static/apex-windows-statistics.js?v=2026112102',
  '/static/task-center-settings.css?v=e828d92ba82f4f6b',
  '/static/task-pin-settings.css?v=0c49589bc7ec2cca',
  '/static/task-model-settings.css?v=7467ec4b03b4c744',
  '/static/task-pin-settings.js?v=fbbbb4aeda6fdfc0',
  '/static/task-model-settings.js?v=e61f11db84bd3446',
  '/static/task-pleading-settings.js?v=835416839ed80e0f',
  '/static/task-center-settings.js?v=2659a7bbcb9bc1a1',
  '/static/workbuddy-settings.css?v=3fc0126b7b3e781f',
  '/static/workbuddy-guide.js?v=86130897956aceb3',
  '/static/task-workspace-pins.js?v=52209435d6bbe3e0',
  '/static/workbuddy-quick.js?v=97ca84d97aebf47f',
  '/static/case-question-presets.js?v=e9eeeb45bf937725',
  '/static/task-case-picker.js?v=68e5f234b31f7718',
  '/static/task-workspace.js?v=683621fdcf942199',
  '/static/task-progress.css?v=cd738ea81ae89c7a',
  '/static/task-progress.js?v=f54f8eb905f7d38a',
  '/static/filing-review.js?v=d93d8b66e7e70c98',
  '/static/case-task-results.js?v=ec5898b4352836f4',
  '/static/pleading-composer.css?v=2a7dacad8ac00626',
  '/static/pleading-goals.js?v=6c741bd01ea60a8d',
  '/static/pleading-composer.js?v=61b43f914074103e',
  '/static/workbuddy-tasks.js?v=ae0aef46c1315b17',
  '/static/workbuddy-settings.js?v=79f64bbdab89ad7c',
  '/static/workbuddy-entry.css?v=1ae5a31c86bdeea4',
  '/static/workbuddy-entry.js?v=b49a0028e03c6988',
  '/static/workbuddy-brand.png',
  '/static/codex-brand.png',
  '/static/kimi-brand.png',
  '/static/harness-brand.png',
  '/static/harness-tasks.js?v=1fccee8de522f46f',
  '/static/pleading-plan.js?v=cb435ae9e663e4ac',
  '/static/ai-task-center.js?v=d2048b62306fc592',
  '/static/apex-system-messages.js?v=9865915b2df3e295',
  '/static/apex-system-messages.css?v=20270102entry',
  '/static/apex-appearance.js?v=2026102003',
  '/static/apex-appearance.js?v=20261203contract-review',
  '/static/apex-appearance.css?v=2026102003',
  '/static/apex-design-tokens.css?v=4069aedb52d7d507',
  '/static/apex-feature-loader.js?v=de49ecfeee181c63',
  '/static/ask-reasoning-slider.js?v=20261217depth1',
  '/static/app-bootstrap.js?v=9cd627a35505af02',
  '/static/search-shortcut.js?v=2',
  '/static/work-sidebar.css?v=e617003a5e90e9c2',
  '/static/work-sidebar.js?v=a0987d176c03d162',
  '/static/vendor/gsap-3.12.7.min.js',
  '/static/home-workbench.js?v=2b30b9d266455cee',
  '/static/home-workbench.css?v=d9eadd78575223b4',
  '/static/settings-accordion.js?v=20261215settings',
  '/static/settings-accordion.css?v=20261215settings',
  '/static/contract-template-settings.js?v=20261203contract-upload',
  '/static/case-folder-settings.js?v=1',
  '/static/task-result-storage.js?v=2ca07403d779c1a2',
  '/static/task-result-storage.css?v=93990a13de926ee1',
  '/static/judicial-delivery-settings.js?v=1',
  '/static/stella-welcome.js?v=488df35841147b72',
  '/static/stella-welcome.css?v=92af364dbab4777d',
  '/static/welcome-videos/book.mp4?v=2',
  '/static/welcome-videos/contacts.mp4?v=2',
  '/static/welcome-videos/court.mp4?v=2',
  '/static/welcome-videos/folder.mp4?v=2',
  '/static/welcome-videos/grid.mp4?v=2',
  '/static/welcome-videos/inbox.mp4?v=2',
  '/static/welcome-videos/keys.mp4?v=2',
  '/static/welcome-videos/mail.mp4?v=2',
  '/static/welcome-videos/manual.mp4?v=2',
  '/static/welcome-videos/model.mp4?v=3',
  '/static/welcome-videos/search.mp4?v=2',
  '/static/welcome-videos/sms-win.mp4?v=2',
  '/static/welcome-videos/sms.mp4?v=2',
  '/static/welcome-videos/spark.mp4?v=2',
  '/static/welcome-videos/sync.mp4?v=2',
  '/static/native-overlay-stability.js?v=99cb66cf8ca755e7',
  '/static/article-tables.js?v=2026102801',
  '/static/article-tables.css?v=2026102801',
  '/static/app-ai-lazy.js?v=a2b62ac0f38ac79f',
  '/static/style.min.css?v=31a7341f4dcd7681',
  '/static/summary-generation-glow.css?v=1',
  '/static/summary-generation-glow.js?v=1',
  '/static/user-memory.js?v=770bee2d6eac7d66',
  '/static/user-memory.css?v=2026121801',
  '/static/sidebar-directory.js?v=9b18cdccd02dd05a',
  '/static/apex-performance.js?v=080313742de866ec',
  '/static/stella-brand.png?v=2026100701',
  '/static/distribution-brand.png?v=20261123',

  '/static/apex-page-lifecycle.js?v=2026101601',];

self.addEventListener('install', event => event.waitUntil(installVerifiedShell()));
self.addEventListener('activate', event => event.waitUntil(activateVerifiedShell()));
self.addEventListener('fetch', event => {
  const request = event.request;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  if (url.origin !== location.origin) return;
  if ((request.mode === 'navigate' || request.destination === 'document') && url.pathname === HOME_URL) {
    event.respondWith(homeNavigation(event));
    return;
  }
  if ((request.mode === 'navigate' || request.destination === 'document') && isCaseManagerNavigation(url)) {
    event.respondWith(caseManagerNavigation(event));
    return;
  }
  if (/^\/(brand-logo|app-icon-\d+|apple-touch-icon(?:-[\w-]+)?)\.png$/.test(url.pathname)) {
    event.respondWith(brandResource(request));
    return;
  }
  if ((url.pathname === '/static/distribution-brand.png' || url.pathname === '/static/harness-brand.png') && isShellResource(url)) {
    event.respondWith(shellResource(request));
    return;
  }
  if (url.pathname === '/proxy/image' || request.destination === 'image') {
    event.respondWith(imageFirst(request));
    return;
  }
  if (url.pathname.includes('manifest')) {
    event.respondWith(fetch(request, {cache:'no-store'}).catch(() => shellResource(request)));
    return;
  }
  if (isShellResource(url)) event.respondWith(shellResource(request));
});

async function installVerifiedShell() {
  await caches.delete(STAGING_CACHE);
  const staging = await caches.open(STAGING_CACHE);
  for (const path of SHELL_URLS) {
    const request = new Request(path, { cache: 'reload', credentials: 'same-origin' });
    const response = await fetch(request);
    assertValidShellResponse(path, response);
    await staging.put(path, response.clone());
  }
  // Never replace the active cache until every core response has passed validation.
  await caches.delete(CACHE_NAME);
  const current = await caches.open(CACHE_NAME);
  // Copy the document last, then write a completion marker. Readers ignore a
  // cache without that marker, so an interrupted copy falls back to v211.
  for (const path of [...SHELL_URLS.filter(item => item !== SHELL_URL), SHELL_URL]) {
    const response = await staging.match(path);
    if (!response) throw new Error(`missing staged shell resource: ${path}`);
    assertValidShellResponse(path, response);
    await current.put(path, response);
  }
  await current.put(CACHE_READY_URL, new Response(SHELL_VERSION, {
    headers: { 'Content-Type': 'text/plain', 'X-APEX-Shell-Version': SHELL_VERSION },
  }));
  await caches.delete(STAGING_CACHE);
  // Fresh standalone storage must receive the main tab host even before login.
  await prepareHome();
  await self.skipWaiting();
}

async function activateVerifiedShell() {
  const keys = await caches.keys();
  const versions = keys
    .filter(key => key.startsWith(CACHE_PREFIX) && !key.includes('-staging-'))
    .map(key => ({ key, version: Number(key.slice(CACHE_PREFIX.length)) || 0 }))
    .sort((a, b) => b.version - a.version);
  const keep = new Set([CACHE_NAME, ARTICLE_IMAGE_CACHE, ...versions.slice(0, 2).map(item => item.key)]);
  await Promise.all(keys
    .filter(key => (key.startsWith(CACHE_PREFIX) || key.startsWith('legal-kb-app-shell-staging-')) && !keep.has(key))
    .map(key => caches.delete(key)));
  await self.clients.claim();
}

function isCaseManagerNavigation(url) {
  return url.pathname === '/case-manager' || url.pathname === '/case-manager/';
}

function isShellResource(url) {
  return [...SHELL_URLS, ...HOME_RESOURCES].some(path => {
    const expected = new URL(path, location.origin);
    return expected.pathname === url.pathname && expected.search === url.search;
  });
}

async function prepareHome(response) {
  response = response || await fetchWithTimeout(new Request(HOME_SHELL_URL, {
    cache: 'no-store', credentials: 'same-origin', headers: { Accept: 'text/html' },
  }), 10000);
  if (!isValidShellDocument(response)) throw new Error('unverified home shell');
  const cache = await caches.open(CACHE_NAME);
  // Publish the home document only once its resources are usable offline.
  for (const path of HOME_RESOURCES) {
    const asset = await fetchWithTimeout(new Request(path, {cache:'reload', credentials:'same-origin'}), 5000);
    assertValidShellResponse(path, asset);
    await cache.put(path, asset);
  }
  await cache.put(HOME_URL, response.clone());
  await cache.put(HOME_READY_URL, new Response(SHELL_VERSION));
  return response;
}

async function homeNavigation(event) {
  try {
    const response = await fetchWithTimeout(new Request(event.request.url, {
      cache:'no-store', credentials:'same-origin', headers:{Accept:'text/html'},
    }), 1500);
    // Online authentication remains authoritative, including the login page.
    if (isValidShellDocument(response)) event.waitUntil(prepareHome(response.clone()).catch(() => undefined));
    if (response.ok || response.status === 401 || response.status === 403) return response;
    throw new Error('home unavailable');
  } catch (_) {
    const home = await findVerifiedHome();
    if (home) return home;
    return offlineFallback();
  }
}

async function findVerifiedHome() {
  const keys = (await caches.keys()).filter(key => key.startsWith(CACHE_PREFIX) && !key.includes('-staging-'))
    .sort((a,b) => Number(b.slice(CACHE_PREFIX.length))-Number(a.slice(CACHE_PREFIX.length)));
  for (const key of keys) {
    const cache = await caches.open(key);
    const version = key.slice(CACHE_PREFIX.length);
    const ready = await cache.match(`/__stella_home_ready__/${version}`);
    const response = await cache.match(HOME_URL);
    if (ready && response && isValidShellDocument(response, version)) return response;
  }
  return null;
}

async function caseManagerNavigation(event) {
  // Top-level legacy Home Screen launches enter the shared tab host. Iframes
  // keep the case shell, so the redirect cannot recurse inside a case tab.
  if (event.request.destination === 'document' && await findVerifiedHome()) {
    return Response.redirect(new URL('/?workspace=cases', location.origin).href, 302);
  }
  const cached = await findVerifiedShell();
  // A Windows source update can change the JS revision without changing the
  // offline shell version. The first case tab must use the running local build.
  const localWindowsFrame = event.request.destination === 'iframe'
    && ['127.0.0.1', 'localhost', '[::1]'].includes(location.hostname)
    && /^win/i.test(self.navigator?.userAgentData?.platform || self.navigator?.platform || '');
  if (cached && !localWindowsFrame) {
    event.waitUntil(refreshCurrentShell().catch(() => undefined));
    return cached;
  }
  try {
    const response = await fetchWithTimeout(new Request(SHELL_URL, {
      cache: 'no-store', credentials: 'same-origin', headers: { Accept: 'text/html' },
    }), cached ? 500 : 1500);
    assertValidShellResponse(SHELL_URL, response);
    const copy = response.clone();
    event.waitUntil(caches.open(CACHE_NAME).then(cache => cache.put(SHELL_URL, copy)).catch(() => undefined));
    return response;
  } catch (_) {
    return cached || offlineFallback();
  }
}

async function findVerifiedShell() {
  const keys = await caches.keys();
  const candidates = [CACHE_NAME, ...keys
    .filter(key => key.startsWith(CACHE_PREFIX) && key !== CACHE_NAME && !key.includes('-staging-'))
    .sort((a, b) => Number(b.slice(CACHE_PREFIX.length)) - Number(a.slice(CACHE_PREFIX.length)))];
  for (const key of candidates) {
    const cache = await caches.open(key);
    const ready = await cache.match(`/__apex_shell_ready__/${key.slice(CACHE_PREFIX.length)}`);
    if (!ready) continue;
    const response = await cache.match(SHELL_URL);
    if (response && isValidShellDocument(response, key.slice(CACHE_PREFIX.length))) return response;
  }
  return null;
}

async function refreshCurrentShell() {
  const response = await fetchWithTimeout(new Request(SHELL_URL, {
    cache: 'no-store', credentials: 'same-origin', headers: { Accept: 'text/html' },
  }), 1500);
  assertValidShellResponse(SHELL_URL, response);
  const cache = await caches.open(CACHE_NAME);
  await cache.put(SHELL_URL, response.clone());
}

async function shellResource(request) {
  const keys = await caches.keys();
  const candidates = [CACHE_NAME, ...keys
    .filter(key => key.startsWith(CACHE_PREFIX) && key !== CACHE_NAME && !key.includes('-staging-'))
    .sort((a, b) => Number(b.slice(CACHE_PREFIX.length)) - Number(a.slice(CACHE_PREFIX.length)))];
  for (const key of candidates) {
    const cache = await caches.open(key);
    const ready = await cache.match(`/__apex_shell_ready__/${key.slice(CACHE_PREFIX.length)}`);
    if (!ready) continue;
    const cached = await cache.match(request);
    if (cached) return cached;
  }
  const response = await fetch(request);
  assertValidShellResponse(request.url, response);
  const cache = await caches.open(CACHE_NAME);
  await cache.put(request, response.clone());
  return response;
}

function assertValidShellResponse(path, response) {
  if (!response || !response.ok) throw new Error(`invalid shell status: ${path}`);
  const contentType = (response.headers.get('content-type') || '').toLowerCase();
  const url = new URL(path, location.origin);
  if (url.pathname === SHELL_URL) {
    if (!contentType.includes('text/html') || response.headers.get('x-apex-shell-version') !== SHELL_VERSION) {
      throw new Error('unverified application shell');
    }
    return;
  }
  if (url.pathname.endsWith('.css') && !contentType.includes('text/css')) throw new Error(`invalid CSS: ${path}`);
  if (url.pathname.endsWith('.js') && !/(javascript|ecmascript)/.test(contentType)) throw new Error(`invalid JavaScript: ${path}`);
  if (url.pathname.endsWith('.json') && !contentType.includes('json')) throw new Error(`invalid JSON: ${path}`);
  if (url.pathname.includes('manifest') && !/(json|manifest)/.test(contentType)) throw new Error(`invalid manifest: ${path}`);
}

function isValidShellDocument(response, expectedVersion = SHELL_VERSION) {
  return response.ok
    && (response.headers.get('content-type') || '').toLowerCase().includes('text/html')
    && response.headers.get('x-apex-shell-version') === expectedVersion;
}

function offlineFallback() {
  return new Response(
    '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>案件管理</title><link rel="stylesheet" href="/static/apex-design-tokens.css?v=4069aedb52d7d507"><script src="/static/color-theme.js?v=10" defer></script><body style="margin:0;min-height:100vh;display:grid;place-items:center;padding:24px;box-sizing:border-box;background:#f6f7f9;color:#172033;font-family:-apple-system,BlinkMacSystemFont,sans-serif"><main style="max-width:420px;padding:24px;border:1px solid #d8dde7;border-radius:18px;background:#fff;text-align:center"><h1 style="font-size:19px">离线应用尚未准备完成</h1><p style="color:#667085;line-height:1.65">请连接 Tailscale 并启动桌面端服务器，联网登录并打开一次 Stella 后即可离线使用主页与案件管理。</p><button onclick="location.reload()" style="min-height:42px;padding:0 18px;border:0;border-radius:10px;background:var(--kb-theme-primary,#34343a);color:#fff;font-weight:650">重试连接</button></main></body></html>',
    { status: 200, headers: { 'Content-Type': 'text/html; charset=utf-8', 'X-APEX-Offline-Fallback': '1' } }
  );
}

async function imageFirst(request) {
  const cache = await caches.open(ARTICLE_IMAGE_CACHE);
  const cached = await cache.match(request);
  if (cached) return cached;
  const response = await fetchWithTimeout(request, 2500);
  if (response && response.ok) await cache.put(request, response.clone());
  return response;
}

async function brandResource(request) {
  const cache = await caches.open(ARTICLE_IMAGE_CACHE);
  try {
    const response = await fetchWithTimeout(new Request(request, {cache:'no-store'}), 2500);
    if (!response.ok || !(response.headers.get('content-type') || '').includes('image/')) throw new Error('invalid brand image');
    await cache.put(request, response.clone());
    return response;
  } catch (error) {
    const cached = await cache.match(request);
    if (cached) return cached;
    return shellResource(request);
  }
}

function fetchWithTimeout(request, timeoutMs) {
  if (!timeoutMs || typeof AbortController === 'undefined') return fetch(request);
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  return fetch(request, { signal: controller.signal }).finally(() => clearTimeout(timer));
}
