"""Rule-based legal domain classification and manual assignment reconciliation."""

from __future__ import annotations

import json
from typing import List


# ─────────────────────────────────────────────
# 法律领域分类规则（多维度精准匹配）
# ─────────────────────────────────────────────
#
# 结构：每个领域包含：
#   strong_words  - 强特征词（高区分度，出现1次=5分，且单独可达标）
#   keywords      - 普通关键词（1次=1分）
#   min_score     - 最低通过分（综合加权得分）
#   min_density   - 最低密度（每千字得分，防止超长文章中只偶尔提到）
#
# 注意：标题中出现的关键词额外×4加权（在 classify_domains 函数中实现）
# ─────────────────────────────────────────────
LEGAL_DOMAINS_V2 = {
    # ──────────────────────────────────────────────────────────
    # 每个领域字段说明：
    #   strong_words   - 强特征词（高区分度，每次出现=5分）
    #   keywords       - 普通关键词（每次出现=1分）
    #   min_score      - 最低通过分（综合加权得分）
    #   min_density    - 最低密度（每千字得分，防止超长文中偶尔提及）
    #   min_strong_hits - 强特征词至少命中几个不同词（防止纯靠普通词刷分）
    #                     不设此项则默认为 1（至少命中1个强词）
    # 标题区（前150字）中的词额外 ×4 加权
    # ──────────────────────────────────────────────────────────

    "建设工程": {
        "strong_words": [
            "建设工程", "工程施工", "施工合同", "工程款", "工程造价",
            "竣工结算", "建筑工程", "分包合同", "工程质量", "施工单位",
            "发包方", "承包方", "工程变更", "竣工验收", "工程项目",
            "建筑施工", "工程结算", "分包工程",
        ],
        "keywords": [
            "发包人", "承包人", "分包", "总包", "监理", "工期",
            "结算", "工程量", "施工图", "建设单位", "施工方",
        ],
        "min_score": 10,       # 提高门槛：至少需要2个强词（2×5=10）
        "min_density": 1.5,    # 提高密度：防止超长文中零散提到
        "min_strong_hits": 1,  # 至少1个强特征词命中
    },
    "强制执行": {
        "strong_words": [
            "强制执行", "申请执行", "被执行人", "执行法院", "执行标的",
            "执行依据", "执行和解", "中止执行", "终止执行", "恢复执行",
            "执行财产", "执行款", "执行拍卖", "执行异议",
        ],
        "keywords": [
            "执行程序", "查封", "扣押", "冻结", "拍卖", "划拨",
            "执行申请人", "执行期限", "执行难",
        ],
        "min_score": 10,
        "min_density": 1.5,
        "min_strong_hits": 1,
    },
    "执行异议与复议": {
        "strong_words": [
            "执行异议", "案外人异议", "执行异议之诉", "异议复议",
            "执行复议", "执行异议审查", "第三人异议",
        ],
        "keywords": [
            "撤销执行", "执行异议人", "排除执行", "案外人",
        ],
        "min_score": 8,
        "min_density": 1.0,
        "min_strong_hits": 1,
    },
    "公司法": {
        "strong_words": [
            "公司法", "股权转让", "股权纠纷", "公司章程", "股东会决议",
            "董事会决议", "公司清算", "公司注销", "股东资格", "公司治理",
            "股东权益", "出资义务", "增资扩股", "减资程序",
            "股东除名", "公司僵局", "知情权纠纷", "利润分配纠纷",
        ],
        "keywords": [
            "股东", "股权", "董事", "监事", "出资", "增资", "减资",
            "清算", "股东会", "董事会", "法定代表人", "有限责任公司",
            "股份有限公司", "注册资本",
        ],
        "min_score": 12,       # 公司词汇泛用，大幅提高门槛
        "min_density": 2.0,
        "min_strong_hits": 1,  # 必须命中至少1个强词
    },
    "商事仲裁": {
        "strong_words": [
            "仲裁协议", "仲裁庭", "仲裁裁决", "仲裁申请", "仲裁机构",
            "仲裁规则", "撤销裁决", "不予执行裁决", "仲裁条款",
            "CIETAC", "ICC仲裁", "仲裁地", "仲裁员",
        ],
        "keywords": [
            "仲裁", "裁决", "仲裁程序",
        ],
        "min_score": 10,
        "min_density": 1.5,
        "min_strong_hits": 1,
    },
    "合同法": {
        "strong_words": [
            "合同效力", "无效合同", "可撤销合同", "缔约过失",
            "格式条款", "合同解除", "违约责任", "合同履行",
            "情势变更", "合同变更", "合同解释原则",
            "根本违约", "预期违约", "合同目的落空",
        ],
        "keywords": [
            "合同条款", "违约金", "定金", "缔约", "要约", "承诺",
        ],
        # 注意：去掉"合同"本身作为关键词，防止凡提合同的文章都入库
        "min_score": 12,       # "合同"极度泛用，提到最高门槛
        "min_density": 2.5,    # 每千字至少2.5分
        "min_strong_hits": 1,  # 必须命中至少1个强词（纯靠普通词不行）
    },
    "房地产": {
        "strong_words": [
            "房地产", "商品房买卖", "房屋买卖合同", "二手房", "不动产登记",
            "土地使用权出让", "预售许可", "按揭贷款", "房产证",
            "物业管理纠纷", "业主委员会", "房产税",
            "预售合同", "房屋交付", "网签合同", "限购政策",
        ],
        "keywords": [
            "商品房", "房产", "土地使用权", "不动产", "预售",
            "房贷", "按揭", "房屋租赁", "物业", "楼盘", "开发商",
        ],
        "min_score": 10,
        "min_density": 1.5,
        "min_strong_hits": 1,
    },
    "知识产权": {
        "strong_words": [
            "知识产权", "著作权侵权", "商标侵权", "专利侵权",
            "不正当竞争", "商业秘密", "专利权", "商标权",
            "著作权", "版权纠纷", "侵权赔偿额",
            "专利无效", "商标撤销", "驰名商标", "软件著作权",
        ],
        "keywords": [
            "专利", "商标", "著作", "版权", "知产",
        ],
        "min_score": 8,
        "min_density": 1.2,
        "min_strong_hits": 1,
    },
    "劳动法": {
        "strong_words": [
            "劳动合同", "劳动争议", "劳动仲裁", "解除劳动合同",
            "劳动关系认定", "工伤认定", "工伤赔偿", "竞业限制",
            "经济补偿金", "非法辞退", "违法解除劳动合同",
            "劳动仲裁委员会", "工伤职工", "工伤保险",
        ],
        "keywords": [
            "劳动关系", "用人单位", "劳动者", "裁员", "工伤",
            "社会保险", "保密协议",
        ],
        # 去掉"工资"——太多非劳动法文章也会提到
        "min_score": 10,
        "min_density": 1.5,
        "min_strong_hits": 1,
    },
    "刑事法律": {
        "strong_words": [
            "刑事辩护", "无罪辩护", "量刑情节", "刑事责任",
            "公诉机关", "刑事附带民事", "认罪认罚", "辩护意见",
            "刑事案件", "刑事判决", "犯罪构成", "罪名",
            "不起诉决定", "逮捕决定", "取保候审", "刑事追诉",
            "定罪量刑", "证据裁判", "无罪推定",
        ],
        "keywords": [
            "刑法", "犯罪", "刑事", "量刑", "起诉", "辩护",
            "无罪", "有罪", "检察院", "公诉", "自诉",
        ],
        "min_score": 10,
        "min_density": 1.5,
        "min_strong_hits": 1,
    },
    "行政法": {
        "strong_words": [
            "行政诉讼", "行政复议", "行政处罚", "行政许可",
            "行政强制措施", "政府信息公开", "行政不作为",
            "行政行为违法", "撤销行政行为", "行政赔偿",
            "行政强制执行", "行政确认", "行政裁决",
        ],
        "keywords": [
            "行政机关", "行政行为", "行政合同", "行政监管",
            "行政相对人", "行政主体",
        ],
        "min_score": 10,
        "min_density": 1.5,
        "min_strong_hits": 1,
    },
    "金融证券": {
        "strong_words": [
            "证券法", "上市公司", "股票发行", "债券发行", "基金管理",
            "期货交易", "金融监管", "信托合同", "资产管理计划",
            "证监会", "银保监", "融资融券", "内幕交易", "市场操纵",
            "虚假陈述", "私募基金", "股票质押", "可转债",
        ],
        "keywords": [
            "证券", "股票", "债券", "基金", "期货",
            "保险", "信托", "上市",
        ],
        # 去掉"银行"、"融资"——太多非金融证券文章也会提到
        "min_score": 10,
        "min_density": 1.5,
        "min_strong_hits": 1,
    },
    "破产法": {
        "strong_words": [
            "破产清算", "破产重整", "破产和解", "破产管理人",
            "债权人会议", "破产财产", "破产申请", "债务重组",
            "破产债权", "破产程序", "破产原因",
        ],
        "keywords": [
            "破产", "管理人", "债权申报", "破产费用",
        ],
        "min_score": 8,
        "min_density": 1.2,
        "min_strong_hits": 1,
    },
    "侵权责任": {
        "strong_words": [
            "侵权责任", "侵权赔偿", "人身损害赔偿", "精神损害抚慰金",
            "产品责任", "医疗损害", "交通事故赔偿", "环境污染侵权",
            "高空抛物坠物", "医疗事故鉴定", "护理费", "误工费",
        ],
        "keywords": [
            "侵权", "损害赔偿", "人身损害", "精神损害",
            "交通事故", "医疗纠纷",
        ],
        "min_score": 10,
        "min_density": 1.5,
        "min_strong_hits": 1,
    },
    "婚姻家事": {
        "strong_words": [
            "婚姻家事", "离婚诉讼", "离婚纠纷", "抚养权纠纷",
            "夫妻共同财产", "离婚协议", "遗嘱继承", "法定继承",
            "遗产分割", "收养关系", "家暴认定",
            "探视权", "抚养费", "赡养费", "夫妻债务",
        ],
        "keywords": [
            "婚姻", "离婚", "抚养权", "赡养", "继承", "遗产",
            "遗嘱", "夫妻财产", "家暴", "收养",
        ],
        "min_score": 10,
        "min_density": 1.5,
        "min_strong_hits": 1,
    },
    "税务": {
        "strong_words": [
            "税务筹划", "税务稽查", "税收优惠", "纳税申报",
            "虚开发票", "增值税专用发票", "企业所得税汇算",
            "个人所得税申报", "税务行政复议", "逃税漏税",
            "税务处罚", "进项税额", "增值税抵扣",
        ],
        "keywords": [
            "税务", "税收", "纳税", "征税", "增值税", "所得税",
            "税款", "税法", "税务局", "关税",
        ],
        # 去掉"发票"——很多非税务文章也会提到发票
        "min_score": 10,
        "min_density": 1.5,
        "min_strong_hits": 1,
    },
    "刑民交叉": {},  # 使用专用函数 _is_xingmin_cross()，此处留空占位
    "担保合同": {
        # 保证类（15个）：仅在明确讨论保证关系时才出现
        "strong_words": [
            "保证合同", "连带保证", "一般保证", "保证担保", "保证人",
            "被保证人", "保证期间", "保证责任", "保证债权", "保证范围",
            "最高额保证", "保证保险", "独立保证", "债务加入",
        ],
        # 抵押类（20个）：聚焦抵押合同设立、效力、登记等核心内容
        "strong_words_2": [
            "抵押合同", "抵押权", "抵押登记", "不动产抵押", "动产抵押",
            "最高额抵押", "浮动抵押", "共同抵押", "抵押物", "抵押人",
            "抵押权人", "抵押权实现", "抵押合同效力", "抵押期限",
            "居住权抵押", "在先抵押", "后顺位抵押", "余额抵押",
        ],
        # 质押类（15个）：聚焦质押设立、交付、效力等核心内容
        "strong_words_3": [
            "质押合同", "质权", "质权设立", "质物", "质权人",
            "质押人", "动产质押", "权利质押", "应收账款质押",
            "质押合同效力", "质权实现", "质权保全", "转质",
            "最高额质押", "流动性支持函",
        ],
        # 留置、所有、混合、其他（18个）
        "strong_words_4": [
            "留置权", "留置", "留置权成立",
            "让与担保", "所有权保留", "售后回租",
            "反担保", "反担保人",
            "共同担保", "混合担保", "物的担保", "人的担保",
            "担保物权", "从属性", "担保资格",
        ],
        "keywords": [
            "保证人", "被担保人", "担保债务",
            "抵押预告登记", "抵押顺位",
        ],
        # 必须命中至少2个不同类别的强词（保证/抵押/质押/其他各算不同类别）
        # 极高密度门槛（参照破产法8+1.2），确保只有担保核心文章才能入选
        "min_score": 30,
        "min_density": 6.0,
        "min_strong_hits": 2,  # 至少命中2个不同强词
        "min_category_hits": 1,
    },
}

