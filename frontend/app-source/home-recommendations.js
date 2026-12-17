
/* ─────────────────────────────────────────────
   今日推荐
───────────────────────────────────────────── */
const HOME_RECOMMEND_VISIBLE_KEY = 'legal_kb_home_recommend_visible';
let homeRecommendationRequest = null;
let homeRecommendationRefresh = 0;
let homeRecommendationItems = [];
let homeRecommendationExcludedIds = new Set();
let homeRecommendationSessionVisible;

function isHomeRecommendationsVisible() {
  if (homeRecommendationSessionVisible !== undefined) return homeRecommendationSessionVisible;
  try {
    return localStorage.getItem(HOME_RECOMMEND_VISIBLE_KEY) === '1';
  } catch (e) {
    return false;
  }
}

function isMobileHomeLayout() {
  return window.matchMedia?.('(max-width: 760px)').matches === true;
}

function applyHomeOfflineLayout() {
  const mobileOffline = serverConnectionOnline === false && isMobileHomeLayout();
  const mainPage = $('tab-page-main');
  if (mainPage) mainPage.classList.toggle('home-offline-mode', mobileOffline);
  document.querySelectorAll('#tab-page-main .kb-home-hero, #tab-page-main .kb-home-overview').forEach(card => {
    card.hidden = mobileOffline;
  });
  const recommendationPanel = $('home-recommend-panel');
  if (recommendationPanel) recommendationPanel.hidden = mobileOffline;
  document.querySelectorAll('#tab-page-main #home-recommend-toggle, #tab-page-main [onclick="openRecommendationsTab()"]')
    .forEach(control => { control.disabled = mobileOffline; });
  if (!mobileOffline) applyHomeRecommendationVisibility();
  else updateHomeRecommendationOffset();
}

function applyHomeRecommendationVisibility() {
  const visible = isHomeRecommendationsVisible();
  const panel = $('home-recommend-panel');
  const btn = $('home-recommend-toggle');
  if (panel) panel.style.display = visible ? '' : 'none';
  if (btn) {
    btn.textContent = visible ? '收起今日推荐' : '展开今日推荐';
    btn.setAttribute('aria-expanded', String(visible));
  }
  updateHomeRecommendationOffset();
  if (visible && !panel?.hidden && !homeRecommendationItems.length) loadHomeRecommendations(0);
}

function updateHomeRecommendationOffset() {
  const mainPage = $('tab-page-main');
  const panel = $('home-recommend-panel');
  if (!mainPage) return;
  const visible = panel && !panel.hidden && panel.style.display !== 'none';
  const height = visible ? Math.ceil(panel.getBoundingClientRect().height) : 0;
  mainPage.style.setProperty('--home-recommend-offset', `${height}px`);
}

function toggleHomeRecommendations() {
  const nextVisible = !isHomeRecommendationsVisible();
  try {
    localStorage.setItem(HOME_RECOMMEND_VISIBLE_KEY, nextVisible ? '1' : '0');
    homeRecommendationSessionVisible = undefined;
  } catch (e) {
    homeRecommendationSessionVisible = nextVisible;
  }
  applyHomeRecommendationVisibility();
}

async function recordRecommendationFeedback(articleId, action, extra = {}) {
  try {
    await apiFetch('/api/recommendations/feedback', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        article_id: articleId,
        action,
        context: 'home',
        extra
      })
    });
  } catch (e) {
    console.warn('recommendation feedback failed', e);
  }
}

async function loadHomeRecommendations(refreshDelta = 0) {
  if (homeRecommendationRequest) {
    if (!refreshDelta) return homeRecommendationRequest;
    await homeRecommendationRequest;
  }
  const pending = loadHomeRecommendationsOnce(refreshDelta);
  homeRecommendationRequest = pending;
  try { return await pending; }
  finally { if (homeRecommendationRequest === pending) homeRecommendationRequest = null; }
}

