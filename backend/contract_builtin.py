"""Predefined fill positions for the complete civil engagement Word template."""

from __future__ import annotations

import datetime as dt
import re
import unicodedata
from collections.abc import Callable
from copy import deepcopy
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from typing import Any

from docx.oxml.ns import qn
from lxml import etree

from . import contract_word_template as word

BUNDLED_CONTRACT = Path(__file__).with_name("contract_assets") / "civil_engagement.docx"
LOCAL_CONTRACT_NAME = "builtin-engagement.docx"
HEADER = "word/header1.xml"
FEE_PLAN_PREFIX = re.compile(r"^方案\s*[A-DＡ-Ｄ]\s*[.．、]?\s*")
AUTHORITY_MARKERS = (
    "investigate", "file_case", "respond", "change_claims", "admit_claims",
    "counterclaim", "settle", "appeal", "enforce", "documents",
)


@lru_cache(maxsize=4)
def _original_text(path: Path, revision: str) -> dict[str, tuple[str, ...]]:
    template = word._WordTemplate(path)
    return {
        part: tuple(word._text(paragraph) for paragraph in template.paragraphs[part])
        for part in (word.MAIN, HEADER)
    }


def builtin_contract_template(
    template_dir: Path, values: dict[str, str], profile: dict[str, Any],
) -> tuple[Path, list[dict[str, Any]], dict[str, str], str, Callable[[word._WordTemplate], None]]:
    """Bind known fields in the original Word package and leave other text intact."""
    path, revision, parts = _builtin_layout(template_dir, values.get("firm.name", ""))
    branded_cover = path != BUNDLED_CONTRACT
    mappings: list[dict[str, Any]] = []
    fill_values = dict(values)

    def location(index: int, part: str = word.MAIN) -> dict[str, Any]:
        return {
            "scope": "body" if part == word.MAIN else "header",
            "part": part,
            "paragraph": index,
            "source": parts[part][index],
        }

    def add(
        locator: dict[str, Any], mode: str, token: str, key: str,
    ) -> None:
        mappings.append({
            "locator": locator, "fill_type": mode, "token_text": token,
            "semantic_key": key, "confirmed": True, "required": False,
        })

    def span(index: int, start: int, end: int, value: str, key: str = "") -> None:
        locator = location(index)
        if not key or value != values.get(key):
            key = f"builtin.field.{len(mappings)}"
        fill_values[key] = value
        locator.update(start=start, end=end)
        add(locator, "fill_blank" if start == end else "replace_text", locator["source"][start:end], key)

    def set_text(index: int, pattern: str, value: str, *, key: str = "") -> None:
        if not value:
            return
        match = re.search(pattern, parts[word.MAIN][index])
        if not match:
            raise ValueError("内置委托合同的填充位置与原版样本不符")
        span(index, *match.span(), value, key)

    def field(index: int, pattern: str, key: str) -> None:
        set_text(index, pattern, values.get(key, ""), key=key)

    def fee_amount(index: int, amount: str | None) -> None:
        if not amount:
            return
        set_text(index, r"【】", _amount_yuan(amount))
        upper = _uppercase_money(amount)
        if upper:
            set_text(index, r"(?<=大写人民币) *【】 *万?元整", f" {upper}")

    for index in ((1, 34, 152) if branded_cover else (34, 152)):
        field(index, r"【委托人】", "client.name")
    for index in ((3, 33, 150) if branded_cover else (33, 150)):
        field(index, r"(?<=（)\d{4}(?=）)", "contract.current_year")
        field(index, r"(?<=\d）)[^）]*(?=律民字第)", "firm.code")

    if branded_cover:
        field(29, r"^.+$", "contract.cover_month")
    contacts = "\n".join(
        f"{label}：{values[key]}" for label, key in (
            ("送达地址", "client.address"), ("电子邮箱", "client.email"),
            ("联系人", "client.contact_person"), ("联系电话", "client.phone"),
        ) if values.get(key)
    )
    if values.get("client.multiple") == "true":
        field(35, r"^.+$", "client.details")
        span(36, 0, len(parts[word.MAIN][36]), contacts)
    else:
        representative = values.get("client.legal_representative", "")
        title = values.get("client.legal_representative_title", "")
        if title:
            representative = f"{representative}（{title}）" if representative else title
        client_type = values.get("client.type")
        if client_type == "个人":
            span(35, 0, len(parts[word.MAIN][35]), "")
        else:
            set_text(35, r"(?<=法定代表人：)$", representative)
        identity_label = {"个人": "公民身份号码", "境外主体": "证件号码"}.get(client_type, "统一社会信用代码")
        identity_line = f"{identity_label}：{values.get('client.identity_code', '')}"
        if contacts:
            identity_line += f"\n{contacts}"
        set_text(36, r"^.+$", identity_line)

    if not branded_cover:
        for index, pattern, key in (
            (38, r"(?<=乙方：)律师事务所", "firm.name"),
            (39, r"(?<=统一社会信用代码：)$", "firm.credit_code"),
            (40, r"(?<=送达地址：)$", "firm.address"),
            (42, r"(?<=电话：)(?= +传真：)", "firm.phone"),
            (105, r"律师事务所$", "firm.name"),
            (106, r"(?<=开户行：)$", "firm.bank"),
            (107, r"(?<=乙方账号：)$", "firm.account"),
            (152, r"(?<=乙方：)律师事务所", "firm.name"),
        ):
            field(index, pattern, key)
        if values.get("firm.logo"):
            add({**location(0, HEADER), "image": 0}, "replace_image", "", "firm.logo")

    matter = values.get("engagement.background_matter", "").strip()
    is_matter = values.get("engagement.matter_label") == "事项"
    if matter:
        if not is_matter and not matter.endswith(("案", "案件")):
            matter += "一案" if matter.endswith("纠纷") else "纠纷一案"
        set_text(43, r"(?<=甲方因) +纠纷一案", f" {matter}", key="engagement.background_matter")
    elif is_matter:
        set_text(43, r"纠纷一案(?=，)", "事项")
    stage = values.get("engagement.background_stage", "").strip()
    if stage:
        set_text(43, r"(?<=作为) +(?=阶段的委托代理人)", f" {stage} ", key="engagement.background_stage")
    field(46, r"(?<=在下列)案件(?=中)", "engagement.matter_label")
    scope = values.get("engagement.scope", "").strip()
    if is_matter:
        set_text(48, r"案由(?=：)", "事项类型")
    for index, key in (
        (47, "opponents.names"), (48, "case.type"),
        (50, "case.subject_amount"),
    ):
        field(index, r"(?<=：) *", key)
    court = values.get("case.court", "")
    if number := values.get("case.number"):
        court += ("；" if court else " ") + f"案号：{number}"
    set_text(49, r"(?<=：) *", court, key="case.court")
    for index, key in enumerate(AUTHORITY_MARKERS, 53):
        selected = values.get(f"engagement.authorization.{key}") == "true"
        if key == "file_case" and stage == "仲裁":
            selected = False
        set_text(index, r"^□", "√" if selected else "×")

    authority = values.get("engagement.authority_lines", "").strip()
    if authority:
        set_text(62, r"$", f"\n具体代理权限以以下约定为准：\n{authority}", key="engagement.authority_lines")

    field(64, r"【\s*】", "engagement.lawyers")
    field(76, r"(?<=甲方指定) +(?=为)", "client.contact_person")

    plan = values.get("engagement.fee_plan", "fixed")
    config = profile.get("fee_config") or {}
    payment = str(config.get("payment_terms") or profile.get("payment_terms") or "").strip().rstrip("。；")
    sample_payment = {"", "本合同签订后3日内支付", "本合同签订之日起三日内向乙方一次性支付"}
    base = values.get("engagement.fee_base_amount")
    extra_lines: list[str] = []
    line_template = None
    if plan == "fixed":
        retained = {82}
        fee_amount(82, base)
        if payment not in sample_payment:
            set_text(82, r"于本合同签订之日起三日内向乙方一次性支付(?=。)", payment, key="engagement.payment_terms")
    elif plan == "staged_fixed":
        retained = {84}
        line_template = 85
        stages = _stage_fee_items(config)
        for index, item in enumerate(stages):
            stage_name, amount = item["stage"], item["amount"]
            uppercase = _uppercase_money(amount)
            amount_text = f"人民币{_amount_yuan(amount)}元"
            if uppercase:
                amount_text += f"（大写人民币{uppercase}）"
            if index == 0:
                due = (payment if payment not in sample_payment
                       else "甲方应于本合同签订之日起三日内向乙方一次性支付")
            elif stage_name == "二审":
                due = "甲方应在收到二审法院开庭传票之日起三日内向乙方一次性支付"
            else:
                due = f"甲方应在进入{stage_name}阶段之日起三日内向乙方一次性支付"
            punctuation = "。" if index == len(stages) - 1 else "；"
            extra_lines.append(f"{stage_name}代理费{amount_text}，{due}{punctuation}")
        if not stages:
            extra_lines.append("分阶段代理费：【待填写】")
    elif plan == "base_risk" and not config.get("risk_method"):
        retained = set(range(88, 94))
        fee_amount(89, base)
        set_text(89, r"于本合同签订之日起三日?内向乙方支付(?=。)",
                 payment if payment not in sample_payment else "于本合同签订之日起三日内向乙方支付",
                 key="engagement.payment_terms")
        payee = str(config.get("payee_name") or values.get("opponents.names") or "对方当事人")
        action = str(config.get("liability_action") or "承担付款责任")
        claim, baseline = config.get("claim_amount_wan"), config.get("baseline_amount_wan")
        claim_label = f"对方主张金额{claim}万元" if claim else "对方主张金额"
        condition = f"且甲方最终承担金额低于{baseline}万元" if baseline else ""
        set_text(91, r"应【】的", f"应向{payee}{action}{condition}的")
        set_text(
            91, r"以生效民事判决书确定的甲方应向.*?之差额部分",
            f"以{claim_label}与生效民事判决书确定的甲方最终承担金额之差额部分",
        )
        set_text(91, r"【】(?=%)", str(config.get("rate") or "").rstrip("%％"))
        set_text(92, r"【】承担任何付款责任", str(config.get("no_liability_action") or "承担任何付款责任"))
        set_text(92, r"【】(?=等)", str(config.get("liability_examples") or "本金、利息及其他费用"))
        set_text(92, r"【】(?=万元)", str(config.get("success_amount_wan") or ""))
    elif plan == "recovery_tiered":
        retained = {95, 96, 97}
        line_template = 98
        fee_amount(96, base)
        if payment not in sample_payment:
            set_text(96, r"于本合同签订之日起三日内向乙方一次性支付(?=\()", payment, key="engagement.payment_terms")
        threshold, guarantee = str(config.get("guarantee_threshold_wan") or ""), str(config.get("guarantee_fee_wan") or "")
        tiers = _risk_tier_items(config)
        if threshold and guarantee:
            guarantee_clause = (f"实际回款达到{threshold}万元时，风险代理费为{guarantee}万元，"
                                "未达到该金额时，按以下分段标准计收：")
        else:
            guarantee_clause = "具体分段标准如下："
        set_text(97, r"就回收金额【】万元以下部分，.*$", guarantee_clause)
        if tiers:
            extra_lines = [_risk_tier_clause(item) for item in tiers]
            extra_lines[-1] = extra_lines[-1].rstrip("；") + "。"
        else:
            extra_lines.append("分段回款费率：【待填写】")
    else:
        # Older profiles can store a pure risk method even though the current editor offers four choices.
        retained = set()
        line_template = 85
        extra_lines = values.get("engagement.fee_clause", "").splitlines()

    def apply_layout(template: word._WordTemplate) -> None:
        paragraphs = template.paragraphs[word.MAIN]
        if not branded_cover:
            _remove_generic_cover(template, has_logo=bool(values.get("firm.logo")))
        if scope:
            paragraphs[50].addnext(_paragraph_with_text(paragraphs[50], f"5.具体委托代理事项：{scope}"))
        if line_template is not None:
            source = paragraphs[line_template]
            for line in extra_lines:
                source.addprevious(_paragraph_with_text(source, line))
        for index in range(82, 103):
            paragraph = paragraphs[index]
            if index not in retained:
                paragraph.getparent().remove(paragraph)
                continue
            marker = FEE_PLAN_PREFIX.match(word._text(paragraph))
            if marker is not None:
                word._replace_span(paragraph, word._nodes(paragraph), *marker.span(), [])
        template.changed.add(word.MAIN)
        _update_fee_page_count(template)

    copies = values.get("engagement.copies", "3")
    if copies != "3":
        if not copies.isdecimal() or not 3 <= int(copies) <= 999:
            raise ValueError("请填写 3 至 999 之间的合同份数")
        set_text(145, r"(?<=正本一式)叁", _cn_integer(int(copies)), key="engagement.copies")
        set_text(145, r"(?<=双方各执一份，)壹", _cn_integer(int(copies) - 2))
    sign_date = values.get("engagement.sign_date")
    if sign_date:
        try:
            date = dt.date.fromisoformat(sign_date)
        except ValueError as exc:
            raise ValueError("签署日期应为有效日期") from exc
        for match in re.finditer(r"年 +月 +日", parts[word.MAIN][156]):
            span(156, *match.span(), f"{date.year}年{date.month}月{date.day}日")

    return path, mappings, fill_values, revision, apply_layout


