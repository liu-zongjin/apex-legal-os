"""Local evidence used to build or review a proposal. Never opens an original."""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

from .folder_organizer_party import infer_party, party_conflict

SUBTYPES = ("常年法律顾问", "合同起草与审查", "尽职调查", "专项法律服务", "律师函与法律意见书")
# Require all eight digits or both separators. Otherwise a monthly report
# such as 2026年11月 can be read as January 1 by splitting the month in two.
DATE = re.compile(r"(?<!\d)((?:19|20)\d{2})(?:([01]\d)([0-3]\d)|[-年./]([01]?\d)[-月./]([0-3]?\d))日?(?!\d)")


def date_of(value):
    m = DATE.search(str(value or ""))
    if m:
        try:
            year, mm, dd, month, day = m.groups()
            return dt.date(int(year), int(mm or month), int(dd or day)).isoformat()
        except ValueError:
            pass
    return ""


def _batch_title(label):
    return DATE.sub("", label, count=1).removeprefix("日期待核").strip(" ._-")


def part(text, limit=72):
    return re.sub(r'[/\\:*?"<>|\x00-\x1f\x7f]', " ", str(text or "")).strip(" .")[:limit].rstrip(" .")


REFERENCE = re.compile(r"类案检索|参考判例|参考案例|法律检索|法规检索|案例库|废弃文件|已废弃|作废文件|回收站")
ARBITRATION_COURT = re.compile(r"(?:撤销|不予执行|执行|司法审查).{0,6}仲裁裁决|仲裁司法审查|确认仲裁协议效力")
COURT = re.compile(
    r"法院诉讼|起诉状|起诉准备|上诉状|判决书|法院立案|诉前调解|民初|民终|一审|二审|再审|强制执行|执行异议"
)
TRIBUNAL = re.compile(
    r"仲裁申请书|仲裁通知书|仲裁裁决书|仲裁庭|组庭通知|反请求申请书|仲裁委员会|仲裁委受理|仲裁案件|仲裁案$"
)
NONLIT = (
    "顾问|常法",
    "合同审查|合同审核|合同起草|合同修订",
    "尽调|尽职调查",
    "专项法律服务",
    "律师函|法律意见书",
)


def business(context, names):
    # An exhibit, precedent or contract clause cannot reclassify the entire project.
    stage = context.get("current_stage", "")
    case = " ".join(context.values()).strip()
    if ARBITRATION_COURT.search(case):
        return "court", ""
    for pattern, sub in zip(NONLIT, SUBTYPES):
        if re.search(pattern, case) and not re.search("诉讼|纠纷|民初|民终", context.get("title", "")):
            return "nonlitigation", sub
    if "非诉" in case:
        return "nonlitigation", "专项法律服务"
    if "仲裁" in stage or TRIBUNAL.search(case) or context.get("case_type") == "仲裁":
        return "arbitration", ""
    if COURT.search(case) or "纠纷" in case or stage == "执行":
        return "court", ""
    if not ARBITRATION_COURT.search(names) and TRIBUNAL.search(names) and not COURT.search(names):
        return "arbitration", ""
    for pattern, sub in zip(NONLIT, SUBTYPES):
        if re.search(pattern, names) and not COURT.search(names):
            return "nonlitigation", sub
    return "court", ""


def phase(label):
    if ARBITRATION_COURT.search(label):
        return "仲裁司法审查"
    for pattern, value in (
        ("执行异议", "执行异议"),
        ("再审申请|再审裁定|^再审", "再审"),
        ("强制执行|执行申请|执行通知|执行裁定|申请执行|^执行", "执行"),
        ("上诉状|上诉材料|上诉答辩|民终|二审", "二审"),
        ("起诉状|起诉材料|民初|一审", "一审"),
    ):
        if re.search(pattern, label):
            return value
    return ""


