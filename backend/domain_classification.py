"""Rule-based legal domain classification and manual assignment reconciliation."""

from __future__ import annotations

from collections import Counter
from functools import lru_cache
import json
import re
from typing import List


# Strong terms establish a subject, keywords only corroborate it.
LEGAL_DOMAINS_V2 = {
    "建设工程": {
        "strong_words": [
            "建设工程", "工程施工", "施工合同", "工程款", "工程造价",
            "竣工结算", "建筑工程", "分包合同", "工程质量", "施工单位",
            "工程变更", "竣工验收", "工程价款", "实际施工人",
            "EPC总承包", "工程勘察", "建筑施工", "工程结算", "分包工程", "违法分包", "工程总承包",
            "资质借用", "停窝工", "工期索赔", "工程招投标", "工程招标",
        ],
        "keywords": [
            "发包人", "承包人", "分包", "总包", "监理", "工期",
            "结算", "工程量", "施工图", "建设单位", "施工方", "发包方", "承包方", "工程项目",
        ],
        "min_score": 10,
        "min_density": 1.5,
        "min_strong_hits": 1,
    },
    "强制执行": {
        "strong_words": [
            "强制执行", "申请执行", "被执行人", "执行法院", "执行标的",
            "执行依据", "执行和解", "中止执行", "终止执行", "恢复执行",
            "执行财产", "执行款", "执行拍卖", "司法拍卖", "执行回转",
            "终结本次执行", "执行终本", "参与分配", "执行分配方案", "执行查控",
            "财产查控", "执行程序", "拒不执行判决", "执行局", "执行裁定",
            "刑事涉财产执行", "刑事裁判涉财产", "保全转执行",
        ],
        "keywords": [
            "查封", "扣押", "冻结", "拍卖", "划拨",
            "执行申请人", "执行期限", "执行难",
        ],
        "min_score": 10,
        "min_density": 1.5,
        "min_strong_hits": 1,
    },
    "执行异议与复议": {
        "strong_words": [
            "执行异议", "案外人异议", "执行异议之诉", "异议复议",
            "执行复议", "执行行为异议", "执行异议和复议", "执行异议与复议",
            "排除强制执行", "排除执行", "追加被执行人", "变更被执行人",
            "申请执行人异议之诉", "许可执行之诉", "执行标的异议", "对执行行为提出异议",
            "执行行为的异议", "追加为被执行人", "变更为被执行人",
        ],
        "keywords": [
            "撤销执行", "执行异议人", "案外人",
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
            "国企合规", "国有企业合规", "国有资产监管", "国有资产管理",
            "股东除名", "公司僵局", "股东知情权", "利润分配纠纷", "股权代持",
            "股东出资", "抽逃出资", "出资加速", "公司人格否认", "法人人格否认",
            "人格混同", "股东代表诉讼", "公司决议", "股权回购", "股权激励",
            "股东会", "注册资本", "合伙企业法", "公司登记", "公司解散",
            "公司法人独立", "公司法定代表人", "公司股东", "股东责任",
        ],
        "keywords": [
            "股东", "股权", "董事", "监事", "出资", "增资", "减资",
            "清算", "董事会", "法定代表人", "有限责任公司",
            "股份有限公司",
        ],
        "min_score": 12,
        "min_density": 2.0,
        "min_strong_hits": 1,  # 必须命中至少1个强词
    },
    "商事仲裁": {
        "strong_words": [
            "仲裁协议", "仲裁庭", "仲裁裁决", "仲裁申请", "仲裁机构",
            "仲裁规则", "撤销裁决", "不予执行裁决", "仲裁条款",
            "CIETAC", "ICC仲裁", "仲裁地", "仲裁员", "商事仲裁", "仲裁法",
            "仲裁委员会", "仲裁司法审查",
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
            "根本违约", "预期违约", "合同目的落空", "合同编", "合同法",
            "合同无效", "合同生效", "解除合同", "合同成立", "合同解释",
            "合同的效力", "合同的解除", "合同的履行", "合同的成立",
            "违约金", "买卖合同", "租赁合同", "民间借贷", "债权转让",
        ],
        "keywords": [
            "合同条款", "定金", "缔约", "要约", "承诺",
        ],
        # 注意：去掉"合同"本身作为关键词，防止凡提合同的文章都入库
        "min_score": 12,
        "min_density": 2.5,    # 每千字至少2.5分
        "min_strong_hits": 1,  # 必须命中至少1个强词（纯靠普通词不行）
    },
    "房地产": {
        "strong_words": [
            "房地产", "商品房", "房屋买卖", "二手房", "房屋租赁",
            "土地使用权出让", "预售许可", "按揭贷款", "房产证",
            "物业管理纠纷", "业主委员会", "物业服务", "物业费",
            "预售合同", "房屋交付", "网签合同", "限购政策",
            "房屋征收", "土地征收", "购房人", "征地补偿",
        ],
        "keywords": [
            "房产", "土地使用权", "不动产", "预售", "不动产登记",
            "房贷", "按揭", "物业", "楼盘", "开发商",
        ],
        "min_score": 10,
        "min_density": 1.5,
        "min_strong_hits": 1,
    },
    "知识产权": {
        "strong_words": [
            "知识产权", "著作权侵权", "商标侵权", "专利侵权",
            "不正当竞争", "商业秘密", "专利权", "商标权",
            "著作权", "版权纠纷", "专利法", "商标法", "版权侵权",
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
            "劳动仲裁委员会", "工伤职工", "工伤保险", "劳动关系",
            "劳动法", "工资支付", "拖欠工资", "农民工工资",
        ],
        "keywords": [
            "用人单位", "劳动者", "裁员", "工伤",
            "社会保险", "保密协议", "劳动报酬",
        ],
        # 去掉"工资"——太多非劳动法文章也会提到
        "min_score": 10,
        "min_density": 1.5,
        "min_strong_hits": 1,
    },
    "刑事法律": {
        "strong_words": [
            "刑事辩护", "无罪辩护", "量刑情节", "刑事诉讼",
            "公诉机关", "刑事附带民事", "认罪认罚", "辩护意见",
            "刑事案件", "刑事判决", "犯罪构成", "罪名",
            "不起诉决定", "逮捕决定", "取保候审", "刑事追诉",
            "定罪量刑", "证据裁判", "无罪推定", "刑事证据", "刑事拘留",
            "诈骗罪", "非法集资", "职务侵占", "挪用资金", "拒不执行判决",
            "拒执罪", "拒不支付劳动报酬罪", "刑法修正案", "量刑", "刑法", "刑事法律",
        ],
        "keywords": [
            "犯罪", "刑事", "起诉", "辩护",
            "无罪", "有罪", "检察院", "公诉", "自诉", "刑事责任",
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
            "行政强制执行", "行政确认", "行政裁决", "行政法规", "行政协议",
            "行政强制法", "行政执法", "行政允诺", "行政法",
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
            "证券虚假陈述", "私募基金", "股票质押", "可转债", "融资租赁",
            "金融借款", "商业汇票", "票据法", "保险合同", "信托法", "金融证券",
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
            "债权人会议", "破产财产", "破产申请", "破产法", "重整计划", "预重整",
            "破产债权", "破产程序", "破产原因",
            "破产审判", "破产案件", "破产企业", "破产受理", "执行转破产", "执转破",
        ],
        "keywords": [
            "破产", "管理人", "债权申报", "破产费用", "债务重组",
        ],
        "min_score": 8,
        "min_density": 1.2,
        "min_strong_hits": 1,
    },
    "侵权责任": {
        "strong_words": [
            "侵权责任", "侵权赔偿", "人身损害赔偿", "精神损害抚慰金",
            "产品责任", "医疗损害", "交通事故赔偿", "环境污染侵权",
            "高空抛物", "医疗事故鉴定", "网络侵权", "安全保障义务",
            "交通事故责任", "机动车事故", "产品缺陷", "医疗过错",
        ],
        "keywords": [
            "侵权", "损害赔偿", "人身损害", "精神损害",
            "交通事故", "医疗纠纷", "护理费", "误工费",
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
            "探视权", "抚养费", "赡养费", "夫妻债务", "夫妻共同债务",
            "子女抚养", "抚养权", "探望权", "婚姻家庭", "婚内财产", "意定监护",
            "遗嘱效力", "遗产继承", "夫妻财产", "离婚财产", "离婚", "继承纠纷",
        ],
        "keywords": [
            "婚姻", "赡养", "继承", "遗产",
            "遗嘱", "家暴", "收养",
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
            "税务处罚", "进项税额", "增值税抵扣", "增值税", "土地增值税",
            "企业所得税", "个人所得税", "税收征管", "税费征管", "房产税",
            "契税", "印花税", "涉税", "税务", "税法",
        ],
        "keywords": [
            "税收", "纳税", "征税", "所得税", "税款", "税务局", "关税",
        ],
        # 去掉"发票"——很多非税务文章也会提到发票
        "min_score": 10,
        "min_density": 1.5,
        "min_strong_hits": 1,
    },
    "刑民交叉": {},  # 使用专用函数 _is_xingmin_cross()，此处留空占位
    "担保合同": {
        "strong_words": [
            "保证合同", "连带保证", "一般保证", "保证担保", "保证人",
            "被保证人", "保证期间", "保证责任", "保证债权", "保证范围",
            "最高额保证", "保证保险", "独立保证", "债务加入", "担保合同", "连带责任保证",
            "对外担保", "担保制度", "担保效力", "担保无效", "无效担保",
        ],
        "strong_words_2": [
            "抵押合同", "抵押权", "抵押登记", "不动产抵押", "动产抵押",
            "最高额抵押", "浮动抵押", "共同抵押", "抵押物", "抵押人",
            "抵押权人", "抵押权实现", "抵押合同效力", "抵押期限",
            "居住权抵押", "在先抵押", "后顺位抵押", "余额抵押", "抵押顺位",
        ],
        "strong_words_3": [
            "质押合同", "质权", "质权设立", "质物", "质权人",
            "质押人", "动产质押", "权利质押", "应收账款质押",
            "质押合同效力", "质权实现", "质权保全", "转质",
            "最高额质押", "流动性支持函", "质押登记", "股权质押",
        ],
        "strong_words_4": [
            "留置权", "留置权成立",
            "让与担保", "让与式担保", "股权转让担保", "所有权保留",
            "反担保", "反担保人",
            "共同担保", "混合担保", "物的担保", "人的担保",
            "担保物权", "担保资格",
        ],
        "keywords": [
            "被担保人", "担保债务",
            "抵押预告登记",
        ],
        "min_score": 30,
        "min_density": 6.0,
        "min_strong_hits": 2,  # 至少命中2个不同强词
        "min_category_hits": 1,
    },
}