def _builtin_layout(template_dir: Path, firm: str) -> tuple[Path, str, dict[str, tuple[str, ...]]]:
    def normalized(name: str) -> str:
        return re.sub(r"\s+", "", unicodedata.normalize("NFKC", name))

    private = template_dir / LOCAL_CONTRACT_NAME
    if normalized(firm) and private.is_file():
        digest = sha256(private.read_bytes()).hexdigest()
        template = _original_text(private, digest)
        party = re.fullmatch(r"\s*乙方[：:]\s*(.+?)\s*", template[word.MAIN][38])
        if party and normalized(party.group(1)) == normalized(firm):
            return private, digest, template
    digest = sha256(BUNDLED_CONTRACT.read_bytes()).hexdigest()
    return BUNDLED_CONTRACT, digest, _original_text(BUNDLED_CONTRACT, digest)


def _remove_generic_cover(template: word._WordTemplate, *, has_logo: bool) -> None:
    paragraphs = template.paragraphs[word.MAIN]
    title = paragraphs[31]
    body = title.getparent()
    if has_logo:
        cover_properties = paragraphs[30].find(f"{qn('w:pPr')}/{qn('w:sectPr')}")
        header_ref = next(ref for ref in cover_properties.findall(qn("w:headerReference"))
                          if ref.get(qn("w:type")) == "default")
        body.find(qn("w:sectPr")).insert(0, deepcopy(header_ref))
    else:
        header = template.parts[HEADER]
        template.replaced_picture_ids[HEADER].update(word._relationship_ids(header))
        header[:] = [header.makeelement(qn("w:p"))]
        template.changed.add(HEADER)
    for block in list(body)[:body.index(title)]:
        template.replaced_picture_ids[word.MAIN].update(word._relationship_ids(block))
        body.remove(block)