def _stage(context, dirs, name, biz, exhibit):
    if biz == "nonlitigation":
        agreement = re.search(r"([^（）【】\s]{0,30}(?:合同|协议))", part(DATE.sub("", name)))
        if agreement:
            return agreement[1]
        for topic in ("律师函", "法律意见书"):
            if topic in name:
                return topic
        return next(
            (part(d) for d in dirs if not date_of(d) and not re.fullmatch(r"\d{4}年度|年度待核", d)), "专项事项"
        )
    if biz == "arbitration":
        return "仲裁"
    # A prior judgment enclosed in an evidence bundle does not establish the filing stage.
    for label in reversed(dirs):
        stage = phase(_batch_title(label).lstrip("#"))
        if stage:
            return stage
    if not exhibit and phase(name):
        return phase(name)
    return context.get("current_stage") or "阶段待核"


def dated_action(label, match):
    """A date by itself does not identify a receipt or submission."""
    before, after = label[: match.start()].rstrip(" _-"), label[match.end() :].lstrip(" _-")
    # None also rules out using the leading date as a possible intake batch.
    verb = r"(?:收件|签收|收到|接收|收悉|提交|递交|报送|补交)"
    if (re.search(rf"(?:未能?|没有|不予?|拒绝|拟|预计|计划|准备|待|截止|期限){verb}?(?:日期|日|于|至)?$", before)
            or re.match(rf"(?:拟|计划|预计|未|不|待){verb}|(?:原告|被告|对方|我方|被申请人|申请人)?{verb}(?:截止|期限|时限|失败)", after)):
        return None
    for regex, field in (
        (r"收件|签收|收到|接收|收悉", "received"),
        (r"提交|递交|报送|补交", "submitted"),
    ):
        if re.search(rf"(?:{regex})(?:日期|日|于)?$", before) or re.match(
            rf"(?:(?:原告|被告|对方|我方|被申请人|申请人)(?:方)?)?(?:{regex})", after
        ):
            return field
    return ""


def _dates(labels, batch_depth=None):
    # Bind a date to a nearby event in the SAME path component. A contract date
    # cannot become a receipt merely because an ancestor mentions a submission.
    dates = {"received": set(), "submitted": set()}
    batch = ""
    for depth, label in enumerate(labels):
        clean = label.lstrip("# ")
        for match in DATE.finditer(clean):
            date = date_of(match[0])
            if not date:
                continue
            before, after = clean[: match.start()].rstrip(" _-"), clean[match.end() :].lstrip(" _-")
            key = dated_action(clean, match)
            if key is None:
                continue
            if key:
                dates[key].add(date)
            elif (
                not before
                and not batch
                and (batch_depth is None or depth <= batch_depth)
                and not re.match(r"签订|签署|生效|落款|出具|开票|拍摄|至\d|年", after)
            ):
                batch = date
    received, submitted = (next(iter(ds)) if len(ds) == 1 else "" for ds in dates.values())
    if (
        not received
        and not dates["received"]
        and batch
        and not dates["submitted"]
        and not any(re.search("落款|签订日期|合同日期|拍摄日期|制表日期|开票日期", label) for label in labels)
    ):
        received = batch
    return received, submitted, any(len(ds) > 1 for ds in dates.values())


