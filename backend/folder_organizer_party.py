"""Conservative filing-party clues from an already selected relative path. No file access."""

import re
import unicodedata


_UNKNOWN = "来源待核"
_PAIRS = (
    ("我方", "对方"),
    ("我方", "你方"),
    ("原告", "被告"),
    ("上诉人", "被上诉人"),
    ("申请人", "被申请人"),
    ("申请执行人", "被执行人"),
    ("异议人", "被异议人"),
    ("反诉原告", "反诉被告"),
    ("原审原告", "原审被告"),
    ("再审申请人", "再审被申请人"),
    ("反请求申请人", "反请求被申请人"),
    ("反申请人", "反被申请人"),
)
_BODIES = {"法院", "仲裁委", "仲裁庭", "鉴定机构", "检察院"}
_ROLES = {r for pair in _PAIRS for r in pair} | _BODIES | {"第三人", "委托人", "案外人"}
# Match a role once, in particular never read 被申请人 as 申请人 or 反诉原告 as 原告.
_ROLE = re.compile("|".join(sorted(_ROLES, key=len, reverse=True)))
_GROUP = re.compile(rf"(?:{_ROLE.pattern})(?:(?:、|,|与|和|及|以及)(?:{_ROLE.pattern}))*")
_FOLDER = re.compile(r"(?:补充)?(?:材料|资料|文件|证据|证据目录|证据材料|文书|来件)?")
_LABEL = re.compile(
    r"(?:提交人|提交方|提交单位|举证方|出具方|出具人|出具单位|署名人?|落款人?|签发人|签署人|提供方)(?:为|是)?$"
)
_ACT = re.compile(
    r"(?:的?(?:委托代理人|代理人|代理律师|律师))?"
    r"(?:已|所|自行|补充|再次|正式|书面|共同|第[一二三四五六七八九十\d]+次)*"
    rf"(?:于[\d年月日]+)?(?:向.{{0,24}}?(?:{_ROLE.pattern}|法庭))?"
    r"(?P<act>提交(?!人|方|单位)|递交|交来|补交|报送|提供|举证(?!期限|通知|责任|义务|要求|须知)|"
    r"出具|签发|签署|签名|签章|署名|落款|盖章|作出)"
)
_TO = re.compile(
    r"(?:对|针对|向|致|给|就|关于|有关|追加|变更|列为|追加为|作为|送达|送至|提交至|提交到|"
    r"责令|责成|通知|要求|请|请求|敦促|保全|查封|冻结|申请执行|起诉|答复|回复|反驳|质证|"
    r"非|非由|不是|不由|未经|(?:追加|列|变更).{1,24}为)$"
)
_RESPONSE = re.compile(
    r"(?:对|针对|就|关于|向|给).{1,56}?(?:质证|答辩|反驳|回应|回复|答复|提出异议)|"
    rf"(?:质证|反驳|答复|回复)(?:{_ROLE.pattern}|其)"
)
_REFERENCED = re.compile(
    r"(?:所?提交的?|提供的?)?(?:证据|材料|主张|申请|意见).{0,20}?(?:质证|反驳|答辩|异议|回复)"
)
_SUBJECT = re.compile(r"(?:的)?(?:财产线索|(?:财产)?保全申请|财产清单|身份信息|主体资格|工商信息|银行账户)")


def _clean(text):
    text = unicodedata.normalize("NFKC", text).replace("仲裁委员会", "仲裁委")
    return re.sub(r"[\s._#【】()\[\]:=-]", "", text)


def _clues(path):
    sources, objects = {}, set()
    parts = re.split(r"[\\/]", path)
    for idx, part in enumerate(parts):
        folder = idx < len(parts) - 1
        text = _clean(part if folder else re.sub(r"\.[a-zA-Z0-9]+$", "", part))
        where = "目录" if folder else "文件名"
        for match in _GROUP.finditer(text):
            role = match.group()
            roles = _ROLE.findall(role)
            before, after = text[: match.start()], text[match.end() :]
            if role in _BODIES:
                # Keep the direction in “向某市中级人民法院提交” and “落款：某市仲裁委员会”.
                before = re.sub(
                    r"(向|致|给|请求|送达|提交至|落款|署名|出具单位)[^向致给提交的]{1,24}$", r"\1", before
                )
            after = re.sub(r"^(?:方|当事人)?(?:[一二三四五六七八九十\d]+(?!审))?", "", after)
            # “原告财产保全申请书及被申请人财产线索” names both sides.
            # The leading role is ambiguous, not a veto of a signed application.
            if (not folder and role in {"原告", "被告", "申请人", "上诉人", "被上诉人"}
                    and re.fullmatch(r"[\d、]*(?:一审|二审|再审)?", before)
                    and re.match(r"(?:财产)?保全申请书(?:及|与|附|、)被申请人的?财产线索", after)):
                continue
            if _TO.search(before) or _REFERENCED.match(after) or _SUBJECT.match(after):
                objects.update(roles)
                continue
            if _LABEL.search(before):
                reason = f"{where}明确标注{role}为提交或署名方"
            elif act := _ACT.match(after):
                reason = f"{where}标明{role}{act['act']}"
            elif (
                role not in _BODIES
                and re.fullmatch(r"[\d年月日、]*(?:一审|二审|再审|仲裁|执行)?", before)
                and re.match(r"(?:补充)?证据(?:目录|清单|册|第?[一二三四五六七八九十\d]+)", after)
                and not re.search(r"质证|异议|反驳|答复|回复|未提交|要求提交", after)
            ):
                reason = f"{where}的证据清单或编号标明{role}举证"
            elif role not in _BODIES and _RESPONSE.match(after):
                reason = f"{where}标明由{role}质证或答复"
            elif (
                folder
                and role not in _BODIES
                and re.fullmatch(r"[\d年月日]*(?:一审|二审|再审|仲裁|执行)?", before)
                and _FOLDER.fullmatch(after)
            ):
                reason = f"材料位于{role}专属文件夹"
            else:
                continue
            sources.update(dict.fromkeys(roles, reason))
    return sources, objects


def infer_party(path: str) -> tuple[str, str]:
    """Return a role and a human-readable reason, without equating legal roles with sides."""
    sources, objects = _clues(path)
    if len(sources) > 1 or objects.intersection(sources):
        return _UNKNOWN, "目录或文件名中的来源线索存在冲突，需要核对"
    if sources:
        return next(iter(sources.items()))
    if objects:
        return _UNKNOWN, "只识别到材料涉及的对象，未明确谁提交或出具"
    return _UNKNOWN, "目录和文件名没有明确的提交或署名信息"


def party_conflict(path: str, proposed: str) -> bool:
    """Only veto explicit reversals. A new name or role may be supported by the document."""
    roles = set(_ROLE.findall(_clean(proposed)))
    if not roles:
        return False
    sources, objects = _clues(path)
    if roles & (objects - sources.keys()):
        return True
    # A bare title such as “原告证据” rules out an opposite folder, without
    # certifying the filer of the document in infer_party().
    title = _clean(re.sub(r"\.[a-zA-Z0-9]+$", "", path.rsplit("/", 1)[-1]))
    bare = re.fullmatch(rf"[\d、]*(?:一审|二审|再审|仲裁)?({_ROLE.pattern})(?:补充)?证据", title)
    if bare:
        sources[bare[1]] = "标题中的角色"
    return any(a in roles and b in sources or b in roles and a in sources for a, b in _PAIRS)