# 兼容旧逻辑：提供一个扁平关键词列表（供部分工具函数使用）
LEGAL_DOMAINS = {
    name: (
        [w for key, words in cfg.items() if key.startswith("strong_words") for w in words] + cfg.get("keywords", [])
        if isinstance(cfg, dict) else cfg
    )
    for name, cfg in LEGAL_DOMAINS_V2.items()
}

# ─────────────────────────────────────────────
# 刑民交叉专用分类函数（必须在 init_db 之前定义）
# ─────────────────────────────────────────────

_CROSS_MARKERS = ("刑民交叉", "民刑交叉", "刑民并案", "刑民交织", "刑民并行", "先刑后民", "先民后刑",
                  "涉刑合同", "犯罪与合同效力")


def _is_xingmin_cross(text: str, *, reasons: dict[str, str] | None = None,
                      evidence: list[str] | None = None) -> bool:
    """Require independently matched civil and criminal vocabulary."""
    criminal_strong = sum(text.count(kw) for kw in _CROSS_MARKERS)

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

    # Repeating “合同诈骗罪” must not manufacture both a civil contract issue
    # and two criminal charges from the same phrase.
    criminal_pattern = _core_pattern(tuple(CRIMINAL_KW_HARD))
    criminal_hits = criminal_pattern.findall(text)
    criminal_hard_score = len(criminal_hits)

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
    civil_hits = _core_pattern(tuple(CIVIL_KW)).findall(criminal_pattern.sub(" ", text))
    civil_score = len(civil_hits)
    civil_variety = len(set(civil_hits))

    # 刑事方向判定：强特征词≥2次 或 (强特征词1次+核心罪名词≥1) 或 核心罪名词≥3
    criminal_ok = (criminal_strong >= 2) or (criminal_strong >= 1 and criminal_hard_score >= 1) or (criminal_hard_score >= 3)
    # 民商事方向判定：高总频或高多样性
    civil_ok = (civil_score >= 8) or (civil_variety >= 6)

    if reasons is not None:
        if not criminal_ok and not civil_ok:
            reasons["刑民交叉"] = "刑事和民商事两方面的关键词都未达到交叉识别条件。"
        elif not criminal_ok:
            reasons["刑民交叉"] = "民商事关键词已达标，但刑事及交叉主题词出现次数不足。"
        elif not civil_ok:
            reasons["刑民交叉"] = f"民商事关键词出现 {civil_score} 次，共 {civil_variety} 种，未达到 8 次或 6 种的要求。"
    if criminal_ok and civil_ok and evidence is not None:
        marker = criminal_hits[0] if criminal_hits else next(word for word in _CROSS_MARKERS if word in text)
        evidence.append(f"文中同时出现「{marker}」和「{civil_hits[0]}」等交叉主题词")
    return criminal_ok and civil_ok