# A procedure, a document's function and its submitter are independent.
AUTH = re.compile(
    r"委托代理合同|委托代理协议|法律服务委托合同|授权委托|委托授权|委托合同及授权|委托手续|委托材料|律所函|所函|律师事务所函|专用介绍信|出庭介绍信"
)
APPRAISAL = re.compile(
    r"鉴定程序|鉴定委托|委托鉴定|鉴定申请|申请鉴定|鉴定意见|鉴定书|鉴定报告|鉴定费|鉴定材料|鉴材|送鉴|鉴定机构|司法鉴定|重新鉴定|鉴定质证|^鉴定$"
)
PRESERVE = re.compile(r"保全|解封申请|解除查封")
BUNDLE = re.compile(
    r"^(?:[一二三四五六七八九十\d.、 -]+)?(?:原告|被告|我方|对方|申请人|被申请人|一审|二审|再审|仲裁|投诉|反诉|第一次|第二次)?(?:提交的?|提供的?)?(?:补充)?(?:证据|举证)(?:材料|附件|清单|目录|包|资料|扫描件|册|汇编|汇总|集|卷)?(?:[一二三四五六七八九十\d（）() ._-]+|[（(](?:简版|完整版|修订版)[）)])?$"
)
PLEADING = re.compile(
    r"起诉状|反诉状|上诉状|答辩|质证意见|质证书|代理词|代理意见|申请书|异议书|管辖权异议|变更诉讼请求|撤诉申请|再审申请|律师函|反请求书|陈述书|辩护词|举证意见|法律文书|庭后意见|补充意见|^文书$"
)
ISSUED = re.compile(
    r"判决书|裁定书|裁决书|调解书|决定书|执行令|传票|通知书|开庭公告|举证通知|受理通知|缴费通知|一审通知|二审通知|送达回证|送达回执|调解笔录|庭审笔录|开庭笔录|询问笔录|举证期限|应诉通知"
)
EXHIBIT = re.compile(
    r"证据(?:清单|目录|材料|附件|[一二三四五六七八九十\d]|$)|补充证据|举证清单|付款凭证|支付凭证|银行流水|转账|回单|微信(?:对话|聊天|记录)|聊天记录|通话录音|通话记录|现场照片|现状照片|发票|收据|签证单|结算书|结算单|^证据"
)
STRUCTURAL = re.compile(
    r"(?:一审|二审|再审|执行|执行异议|仲裁|阶段待核)(?:证据)?|证据|法律文书|其他材料|来源待核|"
    r"(?:我方|对方|原告|被告|申请人|被申请人|被上诉人|上诉人|第三人|法院|仲裁委)(?:当事人)?(?:材料|提交)?|"
    r"年度待核|\d{4}年度|鉴定程序(?:（.*?）|\(.*?\))?|保全材料|授权委托材料|委托合同及授权"
)
GENERIC = re.compile(
    r"(?:新建文件夹|待整理|未分类|其他文件|其他材料|日期待核|来源待核|收件|提交|起诉材料|立案材料|起诉状及证据|起诉状和证据|(?:Stella|APEX)?(?:短信)?电子送达(?:归档)?)(?: ?\(\d+\))?",
    re.I,
)
CHAT_RECORDS = re.compile(
    r"(?:微信|QQ|钉钉|短信)(?:聊天|对话|沟通)?(?:记录|截图|截屏|录屏)|"
    r"(?:聊天|对话|通话|沟通)(?:记录|截图|截屏|录音)",
    re.I,
)
RECORDS = re.compile(CHAT_RECORDS.pattern + "|现场照片|现状照片|转账凭证|付款凭证|银行流水", re.I)


def evidence_topic(t):
    return bool(
        BUNDLE.fullmatch(t)
        or re.fullmatch(
            r"(?:补充|补)?(?:微信对话记录|聊天记录|通话录音|电子证据)|(?:庭后|新|提交|对方提交|我方提交|补交)证据",
            t,
        )
    )


def _bundle(topics, title):
    """Locate the evidence packet. Dates below it describe the exhibits by default."""
    for i, topic in enumerate(topics):
        if evidence_topic(topic) and not STRUCTURAL.fullmatch(topic):
            return i, topic
        if RECORDS.search(topic) and not (PLEADING.search(topic) or ISSUED.search(topic)):
            return i, topic
    if match := CHAT_RECORDS.search(title):
        return len(topics) - 1, match[0]
    if re.fullmatch(r"[\d （）()_\-]*", title):
        for i, topic in enumerate(topics):
            if topic.endswith("证据") and STRUCTURAL.fullmatch(topic):
                return i, "证据"
    return None, ""


def evidence_kind(kind):
    return "证据" in kind or kind in ("电子数据", "书证", "物证", "视听资料") or bool(RECORDS.fullmatch(kind))


