"""Check the filing source against the authorized sample, never a party in an exhibit."""

from __future__ import annotations

import re
from pathlib import Path

from .folder_organizer_classification import (
    CHAT_RECORDS,
    evidence_kind,
    in_bundle,
    unknown,
)


_LIST = re.compile(r"(?:举证|证据)(?:清单|目录)")
_ROLE = r"原告|被告|上诉人|被上诉人|第三人"
_SIGN = re.compile(
    r"^[ 　]*(?:提交人|提交方|举证人|举证方)[：:][ 　]*([^\n\t]{1,80})(?=\t|$)", re.M
)
_EVIDENCE = re.compile(r"^(?:原告|被告|我方|对方)?(?:证据)?(\d{1,3})[.、:：_ -]+(.+)$")
_RISK = re.compile(
    r"测绘|分丘|分户|权属|不动产权|产权证|交易明细|聊天|微信|群聊|通话|转写|录音|银行回单|转账|"
    r"收付款|支付凭证|缴费凭证|流水|身份证|营业执照|工商信息|企业年报|信用代码|(?:截屏|截图|screenshot)",
    re.I,
)
_BOUNDARY = re.compile(
    r"一审|二审|再审|仲裁|执行|投诉|补证|补充|另案|庭后|原告|被告|第.{1,4}批|^\d{8}"
)
_APPEAL = re.compile(
    r"^(?:【第\d+页[^】]*】)?(?:民事|行政|刑事)?上诉状上诉人(?:[（(]原审([^）)]{1,12})[）)])?"
    r"[：:]([\u4e00-\u9fff]{2,64}?)(?=[，,。；;]|被上诉人)"
)


def is_register(f):
    return bool(_LIST.search(Path(f["src"]).stem))


def normalize(data, f, row):
    """Normalize unambiguous spellings only. Never join parties on role alone."""
    if data["business"] != "court":
        return row
    row = dict(row)
    stage = re.fullmatch(
        r"(一审|二审|再审)(?:审理|审理阶段|起诉准备|起诉证据|补充证据|阶段)",
        row["stage"],
    )
    if stage:
        row["stage"] = stage[1]
    party = row.get("party", "").strip()
    suffix = re.fullmatch(rf"([^()（）,，、/]{{2,64}})[（(]({_ROLE})[）)]", party)
    if suffix and not re.search(_ROLE, suffix[1]):
        row["party"] = suffix[2] + suffix[1]
    # A list/volume number is a batch label, not a separate legal procedure.
    if (
        not f.get("special")
        and evidence_kind(row["kind"])
        and re.fullmatch(
            r"(?:起诉|补充)?证据(?:册|清单|目录|材料)?(?:[（(]?[一二三四五六七八九十\d]+[）)]?)?",
            row.get("special", ""),
        )
    ):
        row["special"] = ""
    return row


def preparation_only(f, row):
    """Keep work-product attribution searchable without asserting who filed a copy."""
    reason = row.get("reason", "")
    heading = Path(f["src"]).stem
    role = row.get("preparation")
    if not role and "证明" in heading and re.search("无公章|无印章|未盖章|未签章", reason):
        if re.search("未出具|未证实.{0,16}出具|模板|证明稿|日期空白|年月日空白", reason):
            role = "归属未定"
    if not role:
        return row
    # Keep a proposed preparation role out of the physical filing and timeline.
    return dict(row, preparation=role, needs_content=True, party="", submitted="")


def _submitter(text):
    names = {v.strip() for v in _SIGN.findall(text) if v.strip()}
    if len(names) != 1:
        return "", ""
    name = names.pop()
    direct = re.fullmatch(rf"([^（）()、，,]{{2,64}})[（(]({_ROLE})[）)]", name)
    if direct:
        return direct[2], direct[1]
    if re.fullmatch(_ROLE, name):
        return name, ""
    labels = re.findall(rf"^({_ROLE})[：:][ \t]*{re.escape(name)}[ \t]*$", text, re.M)
    return (labels[0], name) if len(labels) == 1 else ("", "")


def _key(label):
    return re.sub(r"[\s.、，,（）()：:_-]", "", label)


def _appeal(f, row, head, case_title):
    """Only correct an appeal when the appellant is also a named party in this case."""
    if (
        "上诉状" not in Path(f["src"]).stem
        or f["kind"] != "法律文书"
        or f["stage"] != "二审"
        or f.get("special")
        or row.get("special")
        or row.get("needs_content")
        or re.search(r"另案|他案|证据|参考|范本|模板|样本", f["src"])
        or row["stage"] not in ("一审", "二审", "阶段待核")
    ):
        return
    match = _APPEAL.match(head)
    if not match or match[2] not in case_title:
        return
    former, name = match.groups()
    proposed = row.get("party", "")
    if proposed and proposed not in {
        name,
        "上诉人",
        "上诉人" + name,
        name + "（上诉人）",
        former,
    }:
        row["needs_content"] = True
        return
    row.update(
        stage="二审",
        party="上诉人" + name,
        reason="上诉状首页的上诉人与本案当事人相符，归入二审。",
    )


