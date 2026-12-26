
const ASK_MCP_SOURCE_LABELS = {
  aluris: '法随·案例库',
  national_law: '国家法规库',
  yuandian_case: '元典·案例库',
  yuandian_law: '元典·法律法规',
  pkulaw_case: '北大法宝·案例库',
  pkulaw_law: '北大法宝·法律法规',
  qcc_company: '企查查·企业信息',
  qcc_history: '企查查·历史信息',
  qcc_executive: '企查查·董监高画像',
  qcc_risk: '企查查·司法风险',
  qcc_case: '企查查·司法案例',
  qcc_law: '企查查·法律法规',
  finchina: '万得财汇',
  quark_drive: '夸克网盘',
  qq_mail: 'QQ邮箱',
  qq_exmail: '腾讯企业邮箱',
  netease_exmail: '网易企业邮箱',
};

const ASK_CASE_HUB_MCP_SOURCES = new Set([
  'aluris', 'national_law', 'yuandian_case', 'yuandian_law',
  'pkulaw_case', 'pkulaw_law', 'qcc_case', 'qcc_law',
]);
let askMcpRoutingAllowed = null;
let askMcpRoutingRequest = null;

const ASK_CAPABILITY_ITEMS = [
  { type:'strategy', group:'问题分类与分流', icon:'router', title:'问题分类与短路', desc:'先识别元信息、闲聊、精确法条、案例、法规和整合型任务，决定是否检索及进入哪条路径。', trigger:'收到任何用户问题', path:'特殊问题短路 → 意图识别 → 选择检索链', tags:['分类','优先级'] },
  { type:'strategy', group:'问题分类与分流', icon:'router', title:'证据组装与答案约束', desc:'将本地文章、已审核知识与外部检索结果分区组装，并执行引用、完整性和禁止补写规则。', trigger:'检索阶段完成后', path:'证据预算 → 来源分区 → 提示规则 → 引用核验', tags:['证据','生成'] },
  { type:'strategy', group:'检索策略', icon:'scope', title:'范围约束检索', desc:'按全库、文章、标签、目录、领域、作者或案件文件限定证据范围。', trigger:'选择特定知识范围时', path:'限定范围 → 全文分段 → 相关度排序', tags:['本地知识库','范围'] },
  { type:'strategy', group:'检索策略', icon:'terms', title:'法律关键词扩展', desc:'识别法条编号、法律合成词与同义表达，减少口语提问造成的漏检。', trigger:'法律概念或条文问答', path:'分词 → 合成词 → 精确词优先', tags:['关键词','法条'] },
  { type:'strategy', group:'检索策略', icon:'case', title:'分层案例检索', desc:'优先指导性、入库、公报与高层级法院案例，再补充事实相似裁判。', trigger:'案例、判例、裁判观点问题', path:'争点提炼 → 权威分层 → 详情核验', tags:['案例','权威性'] },
  { type:'strategy', group:'检索策略', icon:'parallel', title:'语义与关键词双路召回', desc:'语义检索理解争点，关键词检索锁定案号、条号和关键原文。', trigger:'复杂或表述不确定的问题', path:'语义召回 ∥ 关键词召回 → 去重', tags:['并行','召回'] },
  { type:'strategy', group:'检索策略', icon:'entity', title:'企业实体识别', desc:'从自然语言中提取企业和人员名称，再选择工商、股权或风险能力。', trigger:'企业信息与主体核验', path:'实体提取 → 意图判断 → 专项查询', tags:['企业','实体'] },
  { type:'strategy', group:'检索策略', icon:'verify', title:'原文与效力核验', desc:'核对法规名称、条号、效力状态，以及案例案号、法院和来源链接。', trigger:'所有外部法律检索', path:'结果召回 → 详情读取 → 字段核验', tags:['核验','可追溯'] },
  { type:'strategy', group:'检索策略', icon:'files', title:'案件材料问答', desc:'只在所选本地文件或案件资料中检索，并可按需补充权威法律来源。', trigger:'添加本地文件或案件文件', path:'解析文件 → 段落索引 → 证据回答', tags:['文件','案件'] },
  { type:'strategy', group:'检索策略', icon:'router', title:'AI 工具路由', desc:'读取可用工具清单，根据问题选择最多数个互补调用并校验参数。', trigger:'综合问答自动调用 MCP', path:'能力发现 → 调用规划 → 参数校验', tags:['MCP','自动选择'] },
  { type:'tool', group:'法律法规', icon:'law', title:'国家法规库', desc:'查询国家法律法规数据库中的现行法条与官方原文。', trigger:'法条原文、现行规定、效力核验', path:'法规识别 → 官方库检索 → 原文返回', tags:['官方','法规'], source:'national_law' },
  { type:'tool', group:'法律法规', icon:'law', title:'元典·法律法规', desc:'检索元典法律法规的语义结果、关键词结果与法规详情。', trigger:'法规比较、条文定位', path:'语义/关键词 → 详情核验', tags:['元典','法规'], source:'yuandian_law' },
  { type:'tool', group:'法律法规', icon:'law', title:'北大法宝·法律法规', desc:'查询北大法宝现行法规、法条原文及效力信息。', trigger:'专业法规与精确条文检索', path:'双路检索 → 条文详情', tags:['北大法宝','法规'], source:'pkulaw_law' },
  { type:'tool', group:'法律法规', icon:'law', title:'企查查·法律法规', desc:'检索法规法条并保留可回溯的引用来源。', trigger:'法规与企业场景交叉问题', path:'语义召回 → 关键词定位', tags:['企查查','法规'], source:'qcc_law' },
  { type:'tool', group:'司法案例', icon:'case', title:'法随·案例库', desc:'检索权威案例库，提取裁判要旨并检查可用原文链接。', trigger:'真实案例、裁判规则检索', path:'争点 → 权威案例 → 来源检查', tags:['法随','案例'], source:'aluris' },
  { type:'tool', group:'司法案例', icon:'case', title:'元典·案例库', desc:'分层检索普通与权威案例，并调用详情接口核验内容。', trigger:'分层案例与事实相似案例', path:'分层召回 → 入选 → 详情核验', tags:['元典','案例'], source:'yuandian_case' },
  { type:'tool', group:'司法案例', icon:'case', title:'北大法宝·案例库', desc:'并行执行语义与关键词案例检索，获取裁判内容与要点。', trigger:'案号、争点、裁判观点', path:'双路召回 → 案例详情', tags:['北大法宝','案例'], source:'pkulaw_case' },
  { type:'tool', group:'司法案例', icon:'case', title:'企查查·司法案例', desc:'并行查询普通案例和权威案例，辅助核验主体涉诉裁判。', trigger:'企业关联案例或类案检索', path:'普通案例 ∥ 权威案例', tags:['企查查','案例'], source:'qcc_case' },
  { type:'tool', group:'企业信息', icon:'company', title:'企查查·企业信息', desc:'核验工商登记、股权结构、实际控制人与企业基础信息。', trigger:'企业主体与关联关系查询', path:'主体解析 → 工商/股权专项查询', tags:['企查查','工商'], source:'qcc_company' },
  { type:'tool', group:'企业信息', icon:'history', title:'企查查·历史信息', desc:'查询历史工商变更、历史任职与投资记录，并支持多企业沿革对比。', trigger:'历史工商登记、历史沿革、变更记录', path:'主体拆分 → 历史变更/任职 → 分组比对', tags:['企查查','历史'], source:'qcc_history' },
  { type:'tool', group:'企业信息', icon:'people', title:'企查查·董监高画像', desc:'查询现任与历史董监高任职、对外任职和人员交叉关系。', trigger:'主要人员、任职、交叉任职', path:'主体拆分 → 人员任职 → 交集核验', tags:['企查查','任职'], source:'qcc_executive' },
  { type:'tool', group:'企业信息', icon:'risk', title:'企查查·司法风险', desc:'扫描涉诉、失信、执行与信用风险信息。', trigger:'诉讼风险与履约能力调查', path:'主体解析 → 风险分类查询', tags:['企查查','风险'], source:'qcc_risk' },
  { type:'tool', group:'企业信息', icon:'chart', title:'万得财汇', desc:'核验企业画像、财务线索与多维风险数据。', trigger:'企业综合尽调与风险画像', path:'企业识别 → 多工具规划 → 汇总', tags:['万得财汇','尽调'], source:'finchina' },
  { type:'tool', group:'文件与通信', icon:'files', title:'夸克网盘', desc:'在用户授权的网盘范围内检索文件和文件夹，并将结果作为外部资料来源。', trigger:'网盘文件检索或指定文件夹范围', path:'范围约束 → 网盘检索 → 文件内容核验', tags:['夸克网盘','文件'], source:'quark_drive' },
  { type:'tool', group:'文件与通信', icon:'files', title:'QQ邮箱', desc:'在已授权的 QQ 邮箱中检索邮件和附件信息，保留邮件来源和时间线。', trigger:'邮件、发票或邮箱材料检索', path:'邮件检索 → 附件定位 → 来源整理', tags:['QQ邮箱','邮件'], source:'qq_mail' },
  { type:'tool', group:'文件与通信', icon:'files', title:'腾讯企业邮箱', desc:'在已授权的企业邮箱中检索邮件和附件信息，保留企业邮件来源。', trigger:'企业邮件、发票或往来材料检索', path:'邮件检索 → 附件定位 → 来源整理', tags:['企业邮箱','邮件'], source:'qq_exmail' },
  { type:'tool', group:'文件与通信', icon:'files', title:'网易企业邮箱', desc:'在已授权的网易企业邮箱中检索邮件和附件信息，保留企业邮件来源。', trigger:'网易企业邮件、发票或往来材料检索', path:'邮件检索 → 附件定位 → 来源整理', tags:['网易企业邮箱','邮件'], source:'netease_exmail' },
];

