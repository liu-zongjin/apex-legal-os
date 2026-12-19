"""Anonymous local files for the preservation draft shown in a judicial SMS."""
from pathlib import Path
from unittest.mock import patch

import fitz
import pytest
from docx import Document

from backend.judicial_preservation import is_preservation_delivery, preservation_suggestion


DOCKET = "（2026）虚0101执保11号"
COURT = "示例市示例区人民法院"
HOUSE = "查封示例公司名下示例路1号房屋"


def suggest(*paths: Path, sms="", scan=False):
    documents = [{"id": index, "original_filename": path.name} for index, path in enumerate(paths, 1)]
    return preservation_suggestion({"raw_body": sms}, documents,
                                   resolve_path=lambda doc: paths[doc["id"] - 1], scan=scan)


@pytest.mark.parametrize("title", [
    "查封财产清单", "财产保全告知书", "财产保全情况告知书", "查封裁定书", "查封、扣押、冻结财产清单",
])
def test_named_delivery_suggests_but_does_not_invent_fields(title):
    result = preservation_suggestion({"raw_body": "请查收电子送达文书。"}, [
        {"id": 1, "original_filename": title + ".pdf"},
        {"id": 2, "original_filename": "送达回证.pdf"},
    ])
    assert result["detected"] and result["document_ids"] == []
    assert result["records"] == []
    assert is_preservation_delivery(f"请查看送达的《{title}》。")


@pytest.mark.parametrize("body", [
    "请查收裁定书", "中止诉讼裁定书", "解除财产保全裁定书", "驳回保全裁定书",
    "请缴纳保全申请费", "执行通知书", "解除查封财产清单", "已退回查封财产清单", "申请查封示例公司名下房屋，查封期限三年。",
    "申请人请求冻结被申请人账户。裁定如下：驳回申请人的财产保全申请。",
    "此前本院已查封示例公司名下房屋。裁定如下：本案中止诉讼。",
])
def test_generic_or_adverse_disposition_does_not_suggest_a_renewal(body):
    assert not is_preservation_delivery(body)


def test_inline_message_has_separate_explicit_dates_without_service_date_arithmetic():
    draft = suggest(sms="【示例市示例区人民法院】查封财产清单：一、查封测试房屋，期限三年，至2029年01月01日；"
                    "二、冻结某银行账户，冻结期限为一年，自2026年01月01日起。https://court.example/test")
    first, second = draft["records"]
    assert first["preservation_type"] == "查封" and first["deadline_at"] == "2029-01-01"
    assert first["start_at"] == "" and first["renewal_court"] == ""
    assert second["preservation_type"] == "冻结" and second["period_years"] == 1
    assert second["start_at"] == "2026-01-01" and second["deadline_at"] == ""
    assert first["document_ids"] == second["document_ids"] == []


def test_native_pdf_splits_each_measure_and_binds_only_same_docket_companions(tmp_path):
    delivery = tmp_path / "电子送达.pdf"
    with fitz.open() as doc:
        doc.new_page().insert_text((24, 36), f"{COURT}\n查封财产清单\n{DOCKET}\n"
            f"一、{HOUSE}，查封期限自2026年1月1日至2028年12月31日。\n"
            "二、冻结示例公司名下示例银行账户123456，实际冻结0元，冻结期限至2027年1月17日。",
            fontname="china-s", fontsize=9)
        doc.save(delivery)
    order = tmp_path / "民事裁定书.txt"
    order.write_text(f"{COURT}\n{DOCKET}\n裁定如下：查封、扣押、冻结被申请人名下价值100元的财产。", encoding="utf8")
    other = tmp_path / "其他查封裁定书.txt"
    other.write_text(f"{COURT}\n（2026）虚0101执保22号", encoding="utf8")
    with patch("backend.judicial_preservation.ocr_image_bytes", side_effect=AssertionError("unexpected OCR")):
        draft = suggest(delivery, order, other)
    house, account = draft["records"]
    assert house["asset_content"] == HOUSE and house["renewal_court"] == COURT
    assert (house["start_at"], house["deadline_at"]) == ("2026-01-01", "2028-12-31")
    assert "123456" in account["asset_content"] and "实际冻结0元" in account["asset_content"]
    assert (account["start_at"], account["deadline_at"]) == ("", "2027-01-17")
    assert house["document_ids"] == account["document_ids"] == [1, 2]


def test_word_table_and_generic_order_are_combined_on_the_same_asset(tmp_path):
    path = tmp_path / "告知.docx"
    doc = Document()
    doc.add_paragraph(f"{COURT}\n{DOCKET}\n财产保全情况告知书")
    table = doc.add_table(rows=0, cols=3)
    for row in [("序号", "财产名称", "保全情况及期限"),
                ("1", HOUSE, "2026年1月1日—2028年12月31日"),
                ("2", "示例银行账户", "实际冻结0元，冻结期限为一年，至2027年1月1日")]:
        for cell, text in zip(table.add_row().cells, row):
            cell.text = text
    doc.save(path)
    order = tmp_path / "裁定书.txt"
    order.write_text(f"{COURT}\n{DOCKET}\n申请查封示例公司名下其他房屋。\n裁定如下：{HOUSE}。", encoding="utf8")
    house, account = suggest(path, order)["records"]
    assert house["document_ids"] == [1, 2]
    assert (house["start_at"], house["deadline_at"]) == ("2026-01-01", "2028-12-31")
    assert account["document_ids"] == [1]
    assert account["preservation_type"] == "冻结" and account["deadline_at"] == "2027-01-01"
    assert account["asset_content"] == "示例银行账户，实际冻结0元"