async function loadHomeRecommendationsOnce(refreshDelta = 0) {
  if (!isHomeRecommendationsVisible() || $('home-recommend-panel')?.hidden) {
    homeRecommendationItems = [];
    return;
  }
  const list = $('home-recommend-list');
  const subtitle = $('home-recommend-subtitle');
  if (!list) return;
  if (refreshDelta) {
    homeRecommendationItems.slice(0, 3).forEach(item => homeRecommendationExcludedIds.add(item.id));
    homeRecommendationRefresh += 1;
  }
  list.innerHTML = '<div class="recommend-loading">正在挑选今日推荐...</div>';
  try {
    const params = new URLSearchParams({
      limit: '12',
      refresh: String(homeRecommendationRefresh),
    });
    if (homeRecommendationExcludedIds.size) {
      params.set('exclude_ids', [...homeRecommendationExcludedIds].join(','));
    }
    const data = await apiFetch(`/api/recommendations/today?${params}`);
    homeRecommendationItems = data.items || [];
    if (refreshDelta && homeRecommendationItems.length < 3) {
      homeRecommendationExcludedIds.clear();
      return loadHomeRecommendationsOnce(0);
    }
    if (subtitle) subtitle.textContent = `${data.date || ''} · 精选 ${Math.min(3, homeRecommendationItems.length)} 篇`;
    renderHomeRecommendations();
  } catch (e) {
    list.innerHTML = `<div class="recommend-error">今日推荐加载失败：${escapeHtml(e.message)}</div>`;
    requestAnimationFrame(updateHomeRecommendationOffset);
  }
}

function renderHomeRecommendations() {
  const list = $('home-recommend-list');
  if (!list) return;
  const visibleItems = homeRecommendationItems.slice(0, 3);
  if (!visibleItems.length) {
    list.innerHTML = '<div class="recommend-empty">暂时没有可推荐内容</div>';
    requestAnimationFrame(updateHomeRecommendationOffset);
    return;
  }
  list.innerHTML = visibleItems.map(item => renderHomeRecommendationCard(item)).join('');
  requestAnimationFrame(updateHomeRecommendationOffset);
}

function renderHomeRecommendationCard(item) {
  const domains = (item.domains || []).slice(0, 2).map(d => `<span>${escapeHtml(d)}</span>`).join('');
  const status = getArticleStatus(item.id);
  return `
    <article class="home-recommend-card" data-recommend-id="${item.id}">
      <div class="home-recommend-main" onclick="openHomeRecommendation(${item.id})">
        <div class="home-recommend-title">${escapeHtml(item.title || '未命名文章')}</div>
        <div class="home-recommend-reason">${escapeHtml(item.reason || '适合今日回看')}</div>
        <div class="home-recommend-summary">${escapeHtml(truncate(item.summary || '暂无摘要', 92))}</div>
        <div class="home-recommend-meta">
          ${domains}
          <span>${escapeHtml(item.source_label || '知识库')}</span>
          <span>${escapeHtml(item.reading_load || '中等')}</span>
          <span>${escapeHtml(getStatusLabel(status))}</span>
        </div>
      </div>
      <div class="home-recommend-card-actions">
        <button onclick="event.stopPropagation(); markHomeRecommendation(${item.id}, 'reading')">待读</button>
        <button onclick="event.stopPropagation(); skipHomeRecommendation(${item.id})">换一篇</button>
      </div>
    </article>
  `;
}

function openHomeRecommendation(articleId) {
  const item = homeRecommendationItems.find(x => x.id === articleId);
  if (item) {
    recordRecentArticle(item);
    recordRecommendationFeedback(articleId, 'opened', { title: item.title || '' });
  }
  openArticleInTab(articleId, item ? item.title : '文章详情');
}

async function markHomeRecommendation(articleId, status) {
  setArticleStatus(articleId, status);
  await recordRecommendationFeedback(articleId, status === 'done' ? 'done' : 'read');
  renderHomeRecommendations();
}

async function skipHomeRecommendation(articleId) {
  await recordRecommendationFeedback(articleId, 'skipped');
  homeRecommendationItems = homeRecommendationItems.filter(item => item.id !== articleId);
  if (homeRecommendationItems.length < 3) {
    homeRecommendationRefresh += 1;
    await loadHomeRecommendations(0);
  } else {
    renderHomeRecommendations();
  }
}