let askCapabilityFilter = 'all';
let askStrategyState = {
  active: null, draft: null, original: '', mode: 'view', dirty: false,
  selectedTitle: '问题分类与短路', versions: [], validation: null,
};

const ASK_STRATEGY_DETAILS = {
  '问题分类与短路': {
    code:'FLOW-00 · CLASSIFICATION', summary:'所有问题先经过固定优先级的分类。能够直接确定的任务先短路，避免不必要检索和模型自由判断。',
    inputs:['用户原始问题','案例检索开关','当前资料范围与来源模式'],
    rules:['第一层识别知识库元信息问题与日常闲聊；这两类不进入普通法律资料检索。','案例检索开关只对非元信息、非闲聊问题生效；开启后同时将 case_intent、law_intent 设为 true。','案例意图词：案例、类案、裁判、判决、判例、案号、法院观点、司法实践、支持与不支持、相反观点、裁判要旨。','法规意图词：法律、法规、法条、规定、条文、司法解释、效力、原文。','整合型关键词：整理、汇总、列举、全部、所有、梳理、总结、归纳、有哪些、相关规定、原文等。','若为“某法第 N 条原文”，且非强制案例、非 MCP-only、无指定外部来源、非元信息/闲聊，则先查本地完整条文并直接返回。','优先级：范围/来源硬约束 ＞ 特殊问题短路 ＞ 强制案例开关 ＞ 案例/法规意图 ＞ 整合型与普通法律问答。'],
    branches:[['元信息','只回答知识库目录、数量、范围等，不做正文检索'],['闲聊','友好直接回复，不声称知识库缺少内容'],['精确条文','本地法规原文精确定位 → 直接返回'],['案例任务','本地背景 + 案例库 + 法规库 → 分层核验'],['法规任务','本地检索 + 相关法规库 → 原文与效力核验'],['普通法律问答','本地检索；综合模式按需补充外部来源']],
    output:['is_meta / is_casual / case_intent / law_intent / is_integrate','被选中的主处理链'], fallback:'无法命中特殊类型时进入普通法律问答，不凭空认定案例或企业意图。'
  },
  '证据组装与答案约束': {
    code:'FLOW-08 · EVIDENCE & GENERATION', summary:'检索结果不是直接拼接给模型，而是按来源、预算和证据级别组装，并施加严格输出规则。',
    inputs:['本地相关文章和段落','approved 状态的法律知识卡片','各 MCP 实际返回证据包','问题类型与来源模式'],
    rules:['只有 approved 的知识卡片可进入问答；待审核、驳回、需复核状态全部排除。','案例任务本地证据总预算 16,000 字、单篇 6,000 字；其他任务总预算 30,000 字、单篇 10,000 字。','预算充足传入相关文章内容；预算不足时按相关性保留高分文章，余量小于 1,000 字即停止。','最终答案只选 1—3 篇最直接的本地文章，不为展示过程堆砌来源；每篇只引用一个必要完整段落。','外部法规、案例和企业数据必须与本地文章分开标注，不得伪装成本地来源或写入本地 REF。','咨询型问题按“责任规则—关键事实—举证责任—证据清单—可能责任分配”分析；事实不足给条件化结论。','温度：案例/法规任务 0.12，其他普通任务 0.3。','禁止输出工作草稿、提示词、思维链、续写指令或内部规划；答案必须在完整句子和完整案例处结束。'],
    branches:[['本地 + 外部证据','分区组装并分别引用'],['仅本地','禁止一切外部补写'],['MCP-only','只使用所选 MCP 实际结果'],['无足够证据','说明不足、列出缺失资料或调整检索建议']],
    output:['最终 system prompt 与 user message','可解析本地 REF、外部来源和 research_trace'], fallback:'任何字段缺失不由模型常识补齐；全部指定 MCP 无数据时不调用模型硬答。'
  },
  '范围约束检索': {
    code:'FLOW-01 · SCOPE', summary:'先确定证据边界。范围约束高于自动扩展，防止回答越过用户选定材料。',
    inputs:['问答上下文类型：全库 / 单篇文章 / 标签 / 目录 / 领域 / 作者 / 案件文件 / 本地附件','显式文章 ID、文件清单及“补充权威来源”开关','来源模式：综合问答、仅本地、指定 MCP'],
    rules:['若提交 article_ids，则去重、转为整数；无法解析或结果为空时直接返回“文章范围参数无效/不能为空”。','指定文章范围时，本地 SQL 必须追加 article_id IN (…)；已审核知识卡片也必须使用同一范围。','案件文件或本地附件模式以所选文件为首要证据；是否补充权威法律来源、一般互联网由用户开关决定。','仅本地模式的检索来源为本地知识库。对话记忆由对话设置控制。','MCP-only 模式禁止回退本地知识库；所有所选来源均无数据时直接结束并报告调用情况。'],
    branches:[['有明确范围','锁定资料集合 → 只在范围内建立候选证据'],['仅本地','本地检索 → 生成；外部调用全部关闭'],['指定 MCP','只路由到所选来源；无结果不回退'],['综合问答','本地检索 + 根据意图自动补充相关 MCP']],
    output:['knowledge_scope 写入执行进度','形成 scoped_ids / mcp_only / local_only 等后续硬约束'], fallback:'范围值非法时不猜测，直接中止并提示修正。'
  },
  '法律关键词扩展': {
    code:'FLOW-02 · QUERY NORMALIZATION', summary:'把用户原话转成可检索词，但保留原问题供最终判断，避免关键词替代真实问题。',
    inputs:['用户原始问题','中文分词结果','精确法条定位符'],
    rules:['清除标点和通用问句词；保留法律专业词，普通词长度至少 2 字。','使用 jieba 精确分词；失败时回退为空格分词。','将相邻 2—3 个词拼接，补全“取回+权”“行政+诉讼+法”等被切断的合成词。','识别“第100条/第一百条”等条号并互转，条号定位词排在普通分词之前。','最终关键词去重并限制为 20 个；段落检索的查询词限制为 16 个。','别名扩展：一审→第一审、二审→第二审、再审→审判监督程序；上诉期限问题补充“判决书送达/裁定书送达”等定位词。'],
    branches:[['明确条号','进入精确条文直达，优先级最高'],['有完整法律短语','保留原词并给予高权重'],['分词结果为空','使用清洗后问题前 10 字兜底']],
    output:['final_keywords：最多 20 个','provision_locators：中/阿拉伯数字条号集合'], fallback:'不生成用户未表达的实体、案号或法律结论。'
  },
  '分层案例检索': {
    code:'FLOW-05 · CASE RESEARCH', summary:'当问题具有案例意图或用户强制开启案例检索时，按权威等级、争点相关性和详情可核验性筛选。',
    inputs:['案例意图词：案例、类案、裁判、判决、判例、案号、法院观点、司法实践、正反观点、裁判要旨','“案例检索”强制开关','用户指定的法院、地域、时间与观点'],
    rules:['强制案例检索仅在非元信息、非闲聊问题中生效，并同时开启案例意图与法规意图。','先从问题中解析法院层级（最高/高级/中级/基层）、地域、审判程序等筛选条件，作为硬约束；“或其他省”等表述视为地域不限但层级约束保留。','案例排序固定为：指导案例＞参考案例＞普通最高院案例＞广东高院案例＞其他高院案例＞其他法院案例；用户指定法院层级或地域时，符合筛选条件的案例整体优先于更高权威层级但不符合筛选条件的案例。','只有事实、诉讼请求和裁判理由均命中核心争点，才能归为“直接支持”；其余标为“限制/反向”或“仅类比”。','优先提供 4—8 件最直接且已核验案例，禁止为凑数加入旁支案例。','符合筛选条件且事实同型的案例作为首要依据；事实同型但层级或地域不符的单独成组并明确标注“不符合筛选条件”，不得混排或充当主要结论；未命中任何符合筛选条件的案例必须明示。','每案至少核验案号、法院、日期、程序/终审状态、关键事实、处理结果、支持命题和适用边界。','元典只有已调用详情接口且证据类型为裁判文书分析过程字段/普通案例全文片段时，才能作为详情原文引用。'],
    branches:[['强制案例检索','生成完整案例检索报告；本地背景预算压缩为 16,000 字'],['普通案例意图','自动调用可用案例库，补充法规依据'],['用户指定 MCP','只在所选案例库内检索，不跨源补全']],
    output:['按观点和权威层级组织的案例清单','检索局限、时际法与个案差异'], fallback:'指定层级未命中必须明示，不用低层级案例静默替代。'
  },
  '语义与关键词双路召回': {
    code:'FLOW-04 · DUAL RETRIEVAL', summary:'同时处理“意思相近”和“文字精确”两类命中，之后去重并进入详情核验。',
    inputs:['用户原话','扩展关键词与精确条号','来源公布的语义/关键词工具'],
    rules:['语义路负责发现事实和争点相近结果；关键词路负责案号、法条、专名和原文定位。','北大法宝案例、企查查案例并行执行两路检索；法规源同时使用语义召回与关键词定位。','案例按案号优先、无案号时按案名去重；法规按名称、条号和效力状态核对。','双路结果不能相互补写缺失字段，只能合并各自实际返回的信息。'],
    branches:[['两路均命中','合并 → 去重 → 详情核验'],['仅一路命中','保留并标注证据类型'],['均无命中','进入来源失败/无结果规则']],
    output:['去重后的候选集合','每条结果的来源和证据类型'], fallback:'不把检索摘要伪装成裁判文书原文。'
  },
  '企业实体识别': {
    code:'FLOW-03 · ENTITY ROUTING', summary:'企业类来源在调用前先做轻量实体与意图规划，规划结果不参与最终法律判断。',
    inputs:['用户原话中的企业全称、统一社会信用代码、人员姓名','所选企业信息 / 风险 / 财汇来源'],
    rules:['只提取用户明确说出的企业和人员，不得猜测、联想或补全。','intent 只允许 company_profile、related_companies、company_risk。','询问负责人、法定代表人或经营者还经营/任职/关联/控制哪些企业时，强制归类 related_companies。','规划模型温度为 0，最多 240 tokens，只接受合法 JSON；失败返回空规划。','企业信息、司法风险和财汇只有显式选择对应来源时才调用。'],
    branches:[['有企业主体','构造规范查询 → 调用专项工具'],['人员关联企业','人员 + related_companies 专用路径'],['无法可靠提取','保留用户原话，不自行补全实体']],
    output:['company_name / person_name / intent','供专项 MCP 使用的规范查询文本'], fallback:'实体识别失败不制造主体；单源模式由来源返回可操作错误。'
  },
  '原文与效力核验': {
    code:'FLOW-07 · VERIFICATION', summary:'所有外部材料在进入答案前检查身份字段、证据类型与可追溯链接。',
    inputs:['法规与案例检索结果','详情接口结果','来源链接和效力字段'],
    rules:['法规必须写明全称、条号、效力状态和链接；未返回的条文或效力不得用模型记忆补写。','案例必须核对案名、案号、法院、日期、程序状态、关键事实、处理结果和链接。','字段缺失统一写“检索结果未提供”；无法确认生效状态写“生效状态未核”。','引用逐字原文必须与证据类型一致；摘要、裁判要旨和检索片段不得标成全文原文。','企业风险零条目只能写“未发现公开记录”，不得断言“一定没有”。','结构化数值保留来源原始精度。'],
    branches:[['详情核验成功','允许作为直接证据'],['只有摘要','降级标注证据类型和局限'],['来源链接不可用','保留结果但提示正式使用前核验']],
    output:['可引用证据包','缺失字段与核验状态'], fallback:'宁缺毋滥，不使用未核实信息补齐完整度。'
  },
  '案件材料问答': {
    code:'FLOW-01B · FILE EVIDENCE', summary:'对用户指定文件做封闭或半封闭证据问答，并保持材料与外部法律依据的来源边界。',
    inputs:['本地上传文件或案件文件','文件数量','权威来源/一般互联网开关'],
    rules:['解析文件并建立段落级检索上下文；文件本身是事实证据，外部法规和案例是法律依据。','未开启权威来源时，不用外部内容补写文件中不存在的事实。','回答必须区分“材料记载”“法律评价”和“尚待证明事实”。','案件资料问答复用主问答的检索、续写与引用核验流程，但范围固定在关联材料。'],
    branches:[['仅文件','封闭材料问答'],['文件 + 权威来源','材料事实 + 外部法条/案例评价'],['解析失败','明确指出无法读取的文件']],
    output:['基于文件段落的事实整理','必要时附独立的权威法律依据'], fallback:'缺少材料时给出待补证清单，不推定事实成立。'
  },
  'AI 工具路由': {
    code:'FLOW-03B · MCP ROUTER', summary:'综合问答中先发现能力，再由轻量模型选择相关工具，最后执行白名单与参数校验。',
    inputs:['用户原始问题','MCP tools/list 返回的实时工具清单','用户允许的来源集合'],
    rules:['工具清单缓存 600 秒；只使用服务实际公布且有名称的工具。','规划器温度为 0，12 秒超时；只可输出 calls JSON。','默认最多选择 4 个互补工具，硬上限 8；禁止重复工具。','工具名必须存在于实时清单，参数必须存在于 inputSchema，必填参数缺失则丢弃该调用。','用户指定的参数覆盖值优先；排除工具不得调用。','显式选择多个 MCP 时，AI 只能在允许来源中二次路由；显式单选则直接保留该源。'],
    branches:[['综合问答','按意图自动选择 MCP 来源'],['显式多选','仅在选中集合内挑选相关来源'],['显式单选','不再跨源路由'],['规划失败','不执行虚构调用，继续其他可用路径']],
    output:['经校验的工具名与参数列表','实际路由来源写入执行轨迹'], fallback:'工具不可用或无有效调用时，不伪造调用结果。'
  }
};

