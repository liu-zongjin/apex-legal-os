"""Anonymous role, procedure, hierarchy and confirmation regressions."""

from pathlib import Path

import pytest

from backend import folder_organizer_plan as plan
from backend import folder_organizer_store as store
from tests import test_folder_organizer as workflow


def draft(root, paths, **options):
    files = [dict(id=str(i), src=path, supported=True) for i, path in enumerate(paths)]
    dirs = {
        p.as_posix() for path in paths for p in Path(path).parents if p != Path(".")
    }
    d = dict(
        files=files,
        context=dict(current_stage="一审"),
        all=True,
        dirs=sorted(dirs),
        names=store.ca._applied_folder_names("{}"),
        copy=None,
        root=str(root),
        mode="smart",
    )
    plan.initialize(d, store.patterns(d["dirs"]))
    d.update(options)
    plan.render(d)
    return d


@pytest.mark.parametrize("strategy", plan.STRATEGIES)
@pytest.mark.parametrize("style", ["event", "date"])
def test_mixed_packs_all_dimensions(tmp_path, strategy, style):
    paths = [
        "20260102起诉材料/4.原告财产保全申请书及被申请人财产线索.pdf",
        "20260102起诉材料/授权委托材料.pdf",
        "20260102起诉材料/所函123号.pdf",
        "20260102起诉材料/民事委托代理合同（草稿）.docx",
        "20260102起诉材料/委托鉴定申请书.pdf",
        "#委托合同及授权/民事委托代理合同（签字版）.pdf",
        "#委托合同及授权/咨询服务协议.pdf",
        "#委托合同及授权/授权委托书.pdf",
        "20260201追加被告申请书/追加被告暨增加诉讼请求申请书.pdf",
        "20260201追加被告申请书/某单位合伙人信息.pdf",
        "20260201追加被告申请书/原告提交的追加被告申请书.pdf",
        "20260205被告提交对原告证据的质证意见.pdf",
        "20260207原告证据3 原告与被告通话录音.pdf",
        "20260301补充证据/证据册（简版）/民事委托代理合同.pdf",
        "20260301补充证据/证据册（简版）/另案上诉状.pdf",
        "20260301补充证据/证据册（简版）/02.png",
        "20260304我方提交房屋现状照片.pdf",
    ]
    d = draft(tmp_path, paths, strategy=strategy, date_style=style)
    fs = d["files"]
    for f in fs[:8]:
        assert all(
            word not in f["dst"] for word in ("起诉材料", "其他材料", "证据", "待核")
        )
    assert fs[0]["dst"].startswith("#保全材料/20260102")
    assert all(f["dst"].startswith("#委托合同及授权/") for f in fs[1:4])
    assert fs[4]["dst"].startswith("#鉴定程序/20260102")
    assert all(f["action"] == "stay" for f in fs[5:8])
    assert all(f["party"] == "来源待核" for f in fs[8:10])
    assert [f["party"] for f in fs[10:13]] == ["原告", "被告", "原告"]
    assert fs[11]["kind"] == "法律文书"
    assert all(f["kind"] == "证据" and not f["special"] for f in fs[13:17])
    if strategy == "party":
        assert all(f["action"] == "review" for f in fs[8:10])
        assert fs[10]["dst"].startswith("一审/原告/")
        assert fs[11]["dst"].startswith("一审/被告/")
    for f in fs:
        if f["action"] == "review":
            assert f["src"] == f["dst"] and f["review"]
        elif f["action"] == "move":
            assert not any(t in f["dst"] for t in ("其他材料", "待核", "来源不明"))


@pytest.mark.parametrize(
    "stage,title,attachment,expected",
    [
        ("申请撤销仲裁裁决", "", "仲裁裁决书.pdf", "court"),
        ("仲裁", "争议仲裁", "原诉讼判决书.pdf", "arbitration"),
        ("一审", "普通纠纷", "补充证据/仲裁申请书.pdf", "court"),
        ("", "专项尽职调查", "一审判决书.pdf", "nonlitigation"),
        ("", "常年法律顾问", "仲裁庭通知书.pdf", "nonlitigation"),
        ("", "合同审查", "仲裁条款.txt", "nonlitigation"),
        ("", "", "仲裁申请书.pdf", "arbitration"),
    ],
)
def test_case_over_attachment(stage, title, attachment, expected):
    assert (
        plan.business(dict(title=title, current_stage=stage), attachment)[0] == expected
    )