# Source lines, links, reading lists and citation names are weak evidence of
# subject matter. Keep the surrounding discussion and all original article data.
_METADATA_LINE = re.compile(
    r"^[【\[]?(?:作者(?:简介)?|来源|原载|供稿|责编|编辑|校对|审校|版权声明|本文来源|文章来源|"
    r"专业领域|执业领域|业务领域|参考法条|相关法条|法条链接|引用法条|关键词来源)\s*[:：|｜】\]]"
)
_FOOTER = re.compile(r"^(?:参考文献|延伸阅读|相关阅读|推荐阅读|往期推荐|更多推荐|参考资料|注释)(?:$|[：:])")
_COPYRIGHT = re.compile(r"^(?:本文|本文章|本作品)?(?:著作权|版权|知识产权)(?:均|全部)?归(?:原?作者|原?出处|本站|本号)")
_CITATION = re.compile(r"《[^《》\n]{1,80}》(?=\s*第[一二三四五六七八九十百千万零〇两\d]+条)")


def clean_domain_text(text: str, *, keep_citations: bool = False) -> str:
    """Clean plain text for topic matching, retaining law names in article titles."""
    lines = []
    for line in (text or "").splitlines():
        line = line.strip().strip("#* \t")
        if _FOOTER.match(line):
            break
        if not line or _METADATA_LINE.match(line) or _COPYRIGHT.match(line):
            continue
        lines.append(line)
    value = re.sub(r"https?://[^\s)）]+", " ", "\n".join(lines), flags=re.I)
    return value if keep_citations else _CITATION.sub(" ", value)


