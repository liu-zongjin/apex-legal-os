"""Resolve one library byline from the article itself and its publication metadata."""
from __future__ import annotations

import hashlib
import json
import re
from typing import NamedTuple
from urllib.parse import urlparse

from .case_contacts import CONTACT_SURNAMES
from .court_directory import PROVINCES


AUTHOR_SCHEMA = {"name": "署名，多人按原顺序用、隔开", "kind": "person|institution|account", "evidence": "原文署名短句"}
AUTHOR_INSTRUCTION = (
    "同时识别整篇文章的作者，author 独立于摘要和法律结论。"
    "优先用标题、署名、作者简介或落款中的具体作者、主讲人，保留联名，去掉职务和单位。"
    "没有个人署名时，法规、纪要汇编、答复、发布的典型案例等可填写明确制定、发布或撰写的机构。"
    "无上述依据且确为微信或头条文章，才用该文的公众号名或头条号名。"
    "不要把仅负责编校的人、案件当事人、裁判文书中的审判人员、被引用的人或机关、转载网站当成作者。"
    "evidence 必须从标题或原文连续摘录含署名和身份线索的短句，姓名或机构名照录，不得推测。"
    "无法确认就将 author 设为 null。"
)

# An explicit byline outranks a page profile, which may represent a repost.
ACCOUNT, INSTITUTION, PERSON = 1, 2, 3


class Author(NamedTuple):
    name: str = ""
    priority: int = 0


_ALIASES = {
    "最高院": "最高人民法院", "最高法": "最高人民法院", "最高法院": "最高人民法院",
    "最高检": "最高人民检察院", "央行": "中国人民银行", "人民银行": "中国人民银行",
}
for _province, _ in PROVINCES:
    _short = re.sub(r"(?:省|市|(?:壮族|回族|维吾尔)?自治区)$", "", _province)
    _ALIASES[_short + "高院"] = _ALIASES[_province + "高院"] = _province + "高级人民法院"

_INSTITUTION = re.compile(
    r"(?:法院|高院|中院|检察院|委员会|仲裁院|仲裁委|政府|国务院|人大(?:常委会)?|银行|事务所|"
    r"研究院|研究所|研究组|课题组|中心|协会|大学|办公室|庭|厅|部|局|报社|人民代表大会)$"
)
_OFFICIAL_TITLE = re.compile(
    r"^(?:中华人民共和国)?(?P<name>最高人民法院|最高人民检察院|最高法院|最高院|最高法|最高检|"
    r"[\u4e00-\u9fff]{2,12}?(?:高级人民法院|中级人民法院|高院|中院|仲裁委员会)|住房和城乡建设部|住建部|(?:中国)?人民银行|央行)"
    r"(?=(?:民[一二三四]庭|民事审判第[一二三四]庭|知识产权法庭|第[一二三四五六]巡回法庭)?"
    r"(?:(?:专业)?法官会议|会议纪要|发布|公布|答复|关于|印发|"
    r"仲裁规则|令第|公告|办公厅关于|对.{1,60}答复|负责人就.{1,80}答记者问))"
)
_BYLINE = re.compile(
    r"(?:^|[\s【（(])(?:本文|文章|原文)?(?:原?作者(?:简介)?|署名|撰文|撰稿人?|执笔人?|主讲人?|文)\s*[】:：/／|｜]\s*"
    r"([^\n。；;：:【】]{2,100})"
)
_ISSUER = re.compile(r"(?m)^\s*(?:发文|发布|制定|颁布)(?:机关|机构|单位|部门)\s*[:：]\s*([^\s。；;]{2,60})")
_NOT_AUTHOR = re.compile(r"责任编辑|编辑|校对|审核|审校|排版|审判长|审判员|书记员|原告|被告|上诉人|申请人|被申请人|代理人")
_PERSON = re.compile(rf"[{CONTACT_SURNAMES}闫宿][\u4e00-\u9fff]{{1,3}}")
_INVALID = re.compile(
    r"(?:未知(?:作者)?|作者未知|不详|佚名|匿名|未(?:知|署名|注明|标明)|无(?:作者|署名)?|"
    r"不明|暂无|无法(?:确定|判断|识别)|未识别|未提供|unknown|none|null|n/?a)[?？]*|[?？]+", re.I
)


