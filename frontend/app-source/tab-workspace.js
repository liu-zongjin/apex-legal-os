/* ─────────────────────────────────────────────
   状态管理
───────────────────────────────────────────── */
/* 侧栏统一 SVG 图标（替换侧栏内的非 SVG 图标字符） */
const SIDEBAR_ICONS = {
  dragHandle: `<svg width="16" height="16" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><circle cx="6" cy="4" r="1.05"/><circle cx="10" cy="4" r="1.05"/><circle cx="6" cy="8" r="1.05"/><circle cx="10" cy="8" r="1.05"/><circle cx="6" cy="12" r="1.05"/><circle cx="10" cy="12" r="1.05"/></svg>`,
  tag: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M2 7.2V3.4A1.4 1.4 0 0 1 3.4 2h3.8c.37 0 .72.15.98.4l5.4 5.4a1.4 1.4 0 0 1 0 1.98l-4.8 4.8a1.4 1.4 0 0 1-1.98 0l-5.4-5.4A1.4 1.4 0 0 1 2 7.2z" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/><circle cx="5.4" cy="5.4" r="1" fill="currentColor"/></svg>`,
  user: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true"><circle cx="8" cy="5.5" r="2.6" stroke="currentColor" stroke-width="1.3"/><path d="M3 13.2c.6-2.4 2.6-3.7 5-3.7s4.4 1.3 5 3.7" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/></svg>`,
  refresh: `<svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M13 8a5 5 0 1 1-1.5-3.5" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/><path d="M13 3v2.6h-2.6" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>`
};

const state = {
  view: 'all',          // all | url | file | laws | pending-domains
  lawBranch: null,
  domain: null,         // 当前选中的领域
  subcategoryId: null,
  author: null,         // 当前选中的作者
  customTag: null,       // 当前选中的三级标签
  currentTagGroupId: null, // 当前选中的分类目录 ID（用于标签组置顶）
  customCategory: null,  // 当前选中的二级目录 id
  customCategoryTags: null, // 当前二级目录下的标签名数组（用于筛选文章）
  q: '',                // 搜索词
  fuzzy: true,
  page: 1,
  pageSize: 10,
  total: 0,
  searchTimer: null,
  articles: [],         // 文章列表缓存
  selectedArticleIds: new Set(), // 首页批量选择
  currentArticle: null,  // 当前文章对象
  noteSelectedText: '', // 当前选中的文本用于添加笔记
  noteSelectionAnchor: null, // 旧版详情弹窗中当前选区的精确定位锚点
  noteSelectedTextsByTab: new Map(), // 每个文章标签页独立保存选中文字
  noteSelectionAnchorsByTab: new Map(), // 标签页各自的选区锚点，避免跨文章串位
  bodyCache: new Map(), // 正文渲染缓存

  sortMode: 'time',     // time=按上传时间 | custom=自定义拖拽排序
  darkMode: false,      // 主题模式: false=白天, true=黑夜
  articleDensity: 'standard', // 文章列表密度：compact | standard | comfortable
  searchScope: 'all', // 搜索范围：all/title/summary/content/tags/notes
  noteInputChanged: false, // 笔记输入框是否有未保存的内容
  summaryInputChanged: false, // 摘要输入框是否有未保存的内容
  tagsInputChanged: false, // 标签输入框是否有未保存的内容
  pendingScrollOffset: null, // 打开文章后需要定位到的正文字符偏移量
  pendingCitationQuote: null, // AI 引用跳转时用于精确定位并高亮整段原文
  pendingHighlight: null,    // 打开文章后需要自动高亮并定位的关键词（来自AI引用摘要）
  activeSavedViewId: null,
  activeSavedViewName: null,
};

/* ─────────────────────────────────────────────
   轻量排序动效
   只使用一次 requestAnimationFrame 和一个短时清理定时器，不创建克隆节点，
   也不在拖动过程中持续触发重渲染，避免拖动结束时出现“回到原位”的视觉误判。
───────────────────────────────────────────── */
const APEX_REORDER_MOTION_MS = 180;
const apexReorderAnimationCleanups = new WeakMap();
const apexReorderCommitTimers = new WeakMap();

function captureApexReorderRects(container, selector = ':scope > *') {
  if (!container) return new Map();
  return new Map(Array.from(container.querySelectorAll(selector)).map(element => [element, element.getBoundingClientRect()]));
}

function animateApexReorder(container, beforeRects, { skip = null, duration = APEX_REORDER_MOTION_MS } = {}) {
  if (!container || !beforeRects?.size) return;
  apexReorderAnimationCleanups.get(container)?.();

  const moved = [];
  beforeRects.forEach((before, element) => {
    if (element === skip || !element.isConnected || !container.contains(element)) return;
    const after = element.getBoundingClientRect();
    const dx = before.left - after.left;
    const dy = before.top - after.top;
    if (Math.abs(dx) < 0.5 && Math.abs(dy) < 0.5) return;
    element.style.setProperty('--apex-reorder-dx', `${dx}px`);
    element.style.setProperty('--apex-reorder-dy', `${dy}px`);
    element.classList.add('apex-reorder-flip');
    moved.push(element);
  });
  if (!moved.length) return;

  let frameId = 0;
  let cleanupTimer = 0;
  const cleanup = () => {
    if (frameId) cancelAnimationFrame(frameId);
    if (cleanupTimer) clearTimeout(cleanupTimer);
    moved.forEach(element => {
      element.classList.remove('apex-reorder-flip');
      element.style.removeProperty('--apex-reorder-dx');
      element.style.removeProperty('--apex-reorder-dy');
    });
    if (apexReorderAnimationCleanups.get(container) === cleanup) apexReorderAnimationCleanups.delete(container);
  };
  apexReorderAnimationCleanups.set(container, cleanup);
  frameId = requestAnimationFrame(() => {
    moved.forEach(element => {
      element.style.setProperty('--apex-reorder-dx', '0px');
      element.style.setProperty('--apex-reorder-dy', '0px');
    });
    cleanupTimer = window.setTimeout(cleanup, duration + 40);
  });
}

function markApexReorderCommitted(element) {
  if (!element) return;
  const previousTimer = apexReorderCommitTimers.get(element);
  if (previousTimer) clearTimeout(previousTimer);
  element.classList.add('apex-reorder-committed');
  const timer = window.setTimeout(() => {
    element.classList.remove('apex-reorder-committed');
    apexReorderCommitTimers.delete(element);
  }, APEX_REORDER_MOTION_MS + 80);
  apexReorderCommitTimers.set(element, timer);
}

/* ─────────────────────────────────────────────
   标签栏状态管理
───────────────────────────────────────────── */
let tabState = {
  tabs: [],          // [{ id, type, title, data, icon }]
  activeTabId: 'main',
  tabCounter: 0,     // 用于生成唯一 tab id
};

let latestTabViewTimestamp = 0;

// 下载中心记录保存在本机浏览器中，供不同 APEX 功能页统一展示。
function recordApexDownload(name, category = 'export', source = 'Stella') { window.ApexDownloads?.record(name, category, source); }

function markTabAsRecentlyViewed(tab) {
  if (!tab) return;
  // 确保连续快速切换时也能得到稳定的先后顺序。
  latestTabViewTimestamp = Math.max(Date.now(), latestTabViewTimestamp + 1);
  tab.lastViewedAt = latestTabViewTimestamp;
}

function sortTabsByRecentView(tabs) {
  return [...tabs].sort((left, right) => Number(right.lastViewedAt || 0) - Number(left.lastViewedAt || 0));
}

// 主页的滚动发生在 tab-content-area 上。切到文章页后主页会被 display:none，
// 浏览器因此会把该容器的 scrollTop 压回 0；单独保存它，返回主页时再恢复。
let mainTabScrollTop = 0;
let mainTabScrollRestoreFrame = null;
let mainTabScrollRestoreTimer = null;

// 从设置页进入的管理页面：关闭后应回到设置页（管理分类），而不是回到主页。
let settingsReturnTabType = null;          // 与之匹配的标签类型（AI API 管理 / MCP 服务管理）
let settingsStorageReturnPending = false;  // 储存管理弹窗由设置页打开
let settingsOfflineCacheReturnPending = false; // 离线缓存管理由设置页打开

// 记录从 AI“回答依据”进入文章的临时返回路径；不持久化，避免刷新后误恢复旧问答。
const askCitationReturnByTabId = new Map();

