"""Read-time case file groupings. Never rewrite a filing decision or access a file."""

from __future__ import annotations

import datetime as dt
import json
import re
from collections import defaultdict
from pathlib import PurePosixPath

from .folder_organizer_classification import APPRAISAL, AUTH, DATE, PRESERVE, date_of, dated_action
from .folder_organizer_party import infer_party


def _rows(conn, case_id, table, columns):
    # Older installations and standalone folder tools can lack the case registers.
    available = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    if {"case_id", *columns.split(",")} <= available:
        yield from conn.execute(f"SELECT {columns} FROM {table} WHERE case_id=?", (case_id,))


def _aliases(name):
    if len(name) >= 2:
        yield name
    if not re.search(r"公司$|集团$|事务所$", name):
        return
    stem = re.sub(r"^.{2,6}?[省市区县]", "", name)
    stem = re.sub(r"(?:集团|股份|有限|责任|公司)+$", "", stem)
    # Allow a unique corporate prefix only directly before a material designation.
    if len(stem) >= 3:
        yield stem
        yield stem[:3]


def context(conn, case_id, view):
    names, roles = defaultdict(set), defaultdict(set)
    for role, name in _rows(conn, case_id, "case_manager_parties", "role,name"):
        role, name = (role or "").strip(), (name or "").strip()
        if not name:
            continue
        label = " · ".join(filter(None, (role, name)))
        roles[role].add(label)
        for alias in _aliases(name):
            names[alias].add(label)
    hearings = {
        day for kind, when in _rows(conn, case_id, "case_manager_hearings", "reminder_type,hearing_at")
        if "开庭" in (kind or "") and (day := date_of(when))
    }
    archive = defaultdict(set)
    for path, size, source, when in _rows(
        conn, case_id, "case_manager_files", "relative_path,size_bytes,source_type,created_at"
    ):
        label = {"judicial_message": "短信归档", "court_online_attachment": "一张网归档",
                 "power_attorney_generator": "授权书生成", "suohan_generator": "所函生成"}.get(source)
        if label and path and size and (day := date_of(when)):
            archive[(path, size)].add((day, label))
    years = {
        day[:4] for item in view["items"].values()
        for part in item["path"].split("/")[:-1] if (day := date_of(part))
    }
    # An approved move can drop a named receipt/submission folder. Match the
    # journal by file ID and exact output version, never by reused filenames.
    sources = defaultdict(set)
    for key, src, status, version in _rows(
        conn, case_id, "folder_organizer_operations", "id,src,status,output_version"
    ):
        row = view["items"].get(key)
        if (row and row.get("events") and status in ("moved", "copied") and version
                and json.loads(version) == row["version"]):
            sources[key].add(src)
    return dict(names=names, roles=roles, hearings=hearings, archive=archive, years=years, sources=sources)


def _locked(item, field, singular):
    return field in item.get("manual", ()) or singular in item.get("confirmed_fields", ())


def _links(item, ctx, parts, reference):
    if _locked(item, "links", "links"):
        return item.get("links", []), "手动关联"
    if _locked(item, "parties", "party"):
        return item["parties"], "已确认的材料来源"
    if reference:
        return [], "另案参考材料，未套用本案角色"
    found, clues = set(), []
    for i, part in enumerate(parts):
        for alias, choices in ctx["names"].items():
            if len(choices) != 1 or alias not in part:
                continue
            label = next(iter(choices))
            if alias != label.split(" · ")[-1] and not re.search(
                r"(?:^|[\d\s#【（(、与_-])" + re.escape(alias)
                + r"(?:公司|集团|方|的|诉|与|答辩|质证|提交|证据|财务|原告|被告|材料|上诉|[）】)_ -]|$)", part
            ):
                continue
            found.add(label)
            clues.append(("文件名" if i == len(parts) - 1 else "所在目录") + "含“" + alias + "”")
    party, _ = infer_party(item["path"])
    filing = re.match(r"^(原告|被告|申请人|被申请人)(?:起诉状|答辩状|证据册|证据目录)", parts[-1])
    for role in dict.fromkeys([*item["parties"], party, filing[1] if filing else ""]):
        if role in ("来源待核", "待核", "未分类", ""):
            continue
        choices = ctx["roles"].get(role, ())
        found.add(next(iter(choices)) if len(choices) == 1 else role)
        clues.append("角色线索“" + role + "”")
    return sorted(found), "，".join(dict.fromkeys(clues)) or "未找到明确关联线索"


