"""No real cases, network, service settings or filesystem changes outside the fixture."""

from random import Random

import fitz
import pytest
from fastapi import HTTPException
from PIL import Image, ImageDraw, ImageOps

from backend import folder_organizer as organizer, folder_organizer_context as ctx
from backend import folder_organizer_plan as plan, folder_organizer_store as store
from tests.test_folder_organizer_images import _clipped_book, _pdf, _screen
from tests import test_organizer_preview, test_folder_organizer_native

case = test_organizer_preview.case
fixture = test_folder_organizer_native.fixture


def volume(case, path, picture, label="原告示例"):
    target = case.root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    with fitz.open() as doc:
        doc.new_page()
        page = doc.new_page()
        page.insert_image(fitz.Rect(30, 30, 300, 510), filename=str(picture))
        page.insert_text((20, 720), label + "证据册 第1页", fontname="china-s")
        doc.save(target, deflate=True)
    return target


def packet(case):
    picture = _screen(case.add("一审/补充证据/聊天截图.png"))
    book = volume(case, "一审/原告证据册.pdf", picture)
    other = _screen(case.add("一审/补充证据/另一份.png"), 30)
    return picture, book, other


def scan(case):
    d = case.post("scan", all=True)
    return case.post("revise", d, options={"strategy": "party", "business": "court"})


def selected(case):
    d = scan(case)
    with case.db() as c:
        return plan.inputs(store.load(c, 1, d["id"]))


def test_native_keeps_book_match_and_shares_approved_sources_across_batches(fixture):
    s = fixture
    parent = s.root / "一审/补充证据"
    parent.mkdir(parents=True)
    picture = _screen(parent / "聊天截图.png")
    volume(s, "一审/原告证据册.pdf", picture, "原告匿名")
    (s.root / "证据清单.txt").write_text("清单交叉核实", encoding="utf-8")
    s.parser.return_value = {"content": "清单交叉核实"}
    for i in range(25):
        (parent / f"附件{i}.txt").write_text("待核实", encoding="utf-8")
    d = s.post("scan", all=True)
    d = s.post(
        "revise",
        draft_id=d["id"],
        revision=d["revision"],
        options={"strategy": "party"},
    )
    s.analyze(mode="smart", draft=d, crosscheck=True)
    final = s.done()
    assert not final["error"]
    assert "本机对应页" in "".join(s.prompts)
    assert "已调阅的同案材料节选" in s.prompts[-1] and "清单交叉核实" in s.prompts[-1]
    assert "清单交叉核实" not in str(final)
    found = next(f for f in final["files"] if f["src"].endswith(picture.name))
    assert found["party"] == "原告" and found["book_match"]["pages"] == [2]
    assert found["reading"] == "仅看名称" and not found["review"]


def test_agent_links_to_only_the_matching_exhibit(case):
    picture, book, other = packet(case)
    original = [p.read_bytes() for p in (picture, book, other)]
    d = scan(case)
    waiting = case.post(
        "analyze", d, approved=True, agent="codex", mode="smart", crosscheck=True
    )
    assert "_crosscheck" not in waiting
    req = organizer.agent_request(case.db, 1, d["id"], waiting["revision"], "codex")
    assert "本案核对线索" in req["prompt"] and "本机对应页" in req["prompt"]
    rows = [
        dict(id=f["id"], kind="证据", stage="一审", party="对话人", reading="未调阅")
        for f in req["files"]
    ]
    organizer.agent_result(
        case.db,
        1,
        d["id"],
        waiting["revision"],
        "codex",
        dict(items=rows, recommendation="party", business="court"),
    )
    with case.db() as c:
        saved = store.load(c, 1, d["id"])
    assert "_crosscheck" not in saved
    by_name = {f["src"].split("/")[-1]: f for f in saved["files"]}
    found = by_name[picture.name]
    assert found["book_match"]["pages"] == [2]
    assert found["party"] == "原告" and not found["review"]
    assert found["reading"] == "未调阅" and "第2页" in found["reason"]
    assert "book_match" not in by_name[other.name] and by_name[other.name]["review"]
    revised = case.post("revise", saved, ids=[found["id"]], fields={"party": "被告"})
    assert not any(f.get("book_match") for f in revised["files"])
    assert [p.read_bytes() for p in (picture, book, other)] == original