def in_bundle(f):
    return bool(f.get("bundle") and evidence_kind(f["kind"]))


def _purpose(name, topics, contract):
    # An explicitly numbered exhibit can itself be an agency agreement, a
    # pleading or a judgment in another matter. Preserve that evidentiary use.
    exhibit = bool(
        re.match(r"^(?:\d+[、._-]?)?(?:原告|被告|我方|对方)?证据[一二三四五六七八九十\d、.：:_ -]", name)
    )
    bundle = any(evidence_topic(t) for t in topics)
    if any(APPRAISAL.search(t) for t in topics) and not (PRESERVE.search(name) or AUTH.search(name)):
        return "证据" if bundle or exhibit else "鉴定材料", "鉴定程序", "位于鉴定程序内，保留该程序的材料批次"
    if any(PRESERVE.search(t) for t in topics) and not (APPRAISAL.search(name) or AUTH.search(name)):
        return "证据" if bundle or exhibit else "保全材料", "保全材料", "位于保全程序内，保留该程序的材料批次"
    if (
        exhibit
        or bundle
        and not (
            PRESERVE.search(name) or APPRAISAL.search(name) or re.search("质证意见|证据异议|调查取证申请", name)
        )
    ):
        return "证据", "", "有明确证据编号或所属证据批次"
    if PRESERVE.search(name):
        return "保全材料", "保全材料", "文件名标明保全事项"
    if APPRAISAL.search(name):
        return "鉴定材料", "鉴定程序", "文件名标明鉴定事项"
    if AUTH.search(name):
        return "委托及授权", "委托", "文件名标明委托、授权或律师手续"
    for t in reversed(topics):
        if t == contract.lstrip("#") or AUTH.search(t):
            return "委托及授权", "委托", "位于委托授权专项目录"
    if PLEADING.search(name) or ISSUED.search(name):
        return "法律文书", "", "文件标题表明文书用途"
    if re.search("法律分析|法律检索|研究意见|办案思路|工作底稿|庭审提纲|法律意见书", name):
        return "工作底稿与法律分析", "", "文件名表明分析或工作底稿用途"
    if re.search("诉讼费|受理费|缴费凭证|退费|缴款凭证", name):
        return "诉讼费用", "", "文件名表明诉讼费用用途"
    if re.search("营业执照|工商登记|工商信息|合伙人信息|身份证|主体资格|主体信息|执业证|法定代表人证明", name):
        return "主体资格材料", "", "文件名表明身份或主体资格"
    if (
        EXHIBIT.search(name)
        or RECORDS.search(name)
        or any(RECORDS.search(t) or re.search("补充证据|证据材料", t) for t in topics)
    ):
        return "证据", "", "文件名或所在批次有证据线索"
    if "法律文书" in topics:
        return "法律文书", "", "位于法律文书目录"
    return "其他材料", "", "无法从名称确认材料用途"