# 兼容旧逻辑：提供一个扁平关键词列表（供部分工具函数使用）
LEGAL_DOMAINS = {
    name: (
        cfg.get("strong_words", []) + cfg.get("keywords", [])
        if isinstance(cfg, dict) else cfg
    )
    for name, cfg in LEGAL_DOMAINS_V2.items()
}

# ─────────────────────────────────────────────
# 刑民交叉专用分类函数（必须在 init_db 之前定义）
# ─────────────────────────────────────────────

def _is_xingmin_cross(text: str) -> bool:
    """
    判断文章是否属于刑民交叉领域。
    规则：必须同时满足刑事方向 AND 民商事方向的条件。

    刑事方向（满足任一）：
      A. 含"刑民交叉/先刑后民"等强特征词（出现≥1次）
      B. 核心刑事罪名关键词（不含软词）总得分≥3

    民商事方向（满足任一）：
      C. 民商事争议关键词总得分≥8
      D. 含≥6个不同的民商事核心词（说明有广泛民商事讨论）
    """
    # ── 强特征词：只要出现就直接算刑事方向达标 ──
    STRONG_MARKERS = ["刑民交叉", "刑民并案", "刑民交织", "先刑后民", "先民后刑"]
    criminal_strong = sum(text.count(kw) for kw in STRONG_MARKERS)

    # ── 核心刑事罪名关键词（排除在民事语境中高频出现的"软词"）──
    CRIMINAL_KW_HARD = [
        "合同诈骗", "经济犯罪", "职务犯罪", "职务侵占", "挪用资金",
        "非法吸收公众存款", "集资诈骗", "诈骗罪", "拒不执行判决",
        "非法经营", "骗取贷款", "违法发放贷款",
        "非国家工作人员受贿", "背信损害上市公司利益",
        "拒不支付劳动报酬", "恶意欠薪",
        "刑事指控", "刑事侦查",
    ]
    # ── 软刑事词（在纯民事文章中也可能高频出现，单独不计分）──
    # 如："虚假诉讼"（民事法官讨论防范）、"刑事责任/案件/立案/判决"（法规条款常见）

    criminal_hard_score = sum(text.count(kw) for kw in CRIMINAL_KW_HARD)

    # ── 民商事争议关键词 ──
    CIVIL_KW = [
        "合同", "建设工程", "工程施工", "工程款", "承包", "发包",
        "股权", "股东", "公司", "破产", "破产清算", "破产重整",
        "执行异议", "执行之诉", "查封", "拍卖",
        "借款", "贷款", "担保", "抵押", "质押",
        "房地产", "商品房", "房屋买卖", "不动产",
        "仲裁", "商事", "侵权", "损害赔偿",
        "债权", "债务", "债务重组",
        "劳动争议", "劳动仲裁", "劳动合同",
        "知识产权", "商标", "专利", "著作权",
        "税务", "税收", "发票",
        "金融", "证券", "信托", "保险", "基金",
    ]
    civil_score = sum(text.count(kw) for kw in CIVIL_KW)

    # 统计不同民商事核心词出现数（避免单一高频词刷分）
    civil_variety = sum(1 for kw in CIVIL_KW if text.count(kw) > 0)

    # 刑事方向判定：强特征词≥2次 或 (强特征词1次+核心罪名词≥1) 或 核心罪名词≥3
    criminal_ok = (criminal_strong >= 2) or (criminal_strong >= 1 and criminal_hard_score >= 1) or (criminal_hard_score >= 3)
    # 民商事方向判定：高总频或高多样性
    civil_ok = (civil_score >= 8) or (civil_variety >= 6)

    return criminal_ok and civil_ok