const ASK_TOOL_DETAILS = {
  national_law:{code:'TOOL-LAW-01',rules:['案例或法规意图可自动触发；指定文章范围、闲聊、仅本地时不自动调用。','返回现行或待生效法规原文，核验法规名称、条号、效力和官方出处。','单源调用失败返回 502；混合模式失败不阻断本地回答。']},
  yuandian_law:{code:'TOOL-LAW-02',rules:['法规或案例意图可自动触发，top_k=6。','识别法规名、条号、效力状态；检索现行及尚未生效法规。','任何未展示条文禁止补写。']},
  pkulaw_law:{code:'TOOL-LAW-03',rules:['法规或案例意图可自动触发，top_k=8。','并行现行法规语义检索、关键词检索及指定条文查询。','核对实际返回的法规字段与时效状态。']},
  qcc_law:{code:'TOOL-LAW-04',rules:['当前仅显式选择时调用，top_k=6。','语义召回与关键词定位双路检索。','引用必须保留法规名称、条号、效力状态与来源。']},
  aluris:{code:'TOOL-CASE-01',rules:['案例意图或强制案例检索可自动触发，默认 top_k=6。','结构化案例检索时提炼争点并核验可用原文链接。','完整案名查询额外以最高院公报官网精确校验。']},
  yuandian_case:{code:'TOOL-CASE-02',rules:['案例意图可自动触发，候选 top_k=10。','执行分层召回、候选入选和详情接口核验。','只有符合详情证据类型的内容可作为详情原文引用。']},
  pkulaw_case:{code:'TOOL-CASE-03',rules:['案例意图可自动触发，候选 top_k=10。','语义与关键词并行，按案号/案名去重。','只引用实际返回的案名、案号、法院、事实、观点和链接。']},
  qcc_case:{code:'TOOL-CASE-04',rules:['当前仅显式选择时调用，top_k=8。','普通案例与权威案例并行，按案号和标题去重。','未返回法院、日期或详情字段不得补写。']},
  qcc_company:{code:'TOOL-COMPANY-01',rules:['仅显式选择时调用；调用前先做企业实体与意图规划。','按诉求选择工商、开票、联系方式、年报、股权、财务等专项能力。','只引用实际返回字段，数值保持原始精度。']},
  qcc_history:{code:'TOOL-COMPANY-02',rules:['历史工商、历史登记、变更记录或沿革问题自动触发；多企业问题按主体拆分。','每个主体单独读取历史变更、历史任职或投资记录，再交给答案层做集合比对。','历史字段未返回时必须明确标注缺失，不能把缺失写成没有。']},
  qcc_executive:{code:'TOOL-COMPANY-03',rules:['主要人员、董监高、任职或交叉任职问题自动触发；多企业问题按主体拆分。','同时保留姓名、职务和时间信息；同名人员只有在登记链条能够对应时才可认定为同一人。','当前任职与历史任职必须分开表述。']},
  qcc_risk:{code:'TOOL-COMPANY-04',rules:['仅显式选择时调用；按诉求从当前风险工具清单选择专项能力。','整理失信、被执行、裁判文书、立案等实际调用维度。','零结果只能表述为未发现公开记录。']},
  finchina:{code:'TOOL-COMPANY-05',rules:['仅显式选择时调用；先解析企业主体。','读取能力清单，按诉求选择二级专项工具。','只陈述已调用维度、工商画像、事件摘要及来源风险级别。']},
  quark_drive:{code:'TOOL-FILE-01',rules:['仅在用户选择夸克网盘来源或对应 Skill 时调用。','严格遵守用户选择的文件夹范围；未选择范围时才允许按问题检索整个网盘。','答案必须保留文件名称、路径或链接等实际返回的来源信息。']},
  qq_mail:{code:'TOOL-MAIL-01',rules:['仅在用户选择 QQ 邮箱来源时调用。','按用户问题检索邮件及附件，并保留发件人、时间和主题等实际返回字段。','未返回的邮件正文、附件内容或时间不得由模型补写。']},
  qq_exmail:{code:'TOOL-MAIL-02',rules:['仅在用户选择腾讯企业邮箱来源时调用。','按用户问题检索企业邮件及附件，并保留实际返回的来源信息。','未返回的邮件正文、附件内容或时间不得由模型补写。']},
  netease_exmail:{code:'TOOL-MAIL-03',rules:['仅在用户选择网易企业邮箱来源时调用。','按用户问题检索网易企业邮件及附件，并保留实际返回的来源信息。','未返回的邮件正文、附件内容或时间不得由模型补写。']}
};

