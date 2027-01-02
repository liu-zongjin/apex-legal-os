"""Evidence belongs to its original packet even if each record shows a different day."""

from pathlib import Path

import pytest

from backend import folder_organizer_plan as plan
from tests import test_folder_organizer as workflow
from tests.test_organizer_classification import draft


@pytest.mark.parametrize("style", ["event", "date"])
def test_chat_packet_stays_together_without_a_receipt_date(tmp_path, style):
    paths = [
        f"投诉证据材料/#微信对话记录/{name}"
        for name in ["20240101.pdf", "20240102 (1).png", "20240102 (2).png", "2024年3月1日.jpg", "002.jpg"]
    ]
    data = draft(tmp_path, paths, strategy="time", date_style=style)
    for f in data["files"]:
        assert f["action"] == "move"
        assert f["dst"] == "一审/" + f["src"]
        assert not f["received"] and not f["submitted"]
        assert f["kind"] == "证据" and f["bundle"] == "投诉证据材料"
    assert data["files"][0]["events"] == [dict(date="2024-01-01", label="材料标注日期", estimated=True)]
    assert not data["files"][-1]["events"]
    assert not plan.needs_content(data, data["files"][0], dict(kind="证据", stage="一审"))
    data.update(strategy="party")
    plan.render(data)
    assert all(f["action"] == "review" and f["dst"] == f["src"] for f in data["files"])


@pytest.mark.parametrize(
    "strategy, expected",
    [
        ("time", "一审/20260301 补充证据/甲区/微信聊天截图/"),
        ("party", "一审/对方当事人材料/20260228 补充证据/甲区/微信聊天截图/"),
        ("kind", "证据/一审证据/补充证据/甲区/微信聊天截图/"),
    ],
)
def test_use_the_batch_date_and_respect_explicit_dates(tmp_path, strategy, expected):
    prefix = "20260301收件/20260228对方提交/补充证据/甲区/微信聊天截图/"
    paths = [prefix + "20250101.png", prefix + "20250111.pdf"]
    data = draft(tmp_path, paths, strategy=strategy, date_style="event")
    for f in data["files"]:
        assert f["received"] == "2026-03-01" and f["submitted"] == "2026-02-28"
        assert f["dst"] == expected + Path(f["src"]).name
    if strategy == "time":
        data.update(date_style="date")
        plan.render(data)
        assert data["files"][0]["dst"] == "一审/20260301/补充证据/甲区/微信聊天截图/20250101.png"


def test_keep_themed_subfolders_and_extension_without_duplicate_nesting(tmp_path):
    paths = [
        "东区/微信截图/20240203/20240203.png",
        "西区/微信截图/20240203/20240203.png",
        "20260305补充证据/第一册/甲区/图纸/照片/现场照片/20240405.jpg",
        "20260305起诉材料/证据/20240101.pdf",
        "20260305起诉材料/民事起诉状.docx",
        "20260305起诉材料/首款转账回单.pdf",
        "20260305起诉材料/现场照片.jpg",
    ]
    data = draft(tmp_path, paths, strategy="time")
    assert [f["dst"] for f in data["files"]] == [
        "一审/东区/微信截图/20240203.png",
        "一审/西区/微信截图/20240203.png",
        "一审/20260305 补充证据/第一册/甲区/图纸/照片/现场照片/20240405.jpg",
        "一审/20260305 证据/20240101.pdf",
        "一审/20260305 起诉材料/民事起诉状.docx",
        "一审/20260305 证据/首款转账回单.pdf",
        "一审/20260305 证据/现场照片.jpg",
    ]
    assert all(not f["issue"] for f in data["files"])
    repeat = draft(tmp_path, [f["dst"] for f in data["files"]], strategy="time")
    assert all(f["action"] == "stay" for f in repeat["files"])