// 标签类型枚举
const TAB_TYPES = {
  MAIN: 'main',              // 主页（知识库列表）
  ARTICLE: 'article',         // 文章详情
  FADA_WANG: 'fada_wang',    // 法答网
  INTEREST_CALC: 'interest_calc', // 利息计算器
  SUOHAN: 'suohan',          // 所函生成器
  POWER_ATTORNEY: 'power_attorney', // 授权委托书生成器
  REP_IDENTITY_CERT: 'rep_identity_cert', // 法定代表人证明书
  DOCUMENT_BUNDLE: 'document_bundle', // 文书合集生成器
  BUSINESS_APPROVAL: 'business_approval', // 业务审批表生成器
  QUICK_APPROVAL: 'quick_approval', // 快速报批
  CASE_STATS: 'case_stats',
  KB_STATS: 'kb_stats',      // 知识库可视化统计
  KNOWLEDGE_EXPAND: 'knowledge_expand', // 探索
  MY_NOTES: 'my_notes', // 我的笔记
  LEGAL_KNOWLEDGE: 'legal_knowledge', // 法律知识中心
  RECOMMENDATIONS: 'recommendations', // 今日推荐
  RESEARCH_PROJECTS: 'research_projects', // 案件研究
  CASE_MANAGER: 'case_manager', // 案件管理
  COURT_DIRECTORY: 'court_directory', // 法院通讯录
  COURT_ONLINE: 'court_online', // 一张网
  AUTOMATED_FILING: 'automated_filing', // 自动化立案
  MINGSI_MEETING: 'mingsi_meeting', // 明思会议室预定
  CASE_FILES: 'case_files',    // 案件本地文件
  CASE_WORKFLOWS: 'case_workflows', // 办案工作台
  CASE_ARCHIVE: 'case_archive', // 案卷归档工作台
  CASE_AI: 'case_ai',        // 全部案件数据库问答工作区
  AI_ASK: 'ai_ask',          // AI增强工作区
  AI_API_MANAGER: 'ai_api_manager', // AI API 管理
  SEARCH_API_MANAGER: 'search_api_manager', // 搜索引擎 API
  OCR_SETTINGS: 'ocr_settings', // OCR 配置与测试
  MCP_MANAGER: 'mcp_manager', // MCP 服务管理
  SKILL_MANAGER: 'skill_manager', // Skill 管理
  WORKBUDDY_MANAGER: 'workbuddy_manager', // AI 扩展任务中心
  DOCUMENT_EDITOR: 'document_editor', // 仅在当前窗口保留的文稿
  RECORDING: 'recording',     // 会议录音 · 实时转写
  EMAIL: 'email',             // 统一电子邮箱入口
  QQ_MAIL: 'qq_mail',        // QQ 邮箱邮件管理
  QQ_EXMAIL: 'qq_exmail',    // 腾讯企业邮箱邮件管理
  NETEASE_EXMAIL: 'netease_exmail', // 网易企业邮箱邮件管理
  INVOICE_CENTER: 'invoice_center', // 发票中心
  COURT_DOWNLOADS: 'court_downloads',
  DOWNLOAD_CENTER: 'download_center', // 下载中心
  SCANNER_INBOX: 'scanner_inbox', // 局域网扫描收件箱
  TEAM_EXPENSES: 'team_expenses', // 团队费用管理
  USER_MANUAL: 'user_manual', // 使用说明书（关于我）
  PERSONAL_CENTER: 'personal_center', // 个人中心（家庭存款与家庭收入）
  EXTERNAL: 'external',       // 外部链接
};

const SMART_HIBERNATION_KEY = 'legal_kb_smart_hibernation_enabled';
const SMART_HIBERNATION_IDLE_MS = 10 * 60 * 1000;
const SMART_HIBERNATION_MAX_RESIDENT = 3;
// Start with read-only, easily reconstructed pages. Stateful editors, case
// workspaces, recordings, uploads and browser automation deliberately remain
// resident until they implement the versioned snapshot handshake.
const HIBERNATION_ELIGIBLE_TAB_TYPES = new Set([
  TAB_TYPES.KB_STATS,
  TAB_TYPES.CASE_STATS,
  TAB_TYPES.RECOMMENDATIONS,
  TAB_TYPES.DOWNLOAD_CENTER,
  TAB_TYPES.COURT_DOWNLOADS,
  TAB_TYPES.USER_MANUAL,
]);
const hibernatedTabState = new Map();
let smartHibernationTimer = null;

function smartHibernationEnabled() {
  try { return localStorage.getItem(SMART_HIBERNATION_KEY) !== 'false'; }
  catch (_) { return true; }
}

function syncSmartHibernationSetting() {
  const button = document.getElementById('smart-hibernation-switch');
  if (!button) return;
  const enabled = smartHibernationEnabled();
  button.setAttribute('aria-checked', enabled ? 'true' : 'false');
  const description = document.getElementById('smart-hibernation-desc');
  if (description) description.textContent = enabled
    ? '长时间未使用的低风险页面会自动释放资源，返回时恢复原位置'
    : '所有已打开页面都会持续保留在内存中';
}

function toggleSmartPageHibernation() {
  const enabled = !smartHibernationEnabled();
  try { localStorage.setItem(SMART_HIBERNATION_KEY, enabled ? 'true' : 'false'); } catch (_) {}
  syncSmartHibernationSetting();
  if (!enabled) {
    // Respect the user's explicit preference immediately. Restoration uses the
    // same page factory as an ordinary tab open, so no separate UI path exists.
    [...hibernatedTabState.keys()].forEach(tabId => restoreHibernatedTab(tabId));
  } else {
    enforceSmartHibernation();
  }
}

function hibernateTab(tab) {
  if (!tab || tab.id === tabState.activeTabId || !HIBERNATION_ELIGIBLE_TAB_TYPES.has(tab.type)) return false;
  const page = document.getElementById(tab.id);
  const frame = page?.querySelector('iframe');
  if (!page || !frame) return false;
  let scrollTop = 0;
  try {
    const doc = frame.contentDocument;
    scrollTop = Number(doc?.scrollingElement?.scrollTop || doc?.documentElement?.scrollTop || 0);
  } catch (_) { /* Same-origin pages normally expose scroll state; zero is safe. */ }
  hibernatedTabState.set(tab.id, { scrollTop, hibernatedAt: Date.now() });
  page.remove();
  return true;
}

function restoreHibernatedTab(tabId) {
  const state = hibernatedTabState.get(tabId);
  if (!state) return false;
  const tab = tabState.tabs.find(item => item.id === tabId);
  if (!tab) {
    hibernatedTabState.delete(tabId);
    return false;
  }
  document.getElementById(tabId)?.remove();
  createTabPage(tab);
  const frame = document.getElementById(tabId)?.querySelector('iframe');
  if (frame && state.scrollTop > 0) {
    frame.addEventListener('load', () => {
      try { frame.contentDocument.scrollingElement.scrollTop = state.scrollTop; } catch (_) {}
    }, { once: true });
  }
  hibernatedTabState.delete(tabId);
  return true;
}

function enforceSmartHibernation() {
  if (!smartHibernationEnabled() || document.hidden) return;
  const now = Date.now();
  const residents = sortTabsByRecentView(tabState.tabs.filter(tab =>
    tab.id !== tabState.activeTabId &&
    HIBERNATION_ELIGIBLE_TAB_TYPES.has(tab.type) &&
    document.getElementById(tab.id)
  ));
  residents.forEach((tab, index) => {
    const idle = now - Number(tab.lastViewedAt || 0);
    const overResidentLimit = index >= Math.max(0, SMART_HIBERNATION_MAX_RESIDENT - 1);
    if (idle >= SMART_HIBERNATION_IDLE_MS || overResidentLimit) hibernateTab(tab);
  });
}

function startSmartHibernationMonitor() {
  if (smartHibernationTimer) return;
  smartHibernationTimer = window.setInterval(enforceSmartHibernation, 60 * 1000);
  syncSmartHibernationSetting();
}

// 设置中心打开的独立页面统一收纳到“设置”标签组与总览分类中。
// 后续新增设置页时只需在这里登记，即可同步进入两处导航。
const SETTINGS_TAB_TYPES = new Set([
  TAB_TYPES.AI_API_MANAGER,
  TAB_TYPES.SEARCH_API_MANAGER,
  TAB_TYPES.OCR_SETTINGS,
  TAB_TYPES.MCP_MANAGER,
  TAB_TYPES.SKILL_MANAGER,
  TAB_TYPES.USER_MANUAL,
]);

// 笔记与法律知识中心归为一组，后者允许按具体法律结论同时打开多个实例。
// 该集合同时驱动顶部标签组和“已打开页面”总览分类，避免与效率工具混组。
const KNOWLEDGE_CENTER_TAB_TYPES = new Set([
  TAB_TYPES.LEGAL_KNOWLEDGE,
  TAB_TYPES.MY_NOTES,
]);