def test_conflicting_dates_and_neutral_fallback(tmp_path):
    paths = [
        "20261201收件/20261120对方提交/20180401合同.pdf",
        "20261201收件/20261130收件/扫描件.pdf",
        "申请书/文件.pdf",
        "参考判例/仲裁裁决书.pdf",
        "其他文件/废弃文件/曾用起诉状.pdf",
        "20261331/扫描件.pdf",
    ]
    d = draft(tmp_path, paths, strategy="time")
    a, b, c, ref, old, invalid = d["files"]
    assert (a["received"], a["submitted"]) == ("2026-12-01", "2026-11-20")
    assert a["dst"].startswith("一审/20261201")
    assert b["date_conflict"] and not b["received"]
    assert all(f["action"] == "review" and f in plan.inputs(d) for f in (b, c, invalid))
    assert all(f["action"] == "keep" and f not in plan.inputs(d) for f in (ref, old))
    d.update(strategy="party")
    plan.render(d)
    assert a["dst"].startswith("一审/对方当事人材料/20261120")
    assert d["business"] == "court"


def test_month_only_never_becomes_a_day_or_a_filing(tmp_path):
    paths = ["2026年11月报表.pdf", "2026-12款项汇总.pdf", "202611收件/材料.pdf",
             "2026.11月-2026.12月报表.pdf", "20260229收件/通知.pdf"]
    for f in draft(tmp_path, paths, strategy="time")["files"]:
        assert not f["received"] and not f["submitted"] and not f["events"]
    for name in ("20260102收件", "2026年1月2日收件", "2026-1-2收件", "2026.01.02收件", "2026/1/2"):
        assert plan.date_of(name) == "2026-01-02"


def test_unfinished_actions_are_not_filing_events(tmp_path):
    reports = ["未收到20261117", "拟于20261201提交", "预计20261010收件", "20261118提交截止",
               "不提交20261219", "20261219待提交", "提交期限20261230"]
    for f in draft(tmp_path, [name + ".pdf" for name in reports])["files"]:
        assert not f["received"] and not f["submitted"]
    filed = draft(tmp_path, ["20261220申请人提交/证据.pdf", "已收到20261228/补充证据.pdf"])["files"]
    assert filed[0]["submitted"] == "2026-12-20"
    assert filed[1]["received"] == "2026-12-28"


def test_same_packet_register_needs_a_stable_title_and_number():
    from backend.folder_organizer_filing import FilingRegister

    table = FilingRegister()
    listing = {"src": "补充证据/清单甲.docx"}
    content = "证据清单\n提交人：甲公司（原告）\n4\t甲乙往来通话文字稿（2024年1月1日）\t证明内容\n提交人：\t提交时间："
    table.add(listing, content)
    path = Path("补充证据/转写件/4.甲乙往来通话文字稿.pdf")
    assert table.match(path) == ("原告", "甲公司")
    assert table.match(Path("其他批次/4.甲乙往来通话文字稿.pdf")) == ("", "")
    assert table.match(path.with_name("5.甲乙往来通话文字稿.pdf")) == ("", "")
    assert table.match(path.with_name("4.另外一份通话文字稿.pdf")) == ("", "")
    table.add(listing, content.replace("甲公司（原告）", "乙公司（被告）"))
    assert table.match(path) == ("", "")
    table.add({"src": "清单.docx"}, content)
    assert table.match(Path("投诉证据材料/4.甲乙往来通话文字稿.pdf")) == ("", "")


def test_filing_signatures_and_refinement_do_not_invent_a_submitter(tmp_path):
    from backend.folder_organizer_filing import FilingRegister

    d = draft(
        tmp_path,
        ["缴费凭证.png", "补充证据/截图.png", "测绘表.xlsx"],
        strategy="party",
        strategy_locked=True,
    )
    table = FilingRegister()
    rows = []
    for f, text in zip(
        d["files"],
        [
            "电子缴款书\n执收单位名称:某区人民法院\n付款人：乙公司",
            "提交人：甲公司（原告）\n甲乙聊天截图",
            "不是提交人本人，权利人乙公司",
        ],
    ):
        row = dict(
            id=f["id"], reading="部分正文", stage="一审", kind="证据", party="被告"
        )
        table.verify(f, row, text)
        rows.append(row)
    plan.apply_result(d, dict(business="court", recommendation="party", items=rows))
    payment, conflict, unknown = d["files"]
    assert payment["party"] == "某区人民法院"
    assert conflict["action"] == unknown["action"] == "review"
    unknown.update(stage="阶段待核")
    d.update(mode="refine", instruction="改成按日期")
    rows[-1].update(party="原告", stage="二审", reading="仅调整结构")
    plan.apply_result(d, dict(business="court", recommendation="party", items=rows))
    assert (
        not unknown["party"]
        and unknown["stage"] == "阶段待核"
        and unknown["dst"] == unknown["src"]
    )


