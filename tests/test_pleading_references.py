"""Readable citations use verified IDs, never the position of a document in a list."""
import json

from backend.pleading_delivery import _record_reference_names, _reference_names
from tests import test_pleadings as drafts


def test_historical_reference_names_require_explicit_unambiguous_pairs():
    info = dict(read=["目录/较晚读取.pdf", "较早读取.pdf", "签收单.pdf"],
                documents={"brief": dict(sources=[
                    "C10第6页、C9第3页　·　C10 较早读取.pdf、C9 目录/较晚读取.pdf",
                    "C2《签收单.pdf》第8页",
                    "C15物理第3至4页《目录/较晚读取.pdf》",
                    "C5待查，未能定位。",
                    "C11第1页　·　C11 较早读取.pdf",
                    "C11第2页　·　C11 签收单.pdf",
                    "C12第1页　·　C12 未读取.pdf",
                    "A3第2页　·　A3 来函.docx"])},
                evidence=[dict(id="E7", name="合同")])
    assert _reference_names(info) == {"C10":"较早读取.pdf", "C9":"较晚读取.pdf",
                                     "C2":"签收单.pdf", "C15":"较晚读取.pdf", "A3":"来函.docx", "E7":"合同"}
    info["documents"]["brief"]["sources"] = ["C1、C2"]
    assert _reference_names(info) == {"E7":"合同"}


def test_only_names_used_by_this_delivery_and_no_mixed_supplement_number():
    task = dict(opened={10:"案卷/签收单.pdf", 9:"其他资料/付款凭证.pdf", 11:"未引用.pdf"},
                pleading=dict(files=[("附件.txt",b"")], sample_names={"S1":"行文样本.docx", "S2":"另一份.docx"}))
    result = dict(review=["请核对C10第6页及C9余额。", "A1记载的日期未核实。", "S1指定版式，S2 型设备，保留C11.pdf原名。"],
                  documents={}, evidence=[], changes=[])
    _record_reference_names(result, task, None)
    original = {"C10":"签收单.pdf","C9":"付款凭证.pdf","A1":"附件.txt","S1":"行文样本.docx"}
    assert _reference_names(result) == original
    task["opened"] = {9:"补充材料/交易明细.pdf", 3:"补充材料/清单.pdf"}
    revised = dict(result, review=[*result["review"], "C9补充明细与C3相互印证。"])
    _record_reference_names(revised, task, result)
    assert _reference_names(result) == original
    assert _reference_names(revised) == {"C10":"签收单.pdf","C3":"清单.pdf","A1":"附件.txt","S1":"行文样本.docx"}


def test_sample_names_local_only_and_saved_citations_survive_loading():
    task = drafts.DraftTests()
    try:
        task.setUp()
        doc = drafts.sample()
        job = task.start([dict(kind="defence", sample=0, reference="layout"), "list"],
                         templates=[("匿名模板.docx", doc)])
        pickup = task.read(job)
        assert "匿名模板.docx" not in json.dumps(pickup, ensure_ascii=False)
        task.material(job, "workspace", file_id=1)
        info = task.finish(job, documents=[dict(kind="defence", text="核对材料。", sources=["C1 第1页"])],
                           evidence=[dict(id="E7",name="交付凭证",source="C1",purpose="核对履行")],
                           review=["请对照E7与C1第1页。", "按指定S1版式，S2未用。"])
        assert info["reference_names"] == {"E7":"交付凭证","C1":"材料.pdf","S1":"匿名模板.docx"}
        loaded = task.post("pleading-load", case_id=info["case_id"], version_id=info["id"])
        assert loaded["reference_names"] == info["reference_names"]
        assert "请对照E7与C1第1页。" in loaded["review"]
    finally:
        task.doCleanups()