@pytest.mark.parametrize("bad", ["", "gap", "edition", "folio", "missing_page", "duplicate", "two_items"])
def test_registration_requires_a_unique_edition_and_aligned_printed_pages(case, bad):
    picture = _screen(case.add("投诉证据材料/聊天截图.png"))
    root = case.root / "一审"
    root.mkdir()
    with fitz.open() as pdf:
        for n in (1, 2):
            page = pdf.new_page()
            if n == 2 or bad == "two_items":
                page.insert_image(fitz.Rect(30, 30, 300, 510), filename=str(picture))
            page.insert_text((20, 720), f"原告示例证据册 第{1 if bad == 'folio' else n}页", fontname="china-s")
        pdf.save(root / "原告证据册_0601.pdf")
    with fitz.open() as pdf:
        pdf.new_page().insert_text((10, 30), "提交人：示例公司（原告）", fontname="china-s")
        page = pdf.new_page()
        for x,y,label in [(45,50,"序号"), (395,50,"页码"), (53,110,"1"), (403,110,"1")]:
            page.insert_text((x,y), label, fontname="china-s")
        if bad != "missing_page":
            page.insert_text((53,160), "2")
            page.insert_text((403,160), "3" if bad == "gap" else "2")
        pdf.save(root / ("原告证据清单_0602.pdf" if bad == "edition" else "原告证据清单_0601.pdf"))
        if bad == "duplicate":
            pdf.save(root / "另一份证据清单_0601.pdf")
    files = selected(case)
    ids = {f["src"].split("/")[-1]: f["id"] for f in files}
    context = ctx.build(case.root, files, "示例公司诉工程公司", lambda: None)
    assert not context["links"]
    hint, = context["hints"][ids[picture.name]]
    if bad:
        assert "register" not in hint
        return
    assert hint["register"] == ids["原告证据清单_0601.pdf"]
    assert (hint["register_page"], hint["item_number"]) == (2, 2)
    d = scan(case)
    d.update(mode="smart", _crosscheck=context)
    manifest = {f["id"]: {"file_id": n} for n, f in enumerate(files, 1)}
    plan.prompt(d, files, manifest=manifest)
    exported, = manifest[ids[picture.name]]["仅图像对应，须另查提交依据"]
    assert exported["register_file_id"] == manifest[hint["register"]]["file_id"]
    assert "register_file_id" not in hint


def test_different_volumes_do_not_silently_lose_page_hints(case):
    picture, _, _ = packet(case)
    volume(case, "一审/被告证据册.pdf", picture, "被告工程")
    d = scan(case)
    with case.db() as conn:
        data = store.load(conn, 1, d["id"])
    data.update(mode="smart")
    files = plan.inputs(data)
    data["_crosscheck"] = ctx.build(case.root, files, "示例工程案", lambda: None)
    rows = [dict(id=f["id"], kind="证据", stage="一审", reading="未调阅") for f in files]
    plan.apply_result(data, dict(items=rows, recommendation="party", business="court"))
    item = next(f for f in files if f["src"].endswith(picture.name))
    hint = item["book_match"]
    assert not hint["confirmed"] and item["action"] == "review"
    assert {hint["book_party"], hint["alternatives"][0]["book_party"]} == {"原告", "被告"}