# Contexts where a literal substring would point to the wrong parent.
_MASKS = {
    "合同法": re.compile(r"劳动合同|(?:融资|房屋)租赁(?=合同)|(?:商品房|房屋)买卖(?=合同)"),
    "强制执行": re.compile(r"(?:排除|行政)强制执行|(?:追加|变更)为?被执行人|申请执行人(?:执行)?异议之诉|执行标的异议"),
    "公司法": re.compile(r"公司法(?=务|律顾问|人(?!格|独立))|股权转让(?=担保)"),
    "商事仲裁": re.compile(r"劳动(?:人事)?(?:争议)?(?:调解)?仲裁"),
    "房地产": re.compile(r"房地产(?:开发)?(?:有限责任|股份有限|有限)?公司"),
}
_EXECUTION_CONTEXT = re.compile(r"申请执行人|被执行人|执行法院|执行标的|执行依据|执行裁定|执行程序|强制执行(?!法|措施)")
_GUARANTEE_ROLES = {"保证人", "被保证人", "反担保人", "抵押人", "质押人"}
_LABOR_DISPUTE = re.compile(r"劳动(?:人事)?(?:争议|仲裁)")
_COMMERCIAL_ARBITRATION = re.compile(r"商事仲裁|仲裁协议|仲裁条款|CIETAC|ICC仲裁")


@lru_cache(maxsize=64)
def _core_pattern(terms: tuple[str, ...]) -> re.Pattern:
    # Count each occurrence once. “执行异议之诉” is not two independent hits.
    return re.compile("|".join(map(re.escape, sorted(terms, key=len, reverse=True))))


_OBJECTION = _core_pattern(tuple(LEGAL_DOMAINS_V2["执行异议与复议"]["strong_words"]))


def _sustained_body(hits: list[str]) -> bool:
    return len(hits) >= 5 or (len(hits) >= 3 and len(set(hits)) >= 2)


@lru_cache(maxsize=32)
def _title_pattern(domain: str, terms: tuple[str, ...]) -> re.Pattern:
    # Unambiguous specialist phrases are shared with the child vocabulary.
    # Broader terms only apply once their parent has been established.
    from .domain_taxonomy import CHILD_TOPIC_RULES
    contextual = {"以物抵债", "网络拍卖", "可得利益", "劳动报酬", "安全保护义务",
                  "债权确认", "债权审查", "审查债权", "银行贷款", "工资支付"}
    # A general objection is filed under the specialized domain. The
    # legacy execution subtopic is useful only alongside an execution measure.
    phrases = [word for topic, group in CHILD_TOPIC_RULES.get(domain, ()) if topic not in {"执行异议", "管理人履职"}
               for word in group if len(word) >= 4 and word not in contextual]
    return _core_pattern(tuple(dict.fromkeys((*terms, *phrases))))


