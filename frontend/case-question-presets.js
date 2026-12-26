// Shared by AI Enhance and the WorkBuddy task composer.
const CASE_HUB_QUESTIONS = {
  'kb-views': {
    group: 'views', title: '知识库观点', sources: '知识库 · 案件文件', kinds: ['knowledge', 'files'],
    requiredKinds: ['knowledge'],
    question: '检索与本案争议焦点相关的知识库文章，归纳正反双方观点并形成报告。',
  },
  'fada-views': {
    group: 'views', title: '法答网观点', sources: '法答网 · 案件文件', kinds: ['fada', 'files'],
    requiredKinds: ['fada'],
    question: '检索与本案争议焦点相关的法答网精选问答，归纳正反双方观点并形成报告。',
  },
  'compare-views': {
    group: 'views', title: '对照两库观点', sources: '知识库 · 法答网 · 案件文件', kinds: ['knowledge', 'fada', 'files'],
    requiredKinds: ['knowledge', 'fada'],
    question: '检索与本案争议焦点相关的知识库文章及法答网精选问答，归纳正反双方观点，列明分歧及其依据。',
  },
  'public-cases': {
    group: 'cases', title: '检索支持类案', sources: '公开案例 · 知识库 · 法答网 · 案件文件',
    kinds: ['knowledge', 'fada', 'files', 'publicweb'], requiredKinds: ['publicweb'], caseSide: true,
    question: '基于互联网检索支持原告观点的类案，并形成案例检索报告。注明能够核验的案号、争点和裁判理由。',
  },
  'database-cases': {
    group: 'cases', title: '联合检索类案', sources: '公开案例 · 专业案例库（需勾选） · 知识库 · 法答网 · 案件文件',
    kinds: ['knowledge', 'fada', 'files', 'publicweb'], requiredKinds: ['publicweb'], caseSide: true, keepMcp: true,
    question: '基于互联网及已勾选的专业法律数据库，检索支持原告观点的类案，按争点对照案例，并注明各条结论的出处。',
  },
  'adverse-cases': {
    group: 'cases', title: '排查不利类案', sources: '公开案例 · 知识库 · 法答网 · 案件文件',
    kinds: ['knowledge', 'fada', 'files', 'publicweb'], requiredKinds: ['publicweb'], caseSide: true,
    question: '检索不利于原告观点的公开类案，说明不利理由、与本案的事实差异以及可补强的证据。',
  },
  'issue-evidence': {
    group: 'preparation', title: '列出争点与证据缺口', sources: '案件文件', kinds: ['files'],
    question: '仅依据本案材料列出争议焦点、双方主张、现有证据与对应出处，并标注仍待核实或补充的材料。',
  },
  'research-brief': {
    group: 'preparation', title: '生成争点研究提纲', sources: '知识库 · 法答网 · 公开案例 · 案件文件',
    kinds: ['knowledge', 'fada', 'files', 'publicweb'], requiredKinds: ['knowledge', 'fada', 'publicweb'], caseSide: true,
    question: '结合案件材料、知识库及法答网梳理核心争点，并检索支持原告观点的公开类案。按争点列明现有证据、法律依据、裁判要点及待核实事项。',
  },
  'knowledge-pack': {
    group: 'preparation', title: '导出研究知识包', sources: '知识库 · 法答网 · 案件文件',
    kinds: ['knowledge', 'fada', 'files'], exportPack: true,
    question: '从所选来源检索与本案争议相关的内容，将文章或问答原文导出为知识包。',
  },
};
const CASE_HUB_QUESTION_GROUPS = {views: '观点梳理', cases: '类案检索', preparation: '研究与导出'};
const CASE_HUB_SIDE_PATTERN = /(支持|不利于)(原告|被告)观点/;