function askCapabilityIcon(name) {
  const paths = {
    scope:'<circle cx="8" cy="8" r="5.2"/><path d="M8 4.5v7M4.5 8h7"/>', terms:'<path d="M3 4h10M3 8h7M3 12h5"/>', case:'<path d="M3 5h10M5 3v10M11 3v10M3 11h10"/>', parallel:'<path d="M3 4h4l2 8h4M3 12h4l2-8h4"/>', entity:'<circle cx="8" cy="5" r="2.3"/><path d="M3.5 13c.5-3 2-4.2 4.5-4.2s4 1.2 4.5 4.2"/>', verify:'<path d="M3 8l3 3 7-7"/>', files:'<path d="M2.5 4.5h4l1.3 1.5h5.7v7h-11z"/>', router:'<circle cx="4" cy="4" r="1.3"/><circle cx="12" cy="4" r="1.3"/><circle cx="8" cy="12" r="1.3"/><path d="m5 5 2.2 5.5M11 5l-2.2 5.5M5.5 4h5"/>', law:'<path d="M4 3h8v10H4zM6 6h4M6 9h4"/>', company:'<path d="M3 13V5h6v8M9 8h4v5M5.5 7h1M5.5 10h1M11 10h.5"/>', history:'<circle cx="8" cy="8" r="5.3"/><path d="M8 5v3.3l2.2 1.5M4.2 3.8 3 3.5l.3 1.2"/>', people:'<circle cx="6" cy="5.5" r="2"/><circle cx="11.2" cy="6.3" r="1.6"/><path d="M2.8 13c.4-2.5 1.6-3.7 3.5-3.7s3.1 1.2 3.5 3.7M9.1 12.8c.3-1.8 1.1-2.8 2.5-2.8 1.3 0 2.2.9 2.5 2.8"/>', risk:'<path d="m8 2 6 11H2zM8 6v3M8 11.5h.01"/>', chart:'<path d="M3 13V9h2v4M7 13V5h2v8M11 13V3h2v10"/>'
  };
  return `<svg viewBox="0 0 16 16" fill="none" aria-hidden="true">${paths[name] || paths.router}</svg>`;
}

function renderAskCapabilityMap() {
  const catalog = document.getElementById('ask-capability-catalog');
  if (!catalog) return;
  const counts = {
    all: ASK_CAPABILITY_ITEMS.length,
    strategy: ASK_CAPABILITY_ITEMS.filter(item => item.type === 'strategy').length,
    tool: ASK_CAPABILITY_ITEMS.filter(item => item.type === 'tool').length,
  };
  Object.entries(counts).forEach(([type, count]) => {
    const button = document.querySelector(`[data-capability-filter="${type}"]`);
    const countEl = button?.querySelector('span');
    if (countEl) countEl.textContent = String(count);
  });
  const query = (document.getElementById('ask-capability-search')?.value || '').trim().toLowerCase();
  const selected = getSelectedAskMcpSources();
  const items = ASK_CAPABILITY_ITEMS.filter(item => {
    if (askCapabilityFilter !== 'all' && item.type !== askCapabilityFilter) return false;
    return !query || [item.title,item.desc,item.trigger,item.path,item.group,...item.tags].join(' ').toLowerCase().includes(query);
  });
  const groups = [...new Set(items.map(item => item.group))];
  catalog.innerHTML = groups.map(group => `<section class="ask-capability-group"><div class="ask-capability-group-head"><h3>${escapeHtml(group)}</h3><span>${items.filter(i => i.group === group).length} 项</span></div><div class="ask-capability-grid">${items.filter(i => i.group === group).map(item => {
    const enabled = item.type === 'strategy' || !selected.length || selected.includes(item.source);
    return `<article class="ask-capability-card" data-type="${item.type}" tabindex="0" role="button" aria-label="查看${escapeHtml(item.title)}详细规则" onclick="openAskStrategyDetail('${escapeHtml(item.title).replace(/'/g, '&#39;')}')" onkeydown="if(event.key==='Enter'||event.key===' '){event.preventDefault();openAskStrategyDetail('${escapeHtml(item.title).replace(/'/g, '&#39;')}')}"><div class="ask-capability-card-top"><span class="ask-capability-icon">${askCapabilityIcon(item.icon)}</span><span class="ask-capability-kind">${item.type === 'strategy' ? '策略' : (enabled ? '可调用' : '未选用')}</span></div><h4>${escapeHtml(item.title)}</h4><p>${escapeHtml(item.desc)}</p><dl><div><dt>触发</dt><dd>${escapeHtml(item.trigger)}</dd></div><div><dt>路径</dt><dd>${escapeHtml(item.path)}</dd></div></dl><div class="ask-capability-card-bottom"><div class="ask-capability-tags">${item.tags.map(tag => `<span>${escapeHtml(tag)}</span>`).join('')}</div><span class="ask-capability-more">详细规则 →</span></div></article>`;
  }).join('')}</div></section>`).join('') || '<div class="ask-capability-empty">没有匹配的能力或策略，请换个关键词。</div>';
}

let askCapabilityViewportListenerActive = false;

function updateAskCapabilityBounds() {
  const overlay = document.getElementById('ask-capability-overlay');
  if (!overlay || overlay.hidden) return;
  const viewportHeight = window.innerHeight || document.documentElement.clientHeight || 0;
  const viewportWidth = window.innerWidth || document.documentElement.clientWidth || 0;
  let topBoundary = 0;
  let bottomBoundary = 0;
  const tabBar = document.querySelector('.tab-bar');
  if (tabBar) {
    const style = getComputedStyle(tabBar);
    const rect = tabBar.getBoundingClientRect();
    const isVisible = style.display !== 'none' && style.visibility !== 'hidden'
      && Number(style.opacity || 1) > 0 && rect.width > 0 && rect.height > 0;
    if (isVisible) {
      const isTopNavigation = rect.top <= Math.max(8, viewportHeight * 0.08)
        && rect.bottom < viewportHeight * 0.5;
      const isBottomNavigation = rect.bottom >= viewportHeight - Math.max(8, viewportHeight * 0.08)
        && rect.top > viewportHeight * 0.5;
      if (isTopNavigation) topBoundary = Math.max(0, Math.ceil(rect.bottom));
      if (isBottomNavigation) bottomBoundary = Math.max(0, Math.ceil(viewportHeight - rect.top));
    }
  }
  const safeGap = viewportWidth <= 800 ? 10 : (viewportWidth <= 1180 || viewportHeight <= 760 ? 16 : 28);
  overlay.style.top = `${topBoundary}px`;
  overlay.style.right = '0px';
  overlay.style.bottom = `${bottomBoundary}px`;
  overlay.style.left = '0px';
  overlay.style.setProperty('--ask-capability-safe-gap', `${safeGap}px`);
}

function startAskCapabilityViewportTracking() {
  if (askCapabilityViewportListenerActive) return;
  window.addEventListener('resize', updateAskCapabilityBounds, { passive: true });
  window.visualViewport?.addEventListener('resize', updateAskCapabilityBounds, { passive: true });
  askCapabilityViewportListenerActive = true;
}

function stopAskCapabilityViewportTracking() {
  if (!askCapabilityViewportListenerActive) return;
  window.removeEventListener('resize', updateAskCapabilityBounds);
  window.visualViewport?.removeEventListener('resize', updateAskCapabilityBounds);
  askCapabilityViewportListenerActive = false;
}

async function openAskCapabilityMap() {
  closeAskMcpMenu();
  const overlay = document.getElementById('ask-capability-overlay');
  if (!overlay) return;
  const selected = getSelectedAskMcpSources();
  const mode = document.getElementById('ask-capability-current-mode');
  const currentSources = askContext?.type === 'combined' ? [askCombinedSummary(askContext), ...selected.map(source => ASK_MCP_SOURCE_LABELS[source])].join(' + ') : '';
  if (mode) mode.textContent = currentSources || (askSourceMode.startsWith('direct_ai') ? '直接问 AI · 不检索知识库或 MCP'
    : selected.length ? `指定来源 · ${selected.map(source => ASK_MCP_SOURCE_LABELS[source]).join('、')}`
    : askSourceMode === 'hybrid' ? '本地知识库 + 自动 MCP'
    : document.getElementById('ask-source-mode-text')?.textContent || '仅基于本地知识库回答');
  overlay.hidden = false;
  document.body.classList.add('ask-capability-open');
  updateAskCapabilityBounds();
  startAskCapabilityViewportTracking();
  renderAskCapabilityMap();
  await loadActiveAskStrategy();
  setTimeout(() => document.getElementById('ask-capability-search')?.focus(), 80);
}

function closeAskCapabilityMap() {
  if (askStrategyState.dirty && !confirm('策略还有尚未保存的修改，确定关闭吗？')) return;
  closeAskStrategyDetail();
  stopAskCapabilityViewportTracking();
  const overlay = document.getElementById('ask-capability-overlay');
  if (overlay) {
    overlay.hidden = true;
    overlay.style.removeProperty('top');
    overlay.style.removeProperty('right');
    overlay.style.removeProperty('bottom');
    overlay.style.removeProperty('left');
    overlay.style.removeProperty('--ask-capability-safe-gap');
  }
  document.body.classList.remove('ask-capability-open');
  document.getElementById('ask-options-btn')?.focus();
}

function setAskCapabilityFilter(filter, button) {
  askCapabilityFilter = ['all','strategy','tool'].includes(filter) ? filter : 'all';
  document.querySelectorAll('[data-capability-filter]').forEach(item => item.classList.toggle('active', item === button));
  renderAskCapabilityMap();
}

function filterAskCapabilityMap() { renderAskCapabilityMap(); }

