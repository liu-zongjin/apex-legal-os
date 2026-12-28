// 首页只从当前案件快照投影，不改变列表顺序、程序、当事人或联系人原文。
const CASE_HOME_ACTIVITY_KEY = 'cm_home_activity_v1';
const CASE_HOME_DAY = 86400000;

function caseHomeActivity(now) {
  try {
    const values = JSON.parse(localStorage.getItem(CASE_HOME_ACTIVITY_KEY) || '[]');
    if (Array.isArray(values)) return values.filter(row =>
      Array.isArray(row) && Number.isSafeInteger(row[0]) && ['visit', 'edit'].includes(row[1]) &&
      Number.isFinite(row[2]) && row[2] <= now && now - row[2] < 60 * CASE_HOME_DAY
    ).slice(-240);
  } catch (_) { /* 隐私模式禁用本地存储时，仍可按案件自身的编辑记录推荐。 */ }
  return [];
}

function caseHomeTrack(id, kind = 'visit') {
  const now = Date.now();
  const number = Number(id);
  if (!Number.isSafeInteger(number) || !number || !['visit', 'edit'].includes(kind)) return;
  const rows = caseHomeActivity(now);
  if (rows.some(([key, action, at]) => key === number && action === kind && now - at < 60000)) return;
  rows.push([number, kind, now]);
  try {
    localStorage.setItem(CASE_HOME_ACTIVITY_KEY, JSON.stringify(rows.slice(-240)));
  } catch (_) { /* 非必要的浏览计数，存储不可用时不阻断办案。 */ }
}

function caseHomeRank(item, activity, deliveries, now) {
  const stamp = text => parseDateLoose(text)?.getTime() || 0;
  const updated = stamp(item.updated_at);
  let latest = updated, reason = '最近更新';
  let score = Number(item.pinned) ? 0.25 : 0;
  if (updated) score += 1 / (1 + Math.max(now - updated, 0) / (7 * CASE_HOME_DAY));
  // 同次保存可能同时产生若干日志和一条本机记录，同一分钟同类信号只计一次。
  const buckets = new Set();
  function signal(time, label, weight) {
    if (!time || time > now || now - time > 60 * CASE_HOME_DAY) return;
    if (time >= latest) { reason = label; latest = time; }
    const bucket = label + Math.floor(time / 60000);
    if (buckets.has(bucket)) return;
    buckets.add(bucket);
    score += weight / (1 + (now - time) / (7 * CASE_HOME_DAY));
  }
  for (const log of item.audit_logs || []) {
    if (log.action === 'updated' || log.action === 'created') signal(stamp(log.created_at), '最近编辑', 3);
  }
  for (const [, kind, time] of activity) {
    if (kind === 'edit') signal(time, '最近编辑', 3);
    else signal(time, '最近查看', 1);
  }
  for (const time of deliveries) signal(time, '新收送达', 2);
  const minutes = Math.floor((now - latest) / 60000);
  const last = !latest ? '' : minutes < 1 ? '刚刚' : minutes < 60 ? minutes + ' 分钟前'
    : minutes < 1440 ? Math.floor(minutes / 60) + ' 小时前' : formatDateInput(new Date(latest));
  return { score, reason: latest ? reason : '在办案件', last };
}

function caseHomeNorm(value) {
  return String(value ?? '').normalize('NFKC').toLowerCase().replace(/[\s(),、。·\-—:]/g, '');
}

function caseHomeNumberStage(no) {
  // 与 hearing_case_numbers.number_type 的明确字别一致，仅用于显示和查找。
  if (/[民刑行知]辖?初/.test(no)) return '一审';
  if (/[民刑行知]辖?终/.test(no)) return '二审';
  if (/[民刑行知]再/.test(no)) return '再审';
  if (/财保|执保|行保/.test(no)) return '保全';
  if (/执异/.test(no)) return '执行异议';
  if (/执复/.test(no)) return '执行复议';
  if (/执恢/.test(no)) return '恢复执行';
  if (/执/.test(no)) return '执行';
  if (/仲/.test(no)) return '仲裁';
  return '';
}