def _paragraph_with_text(source: etree._Element, text: str) -> etree._Element:
    paragraph = deepcopy(source)
    paragraph.attrib.pop(word._q(word.W14, "paraId"), None)
    word._replace_span(paragraph, word._nodes(paragraph), 0, len(word._text(paragraph)), word._text_elements(text))
    return paragraph


def _update_fee_page_count(template: word._WordTemplate) -> None:
    """Keep the original footer style while replacing its static 11-page total."""
    story = "word/footer3.xml"
    if story not in template.paragraphs:
        return
    for paragraph in template.paragraphs[story]:
        nodes = word._nodes(paragraph)
        for previous, current, following in zip(nodes, nodes[1:], nodes[2:]):
            run = current.getparent()
            if (current.text == "11" and previous.text == " 页 共 " and following.text == " 页"
                    and run.getparent() == paragraph and len(list(run.iter(word._q(word.W, "t")))) == 1):
                field = paragraph.makeelement(word._q(word.W, "fldSimple"))
                field.set(word._q(word.W, "instr"), " NUMPAGES ")
                field.set(word._q(word.W, "dirty"), "true")
                paragraph.replace(run, field)
                field.append(run)
                template.changed.add(story)


def _decimal_amount(value: Any) -> Decimal | None:
    text = str(value or "").strip().replace(",", "").replace("￥", "").replace("¥", "")
    multiplier = Decimal("10000") if "万" in text else Decimal("1")
    matched = re.search(r"-?\d+(?:\.\d+)?", text)
    if not matched:
        return None
    try:
        return Decimal(matched.group(0)) * multiplier
    except InvalidOperation:
        return None