def test_content_anchors_keep_historical_appeals_and_unsupported_actors_out(tmp_path):
    from backend.folder_organizer_filing import FilingRegister

    d = draft(
        tmp_path,
        [
            "民事上诉状.docx",
            "证据册/另案民事上诉状.docx",
            "补充证据/测绘成果报告.pdf",
            "补充证据/聊天记录/006.png",
            "原告提交的微信截图.png",
            "一审证据/证据清单.docx",
        ],
        strategy="party",
        strategy_locked=True,
    )
    table = FilingRegister()
    header = "民 事 上 诉 状\n上诉人（原审原告）：甲公司\n被上诉人：乙公司"
    rows = []
    for f, party, text in zip(
        d["files"],
        ["原告", "原告", "被告", "被告", "原告", "甲公司"],
        [
            header,
            header,
            "权利人是被告",
            "对话双方原告与被告",
            "双方微信截图",
            "原告：甲公司\n被告：乙公司\n证据清单\n提交人：甲公司",
        ],
    ):
        row = dict(
            id=f["id"], reading="部分正文", stage="一审", kind=f["kind"], party=party
        )
        table.verify(f, row, text, "甲公司与乙公司纠纷")
        rows.append(row)
    plan.apply_result(d, dict(business="court", recommendation="party", items=rows))
    appeal, old, report, image, labeled, listing = d["files"]
    assert appeal["dst"].startswith("二审/上诉人甲公司/")
    assert (
        old["kind"] == "证据" and old["stage"] == "一审" and old["action"] == "review"
    )
    assert all(
        f["action"] == "review" and f["dst"] == f["src"] and not f["party"]
        for f in [report, image]
    )
    assert labeled["party"] == "原告"
    assert listing["party"] == "原告甲公司"


def test_ai_role_aliases_preserve_distinct_parties_and_manual_labels(tmp_path):
    d = draft(
        tmp_path,
        ["普通材料%d.pdf" % n for n in range(6)],
        strategy="party",
        strategy_locked=True,
    )
    rows = [
        dict(
            id=str(i),
            reading="已读正文",
            stage="一审审理",
            kind="证据",
            party=party,
            special="补充证据",
        )
        for i, party in enumerate(
            [
                "被告甲公司",
                "甲公司（被告）",
                "乙公司（被告）",
                "原告",
                "推测是被告",
                "无法判定",
            ]
        )
    ]
    d["files"][3]["manual_labels"] = {"party": "我方"}
    plan.apply_result(d, dict(business="court", recommendation="party", items=rows))
    a, b, c, manual, guess, missing = d["files"]
    assert all(f["dst"].startswith("一审/被告甲公司/") for f in [a, b])
    assert c["dst"].startswith("一审/被告乙公司/") and manual["party"] == "我方"
    assert guess["action"] == missing["action"] == "review"


def test_ai_cannot_reverse_roles_or_reintroduce_mixed_specials(tmp_path):
    d = draft(
        tmp_path,
        [
            "追加被告申请书/附件.txt",
            "起诉材料/委托代理合同.pdf",
            "起诉材料/财产保全申请书.pdf",
            "我方提交的起诉状.pdf",
            "普通材料.pdf",
        ],
        strategy="party",
        strategy_locked=True,
    )
    rows = [
        dict(id=str(i), kind="法律文书", stage="一审", reading="已读正文", **values)
        for i, values in enumerate(
            [
                dict(party="被告"),
                dict(special="委托", folders=["起诉材料"]),
                dict(special="保全材料", group="起诉材料"),
                dict(party="对方"),
                dict(party="原告", reason="落款及提交记录"),
            ]
        )
    ]
    plan.apply_result(d, dict(business="court", recommendation="kind", items=rows))
    assert all(
        f["action"] == "review" and f["src"] == f["dst"] for f in d["files"][:-1]
    )
    assert d["files"][3]["party"] == "我方"
    assert d["files"][-1]["dst"].startswith("一审/原告/")