// 一张网页面及卷宗下载进度共用标签组与全览分类。
const COURT_ONLINE_TAB_TYPES = new Set([
  TAB_TYPES.COURT_ONLINE,
  TAB_TYPES.COURT_DOWNLOADS,
]);

// 案件管理和案件中台共用顶部标签组与总览分类。
const CASE_SYSTEM_LABEL = '案件系统';
const CASE_SYSTEM_TAB_TYPES = new Set([
  TAB_TYPES.CASE_MANAGER,
  TAB_TYPES.CASE_WORKFLOWS,
]);

// 已打开的效率工具页面统一收纳到顶部“效率中心”标签组下拉菜单中。
// 后续新增效率工具页时只需在这里登记，即可同步进入标签组与总览分类。
const TOOL_TAB_TYPES = new Set([
  TAB_TYPES.WORKBUDDY_MANAGER,
  TAB_TYPES.DOCUMENT_EDITOR,
  TAB_TYPES.FADA_WANG,
  TAB_TYPES.INTEREST_CALC,
  TAB_TYPES.SUOHAN,
  TAB_TYPES.POWER_ATTORNEY,
  TAB_TYPES.REP_IDENTITY_CERT,
  TAB_TYPES.DOCUMENT_BUNDLE,
  TAB_TYPES.BUSINESS_APPROVAL,
  TAB_TYPES.QUICK_APPROVAL,
  TAB_TYPES.KB_STATS,
  TAB_TYPES.CASE_STATS,
  TAB_TYPES.KNOWLEDGE_EXPAND,
  TAB_TYPES.RECOMMENDATIONS,
  TAB_TYPES.AI_ASK,
  TAB_TYPES.CASE_AI,
  TAB_TYPES.RECORDING,
  TAB_TYPES.EMAIL,
  TAB_TYPES.QQ_MAIL,
  TAB_TYPES.QQ_EXMAIL,
  TAB_TYPES.NETEASE_EXMAIL,
  TAB_TYPES.INVOICE_CENTER,
  TAB_TYPES.DOWNLOAD_CENTER,
  TAB_TYPES.SCANNER_INBOX,
  TAB_TYPES.TEAM_EXPENSES,
  TAB_TYPES.COURT_DIRECTORY,
  TAB_TYPES.MINGSI_MEETING,
  TAB_TYPES.AUTOMATED_FILING,
  TAB_TYPES.CASE_ARCHIVE,
  TAB_TYPES.PERSONAL_CENTER,
  TAB_TYPES.EXTERNAL,
]);

// 顶部导航“效率中心”标签组图标（工具箱样式）
const TOOLS_GROUP_ICON = '<svg width="12" height="12" viewBox="0 0 14 14" fill="none"><rect x="1.5" y="4.5" width="11" height="8" rx="1.5" stroke="currentColor" stroke-width="1.2"/><path d="M5 4.5V3.2a1 1 0 011-1h2a1 1 0 011 1v1.3" stroke="currentColor" stroke-width="1.2"/><path d="M1.5 8h11" stroke="currentColor" stroke-width="1.1"/></svg>';