def _cn_integer(value: int) -> str:
    if value == 0:
        return "零"
    digits = "零壹贰叁肆伍陆柒捌玖"
    small_units = ("", "拾", "佰", "仟")
    big_units = ("", "万", "亿", "兆")
    groups: list[int] = []
    while value:
        groups.append(value % 10000)
        value //= 10000
    rendered: list[str] = []
    pending_zero = False
    for group_index in range(len(groups) - 1, -1, -1):
        group = groups[group_index]
        if group == 0:
            pending_zero = bool(rendered)
            continue
        chars: list[str] = []
        inner_zero = False
        for unit_index in range(3, -1, -1):
            divisor = 10 ** unit_index
            digit = group // divisor % 10
            if digit:
                if (pending_zero or inner_zero) and (not chars or chars[-1] != "零"):
                    chars.append("零")
                chars.append(digits[digit] + small_units[unit_index])
                pending_zero = False
                inner_zero = False
            elif chars:
                inner_zero = True
        rendered.append("".join(chars).rstrip("零") + big_units[group_index])
        if group < 1000 and group_index:
            pending_zero = True
    return "".join(rendered).replace("零零", "零").rstrip("零")


def _amount_yuan(value: Any) -> str:
    amount = _decimal_amount(value)
    if amount is None:
        return str(value or "").strip()
    if amount == amount.to_integral():
        return str(int(amount))
    return format(amount.normalize(), "f")