def test_no_implicit_processing_on_old_clients_refine_or_exclusions(case, monkeypatch):
    packet(case)
    d = scan(case)
    book = next(f for f in d["files"] if "证据册" in f["src"])
    d = case.post("revise", d, ids=[book["id"]], fields={"keep": True})
    monkeypatch.setattr(ctx, "_inspect", lambda *a: pytest.fail("excluded book read"))
    for options in (
        {},
        {"crosscheck": True},
        {"crosscheck": True, "mode": "refine", "instruction": "按阶段"},
    ):
        wait = case.post(
            "analyze",
            d,
            approved=True,
            agent="workbuddy",
            **{"mode": "smart", **options},
        )
        request = organizer.agent_request(
            case.db, 1, d["id"], wait["revision"], "workbuddy"
        )
        assert book["src"] not in request["prompt"]
        if options.get("mode") == "refine" or not options:
            assert "本案核对线索" not in request["prompt"]
        d = case.post("stop", wait)


@pytest.mark.parametrize("label", ["原告无关单位", "被告示例", "原告示例"])
def test_ambiguous_book_or_unrelated_owner_does_not_supply_a_party(case, label):
    picture, book, _ = packet(case)
    if label == "原告示例":
        volume(case, "一审/被告证据册.pdf", picture, "被告工程")
    else:
        volume(case, "一审/原告证据册.pdf", picture, label)
    assert not ctx.build(case.root, selected(case), "示例工程案", lambda: None)["links"]


def test_rotated_sheet_uses_the_displayed_footer(case):
    path = case.root / "原告证据册.pdf"
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_text(
            (400, 65), "原告示例证据册 第1页", fontname="china-s", rotate=180
        )
        page.set_rotation(180)
        page = doc.new_page()
        page.insert_text(
            (32, 540), "原告示例证据册 第2页", fontname="china-s", rotate=90
        )
        page.set_rotation(180)
        doc.save(path)
    assert ctx._volume(path, path.name, "示例工程案", {}, lambda: None)["pages"] == {
        1,
        2,
    }


@pytest.mark.parametrize("read,expected", [(True, "原告"), (False, None)])
def test_reused_historical_document_keeps_book_role_separate_from_submission(case, read, expected):
    picture, _, _ = packet(case)
    reused = case.add("投诉证据材料/历史诉状.png")
    reused.write_bytes(picture.read_bytes())
    d = scan(case)
    with case.db() as conn:
        data = store.load(conn, 1, d["id"])
    data.update(mode="smart")
    files = plan.inputs(data)
    data["_crosscheck"] = ctx.build(case.root, files, "示例工程案", lambda: None)
    rows = [
        dict(id=f["id"], party="原告", stage=f["stage"], kind="法律文书",
             reason="查原告证据清单第2项，同案历史诉状作为证据",
             reading="部分调阅" if read else "未调阅")
        for f in files
    ]
    plan.apply_result(data, dict(items=rows, recommendation="party", business="court"))
    item = next(f for f in files if f["src"].endswith(reused.name))
    assert item["book_match"]["book_party"] == "原告" and not item["book_match"]["confirmed"]
    if expected:
        assert item["kind"] == "证据" and item["party"] == expected and not item["review"]
    else:
        assert item["party"] != "原告" and item["action"] == "review"


def test_cropped_chat_is_a_partial_reference_never_a_filing_match(case):
    src = _screen(case.add("一审/补充证据/长图.png"))
    _clipped_book(case.root / "原告证据册.pdf", src, [(960, 320)])
    files = selected(case)
    ids = {f["src"].split("/")[-1]: f["id"] for f in files}
    result = ctx.build(case.root, files, "示例工程案", lambda: None)
    assert not result["links"]
    assert result["hints"][ids[src.name]] == [
        dict(
            book=ids["原告证据册.pdf"], title="原告证据册.pdf", pages=[1], partial=True
        )
    ]


def test_same_image_from_another_procedure_only_provides_a_page_hint(case):
    picture, book, _ = packet(case)
    copy = case.add("投诉证据材料/微信对话记录.png")
    copy.write_bytes(picture.read_bytes())
    files = selected(case)
    item = next(f for f in files if f["src"].endswith(copy.name))
    proof = ctx.build(case.root, files, "示例工程案", lambda: None)
    assert item["id"] not in proof["links"]
    assert proof["hints"][item["id"]][0]["pages"] == [2]
    assert proof["hints"][item["id"]][0]["book_party"] == "原告"