// 标签页图标 SVG
const TAB_ICONS = {
  [TAB_TYPES.MAIN]: '<svg width="12" height="12" viewBox="0 0 14 14"><path d="M2 6L7 2l5 4v6a1 1 0 01-1 1H3a1 1 0 01-1-1V6z" stroke="currentColor" stroke-width="1.2" fill="none"/><path d="M5 13V8h4v5" stroke="currentColor" stroke-width="1.2"/></svg>',
  [TAB_TYPES.ARTICLE]: '<svg width="12" height="12" viewBox="0 0 14 14"><path d="M3 1.5h5l3 3v8a1 1 0 01-1 1H3a1 1 0 01-1-1v-10a1 1 0 011-1z" stroke="currentColor" stroke-width="1.2" fill="none"/><path d="M8 1.5V4.5h2.5" stroke="currentColor" stroke-width="1.2"/></svg>',
  [TAB_TYPES.FADA_WANG]: '<svg width="12" height="12" viewBox="0 0 14 14"><path d="M7 1L8.5 5H13L9.25 7.25L10.75 11.5L7 9.25L3.25 11.5L4.75 7.25L1 5H5.5Z" stroke="currentColor" stroke-width="1.2" fill="none"/></svg>',
  [TAB_TYPES.INTEREST_CALC]: '<svg width="12" height="12" viewBox="0 0 14 14"><rect x="2" y="2" width="10" height="10" rx="1.5" stroke="currentColor" stroke-width="1.2" fill="none"/><path d="M4.5 7h5M7 4.5v5" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/></svg>',
  [TAB_TYPES.SUOHAN]: '<svg width="12" height="12" viewBox="0 0 14 14"><path d="M2.5 1.5h6l2.5 2.5v8a1 1 0 01-1 1h-7.5a1 1 0 01-1-1V2.5a1 1 0 011-1z" stroke="currentColor" stroke-width="1.2" fill="none"/><path d="M8.5 1.5v2.5H11" stroke="currentColor" stroke-width="1.2"/><path d="M4 5h6M4 7.5h6M4 10h4" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/></svg>',
  [TAB_TYPES.POWER_ATTORNEY]: '<svg width="12" height="12" viewBox="0 0 14 14"><path d="M7 1.5L8.5 5H12L9.25 7.25L10.5 11L7 9L3.5 11L4.75 7.25L2 5H5.5Z" stroke="currentColor" stroke-width="1.2" fill="none"/><path d="M3 10h8v2.5H3z" stroke="currentColor" stroke-width="1.2"/></svg>',
   [TAB_TYPES.REP_IDENTITY_CERT]: ['<svg width="12" height="12" viewBox="0 0 14 14"><circle cx="7" cy="5" r="2.5" stroke="currentColor" stroke-width="1.2" fill="none"/><path d="M2.5 13c0-2.5 2-4 4.5-4s4.5 1.5 4.5 4" stroke="currentColor" stroke-width="1.2"/></svg>', '<svg width="12" height="12" viewBox="0 0 14 14"><path d="M7 1.5L8.5 5H13L9.25 7.25L10.75 11.5L7 9.25L3.25 11.5L4.75 7.25L1 5H5.5Z" stroke="currentColor" stroke-width="1.2" fill="none"/><path d="M3 10h8v2.5H3z" stroke="currentColor" stroke-width="1.2" fill="none"/></svg>'],
  [TAB_TYPES.DOCUMENT_BUNDLE]: '<svg width="12" height="12" viewBox="0 0 14 14" fill="none"><path d="M3 1.5h5.5L11 4v8.5H3z" stroke="currentColor" stroke-width="1.2"/><path d="M8.5 1.5V4H11" stroke="currentColor" stroke-width="1.2"/><path d="M5 6.5h4M5 8.5h4M5 10.5h2.5" stroke="currentColor" stroke-width="1.1" stroke-linecap="round"/></svg>',
  [TAB_TYPES.QUICK_APPROVAL]: '<svg width="12" height="12" viewBox="0 0 14 14" fill="none"><path d="M3 1.5h5.5L11 4v8.5H3z" stroke="currentColor" stroke-width="1.2"/><path d="M8.5 1.5V4H11M5 7h4M5 9.2h2.3" stroke="currentColor" stroke-width="1.1" stroke-linecap="round"/><path d="M9.4 9.5l1.1 1.1 2-2.2" stroke="currentColor" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  [TAB_TYPES.KB_STATS]: '<svg width="12" height="12" viewBox="0 0 14 14"><rect x="1.5" y="8" width="3" height="5" rx="0.5" stroke="currentColor" stroke-width="1.2" fill="none"/><rect x="5.5" y="5" width="3" height="8" rx="0.5" stroke="currentColor" stroke-width="1.2" fill="none"/><rect x="9.5" y="2" width="3" height="11" rx="0.5" stroke="currentColor" stroke-width="1.2" fill="none"/></svg>',
  [TAB_TYPES.KNOWLEDGE_EXPAND]: '<svg width="12" height="12" viewBox="0 0 14 14"><circle cx="6" cy="6" r="4.5" stroke="currentColor" stroke-width="1.2" fill="none"/><path d="M9.5 9.5l3 3" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/><path d="M6 4v3l2 1" stroke="currentColor" stroke-width="1.1" stroke-linecap="round"/></svg>',
  [TAB_TYPES.MY_NOTES]: '<svg width="12" height="12" viewBox="0 0 14 14" fill="none" stroke="currentColor" stroke-linecap="round" stroke-width="1.2" aria-hidden="true"><rect x="2" y="1.5" width="10" height="11" rx="2"/><path d="M4.5 4.5h5m-5 2.5h5m-5 2.5h2.8"/></svg>',
  [TAB_TYPES.LEGAL_KNOWLEDGE]: '<svg width="12" height="12" viewBox="0 0 14 14"><path d="M2 2.5h4.3L7.5 4H12v7.5H2z" stroke="currentColor" stroke-width="1.2" fill="none"/><path d="M4 6.5h6M4 8.8h4" stroke="currentColor" stroke-width="1.1" stroke-linecap="round"/></svg>',
  [TAB_TYPES.RECOMMENDATIONS]: '<svg width="12" height="12" viewBox="0 0 14 14"><path d="M7 1.7l1.3 3 3.2.3-2.4 2 .7 3.2L7 8.5l-2.8 1.7L4.9 7 2.5 5l3.2-.3L7 1.7z" stroke="currentColor" stroke-width="1.2" fill="none" stroke-linejoin="round"/></svg>',
  [TAB_TYPES.RESEARCH_PROJECTS]: '<svg width="12" height="12" viewBox="0 0 14 14"><path d="M2 2.5h3.6l1 1.3H12v7.7H2z" stroke="currentColor" stroke-width="1.2" fill="none"/><path d="M4 6.5h6M4 8.8h4" stroke="currentColor" stroke-width="1.1" stroke-linecap="round"/></svg>',
  [TAB_TYPES.CASE_MANAGER]: '<svg width="12" height="12" viewBox="0 0 14 14"><path d="M2 3h10v9H2z" stroke="currentColor" stroke-width="1.2" fill="none"/><path d="M4 1.8h6V4H4zM4 6.2h6M4 8.6h4" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/></svg>',
  [TAB_TYPES.COURT_DIRECTORY]: '<svg width="12" height="12" viewBox="0 0 14 14" fill="none"><path d="M2 12h10M3 10.5h8M4 5.2h6M3 10.5V6.5h8v4" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/><path d="M2 5.2L7 1.8l5 3.4" stroke="currentColor" stroke-width="1.2" stroke-linejoin="round"/></svg>',
  [TAB_TYPES.COURT_ONLINE]: '<svg width="12" height="12" viewBox="0 0 14 14"><path d="M2 3h10v8.5H2z" stroke="currentColor" stroke-width="1.2" fill="none"/><path d="M4 1.7h6v2.2H4zM4.1 6.2h5.8M4.1 8.5h3.7" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/></svg>',
  [TAB_TYPES.AUTOMATED_FILING]: '<svg width="12" height="12" viewBox="0 0 14 14"><path d="M2 3h10v9H2zM4.5 1.6h5V3H4.5zM4.2 6h5.6M4.2 8.4h4" stroke="currentColor" stroke-width="1.2" fill="none" stroke-linecap="round"/><path d="M10.5 10l1.8 1.8" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/></svg>',
  [TAB_TYPES.MINGSI_MEETING]: '<svg width="12" height="12" viewBox="0 0 14 14"><rect x="2" y="3" width="10" height="9" rx="1.3" stroke="currentColor" stroke-width="1.2" fill="none"/><path d="M4.5 1.7v2.6M9.5 1.7v2.6M2 6h10M4.5 8.5h2M4.5 10.3h4.8" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/></svg>',
  [TAB_TYPES.CASE_FILES]: '<svg width="12" height="12" viewBox="0 0 14 14"><path d="M1.5 4.2h4.2l1.2 1.4h5.6v6.8h-11z" stroke="currentColor" stroke-width="1.2" fill="none"/><path d="M1.5 5.6h11" stroke="currentColor" stroke-width="1.1"/></svg>',
  [TAB_TYPES.CASE_WORKFLOWS]: '<svg width="12" height="12" viewBox="0 0 14 14" fill="none"><path d="M2 2h10v10H2zM4 5h6M4 7.5h6M4 10h4" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/></svg>',
  [TAB_TYPES.CASE_ARCHIVE]: '<svg width="12" height="12" viewBox="0 0 14 14" fill="none"><path d="M2 2h10v10H2zM4 5h6M4 7.5h6M4 10h4" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/></svg>',
  [TAB_TYPES.AI_ASK]: '<svg width="12" height="12" viewBox="0 0 14 14" fill="none"><path d="M11.4 1H2.6a1 1 0 00-1 1v6.4a1 1 0 001 1h2V11l2.4-2.6h4.4a1 1 0 001-1V2a1 1 0 00-1-1z" stroke="currentColor" stroke-width="1.2" stroke-linejoin="round"/><path d="M4.2 5.3h5.6M4.2 7.7h3.6" stroke="currentColor" stroke-width="1.1" stroke-linecap="round"/></svg>',
  [TAB_TYPES.CASE_AI]: '<svg width="12" height="12" viewBox="0 0 14 14" fill="none"><path d="M11.4 1H2.6a1 1 0 00-1 1v6.4a1 1 0 001 1h2V11l2.4-2.6h4.4a1 1 0 001-1V2a1 1 0 00-1-1z" stroke="currentColor" stroke-width="1.2" stroke-linejoin="round"/><path d="M4.2 5.3h5.6M4.2 7.7h3.6" stroke="currentColor" stroke-width="1.1" stroke-linecap="round"/></svg>',
  [TAB_TYPES.AI_API_MANAGER]: '<svg width="12" height="12" viewBox="0 0 14 14" fill="none"><rect x="1.5" y="2.5" width="11" height="9" rx="2" stroke="currentColor" stroke-width="1.2"/><path d="M4 7h6M5.2 4.8v4.4M8.8 4.8v4.4" stroke="currentColor" stroke-width="1.1" stroke-linecap="round"/></svg>',
  [TAB_TYPES.SEARCH_API_MANAGER]: '<svg width="12" height="12" viewBox="0 0 14 14" fill="none"><circle cx="6" cy="6" r="4" stroke="currentColor" stroke-width="1.2"/><path d="m9 9 3 3" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/></svg>',
  [TAB_TYPES.WORKBUDDY_MANAGER]: '<svg width="12" height="12" viewBox="0 0 14 14" fill="none"><path d="M5.5 8.5a2.5 2.5 0 0 0 3.5 0l1.7-1.7a2.5 2.5 0 0 0-3.5-3.5L6.2 4.4M8.5 5.5a2.5 2.5 0 0 0-3.5 0L3.3 7.2a2.5 2.5 0 0 0 3.5 3.5l1.1-1.1" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/></svg>',
  [TAB_TYPES.DOCUMENT_EDITOR]: '<svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"><path d="M3 1.5h6.5L13 5v9.5H3zM9.5 1.5V5H13M5.5 8h5M5.5 11H9"/></svg>',
  [TAB_TYPES.OCR_SETTINGS]: '<svg width="12" height="12" viewBox="0 0 14 14" fill="none"><rect x="1.5" y="2.5" width="11" height="9" rx="2" stroke="currentColor" stroke-width="1.2"/><path d="M4 7h6M5.2 4.8v4.4M8.8 4.8v4.4" stroke="currentColor" stroke-width="1.1" stroke-linecap="round"/></svg>',
  [TAB_TYPES.MCP_MANAGER]: '<svg width="12" height="12" viewBox="0 0 14 14" fill="none"><rect x="1.6" y="3.4" width="4" height="4" rx="1" stroke="currentColor" stroke-width="1.2"/><rect x="8.4" y="3.4" width="4" height="4" rx="1" stroke="currentColor" stroke-width="1.2"/><rect x="1.6" y="8.6" width="4" height="3.6" rx="1" stroke="currentColor" stroke-width="1.2"/><rect x="8.4" y="8.6" width="4" height="3.6" rx="1" stroke="currentColor" stroke-width="1.2"/></svg>',
  [TAB_TYPES.SKILL_MANAGER]: '<svg width="12" height="12" viewBox="0 0 14 14" fill="none"><path d="M3 1.8h8v10.4H3z" stroke="currentColor" stroke-width="1.2"/><path d="M5 4.4h4M5 7h4M5 9.6h2.5" stroke="currentColor" stroke-width="1.1" stroke-linecap="round"/></svg>',
  [TAB_TYPES.RECORDING]: '<svg width="12" height="12" viewBox="0 0 14 14" fill="none"><rect x="5" y="1.5" width="4" height="7.5" rx="2" stroke="currentColor" stroke-width="1.2"/><path d="M2 9.5a5 5 0 0010 0M7 13v1.5" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/></svg>',
  [TAB_TYPES.EMAIL]: '<svg width="12" height="12" viewBox="0 0 14 14" fill="none"><rect x="1.5" y="3" width="11" height="8" rx="1.4" stroke="currentColor" stroke-width="1.2"/><path d="M2 4l5 3.4L12 4" stroke="currentColor" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  [TAB_TYPES.QQ_MAIL]: '<svg width="12" height="12" viewBox="0 0 14 14" fill="none"><rect x="1.5" y="3" width="11" height="8" rx="1.4" stroke="currentColor" stroke-width="1.2"/><path d="M2 4l5 3.4L12 4" stroke="currentColor" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  [TAB_TYPES.QQ_EXMAIL]: '<svg width="12" height="12" viewBox="0 0 14 14" fill="none"><rect x="1.5" y="3" width="11" height="8" rx="1.4" stroke="currentColor" stroke-width="1.2"/><path d="M2 4l5 3.4L12 4" stroke="currentColor" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"/><path d="M5 11.2h6.5" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/></svg>',
  [TAB_TYPES.NETEASE_EXMAIL]: '<svg width="12" height="12" viewBox="0 0 14 14" fill="none"><rect x="1.5" y="3" width="11" height="8" rx="1.4" stroke="currentColor" stroke-width="1.2"/><path d="M2 4l5 3.4L12 4" stroke="currentColor" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"/><path d="M5 11.2h6.5" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/><circle cx="11.2" cy="2.2" r="1.1" fill="currentColor"/></svg>',
  [TAB_TYPES.INVOICE_CENTER]: '<svg width="12" height="12" viewBox="0 0 14 14" fill="none"><path d="M2.5 1.5h6l3 3v8a1 1 0 01-1 1h-8a1 1 0 01-1-1v-10a1 1 0 011-1z" stroke="currentColor" stroke-width="1.2"/><path d="M4 6.5h6M4 9h4" stroke="currentColor" stroke-width="1.1" stroke-linecap="round"/></svg>',
  [TAB_TYPES.DOWNLOAD_CENTER]: '<svg width="12" height="12" viewBox="0 0 14 14" fill="none"><path d="M7 1.5v6.8M4.4 5.8L7 8.4l2.6-2.6" stroke="currentColor" stroke-width="1.25" stroke-linecap="round" stroke-linejoin="round"/><path d="M2 9.5v1.4A1.6 1.6 0 003.6 12.5h6.8a1.6 1.6 0 001.6-1.6V9.5" stroke="currentColor" stroke-width="1.25" stroke-linecap="round"/></svg>',
  [TAB_TYPES.SCANNER_INBOX]: '<svg width="12" height="12" viewBox="0 0 14 14" fill="none"><rect x="3" y="1.5" width="8" height="4" rx="1" stroke="currentColor" stroke-width="1.2"/><path d="M2 5.5h10v6.5H2zM4.2 9h5.6M4.2 11h3.2" stroke="currentColor" stroke-width="1.2" stroke-linejoin="round" stroke-linecap="round"/></svg>',
  [TAB_TYPES.TEAM_EXPENSES]: '<svg width="12" height="12" viewBox="0 0 14 14" fill="none"><path d="M2.2 4.2h9.6v7.6H2.2z" stroke="currentColor" stroke-width="1.2"/><path d="M4.5 2.3h5v1.9h-5zM4.5 7h5M4.5 9.4h3" stroke="currentColor" stroke-width="1.15" stroke-linecap="round"/></svg>',
  [TAB_TYPES.USER_MANUAL]: '<svg width="12" height="12" viewBox="0 0 14 14" fill="none"><path d="M2 2.5h4.6l1.2 1.5h6.2v7.5H2z" stroke="currentColor" stroke-width="1.2" stroke-linejoin="round"/><path d="M4 6.5h6M4 8.8h4" stroke="currentColor" stroke-width="1.1" stroke-linecap="round"/></svg>',
  [TAB_TYPES.PERSONAL_CENTER]: '<svg width="12" height="12" viewBox="0 0 14 14" fill="none"><circle cx="7" cy="4.6" r="2.3" stroke="currentColor" stroke-width="1.2"/><path d="M2.4 12.6c0-2.5 2-4.1 4.6-4.1s4.6 1.6 4.6 4.1" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/></svg>',
  [TAB_TYPES.EXTERNAL]: '<svg width="12" height="12" viewBox="0 0 14 14"><path d="M6 2H3a1 1 0 00-1 1v8a1 1 0 001 1h8a1 1 0 001-1V8" stroke="currentColor" stroke-width="1.2" fill="none"/><path d="M8 1.5h4.5v4.5M12.5 1.5L6 8" stroke="currentColor" stroke-width="1.2"/></svg>',
};