def _amount_upper_yuan(value: Any) -> str:
    amount = _decimal_amount(value)
    if amount is None:
        return ""
    return _cn_integer(int(amount))


def _amount_upper_wan(value: Any) -> str:
    amount = _decimal_amount(value)
    if amount is None:
        return ""
    wan = amount / Decimal("10000")
    if wan == wan.to_integral():
        return _cn_integer(int(wan))
    return format(wan.normalize(), "f")


def _uppercase_money(value: str) -> str:
    amount = _decimal_amount(value)
    if amount is None or amount < 0:
        return ""
    yuan = int(amount)
    fraction = (amount - yuan) * 100
    if fraction != fraction.to_integral_value():
        return ""
    if not fraction:
        return _cn_integer(yuan) + "元整"
    jiao, fen = divmod(int(fraction), 10)
    jiao_text = f"{_cn_integer(jiao)}角" if jiao else "零" if yuan else ""
    fen_text = f"{_cn_integer(fen)}分" if fen else ""
    return f"{_cn_integer(yuan)}元{jiao_text}{fen_text}"


def _stage_fee_items(config: dict[str, Any]) -> list[dict[str, str]]:
    items = []
    for item in config.get("stage_fees") or []:
        name = str(item.get("stage") or item.get("name") or "").strip()
        amount = str(item.get("amount") or "").strip()
        if name and amount:
            items.append({"stage": name, "amount": amount})
    if items:
        return items
    for name, key in (("一审", "first_amount"), ("二审", "second_amount")):
        amount = str(config.get(key) or "").strip()
        if amount:
            items.append({"stage": name, "amount": amount})
    return items


def _risk_tier_items(config: dict[str, Any]) -> list[dict[str, str]]:
    items = []
    for item in config.get("tiers") or []:
        rate = str(item.get("rate") or "").strip().rstrip("%％")
        if not rate:
            continue
        items.append({
            "lower": str(item.get("lower") or "").strip(),
            "upper": str(item.get("upper") or "").strip(),
            "rate": rate,
        })
    if items:
        return items
    legacy = (
        ("", "tier1_upper_wan", "tier1_rate"),
        ("tier2_lower_wan", "tier2_upper_wan", "tier2_rate"),
        ("tier3_lower_wan", "tier3_upper_wan", "tier3_rate"),
        ("tier4_lower_wan", "", "tier4_rate"),
    )
    for lower_key, upper_key, rate_key in legacy:
        rate = str(config.get(rate_key) or "").strip().rstrip("%％")
        if rate:
            items.append({
                "lower": str(config.get(lower_key) or "").strip() if lower_key else "",
                "upper": str(config.get(upper_key) or "").strip() if upper_key else "",
                "rate": rate,
            })
    return items


def _legacy_threshold_clauses(config: dict[str, Any]) -> list[str]:
    clauses = []
    for item in config.get("tiers") or []:
        threshold = str(item.get("threshold") or "").strip()
        rate = str(item.get("rate") or "").strip().rstrip("%％")
        if threshold and rate:
            clauses.append(f"实际回款达到{threshold}时按{rate}%计收")
    return clauses


def _risk_tier_clause(item: dict[str, str]) -> str:
    lower, upper, rate = item["lower"], item["upper"], item["rate"]
    if lower and upper:
        bound = f"回款金额 {lower} 万元以上不足 {upper} 万元的部分"
    elif upper:
        bound = f"回款金额不足 {upper} 万元的部分"
    elif lower:
        bound = f"回款金额 {lower} 万元以上的部分"
    else:
        bound = "全部回款金额"
    return f"{bound}，按 {rate}% 计收风险代理费；"