function caseHomeNumbers(item, parties) {
  const rows = [];
  for (const row of item.case_numbers || []) {
    if (!row.case_no && !row.court && !row.number_type && !row.handler_contact) continue;
    // 导入的多行案号沿用开庭记录中的逐行配对。一个联系人不能平铺到所有案号。
    const pairs = caseNoCourtRows(row.case_no, row.court);
    if (pairs.length <= 1) { rows.push(row); continue; }
    const singleCourt = pairs[0][1] && !pairs.slice(1).some(pair => pair[1]);
    for (const [case_no, court] of pairs) {
      rows.push({ case_no, court: court || (singleCourt ? pairs[0][1] : ''), number_type: caseHomeNumberStage(case_no) || row.number_type });
    }
  }
  const preferred = rows.length > 1 ? caseNumberDisplayRows(item, rows) : new Set();
  const current = String(item.current_stage || '').trim();
  function priority(row) {
    return Number(preferred.has(row)) * 2 + Number(!!current && current === row.number_type);
  }
  rows.sort((a, b) => priority(b) - priority(a));
  if (!rows.length) rows.push({});
  const numbers = rows.map(row => {
    const no = String(row.case_no || '').trim();
    const court = String(row.court || '').trim();
    const stage = String(row.number_type || '').trim() || caseHomeNumberStage(no) || (rows.length === 1 && current) || '未注明';
    const arbitration = !/法院/.test(court) && !/仲裁司法|仲裁裁决|仲裁协议/.test(stage) && /仲裁/.test(stage + court);
    const execution = !arbitration && /执行|执异|执复|执恢/.test(stage);
    const group = /再审/.test(stage) ? 'retrial' : execution || /保全/.test(stage) ? 'enforcement' : 'litigation';
    return {
      stage, no, court, parties, contacts: [], group, arbitration,
      judgeLabel: arbitration ? '仲裁员' : execution ? '执行法官' : '承办法官',
      clerkLabel: arbitration ? '秘书' : '书记员',
      courtLabel: arbitration ? '仲裁机构' : execution ? '执行法院' : '审理法院',
    };
  });
  const stages = new Set(), repeated = new Set(), used = new Set();
  for (const n of numbers) {
    if (stages.has(n.stage)) repeated.add(n.stage);
    stages.add(n.stage);
  }
  numbers.forEach((n, index) => {
    n.label = repeated.has(n.stage) ? n.stage + ' · ' + (n.no.match(/(\d{1,6})号?$/)?.[1] || index + 1) : n.stage;
    if (used.has(n.label)) n.label += ' (' + (index + 1) + ')';
    used.add(n.label);
  });
  const pinnedContacts = caseHomeContacts(item, numbers, rows);
  return { numbers, pinnedContacts };
}

const CASE_HOME_ROLE = /法官助理|法官团队|审判辅助人员|书记员|仲裁秘书|秘书|仲裁员|承办法官|经办法官|执行法官|法官|审判长|审判员|承办人|经办人/;
const CASE_HOME_STAGE = /诉前财产保全|财产保全|执行异议|执行复议|恢复执行|再审审查|一审|二审|再审|仲裁|执行|保全/;

// 旧版联系方式仅识别同一行明确的称谓、姓名及号码；不把多行姓名与电话按位置凑对。
function caseHomeLegacyContacts(text, add) {
  for (const line of text.split(/[\n；;，,。]/)) {
    const role = line.match(CASE_HOME_ROLE)?.[0];
    if (!role || line.replace(role, '').match(CASE_HOME_ROLE)) continue;
    const unlabelled = line.replace(role, '');
    const stage = unlabelled.match(CASE_HOME_STAGE)?.[0] || '';
    const body = unlabelled.replace(stage, '').replace(/[：:()（）\s]/g, '');
    const phone = body.match(/(?:\+86-?)?(?:1[3-9]\d{9}|(?:0\d{2,3}-?)?\d{7,8})(?:转\d{1,6})?$/)?.[0] || '';
    const name = body.slice(0, body.length - phone.length).replace(/(?:联系电话|电话|手机)$/, '');
    if (!/^[\u3400-\u9fff·]{1,6}$/.test(name)) continue;
    add({ name, phone, department: stage + role });
  }
}