/**
 * 创建标签页
 * @param {string} type - 标签类型
 * @param {string} title - 标签标题
 * @param {object} data - 额外数据
 * @returns {object} 标签对象
 */
function createTab(type, title, data = {}) {
  const id = `tab_${++tabState.tabCounter}`;
  return { id, type, title, data };
}

function getCaseManagerTabNumber(tab) {
  const fromData = Number(tab?.data?.instanceNo || 0);
  if (Number.isInteger(fromData) && fromData > 0) return fromData;
  const match = String(tab?.title || '').match(/^案件管理\s*(\d+)$/);
  if (match) return Number(match[1]);
  return tab?.type === TAB_TYPES.CASE_MANAGER ? 1 : 0;
}

function nextCaseManagerTabNumber() {
  const used = new Set(
    tabState.tabs
      .filter(tab => tab.type === TAB_TYPES.CASE_MANAGER)
      .map(getCaseManagerTabNumber)
      .filter(Boolean)
  );
  let no = 1;
  while (used.has(no)) no += 1;
  return no;
}

function normalizeCaseManagerTabs() {
  const used = new Set();
  tabState.tabs
    .filter(tab => tab.type === TAB_TYPES.CASE_MANAGER)
    .forEach(tab => {
      let no = getCaseManagerTabNumber(tab);
      if (!no || used.has(no)) {
        no = 1;
        while (used.has(no)) no += 1;
      }
      used.add(no);
      tab.data = { ...(tab.data || {}), instanceNo: no };
      tab.title = `案件管理 ${no}`;
    });
}

const CASE_DOCUMENT_TAB_TYPES = new Set([
  TAB_TYPES.SUOHAN, TAB_TYPES.POWER_ATTORNEY, TAB_TYPES.REP_IDENTITY_CERT,
  TAB_TYPES.DOCUMENT_BUNDLE, TAB_TYPES.BUSINESS_APPROVAL,
]);

/**
 * 打开一个标签页
 * @param {string} type - 标签类型
 * @param {string} title - 标签标题
 * @param {object} data - 额外数据（文章ID、URL等）
 */