function openAskStrategyDetail(title) {
  const item = ASK_CAPABILITY_ITEMS.find(entry => entry.title === title);
  if (!item) return;
  const detail = ASK_STRATEGY_DETAILS[title] || (() => {
    const tool = ASK_TOOL_DETAILS[item.source] || {};
    return { code:tool.code || 'TOOL', summary:item.desc,
      inputs:[`用户问题及触发场景：${item.trigger}`, `当前来源模式与「${item.title}」是否允许调用`],
      rules:tool.rules || [item.desc], branches:[['满足触发条件',item.path],['未满足或未选用','跳过该来源，不产生调用']],
      output:['只保留该来源实际返回且可核验的字段'], fallback:'单源模式返回明确错误；综合模式记录失败并继续其他证据路径。' };
  })();
  document.getElementById('ask-strategy-detail-code').textContent = detail.code || '';
  document.getElementById('ask-strategy-detail-title').textContent = title;
  document.getElementById('ask-strategy-detail-summary').textContent = detail.summary || item.desc;
  const list = values => `<ol>${(values || []).map(value => `<li>${escapeHtml(value)}</li>`).join('')}</ol>`;
  document.getElementById('ask-strategy-detail-body').innerHTML = `
    <section><h4>输入与前置状态</h4>${list(detail.inputs)}</section>
    <section class="wide"><h4>具体判断与执行规则</h4>${list(detail.rules)}</section>
    <section class="wide"><h4>分支与流转</h4><div class="ask-strategy-branches">${(detail.branches || []).map((branch,index) => `<div><span>${String(index + 1).padStart(2,'0')}</span><b>${escapeHtml(branch[0])}</b><i>→</i><p>${escapeHtml(branch[1])}</p></div>`).join('')}</div></section>
    <section><h4>形成的中间结果</h4>${list(detail.output)}</section>
    <section><h4>失败与兜底</h4><p>${escapeHtml(detail.fallback || '不使用未核实内容补写。')}</p></section>`;
  const panel = document.getElementById('ask-strategy-detail');
  askStrategyState.selectedTitle = title;
  askStrategyState.mode = 'view';
  syncAskStrategyWorkspaceControls();
  panel.hidden = false;
  requestAnimationFrame(() => panel.classList.add('open'));
}

function cloneAskStrategy(value) { return JSON.parse(JSON.stringify(value)); }

async function loadActiveAskStrategy(force = false) {
  if (askStrategyState.active && !force) return askStrategyState.active;
  try {
    const response = await fetch('/api/ai-strategies/active');
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || '读取策略失败');
    askStrategyState.active = data;
    askMcpRoutingAllowed = data.config.routing.allowed_sources;
    askStrategyState.draft = cloneAskStrategy(data.config);
    askStrategyState.original = JSON.stringify(data.config);
    askStrategyState.dirty = false;
    const badge = document.getElementById('ask-strategy-version');
    if (badge) badge.innerHTML = `策略版本 <b>${escapeHtml(data.version_label)}</b> · 已生效`;
    if (data.recovery_notice) showToast(data.recovery_notice, 'warning');
    syncAskStrategyWorkspaceControls();
    return data;
  } catch (error) {
    const badge = document.getElementById('ask-strategy-version');
    if (badge) badge.innerHTML = '策略版本 <b>后端当前版本</b> · 配置页暂不可用';
    showToast(error.message || '策略配置暂不可用，AI 问答不受影响', 'warning');
    return null;
  }
}

function setAskStrategyWorkspaceMode(mode) {
  if (!['view','edit','test','versions'].includes(mode)) return;
  if (!askStrategyState.active) return void loadActiveAskStrategy(true);
  askStrategyState.mode = mode;
  if (mode === 'view') openAskStrategyDetail(askStrategyState.selectedTitle);
  else if (mode === 'edit') renderAskStrategyEditor();
  else if (mode === 'test') renderAskStrategyTester();
  else loadAskStrategyVersions();
  syncAskStrategyWorkspaceControls();
}

function syncAskStrategyWorkspaceControls() {
  const mode = askStrategyState.mode;
  ['view','edit','test','versions'].forEach(name => document.getElementById(`ask-strategy-${name === 'versions' ? 'versions' : name}-btn`)?.classList.toggle('active', mode === name));
  const save = document.getElementById('ask-strategy-save-btn');
  if (save) save.hidden = mode !== 'edit';
  const state = document.getElementById('ask-strategy-save-state');
  if (state) {
    state.className = askStrategyState.dirty ? 'dirty' : '';
    state.textContent = askStrategyState.dirty ? '尚未保存 · 不会影响当前问答' : `已保存并生效 · ${askStrategyState.active?.version_label || ''}`;
  }
}

const ASK_STRATEGY_FIELD_LABELS = {
  case_keywords:'案例关键词', law_keywords:'法规关键词', integrate_keywords:'整理汇总关键词',
  case_top_k:'案例任务召回篇数', ordinary_top_k:'普通问答召回篇数', collection_top_k:'限定范围召回篇数',
  case_total_budget:'案例任务证据总字数', ordinary_total_budget:'普通问答证据总字数', collection_total_budget:'限定范围证据总字数',
  case_per_article_limit:'案例任务单篇上限', ordinary_per_article_limit:'普通问答单篇上限', collection_per_article_limit:'限定范围单篇上限',
  max_auto_sources:'自动调用来源上限', ordinary_temperature:'普通问答稳定度', legal_temperature:'法律任务稳定度',
  ordinary_max_tokens:'普通回答长度上限', integrate_max_tokens:'整理型回答长度上限', additional_instruction:'附加回答要求',
};

function strategyKeywordEditor(field, values) {
  return `<label class="strategy-keyword-group"><b>${ASK_STRATEGY_FIELD_LABELS[field]}</b><div class="strategy-keywords">${values.map((value,index) => `<span>${escapeHtml(value)}<button type="button" onclick="removeAskStrategyKeyword('${field}',${index})" aria-label="移除关键词"><i class="apex-close-icon-sm" aria-hidden="true"></i></button></span>`).join('')}<input type="text" placeholder="输入后按回车添加" onkeydown="addAskStrategyKeyword(event,'${field}')"></div></label>`;
}

function strategyNumber(field, value, min, max, step=1) {
  return `<label><span>${ASK_STRATEGY_FIELD_LABELS[field]}</span><input type="number" min="${min}" max="${max}" step="${step}" value="${value}" onchange="updateAskStrategyField('${field}',this.valueAsNumber)"></label>`;
}

function renderAskStrategyEditor() {
  const config = askStrategyState.draft;
  if (!config) return;
  document.getElementById('ask-strategy-detail-code').textContent = 'STRATEGY EDITOR';
  document.getElementById('ask-strategy-detail-title').textContent = '编辑 AI 增强策略';
  document.getElementById('ask-strategy-detail-summary').textContent = '使用开关、关键词和数字范围调整规则；保存前系统会自动检查。';
  document.getElementById('ask-strategy-detail-body').innerHTML = `<div class="strategy-editor">
    <section class="wide"><h4>问题分类</h4><div class="strategy-toggle-grid">
      ${[['case_enabled','识别案例任务'],['law_enabled','识别法规任务'],['integrate_enabled','识别整理汇总任务'],['exact_provision_enabled','精确条文优先直达']].map(([field,label]) => `<label class="strategy-switch"><input type="checkbox" ${config.classification[field]?'checked':''} onchange="updateAskStrategyField('${field}',this.checked)"><span>${label}</span></label>`).join('')}
    </div>${strategyKeywordEditor('case_keywords',config.classification.case_keywords)}${strategyKeywordEditor('law_keywords',config.classification.law_keywords)}${strategyKeywordEditor('integrate_keywords',config.classification.integrate_keywords)}
    <h4 class="strategy-subtitle">处理优先级</h4>
    <div class="strategy-priority-list" data-reorder-list role="list" aria-label="处理优先级">
      ${config.classification.priority.map((step,index)=>{
        const name = escapeHtml({scope:'范围与来源约束',meta_casual:'元信息与闲聊',forced_case:'案例检索开关',
          exact_provision:'精确条文',case:'案例任务',law:'法规任务',integrate:'整理汇总任务',ordinary:'普通法律问答'}[step] || step);
        return `<div role="listitem"><button class="apex-reorder-grip" type="button" aria-label="拖动排序 · ${name}"></button>
          <span>${index+1}</span><b>${name}</b></div>`;
      }).join('')}
    </div></section>
    <section class="wide"><h4>检索范围与证据预算</h4><div class="strategy-number-grid">
      ${strategyNumber('case_top_k',config.retrieval.case_top_k,1,30)}${strategyNumber('ordinary_top_k',config.retrieval.ordinary_top_k,1,50)}${strategyNumber('collection_top_k',config.retrieval.collection_top_k,1,30)}
      ${strategyNumber('case_total_budget',config.retrieval.case_total_budget,4000,80000,1000)}${strategyNumber('ordinary_total_budget',config.retrieval.ordinary_total_budget,4000,100000,1000)}${strategyNumber('collection_total_budget',config.retrieval.collection_total_budget,8000,150000,1000)}
      ${strategyNumber('case_per_article_limit',config.retrieval.case_per_article_limit,1000,30000,500)}${strategyNumber('ordinary_per_article_limit',config.retrieval.ordinary_per_article_limit,1000,40000,500)}${strategyNumber('collection_per_article_limit',config.retrieval.collection_per_article_limit,1000,40000,500)}
    </div></section>
    <section class="wide"><h4>MCP 来源与路由</h4><p>取消勾选后，综合问答不会自动使用该来源。用户显式选择已禁用来源时会收到明确提示。</p><div class="strategy-source-grid">${Object.entries(ASK_MCP_SOURCE_LABELS).map(([source,label]) => `<label><input type="checkbox" ${config.routing.allowed_sources.includes(source)?'checked':''} onchange="toggleAskStrategySource('${source}',this.checked)"><span>${escapeHtml(label)}</span></label>`).join('')}</div><div class="strategy-number-grid">${strategyNumber('max_auto_sources',config.routing.max_auto_sources,1,5)}</div></section>
    <section class="wide"><h4>回答约束</h4><div class="strategy-toggle-grid"><label class="strategy-switch"><input type="checkbox" ${config.generation.require_local_citations?'checked':''} onchange="updateAskStrategyField('require_local_citations',this.checked)"><span>本地资料必须提供引用</span></label></div><div class="strategy-number-grid">${strategyNumber('ordinary_temperature',config.generation.ordinary_temperature,0,1,.05)}${strategyNumber('legal_temperature',config.generation.legal_temperature,0,1,.05)}${strategyNumber('ordinary_max_tokens',config.generation.ordinary_max_tokens,500,12000,100)}${strategyNumber('integrate_max_tokens',config.generation.integrate_max_tokens,500,12000,100)}</div><label class="strategy-textarea"><span>附加回答要求（最多1000字，不能包含代码）</span><textarea maxlength="1000" oninput="updateAskStrategyField('additional_instruction',this.value)">${escapeHtml(config.generation.additional_instruction||'')}</textarea></label></section>
    <section class="wide strategy-security"><h4>系统锁定的安全规则</h4><p>指定 MCP 时不回退本地资料；不暴露密钥和内部推理；不伪造法条、案例原文或来源；策略不能运行代码。这些规则不能关闭。</p></section>
    <section class="wide"><h4>保存说明</h4><label class="strategy-textarea"><span>本次修改摘要</span><input id="ask-strategy-change-summary" type="text" maxlength="200" placeholder="例如：补充预约合同案例关键词"></label><div id="ask-strategy-validation" class="strategy-validation"></div></section>
  </div>`;
  document.querySelector('.strategy-priority-list').addEventListener('apex:reorder', moveAskStrategyPriority);
  document.getElementById('ask-strategy-detail').hidden = false;
}

