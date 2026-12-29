"""Synthetic AX controls only. Never interact with the desktop or change permissions."""
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from backend import ima_native as native


TITLE = "研究样本（一）.pdf"
QUERY = "本书如何说明该争点？"


def control(role, value=None, children=(), **attrs):
    return SimpleNamespace(AXRole=role, AXValue=value, children=list(children), **attrs)


def text(value):
    return control("AXStaticText", value)


def turn(question, answer, finished=True):
    items = [text(question), text("ima"), text("已浏览"), text(TITLE), text(answer)]
    if finished:
        items.extend(control("AXImage") for _ in range(4))
        items += [text("其他建议一"), text("其他建议二")]
    return items


class ReaderStub:
    def __init__(self):
        self.field = control("AXTextField", "2", AXDescription="当前页码")
        self.submit = control("AXTextArea", "", AXPlaceholderValue="有问题尽管问ima")
        self.chat = control("AXGroup", children=[text("问问ima"), *turn("旧问题", "旧回答"),
                                                  *turn(QUERY, "给定范围内的回答。"), self.submit])
        self.web = control("AXWebArea", children=[text(TITLE), self.field, text("/ 514"), self.chat], AXTitle=TITLE)
        self.window = control("AXWindow", children=[self.web], AXTitle=TITLE + " - ima.copilot")
        self.app = control("AXApplication", AXFocusedWindow=self.window)
        self.confirm_page = Mock(return_value=True)
        self.changes = []

    def set_value(self, el, before, value):
        assert el.AXValue == before
        el.AXValue = value
        self.changes.append((el.AXRole, value))

    def read(self, el, attr="AXValue"):
        assert attr != "AXURL"
        return getattr(el, attr, None)

    text = read

    def children(self, el):
        return el.children

    def same(self, left, right):
        return left is right


@pytest.fixture
def reader(monkeypatch):
    stub = ReaderStub()
    monkeypatch.setattr(native.sys, "platform", "darwin")
    monkeypatch.setattr(native, "_AX", lambda stack: stub)
    return stub


def test_unsupported_platform_does_not_launch_or_inspect_desktop(monkeypatch):
    monkeypatch.setattr(native.sys, "platform", "win32")
    with patch.object(native.subprocess, "run") as run, patch.object(native, "_AX") as ax:
        assert not native.available()
        with pytest.raises(native.NativeError):
            native.launch()
        with pytest.raises(native.NativeError):
            native.capture(TITLE, QUERY)
        run.assert_not_called()
        ax.assert_not_called()


def test_availability_requires_installed_app_and_nonprompting_trust_check(monkeypatch):
    monkeypatch.setattr(native.sys, "platform", "darwin")
    trusted = Mock(side_effect=[False, True, False])
    api = SimpleNamespace(AXIsProcessTrusted=trusted)
    with patch.object(native.Path, "is_file", return_value=False) as installed, \
            patch.object(native.ct, "CDLL", return_value=api) as load, \
            patch.object(native.subprocess, "run") as run:
        assert not native.available()
        load.assert_not_called()
        installed.return_value = True
        assert not native.available()
        trusted.assert_called_once_with()
        assert native.available()
        # Permission can be revoked after the editor has already opened.
        with pytest.raises(native.NativeError, match="向 ima 提问"):
            native.prefill(TITLE, QUERY)
        assert trusted.call_count == 3
        run.assert_not_called()


@pytest.mark.parametrize("failure", [[OSError()], [SimpleNamespace()],
                                      [SimpleNamespace(AXIsProcessTrusted=Mock(return_value=True)), OSError()]])
def test_missing_framework_or_symbol_disables_reader_without_opening_app(monkeypatch, failure):
    monkeypatch.setattr(native.sys, "platform", "darwin")
    with patch.object(native.Path, "is_file", return_value=True), \
            patch.object(native.ct, "CDLL", side_effect=failure), \
            patch.object(native.subprocess, "run") as run:
        assert not native.available()
        run.assert_not_called()


def test_open_uses_only_fixed_bundle_and_no_prompt(reader):
    with patch.object(native.subprocess, "run") as run:
        assert native.launch() == {"opened": True}
        assert run.call_args.args[0] == ["/usr/bin/open", "-b", "com.tencent.imamac"]
        run.side_effect = OSError("private-data")
        with pytest.raises(native.NativeError) as info:
            native.launch()
        assert "private-data" not in str(info.value)


def test_prefill_never_sends_or_overwrites(reader):
    assert native.prefill(TITLE, QUERY) == {"prefilled": True, "page": 2}
    with pytest.raises(native.NativeError):
        native.prefill(TITLE, "下一条")
    assert reader.changes == [("AXTextArea", QUERY)]
    reader.confirm_page.assert_not_called()