@pytest.mark.parametrize(
    "order", ["012", "021", "0012", "01", "0-12", "013", "crop", "short"]
)
def test_similar_scan_requires_unique_complete_sequence_and_only_hints(
    case, tmp_path, order
):
    originals, copies = [], []
    for n in range(4):
        rng = Random(n)
        image = Image.new("L", (600, 800), "white")
        draw = ImageDraw.Draw(image)
        for y in range(70, 740, 24):
            top = y + rng.randint(0, 9)
            draw.rectangle(
                (rng.randint(40, 180), top, rng.randint(220, 560), top + 5), fill=0
            )
        originals.append(tmp_path / f"scan{n}.png")
        copies.append(tmp_path / f"copy{n}.png")
        image.convert("RGB").save(originals[-1])
        resized = image.resize((450, 600))
        ImageOps.colorize(resized, "#484848", "#eaeaea").save(copies[-1])
    count = 2 if order == "short" else 3
    source = _pdf(case.add("一审/补充证据/笔录.pdf"), *originals[:count])
    book = case.add("一审/原告证据册.pdf")
    with fitz.open() as doc:
        doc.new_page()
        sequence = "012" if order in ("crop", "short") else order
        for n, i in enumerate(sequence, 1):
            page = doc.new_page()
            if i != "-":
                top = -260 if order == "crop" and n == 2 else 30
                page.insert_image(
                    fitz.Rect(30, top, 480, top + 600), filename=str(copies[int(i)])
                )
            page.insert_text((20, 720), f"原告示例证据册 第{n}页", fontname="china-s")
        doc.save(book, deflate=True)
    files = selected(case)
    ids = {f["src"].split("/")[-1]: f["id"] for f in files}
    proof = ctx.build(case.root, files, "示例工程案", lambda: None)
    assert not proof["links"]
    if order == "012":
        assert proof["hints"] == {
            ids[source.name]: [
                dict(
                    book=ids[book.name], title=book.name, pages=[2, 3, 4], similar=True, book_party="原告"
                )
            ]
        }
        for key, value in [
            ("keep", True),
            ("locked", True),
            ("special", "鉴定程序"),
            ("manual_labels", {"party": "原告"}),
        ]:
            excluded = [
                dict(f, **{key: value}) if f["id"] == ids[source.name] else f
                for f in files
            ]
            assert not ctx.build(case.root, excluded, "示例工程案", lambda: None)[
                "hints"
            ]
    else:
        assert not proof["hints"]


@pytest.mark.parametrize("has_book", [False, True])
def test_chat_compilation_only_hints_for_unmatched_pictures(case, has_book):
    picture = _screen(case.add("一审/补充证据/截图.png"))
    other = _screen(case.add("一审/补充证据/另图.png"), 32)
    if has_book:
        volume(case, "一审/原告证据册.pdf", picture)
    # A running footer on a chat compilation can never authenticate a filer.
    first = volume(case, "一审/原告聊天记录.pdf", picture)
    second = volume(case, "一审/微信对话记录.pdf", other)
    files = selected(case)
    ids = {f["src"].split("/")[-1]: f["id"] for f in files}
    proof = ctx.build(case.root, files, "示例工程案", lambda: None)
    assert set(proof["links"]) == ({ids[picture.name]} if has_book else set())
    for source, compilation in [(picture, first), (other, second)]:
        hints = proof["hints"][ids[source.name]]
        if has_book and source == picture:
            assert [h["title"] for h in hints] == ["原告证据册.pdf"]
        else:
            assert hints == [
                dict(
                    book=ids[compilation.name],
                    title=compilation.name,
                    pages=[2],
                    compilation=True,
                )
            ]