function findAskStrategyField(field) {
  const config = askStrategyState.draft;
  for (const section of ['classification','retrieval','routing','generation']) if (field in config[section]) return [config[section],field];
  return null;
}

function updateAskStrategyField(field, value) {
  const found = findAskStrategyField(field); if (!found) return;
  found[0][found[1]] = value; markAskStrategyDirty();
}

function markAskStrategyDirty() {
  askStrategyState.dirty = JSON.stringify(askStrategyState.draft) !== askStrategyState.original;
  syncAskStrategyWorkspaceControls();
}

function addAskStrategyKeyword(event, field) {
  if (event.key !== 'Enter') return; event.preventDefault();
  const value = event.target.value.trim(); if (!value) return;
  const found = findAskStrategyField(field); if (!found || found[0][field].includes(value)) return;
  found[0][field].push(value); markAskStrategyDirty(); renderAskStrategyEditor();
}

function removeAskStrategyKeyword(field, index) {
  const found = findAskStrategyField(field); if (!found) return;
  found[0][field].splice(index,1); markAskStrategyDirty(); renderAskStrategyEditor();
}

function toggleAskStrategySource(source, checked) {
  const list = askStrategyState.draft.routing.allowed_sources;
  if (checked && !list.includes(source)) list.push(source);
  if (!checked) askStrategyState.draft.routing.allowed_sources = list.filter(item => item !== source);
  Object.keys(askStrategyState.draft.routing.mandatory).forEach(key => {
    askStrategyState.draft.routing.mandatory[key] = askStrategyState.draft.routing.mandatory[key].filter(item => item !== source);
  });
  markAskStrategyDirty();
}

function moveAskStrategyPriority({currentTarget,detail:{row,from,to}}) {
  const list = askStrategyState.draft.classification.priority;
  list.splice(to,0,list.splice(from,1)[0]);
  const target = currentTarget.children[to];
  if (from < to) target.after(row);
  else target.before(row);
  Array.from(currentTarget.children).forEach((item,i) => { item.querySelector('span').textContent = i+1; });
  row.querySelector('.apex-reorder-grip').focus({preventScroll:true});
  row.scrollIntoView({block:'nearest'});
  markAskStrategyDirty();
}

async function saveAskStrategy() {
  const button = document.getElementById('ask-strategy-save-btn');
  button.disabled = true; button.textContent = '正在检查…';
  try {
    const validationResponse = await fetch('/api/ai-strategies/validate',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({config:askStrategyState.draft})});
    const validation = await validationResponse.json();
    renderAskStrategyValidation(validation);
    if (!validation.valid) return;
    button.textContent = '正在生效…';
    const response = await fetch('/api/ai-strategies',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({config:validation.normalized_config,change_summary:document.getElementById('ask-strategy-change-summary')?.value||'',base_version_id:askStrategyState.active.id})});
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail==='string'?data.detail:(data.detail?.errors?.[0]?.message||'保存失败'));
    askStrategyState.active=data.strategy; askStrategyState.draft=cloneAskStrategy(data.strategy.config); askStrategyState.original=JSON.stringify(data.strategy.config); askStrategyState.dirty=false;
    askMcpRoutingAllowed = data.strategy.config.routing.allowed_sources;
    const badge=document.getElementById('ask-strategy-version'); if(badge) badge.innerHTML=`策略版本 <b>${escapeHtml(data.strategy.version_label)}</b> · 已生效`;
    syncAskStrategyWorkspaceControls(); showToast('策略已保存，下一次 AI 增强立即使用新版本','success');
  } catch(error) { showToast(error.message||'策略保存失败','error'); }
  finally { button.disabled=false; button.textContent='保存并立即生效'; }
}

function renderAskStrategyValidation(data) {
  const host=document.getElementById('ask-strategy-validation'); if(!host)return;
  host.innerHTML=[...(data.errors||[]).map(item=>`<p class="error">${escapeHtml(item.message)}</p>`),...(data.warnings||[]).map(item=>`<p class="warning">${escapeHtml(item.message)}</p>`)].join('')||(data.valid?'<p class="success">检查通过，可以安全生效。</p>':'');
}

function renderAskStrategyTester() {
  document.getElementById('ask-strategy-detail-code').textContent='SAFE DEBUGGER';
  document.getElementById('ask-strategy-detail-title').textContent='策略试运行';
  document.getElementById('ask-strategy-detail-summary').textContent='默认只模拟分类和路由，不调用 AI 或外部数据源。';
  document.getElementById('ask-strategy-detail-body').innerHTML=`<div class="strategy-tester"><section class="wide"><h4>输入一个示例问题</h4><textarea id="ask-strategy-test-question" placeholder="例如：检索支持预约合同不能强制履行的最高人民法院案例"></textarea><div class="strategy-test-actions"><button type="button" class="primary" onclick="simulateAskStrategy()">模拟运行</button><button type="button" onclick="runAskStrategyForReal()">真实运行（会调用外部服务）</button></div></section><section class="wide" id="ask-strategy-test-result"><p>模拟结果会显示命中规则、拟调用来源、召回篇数和证据预算。</p></section></div>`;
}

async function simulateAskStrategy() {
  const question=document.getElementById('ask-strategy-test-question')?.value.trim(); if(!question)return showToast('请先输入示例问题','warning');
  const host=document.getElementById('ask-strategy-test-result'); host.innerHTML='<p>正在模拟…</p>';
  try { const response=await fetch('/api/ai-strategies/simulate',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({question,config:askStrategyState.draft,source_mode:askSourceMode,case_search:false})}); const data=await response.json(); if(!response.ok||!data.valid)throw new Error(data.errors?.[0]?.message||'模拟失败');
    host.innerHTML=`<h4>模拟结果 · 未发生外部调用</h4><div class="strategy-sim-summary"><b>${escapeHtml(data.classification.route)}</b><span>拟调用：${data.proposed_mcp_sources.map(item=>ASK_MCP_SOURCE_LABELS[item]||item).join('、')||'无'}</span><span>召回 ${data.retrieval_plan.top_k} 篇 · 总预算 ${Number(data.retrieval_plan.total_budget).toLocaleString()} 字 · 单篇 ${Number(data.retrieval_plan.per_article_limit).toLocaleString()} 字</span></div><div class="strategy-sim-events">${data.events.map(item=>`<div class="${item.matched?'matched':''}"><i>${item.matched?'<svg viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M3.5 8.5 6.5 11.5 12.5 5" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/></svg>':'—'}</i><b>${escapeHtml(item.stage)}</b><span>${escapeHtml(item.detail)}</span></div>`).join('')}</div>`;
  } catch(error){host.innerHTML=`<p class="error">${escapeHtml(error.message)}</p>`;}
}

async function runAskStrategyForReal() {
  const question=document.getElementById('ask-strategy-test-question')?.value.trim(); if(!question)return showToast('请先输入示例问题','warning');
  if(!confirm('真实运行可能调用付费 AI 和外部 MCP，但不会写入正式问答历史。是否继续？'))return;
  const host=document.getElementById('ask-strategy-test-result'); host.innerHTML='<p>正在真实检索并生成回答…</p>';
  try{const response=await fetch('/api/ai-strategies/debug-run',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({question,model:document.getElementById('ask-model-select')?.value||'opencode:deepseek-flash',source_mode:askSourceMode,case_search:false})});const data=await response.json();if(!response.ok)throw new Error(data.detail||'运行失败');host.innerHTML=`<h4>真实运行结果 · ${Number(data.elapsed_ms||0).toLocaleString()} ms</h4><div class="strategy-real-answer">${renderMarkdown(data.answer||'')}</div><p>使用策略：${escapeHtml(data.strategy_version||'')}</p>`;}catch(error){host.innerHTML=`<p class="error">${escapeHtml(error.message)}</p>`;}
}