function caseHomeContacts(item, numbers, rows) {
  const pinnedContacts = [];
  let unassigned = false;
  function attach(group, specific, category) {
    const name = String(group.name || '').trim();
    const phone = String(group.phone || '').trim();
    if (!name && !phone) return;
    const position = String(group.department || '').trim();
    const role = name.match(CASE_HOME_ROLE)?.[0] || position.match(CASE_HOME_ROLE)?.[0] || group.roleType || '联系人';
    const stage = (position + ' ' + name).match(CASE_HOME_STAGE)?.[0];
    const court = caseHomeNorm(group.organization).replace(/人民法院$/, '法院');
    const matches = (specific ? [specific] : numbers).filter(n => {
      if (stage && !n.stage.includes(stage) && n.stage !== '未注明') return false;
      if (category && !stage && n.stage !== '未注明' && n.group !== category) return false;
      if (/仲裁员|秘书/.test(role) && !n.arbitration) return false;
      if (/法官|书记员|审判/.test(role) && n.arbitration) return false;
      if (!court || !n.court) return true;
      const assigned = caseHomeNorm(n.court).replace(/人民法院$/, '法院');
      return assigned.endsWith(court) || court.endsWith(assigned);
    });
    if (matches.length !== 1) {
      if (!group.pinned || specific) unassigned = true;
      return;
    }
    const n = matches[0];
    // 一条记录同时列有审判人员和书记员时，不把电话认作其中一人的专线。
    const titles = name + ' ' + position;
    const mixed = /法官|审判员|审判长|仲裁员/.test(titles) && /书记员|秘书/.test(titles);
    const key = mixed ? '' : /书记员|秘书/.test(role) ? 'clerk'
      : /助理|团队/.test(role) ? '' : /法官|审判员|审判长|仲裁员/.test(role) ? 'judge' : '';
    const label = mixed ? '联系人' : key ? n[key + 'Label'] : position || role;
    if (!n.contacts.some(c => c.name === name && c.key === key && caseHomeNorm(c.phone) === caseHomeNorm(phone))) {
      n.contacts.push({ name, phone, label, key });
    }
    return n.label;
  }
  function read(source, specific) {
    const text = String(source || '').trim();
    const party = specific ? '' : item.party_contact;
    if (!text && !party) return;
    const structured = text.includes('【联系人组】') || /【[^】]+】\s*(?:身份|姓名|承办人姓名|联系人|电话|部门职务)：/.test(text);
    if (text && !structured) caseHomeLegacyContacts(text, group => attach(group, specific));
    if (!structured && !party) return;
    const groups = parseContactGroups({ court_contact: structured ? text : '', party_contact: party });
    for (const {group, category, pinned} of contactRowsFromGroups(groups)) {
      const judicial = ['litigation', 'enforcement', 'retrial'].includes(category.key);
      const stageLabel = judicial ? attach(group, specific, specific ? '' : category.key) : '';
      // 置顶属于整个案件，按详情表的跨分类排序保留。庭审、上诉记录只补充对应案号。
      if (!specific && pinned && (group.name || group.phone || group.email || group.organization)) {
        pinnedContacts.push({
          name: group.name || group.organization, phone: group.phone, email: group.email,
          stageLabel, label: stageLabel || contactCategoryShortLabel(category),
        });
      }
    }
  }
  rows.forEach((row, index) => read(row.handler_contact, numbers[index]));
  read(item.court_contact);
  for (const event of [...(item.hearings || []), ...(item.appeals || [])]) {
    const no = caseHomeNorm(event.case_no);
    if (!no || !event.court_contact || event.court_contact === item.court_contact) continue;
    const matched = numbers.filter(n => caseHomeNorm(n.no) === no && (!event.court || !n.court || caseHomeNorm(n.court) === caseHomeNorm(event.court)));
    if (matched.length === 1) read(event.court_contact, matched[0]);
  }
  for (const n of numbers) {
    n.unassigned = unassigned;
    const rank = { judge: 0, clerk: 1, '': 2 };
    n.contacts.sort((a, b) => rank[a.key] - rank[b.key]);
    for (const [key, phoneKey] of [['judge', 'jphone'], ['clerk', 'cphone']]) {
      const rows = n.contacts.filter(c => c.key === key);
      n[key] = rows.length === 1 ? rows[0].name : '';
      n[phoneKey] = rows.length === 1 ? rows[0].phone : '';
    }
  }
  return pinnedContacts;
}