def missing_author(value: str) -> bool:
    return not value.strip() or bool(_INVALID.fullmatch(value.strip()))


def sanitize_author_name(value: str) -> str:
    if not isinstance(value, str):
        return ""
    name = re.sub(r"^(?:原?作者|撰文|文|微信公众号|公众号|头条号)\s*[:：/／]\s*", "", value.strip())
    name = re.sub(r"[\u200b-\u200f\ufeff]", "", name).strip(" \t：:，,。.|｜-—*")
    if not 2 <= len(name) <= 64 or missing_author(name):
        return ""
    if name in {"名称已清空", "专业规则创新价值", "指导性案例", "原创", "转载", "综合法律",
                "网页", "全网首发", "今日头条", "头条号", "微信", "微信公众号", "微信公众平台",
                "公众号", "本公众号", "作者", "来源", "执行篇", "法官", "人民法院", "法院", "本院", "本报讯"}:
        return ""
    if (re.search(r"[\n\r<>@#{}=。!?！？：:；;《》]|\.[a-z]{2,}\b|发表于|^第?\d+期$|^来源", name, re.I)
            or not re.search(r"[\u4e00-\u9fffA-Za-z]", name) or _NOT_AUTHOR.search(name)):
        return ""
    return re.sub(r"[，,、]+", "、", name)


def _personal_names(value: str, *, strict=False) -> str:
    value = re.sub(r"(?<![\u4e00-\u9fff])([\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff](?:[、,，\s]|$))", r"\1", value)
    parts = re.split(r"[、,，\s]+", value.strip())
    names = [re.sub(r"(?:律师|法官|教授|博士)$", "", part) for part in parts]
    if len(names) > 1 and names[-1].endswith("等"):
        names[-1] = names[-1][:-1]
    if not all(re.fullmatch(r"[\u4e00-\u9fff]{2,4}", name)
               and (not strict or _PERSON.fullmatch(name))
               and not _INSTITUTION.search(name) and name not in _ALIASES
               and not re.search(r"案例|判例|裁判|法律|法学|解读|实务|笔记|规则|通知|公告|汇编|问题|作者|[篇章]$|"
                                 r"仲裁|诉讼|执行|合同|律师|研究|博士|硕士|教授|某某|审判|商事|民事|刑事|纠纷", name)
               and sanitize_author_name(name) for name in names):
        return ""
    return "、".join(dict.fromkeys(names))


def _signature(value: str, *, metadata=False) -> Author:
    value = re.split(r"\s*(?:来源|责任编辑|编辑|责编|校对|审核|单位|发布时间)", value)[0].strip()
    value = re.sub(r"[（(][^（）()]{1,50}[）)]", "", value)
    people = _personal_names(value, strict=metadata)
    if not people:
        # Credentials may precede a name, or follow a list of names after a comma.
        parts = re.split(r"[,，\s]+", value)
        if len(parts) > 1 and _INSTITUTION.search(parts[0]):
            people = _personal_names(" ".join(parts[1:]), strict=True)
        elif not metadata:
            leading = []
            for part in parts:
                name = _personal_names(part, strict=True)
                if not name:
                    break
                leading.append(name)
            people = "、".join(leading)
    if people:
        return Author(people, PERSON)
    name = sanitize_author_name(value)
    if name and (_INSTITUTION.search(name) or name in _ALIASES):
        return Author(_ALIASES.get(name, name), INSTITUTION)
    return Author()


def _platform(url: str) -> str:
    host = (urlparse(url or "").hostname or "").lower()
    if host == "mp.weixin.qq.com":
        return "wechat"
    if host == "toutiao.com" or host.endswith(".toutiao.com"):
        return "toutiao"
    return ""


_BYLINE_SELECTORS = ("#js_author_name", "#js_author", "#js_name_author",
                     "#meta_content .rich_media_meta_text:not([id])", ".byline", ".article-author", "[rel='author']",
                     "meta[name='author']", "meta[property='article:author']", "meta[property='og:article:author']",
                     "article .author", "header .author", ".writer")
_ACCOUNT_SELECTORS = {
    "wechat": ("#js_name", "#profileBt a", ".rich_media_meta_nickname", ".profile_nickname"),
    "toutiao": (".article-meta a[href*='/user/']", ".article-meta .name", ".article-meta .author",
                ".article-meta .user-name", ".article-meta .author-name", ".author-info .name",
                ".article-author-name", ".user-info .user-name", ".author-name"),
}