_KINDS = (
    (r"工作联系函|报价函|开庭情况简报|代理方案|问题清单", "工作联系与汇报"),
    (r"判决书|裁定书|民事裁定|一审裁定|二审裁定|裁决书|调解书", "裁判与调解文书"),
    (r"开庭传票|传票|开庭通知", "传票与开庭通知"),
    (r"庭审笔录|询问笔录|开庭笔录", "庭审与询问笔录"),
    (AUTH.pattern, "委托及授权"),
    (r"上诉状|上诉书", "上诉材料"),
    (r"起诉状|起诉书|反诉状|仲裁申请书", "起诉与仲裁申请"),
    (r"答辩状|答辩意见|答辩书|质证意见|代理词", "答辩与质证意见"),
    (r"申请书|管辖权异议|生效证明", "程序申请与证明"),
    (r"证据册|证据目录|证据清单|证据汇编", "证据册与清单"),
    (r"邮单|邮寄|送达|快递|签收单", "邮寄与送达凭证"),
    (r"企业信用|营业执照|工商档案|身份证|主体信息", "主体资格材料"),
    (r"发票|纳税凭证|完税证明", "发票与税务凭证"),
    (r"明细|统计|对账|汇总|计算表|工程情况表|对比表|收支表|资金表|结算表", "测算与对账统计"),
    (r"支付|付款|转账|银行回单|收据|流水|代垫款|汇款", "收付款凭证与记录"),
    (r"合同(?!纠纷)|协议|补充约定", "合同与协议"),
    (r"结算书|确认书|欠条|借条|债权文件", "结算与债权确认"),
    (r"微信|聊天记录|短信记录|往来邮件", "沟通记录"),
)
_SPECIALS = (
    (r"管辖权?异议|移送管辖", "管辖权异议"),
    (r"生效证明|生效确认", "生效证明"),
    (APPRAISAL.pattern, "鉴定程序"),
    (PRESERVE.pattern, "保全材料"),
    (r"执行异议|执行复议", "执行异议与复议"),
    (r"调查令|调查取证|调取证据", "调查取证"),
    (r"回避申请|申请回避", "回避申请"),
    (r"追加当事人|追加被告|追加第三人", "追加当事人"),
    (r"电子送达|送达地址确认", "电子送达"),
    (AUTH.pattern, "委托"),
)


def _classify(item, parts, reference):
    name, folders = parts[-1], parts[:-1]
    kinds, specials, stages = item["kinds"], item["specials"], item["stages"]
    if not _locked(item, "kinds", "kind") and (not kinds or set(kinds) <= {"其他材料", "法律文书", "证据", "未分类"}):
        kind = next((label for pattern, label in _KINDS if re.search(pattern, name)), "")
        if kind:
            kinds = [kind]
        elif any(re.search("证据册|证据汇编|证据附件", p) for p in folders):
            kinds = ["证据附件"]
        elif "工作联系函" in folders:
            kinds = ["工作联系与汇报"]
        elif any("起诉状及证据" in p for p in folders):
            kinds = ["起诉与举证材料"]
    if not _locked(item, "specials", "special"):
        specials = [s for s in specials if s not in ("未分类", "待核", "无", "其他")]
        if reference:
            specials = []
        elif not specials:
            # Folder-level procedure is authoritative for its attachments. A
            # citation inside an evidence volume does not open another procedure.
            for component in [*folders, name]:
                specials = [label for pattern, label in _SPECIALS if re.search(pattern, component)]
                if specials or re.search("证据册|证据汇编", component):
                    break
    if not _locked(item, "stages", "stage") and len(stages) <= 1:
        if reference:
            stages = ["另案参考"]
        elif folders and folders[0] in ("一审", "二审", "再审", "执行", "仲裁"):
            stages = [folders[0]]
        elif folders and folders[0] in ("工作联系函", "#委托合同及授权"):
            stages = ["全案事务"]
    return dict(kinds=kinds, specials=specials, stages=stages)