function caseHomeDisplayContacts(c, n) {
  const contacts = [...n.contacts];
  if (!c.pinnedContacts.length) {
    if (c.raw.case_kind === 'series') return contacts;
    if (!contacts.some(p => p.key === 'judge')) contacts.unshift({key:'judge',label:n.judgeLabel});
    if (!contacts.some(p => p.key === 'clerk')) contacts.push({key:'clerk',label:n.clerkLabel});
    return contacts;
  }
  // 同一条联系方式在当前程序已登记时，沿用该程序的角色和复制语义，只显示一次。
  const pins = c.pinnedContacts.map(pin => {
    const index = contacts.findIndex(p => p.name === pin.name && caseHomeNorm(p.phone) === caseHomeNorm(pin.phone));
    const current = index < 0 ? null : contacts.splice(index, 1)[0];
    return { ...pin, ...current, pinned:true };
  });
  return [...pins, ...contacts];
}

function caseHomeRecords(snapshot = state.offlineSnapshot, previous = null) {
  const now = Date.now();
  const visits = new Map();
  for (const row of caseHomeActivity(now)) {
    const id = String(row[0]);
    if (!visits.has(id)) visits.set(id, []);
    visits.get(id).push(row);
  }
  const deliveries = caseHomeDeliverySignals(snapshot);
  // Reuse only this page's current projection. Offline edits replace the raw
  // record, even when its ID is unchanged. Visit and delivery scores stay live.
  const existing = previous && new Map(previous.map(c => [c.raw, c]));
  function project(item, id, name) {
    const parties = (item.parties || []).filter(p => p.name?.trim()).map(p => ({
      name: p.name.trim(), role: p.role?.trim() || (p.party_group === 'client' ? '委托人' : '其他当事人'),
      client: p.party_group === 'client',
    }));
    const { numbers, pinnedContacts } = caseHomeNumbers(item, parties);
    const search = [name, name !== item.title && item.title, item.series_code, item.case_type, ...parties.map(p => p.name)].filter(Boolean).map(caseHomeNorm);
    for (const pin of pinnedContacts) {
      if (!pin.stageLabel) search.push(...[pin.name, pin.phone].filter(Boolean).map(caseHomeNorm));
    }
    for (const n of numbers) {
      n.search = [n.stage, n.no, n.court, ...n.contacts.flatMap(c => [c.name, c.phone])].filter(Boolean).map(caseHomeNorm);
    }
    // A series-level stage can contain a full progress note. It is not a child's procedure.
    let seriesSummary;
    if (item.case_kind === 'series' && !numbers.some(n => n.no || n.court)) {
      const children = (item.series_children || []).filter(child => child.source_status !== 'deleted');
      seriesSummary = {total:children.length, active:children.filter(child => !child.source_status || child.source_status === 'active').length};
    }
    return { id, raw: item, name, numbers, pinnedContacts, search, seriesSummary };
  }
  const result = [];
  function add(item, parent) {
    if (item.source_status && item.source_status !== 'active') return;
    const id = String(item.id);
    const name = parent
      ? [parent.title, item.series_display_name || item.series_code || item.title].filter(Boolean).join(' · ')
      : item.title || '未命名案件';
    const old = existing?.get(item);
    const record = old?.name === name ? old : project(item, id, name);
    const rank = caseHomeRank(item, visits.get(id) || [], deliveries.get(id) || [], now);
    result.push({ ...record, ...rank });
    for (const child of item.series_children || []) add(child, item);
  }
  for (const item of snapshot?.cases?.active || []) add(item);
  return result.sort((a, b) => b.score - a.score);
}