def test_refinement_does_not_erase_dates_ownership_and_topics(tmp_path):
    d = draft(tmp_path, ["文件.txt"], mode="refine")
    f = d["files"][0]
    f.update(
        events=[dict(date="2026-01-01", label="转交", estimated=False)],
        folders=["甲标段"],
        submitted="2026-02-01",
        estimated=True,
        submitted_estimated=True,
        party="我方",
    )
    workflow.service.edit_file(f, dict(received="2026-02-02", party="原告"))
    plan.apply_result(
        d,
        dict(
            business="court",
            recommendation="time",
            items=[
                dict(
                    id=f["id"],
                    stage="一审",
                    kind="证据",
                    party="对方",
                    received="",
                    estimated=True,
                )
            ],
        ),
    )
    assert f["events"][0]["label"] == "转交" and f["folders"] == ["甲标段"]
    assert (
        f["received"] == "2026-02-02"
        and not f["received_estimated"]
        and f["submitted_estimated"]
    )
    assert f["party"] == "原告" and f["submitted"] == "2026-02-01"


def test_old_preview_cannot_apply_and_review_never_moves():
    case = workflow.FolderOrganizer()
    case.setUp()
    try:
        src = case.add("追加被告申请书/附件.txt")
        manual = case.add("同批材料.txt")
        auth = case.add("起诉材料/授权委托书.txt")
        d = case.post("scan", all=True)
        key = next(f["id"] for f in d["files"] if f["src"] == manual.name)
        d = case.post(
            "revise",
            d,
            options={"strategy": "party"},
            ids=[key],
            fields={"override": "手工/同批材料.txt"},
        )
        with case.db() as c:
            saved = store.load(c, 1, d["id"])
            saved.pop("classification_version")
            for f in saved["files"]:
                if f["id"] != key:
                    f.update(action="move", dst="被告/" + Path(f["src"]).name)
            store.save(c, saved)
        old = case.client.get(
            workflow.BASE + "draft", params={"draft_id": d["id"]}
        ).json()
        assert old["outdated"]
        case.post("execute", old, confirmed=True, expected=409)
        case.post("revise", old, restore=True, expected=409)
        case.post(
            "analyze", old, approved=True, agent="codex", mode="smart", expected=409
        )
        current = case.post("revise", old, reclassify=True)
        assert not current["outdated"] and not current["can_restore"]
        assert all(f["dst"].split("/")[0] != "被告" for f in current["files"])
        done = case.execute(current)
        assert src.is_file() and not auth.exists() and not manual.exists()
        assert (case.root / "手工/同批材料.txt").is_file()
        assert len(case.views()["items"]) == 2 and all(
            i["path"] != "追加被告申请书/附件.txt" for i in case.views()["items"]
        )
        case.finish(case.post("history", done, action="undo", confirmed=True), "undone")
        assert src.is_file() and auth.is_file() and manual.is_file()
    finally:
        case.doCleanups()


def test_multistage_duplicate_names_and_special_exhibits(tmp_path):
    d = draft(
        tmp_path,
        [
            "一审/20260115/提纲.txt",
            "二审/20261102/提纲.txt",
            "20260301收件/扫描件.pdf",
            "一审/20260501上诉状.pdf",
            "#鉴定程序/20260401送鉴/补充证据/编号1.pdf",
            "二审/证据/另案一审判决书.pdf",
        ],
        strategy="time",
    )
    first, second, unknown, appeal, exhibit, prior_judgment = d["files"]
    assert first["stage"] == "一审" and second["stage"] == "二审"
    assert all(
        f["action"] == "review" and f["stage"] == "阶段待核" for f in (unknown, appeal)
    )
    assert exhibit["special"] == "鉴定程序" and exhibit["dst"].startswith("#鉴定程序/")
    assert prior_judgment["stage"] == "二审" and prior_judgment["kind"] == "证据"
    assert plan.needs_content(
        d, unknown, dict(kind="证据", stage="一审", received="2026-03-01")
    )
    assert not plan.needs_content(
        d,
        first,
        dict(kind="提纲", stage="一审", received="2026-01-15", reason="明确目录"),
    )