async function loadAskStrategyVersions() {
  document.getElementById('ask-strategy-detail-code').textContent='VERSION HISTORY'; document.getElementById('ask-strategy-detail-title').textContent='策略版本记录'; document.getElementById('ask-strategy-detail-summary').textContent='恢复旧版本会创建一条新的版本记录，不会改写历史。';
  const host=document.getElementById('ask-strategy-detail-body');host.innerHTML='<p>正在读取版本记录…</p>';
  try{const response=await fetch('/api/ai-strategies/versions');const data=await response.json();if(!response.ok)throw new Error(data.detail||'读取失败');askStrategyState.versions=data.versions||[];host.innerHTML=`<div class="strategy-version-list">${askStrategyState.versions.map(item=>`<article class="${item.status==='active'?'active':''}"><div><b>${escapeHtml(item.version_label)}</b><span>${item.status==='active'?'当前生效':escapeHtml(item.created_at.replace('T',' ').slice(0,16))}</span><p>${escapeHtml(item.change_summary||'未填写修改摘要')}</p></div>${item.status==='active'?'':`<button type="button" onclick="restoreAskStrategyVersion(${item.id})">恢复此版本</button>`}</article>`).join('')}</div>`;}catch(error){host.innerHTML=`<p class="error">${escapeHtml(error.message)}</p>`;}
}

async function restoreAskStrategyVersion(id) { if(!confirm('确定恢复这个版本吗？恢复后下一次 AI 增强立即生效。'))return;try{const response=await fetch(`/api/ai-strategies/${id}/activate`,{method:'POST'});const data=await response.json();if(!response.ok)throw new Error(data.detail||'恢复失败');askStrategyState.active=null;await loadActiveAskStrategy(true);await loadAskStrategyVersions();showToast('策略版本已恢复并生效','success');}catch(error){showToast(error.message||'恢复失败','error');} }

function closeAskStrategyDetail() {
  const panel = document.getElementById('ask-strategy-detail');
  if (!panel || panel.hidden) return;
  panel.classList.remove('open');
  setTimeout(() => { panel.hidden = true; }, 180);
}

document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && !document.getElementById('ask-capability-overlay')?.hidden) {
    event.preventDefault();
    closeAskCapabilityMap();
  }
});

function getSelectedAskMcpSources() {
  if (askContext?.type === 'combined' && askContext.caseHub) {
    const selected = Array.isArray(askContext.mcpSources) ? askContext.mcpSources : [];
    return [...new Set(selected.filter(source => ASK_CASE_HUB_MCP_SOURCES.has(source)))];
  }
  if (askSourceMode === 'hybrid') return [];
  if (askSourceMode === 'aluris_only') return ['aluris'];
  if (askSourceMode === 'national_law_only') return ['national_law'];
  if (askSourceMode === 'mcp_both') return ['aluris', 'national_law'];
  if (askSourceMode.startsWith('mcp:')) {
    return [...new Set(askSourceMode.slice(4).split(',').filter(source => Object.hasOwn(ASK_MCP_SOURCE_LABELS, source)))];
  }
  return [];
}

function getSelectableAskMcpSources() {
  if (askContext?.type === 'case_database') return [];
  const sources = Object.keys(ASK_MCP_SOURCE_LABELS);
  if (askContext?.caseHub) return sources.filter(source => ASK_CASE_HUB_MCP_SOURCES.has(source));
  const allowed = askMcpRoutingAllowed ?? askStrategyState.active?.config?.routing?.allowed_sources;
  const hasQuark = !askContext && !window.StellaPlatform?.disabled?.includes('quark');
  return sources.filter(source => (hasQuark || source !== 'quark_drive')
    && (!Array.isArray(allowed) || allowed.includes(source)));
}

function getUnavailableSelectedAskMcpSources() {
  const selectable = getSelectableAskMcpSources();
  return getSelectedAskMcpSources().filter(source => !selectable.includes(source));
}

async function refreshAskMcpRoutingSources() {
  if (askContext?.caseHub || askContext?.type === 'case_database' || askMcpRoutingRequest) return;
  askMcpRoutingRequest = fetch('/api/ai-strategies/active', {cache: 'no-store'});
  renderAskMcpSelections();
  try {
    const response = await askMcpRoutingRequest;
    const data = response.ok ? await response.json() : null;
    if (Array.isArray(data?.config?.routing?.allowed_sources)) askMcpRoutingAllowed = data.config.routing.allowed_sources;
  } catch (_) {
    // A failed UI policy check leaves any prior snapshot available; the server validates each send.
  } finally {
    askMcpRoutingRequest = null;
    renderAskMcpSelections();
  }
}

/** 使用 MCP 期间（手动勾选或自动选择）暂存本地范围，取消后原样还原。 */
let askLocalSourceMemory = null;

function stashAskLocalScope() {
  if (askLocalSourceMemory) return;
  askLocalSourceMemory = {context: cloneAskContext(askContext), mode: askSourceMode};
}

function restoreAskLocalScope() {
  const memory = askLocalSourceMemory;
  askLocalSourceMemory = null;
  if (!memory) { askSourceMode = 'local_only'; return; }
  askContext = memory.context || null;
  askSourceMode = ['local_only', 'public_web_cases'].includes(memory.mode) ? memory.mode : 'local_only';
}

function refreshAskSourceScope() {
  syncAskContextToActiveTab();
  _updateAskContextBar();
  renderAskSelectedFiles();
  renderAskHistory();
  renderAskHistoryIndex();
  updateAskSourceModeUI();
}

function setSelectedAskMcpSources(sources, quarkItems) {
  const selected = Object.keys(ASK_MCP_SOURCE_LABELS).filter(source => sources.includes(source));
  if (askContext?.type === 'combined' && askContext.caseHub) {
    if (selected.some(source => !ASK_CASE_HUB_MCP_SOURCES.has(source))) {
      showToast('案件中台组合检索支持案例和法律法规 MCP', 'warning');
      return false;
    }
    askContext.mcpSources = selected;
    refreshAskSourceScope();
    return true;
  }
  if (askContext?.type === 'case_database') return false;
  const previous = getSelectedAskMcpSources();
  const allowed = getSelectableAskMcpSources();
  if (selected.some(source => !previous.includes(source) && !allowed.includes(source))) {
    showToast('当前策略或平台不支持所选 MCP 来源', 'warning');
    return false;
  }
  if (selected.length) {
    if (!previous.length) stashAskLocalScope();
    askSourceMode = `mcp:${selected.join(',')}`;
    askContext = null;
  } else if (previous.length) {
    restoreAskLocalScope();
  } else {
    askSourceMode = 'local_only';
  }
  syncAskQuarkMode(quarkItems);
  refreshAskSourceScope();
  return true;
}

/** 「自动选择 MCP」= 后端 hybrid：本地知识库 + AI 按问题挑选相关 MCP。 */
function askAutoMcpEnabled() {
  return askSourceMode === 'hybrid';
}

function toggleAskAutoMcpSource() {
  if (askIsLoading) { showToast('当前回答仍在生成，请完成后再调整来源', 'warning'); return; }
  if (askContext?.caseHub) { showToast('本案研究可手动选择 MCP 来源', 'warning'); return; }
  if (askContext?.type === 'case_database') { showToast('案件 AI 管理不支持切换 MCP 来源', 'warning'); return; }
  if (getSelectedAskMcpSources().length) {
    showToast('当前已手动勾选 MCP 来源，请先在「MCP 来源」中取消勾选', 'warning');
    return;
  }
  if (askAutoMcpEnabled()) {
    restoreAskLocalScope();
    refreshAskSourceScope();
    showToast('已关闭自动选择 MCP，本次只用本地数据源', 'info');
    return;
  }
  stashAskLocalScope();
  askContext = null;
  askSourceMode = 'hybrid';
  refreshAskSourceScope();
  showToast('已允许 AI 按问题自动挑选相关 MCP；本次只用全库知识库 + 自动挑选的 MCP', 'info');
}

/** 用户改选其它数据源时隐式退出自动 MCP：只清标记，不动当前范围。 */
function leaveAskAutoMcp() {
  if (askSourceMode !== 'hybrid') return false;
  askLocalSourceMemory = null;
  askSourceMode = 'local_only';
  return true;
}