def test_refuse_mismatched_hidden_or_ambiguous_targets(reader):
    with pytest.raises(native.NativeError):
        native.prefill("其他.pdf", QUERY)
    reader.web.AXTitle = "其他.pdf"
    with pytest.raises(native.NativeError):
        native.prefill(TITLE, QUERY)
    reader.web.AXTitle = TITLE
    reader.chat.children.insert(1, control("AXTextArea", ""))
    with pytest.raises(native.NativeError):
        native.prefill(TITLE, QUERY)
    reader.chat.children.pop(1)
    reader.submit.AXPlaceholderValue = "其他文本框"
    with pytest.raises(native.NativeError):
        native.prefill(TITLE, QUERY)
    reader.submit.AXPlaceholderValue = "有问题尽管问ima"
    reader.field.AXDescription = "搜索"
    with pytest.raises(native.NativeError):
        native.prefill(TITLE, QUERY)
    assert reader.changes == []


def test_switching_tabs_even_to_same_title_stops_write(reader):
    original = reader.text

    def switch(el, attr="AXValue"):
        if el is reader.submit:
            reader.window.children = [control("AXWebArea", AXTitle=TITLE)]
        return original(el, attr)

    reader.text = switch
    with pytest.raises(native.NativeError):
        native.prefill(TITLE, QUERY)
    assert not reader.changes


def test_replaced_inline_composer_stops_prefill_before_writing(reader):
    original = reader.text

    def replace(el, attr="AXValue"):
        if el is reader.submit and attr == "AXPlaceholderValue":
            reader.chat.children[-1] = control("AXTextArea", "", AXPlaceholderValue="有问题尽管问ima")
        return original(el, attr)

    reader.text = replace
    with pytest.raises(native.NativeError):
        native.prefill(TITLE, QUERY)
    assert reader.changes == []


def test_page_confirmation_targets_only_the_page_control(reader):
    for invalid in (0, 515, True, "4"):
        with pytest.raises(native.NativeError):
            native.go_to(TITLE, invalid)
    assert not reader.changes
    assert native.go_to(TITLE, 436) == {"page": 436, "needs_confirmation": False}
    reader.confirm_page.assert_called_once_with(reader.field)
    reader.confirm_page.return_value = False
    assert native.go_to(TITLE, 432) == {"page": 432, "needs_confirmation": True}
    assert reader.changes == [("AXTextField", "436"), ("AXTextField", "432")]


def test_capture_latest_exact_turn_omits_history_and_suggestions(reader):
    assert native.capture(TITLE, QUERY) == {"answer": "给定范围内的回答。", "page": 2}
    for wrong in ("旧问题", QUERY[:-1], TITLE):
        with pytest.raises(native.NativeError):
            native.capture(TITLE, wrong)
    reader.chat.children[-1:-1] = turn("新问题", "尚未完成", finished=False)
    for pending in (QUERY, "新问题"):
        with pytest.raises(native.NativeError):
            native.capture(TITLE, pending)
    assert not reader.changes


@pytest.mark.parametrize("mode", ["pending", "changed_answer", "changed_input", "changed_turn"])
def test_inline_recheck_rejects_unanswered_or_replaced_turn(reader, monkeypatch, mode):
    def change(_):
        if mode == "changed_answer":
            previous = next(el for el in reader.chat.children if el.AXValue == "给定范围内的回答。")
            previous.AXValue = "新段落。"
        elif mode == "changed_input":
            reader.submit.AXValue = "新输入"
        elif mode == "changed_turn":
            reader.chat.children[-1:-1] = turn("下一条", "未完成", finished=False)

    if mode == "pending":
        reader.chat.children.insert(-1, text("正在提交的新问题"))
    monkeypatch.setattr(native.time, "sleep", change)
    with pytest.raises(native.NativeError):
        native.capture(TITLE, QUERY)
    assert reader.changes == []


def test_inline_capture_accepts_three_follow_up_questions(reader, monkeypatch):
    reader.chat.children[-3:-1] = [text("具体内容是什么"), text("有哪些相关规定"), text("如何检索该段落")]
    monkeypatch.setattr(native.time, "sleep", Mock())
    assert native.capture(TITLE, QUERY)["answer"] == "给定范围内的回答。"


@pytest.mark.parametrize("unsafe", ["https://example.org", "资料见example.org", "authorization: hidden",
                                    "access_token=hidden", "密钥", "x" * 37, ""])
def test_capture_rejects_unsafe_or_empty_answers(reader, unsafe):
    reader.chat.children = [text("问问ima"), *turn(QUERY, unsafe), reader.submit]
    with pytest.raises(native.NativeError):
        native.capture(TITLE, QUERY)