@pytest.mark.parametrize(
    "reading",
    [
        "未调阅",
        "扫描页未读，需图像模型或授权 OCR",
        "读取失败，需核对",
        "仅看名称",
        "未提取到可用正文",
    ],
)
def test_untouched_content_is_not_authority_for_invented_role_or_date(
    tmp_path, reading
):
    d = draft(tmp_path, ["附件.pdf"], strategy="party", strategy_locked=True)
    plan.apply_result(
        d,
        dict(
            business="court",
            recommendation="party",
            items=[
                dict(
                    id="0",
                    stage="一审",
                    party="被告",
                    kind="证据",
                    reading=reading,
                    submitted="2026-01-01",
                    estimated=False,
                )
            ],
        ),
    )
    f = d["files"][0]
    assert f["action"] == "review" and f["dst"] == f["src"]
    assert f["party"] != "被告" and not f["submitted"]


def test_stable_placement_for_an_incremental_item(tmp_path):
    d = draft(
        tmp_path,
        ["20261230收件我方提交付款凭证1.pdf"],
        strategy="time",
        date_style="date",
    )
    d["dirs"] = [
        "一审/20261230/证据",
        "一审/20261230/证据/我方",
        "一审/20261230/证据/我方/付款凭证",
    ]
    plan.render(d)
    assert d["files"][0]["dst"].startswith("一审/20261230/证据/我方/付款凭证/")


def test_signed_preservation_packet_and_undated_envelope(tmp_path):
    data = draft(tmp_path, [
        "起诉材料/1.原告财产保全申请书及被申请人财产线索.pdf",
        "起诉材料/起诉状邮寄记录.jpg",
        "一审/材料快递单.png",
    ], strategy="party")
    rows = [
        dict(id=f["id"], stage="一审", party="原告", reading="部分调阅", kind="邮寄凭证",
             reason="封套无邮戳，按诉状日期估计提交", submitted="2026-02-01", estimated=True)
        for f in data["files"]
    ]
    rows[0].update(kind="保全申请", special="保全材料", reason="首页原告为申请人并签章", submitted="")
    rows[2].update(reason="快递单显示2026年2月1日寄出", estimated=False)
    plan.apply_result(data, dict(items=rows, business="court", recommendation="party"))
    a, b, c = data["files"]
    assert a["action"] == "move" and a["party"] == "原告" and a["dst"].lstrip("#").startswith("保全材料/")
    assert not b["submitted"] and c["submitted"] == "2026-02-01"
    from backend.folder_organizer_party import infer_party, party_conflict
    assert infer_party(a["src"])[0] == "来源待核"
    assert party_conflict(a["src"], "被申请人")
    assert party_conflict("针对原告财产保全申请书及被申请人财产线索.pdf", "原告")


def test_preservation_policy_does_not_inherit_earlier_filing_folder_date(tmp_path):
    data = draft(tmp_path, [
        "20250106起诉材料/保函材料.pdf", "20250106起诉材料/保险保单.pdf",
        "20250106起诉材料/保证保险.pdf",
    ], strategy="party")
    a, b, c = data["files"]
    assert a["received"] == "2025-01-06" and a["estimated"]
    c["manual_labels"] = {"received": "2026-02-02"}
    rows = [dict(id=f["id"], stage="一审", kind="保全保函", special="保全", reading="部分调阅",
                 party="保险公司", reason="保函出具日为次年 1 月 27 日，未见收件记录")
            for f in data["files"]]
    rows[1].update(received="2026-02-01", reason="回执显示当日收到保单")
    plan.apply_result(data, dict(items=rows, business="court", recommendation="party"))
    assert not a["received"] and "20250106" not in a["dst"] and "保全" in a["dst"]
    assert b["received"] == "2026-02-01" and c["received"] == "2026-02-02"


def test_same_procedure_keeps_opposing_sources_separate_in_party_view(tmp_path):
    data = draft(tmp_path, [
        "一审/被告提交管辖权异议申请书.pdf", "一审/原告提交答辩状.pdf"
    ], strategy="party")
    rows = [dict(id=f["id"], party=f["party"], stage="一审", kind="法律文书",
                 special="管辖权异议", reason="首页提交人", reading="部分调阅")
            for f in data["files"]]
    plan.apply_result(data, dict(items=rows, business="court", recommendation="party"))
    a, b = data["files"]
    assert "/被告/" in a["dst"] and "/原告/" in b["dst"]
    data["strategy"] = "time"
    plan.render(data)
    assert "/被告/" not in a["dst"] and "/原告/" not in b["dst"]