function openTab(type, title, data = {}, articleSearchMatch = null) {
  // 从保存视图传来的检索条件只在本次激活时使用，避免将查询写到工作区快照里。
  const switchOptions = { articleSearchMatch };
  const liveTask = data.liveTask;
  if (liveTask) { data = {...data}; delete data.liveTask; }
  if (type === TAB_TYPES.MY_NOTES) {
    switchOptions.notesOptions = data;
    data = {};
  }
  const openingNoteSource = (type === TAB_TYPES.ARTICLE && articleSearchMatch?.noteId) ||
    (type === TAB_TYPES.FADA_WANG && data.itemId);
  if (openingNoteSource && $(tabState.activeTabId)?.notesWorkspace) {
    data.notesReturnTabId = tabState.activeTabId;
  }

  // 检查是否已存在相同实例的标签（除了主标签）。法律知识中心按 claim_id
  // 区分具体结论页，因此不同结论可以同时打开。
  if (type !== TAB_TYPES.MAIN) {
    const existingTab = tabState.tabs.find(t => 
      t.type === type && 
      (type === TAB_TYPES.MAIN || 
       (type === TAB_TYPES.ARTICLE && t.data.articleId === data.articleId) ||
       (type === TAB_TYPES.LEGAL_KNOWLEDGE && Number(t.data?.claimId || 0) === Number(data.claimId || 0)) ||
       (type === TAB_TYPES.MY_NOTES) ||
       (type === TAB_TYPES.FADA_WANG) ||
       (type === TAB_TYPES.INTEREST_CALC) ||
       (CASE_DOCUMENT_TAB_TYPES.has(type) && Number(t.data?.caseId || 0) === Number(data.caseId || 0)) ||
       (type === TAB_TYPES.QUICK_APPROVAL) ||
       (type === TAB_TYPES.KB_STATS) ||
       (type === TAB_TYPES.CASE_STATS) ||
       (type === TAB_TYPES.KNOWLEDGE_EXPAND) ||
       (type === TAB_TYPES.RECOMMENDATIONS) ||
       (type === TAB_TYPES.AI_API_MANAGER) ||
       (type === TAB_TYPES.SEARCH_API_MANAGER) ||
       (type === TAB_TYPES.OCR_SETTINGS) ||
       (type === TAB_TYPES.MCP_MANAGER) ||
        (type === TAB_TYPES.SKILL_MANAGER) ||
        (type === TAB_TYPES.WORKBUDDY_MANAGER) ||
        (type === TAB_TYPES.RECORDING) ||
        (type === TAB_TYPES.EMAIL) ||
        (type === TAB_TYPES.QQ_MAIL) ||
        (type === TAB_TYPES.QQ_EXMAIL) ||
        (type === TAB_TYPES.NETEASE_EXMAIL) ||
        (type === TAB_TYPES.INVOICE_CENTER) ||
        (type === TAB_TYPES.MINGSI_MEETING) ||
        (type === TAB_TYPES.DOWNLOAD_CENTER) ||
        (type === TAB_TYPES.COURT_DOWNLOADS) ||
        (type === TAB_TYPES.SCANNER_INBOX) ||
       (type === TAB_TYPES.TEAM_EXPENSES) ||
       (type === TAB_TYPES.COURT_DIRECTORY) ||
       (type === TAB_TYPES.COURT_ONLINE) ||
       (type === TAB_TYPES.AUTOMATED_FILING && !liveTask && !$(t.id)?.querySelector('iframe')?.stellaTask
          && Number(t.data?.caseId || 0) === Number(data.caseId || 0)
          && Number(t.data?.jobId || 0) === Number(data.jobId || 0)) ||
        (type === TAB_TYPES.USER_MANUAL) ||
        (type === TAB_TYPES.PERSONAL_CENTER) ||
       ([TAB_TYPES.AI_ASK, TAB_TYPES.CASE_AI].includes(type)))
    );
    if (existingTab) {
      if (type === TAB_TYPES.INTEREST_CALC && data.memoId) {
        existingTab.data = {...existingTab.data, memoId: data.memoId};
        const frame = document.getElementById(existingTab.id)?.querySelector('iframe');
        const src = calculatorFrameSrc(existingTab);
        if (frame) frame.src = src;
      }
      if (type === TAB_TYPES.INVOICE_CENTER && data.account) {
        existingTab.data = {...existingTab.data, account: data.account};
        const frame = document.getElementById(existingTab.id)?.querySelector('iframe');
        const frameDocument = frame?.contentDocument;
        if (frameDocument?.readyState === 'complete' && frameDocument.URL === frame.src &&
            frameDocument.getElementById('account-select')) {
          frame.contentWindow?.postMessage({type: 'apex:invoice-account', version: 1, account: data.account}, location.origin);
        } else if (frame && new URL(frame.src).searchParams.get('account') !== data.account) {
          frame.src = `/invoice-center?account=${encodeURIComponent(data.account)}`;
        }
      }
      if (type === TAB_TYPES.COURT_DOWNLOADS && data.jobId) {
        existingTab.data = {...(existingTab.data || {}), jobId: String(data.jobId)};
        const frame = document.getElementById(existingTab.id)?.querySelector('iframe');
        if (frame) frame.src = '/court-online-downloads?job=' + encodeURIComponent(data.jobId);
      }
      if (type === TAB_TYPES.LEGAL_KNOWLEDGE && existingTab.data?.sourceArticleTabId !== data.sourceArticleTabId) {
        const entryChanged = Boolean(existingTab.data?.sourceArticleTabId) !== Boolean(data.sourceArticleTabId);
        existingTab.data = {...existingTab.data, sourceArticleTabId: data.sourceArticleTabId};
        const frame = document.getElementById(existingTab.id)?.querySelector('.legal-knowledge-frame');
        if (entryChanged && frame) frame.src = legalKnowledgeFrameSrc(existingTab);
      }
      // 工作区重载后，后台标签可能尚未挂载；此时由 switchTab 一次性加载并定位。
      const mounted = $(existingTab.id);
      if (type === TAB_TYPES.ARTICLE || type === TAB_TYPES.FADA_WANG) {
        existingTab.data.notesReturnTabId = data.notesReturnTabId;
      }
      if (!mounted && type === TAB_TYPES.FADA_WANG && data.itemId) existingTab.data.itemId = data.itemId;
      switchTab(existingTab.id, switchOptions);
      if (mounted && type === TAB_TYPES.ARTICLE && data.articleId) {
        // 已打开的阅读器可能有尚未提交的笔记，原位跳转保留输入框与选区。
        if (articleSearchMatch?.noteId && $(`tab-detail-body-${existingTab.id}`)) {
          jumpToNoteInTab(existingTab.id, articleSearchMatch.noteId);
        } else {
          loadArticleInTab(existingTab.id, data.articleId, articleSearchMatch);
        }
      }
      if (mounted && type === TAB_TYPES.FADA_WANG && data.itemId) {
        if (navigateFadaTabToItem(existingTab.id, data.itemId)) existingTab.data.itemId = data.itemId;
      }
      saveTabsState();
      return;
    }
  }

  // 创建新标签
  if (type === TAB_TYPES.CASE_MANAGER) {
    const instanceNo = Number(data.instanceNo || 0) || nextCaseManagerTabNumber();
    data = { ...data, instanceNo };
    title = `案件管理 ${instanceNo}`;
  }
  const tab = createTab(type, title, data);
  tabState.tabs.push(tab);
  
  // 创建标签页内容
  createTabPage(tab, articleSearchMatch);
  if (liveTask) $(tab.id).querySelector('iframe').stellaTask = liveTask;
  
  // switchTab normally renders and saves once. A pending editor save can
  // prevent activation, but the newly opened background tab still exists.
  if (switchTab(tab.id, switchOptions) === false) {
    renderTabs();
    saveTabsState();
  }
}

// Import in the shell so closing the task tab cannot destroy a live draft or
// its save transport. Keep file handles and callbacks in the live window.
async function openDocumentEditorTab(source, options) {
  const {openEditor} = await import('/static/document-editor-host.js');
  const returnTabId = tabState.activeTabId;
  if (!source || $(returnTabId)?.querySelector('iframe.workbuddy-frame') !== source) return;
  return mountDocumentEditorTab(openEditor, options, source);
}

async function restoreDocumentEditorTab({tabId, task, position}) {
  try {
    const {openEditor, reopenDraft} = await import('/static/document-editor-host.js');
    const options = await reopenDraft(task);
    if (tabState.activeTabId !== tabId || $('edit-body-modal')?.classList.contains('open')) return;
    mountDocumentEditorTab(openEditor, {...options, reloadPosition: position});
  } catch (error) {
    showToast('未能恢复文稿编辑。' + error.message, 'warning');
  }
}

function mountDocumentEditorTab(openEditor, options, source) {
  const returnTabId = tabState.activeTabId;
  const {args, base, kind, file, info, agentKey = options.agent} = options;
  const versionKey = (caseId, versionId, taskId) =>
    JSON.stringify([agentKey, base, caseId, taskId, versionId, kind]);
  const key = file || versionKey(args.case_id, args.version_id, args.id);
  const onSaved = saved => { if (source?.isConnected) return options.onSaved?.(saved); };
  const onContinue = async payload => {
    // The original task tab may have closed, or its active AI may have changed.
    // Reopen using the account that owns the displayed version.
    if (window.StellaOpenWorkBuddyDraft) {
      const {info, kind, sha256} = payload;
      return window.StellaOpenWorkBuddyDraft({
        kind: 'case_workflow', workflow: 'pleadings', paths: [],
        rewrite: {
          agentKey, case_id: info.case_id, base: info.id, kind, base_sha256: sha256,
          version: info.version, name: info.documents[kind].file.split('/').pop()
        }
      });
    }
    if (!source?.isConnected || !options.onContinue) return false;
    return options.onContinue(payload);
  };
  const existing = tabState.tabs.find(tab =>
    tab.type === TAB_TYPES.DOCUMENT_EDITOR && $(tab.id)?.documentEditor?.key === key);
  if (existing) {
    // The task list may have been refreshed or reopened while editing.
    existing.data.returnTabId = returnTabId;
    Object.assign($(existing.id).documentEditor, {onSaved, onContinue});
    switchTab(existing.id);
    return;
  }
  const title = (file?.name || info.documents[kind].file).split('/').pop();
  const focus = source?.contentDocument?.activeElement;
  openTab(TAB_TYPES.DOCUMENT_EDITOR, title, {returnTabId});
  const mount = $(tabState.activeTabId);
  const editor = openEditor({
    ...options,
    onSaved: saved => mount.documentEditor.onSaved(saved),
    onVersion: row => {
      if (row?.saved) mount.documentEditor.key = versionKey(row.case_id, row.id);
    },
    onContinue: !file && (options.onContinue || options.agentKey) ? async payload => {
      const opened = await mount.documentEditor.onContinue(payload);
      // A reopened task center has a new tab id. Return to its request form
      // even after other workspaces have been opened since the handoff.
      const editorTab = tabState.tabs.find(tab => tab.id === mount.id);
      const taskTab = tabState.tabs.find(tab => $(tab.id)?.querySelector('iframe.workbuddy-frame'));
      if (opened !== false && editorTab && taskTab) editorTab.data.returnTabId = taskTab.id;
      return opened;
    } : null,
    onError: message => showToast(message, 'warning')
  }, {mount, focus, close: () => closeTab(mount.id), onKeydown: handleEditorTabSwitch});
  mount.documentEditor = {...editor, key, onSaved, onContinue};
}

