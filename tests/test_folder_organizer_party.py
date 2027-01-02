"""Anonymous path strings only. No database, model or filesystem is needed."""

import pytest

from backend.folder_organizer_party import infer_party, party_conflict


@pytest.mark.parametrize(
    ("path", "party"),
    [
        ("一审/原告提交的证据目录.pdf", "原告"),
        ("一审/被告二补充提交证据/附件1/回单.pdf", "被告"),
        (r"二审\被上诉人材料\20261230\证据目录\附件.pdf", "被上诉人"),
        ("二审/上诉人对被上诉人提交证据的质证意见.docx", "上诉人"),
        ("反诉原告对反诉被告提供的证据提出异议.pdf", "反诉原告"),
        ("反诉被告代理律师提交的答辩状.docx", "反诉被告"),
        ("再审被申请人提交.pdf", "再审被申请人"),
        ("执行/申请执行人向法院提交的财产线索.xlsx", "申请执行人"),
        ("被执行人提交的执行异议书.pdf", "被执行人"),
        ("仲裁/被申请人对申请人提交材料的质证意见.pdf", "被申请人"),
        ("仲裁/申请人向仲裁委员会提交的财产保全申请书.pdf", "申请人"),
        ("反请求被申请人提交的证据清单.pdf", "反请求被申请人"),
        ("我方向某市中级人民法院递交的申请.pdf", "我方"),
        ("2026-12-30 对方当事人材料/附件/被告工商信息.pdf", "对方"),
        ("我方当事人材料/追加被告申请书.docx", "我方"),
        ("你方提交的对我方材料的质证意见.pdf", "你方"),
        ("对方向其质证的意见.pdf", "对方"),
        ("对方质证我方提交的清单.pdf", "对方"),
        ("反诉原告签章的确认函.pdf", "反诉原告"),
        ("20261230 质证意见（提交人：第三人）.pdf", "第三人"),
        ("申请书（落款：被申请人）.pdf", "被申请人"),
        ("XX人民法院作出的保全裁定书.pdf", "法院"),
        ("通知（出具单位：某市仲裁委员会）.pdf", "仲裁委"),
        ("鉴定机构出具的鉴定意见书.pdf", "鉴定机构"),
    ],
)
def test_clear_authorship_or_dedicated_folder(path, party):
    actual, reason = infer_party(path)
    assert actual == party and party in reason
    assert not party_conflict(path, actual)


@pytest.mark.parametrize(
    ("path", "object_role"),
    [
        ("对被告提交的证据的质证意见.pdf", "被告"),
        ("针对申请人提供材料的答辩意见.docx", "申请人"),
        ("被申请人提交的证据之质证意见.pdf", "被申请人"),
        ("申请追加被告申请书.pdf", "被告"),
        ("请求追加某公司为被告.pdf", "被告"),
        ("追加被执行人申请书.pdf", "被执行人"),
        ("请法院责令被告提交原件.docx", "被告"),
        ("请被告提交证据通知书.pdf", "被告"),
        ("非由申请人提交的材料.pdf", "申请人"),
        ("对被申请人采取保全措施的申请书.docx", "被申请人"),
        ("被申请人财产保全申请书.pdf", "被申请人"),
        ("被告财产线索.xlsx", "被告"),
        ("向某市人民法院提交材料/附件一.pdf", "法院"),
        ("给仲裁委的仲裁申请书.docx", "仲裁委"),
        ("对我方证据的质证意见.pdf", "我方"),
        ("关于对方提交的发票的说明.pdf", "对方"),
    ],
)
def test_reference_or_recipient_does_not_identify_the_filer(path, object_role):
    assert infer_party(path)[0] == "来源待核"
    assert party_conflict(path, object_role)
    assert not party_conflict(path, "来源待核")


@pytest.mark.parametrize(
    "path",
    [
        "民事起诉状.docx",
        "二审/答辩状.docx",
        "仲裁/保全申请书.pdf",
        "反诉状.pdf",
        "被申请人证据.pdf",
        "原告身份证复印件.pdf",
        "我方付款凭证.jpg",
        "原告与被告买卖合同.pdf",
        "某市人民法院民事判决书.pdf",
        "仲裁委员会/仲裁通知书.pdf",
        "送达回证.pdf",
        "被告未提交证据的说明.pdf",
        "20261230/附件二.pdf",
        "某市人民法院举证通知书.pdf",
        "原告举证期限通知书.pdf",
    ],
)
def test_title_role_or_institution_alone_is_insufficient(path):
    party, reason = infer_party(path)
    assert party == "来源待核" and reason
    assert not party_conflict(path, "原告")


@pytest.mark.parametrize(
    "path",
    [
        "被申请人材料/申请人提交的清单.pdf",
        "我方当事人材料/对方当事人材料/附件.pdf",
        "一审/原告、被告共同提交的说明.pdf",
        "上诉人提交/补充/署名：被上诉人.pdf",
        "原告材料/对原告提交证据的质证意见.pdf",
    ],
)
def test_conflicting_sources_do_not_pick_the_first_matching_role(path):
    assert infer_party(path)[0] == "来源待核"


def test_veto_only_object_or_directly_opposed_role_not_unknown_case_identity():
    path = "被申请人对申请人提交证据的质证意见.pdf"
    assert party_conflict(path, "申请人")
    assert party_conflict(path, "申请人、第三人")
    assert party_conflict("我方材料/附件.pdf", "对方")
    assert party_conflict("反诉被告提交.pdf", "反诉原告")
    for proposed in ("被申请人", "我方", "原告", "匿名甲公司", ""):
        assert not party_conflict(path, proposed)