@pytest.fixture
def sidebar(reader, monkeypatch):
    reader.web.children.remove(reader.chat)
    reader.content = control("AXGroup", children=[
        text("已浏览"), text(TITLE),
        control("AXGroup", children=[text("第一段。"), control("AXButton", children=[text("原文")])]),
        control("AXGroup", children=[text("第二段。")]),
        text("具体内容是什么"), text("有哪些相关规定"), text("如何检索该段落")
    ])
    reader.avatar = control("AXImage", AXDescription="answerRole")
    reader.inner = control("AXWebArea", AXTitle="问问IMA", children=[
        *turn("旧提问", "旧回答"), text(QUERY), reader.avatar, text("ima"), reader.content, reader.submit])
    reader.panel = control("AXWebArea", AXDescription="问问IMA", children=[text("问问ima"), reader.inner])
    reader.frame = control("AXGroup", children=[control("AXGroup", children=[reader.web]), reader.panel])
    reader.window.children = [reader.frame]
    reader.pause = Mock()
    monkeypatch.setattr(native.time, "sleep", reader.pause)
    return reader


def test_mac_sibling_prefill_and_capture_only_latest_body(sidebar):
    assert native.prefill(TITLE, QUERY) == {"prefilled": True, "page": 2}
    assert sidebar.changes == [("AXTextArea", QUERY)]
    sidebar.submit.AXValue = ""
    assert native.capture(TITLE, QUERY) == {"answer": "第一段。\n第二段。", "page": 2}
    sidebar.pause.assert_called_once()
    with pytest.raises(native.NativeError):
        native.capture(TITLE, "旧提问")
    sidebar.content.children[:-3] = [text("未在当前书中检出相关内容。")]
    assert native.capture(TITLE, QUERY)["answer"] == "未在当前书中检出相关内容。"


def test_mac_sibling_accepts_spacing_in_ima_labels_only(sidebar):
    sidebar.panel.AXDescription = "问问 ima"
    sidebar.panel.children[0].AXValue = "问问 ima"
    sidebar.submit.AXPlaceholderValue = "有问题尽管问 ima"
    assert native.prefill(TITLE, QUERY)["prefilled"]
    sidebar.submit.AXValue = ""
    assert native.capture(TITLE, QUERY)["answer"] == "第一段。\n第二段。"
    with pytest.raises(native.NativeError):
        native.capture(TITLE, QUERY.replace("说明", "说 明"))


@pytest.mark.parametrize("mode", ["wrong_sender", "partial", "three_lines", "repeat", "later_question",
                                  "new_turn", "different_panel", "stream", "changed_followup", "changed_field"])
def test_mac_sibling_incomplete_or_changed_turn_is_not_read(sidebar, mode):
    body = sidebar.content.children
    if mode == "wrong_sender":
        sidebar.avatar.AXDescription = "other"
    elif mode == "partial":
        body.pop()
    elif mode == "three_lines":
        body[-3:] = [text("简单句"), text("正在生成"), text("还有一段")]
    elif mode == "repeat":
        body[-2].AXValue = body[-1].AXValue
    elif mode == "later_question":
        sidebar.inner.children.insert(-1, text("稍后提出的问题"))
    elif mode == "new_turn":
        sidebar.inner.children[-1:-1] = [text(QUERY), control("AXImage", AXTitle="answerRole"), text("ima")]
    elif mode == "different_panel":
        sidebar.pause.side_effect = lambda _: sidebar.frame.children.__setitem__(
            1, control("AXWebArea", AXTitle="问问IMA", children=sidebar.panel.children))
    elif mode == "stream":
        sidebar.pause.side_effect = lambda _: body.insert(2, text("新增段落。"))
    elif mode == "changed_followup":
        sidebar.pause.side_effect = lambda _: body.__setitem__(-1, text("还有哪些建议"))
    elif mode == "changed_field":
        sidebar.pause.side_effect = lambda _: sidebar.inner.children.__setitem__(
            -1, control("AXTextArea", "", AXPlaceholderValue="有问题尽管问ima"))
    with pytest.raises(native.NativeError):
        native.capture(TITLE, QUERY)


@pytest.mark.parametrize("sample", ["https://example.invalid", "cookie: example", "api_key=example",
                                    "密钥", "client_id=example", "其他文档.pdf"])
def test_mac_sibling_rejects_sensitive_or_mismatched_text(sidebar, sample):
    sidebar.content.children.insert(2, text(sample))
    with pytest.raises(native.NativeError) as info:
        native.capture(TITLE, QUERY)
    assert str(info.value) == native._ANSWER