def _xingmin_score(text: str) -> int:
    """计算刑民交叉的综合得分（用于排序）"""
    CRIMINAL_KW = [
        "刑民交叉", "刑民并案", "刑民交织", "先刑后民", "先民后刑",
        "合同诈骗", "经济犯罪", "职务犯罪", "职务侵占", "挪用资金",
        "非法吸收公众存款", "集资诈骗", "诈骗罪", "拒不执行判决",
        "虚假诉讼", "非法经营", "骗取贷款", "违法发放贷款",
        "刑事附带民事", "刑事责任", "刑事指控",
    ]
    return sum(text.count(kw) for kw in CRIMINAL_KW)


# ─────────────────────────────────────────────
# 核心分类工具函数（必须在 init_db 之前定义）
# ─────────────────────────────────────────────

def classify_domains(text: str) -> List[str]:
    """
    根据文章内容精准识别法律领域。
    多维度评分机制：
      1. 强特征词：每次出现计5分（高区分度词）
      2. 普通关键词：每次出现计1分
      3. 标题加权：前150字视为"标题区"，关键词在此区额外×4权重
      4. 密度过滤：综合得分 ÷ 文章千字数 < min_density 则排除
      5. 最低分过滤：综合得分 < min_score 则排除
      6. 强特征词命中约束：不同强词命中数 < min_strong_hits 则排除
         （防止纯靠普通词堆分，文章根本不涉及该领域核心概念的情况）
    """
    found = []
    text_len_k = max(len(text) / 1000, 0.5)  # 文章字数（千字），最小0.5防除零

    # 取前150字作为"标题区"（标题+摘要），这些区域权重更高
    title_zone = text[:150]

    for domain, cfg in LEGAL_DOMAINS_V2.items():
        # 刑民交叉使用专用组合逻辑
        if domain == "刑民交叉":
            if _is_xingmin_cross(text):
                score = _xingmin_score(text)
                found.append((domain, score))
            continue

        keywords = cfg.get("keywords", [])
        min_score = cfg.get("min_score", 10)
        min_density = cfg.get("min_density", 1.5)
        min_strong_hits = cfg.get("min_strong_hits", 1)
        min_category_hits = cfg.get("min_category_hits", 0)

        # ── 收集所有强词（支持单组或多组分类）──
        # 多组格式：strong_words（默认）+ strong_words_2/3/4...（按类别分组）
        all_strong_word_lists = []
        for k in list(cfg.keys()):
            if k.startswith("strong_words") and k != "strong_words_":
                all_strong_word_lists.append(cfg[k])
        if not all_strong_word_lists:
            all_strong_word_lists = [cfg.get("strong_words", [])]

        # 收集所有强词（扁平，用于得分计算）
        all_strong_words = []
        for lst in all_strong_word_lists:
            all_strong_words.extend(lst)

        # ── 计算得分 ──
        score = 0
        strong_hit_count = 0   # 命中了多少个不同的强特征词
        strong_hit_total = 0   # 强特征词总出现次数（含重复）
        category_hit_count = 0  # 命中了多少个不同类别

        # 强特征词：全文计数×5，标题区额外再加权×4
        for w in all_strong_words:
            cnt_body = text.count(w)
            cnt_title = title_zone.count(w)
            if cnt_body > 0:
                strong_hit_count += 1
                strong_hit_total += cnt_body
            score += cnt_body * 5
            score += cnt_title * 4 * 5

        # 按类别统计有多少个类别至少命中1个词
        for lst in all_strong_word_lists:
            if any(text.count(w) > 0 for w in lst):
                category_hit_count += 1

        # ── 强特征词命中约束（核心过滤）──
        real_title_zone = text[:40]
        title_strong_in_real_title = any(real_title_zone.count(w) > 0 for w in all_strong_words)
        if strong_hit_count < min_strong_hits:
            continue
        if strong_hit_total < 2 and not title_strong_in_real_title:
            continue
        # 多类别过滤：至少命中 min_category_hits 个不同类别
        if min_category_hits > 0 and category_hit_count < min_category_hits:
            continue

        # 普通关键词：全文计数×1，标题区额外×4
        for w in keywords:
            cnt_body = text.count(w)
            cnt_title = title_zone.count(w)
            score += cnt_body * 1
            score += cnt_title * 4  # 标题区普通词额外 ×4

        # ── 密度过滤 ──
        density = score / text_len_k
        if density < min_density:
            continue

        # ── 最低分过滤 ──
        if score < min_score:
            continue

        found.append((domain, score))

    found.sort(key=lambda x: -x[1])
    result = [d[0] for d in found[:5]]
    return result if result else ["综合法律"]