function legalKnowledgeFrameSrc(tab) {
  if (!tab.data?.claimId) return '/legal-knowledge';
  const params = new URLSearchParams({ claim_id: tab.data.claimId });
  if (tab.data.sourceArticleTabId) params.set('from_article', '1');
  return `/legal-knowledge?${params}`;
}

function caseManagerFrameSrc(tab) {
  const view = tab?.data?.viewState || {};
  const params = new URLSearchParams({ v: '2026090402', workspace_id: String(tab?.id || 'case-manager') });
  if (Number(view.caseId || 0) > 0) params.set('case_id', String(Number(view.caseId)));
  if (view.initialTab === 'courtOnline') params.set('tab', 'courtOnline');
  // 新窗口没有旧 iframe 的 sessionStorage。只恢复普通案件子页，详情和专属入口仍优先。
  const pageKey = tab?.data?.pageKey ?? view.initialTab;
  if (!view.seriesId && !view.caseId && view.initialTab !== 'courtOnline') {
    if (['home', 'cases', 'todos', 'hearings', 'preservations', 'appeals', 'judicialMessages', 'caseCalendar', 'calendar'].includes(pageKey)) {
      params.set('tab', pageKey);
    }
    const restoreId = Number(tab?.data?.caseId);
    if (Number.isSafeInteger(restoreId) && restoreId > 0) params.set('restore_case_id', String(restoreId));
  }
  if (Number(view.courtRecordId || 0) > 0) params.set('court_record', String(Number(view.courtRecordId)));
  const numericParams = {
    series_body_scroll: view.bodyScrollTop,
    series_table_scroll_top: view.tableScrollTop,
    series_table_scroll_left: view.tableScrollLeft,
  };
  Object.entries(numericParams).forEach(([key, value]) => {
    const number = Number(value || 0);
    if (Number.isFinite(number) && number > 0) params.set(key, String(Math.round(number)));
  });
  const seriesId = Number(view.seriesId || 0);
  const seriesTab = ['overview', 'public'].includes(view.seriesTab) ? `/${view.seriesTab}` : '';
  const hash = Number.isSafeInteger(seriesId) && seriesId > 0 ? `#series/${seriesId}${seriesTab}` : '';
  return `/case-manager?${params.toString()}${hash}`;
}

/**
 * 创建标签页内容区域
 */