_SHORT = re.compile(r"(?:^|[_\s-])(\d{2})(\d{2})(?=$|[_（( -]|更新|财务|律师|修订|初稿|定稿|修改|终稿)")


def _dates(item, ctx, parts, reference):
    name = parts[-1]
    named_dates = [date_of(m[0]) for m in DATE.finditer(name)]
    clues = set(parts)
    original_dates = set()
    for source in ctx["sources"].get(item.get("id"), ()):
        path = PurePosixPath(source)
        clues.update(path.parts[:-1])
        clues.add(path.stem)
        original_dates.update(date_of(m[0]) for m in DATE.finditer(path.stem))
    events = []
    for event in item["events"]:
        field = {"收件": "received", "提交": "submitted"}.get(event["label"].split(" · ")[0])
        if (field and event.get("estimated") and field not in item.get("confirmed_fields", ())
                and item.get("analyzed_dates", {}).get(field) != event["date"]):
            if not any(
                date_of(m[0]) == event["date"] and dated_action(p, m) == field
                for p in clues for m in DATE.finditer(p)
            ):
                continue
        if event["label"] == "材料标注日期":
            # Recheck local filename estimates saved by earlier classifiers.
            if (event.get("estimated") and item.get("basis", "local") == "local"
                    and event["date"] not in named_dates and event["date"] not in original_dates):
                continue
            event = dict(event, marker=True)
        events.append(event)

    def add(day, label, estimated=False):
        if day and not any(e["date"] == day for e in events):
            events.append(dict(date=day, label=label, estimated=estimated, marker=True))

    if not reference and re.search(r"传票|开庭通知", name):
        # A full date in the notice must not match a different year's hearing.
        for day in named_dates:
            if day in ctx["hearings"]:
                add(day, "开庭安排 · 与本案日程相符")
        match = re.search(r"(?<!\d)(\d{1,2})[-月.](\d{1,2})(?!\d)", DATE.sub(" ", name))
        if match:
            days = [d for d in ctx["hearings"] if d[5:] == "%02d-%02d" % tuple(map(int, match.groups()))]
            if len(days) == 1:
                add(days[0], "开庭安排 · 与本案日程相符")
    for day in named_dates:
        add(day, "文件名标注日期")
    years = {d[:4] for part in parts[:-1] if (d := date_of(part))} or ctx["years"]
    if not reference and len(years) == 1 and not named_dates:
        for m in _SHORT.finditer(name):
            try:
                day = dt.date(int(next(iter(years))), int(m[1]), int(m[2]))
            except ValueError:
                continue
            add(day.isoformat(), "文件名月日 · 年份取自目录", True)
    archived = ctx["archive"].get((item["source"], item.get("source_version", item["version"])[2]), ())
    if len(archived) == 1:
        day, label = next(iter(archived))
        if not any(e["date"] == day and not e.get("marker") for e in events):
            events = [e for e in events if e["date"] != day]
            add(day, label + " · 本案记录")
    return sorted(events, key=lambda e: e["date"] or "9999-99-99")


def project(item, ctx):
    path = PurePosixPath(item["path"])
    parts = [*path.parts[:-1], path.stem]
    reference = any(re.search(r"另案参考|另案.{0,8}仅供参考", p) for p in parts)
    links, reason = _links(item, ctx, parts, reference)
    return dict(
        **_classify(item, parts, reference),
        links=links,
        link_reason=reason,
        events=_dates(item, ctx, parts, reference),
    )