function updateAskSourceModeUI() {
  renderCaseHubQuestions();
  updateAskReasoningUI();
  const selectedSources = getSelectedAskMcpSources();
  const isMcpOnly = selectedSources.length > 0 && !askContext?.caseHub;
  const selectedLabels = selectedSources.map(source => ASK_MCP_SOURCE_LABELS[source]);
  const button = document.getElementById('ask-mcp-source-btn');
  const text = document.getElementById('ask-source-mode-text');
  const isCombined = askContext?.type === 'combined';
  const hint = document.getElementById('ask-panel-hint');
  if (hint) hint.dataset.scope = isCombined || isMcpOnly || ['hybrid', 'public_web_cases'].includes(askSourceMode) || askSourceMode.startsWith('direct_ai') ? 'sources' : 'context';
  const isCaseFiles = ['case_files', 'local_attachments'].includes(askContext?.type);
  const isCaseDatabase = askContext?.type === 'case_database';
  const isFada = askContext?.type === 'fada';
  const isDirectAi = askSourceMode.startsWith('direct_ai');
  const isAutoMcp = !isMcpOnly && askSourceMode === 'hybrid';
  const isPublicWeb = !isMcpOnly && askSourceMode === 'public_web_cases';
  const standaloneCases = isPublicWeb && !isCombined;
  const editCaseSources = document.getElementById('ask-case-sources-change');
  if (editCaseSources) editCaseSources.hidden = !standaloneCases;
  const shortcut = document.getElementById('ask-public-cases-btn');
  if (shortcut) {
    shortcut.hidden = isCaseDatabase;
    shortcut.setAttribute('aria-pressed', String(standaloneCases));
    shortcut.title = standaloneCases ? '退出类案检索' : '选择互联网公开信息、专业法律数据库 MCP 或两者兼选';
  }
  document.getElementById('ask-panel')?.classList.toggle('case-ai-mode', isCaseDatabase);
  updateCaseAiShortcutToolbar();
  updateCaseAiFocusBar();
  const title = document.getElementById('ask-panel-title');
  if (title) title.textContent = isCaseDatabase ? '案件 AI 管理' : standaloneCases ? 'AI增强 · 类案检索' : isCombined ? 'AI增强 · 组合' : isFada ? '法答网 AI增强' : 'AI增强';
  ['ask-capability-map-btn', 'ask-skill-btn', 'ask-local-files-btn', 'ask-case-files-btn', 'ask-whole-case-btn'].forEach(id => {
    const element = document.getElementById(id);
    const hidden = isCaseDatabase || (standaloneCases && id === 'ask-skill-btn');
    if (element) { element.hidden = hidden; element.style.display = hidden ? 'none' : ''; }
  });
  const localFilesButton = document.getElementById('ask-local-files-btn');
  if (localFilesButton) {
    localFilesButton.disabled = !!askContext?.caseHub;
    localFilesButton.title = askContext?.caseHub ? '本案研究仅使用已绑定的案件文件' : '选择电脑中的文件';
  }
  const input = document.getElementById('ask-input');
  if (input) input.placeholder = isCaseDatabase ? '查询全部案件、当事人、开庭、待办、费用或一张网信息…'
    : standaloneCases ? '输入法律争议，例如合同解除后，违约金条款是否仍然适用？'
    : canAskQuark() ? '输入问题，或输入 @夸克 加关键词查找文件和文件夹'
    : '输入您的问题，例如：合同违约的赔偿标准是什么？';
  if (button) {
    button.classList.toggle('active', isMcpOnly);
    button.dataset.mode = askSourceMode;
    button.title = askContext?.caseHub && selectedSources.length
      ? `本次补充：${selectedLabels.join('、')}；同时保留所选案件材料和其他来源`
      : isMcpOnly
      ? `仅允许使用：${selectedLabels.join('、')}；本地知识库、法答网与文件暂不参与`
      : isAutoMcp
      ? '自动选择 MCP：本地知识库 + AI 按问题挑选相关 MCP'
      : isPublicWeb
      ? standaloneCases ? askCaseChannelLabel() : '已勾选网络公开裁判文书案例检索'
      : '不勾选任何 MCP 时只使用下方所选数据源（默认本地知识库）';
  }
  const mcpLabel = document.getElementById('ask-mcp-source-btn-label');
  if (mcpLabel) mcpLabel.textContent = selectedSources.length ? `MCP 来源 · ${selectedSources.length}`
    : isAutoMcp ? 'MCP 来源 · 自动' : 'MCP 来源';
  if (text) {
    text.textContent = isCombined
      ? `${askCombinedSummary(askContext)}${selectedLabels.length ? ' + ' + selectedLabels.join('、') : ''}`
      : isMcpOnly && selectedSources.length === 1 && selectedSources[0] === 'quark_drive'
      ? (readAskQuarkItems().length ? '仅使用本对话所选的夸克网盘材料 · ' + askQuarkItemCounts(readAskQuarkItems()) : '夸克网盘 · 按问题检索网盘中的相关材料')
      : isMcpOnly ? `仅依据 ${selectedLabels.join('、')} MCP 回答，不使用本地来源`
      : isCaseDatabase ? (askContext.caseId ? '案件 AI 管理：围绕所选案件及其已同步资料回答' : '案件 AI 管理：基于全部案件及一张网已同步资料回答（含已归档案件）')
      : isFada ? '仅基于所选法答网精选答问原文回答'
      : isDirectAi ? (askSourceMode === 'direct_ai_web' ? '直接问 AI：联网搜索公开网页，由所选模型回答' : '直接问 AI：使用模型自身知识回答')
      : isCaseFiles ? `基于${askCaseScopeLabel(askContext) || ` ${Number(askContext.files?.length || 0)} 个${askContext.type === 'local_attachments' ? '本地' : '案件'}文件`}${askContext.includeAuthoritative ? '、权威法律来源' : ''}${askContext.includePublicWeb ? '及一般互联网' : ''}回答`
      : isAutoMcp ? '综合问答：本地知识库 + AI 按问题自动挑选相关 MCP（法答网与文件不参与）'
      : isPublicWeb ? askCaseChannelLabel()
      : '仅基于本地知识库回答，不调用任何 MCP';
  }
  const chips = isCaseDatabase ? new Set() : askChipSources();
  document.querySelectorAll('#ask-combine-sources [data-combine-source]').forEach(item => {
    const active = chips.has(item.dataset.combineSource);
    item.classList.toggle('active', active);
    item.setAttribute('aria-pressed', active ? 'true' : 'false');
    if (!item.dataset.defaultTitle) item.dataset.defaultTitle = item.title;
    const caseAuto = askContext?.caseHub && item.dataset.combineSource === 'automcp';
    const locked = isCaseDatabase || isDirectAi || caseAuto;
    item.classList.toggle('locked', locked);
    item.disabled = Boolean(locked);
    item.title = caseAuto ? '本案研究可手动选择 MCP 来源'
      : locked ? '当前范围不支持切换数据源'
      : isMcpOnly ? '点一下会取消 MCP 来源，改为按所选本地数据源回答'
      : item.dataset.defaultTitle;
  });
  updateAskSearchButton();
  renderAskMcpSelections();
  refreshAskYuandianBalance();
}

function renderAskMcpSelections() {
  const menu = document.getElementById('ask-mcp-source-menu');
  if (!menu) return;
  const caseHub = Boolean(askContext?.caseHub);
  const defaultFooter = menu.querySelector('.ask-mcp-menu-footer');
  if (defaultFooter) defaultFooter.hidden = caseHub;
  const loading = !caseHub && askMcpRoutingAllowed === null && Boolean(askMcpRoutingRequest);
  const selectedSources = getSelectedAskMcpSources();
  const selectable = getSelectableAskMcpSources();
  const driveButton = document.getElementById('ask-quark-files-btn');
  if (driveButton) driveButton.hidden = !canAskQuark();
  const driveScope = document.getElementById('ask-quark-scope-panel');
  if (driveScope) driveScope.hidden = !canAskQuark();
  renderAskQuarkScopeSummary();
  const unavailable = selectedSources.filter(source => !selectable.includes(source));
  menu.querySelectorAll('.ask-mcp-menu-column').forEach(group => {
    group.hidden = caseHub && !Array.from(group.querySelectorAll('[data-mcp-source]'))
      .some(item => ASK_CASE_HUB_MCP_SOURCES.has(item.dataset.mcpSource));
  });
  menu.querySelectorAll('[data-mcp-source]').forEach(item => {
    const source = item.dataset.mcpSource;
    const selected = selectedSources.includes(source);
    item.disabled = !selected && (loading || !selectable.includes(source));
    item.title = loading ? '正在核对可用 MCP 来源'
      : selectable.includes(source) ? ''
      : selected ? '此来源当前不可用，点击取消选择' : '当前策略或平台不支持此来源';
    item.classList.toggle('selected', selected);
    item.setAttribute('aria-checked', selected ? 'true' : 'false');
  });
  const selectAll = document.getElementById('ask-mcp-select-all');
  if (selectAll) {
    const allSelected = selectable.length > 0 && selectable.every(source => selectedSources.includes(source));
    selectAll.disabled = loading || (!selectable.length && !selectedSources.length);
    selectAll.classList.toggle('selected', allSelected);
    selectAll.setAttribute('aria-pressed', allSelected ? 'true' : 'false');
    const label = selectAll.querySelector('span');
    if (label) label.textContent = allSelected || !selectable.length ? '取消全选' : '全选可选 MCP';
  }
  const mcpNote = document.getElementById('ask-mcp-selection-note');
  if (mcpNote) {
    const count = selectedSources.length ? `已选 ${selectedSources.length} 项。 ` : '';
    mcpNote.textContent = loading ? '正在核对可用 MCP 来源…'
      : unavailable.length ? `${count}部分所选来源不可用，请取消这些选项或重新全选。`
      : caseHub ? `${count}可用法规和案例 MCP 补充本案研究。`
      : selectable.length ? `${count}勾选后仅使用所选 MCP。` : '当前策略未启用 MCP 来源。';
  }
}

async function refreshAskYuandianBalance(force = false) {
  const badges = document.querySelectorAll('#ask-mcp-source-menu [data-yuandian-balance]');
  if (!badges.length) return;
  if (!force && Date.now() - askYuandianBalanceLoadedAt < 60000) return;
  askYuandianBalanceLoadedAt = Date.now();
  try {
    const response = await fetch('/api/yuandian/status');
    const data = await response.json();
    if (!response.ok || !data.ok || data.point_balance == null) throw new Error(data.error || 'unavailable');
    badges.forEach(badge => {
      badge.textContent = `元典积分 ${Number(data.point_balance).toLocaleString('zh-CN')}`;
      badge.hidden = false;
    });
  } catch (_) {
    badges.forEach(badge => { badge.hidden = true; });
  }
}

function positionAskSourcesMenu() {
  positionAskPopupMenu(document.getElementById('ask-sources-btn'), document.getElementById('ask-sources-menu'), {
    above: true, align: 'left',
  });
}

function closeAskMcpMenu(restoreFocus = false) {
  if (document.getElementById('ask-mcp-source-menu')?.hidden === false) {
    selectAskSourcesView('overview', restoreFocus);
  }
}