def suggest(context, f, biz, contract="#委托合同及授权"):
    path = f["src"]
    dirs = path.split("/")[:-1]
    name = Path(path).stem
    title = _batch_title(name)
    topics = [_batch_title(d).lstrip("#") for d in dirs]
    kind, special, reason = _purpose(title, topics, contract)
    exhibit = kind == "证据" and any(evidence_topic(t) for t in topics)
    stage = _stage(context, dirs, name, biz, exhibit)
    # A specific phase in the document may contradict an inherited stage.
    # Do not place an appeal in first instance or use a current stage for all history.
    if biz == "court":
        document_stage = "" if exhibit else phase(title)
        if document_stage and stage != document_stage:
            stage = "阶段待核"
        elif f.get("mixed_stage") and not document_stage and not any(phase(t) for t in topics):
            stage = "阶段待核"
    party, source = infer_party(path)
    depth, bundle = _bundle(topics, title) if kind == "证据" else (None, "")
    received, submitted, conflict = _dates([*dirs, name], depth)
    events = []
    material_date = date_of(name) if bundle else ""
    if material_date and material_date not in (received, submitted):
        events.append(dict(date=material_date, label="材料标注日期", estimated=True))
    batch = next((t for d, t in zip(dirs, topics) if date_of(d) and t), "")
    if special:
        marker = {"委托": AUTH, "保全材料": PRESERVE, "鉴定程序": APPRAISAL}[special]
        if not marker.search(batch) and not (special == "鉴定程序" and "补充" in batch):
            batch = ""
        if not batch and special == "保全材料" and "保全申请" in title:
            batch = "财产保全申请" if "财产保全申请" in title else "保全申请"
    elif kind == "证据" and re.search("起诉|答辩|质证", batch):
        batch = bundle or "证据"
    elif (GENERIC.fullmatch(batch) and batch not in ("起诉材料", "立案材料")) or (
        STRUCTURAL.fullmatch(batch) and batch != kind
    ):
        batch = ""
    if not batch and not special and kind == "法律文书" and any("电子送达" in t for t in topics):
        batch = "电子送达"
    if stage == "阶段待核":
        reason += "，无法确认所属阶段"
    if party != "来源待核":
        reason += "，" + source
    if conflict:
        reason += "，同类日期有冲突"
    elif received or submitted:
        reason += "，日期按目录或文件名推测"
    if bundle:
        reason += "，同组证据一起存放" + ("，文件名日期仅作材料日期" if events else "")
    return dict(
        stage=stage,
        party=party,
        kind=kind,
        special=special,
        basis="local",
        received=received,
        submitted=submitted,
        estimated=bool(received or submitted),
        date_conflict=conflict,
        reason=reason,
        party_reason=source,
        event=part(title, 28) or kind,
        group=part(batch, 30),
        bundle=bundle,
        events=events,
        folders=[],
        reading="仅看名称" if f.get("supported", True) else "格式不支持",
    )


def unknown(label):
    return not label or bool(
        re.search(
            r"待核|待定|未明确|不明|未知|未识别|待确认|未确定|不确定|未能判|无法(?:确认|识别|判定|确定|判断)|"
            r"待判断|不详|其他材料|^其他$|^无$|^(?:可能|疑似|推测|推定|大概)|^(?:unknown|null|none|n/a)$",
            label, re.I,
        )
    )


def by_party(data, f):
    return (
        data["strategy"] == "party"
        or data["strategy"] == "kind"
        and evidence_kind(f["kind"])
        and data["evidence"] == "party"
    )


def review_reason(data, f):
    if f["keep"] or f.get("override"):
        return ""
    if f.get("conflict"):
        return f["conflict"]
    if f.get("uncertain") and not f.get("locked"):
        return "原件已变化，请核对后指定位置"
    if f.get("route"):
        # A destination can be clear without certifying who filed the material or when.
        return ""
    if f.get("special") and unknown(f["special"]):
        return "专项用途仍需核对"
    if data["special"] and f["special"] and not unknown(f["special"]):
        return ""
    if data["business"] == "nonlitigation":
        return "未确认具体事项" if unknown(f["stage"]) or f["stage"] == "专项事项" and unknown(f["kind"]) else ""
    if by_party(data, f) and (unknown(f["party"]) or "、" in f["party"]):
        return f.get("party_reason") or "没有明确的提交人或出具方"
    if data["strategy"] == "kind":
        if unknown(f["kind"]):
            return "还不能确定材料用途"
        if not evidence_kind(f["kind"]) or data["evidence"] == "party":
            return ""
    if unknown(f["stage"]):
        return "还不能确定案件阶段"
    if data["strategy"] == "time" and not f.get("received") and (f.get("date_conflict") or not in_bundle(f)):
        return "收件日期有冲突" if f.get("date_conflict") else "未找到收件日期"
    return ""