function createTabPage(tab, articleSearchMatch = null, { restored = false, editorReload = null } = {}) {
  const contentArea = $('tab-content-area');
  if (!contentArea) {
    console.error('tab-content-area not found');
    return;
  }
  
  const pageEl = document.createElement('div');
  pageEl.className = 'tab-page';
  pageEl.id = tab.id;
  pageEl.dataset.tabId = tab.id;
  pageEl.dataset.tabType = tab.type;
  
  switch (tab.type) {
    case TAB_TYPES.ARTICLE:
      // 文章详情页
      pageEl.innerHTML = `
        <div class="tab-article-loading">加载中...</div>
      `;
      break;
      
    case TAB_TYPES.FADA_WANG:
      // 法答网页面
      pageEl.innerHTML = `<iframe src="/fada-wang${tab.data?.itemId ? `?item=${encodeURIComponent(tab.data.itemId)}` : ''}" class="tab-iframe" frameborder="0"></iframe>`;
      break;
      
    case TAB_TYPES.INTEREST_CALC:
      // 利息计算器
      pageEl.innerHTML = `<iframe src="${calculatorFrameSrc(tab)}" class="tab-iframe" frameborder="0"></iframe>`;
      break;
      
    case TAB_TYPES.SUOHAN:
      // 所函生成器
      pageEl.innerHTML = `<iframe src="/suohan-generator?v=2026082101${tab.data?.caseId ? `&case_id=${encodeURIComponent(tab.data.caseId)}` : ''}" class="tab-iframe" frameborder="0"></iframe>`;
      break;
      
    case TAB_TYPES.POWER_ATTORNEY:
      // 授权委托书生成器
      pageEl.innerHTML = `<iframe src="/power-attorney-generator?v=2026082102${tab.data?.caseId ? `&case_id=${encodeURIComponent(tab.data.caseId)}` : ''}" class="tab-iframe" frameborder="0"></iframe>`;
      break;
      
    case TAB_TYPES.REP_IDENTITY_CERT:
      // 法定代表人证明书生成器
      pageEl.innerHTML = `<iframe src="/rep-identity-cert-generator?v=2026080803${tab.data?.caseId ? `&case_id=${encodeURIComponent(tab.data.caseId)}` : ''}" class="tab-iframe" frameborder="0"></iframe>`;
      break;

    case TAB_TYPES.DOCUMENT_BUNDLE:
      // 文书合集生成器
      pageEl.innerHTML = `<iframe src="/document-bundle-generator?v=2026090402${tab.data?.caseId ? `&case_id=${encodeURIComponent(tab.data.caseId)}` : ''}" class="tab-iframe" frameborder="0"></iframe>`;
      break;

    case TAB_TYPES.BUSINESS_APPROVAL:
      // 业务审批表生成器
      pageEl.innerHTML = `<iframe src="/business-approval-generator?v=2026090401${tab.data?.caseId ? `&case_id=${encodeURIComponent(tab.data.caseId)}` : ''}" class="tab-iframe" frameborder="0"></iframe>`;
      break;

    case TAB_TYPES.QUICK_APPROVAL:
      // 快速报批
      pageEl.innerHTML = '<iframe src="/quick-approval?v=2026091403" class="tab-iframe" frameborder="0" title="快速报批"></iframe>';
      break;
      
    case TAB_TYPES.CASE_STATS:
      pageEl.innerHTML = '<iframe src="/case-stats" class="tab-iframe" frameborder="0" title="案件管理可视化"></iframe>';
      break;

    case TAB_TYPES.KB_STATS:
      // 知识库可视化统计
      pageEl.innerHTML = `<iframe src="/kb-stats" class="tab-iframe" frameborder="0"></iframe>`;
      break;

    case TAB_TYPES.KNOWLEDGE_EXPAND:
      // 探索
      pageEl.innerHTML = `<iframe src="/knowledge-expand" class="tab-iframe" frameborder="0"></iframe>`;
      break;

    case TAB_TYPES.MY_NOTES:
      mountMyNotes(pageEl);
      break;

    case TAB_TYPES.LEGAL_KNOWLEDGE:
      pageEl.innerHTML = `<iframe src="${legalKnowledgeFrameSrc(tab)}" class="tab-iframe legal-knowledge-frame" frameborder="0"></iframe>`;
      break;

    case TAB_TYPES.RECOMMENDATIONS:
      // 今日推荐
      pageEl.innerHTML = `<iframe src="/recommendations" class="tab-iframe" frameborder="0"></iframe>`;
      break;

    case TAB_TYPES.CASE_MANAGER:
      pageEl.classList.toggle('case-home-page', (tab.data?.pageKey ?? tab.data?.viewState?.initialTab) === 'home');
      pageEl.innerHTML = `<iframe src="${caseManagerFrameSrc(tab)}" class="tab-iframe" frameborder="0"></iframe>`;
      break;

    case TAB_TYPES.COURT_DIRECTORY:
      pageEl.innerHTML = '<iframe src="/court-directory" class="tab-iframe" frameborder="0" title="法院通讯录"></iframe>';
      break;

    case TAB_TYPES.COURT_ONLINE:
      pageEl.innerHTML = `<iframe src="/case-manager?tab=courtOnline&mode=court-online&workspace_id=${encodeURIComponent(tab.id)}&court_record=${encodeURIComponent(tab.data?.recordId || '')}&court_kind=${encodeURIComponent(tab.data?.courtKind || '')}&court_q=${encodeURIComponent(tab.data?.courtQuery || '')}" class="tab-iframe" frameborder="0" title="一张网"></iframe>`;
      break;

    case TAB_TYPES.AUTOMATED_FILING:
      pageEl.innerHTML = `<iframe src="/automation-filing?case_id=${encodeURIComponent(tab.data?.caseId || '')}${tab.data?.jobId ? '&amp;job_id=' + encodeURIComponent(tab.data.jobId) : ''}" class="tab-iframe" frameborder="0" title="自动化立案"></iframe>`;
      break;

    case TAB_TYPES.CASE_FILES:
      if (tab.data?.organizer) {
        const frame = document.createElement('iframe');
        frame.className = 'tab-iframe case-organizer-frame';
        frame.title = '整理案件文件夹';
        const params = new URLSearchParams({case_id:tab.data.caseId, agent:tab.data.agent || 'native'});
        if (tab.data.draftId) params.set('draft_id',tab.data.draftId);
        if (tab.data.audit) params.set('audit','1');
        frame.src = '/static/case-organizer.html?' + params;
        pageEl.replaceChildren(frame);
        break;
      }
      pageEl.innerHTML = `<iframe src="/case-files?case_id=${encodeURIComponent(tab.data?.caseId || '')}&title=${encodeURIComponent(tab.data?.caseTitle || '案件')}" class="tab-iframe case-files-frame" frameborder="0" title="案件文件"></iframe>`;
      break;

    case TAB_TYPES.CASE_WORKFLOWS:
      pageEl.innerHTML = `<iframe src="/case-workflows?case_id=${encodeURIComponent(tab.data?.caseId || '')}&mode=${encodeURIComponent(tab.data?.activeMode ?? tab.data?.mode ?? '')}${restored ? '&restored=1' : ''}" class="tab-iframe" frameborder="0" title="案件中台" allow="fullscreen" allowfullscreen></iframe>`;
      break;
    case TAB_TYPES.CASE_ARCHIVE:
      pageEl.innerHTML = `<iframe src="/case-archive?case_id=${encodeURIComponent(tab.data?.caseId || '')}" class="tab-iframe" frameborder="0" title="案卷归档工作台"></iframe>`;
      break;

    case TAB_TYPES.CASE_AI:
    case TAB_TYPES.AI_ASK:
      pageEl.classList.add('ask-tab-page');
      pageEl.innerHTML = '<div class="ask-tab-mount"></div>';
      break;

    case TAB_TYPES.OCR_SETTINGS:
      pageEl.innerHTML = '<iframe src="/ocr-settings" class="tab-iframe ocr-settings-frame" frameborder="0" title="OCR 配置与测试"></iframe>';
      break;

    case TAB_TYPES.AI_API_MANAGER:
      pageEl.innerHTML = '<iframe src="/ai-api-manager" class="tab-iframe ai-api-manager-frame" frameborder="0" title="AI API 管理"></iframe>';
      break;

    case TAB_TYPES.SEARCH_API_MANAGER:
      pageEl.innerHTML = '<iframe src="/search-api-manager" class="tab-iframe" frameborder="0" title="搜索引擎 API"></iframe>';
      break;

    case TAB_TYPES.MCP_MANAGER:
      pageEl.innerHTML = '<iframe src="/mcp-manager" class="tab-iframe mcp-manager-frame" frameborder="0" title="MCP 服务管理"></iframe>';
      break;

    case TAB_TYPES.SKILL_MANAGER:
      pageEl.innerHTML = '<iframe src="/skill-manager" class="tab-iframe skill-manager-frame" frameborder="0" title="Skill 管理"></iframe>';
      break;

    case TAB_TYPES.WORKBUDDY_MANAGER:
      pageEl.innerHTML = '<iframe src="/workbuddy-manager" class="tab-iframe workbuddy-frame" data-task-entry frameborder="0" title="AI扩展任务中心"></iframe>';
      pageEl.firstElementChild.title = window.StellaTaskCenter?.name || tab.title;
      break;

    case TAB_TYPES.DOCUMENT_EDITOR:
      // openDocumentEditorTab mounts the live iframe after activation.
      break;

    case TAB_TYPES.RECORDING:
      pageEl.innerHTML = '<iframe src="/recording" class="tab-iframe recording-frame" frameborder="0" title="会议录音" allow="microphone; autoplay; fullscreen"></iframe>';
      break;

    case TAB_TYPES.EMAIL:
      pageEl.innerHTML = '<iframe src="/qq-mail" class="tab-iframe qq-mail-frame" frameborder="0" title="电子邮箱"></iframe>';
      break;

    case TAB_TYPES.QQ_MAIL:
      pageEl.innerHTML = '<iframe src="/qq-mail?account=qq_mail" class="tab-iframe qq-mail-frame" frameborder="0" title="QQ 邮箱邮件管理"></iframe>';
      break;

    case TAB_TYPES.QQ_EXMAIL:
      pageEl.innerHTML = '<iframe src="/qq-mail?account=qq_exmail" class="tab-iframe qq-mail-frame" frameborder="0" title="腾讯企业邮箱邮件管理"></iframe>';
      break;

    case TAB_TYPES.NETEASE_EXMAIL:
      pageEl.innerHTML = '<iframe src="/qq-mail?account=netease_exmail" class="tab-iframe qq-mail-frame" frameborder="0" title="网易企业邮箱邮件管理"></iframe>';
      break;

    case TAB_TYPES.INVOICE_CENTER:
      pageEl.innerHTML = '<iframe src="/invoice-center?account=' + encodeURIComponent(tab.data?.account || 'qq_mail') + '" class="tab-iframe invoice-center-frame" frameborder="0" title="发票中心"></iframe>';
      break;

    case TAB_TYPES.MINGSI_MEETING:
      pageEl.innerHTML = '<iframe src="/mingsi-meeting?v=room-labels-20260831" class="tab-iframe" frameborder="0" title="会议室预定"></iframe>';
      break;

    case TAB_TYPES.COURT_DOWNLOADS:
      pageEl.innerHTML = `<iframe src="/court-online-downloads${tab.data?.jobId ? '?job=' + encodeURIComponent(tab.data.jobId) : ''}" class="tab-iframe" frameborder="0" title="卷宗下载进度"></iframe>`;
      break;

    case TAB_TYPES.DOWNLOAD_CENTER:
      pageEl.innerHTML = '<iframe src="/download-center" class="tab-iframe" frameborder="0" title="下载中心"></iframe>';
      break;

    case TAB_TYPES.SCANNER_INBOX:
      pageEl.innerHTML = '<iframe src="/scanner-inbox" class="tab-iframe" frameborder="0" title="打印机扫描盘"></iframe>';
      break;

    case TAB_TYPES.TEAM_EXPENSES:
      pageEl.innerHTML = '<iframe src="/case-manager?tab=prepaidExpenses&mode=team-expenses" class="tab-iframe" frameborder="0" title="团队费用管理"></iframe>';
      break;

    case TAB_TYPES.USER_MANUAL:
      pageEl.innerHTML = '<iframe src="/user-manual" class="tab-iframe user-manual-frame" frameborder="0" title="使用说明书"></iframe>';
      break;

    case TAB_TYPES.PERSONAL_CENTER:
      pageEl.innerHTML = '<iframe src="/personal-center" class="tab-iframe personal-center-frame" frameborder="0" title="个人中心"></iframe>';
      break;

    case TAB_TYPES.EXTERNAL:
      // 外部链接 - 微信公众号页面（使用代理绕过 X-Frame-Options）
      const externalUrl = tab.data.url || '';
      const externalTitle = tab.data.title || '外部链接';
      // 使用代理接口
      const proxiedUrl = '/api/proxy?url=' + encodeURIComponent(externalUrl);
      pageEl.innerHTML = `
        <div class="tab-external-container">
          <div class="tab-external-header">
            <span class="tab-external-title">${escapeHtml(externalTitle)}</span>
            <a href="${externalUrl}" target="_blank" class="tab-external-open-btn" onclick="event.stopPropagation()">
              在新窗口打开 ↗
            </a>
          </div>
          <iframe src="${proxiedUrl}" class="tab-iframe tab-external-iframe tab-wechat-iframe" frameborder="0"
            sandbox="allow-scripts allow-same-origin allow-forms allow-popups allow-popups-to-escape-sandbox allow-top-navigation-by-user-activation"
            allow="autoplay; fullscreen; payment"></iframe>
        </div>
      `;
      break;

    default:
      pageEl.innerHTML = '<div class="tab-unknown">未知内容</div>';
  }
  
  // 先将元素添加到 DOM，确保 loadArticleInTab 能找到它
  contentArea.appendChild(pageEl);

  // 文章详情需要异步加载内容
  if (tab.type === TAB_TYPES.ARTICLE) {
    const loading = loadArticleInTab(tab.id, tab.data.articleId, articleSearchMatch);
    if (!editorReload?.detail && editorReload?.articleId === Number(tab.data.articleId)) {
      loading.then(() => {
        if (tabState.activeTabId !== tab.id || !pageEl.isConnected || !tab.data.article) return;
        return openEditBodyModalInTab(tab.id, editorReload.position);
      }).catch(error => showToast('未能恢复文章编辑。' + error.message, 'warning'));
    }
  }
}

/**
 * 在标签页中加载文章内容
 */