def byline_selectors(url: str) -> dict:
    return {"byline": _BYLINE_SELECTORS, "account": _ACCOUNT_SELECTORS.get(_platform(url), ())}


def page_byline(soup, url: str) -> dict:
    """Read the article header before the reader strips navigation and profile widgets."""
    def first(selectors):
        for selector in selectors:
            node = soup.select_one(selector)
            if node:
                value = sanitize_author_name(node.get("content") or node.get_text(" ", strip=True))
                if value:
                    return value
        return ""

    return {key: first(selectors) for key, selectors in byline_selectors(url).items()}


def _account_in_text(platform: str, text: str) -> str:
    if not platform:
        return ""
    label = "微信公众(?:号|平台)|公众号" if platform == "wechat" else "今日头条号|头条号"
    match = re.search(rf"(?:^|\n)\s*(?:{label})(?:名称)?\s*[:：]\s*([^\s，。；]+)", text[:600])
    if not match and platform == "toutiao":
        match = re.search(r"\d{4}-\d\d?-\d\d?\s+\d\d?:\d\d\s*[·•]\s*([^\s。；]{2,32}?)(?=作品声明|\s|$)", text[:350])
    if not match and platform == "wechat":
        match = re.search(r"(?:^|\s)原创\s+(?:[^\s]{2,12}\s+)?([^\s]{2,30})\s+20\d\d年\d{1,2}月\d{1,2}日", text[:350])
    return sanitize_author_name(match[1]) if match else ""


def _model_author(raw, title: str, text: str, platform: str) -> Author:
    if not isinstance(raw, dict) or not isinstance(raw.get("evidence"), str):
        return Author()
    name = sanitize_author_name(raw.get("name"))
    quote = re.sub(r"\s+", "", raw["evidence"])
    if not name or not 2 <= len(quote) <= 180:
        return Author()
    if not all(part and part in quote for part in re.sub(r"\s+", "", name).split("、")):
        return Author()
    # A name mentioned in a case or a quoted law is not itself a signature.
    source = re.sub(r"\s+", "", title + "\n" + text)
    pos = source.find(quote)
    if pos < 0:
        return Author()
    kind = raw.get("kind")
    if kind == "person":
        people = _personal_names(name)
        if not people or _NOT_AUTHOR.search(source[max(0, pos-7):pos] + quote):
            return Author()
        if (re.search(r"作者|撰文|撰稿|执笔|主讲|文[/／：:]|原创|供稿|分享人|讲授|报告人|署名|讲者|本文由|撰写", quote)
                or any(re.sub(r"[（(][^（）()]{1,50}[）)]", "", line).strip(" *　") == name
                       for line in (text[:700] + "\n" + text[-500:]).splitlines())
                or (quote in re.sub(r"\s+", "", title) and re.search(r"[:：|｜丨]|讲座|讲义|培训", title))):
            return Author(people, PERSON)
    elif kind == "institution":
        if not (_INSTITUTION.search(name) or name in _ALIASES):
            return Author()
        if (re.search(r"发布|印发|制定|公布|制发|发文|撰写|编写|落款|法官会议|会议纪要|答复|答记者问|公告|关于|通知|令第|供稿|编制", quote)
                or name in {line.strip() for line in (text[:400] + "\n" + text[-700:]).splitlines()}):
            if not re.search(r"根据|依据|参照|援引|引用|转自|转载|解读|贯彻|适用《|参考|详见|提到|提及|参见",
                             source[max(0, pos-6):pos] + quote):
                return Author(_ALIASES.get(name, name), INSTITUTION)
    elif kind == "account" and platform and name == _account_in_text(platform, text):
        return Author(name, ACCOUNT)
    return Author()