function caseHomeParseQuery(query) {
  let source = String(query || '').normalize('NFKC').trim();
  const field = /(?:(?:经办|承办|执行)?法官|书记员|仲裁员|(?:仲裁)?秘书)(?:的?\s*(?:联系电话|电话|联系方式|姓名))?|审理法院|执行法院|仲裁机构|审理机构|法院|案号|(?:所有|全部|全体)?当事人|被上诉人|上诉人|被申请执行人|申请执行人|被执行人|被申请人|申请人|委托人|原告|被告|第三人|联系电话|电话/g;
  const fields = [...source.matchAll(field)];
  const match = fields.find(m => m.index + m[0].length === source.length) ||
    fields.find(m => m.index === 0 && /\s/.test(source[m[0].length] || ''));
  const word = match?.[0].replace(/[\s的]/g, '') || '';
  let key = '';
  const phone = /电话|联系方式/.test(word);
  if (/书记员|秘书/.test(word)) key = phone ? 'cphone' : 'clerk';
  else if (/法官|仲裁员/.test(word)) key = phone ? 'jphone' : 'judge';
  else if (/法院|机构/.test(word)) key = 'court';
  else if (/当事人/.test(word)) key = 'parties';
  else if (phone) key = 'phones';
  else if (word) key = word === '案号' ? 'no' : 'party';
  if (match) source = (source.slice(0, match.index) + ' ' + source.slice(match.index + match[0].length)).trim().replace(/的$/, '');
  const qualifier = source.match(/(?:^|\s)(诉前财产保全|财产保全|执行异议|执行复议|恢复执行|再审审查|一审|二审|再审|仲裁|执行|保全)(?=\s|$)/)
    || source.match(/(一审|二审|再审|仲裁|执行|保全)$/);
  const stage = qualifier?.[1] || (/^执行/.test(word) ? '执行' : '');
  if (qualifier) source = source.slice(0, qualifier.index) + ' ' + source.slice(qualifier.index + qualifier[0].length);
  const parts = source.split(/[\s,、]+/).map(caseHomeNorm).filter(Boolean);
  return { key, word, stage, parts };
}

function caseHomeSearch(records, rawQuery) {
  const f = caseHomeParseQuery(rawQuery);
  const found = [];
  const typed = String(rawQuery || '').trim();
  const series = new Set();
  for (const c of records) {
    if (!typed) {
      const group = String(c.raw.parent_series_id || c.id);
      if (series.has(group)) continue;
      series.add(group);
      found.push({ c, inds: c.numbers.map((_, i) => i) });
      continue;
    }
    // 只在搜索中放宽“某某公司”简称，不合并案件，不据此自动关联文书。
    const pending = f.parts.filter(token => !c.search.some(value => value.includes(token) ||
      (token.length >= 4 && token.endsWith('公司') && value.endsWith('公司') && value.includes(token.slice(0, -2)))));
    const inds = [];
    c.numbers.forEach((n, i) => {
      if (f.stage && !n.stage.includes(f.stage)) return;
      if (pending.every(token => n.search.some(value => value.includes(token)))) inds.push(i);
    });
    if (inds.length) found.push({ c, inds });
  }
  return { f, found };
}

function caseHomeValue(n, f) {
  if (!n) return '';
  if ((n.arbitration && /法官|书记员|法院/.test(f.word)) || (!n.arbitration && /仲裁员|秘书|仲裁机构/.test(f.word))) return '';
  if (f.key === 'parties') return n.parties.map(p => p.role + '　' + p.name).join('\n');
  if (f.key === 'party') {
    return n.parties.filter(p => f.word === '委托人' ? p.client : p.role === f.word).map(p => p.name).join('、');
  }
  if (f.key === 'phones') return n.contacts.filter(c => c.phone).map(c => [c.label, c.name, c.phone].filter(Boolean).join('　')).join('\n');
  return n[f.key || 'no'] || '';
}