def test_chat_compilation_requires_full_visibility_and_approved_files(
    case, monkeypatch
):
    source = _screen(case.add("一审/补充证据/截图.png"))
    _clipped_book(case.root / "对话记录.pdf", source, [(960, 320)])
    for name in ["勾选保留", "人工更正", "锁定", "保全材料", "投诉", "另案"]:
        volume(case, f"一审/{name}/聊天记录.pdf", source)
    files = selected(case)
    for f in files:
        if "勾选保留" in f["src"]:
            f["keep"] = True
        elif "人工更正" in f["src"]:
            f["manual_labels"] = {"party": "原告"}
        elif "锁定" in f["src"]:
            f["locked"] = True
    inspected = set()
    inspect = ctx._inspect

    def watch(root, f, *args):
        inspected.add(f["src"])
        return inspect(root, f, *args)

    monkeypatch.setattr(ctx, "_inspect", watch)
    proof = ctx.build(case.root, files, "示例工程案", lambda: None)
    assert inspected == {"对话记录.pdf", "一审/补充证据/截图.png"}
    assert not proof["hints"] and not proof["links"]


def test_bad_chat_compilation_does_not_discard_other_page_hints(case):
    picture = _screen(case.add("一审/补充证据/截图.png"))
    case.add("一审/聊天记录1.pdf").write_bytes(b"not a pdf")
    volume(case, "一审/聊天记录2.pdf", picture)
    case.add("一审/聊天记录3.pdf").write_bytes(b"not a pdf")
    files = selected(case)
    proof = ctx.build(case.root, files, "示例工程案", lambda: None)
    assert proof["incomplete"] and not proof["links"]
    assert next(iter(proof["hints"].values()))[0]["title"] == "聊天记录2.pdf"


def test_compilations_share_the_book_budget_and_preserve_verified_links(
    case, monkeypatch
):
    picture, _, other = packet(case)
    volume(case, "一审/聊天记录.pdf", other)
    files = selected(case)
    ids = {f["src"].split("/")[-1]: f["id"] for f in files}
    monkeypatch.setattr(ctx, "_MAX_VOLUMES", 1)
    proof = ctx.build(case.root, files, "示例工程案", lambda: None)
    assert proof["incomplete"] and ids[other.name] not in proof["hints"]
    assert proof["links"][ids[picture.name]]["confirmed"]


def test_no_compilation_scan_when_all_pictures_already_matched(case, monkeypatch):
    picture = _screen(case.add("一审/补充证据/截图.png"))
    volume(case, "一审/原告证据册.pdf", picture)
    volume(case, "一审/微信对话记录.pdf", picture)
    files = selected(case)
    monkeypatch.setattr(ctx, "_compilation_hints", lambda *a: pytest.fail("extra scan"))
    proof = ctx.build(case.root, files, "示例工程案", lambda: None)
    assert len(proof["links"]) == 1 and not proof["incomplete"]


def test_cover_needs_same_edition_and_full_case_name(case):
    picture = _screen(case.add("补充证据/聊天截图.png"))
    volume(case, "一审/原告证据册_0101.pdf", picture, "原告示例公司")
    cover = case.root / "一审/证据清单_0102.pdf"
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_text(
            (20, 24), "原告：示例工程公司\n提交人：示例工程公司", fontname="china-s"
        )
        doc.save(cover)
    title = "示例工程公司合同纠纷"
    assert not ctx.build(case.root, selected(case), title, lambda: None)["links"]
    cover.rename(cover.with_name("证据清单_0101.pdf"))
    files = selected(case)
    assert ctx.build(case.root, files, title, lambda: None)["links"]
    assert not ctx.build(case.root, files, "其他案件", lambda: None)["links"]
    picture.write_bytes(b"changed")
    with pytest.raises(HTTPException) as error:
        ctx.build(case.root, files, title, lambda: None)
    assert error.value.status_code == 409