def test_chat_titles_can_supply_missing_packet_name(tmp_path):
    paths = [
        "20250302微信聊天记录.png",
        "20250303微信聊天记录.png",
        "对话附件/20250304微信聊天记录.pdf",
        "20250601收件/20250305微信聊天记录.jpg",
    ]
    data = draft(tmp_path, paths, strategy="time", date_style="event")
    assert [f["dst"] for f in data["files"]] == [
        "一审/微信聊天记录/20250302微信聊天记录.png",
        "一审/微信聊天记录/20250303微信聊天记录.png",
        "一审/对话附件/微信聊天记录/20250304微信聊天记录.pdf",
        "一审/20250601 微信聊天记录/20250305微信聊天记录.jpg",
    ]
    assert not any(f["received"] for f in data["files"][:-1])
    assert data["files"][-1]["received"] == "2025-06-01"


def test_ai_cannot_fragment_chat_packet_by_guessing_receipt_or_subtopic(tmp_path):
    paths = [f"原告/电子证据/聊天记录/2025010{i}.pdf" for i in range(1, 4)]
    d = draft(tmp_path, paths, strategy="time")
    rows = [
        dict(
            id=f["id"],
            stage="一审",
            kind="微信聊天记录",
            party="原告",
            received=f"2025-01-0{i}",
            submitted=f"2025-01-0{i}",
            reason="聊天截图显示日期",
            estimated=True,
            reading="部分正文",
            group=f"对话{i}",
            folders=[f"第{i}天", f"2025010{i}"],
        )
        for i, f in enumerate(d["files"], start=1)
    ]
    plan.apply_result(d, dict(business="court", recommendation="time", items=rows))
    for f in d["files"]:
        assert not f["received"] and not f["submitted"]
        assert f["action"] == "move"
        assert f["dst"] == "一审/电子证据/聊天记录/" + Path(f["src"]).name
        assert f["events"][0]["label"] == "材料标注日期"
    d.update(strategy="party")
    plan.render(d)
    assert all(f["dst"].startswith("一审/原告/电子证据/聊天记录/") for f in d["files"])
    d.update(strategy="kind", evidence="party")
    plan.render(d)
    assert all(f["dst"].startswith("证据/原告/电子证据/聊天记录/") for f in d["files"])
    d.update(mode="refine")
    plan.apply_result(
        d,
        dict(
            business="court",
            recommendation="kind",
            items=[dict(id=f["id"], kind="证据", stage="一审") for f in d["files"]],
        ),
    )
    assert all(f["dst"].startswith("证据/原告/电子证据/聊天记录/") for f in d["files"])


def test_media_labels_are_not_enough_to_reclassify_an_authorization_or_pleading(tmp_path):
    d = draft(
        tmp_path,
        ["#委托合同及授权/付款凭证/授权委托书.pdf", "现场照片/原告答辩状.pdf"],
        strategy="kind",
    )
    authority, pleading = d["files"]
    assert authority["special"] == "委托" and authority["dst"].startswith("#委托合同及授权/")
    assert pleading["kind"] == "法律文书" and pleading["dst"].startswith("法律文书/")


def test_conflicting_dates_real_receipts_and_user_overrides(tmp_path):
    paths = [
        "20261130收件/20261201收件/微信截图/20240101.png",
        "微信截图/20240102.png",
        "微信截图/20240103.png",
        "微信截图/20240104.png",
    ]
    d = draft(tmp_path, paths, strategy="time")
    conflict, item, manual, keep = d["files"]
    workflow.service.edit_file(manual, dict(override="另存/手工分类.png"))
    workflow.service.edit_file(keep, dict(keep=True))
    workflow.service.edit_file(conflict, dict(keep=True))
    plan.apply_result(
        d,
        dict(
            business="court",
            recommendation="time",
            items=[
                dict(
                    id=item["id"],
                    stage="一审",
                    kind="证据",
                    received="2024-01-02",
                    reason="接收回执注明当天签收",
                    estimated=False,
                    reading="部分正文",
                )
            ],
        ),
    )
    workflow.service.edit_file(conflict, dict(keep=False))
    plan.render(d)
    assert conflict["action"] == "review" and conflict["src"] == conflict["dst"]
    assert item["dst"] == "一审/20240102 微信截图/20240102.png"
    assert manual["dst"] == "另存/手工分类.png"
    assert keep["action"] == "keep" and keep["dst"] == keep["src"]


