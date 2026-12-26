"""Shared interpretation of pre-litigation material in AI case drafts."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import re

from .cause_catalog import _catalog_names, material_cause_label


MATERIAL_GUIDE = (
    "先区分本案程序文书和交易材料。以本案诉请及程序文书记载为先，排除背景案件。"
    "只有合同、对账单、确认书、往来函件等时，根据交易标的、主要义务、履行、结算及争议焦点，"
    "即使没有明写案由，也应提出最有依据的一项具体规范案由 case_type。"
    "例如发包人确认欠付承包人施工价款可建议建设工程施工合同纠纷；"
    "如实际是工地材料供货欠款，应考虑买卖合同纠纷。不要只看文件名或工程款等关键词。"
    "依据不足则留空。不得编造违约事实、诉请、受理机构、阶段或案号，合同编号和约定管辖不算。"
    "role 只填材料明确的本案诉讼、仲裁或执行地位，未明确就留空。甲方一、乙方、承包人、买方等"
    "只放在 material_role，多人同为甲方时分别保留原文的甲方一、甲方二等称谓。不得据此或根据委托关系推定原被告。"
)

_FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
_PROCEDURAL = re.compile(
    r"原告|被告|第三人|上诉人|申诉人|申请人|被申请人|申请执行人|被执行人|异议人|案外人|"
    r"复议人|请求人|反诉人|答辩人|被上诉人|自诉人|被害人|公诉机关|犯罪嫌疑人|"
    r"申请再审人|被保全人|被调查人|利害关系人|被处罚人|原审当事人|破产管理人|诉讼代表人|被申诉人"
)
_MATERIAL = re.compile(
    r"[甲乙丙丁戊己庚辛壬癸]方|发包|承包|承建|施工方|建设方|分包|出卖|买受|买方|卖方|供方|需方|"
    r"供货|供应|采购|转让|受让|出租|承租|出借|借款|担保|保证人|债权人|债务人|付款|收款|委托方|受托方|定作|承揽"
)


def separate_intake_role(party, evidence=None):
    """Keep agreement labels available for review, outside the procedural role."""
    role = party.get("role", "").strip()
    if not role:
        return
    terms = _PROCEDURAL.findall(role)
    if not terms:
        party["role"] = ""
        if _MATERIAL.search(role) and not party.get("material_role"):
            party["material_role"] = role
        return
    if re.search(r"推测|可能|疑似|拟|待定|暂定|潜在", role) or (
        evidence is not None and not any(term in evidence for term in terms)
    ):
        party["role"] = ""
        return
    if _MATERIAL.search(role):
        pieces = re.split(r"[（()）、，,／/\s]+", role)
        party["role"] = "、".join(p for p in pieces if _PROCEDURAL.search(p) and not _MATERIAL.search(p))
        party.setdefault("material_role", "、".join(p for p in pieces if _MATERIAL.search(p)))


@lru_cache(maxsize=1)
def _agreement_names():
    names = [label[:-2] for label in _catalog_names(_FRONTEND)
             if label.endswith("合同纠纷") and label != "合同纠纷"]
    return re.compile("|".join(map(re.escape, sorted(names, key=len, reverse=True))))


def contract_cause_hint(text, current=""):
    """Backstop a missing or broad suggestion only where one relationship is clear."""
    if current not in ("", "合同纠纷", "建设工程合同纠纷") or not text or len(text) > 100000:
        return None
    if re.search(r"起诉状|答辩状|仲裁申请书|判决书|裁决书|执行异议|诉讼请求|仲裁请求|反诉请求|原告|被告", text):
        return None
    matches = {term + "纠纷": term for term in _agreement_names().findall(text)}
    if not matches and not re.search(r"供货|买卖|材料款|分包|转包|劳务|装修|设计费|监理费|租赁", text):
        construction = re.search(r"(?:承建|承包施工|施工完成|完成施工|施工合同|施工单位|施工方).{0,100}?(?:工程款|工程价款|施工款)", text)
        if construction:
            matches["建设工程施工合同纠纷"] = construction.group()
    if len(matches) != 1:
        return None
    label, excerpt = next(iter(matches.items()))
    if current == label or (current == "建设工程合同纠纷" and not label.startswith("建设工程")):
        return None
    return label, excerpt


def document_number(number, text):
    value = re.sub(r"\s+", "", number or "")
    if not value or re.match(r"[（(]\d{4}[)）].+号$", value):
        return False
    return bool(re.search(r"(?:合同|协议|确认书|订单|单据|^|[（(【])编号[：:]?" +
                          re.escape(value) + r"(?![\w-])", text, re.ASCII))


def prepare_task_intake(draft, text):
    """Normalise the model handoff only. User corrections bypass this step."""
    parties = draft["parties"]
    title = draft["title"]
    cause = draft.get("case_type", "")
    basis = draft.get("case_type_basis", "")
    document = bool(re.search(r"(?:合同书?|协议书?|确认书|结算单|对账单|欠条|借条|收据|函|起诉状|判决书|裁决书)"
                              r"(?:[（(【\s\d]|编号|[.。]|$)", title) or "编号" in title)
    if draft.get("case_numbers"):
        reference = re.sub(r"\s+", "", title) + "。" + text
        draft["case_numbers"] = [n for n in draft["case_numbers"]
                                 if not document_number(n.get("case_no"), reference)]
    if not cause and not document:
        cause = max((name for name in _catalog_names(_FRONTEND)
                     if name.endswith("合同纠纷") and title.endswith(name)), key=len, default="")
        if cause:
            draft["case_type"] = cause
    pre_suit = not (draft.get("current_stage") or draft.get("case_numbers") or draft.get("claims"))
    for party in parties:
        separate_intake_role(party, text if text and pre_suit else None)
    if cause:
        match = material_cause_label(cause, _FRONTEND, basis)
        if not match and cause.endswith("合同"):
            match = material_cause_label(cause + "纠纷", _FRONTEND)
        if match:
            draft["case_type"] = match
        elif cause.endswith(("确认书", "对账单", "合同", "协议")) or (document and cause in title):
            draft.pop("case_type", None)
    if pre_suit and not any(p.get("role") for p in parties):
        hint = contract_cause_hint(text or basis, draft.get("case_type", ""))
        if hint:
            draft["case_type"], draft["case_type_basis"] = hint
    if document or (cause != draft.get("case_type", "") and cause in title):
        names = [p["name"] for p in parties]
        sides = [re.search(r"[甲乙丙丁戊己庚辛壬癸]方", p.get("material_role", "")) for p in parties]
        groups = {}
        grouped = all(sides)
        for name, side in zip(names, sides):
            groups.setdefault(side[0] if grouped else "", []).append(name)
        summary = "与".join(group[0] + "等" if len(group) > 2 else "、".join(group) for group in groups.values())
        cause = draft.get("case_type", "")
        draft["title"] = summary[:200 - len(cause)] + cause or "待补充案名"