def test_unsigned_proof_and_preparation_clues_are_separate_from_filings(case):
    case.add("一审/证明.pdf")
    case.add("一审/候选文字稿.pdf")
    d = scan(case)
    with case.db() as conn:
        data = store.load(conn, 1, d["id"])
    data.update(mode="smart")
    files = plan.inputs(data)
    rows = [dict(id=f["id"], stage="一审", kind="证据", reading="部分调阅", party="被告",
                 submitted="2026-01-01", reason="按印刷落款填被告，证明稿无公章，日期空白")
            if f["src"].endswith("证明.pdf") else
            dict(id=f["id"], stage="一审", kind="证据", reading="部分调阅", preparation="原告",
                 reason="与清单拟稿第七项一致，定稿删除")
            for f in files]
    plan.apply_result(data, dict(items=rows, recommendation="party", business="court"))
    assert {f["preparation"] for f in files} == {"原告", "归属未定"}
    for f in files:
        assert f["action"] == "review" and f["dst"] == f["src"]
        assert f["party"] not in ("原告", "被告") and not f["submitted"]
        assert f["review_note"]
    clues = [(f["preparation"], f["review_note"]) for f in files]
    data.update(mode="refine")
    plan.apply_result(data, dict(
        items=[dict(id=f["id"], stage="一审", kind="证据") for f in files],
        recommendation="party", business="court",
    ))
    assert clues == [(f["preparation"], f["review_note"]) for f in files]
    assert all(f["action"] == "review" for f in files)


def test_same_chat_page_is_a_preview_only_clue():
    book = dict(id="book", basis="ai", action="review", stage="一审", preparation="原告",
                reading="部分调阅", party="来源待核")
    link = dict(book="book", compilation=True, pages=[2])
    image = dict(id="image", basis="ai", action="review", stage="一审", reading="未调阅",
                 party="来源待核", book_match=link, dst="截图.png")
    data = dict(id="d", state="preview", business="court", files=[image, book],
                classification_version=store.CLASSIFICATION_VERSION)

    def preview(**changes):
        return organizer.public(dict(data, **changes))["files"][0]

    assert preview() == dict(image, related_preparation="原告")
    assert "related_preparation" not in image
    assert preview(book_check_incomplete=True) == image
    assert preview(business="arbitration") == image
    for change in (dict(locked=True), dict(keep=True), dict(stage="二审"),
                   dict(reading="未调阅"), dict(preparation="归属未定")):
        assert preview(files=[image, dict(book, **change)]) == image
    for change in (dict(locked=True), dict(keep=True), dict(party="被告"), dict(reading="部分调阅"),
                   dict(book_match=dict(link, similar=True)), dict(book_match=dict(link, alternatives=[link]))):
        item = dict(image, **change)
        assert preview(files=[item, book]) == item


def test_version_keeps_the_entire_calendar_date():
    assert ctx._edition("原告证据册_2026-06-01.pdf") != ctx._edition("清单_2026-05-01.pdf")
    assert ctx._edition("原告证据册_2026-06-01.pdf") == ctx._edition("清单_2026-06-01.pdf")
    assert not ctx._edition("原告证据册_2026年6月1日.pdf")
    assert not ctx._edition("原告证据册_0601_0612.pdf")


def test_similar_volume_and_exact_chat_compilation_are_both_visible(case, monkeypatch):
    from backend.folder_organizer_images import ImageIndex
    picture, book, other = packet(case)
    chat = volume(case, "一审/微信对话记录.pdf", other)
    files = selected(case)
    ids = {f["src"].split("/")[-1]: f["id"] for f in files}
    monkeypatch.setattr(ImageIndex, "similar_photo", lambda *a: [(ids[book.name], 2)])
    proof = ctx.build(case.root, files, "示例工程案", lambda: None)
    assert ids[other.name] not in proof["links"]
    a, b = proof["hints"][ids[other.name]]
    assert a["similar"] and a["title"] == book.name
    assert b["compilation"] and b["title"] == chat.name