def _match_description(area: str, hits: list[str]) -> str:
    # Use the same non-overlapping matches as the score and keep preview text short.
    unique = list(dict.fromkeys(hits))
    if len(unique) == 1 and len(hits) > 1:
        return f"{area}中「{unique[0]}」出现 {len(hits)} 次"
    return f"{area}含「{'」「'.join(unique[:2])}」"


def classify_domains(text: str, *, title: str | None = None, summary: str | None = None,
                     reasons: dict[str, str] | None = None,
                     evidence: dict[str, str] | None = None) -> List[str]:
    """Rank legal subjects by title, then summary, then sustained body evidence.

    Article callers supply separate fields. Legacy single-string callers retain
    their first-40-character title heuristic and score explanations. Passing an
    empty reasons dictionary reports the first unmet condition per root.
    Evidence describes only the returned subjects, never a discarded match.
    """
    if reasons:
        reasons = None
    structured = title is not None or summary is not None
    body = clean_domain_text(text[:9000] if structured else text, keep_citations=not structured)
    headline = clean_domain_text(title or "", keep_citations=True) if structured else body[:40]
    abstract = clean_domain_text((summary or "")[:1200])
    if structured:
        # Imports sometimes repeat the title and summary verbatim in the body.
        for prefix in (headline, abstract):
            if prefix and body.startswith(prefix):
                body = body[len(prefix):].lstrip()
    focus = "\n".join((headline, abstract))
    title_objection = _OBJECTION.search(headline)
    objection = title_objection or _OBJECTION.search(abstract)
    labor_dispute = _LABOR_DISPUTE.search(focus) and not _COMMERCIAL_ARBITRATION.search(focus)
    found = []
    for domain, cfg in LEGAL_DOMAINS_V2.items():
        if domain == "刑民交叉":
            markers = [word for word in _CROSS_MARKERS if word in headline]
            cross_evidence = []
            if structured and markers:
                found.append((domain, 2, 25, _match_description("标题", markers)))
            elif _is_xingmin_cross(focus + "\n" + body if structured else body, reasons=reasons, evidence=cross_evidence):
                if structured and not any(word in focus for word in (*_CROSS_MARKERS, "涉刑", "刑事", "犯罪", "诈骗")):
                    if reasons is not None:
                        reasons[domain] = "仅正文同时提到刑事与民商事词语，标题和摘要没有交叉议题。"
                else:
                    found.append((domain, 1, 10, cross_evidence[0]))
            continue

        heading, intro, content = headline, abstract, body
        mask = _MASKS.get(domain)
        if mask:
            heading, intro, content = (mask.sub(" ", part) for part in (heading, intro, content))
        if domain == "强制执行":
            # In an objection action, parties and the disputed asset are not
            # independent execution issues. A sale or a payment plan still is.
            # Weaker fields cannot erase an independently stated title.
            if title_objection:
                heading = _EXECUTION_CONTEXT.sub(" ", heading)
            if objection:
                intro = _EXECUTION_CONTEXT.sub(" ", intro)
            if objection or (structured and _sustained_body(_OBJECTION.findall(body))):
                content = _EXECUTION_CONTEXT.sub(" ", content)
        if domain == "商事仲裁" and labor_dispute:
            if reasons is not None:
                reasons[domain] = "劳动争议中的仲裁用语归入劳动法，没有独立的商事仲裁主题。"
            continue

        groups = [words for key, words in cfg.items() if key.startswith("strong_words")]
        terms = tuple(word for words in groups for word in words)
        pattern = _core_pattern(terms)
        # Multi-group rules require a term belonging to a named group.
        title_pattern = _title_pattern(domain, terms) if structured and len(groups) == 1 else pattern
        title_hits = title_pattern.findall(heading)
        intro_hits = pattern.findall(intro)
        body_hits = pattern.findall(content)
        combined = "\n".join((heading, intro, content)) if structured else content
        hits = set(title_hits + intro_hits + body_hits if structured else body_hits)
        # A precise guarantee issue in the title stands on its own, unlike
        # “保证人” which often identifies a party in a different dispute.
        if domain == "担保合同":
            if structured and hits and hits <= _GUARANTEE_ROLES:
                if reasons is not None:
                    reasons[domain] = "仅出现担保当事人称谓，未明确涉及保证责任、抵押权等担保主题。"
                continue
            title_hits = [word for word in title_hits if word not in _GUARANTEE_ROLES]
        direct = bool(title_hits)
        required = 1 if direct else cfg["min_strong_hits"]
        if len(hits) < required:
            if reasons is not None:
                if hits:
                    reasons[domain] = f"只匹配到 {len(hits)} 种核心词，至少需要 {required} 种。"
                elif domain == "强制执行" and objection:
                    reasons[domain] = "异议救济归入「执行异议与复议」，没有另行匹配到执行措施等独立主题。"
                else:
                    keyword = next((word for word in cfg["keywords"] if word in combined), "")
                    prefix = f"提到“{keyword}”，但" if keyword else ""
                    examples = "、".join(f"“{w}”" for w in terms[:2])
                    reasons[domain] = f"{prefix}未出现{examples}等核心词。"
            continue
        categories = cfg.get("min_category_hits", 0)
        if categories and sum(any(w in hits for w in group) for group in groups) < categories:
            if reasons is not None:
                reasons[domain] = f"核心词覆盖不足，至少需要 {categories} 类。"
            continue

        if structured:
            # A passing mention in a summary or the first line of the body
            # cannot add a second subject. Body-only dossiers need multiple
            # independent phrases or a repeated, distinctive term.
            supported = len(intro_hits) >= 2 or bool(intro_hits and len(body_hits) >= 2)
            if not direct and not supported and not _sustained_body(body_hits):
                if reasons is not None:
                    word = (title_hits or intro_hits or body_hits)[0]
                    reasons[domain] = f"标题未明确这一主题。「{word}」等核心词在摘要出现 {len(intro_hits)} 次、正文出现 {len(body_hits)} 次，依据不足。"
                continue
            priority = 2 if direct else 1 if supported else 0
            # Cap repeated phrases so a long appendix cannot outweigh the title.
            score = 25 * len(set(title_hits)) + 15 * len(intro_hits)
            score += 5 * sum(min(count, 4) for count in Counter(body_hits).values())
            score += sum(min(combined.count(w), 3) for w in cfg["keywords"])
        else:
            if len(body_hits) < 2 and not direct:
                if reasons is not None:
                    reasons[domain] = f"核心词“{body_hits[0]}”只出现 1 次，且未出现在开头 40 字内。"
                continue
            priority = 2 if direct else 0
            lead = content[:150]
            score = 5 * len(body_hits) + 20 * len(pattern.findall(lead))
            score += sum(content.count(w) + 4 * lead.count(w) for w in cfg["keywords"])

        # Appending background material cannot dilute an established summary.
        if priority == 0 and score / max(len(combined) / 1000, 0.5) < cfg["min_density"]:
            if reasons is not None:
                reasons[domain] = f"相关词加权得分为 {score} 分，按篇幅折算后低于每千字 {cfg['min_density']:g} 分的要求。"
            continue
        if not direct and score < cfg["min_score"]:
            if reasons is not None:
                reasons[domain] = f"相关词加权得分为 {score} 分，未达到 {cfg['min_score']} 分。"
            continue
        description = ""
        if evidence is not None:
            if direct:
                description = _match_description("标题" if structured else "正文开头", title_hits)
            elif intro_hits:
                description = _match_description("摘要", intro_hits)
                if len(intro_hits) == 1:
                    description += "，" + _match_description("正文", body_hits)
            else:
                description = _match_description("正文", body_hits)
        found.append((domain, priority, score, description))

    found.sort(key=lambda item: (-item[1], -item[2]))
    result = []
    for rank, (domain, priority, _, description) in enumerate(found, start=1):
        if structured and priority == 0 and found[0][1] > 0:
            if reasons is not None:
                reasons[domain] = "仅正文匹配，标题或摘要已明确其他主题，未将其列为独立领域。"
        elif rank > 5:
            if reasons is not None:
                reasons[domain] = f"该领域得分排第 {rank}，本地规则只选前 5 个领域。"
        else:
            result.append(domain)
            if evidence is not None:
                evidence[domain] = description
    return result or ["综合法律"]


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