def identify_author(title: str, text: str, url="", *, byline="", account="", model=None) -> Author:
    """Compare signed text, article-level AI evidence and page metadata, in that order on ties."""
    platform = _platform(url)
    account = (sanitize_author_name(account) or _account_in_text(platform, text)) if platform else ""
    candidates = []
    edges = text if len(text) <= 4500 else text[:2300] + "\n" + text[-2200:]
    for match in _BYLINE.finditer(edges):
        candidates.append(_signature(match[1]))
    issuer = _ISSUER.search(text[:1200])
    if issuer:
        name = sanitize_author_name(issuer[1])
        if name and (_INSTITUTION.search(name) or name in _ALIASES):
            candidates.append(Author(_ALIASES.get(name, name), INSTITUTION))
    heading = re.sub(r"^(?:【[^】]{1,30}】\s*)+", "", title.strip())
    for match in _BYLINE.finditer(title):
        candidates.append(_signature(match[1]))
    prefix = re.match(r"^([^：:|｜丨]{2,36})\s*[:：|｜丨]", heading)
    if prefix:
        label = re.split(r"(?:大学|学院|事务所|法院|教授|院长|法官|律师)(?=.{2})", prefix[1].strip())[-1].strip()
        people = _personal_names(label, strict=True)
        if people:
            candidates.append(Author(people, PERSON))
    lecturer = re.search(r"(?:培训|讲座|讲义|课件|PPT)\s*[（(]([^()（）]{2,24})[）)]$", heading, re.I)
    if lecturer:
        candidates.append(_signature(lecturer[1], metadata=True))
    if platform == "wechat" and account:
        original = re.search(r"(?:^|\s)原创\s+([^\s]{2,16})\s+" + re.escape(account) + r"\s+20\d\d年", text[:350])
        if original:
            candidates.append(_signature(original[1], metadata=True))
    candidates.append(_model_author(model, title, text, platform))
    byline = sanitize_author_name(byline)
    if byline and byline != account:
        candidates.append(_signature(byline, metadata=True))
    official = _OFFICIAL_TITLE.match(re.sub(r"\s+", "", heading).lstrip("《"))
    if official and not re.search(r"解读|评析|浅析|如何理解|贯彻|转发|学习|评注", heading):
        name = official["name"]
        candidates.append(Author(_ALIASES.get(name, name), INSTITUTION))
    if byline or account:
        candidates.append(Author(account or byline, ACCOUNT))
    return max(candidates, key=lambda author: author.priority)


def author_from_tags(tags: list) -> str:
    return next((tag[3:] for tag in tags if tag.startswith("作者:")), "")


def _auto_key(article_id: int) -> str:
    return f"article_auto_author:{article_id}"


def _fingerprint(name: str, priority: int) -> str:
    return hashlib.sha256(f"{priority}:{name}".encode()).hexdigest()


def remember_fallback(conn, article_id: int, author: Author) -> None:
    """Remember weaker automatic values only. Existing named authors are protected by default."""
    if author.priority in (ACCOUNT, INSTITUTION):
        conn.execute(
            "INSERT OR REPLACE INTO app_preferences(preference_key,value_json,updated_at) VALUES(?,?,datetime('now'))",
            (_auto_key(article_id), json.dumps(_fingerprint(*author))),
        )
    else:
        clear_fallback(conn, article_id)


def clear_fallback(conn, article_id: int) -> None:
    conn.execute("DELETE FROM app_preferences WHERE preference_key=?", (_auto_key(article_id),))


def apply_author(conn, article, author: Author) -> str:
    """Caller holds a write transaction. Merge into fresh tags so concurrent manual edits win."""
    row = conn.execute("SELECT tags,title FROM articles WHERE id=?", (article["id"],)).fetchone()
    if not row:
        return ""
    tags = json.loads(row["tags"] or "[]")
    current = [tag[3:] for tag in tags if tag.startswith("作者:")]
    before = [tag[3:] for tag in json.loads(article["tags"] or "[]") if tag.startswith("作者:")]
    old = author_from_tags(tags)
    if not author.name or row["title"] != article["title"] or len(current) > 1:
        return old
    if not missing_author(old):
        marker = conn.execute("SELECT value_json FROM app_preferences WHERE preference_key=?",
                              (_auto_key(article["id"]),)).fetchone()
        if not marker or not any(marker[0] == json.dumps(_fingerprint(old, p)) for p in range(1, author.priority)):
            return old
    elif current != before:
        return old
    tags = [f"作者:{author.name}"] + [tag for tag in tags if not tag.startswith("作者:")]
    conn.execute("UPDATE articles SET tags=? WHERE id=?", (json.dumps(tags, ensure_ascii=False), article["id"]))
    remember_fallback(conn, article["id"], author)
    return author.name