def test_dated_delivery_uses_a_subject_only_in_event_style(tmp_path):
    filenames = ["20260101传票.pdf", "20260101举证通知书.pdf"]
    data = draft(tmp_path, ["#Stella短信电子送达/" + n for n in filenames], strategy="time", date_style="event")
    for f, name in zip(data["files"], filenames):
        assert f["dst"] == "一审/20260101 电子送达/" + name
    data["date_style"] = "date"
    plan.render(data)
    assert all(f["dst"] == "一审/20260101/" + name for f, name in zip(data["files"], filenames))


def test_dates_inside_numbered_images_do_not_replace_the_packet_date(tmp_path):
    data = draft(tmp_path, ["20261130补充证据/微信聊天记录/01.png", "20261130补充证据/微信聊天记录/02.png"],
                 strategy="time", date_style="event")
    items = [
        dict(id=f["id"], stage="一审", kind="证据", received=f"2024-01-0{i}", submitted="",
             reason="图中聊天时间", estimated=False, reading="部分正文")
        for i, f in enumerate(data["files"], 1)
    ]
    plan.apply_result(data, dict(business="court", recommendation="time", items=items))
    assert {f["received"] for f in data["files"]} == {"2026-11-30"}
    assert all(f["estimated"] for f in data["files"])
    assert {str(Path(f["dst"]).parent) for f in data["files"]} == {"一审/20261130 补充证据/微信聊天记录"}


@pytest.mark.parametrize(
    "reason, accept_received, accept_submitted",
    [
        ("聊天截图2024-01-02，不能认定为提交日期", False, False),
        ("未于2024-01-02签收，无收件或提交凭证", False, False),
        ("2024-01-02提交未成功", False, False),
        ("原告提交的微信聊天截图，日期为2024-01-02", False, False),
        ("回执注明提交日期为2024-01-03", False, False),
        ("提交2024-01-02的聊天记录", False, False),
        ("提交日期为2024-01-02？", False, False),
        ("聊天中2024-01-02收到货款", False, False),
        ("回执注明2024年1月2日法院签收，未见提交时间", True, False),
        ("原告于20240102向法院提交材料，但无法确定收件日", False, True),
        ("提交日期：2024.1.2，法院收件日期：2024.1.3", False, True),
    ],
)
def test_bundle_requires_an_affirmative_date_for_each_action(tmp_path, reason, accept_received, accept_submitted):
    data = draft(tmp_path, ["20261130补充证据/聊天记录/20240102.png"], strategy="time")
    f = data["files"][0]
    prior = f["received"], f["submitted"]
    date = "2024-01-02"
    row = dict(
        id=f["id"], stage="一审", kind="证据", reading="部分调阅", estimated=False,
        received=date, submitted=date, reason=reason,
    )
    plan.apply_result(data, dict(business="court", recommendation="time", items=[row]))
    assert f["received"] == (date if accept_received else prior[0])
    assert f["submitted"] == (date if accept_submitted else prior[1])
    assert f["dst"].startswith("一审/20240102 " if accept_received else "一审/20261130 ")


def test_packet_move_timeline_repeat_and_undo():
    case = workflow.FolderOrganizer()
    case.setUp()
    try:
        files = [case.add(f"投诉证据材料/#微信对话记录/{day}.txt", str(day)) for day in (20240501, 20240502)]
        d = case.post("scan", all=True, rules={"time": 10})
        done = case.execute(d)
        view = case.views()["items"]
        assert len({Path(row["path"]).parent for row in view}) == 1
        assert {e["date"] for row in view for e in row["events"]} == {"2024-05-01", "2024-05-02"}
        assert all(e["label"] == "材料标注日期" for row in view for e in row["events"])
        repeat = case.post("scan", all=True, rules={"time": 10})
        assert all(f["action"] == "stay" for f in repeat["files"])
        case.finish(case.post("history", done, action="undo", confirmed=True), "undone")
        assert all(p.read_text() == p.stem for p in files)
    finally:
        case.doCleanups()