def test_flattened_pdf_columns_and_ocr_dates_do_not_bleed_into_next_row(tmp_path):
    path = tmp_path / "清单.txt"
    path.write_text("查封财产清单\n序号 财产名称 查封期限\n"
                    "1\n示例区示例路1号房屋\n2026-01-01 2028-12-31\n"
                    "2 冻 结 示 例 公 司 名 下 某 银 行 账 户 00000001 的 存 款 100.00 元，实 际 冻 结 0 元，"
                    "冻结期限为一年，至 2026 年 12 月 21 日（线上）。\n"
                    "保全期限届满前未申请续封的，自动解除查封。", encoding="utf8")
    house, account = suggest(path)["records"]
    assert (house["start_at"], house["deadline_at"]) == ("2026-01-01", "2028-12-31")
    assert house["preservation_type"] == "查封"
    assert account["preservation_type"] == "冻结" and account["period_years"] == 1
    assert account["start_at"] == "" and account["deadline_at"] == "2026-12-21"
    assert "00000001" in account["asset_content"] and "100.00" in account["asset_content"]


def test_conflicting_sources_never_choose_a_deadline_silently(tmp_path):
    paths = []
    for i, year in enumerate((2028, 2029, 2029)):
        path = tmp_path / f"查封财产清单{i}.txt"
        path.write_text(f"{DOCKET}\n{HOUSE}，查封至{year}年1月17日。", encoding="utf8")
        paths.append(path)
    result = suggest(*paths)
    assert "不一致" in result["warning"]
    assert result["records"][0]["deadline_at"] == ""


def test_spaced_house_number_from_local_vision_is_not_an_account_separator(tmp_path):
    notice = tmp_path / "财产保全告知书.txt"
    notice.write_text("一、查封示例公司名下明湖路2 3 号房屋，\n"
                      "查封期限自2025年1月1 日至2027年12月31日。\n"
                      "二、冻结示例公司名下银行账户 12345678 10000元，冻结期限至2027年1月1日。", encoding="utf8")
    house, account = suggest(notice)["records"]
    assert house["asset_content"] == "查封示例公司名下明湖路23号房屋"
    assert (house["start_at"], house["deadline_at"]) == ("2025-01-01", "2027-12-31")
    assert "12345678 10000元" in account["asset_content"]


def test_scanned_document_requires_explicit_local_read(tmp_path):
    image = tmp_path / "送达.png"
    image.write_bytes(b"mock scan")
    with patch("backend.judicial_preservation.ocr_image_bytes", return_value=(
        "财 产 保 全 情 况 告 知 书\n冻结示例银行账户，冻结期限至2028年12月31日。"
    )) as read:
        initial = suggest(image)
        assert initial["can_scan"] and not initial["detected"]
        read.assert_not_called()
        draft = suggest(image, scan=True)
        read.assert_called_once_with(b"mock scan")
    assert draft["detected"] and draft["records"][0]["deadline_at"] == "2028-12-31"
    assert draft["records"][0]["document_ids"] == [1]


def test_negative_row_cannot_hide_other_assets_or_the_actual_amount(tmp_path):
    path = tmp_path / "财产保全情况告知书.txt"
    path.write_text(f"财产保全情况告知书\n{HOUSE}，期限至2028年1月17日。\n"
                    "冻结另一账户123456，未冻结到财产。\n"
                    "冻结示例公司名下银行存款，冻结期限自2026年3月1日至2027年3月1日，实际冻结20000元。", encoding="utf8")
    first, last = suggest(path)["records"]
    assert first["deadline_at"] == "2028-01-17"
    assert last["deadline_at"] == "2027-03-01" and "实际冻结20000元" in last["asset_content"]


def test_no_cross_docket_attachment_on_sms_fallback(tmp_path):
    path = tmp_path / "裁定.txt"
    path.write_text("（2026）虚0101执保22号\n查封裁定书", encoding="utf8")
    draft = suggest(path, sms=f"{DOCKET}查封财产清单：{HOUSE}，查封至2029年3月1日。")
    assert draft["document_ids"] == draft["records"][0]["document_ids"] == []
    assert "案号不一致" in draft["warning"]
    path.write_text("（2026）虚0101执保22号\n查封财产清单\n查封财产名称 | 查封时间 | 到期时间\n"
                    "示例地房屋 | 2026年1月1日 | 2029年1月1日", encoding="utf8")
    draft = suggest(path, sms="（2026）虚0101民初7号")
    assert draft["records"][0]["deadline_at"] == "2029-01-01"
    assert draft["records"][0]["document_ids"] == [1]
    assert suggest(path, sms=DOCKET)["document_ids"] == []
