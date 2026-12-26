"""Two-level article taxonomy and non-destructive classification state."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import sqlite3
import unicodedata
from typing import Any, Iterable


# Specific legal issues found in article titles and summaries. These are
# proposals, never formal catalog entries until the user accepts them.
CHILD_TOPIC_RULES: dict[str, tuple[tuple[str, tuple[str, ...]], ...]] = {
    "建设工程": (
        ("工程价款与优先受偿", ("工程价款", "工程款", "建工优先权", "工程优先权", "竣工结算")),
        ("招标投标", ("招标", "投标", "中标")),
        ("资质借用与转包", ("工程挂靠", "挂靠施工", "挂靠人", "资质借用", "借用资质", "转包", "违法分包")),
        ("工程质量与验收", ("工程质量", "施工质量", "竣工验收", "工程验收")),
        ("实际施工人", ("实际施工人",)),
        ("工期与索赔", ("工期延误", "工期顺延", "工期索赔", "延误工期", "延长工期", "停窝工", "窝工损失")),
    ),
    "强制执行": (
        # A challenge to enforcement and an independent suit have different topics.
        ("执行异议", ("执行异议程序", "执行异议审查", "执行异议裁定", "执行异议申请")),
        ("司法拍卖与以物抵债", ("司法拍卖", "执行拍卖", "网络拍卖", "网拍公告", "流拍", "以物抵债", "抵债裁定")),
        ("参与分配", ("参与分配", "执行分配方案", "执行财产分配")),
        ("执行回转", ("执行回转", "回转执行")),
        ("执行终本与恢复", ("终结本次执行", "终本", "恢复执行")),
    ),
    "合同法": (
        ("合同效力", ("合同效力", "合同无效", "无效合同", "合同生效", "可撤销合同", "合同的效力")),
        ("违约责任", ("违约责任", "违约金", "可得利益")),
        ("合同解除", ("合同解除", "解除合同")),
        ("买卖合同", ("买卖合同",)),
        ("租赁合同", ("租赁合同", "设备租赁", "车辆租赁")),
        ("民间借贷", ("民间借贷", "民间借款")),
        ("格式条款", ("格式条款", "格式合同")),
    ),
    "破产法": (
        ("破产重整", ("破产重整", "重整计划", "预重整", "重整程序", "申请重整", "重整投资人")),
        ("破产清算", ("破产清算", "宣告破产", "破产财产分配", "破产财产变价")),
        ("管理人履职", ("破产管理人", "管理人报酬", "管理人履职", "管理人职责", "指定管理人", "更换管理人", "管理人责任")),
        ("债权申报与审查", ("债权申报", "债权审查", "债权确认", "申报债权", "审查债权", "债权表异议")),
        ("取回权与抵销权", ("取回权", "破产抵销", "破产债权抵销", "抵销权")),
    ),
    "公司法": (
        ("股东出资", ("股东出资", "抽逃出资", "出资加速", "未缴出资", "出资义务", "认缴出资", "出资期限", "资本充实")),
        ("股权转让", ("股权转让", "转让股权", "股权受让", "受让股权")),
        ("股权代持", ("股权代持", "代持股权", "隐名股东", "名义股东", "股份代持")),
        ("公司决议与治理", ("公司决议", "股东会决议", "股东大会决议", "董事会决议", "公司治理")),
        ("公司人格否认", ("人格否认", "人格混同", "滥用公司法人独立地位", "揭开公司面纱")),
        ("公司清算", ("公司清算", "公司解散", "解散公司", "强制清算", "清算义务人")),
    ),
    "房地产": (
        ("商品房买卖", ("商品房买卖", "商品房销售", "商品房预售", "商品房消费者", "购房合同")),
        ("房屋租赁", ("房屋租赁", "租赁房屋", "房屋出租", "租房合同", "商铺租赁")),
        ("土地征收与补偿", ("土地征收", "征地补偿", "房屋征收", "土地补偿费", "征地拆迁")),
        ("物业服务", ("物业服务", "物业费")),
    ),
    "担保合同": (
        ("保证责任", ("保证责任", "保证合同", "一般保证", "连带保证", "连带责任保证", "保证期间", "保证债权", "最高额保证")),
        ("抵押权", ("抵押权", "抵押登记", "抵押合同", "抵押顺位", "最高额抵押")),
        ("质权", ("质权", "质押合同", "质押登记", "权利质押", "动产质押", "应收账款质押", "股权质押")),
        ("让与担保", ("让与担保", "让与式担保", "股权转让担保")),
        ("担保效力", ("担保效力", "担保合同效力", "担保合同无效", "担保合同的效力", "对外担保", "担保无效", "无效担保")),
    ),
    "金融证券": (
        ("私募基金", ("私募基金", "私募投资基金", "私募股权", "私募管理人")),
        ("融资租赁", ("融资租赁",)),
        ("金融借款", ("金融借款", "银行借款", "银行贷款", "金融机构借款", "金融机构贷款")),
    ),
    "商事仲裁": (
        ("仲裁协议", ("仲裁协议", "仲裁条款")),
        ("裁决撤销与执行", ("撤销仲裁裁决", "仲裁裁决执行", "执行仲裁裁决", "仲裁裁决的执行", "仲裁裁决撤销", "仲裁裁决不予执行")),
    ),
    "行政法": (
        ("行政诉讼", ("行政诉讼", "行政起诉")),
        ("行政复议", ("行政复议",)),
        ("行政处罚", ("行政处罚",)),
        ("政府信息公开", ("政府信息公开",)),
    ),
    "知识产权": (
        ("商标", ("商标侵权", "商标权", "商标注册", "注册商标", "商标撤销", "商标无效", "驰名商标")),
        ("著作权", ("著作权", "版权侵权", "版权许可", "版权纠纷")),
        ("专利", ("专利侵权", "专利权", "专利无效", "专利申请", "专利许可")),
    ),
    "劳动法": (
        ("劳动合同", ("劳动合同", "劳动关系")),
        ("工资支付", ("工资支付", "拖欠工资", "农民工工资", "工资拖欠", "劳动报酬")),
        ("工伤", ("工伤认定", "工伤保险", "工伤赔偿", "工伤待遇")),
    ),
    "执行异议与复议": (
        ("执行异议之诉", ("执行异议之诉", "案外人异议之诉", "申请执行人异议之诉", "执行异议诉讼", "许可执行之诉")),
        ("案外人执行异议", ("案外人执行异议", "案外人异议", "案外人提出执行异议", "执行标的异议")),
        ("执行行为异议", ("执行行为异议", "对执行行为提出异议", "执行行为的异议")),
        ("执行复议", ("执行复议", "执行异议复议", "执行异议与复议", "执行异议和复议")),
        ("追加变更被执行人", ("追加被执行人", "变更被执行人", "追加为被执行人", "变更为被执行人", "变更、追加被执行人")),
    ),
    "刑事法律": (
        ("刑事证据", ("刑事证据", "非法证据排除", "排除非法证据", "口供补强")),
        ("刑事辩护", ("刑事辩护", "辩护权", "有效辩护")),
        ("强制措施", ("取保候审", "羁押必要性", "刑事拘留", "监视居住")),
        ("定罪与量刑", ("定罪", "量刑", "认罪认罚", "缓刑")),
        ("财产犯罪", ("诈骗罪", "职务侵占", "挪用资金", "非法集资")),
    ),
    "侵权责任": (
        ("人身损害赔偿", ("人身损害", "伤残赔偿", "死亡赔偿", "精神损害")),
        ("交通事故责任", ("交通事故", "机动车事故")),
        ("医疗损害责任", ("医疗损害", "医疗过错", "医疗事故")),
        ("网络侵权", ("网络侵权", "网络暴力", "网络诽谤")),
        ("安全保障义务", ("安全保障义务", "安全保护义务")),
        ("产品责任", ("产品责任", "产品缺陷", "缺陷产品")),
    ),
    "婚姻家事": (
        ("离婚与财产分割", ("离婚协议", "离婚纠纷", "协议离婚", "离婚诉讼", "离婚财产", "夫妻共同财产", "婚内财产", "夫妻财产分割")),
        ("夫妻债务", ("夫妻共同债务", "夫妻债务")),
        ("子女抚养", ("子女抚养", "抚养权", "抚养费", "探望权")),
        ("继承与遗嘱", ("继承权", "继承纠纷", "法定继承", "代位继承", "遗嘱", "遗产分割", "遗产管理人", "遗赠")),
        ("赡养与监护", ("赡养", "监护权", "意定监护")),
    ),
    "刑民交叉": (
        ("刑民交叉程序", ("刑民交叉", "民刑交叉", "先刑后民", "刑民并行")),
        ("涉刑合同效力", ("涉刑合同", "犯罪与合同效力")),
        ("涉案财产返还", ("涉案财产返还", "追赃退赔", "刑事退赔")),
    ),
    "民事诉讼法": (
        ("管辖", ("管辖权异议", "协议管辖", "专属管辖", "级别管辖", "地域管辖", "移送管辖", "指定管辖", "管辖法院")),
        ("证据与证明", ("举证责任", "证明标准", "高度盖然性", "诉讼自认", "诉讼中自认", "证据规则", "举证期限")),
        ("诉讼主体", ("诉讼主体", "当事人适格", "当事人资格", "第三人撤销之诉", "独立请求权第三人", "追加第三人", "第三人参加诉讼", "共同诉讼")),
        ("诉讼时效", ("诉讼时效", "时效中断", "时效中止")),
        ("保全与执行", ("财产保全", "行为保全", "诉前保全", "诉中保全", "保全错误", "保全担保")),
        ("上诉与二审", ("上诉权", "上诉期", "撤回上诉", "上诉程序", "二审程序", "二审审理", "二审改判", "二审发回重审")),
    ),
    "物权": (
        ("不动产登记", ("不动产登记", "预告登记", "异议登记")),
        ("所有权与共有", ("所有权确认", "所有权归属", "所有权转移", "房屋所有权", "建筑物区分所有权", "按份共有", "共同共有", "共有物分割")),
        ("善意取得", ("善意取得",)),
        ("用益物权", ("用益物权", "土地承包经营权", "居住权", "地役权")),
        ("担保物权", ("担保物权", "担保顺位", "留置权")),
        ("占有保护", ("占有保护", "占有返还", "占有物返还")),
    ),
    "民商事审判": (
        ("裁判规则与司法解释", ("民商事裁判规则", "民商事司法解释", "九民纪要", "八民纪要", "民事审判会议纪要", "商事审判会议纪要")),
        ("证据与事实认定", ("证据与事实认定", "事实认定规则", "证据认定规则", "证明力判断", "证据采信规则", "证据审核认定")),
        ("法律适用", ("统一法律适用", "法律适用统一", "法律溯及力", "新旧法衔接", "时间效力", "类案检索")),
        ("裁判文书与说理", ("裁判文书", "裁判说理", "判决说理")),
        ("审判程序", ("民商事审判程序", "民事审判程序", "审判管理", "审判组织")),
    ),
    "审判监督程序（再审程序）": (
        ("再审申请与审查", ("再审申请", "申请再审", "再审审查")),
        ("再审事由", ("再审事由", "再审新证据", "再审中的新证据", "再审理由")),
        ("检察监督", ("民事检察监督", "再审检察建议", "民事抗诉", "检察抗诉")),
        ("再审审理", ("再审审理", "再审程序", "提审", "指令再审")),
    ),
    "税务": (
        ("企业所得税", ("企业所得税",)),
        ("土地增值税", ("土地增值税",)),
        ("增值税", ("增值税",)),
        ("税收征管", ("税收征管", "税费征管")),
    ),
}

# Accepted catalogs may retain either historical spelling.
CHILD_TOPIC_RULES["民事诉讼"] = CHILD_TOPIC_RULES["民事诉讼法"]
CHILD_TOPIC_TERMS = {(root, name): terms for root, topics in CHILD_TOPIC_RULES.items() for name, terms in topics}

# Specific legacy topics remain usable without proposing their narrower names
# alongside a standard topic. For instance, 股权 alone cannot imply a security.
CHILD_TOPIC_TERMS.update({
    ("公司法", "股权让与担保"): ("股权让与担保", "股权让与式担保", "股份让与担保", "股权转让担保"),
    ("公司法", "国有资产管理"): ("国有资产管理", "国有资产监管", "国有资产交易", "国有资产转让"),
    ("合同法", "民间借贷合同效力"): ("民间借贷合同效力", "民间借贷合同的效力", "民间借贷合同无效", "民间借贷合同生效"),
    ("税务", "企业重组所得税"): ("重组所得税", "企业重组业务企业所得税", "企业重组企业所得税", "企业重组税务处理", "特殊性税务处理", "一般性税务处理"),
    ("金融证券", "商业汇票与电子凭证监管"): ("商业汇票", "商业承兑汇票", "银行承兑汇票", "电子债权凭证", "应收账款电子凭证", "供应链票据"),
    ("行政法", "行政允诺与信赖利益保护"): ("行政允诺", "政府允诺", "行政承诺", "行政信赖保护", "行政信赖利益", "信赖保护原则"),
    ("房地产", "土地权属与征收补偿"): ("土地权属", "土地使用权", "土地所有权", "建设用地使用权", "宅基地使用权", "土地确权"),
    ("房地产", "土地管理法与耕地保护"): ("土地管理法", "耕地保护", "永久基本农田", "耕地占补平衡"),
})

# AI used to describe the same reusable topic with a different case-specific
# phrase for nearly every article. Only these unambiguous families are folded
# together; unknown phrases stay as candidates awaiting another article.
SUGGESTION_FAMILIES: dict[str | None, tuple[tuple[str, str, tuple[str, ...]], ...]] = {
    None: (
        ("民事诉讼", r"民事诉讼|民事案件管辖|协议管辖|举证责任|诉讼[中外]?自认", ("民事诉讼", "民事管辖", "协议管辖", "举证责任", "诉讼自认")),
        ("民法总则", r"民法典总则|民事主体|民事法律行为", ("民法典总则", "民事主体", "民事法律行为")),
        ("物权", r"物权|共有与优先购买权|预告登记|善意取得", ("物权", "按份共有", "共同共有", "预告登记", "善意取得")),
        ("国有企业", r"国有企业|国有资产", ("国有企业", "国有资产")),
        ("民商事审判", r"民商事审判|民商事司法解释|八民纪要|九民纪要", ("民商事审判", "民商事司法解释", "八民纪要", "九民纪要")),
    ),
    "公司法": (
        ("公司清算", r"公司清算|公司解散|解散公司|强制清算|清算义务人", CHILD_TOPIC_TERMS["公司法", "公司清算"]),
        ("股东权益保护", r"股东权益|股东代表诉讼|股东知情权|股东派生诉讼", ("股东权益", "股东代表诉讼", "股东知情权", "股东派生诉讼")),
        ("国企合规", r"国企合规|国有企业合规|国有资产合规", ("国企合规", "国有企业合规", "国有资产合规")),
        ("公司人格否认", r"人格否认|人格混同|滥用公司法人独立|揭开公司面纱", CHILD_TOPIC_TERMS["公司法", "公司人格否认"]),
        ("股东出资", r"股东出资|认缴出资|抽逃出资|出资义务|出资加速|资本充实", CHILD_TOPIC_TERMS["公司法", "股东出资"]),
        ("股权代持", r"股权代持|代持股权|隐名股东|股份代持", CHILD_TOPIC_TERMS["公司法", "股权代持"]),
        ("股权转让", r"股权转让(?!担保)|转让股权|股权受让", CHILD_TOPIC_TERMS["公司法", "股权转让"]),
        ("公司决议与治理", r"公司决议|股东会决议|股东大会决议|董事会决议|公司治理", CHILD_TOPIC_TERMS["公司法", "公司决议与治理"]),
    ),
    "强制执行": (
        ("财产保全", r"财产保全|保全反担保", ("财产保全", "保全反担保", "保全转执行")),
        ("财产调查与查控", r"网络执行查控|财产调查|执行查控|财产查控", ("财产调查", "执行查控", "财产查控", "网络查控")),
        ("刑事涉财产执行", r"刑事追缴|刑事裁判涉财产|刑事涉财执行", ("刑事追缴", "刑事裁判涉财产", "刑事涉财执行", "刑事涉财产执行")),
        ("对待给付执行", r"对待给付", ("对待给付",)),
        ("执行款分配", r"执行回款|执行抵扣|执行款发放|执行款分配", ("执行回款", "执行抵扣", "执行款发放", "执行款分配")),
    ),
    "合同法": (
        ("民间借贷", r"民间借贷|民间借款", CHILD_TOPIC_TERMS["合同法", "民间借贷"]),
        ("合同效力", r"合同的?效力|合同生效|合同无效|无效合同|可撤销合同", CHILD_TOPIC_TERMS["合同法", "合同效力"]),
        ("合同履行", r"合同履行|继续履行合同|合同司法终止", ("合同履行", "继续履行合同", "合同司法终止")),
    ),
    "破产法": (
        ("购房人权益", r"购房.*权益|购房消费者", ("购房人权益", "购房消费者")),
        ("执行转破产", r"执行转破产", ("执行转破产", "执转破")),
        ("债权申报与审查", r"债权申报|债权确认|债权审查|申报债权|审查债权", CHILD_TOPIC_TERMS["破产法", "债权申报与审查"]),
    ),
    "行政法": (
        ("政府拖欠账款", r"政府.*拖欠.*账款|政府拖欠账款", ("政府拖欠账款", "政府机关拖欠")),
        ("环境保护", r"环境保护|环境监管", ("环境保护", "环境监管")),
    ),
    "刑民交叉": (
        ("刑民交叉程序", r"民刑交叉.*程序|刑民交叉.*处理|刑民交叉.*界限", CHILD_TOPIC_TERMS["刑民交叉", "刑民交叉程序"]),
        ("涉刑合同效力", r"涉刑合同|刑事犯罪与合同效力", CHILD_TOPIC_TERMS["刑民交叉", "涉刑合同效力"]),
    ),
}
CHILD_TOPIC_TERMS.update({(root, name): terms for root, families in SUGGESTION_FAMILIES.items()
                          if root is not None for name, _, terms in families})


# Match full topic names, not common fragments. In particular the lawsuit
# is separate from the objection procedure preceding it.
_TOPIC_ALIASES = {
    "案外人执行异议之诉": "执行异议之诉", "申请执行人执行异议之诉": "执行异议之诉",
    "国有资产监管": "国有资产管理",
    "申请执行人异议之诉": "执行异议之诉", "执行异议诉讼": "执行异议之诉",
    "许可执行之诉": "执行异议之诉", "案外人异议之诉": "执行异议之诉",
}


def topic_key(name: str) -> str:
    name = "".join(unicodedata.normalize("NFKC", name).casefold().split())
    return _TOPIC_ALIASES.get(name, name)


def is_visible_domain(name: str) -> bool:
    return topic_key(name) not in ("", "综合法律", "待分类") and not is_source_label(name)


def visible_domains(article) -> list[str]:
    excluded = set(_items(article["excluded_auto_domains"]))
    return [root for root in _items(article["domains"]) if root not in excluded and is_visible_domain(root)]


def preferred_children(catalog: list[dict]) -> dict[str, tuple[dict, dict]]:
    """Prefer a standard path, then the oldest ID. Drag order never changes ownership."""
    preferred = {}
    for root in catalog:
        for child in root["children"]:
            key = topic_key(child["name"])
            score = ((root["name"], key) not in CHILD_TOPIC_TERMS, child["name"] != key, child["id"])
            if key not in preferred or score < preferred[key][0]:
                preferred[key] = (score, root, child)
    return {key: (root, child) for key, (_, root, child) in preferred.items()}


def topic_conflict(catalog: list[dict], name: str, parent_id: int | None, *, skip_id=None) -> str:
    """One registered path per topic. Never equate merely related labels."""
    key = topic_key(name)
    if key in ("综合法律", "待分类"):
        return "请选择具体的专业领域或主题名称"
    if is_source_label(name) or (parent_id is not None and not any(root["id"] == parent_id for root in catalog)):
        return "请检查分类名称和所属领域"

    def comparable(value):
        return re.sub(r"(?:法律|法|纠纷|争议)$", "", topic_key(value))

    for root in catalog:
        root_name = root["name"]
        if root["id"] != skip_id and (key == topic_key(root_name) or
                (parent_id is None and comparable(name) == comparable(root_name))):
            return f"已有专业领域「{root_name}」"
        for child in root["children"]:
            if child["id"] != skip_id and (key == topic_key(child["name"]) or
                    (root["id"] == parent_id and comparable(name) == comparable(child["name"]))):
                return f"已有「{root_name} › {child['name']}」，请直接使用该分类"
    standard = [root for root in catalog if (root["name"], key) in CHILD_TOPIC_TERMS]
    if standard and all(root["id"] != parent_id for root in standard):
        return f"请将「{name}」建在「{standard[0]['name']}」下"
    return ""


def canonical_suggestion(name: str, parent_name: str | None) -> tuple[str, list[str]]:
    """Return a known broad topic and its matching terms, or the original name."""
    name = _TOPIC_ALIASES.get(name, name)
    if (parent_name, name) in CHILD_TOPIC_TERMS:
        return name, list(CHILD_TOPIC_TERMS[parent_name, name])
    for broad_name, pattern, keywords in SUGGESTION_FAMILIES.get(parent_name, ()):
        if re.search(pattern, name):
            return broad_name, list(keywords)
    if parent_name in {"执行异议与复议", "刑事法律", "侵权责任", "婚姻家事", "民事诉讼法",
                        "民事诉讼", "物权", "民商事审判", "审判监督程序（再审程序）"}:
        for broad_name, keywords in CHILD_TOPIC_RULES.get(parent_name, ()):
            if broad_name == name or any(term in name for term in keywords):
                return broad_name, list(keywords)
    return name, []


def _now() -> str:
    return dt.datetime.now().isoformat()


def _items(raw: Any) -> list[str]:
    try:
        values = json.loads(raw or "[]") if isinstance(raw, str) else raw
    except (ValueError, TypeError):
        values = []
    if not isinstance(values, list):
        return []
    return list(dict.fromkeys(value.strip() for value in values if isinstance(value, str) and value.strip()))


def _json(values: Iterable[str]) -> str:
    return json.dumps(list(values), ensure_ascii=False)


def is_source_label(name: str) -> bool:
    """Only unmistakable web addresses are omitted from the topic hierarchy."""
    value = name.strip().lower()
    return bool(re.match(r"^(?:https?://|www\.)\S+|^[\w.-]+\.[a-z]{2,}(?:/\S*)?$", value))


def ensure_article_triggers(conn: sqlite3.Connection) -> None:
    """Cover imports which write articles directly instead of using save_article."""
    conn.executescript("""
        CREATE TRIGGER IF NOT EXISTS article_domain_queue_insert AFTER INSERT ON articles
        BEGIN
            INSERT OR REPLACE INTO domain_classification_jobs(article_id,status,updated_at)
            VALUES (new.id,'queued',datetime('now'));
        END;
        CREATE TRIGGER IF NOT EXISTS article_domain_queue_edit
        AFTER UPDATE OF title,content ON articles
        BEGIN
            INSERT OR REPLACE INTO domain_classification_jobs(article_id,status,updated_at)
            VALUES (new.id,'queued',datetime('now'));
        END;
    """)


def missing_roots(conn: sqlite3.Connection, predefined: Iterable[str]) -> list[str]:
    names = list(predefined)
    suppressed = {row[0] for row in conn.execute("SELECT name FROM domain_taxonomy_suppressed_roots")}
    for row in conn.execute("SELECT domains FROM articles"):
        names.extend(_items(row[0]))
    known = {topic_key(row[0]) for row in conn.execute("SELECT name FROM domain_taxonomy WHERE parent_id IS NULL")}
    missing = []
    for name in dict.fromkeys(names):
        key = topic_key(name)
        if key not in known and key not in ("综合法律", "待分类") and name not in suppressed and not is_source_label(name):
            missing.append(name)
            known.add(key)
    return missing


def ensure_roots(conn: sqlite3.Connection, predefined: Iterable[str]) -> None:
    for name in missing_roots(conn, predefined):
        conn.execute(
            "INSERT OR IGNORE INTO domain_taxonomy(name,parent_id,created_at) VALUES (?,NULL,?)",
            (name, _now()),
        )


def taxonomy(conn: sqlite3.Connection, *, names_only=False) -> list[dict[str, Any]]:
    # Early upgrades consolidate suggestions before the keyword and ordering fields are available.
    roots = [dict(row) for row in conn.execute(
        "SELECT id,name FROM domain_taxonomy WHERE parent_id IS NULL ORDER BY id" if names_only else
        "SELECT id,name,keywords_json FROM domain_taxonomy WHERE parent_id IS NULL ORDER BY id"
    ) if is_visible_domain(row["name"])]
    children = [dict(row) for row in conn.execute(
        "SELECT id,name,parent_id FROM domain_taxonomy WHERE parent_id IS NOT NULL ORDER BY id" if names_only else
        "SELECT id,name,parent_id,keywords_json FROM domain_taxonomy WHERE parent_id IS NOT NULL ORDER BY sort_order,id"
    )]
    for root in roots:
        root["children"] = [child for child in children if child["parent_id"] == root["id"]]
    return roots


# The longer concept must not count as a second independent topic.
_EMBEDDED = {
    "案外人执行异议": ("案外人执行异议之诉",), "案外人异议": ("案外人异议之诉",),
    "执行异议": ("执行异议之诉",), "增值税": ("土地增值税",),
    "租赁合同": ("融资租赁合同", "房屋租赁合同"),
    "合同的效力": ("担保合同的效力",), "股权转让": ("股权转让担保",),
    "协议管辖": ("仲裁协议管辖",), "买卖合同": ("商品房买卖合同",),
    **{term: ("案外人" + term,) for term in ("执行异议程序", "执行异议审查", "执行异议裁定", "执行异议申请")},
    "合同效力": ("担保合同效力",), "合同无效": ("担保合同无效",),
    "保证人": ("保证人民", "保证人身", "保证人员"),
    "自认": ("自认为",), "共有": ("共有约", "共有以下"),
}
# Old AI keyword lists can contain words like 股权 for 股权让与担保. Curated
# topics always use their current terms; other topics retain distinctive terms.
_GENERIC_TERMS = {"股权", "担保", "程序", "补偿", "清算", "合并", "分立", "回款", "拖欠",
                  "第三人", "实际控制人", "法律适用", "司法解释", "诉讼", "执行", "案件", "规定",
                  "法律", "合同", "申请", "法院", "判决", "共有", "票据", "证据", "责任", "纠纷"}


def child_terms(root: str, child) -> list[str]:
    name = child["name"]
    known = CHILD_TOPIC_TERMS.get((root, topic_key(name)))
    if known:
        return list(known)
    # Narrow legacy proposals can have long names and misleading one-word tags.
    min_length = 4 if len(name) > 12 else 2
    return list(dict.fromkeys([name, *(word for word in _items(child["keywords_json"])
                                       if len(word) >= min_length and word not in _GENERIC_TERMS)]))


def _hits(text: str, term: str) -> int:
    if term not in text:
        return 0
    for longer in _EMBEDDED.get(term, ()):
        text = text.replace(longer, " ")
    return text.count(term)


def topic_evidence(title: str, summary: str, terms: Iterable[str], body: str = "") -> tuple[int, str]:
    """Title > summary lead > independent summary terms > sustained, specific body evidence."""
    terms = sorted({term for term in terms if len(term) >= 2}, key=lambda t: (-len(t), t))
    for score, area, text in ((4, "标题", title), (3, "摘要开头", summary[:180])):
        for term in terms:
            if _hits(text, term):
                return score, f"{area}含「{term}」"
    matches = []
    for term in terms:
        if _hits(summary, term) and not any(term in other for other in matches):
            matches.append(term)
            if len(matches) == 2:
                return 2, f"摘要涉及「{matches[0]}」和「{matches[1]}」"
    # A single passing reference or a pair of overlapping substrings in
    # long statutes is not enough. Limit the body fallback to specific phrases.
    matches = []
    for term in terms:
        if len(term) < 4 or term in _GENERIC_TERMS or any(term in other for other in matches):
            continue
        count = _hits(body, term)
        if count >= 3:
            return 1, f"正文多次提到「{term}」"
        if count:
            matches.append(term)
            if len(matches) == 2:
                return 1, f"正文涉及「{matches[0]}」和「{matches[1]}」"
    return 0, ""


def rule_child_candidates(conn: sqlite3.Connection, title: str, summary: str, roots: Iterable[str]) -> list[dict[str, Any]]:
    """Infer reusable second-level topics from article subject matter."""
    parent_ids = dict(conn.execute("SELECT name,id FROM domain_taxonomy WHERE parent_id IS NULL"))
    candidates = []
    for root_name in roots:
        parent_id = parent_ids.get(root_name)
        if parent_id is None:
            continue
        for name, terms in CHILD_TOPIC_RULES.get(root_name, ()):
            if topic_evidence(title, summary, terms)[0]:
                candidates.append({"name": name, "parent_id": parent_id, "keywords": list(terms)})
    return candidates


# These accepted historical roots are not in the original classifier.
# Broad words stored by old suggestions cannot independently create them.
_HISTORICAL_ROOT_TERMS = {
    "民事诉讼法": ("民事诉讼", "民事程序", "民事起诉", "民事检察监督", "举证责任", "民事管辖",
               "管辖权异议", "诉讼时效", "诉讼主体", "协议管辖", "专属管辖", "证明标准", "民诉法",
               "第三人撤销之诉", "诉前保全", "诉中保全", "诉前财产保全", "诉中财产保全"),
    "民商事审判": ("民商事审判", "民事审判", "商事审判", "九民纪要", "八民纪要", "裁判说理",
               "裁判文书说理", "类案检索", "统一法律适用", "法律适用统一"),
    "物权": ("物权", "按份共有", "共同共有", "善意取得", "用益物权", "所有权", "预告登记",
           "居住权", "不动产登记", "共有物分割", "担保物权", "地役权", "占有保护", "土地承包经营权"),
    "审判监督程序（再审程序）": ("申请再审", "再审申请", "再审事由", "审判监督", "再审审查",
                            "再审审理", "指令再审", "民事抗诉", "民事检察监督", "再审程序", "再审新证据", "再审中的新证据"),
}
_HISTORICAL_ROOT_TERMS["民事诉讼"] = _HISTORICAL_ROOT_TERMS["民事诉讼法"]


def root_terms(root):
    return list(_HISTORICAL_ROOT_TERMS.get(root["name"]) or
                dict.fromkeys([root["name"], *(term for term in _items(root["keywords_json"]) if term not in _GENERIC_TERMS)]))


def additional_root_reason(root: dict, title: str, summary: str) -> str:
    terms = root_terms(root)
    if root["name"] in ("民事诉讼法", "民事诉讼") and re.search("行政|刑事|仲裁", title) and "民事" not in title:
        terms = [term for term in terms if term not in {"举证责任", "证明标准", "管辖权异议"}]
    return topic_evidence(title, summary, terms)[1]


def domain_membership_sql(conn: sqlite3.Connection, article: str, name: str) -> str:
    """Match _items on legacy rows. Both arguments are internal SQL expressions."""
    # SQLite's trim() only removes ASCII spaces. Imported labels can contain
    # tabs, nonbreaking spaces or full-width whitespace.
    conn.create_function("strip_domain", 1, str.strip, deterministic=True)

    def contains(column):
        field = f"{article}.{column}"
        return f"""EXISTS (
            SELECT 1 FROM json_each(CASE WHEN json_valid({field}) AND json_type({field})='array'
                                         THEN {field} END) item
            WHERE item.type='text' AND strip_domain(item.value)={name}
        )"""
    return contains("domains") + " AND NOT " + contains("excluded_auto_domains")


def visible_article_subcategories(conn: sqlite3.Connection) -> str:
    """Use one active path for directory counts, cards, filters and offline snapshots."""
    conn.create_function("is_visible_domain", 1, is_visible_domain, deterministic=True)
    return f"""
        FROM article_subcategory_choices choice
        JOIN articles article ON article.id=choice.article_id
        JOIN domain_taxonomy child ON child.id=choice.subcategory_id
        JOIN domain_taxonomy parent ON parent.id=child.parent_id
        WHERE choice.mode <> 'excluded'
          AND parent.id IN (SELECT id FROM domain_taxonomy WHERE parent_id IS NULL AND is_visible_domain(name))
          AND {domain_membership_sql(conn, 'article', 'parent.name')}
    """


def category_rows(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    from .domain_classification import LEGAL_DOMAINS_V2
    roots = taxonomy(conn)
    counts: dict[str, int] = {}
    for row in conn.execute("SELECT domains,excluded_auto_domains FROM articles"):
        for name in visible_domains(row):
            counts[name] = counts.get(name, 0) + 1
    child_counts = dict(conn.execute(
        "SELECT choice.subcategory_id, COUNT(*) " + visible_article_subcategories(conn) + " GROUP BY choice.subcategory_id"
    ))
    owners = preferred_children(roots)
    aliases = merged_child_ids(conn)
    for root in roots:
        root["domain"] = root["name"]
        terms = [term for key, words in LEGAL_DOMAINS_V2.get(root["name"], {}).items()
                 if key.startswith("strong_words") for term in words]
        root["rule_terms"] = list(dict.fromkeys(terms)) or root_terms(root)
        root["count"] = counts.get(root["name"], 0)
        for child in root["children"]:
            child["rule_terms"] = child_terms(root["name"], child)
            child["count"] = child_counts.get(child["id"], 0)
            owner, kept = owners[topic_key(child["name"])]
            if child["id"] != kept["id"]:
                child["merge_target"] = {"id": kept["id"], "domain": owner["name"], "name": kept["name"]}
            if child["id"] in aliases:
                child["merged_ids"] = aliases[child["id"]]
    roots.sort(key=lambda row: (-row["count"], row["name"]))
    return roots


_MERGED_CHILDREN = "domain_merged_children_v1"


def merged_child_ids(conn):
    row = conn.execute("SELECT value_json FROM app_preferences WHERE preference_key=?", (_MERGED_CHILDREN,)).fetchone()
    return {int(key): ids for key, ids in json.loads(row[0]).items()} if row else {}


def merge_plan(conn, source_id: int):
    """Only a registered duplicate is eligible. Include every choice in the review key."""
    catalog = taxonomy(conn)
    source = next(((root, child) for root in catalog for child in root["children"] if child["id"] == source_id), None)
    if not source:
        return None
    src_root, src = source
    dst_root, dst = preferred_children(catalog)[topic_key(src["name"])]
    if dst["id"] == source_id:
        return None
    rows = conn.execute("""
        SELECT a.id,a.title,a.domains,a.manual_domains,a.excluded_auto_domains,
               old.mode AS old_mode, kept.mode AS kept_mode
        FROM (SELECT DISTINCT article_id FROM article_subcategory_choices WHERE subcategory_id IN (?,?)) links
        JOIN articles a ON a.id=links.article_id
        LEFT JOIN article_subcategory_choices old ON old.article_id=a.id AND old.subcategory_id=?
        LEFT JOIN article_subcategory_choices kept ON kept.article_id=a.id AND kept.subcategory_id=?
        ORDER BY a.id
    """, (source_id, dst["id"], source_id, dst["id"])).fetchall()
    original = {row[0] for row in conn.execute("""
        SELECT e.article_id FROM domain_suggestion_articles e
        JOIN domain_suggestions s ON s.id=e.suggestion_id
        WHERE s.parent_id=? AND s.name=? AND s.status='approved'
    """, (src_root["id"], src["name"]))}
    src_name, dst_name = src_root["name"], dst_root["name"]
    items = []
    for row in rows:
        modes = (row["old_mode"], row["kept_mode"])
        if not any(mode in ("auto", "manual") for mode in modes):
            continue
        active = visible_domains(row)
        conflict = ("excluded" in modes or dst_name in _items(row["excluded_auto_domains"])
                    or row["old_mode"] and src_name not in active
                    or row["kept_mode"] and dst_name not in active)
        status = ("归属冲突" if conflict else "两处都有" if all(modes)
                  else "将转入" if row["old_mode"] else "原有")
        items.append({"id": row["id"], "title": row["title"], "status": status, "original": row["id"] in original})
    items.sort(key=lambda item: (item["status"] != "归属冲突", not item["original"],
                                 ("归属冲突", "将转入", "两处都有", "原有").index(item["status"])))
    snapshot = [src_name, src, dst_name, dst, sorted(original), [tuple(row) for row in rows]]
    return {"source_id": source_id, "source_domain": src_name, "source_name": src["name"],
            "target_id": dst["id"], "target_domain": dst_name, "target_name": dst["name"],
            "review_key": hashlib.sha256(_json(snapshot).encode()).hexdigest(),
            "total": len(items), "items": items, "original_count": sum(item["original"] for item in items),
            "overlap": sum(item["status"] == "两处都有" for item in items),
            "incoming": sum(item["status"] == "将转入" for item in items),
            "conflicts": sum(item["status"] == "归属冲突" for item in items)}, rows


def merge_children(conn, plan, rows):
    source, target, parent = plan["source_id"], plan["target_id"], plan["target_domain"]
    for row in rows:
        if not row["old_mode"]:
            continue
        aid = row["id"]
        modes = (row["old_mode"], row["kept_mode"])
        mode = "manual" if "manual" in modes else row["old_mode"]
        conn.execute("""INSERT INTO article_subcategory_choices VALUES (?,?,?)
                     ON CONFLICT(article_id,subcategory_id) DO UPDATE SET mode=excluded.mode""", (aid, target, mode))
        if mode == "excluded":
            continue
        domains, manual = _items(row["domains"]), _items(row["manual_domains"])
        if parent not in domains:
            domains.append(parent)
        if mode == "manual" and parent not in manual:
            manual.append(parent)
        conn.execute("UPDATE articles SET domains=?,manual_domains=? WHERE id=?", (_json(domains), _json(manual), aid))
        if mode == "auto" and parent not in manual:
            job = conn.execute("SELECT auto_domains_json FROM domain_classification_jobs WHERE article_id=?", (aid,)).fetchone()
            if job and parent not in _items(job[0]):
                conn.execute("UPDATE domain_classification_jobs SET auto_domains_json=? WHERE article_id=?",
                             (_json([*_items(job[0]), parent]), aid))
    aliases = merged_child_ids(conn)
    aliases.setdefault(target, []).extend([source, *aliases.pop(source, [])])
    conn.execute("""INSERT OR REPLACE INTO app_preferences(preference_key,value_json,updated_at)
                    VALUES (?,?,?)""", (_MERGED_CHILDREN, json.dumps(aliases), _now()))
    conn.execute("""INSERT OR IGNORE INTO domain_taxonomy_suppressed_children(parent_id,name)
                    SELECT parent_id,name FROM domain_taxonomy WHERE id=?""", (source,))
    conn.execute("DELETE FROM domain_taxonomy WHERE id=?", (source,))


def matched_children(catalog: list[dict], title: str, summary: str, roots: list[str],
                     body: str = "", reasons: dict | None = None) -> dict[int, str]:
    matches = []
    owners = preferred_children(catalog)
    if reasons is not None:
        for root in catalog:
            for child in root["children"]:
                parent, kept = owners[topic_key(child["name"])]
                if child["id"] != kept["id"]:
                    reasons[child["id"]] = f"同名主题统一归入「{parent['name']} › {kept['name']}」。请先到分类目录核对合并。"
    for root, child in owners.values():
        if root["name"] not in roots:
            continue
        terms = child_terms(root["name"], child)
        score, evidence = topic_evidence(title, summary, terms, body)
        if score:
            matches.append((score, child["id"], evidence))
    # Preserve clear title matches. Prefer a short list of strongly evidenced
    # subjects to dozens of terms collected from a general law or compilation.
    matches.sort(key=lambda match: (-match[0], match[1]))
    selected = {}
    for score, cid, evidence in matches:
        if score == 4 or len(selected) < 5:
            selected[cid] = evidence
        elif reasons is not None:
            reasons[cid] = evidence + "，另有 5 个主题的匹配优先级更高。"
    return selected


def classified_children(conn: sqlite3.Connection, article_id: int, title: str, summary: str, roots: list[str]) -> list[int]:
    return list(matched_children(taxonomy(conn), title, summary, roots))


def fill_unresolved_topics(proposal, options, answer):
    """Keep rule matches authoritative. Allow one fallback when no root was found."""
    allowed = {root["name"] for root in options}
    parents = {child["id"]: root["name"] for root in options for child in root["children"]}
    roots = answer.get("domains", [])
    children = answer.get("subcategories", [])
    if not isinstance(roots, list) or not isinstance(children, list):
        raise ValueError("分类结果应为列表")
    ids = [cid for cid in children if type(cid) is int and cid in parents]
    if not proposal["unresolved"]:
        candidates = [name for name in roots if isinstance(name, str) and name in allowed]
        candidates.extend(parents[cid] for cid in ids)
        if not candidates:
            return
        allowed = {candidates[0]}
        proposal["domains"].append(candidates[0])
    for cid in ids:
        parent = parents[cid]
        if parent in allowed and len(proposal["subcategories"]) < 5:
            proposal["subcategories"].append(cid)
            allowed.remove(parent)


def classification_target(conn: sqlite3.Connection, article: sqlite3.Row,
                          auto_roots: list[str], auto_children: list[int]) -> dict:
    """Project the same effective assignments used by apply, without writing data."""
    manual = _items(article["manual_domains"])
    excluded = set(_items(article["excluded_auto_domains"]))
    roots = list(dict.fromkeys(
        [name for name in auto_roots if name not in excluded and name not in ("综合法律", "待分类") and not is_source_label(name)]
        + [name for name in manual if not is_source_label(name)]
    ))
    choices = {row["subcategory_id"]: row["mode"] for row in conn.execute(
        "SELECT subcategory_id,mode FROM article_subcategory_choices WHERE article_id=?", (article["id"],)
    )}
    children = conn.execute("""
        SELECT child.id,child.name,root.name AS parent_name FROM domain_taxonomy child
        JOIN domain_taxonomy root ON root.id=child.parent_id WHERE child.parent_id IS NOT NULL
    """).fetchall()
    child_parents = {row["id"]: row["parent_name"] for row in children}
    keys = {row["id"]: topic_key(row["name"]) for row in children}
    protected = {keys[cid] for cid, mode in choices.items() if mode in {"manual", "excluded"} and cid in keys}
    for child_id, mode in choices.items():
        if mode == "manual" and child_parents.get(child_id) not in roots and child_parents.get(child_id) not in excluded:
            roots.append(child_parents[child_id])
    selected = {child_id for child_id, mode in choices.items()
                if mode == "manual" and child_parents.get(child_id) in roots}
    selected.update(child_id for child_id in auto_children
                    if child_parents.get(child_id) in roots
                    and keys[child_id] not in protected)
    return {"roots": roots, "manual": manual, "choices": choices,
            "child_parents": child_parents, "children": selected}


def apply_reviewed_changes(conn: sqlite3.Connection, article: sqlite3.Row, diff: dict, removals: set[str]) -> None:
    """Patch only reviewed associations. Do not replace auto choices or schedule another pass."""
    aid = article["id"]
    if removals:
        excluded = [key[2:] for key in sorted(removals) if key.startswith("r:")]
        if excluded:
            roots = [name for name in _items(article["domains"]) if name not in excluded]
            blocked = dict.fromkeys(_items(article["excluded_auto_domains"]) + excluded)
            conn.execute("UPDATE articles SET domains=?,excluded_auto_domains=? WHERE id=?",
                         (_json(roots), _json(blocked), aid))
        conn.executemany("""UPDATE article_subcategory_choices SET mode='excluded'
                            WHERE article_id=? AND subcategory_id=? AND mode='auto'""",
                         [(aid, int(key[2:])) for key in removals if key.startswith("c:")])
        return
    if diff["add"]:
        conn.execute("UPDATE articles SET domains=? WHERE id=?", (_json(diff["proposed"]), aid))
        job = conn.execute("SELECT auto_domains_json FROM domain_classification_jobs WHERE article_id=?", (aid,)).fetchone()
        if job:
            auto = dict.fromkeys(_items(job[0]) + diff["add"])
            conn.execute("UPDATE domain_classification_jobs SET auto_domains_json=? WHERE article_id=?", (_json(auto), aid))
    conn.executemany("""INSERT OR IGNORE INTO article_subcategory_choices(article_id,subcategory_id,mode)
                        VALUES (?,?,'auto')""", [(aid, cid) for cid in diff["added_ids"]])


def apply_classification(
    conn: sqlite3.Connection, article_id: int, auto_roots: list[str], auto_children: list[int],
    *, status: str = "done", expected_hash: str | None = None, preserve_auto: bool = False,
) -> bool:
    article = conn.execute(
        "SELECT id,title,content,domains,manual_domains,excluded_auto_domains FROM articles WHERE id=?",
        (article_id,),
    ).fetchone()
    if article is None:
        return False
    fingerprint = hashlib.sha256(((article["title"] or "") + (article["content"] or "")).encode()).hexdigest()
    if expected_hash and fingerprint != expected_hash:
        return False
    conn.execute(
        "INSERT OR IGNORE INTO domain_classification_jobs(article_id,status,updated_at) VALUES (?,'queued',?)",
        (article_id, _now()),
    )
    target = classification_target(conn, article, auto_roots, auto_children)
    roots, manual = target["roots"], target["manual"]
    choices = target["choices"]
    if preserve_auto:
        # An unavailable model supplies no evidence against an existing assignment.
        existing = visible_domains(article)
        roots = list(dict.fromkeys(existing + roots))
        auto_roots = list(dict.fromkeys([name for name in existing if name not in manual] + auto_roots))
    else:
        conn.execute("DELETE FROM article_subcategory_choices WHERE article_id=? AND mode='auto'", (article_id,))
    for child_id in target["children"]:
        if choices.get(child_id) != "manual" and not (preserve_auto and child_id in choices):
            conn.execute(
                "INSERT INTO article_subcategory_choices(article_id,subcategory_id,mode) VALUES (?,?,'auto')",
                (article_id, child_id),
            )
    conn.execute(
        "UPDATE articles SET domains=?,manual_domains=? WHERE id=?",
        (_json(roots), _json(manual), article_id),
    )
    conn.execute(
        "UPDATE domain_classification_jobs SET status=?,content_hash=?,auto_domains_json=?,updated_at=?,error='' WHERE article_id=?",
        (status, fingerprint, _json(auto_roots), _now(), article_id),
    )
    return True


def suggest(conn: sqlite3.Connection, name: str, parent_id: int | None, article_id: int, keywords: list[str]) -> int | None:
    name = re.sub(r"\s+", "", str(name or ""))[:40]
    parent = conn.execute("SELECT name FROM domain_taxonomy WHERE id=? AND parent_id IS NULL", (parent_id,)).fetchone() if parent_id is not None else None
    name, family_keywords = canonical_suggestion(name, parent[0] if parent else None)
    if parent_id is not None and parent is None:
        return None
    if family_keywords:
        keywords = family_keywords
    # Migration 14 backfills suggestions before migration 15 creates the
    # suppression table on older databases.
    if (parent_id is not None
            and conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='domain_taxonomy_suppressed_children'").fetchone()
            and conn.execute(
                "SELECT 1 FROM domain_taxonomy_suppressed_children WHERE parent_id=? AND name=?",
                (parent_id, name),
            ).fetchone()):
        return None
    # A taxonomy node must be a reusable topic, not a sentence describing one
    # article's holding. Narrow issues remain searchable in article text.
    max_length = 12 if parent_id is not None else 8
    if (not 2 <= len(name) <= max_length or is_source_label(name)
            or any(token in name for token in ("来源", "网址", "其他", "综合"))
            or re.search(r"[：:，,；;。！？?!（）()《》“”]", name)):
        return None
    if topic_conflict(taxonomy(conn, names_only=True), name, parent_id):
        return None
    if (parent_id is None
            and conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='domain_taxonomy_suppressed_roots'").fetchone()
            and conn.execute("SELECT 1 FROM domain_taxonomy_suppressed_roots WHERE name=?", (name,)).fetchone()):
        return None
    proposals = conn.execute(
        "SELECT id,name,status FROM domain_suggestions WHERE parent_id IS ?", (parent_id,)
    ).fetchall()
    def comparable(value: str) -> str:
        return re.sub(r"(法|法律|纠纷|争议)$", "", value.strip())
    normalized = comparable(name)
    existing = next((row for row in proposals if comparable(row["name"]) == normalized), None)
    if existing:
        if existing["status"] == "pending":
            conn.execute("INSERT OR IGNORE INTO domain_suggestion_articles(suggestion_id,article_id) VALUES (?,?)",
                         (existing["id"], article_id))
            if family_keywords:
                conn.execute("UPDATE domain_suggestions SET keywords_json=? WHERE id=?",
                             (_json(family_keywords), existing["id"]))
            return existing["id"]
        return None
    cur = conn.execute(
        "INSERT INTO domain_suggestions(name,parent_id,keywords_json,article_id,created_at) VALUES (?,?,?,?,?)",
        (name, parent_id, _json(keywords[:8]), article_id, _now()),
    )
    conn.execute("INSERT OR IGNORE INTO domain_suggestion_articles(suggestion_id,article_id) VALUES (?,?)",
                 (cur.lastrowid, article_id))
    return cur.lastrowid


def backfill_reusable_suggestions(conn: sqlite3.Connection) -> None:
    """Build broad review candidates from historical one-article AI proposals.

    Original proposals remain intact for auditability. The candidate table's
    unique article links make this safe to rerun on an interrupted migration.
    """
    rows = list(conn.execute("""SELECT s.id,s.name,s.parent_id,s.article_id,s.keywords_json,
                                    p.name AS parent_name
                             FROM domain_suggestions s
                             LEFT JOIN domain_taxonomy p ON p.id=s.parent_id
                             WHERE s.status='pending' ORDER BY s.id"""))
    for row in rows:
        broad_name, broad_keywords = canonical_suggestion(row["name"], row["parent_name"])
        if not broad_keywords:
            continue
        article_ids = [item[0] for item in conn.execute(
            "SELECT article_id FROM domain_suggestion_articles WHERE suggestion_id=?", (row["id"],)
        )]
        if not article_ids and row["article_id"] is not None:
            article_ids = [row["article_id"]]
        for article_id in article_ids:
            suggest(conn, broad_name, row["parent_id"], article_id, broad_keywords)


def update_domain_references(conn: sqlite3.Connection, renames: dict[str, str], deletes: set[str]) -> None:
    """Sync classification history and user choices in the caller's domain edit transaction."""
    def changed_json(raw: str) -> str | None:
        values = _items(raw)
        updated = list(dict.fromkeys(renames.get(name, name) for name in values if name not in deletes))
        return _json(updated) if updated != values else None

    for row in conn.execute("SELECT article_id,auto_domains_json FROM domain_classification_jobs"):
        automatic = changed_json(row["auto_domains_json"])
        if automatic is not None:
            conn.execute("UPDATE domain_classification_jobs SET auto_domains_json=? WHERE article_id=?",
                         (automatic, row["article_id"]))

    for row in conn.execute("SELECT id,manual_domains,excluded_auto_domains FROM articles"):
        manual = changed_json(row["manual_domains"])
        if manual is not None:
            conn.execute("UPDATE articles SET manual_domains=? WHERE id=?", (manual, row["id"]))
        excluded = changed_json(row["excluded_auto_domains"])
        if excluded is not None:
            conn.execute("UPDATE articles SET excluded_auto_domains=? WHERE id=?", (excluded, row["id"]))


def backfill_child_topic_coverage(conn: sqlite3.Connection) -> None:
    """Discover historical child topics without changing any article choices."""
    columns = {row[1] for row in conn.execute("PRAGMA table_info(articles)")}
    if not {"id", "title", "summary", "domains"} <= columns:
        return
    backfill_reusable_suggestions(conn)
    for article in conn.execute("SELECT id,title,summary,domains FROM articles"):
        for candidate in rule_child_candidates(
            conn, article["title"] or "", article["summary"] or "", _items(article["domains"])
        ):
            suggest(conn, candidate["name"], candidate["parent_id"], article["id"], candidate["keywords"])