def conflict_reason(f, row, data):
    """Do not turn a contradiction into a proposed move, including after refinement."""
    role = row.get("party")
    if role and party_conflict(f["src"], role):
        return "提交方与材料中的角色或行为方向冲突"
    if any(party_conflict(f["src"], label) for label in row.get("folders", []) if STRUCTURAL.fullmatch(label)):
        return "建议的目录与材料中的角色或行为方向冲突"
    explicit = suggest(data["context"], f, data["business"], data["names"]["contract"])
    special = explicit["special"]
    if special:
        marker = {"保全材料": PRESERVE, "委托": AUTH, "鉴定程序": APPRAISAL}[special]
        answer = row.get("special", f.get("special", ""))
        if answer != special and not marker.search(answer):
            return "专项用途和原材料线索不一致"
        sub = " ".join([*row.get("folders", []), row.get("group", "")])
        if re.search("起诉材料|立案材料|其他材料|(?:^| )证据(?:$| )", sub) or (
            special == "委托" and "证据" in row.get("kind", "")
        ):
            return "建议的分组与专项用途不一致"
    if explicit["kind"] == "证据" and any(
        evidence_topic(_batch_title(t).lstrip("#")) for t in f["src"].split("/")[:-1]
    ):
        if (
            row.get("special")
            and not special
            or row.get("kind") in ("委托及授权", "委托材料", "法律文书")
            and not special
        ):
            return "原文件在证据批次内，建议的用途与该批次不一致"
    if not special and row.get("special") and not row.get("reason"):
        return "专项归类缺少依据"
    if (
        "stage" not in f.get("manual_labels", {})
        and data["business"] == "court"
        and explicit["stage"] in ("一审", "二审", "再审", "执行")
        and row.get("stage", "").split("、")[0] in ("一审", "二审", "再审", "执行")
        and row["stage"].split("、")[0] != explicit["stage"]
        and phase(Path(f["src"]).stem) == explicit["stage"]
    ):
        return "文书标明的阶段与建议不一致"
    if explicit["kind"] == "法律文书" and "证据" in row.get("kind", "") and not row.get("special"):
        return "文书标题与建议的证据分类不一致"
    return ""


def needs_content(data, f, row):
    """Ask for content only where it may resolve a material filing decision."""
    if row.get("needs_content") is True or f.get("date_conflict"):
        return True
    if not all(isinstance(row.get(k, ""), str) for k in ("party", "special", "kind", "stage", "group")):
        return True
    if not isinstance(row.get("folders", []), list) or not all(
        isinstance(t, str) for t in row.get("folders", [])
    ):
        return True
    # Even a clear title can be paired with an ungrounded date by the model.
    # Ask for the missing evidence in the same authorized pass.
    if any(row.get(k) and row[k] != f.get(k) for k in ("received", "submitted")):
        return True
    if conflict_reason(f, row, data):
        return True
    if unknown(row.get("kind")) or unknown(row.get("stage")):
        return True
    if row.get("special") and not f.get("special"):
        return True
    # A special topic only replaces the main filing rule when the user
    # actually chose separate folders for it (as in review_reason).
    if not (data["special"] and row.get("special")) and data["business"] != "nonlitigation":
        # A proposed stage in a names-only reply is not proof. Check the
        # document whenever that stage determines the physical destination.
        requires_stage = data["strategy"] != "kind" or (
            evidence_kind(row["kind"]) and data["evidence"] == "stage"
        )
        if data["business"] == "court" and unknown(f.get("stage")) and (requires_stage or f.get("mixed_stage")):
            return True
        if by_party(data, row) and (unknown(f.get("party")) or unknown(row.get("party"))):
            return True
        if data["strategy"] == "time" and not f.get("received") and not in_bundle(f):
            return True
    if unknown(f.get("kind")) and (
        not row.get("reason")
        or re.fullmatch(r"(?:[a-zA-Z_\d. -]+|附件\d*|扫描件\d*|图片\d*|文件\d*)", Path(f["src"]).stem)
    ):
        return True
    return bool(re.search("追加被告|对.{0,36}(?:质证|答辩)|原告.*被告|被告.*原告|被申请人.*申请人", f["src"]))