class FilingRegister:
    """Per-call index of numbered rows. No additional reads, uploads or saved excerpts."""

    def __init__(self):
        self.entries = {}

    def add(self, f, text):
        if not _LIST.search(text[:600]):
            return
        party = _submitter(text[:600])
        parent = Path(f["src"]).parent
        for number, title in re.findall(r"^(\d{1,3})\t([^\n\t]{4,120})", text, re.M):
            self.entries.setdefault((parent, number), set()).add((_key(title), party))

    def match(self, path):
        item = _EVIDENCE.fullmatch(path.stem)
        if not item:
            return "", ""
        number, name = item.groups()
        name = _key(name)
        if len(name) < 6:
            return "", ""
        for parent in path.parents:
            matches = self.entries.get((parent, number))
            if matches:
                # Earlier/later lists may number different exhibits alike.
                if len(matches) == 1:
                    title, party = next(iter(matches))
                    if title == name or re.fullmatch(
                        re.escape(name) + r"\d{4}年\d{1,2}月\d{1,2}日", title
                    ):
                        return party
                break
            if _BOUNDARY.search(parent.name.lstrip("#")) or parent.parent == Path("."):
                break
        return "", ""

    def verify(self, f, row, text, case_title=""):
        """Use local anchors only on a content pass. A conflicting proposal stays pending."""
        if (
            not row.get("stage")
            or not row.get("kind")
            or not all(
                isinstance(row.get(k, ""), str)
                for k in ("kind", "stage", "party", "reason", "special")
            )
        ):
            return  # apply_result will reject a malformed response
        path = Path(f["src"])
        head = re.sub(r"\s+", "", text[:500])
        party = row.get("party", "")
        if (
            not unknown(f["party"])
            or f.get("special")
            or f.get("manual_labels", {}).get("party")
        ):
            return
        if f["kind"] == "法律文书" and not evidence_kind(row["kind"]):
            if not f.get("manual_labels", {}).get("stage"):
                _appeal(f, row, head, case_title)
            return
        is_list = is_register(f)
        packet = self.match(path) if in_bundle(f) and not is_list else ("", "")
        direct = _submitter(text[:600])
        if (
            packet[0]
            and direct[0]
            and (
                packet[0] != direct[0]
                or packet[1]
                and direct[1]
                and direct[1] != packet[1]
            )
        ):
            row["needs_content"] = True
            return
        source, name = direct if direct[0] else packet
        if source:
            if unknown(party) or party in {
                source,
                name,
                source + name,
                f"{name}（{source}）",
                f"{name}({source})",
            }:
                label = (
                    "材料明示提交人" if direct[0] else "同批证据清单的序号和名称均吻合"
                )
                row.update(
                    party=source + name,
                    reason=f"{label}，归入{source}材料。" + row.get("reason", ""),
                )
            else:
                row["needs_content"] = True
            return
        # An exhibit's author or an asset holder is not evidence of who filed it.
        if "证据册" in path.stem:
            footers = set(
                re.findall(
                    r"(原告|被告)([\u4e00-\u9fff]{2,30}?)(?:补充)?证据册第\d+页",
                    re.sub(r"\s+", "", text),
                )
            )
            if len(footers) == 1:
                role, name = footers.pop()
                if name in case_title and party in (role, name, role + name):
                    row.update(
                        party=role + name, reason="证据册页脚的举证人和本案当事人相符。"
                    )
                    return
        if "缴费凭证" in path.stem and not in_bundle(f):
            issuers = set(
                re.findall(
                    r"执收单位(?:名称)?[：:]?([\u4e00-\u9fff]{2,30}?人民法院)", head
                )
            )
            if len(issuers) == 1 and "缴款书" in head:
                row.update(
                    party=issuers.pop(),
                    reason="按缴款书的执收法院归类，付款人不代表提交方。",
                )
                return
        historical = in_bundle(f) and re.search(
            "判决书|裁定书|上诉状|起诉状|庭审笔录|裁决书", path.stem + head[:80]
        )
        risky = (
            _RISK.search(path.stem + " " + head[:45])
            or CHAT_RECORDS.search(f["src"])
            or in_bundle(f) and _RISK.search(row.get("reason", "")[:160])
        )
        if (historical or risky) and not unknown(party):
            row.update(party="", reason="材料可见涉及人员或单位，未核实本案提交方。")