def auto_tag_by_domain(text: str, existing_tags: list) -> list:
    """根据文本内容，将匹配的领域名自动加入标签列表（使用精准分类算法，不重复）"""
    tags = list(existing_tags)
    matched = classify_domains(text)
    for domain_name in matched:
        if domain_name != "综合法律" and domain_name not in tags:
            tags.append(domain_name)
    return tags


def _normalize_domain_list(value) -> List[str]:
    """Return a de-duplicated, non-empty list of domain names."""
    if isinstance(value, str):
        try:
            value = json.loads(value or "[]")
        except (TypeError, json.JSONDecodeError):
            value = []
    if not isinstance(value, list):
        return []

    result = []
    for item in value:
        name = str(item).strip() if item is not None else ""
        if name and name not in result:
            result.append(name)
    return result


def _domain_assignment_state(text: str, selected_domains=None, manual_domains=None,
                             excluded_auto_domains=None, migrate_legacy: bool = False):
    """Build the persisted domain state without losing explicit user choices.

    ``domains`` is the effective list shown by the application.  The two metadata
    lists keep user-added domains separate from classifier output and remember
    auto domains the user explicitly removed.
    """
    auto_domains = _normalize_domain_list(classify_domains(text))
    if auto_domains == ["综合法律"]:
        auto_domains = []

    if migrate_legacy:
        selected = _normalize_domain_list(selected_domains)
        manual = [name for name in selected if name not in auto_domains]
        excluded = [name for name in auto_domains if name not in selected]
    elif selected_domains is not None:
        selected = _normalize_domain_list(selected_domains)
        manual = [name for name in selected if name not in auto_domains]
        excluded = [name for name in auto_domains if name not in selected]
    else:
        manual = _normalize_domain_list(manual_domains)
        excluded = _normalize_domain_list(excluded_auto_domains)

    effective = [name for name in auto_domains if name not in excluded]
    effective.extend(name for name in manual if name not in effective)
    return effective, manual, excluded
