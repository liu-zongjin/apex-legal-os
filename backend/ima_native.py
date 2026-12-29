"""User-initiated assistance for one existing ima PDF reader on macOS.

No global keys, clipboard, screenshots, background polling or automatic sends.
Only an explicit launch may open the app. AX handles are scoped to one action.
"""
import ctypes as ct
import re
import subprocess
import sys
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path


_BUNDLE = "com.tencent.imamac"
_PROCESS = """
function run(argv) {
    ObjC.import('AppKit');
    const apps = $.NSRunningApplication.runningApplicationsWithBundleIdentifier(argv[0]);
    if (Number(apps.count) === 1) return String(apps.objectAtIndex(0).processIdentifier);
}
"""
_READER = "请在 ima 单独打开所选同名 PDF，确认阅读器页码可见后重试。"
_CHAT = "请展开该 PDF 的「问问 ima」，或直接使用「向 ima 提问」。"
_ANSWER = "未能确认最近一条完整回答。请等回答完成后重试，或使用「向 ima 提问」。"
_LEAVES = {"AXTextField", "AXTextArea", "AXStaticText", "AXImage", "AXLink"}


class NativeError(Exception):
    pass


def _trusted_libraries():
    # Check the local server process, not the foreground app. This call never
    # requests permission or opens System Settings. Recheck on every action.
    api = ct.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
    trusted = api.AXIsProcessTrusted
    trusted.restype, trusted.argtypes = ct.c_bool, []
    if not trusted():
        raise NativeError("当前本机服务没有 macOS 辅助功能权限，可直接使用「向 ima 提问」。")
    return api, ct.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")


def availability():
    if sys.platform != "darwin":
        return "unsupported"
    try:
        if not any((folder / "ima.copilot.app/Contents/MacOS/ima.copilot").is_file()
                   for folder in (Path("/Applications"), Path.home() / "Applications")):
            return "missing"
        _trusted_libraries()
    except (NativeError, OSError, AttributeError):
        return "permission"
    return "ready"


def available():
    return availability() == "ready"


def launch():
    if sys.platform != "darwin":
        raise NativeError("当前系统不支持阅读器辅助操作，请使用「向 ima 提问」。")
    try:
        subprocess.run(["/usr/bin/open", "-b", _BUNDLE], check=True, timeout=5,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        raise NativeError("无法启动 ima 客户端，可直接使用「向 ima 提问」。") from None
    return {"opened": True}


def _pid():
    # As in workbuddy_return, use AppKit to identify just the vendor app. Never
    # pass a page, document name or question as a command line argument.
    result = subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", "-e", _PROCESS, _BUNDLE],
                            check=True, timeout=3, stdin=subprocess.DEVNULL, capture_output=True)
    pid = result.stdout.strip()
    if not pid.isdigit() or not 0 < int(pid) < 2**31:
        raise NativeError(_READER)
    return int(pid)


class _AX:
    """Small typed subset of the system AX API, loaded only on explicit request."""

    def __init__(self, cleanup):
        self.release = cleanup.callback
        self.api, self.cf = _trusted_libraries()
        ptr, integer, index = ct.c_void_p, ct.c_int32, ct.c_long
        for lib, name, result, args in (
            (self.api, "AXUIElementCreateApplication", ptr, [integer]),
            (self.api, "AXUIElementCopyAttributeValue", integer, [ptr, ptr, ct.POINTER(ptr)]),
            (self.api, "AXUIElementSetAttributeValue", integer, [ptr, ptr, ptr]),
            (self.api, "AXUIElementPerformAction", integer, [ptr, ptr]),
            (self.api, "AXUIElementSetMessagingTimeout", integer, [ptr, ct.c_float]),
            (self.cf, "CFStringCreateWithCString", ptr, [ptr, ct.c_char_p, ct.c_uint32]),
            (self.cf, "CFStringGetCString", ct.c_bool, [ptr, ct.c_char_p, index, ct.c_uint32]),
            (self.cf, "CFStringGetTypeID", ct.c_ulong, []),
            (self.cf, "CFArrayGetTypeID", ct.c_ulong, []),
            (self.cf, "CFGetTypeID", ct.c_ulong, [ptr]),
            (self.cf, "CFArrayGetCount", index, [ptr]),
            (self.cf, "CFArrayGetValueAtIndex", ptr, [ptr, index]),
            (self.cf, "CFEqual", ct.c_bool, [ptr, ptr]),
            (self.cf, "CFRelease", None, [ptr]),
        ):
            fn = getattr(lib, name)
            fn.restype, fn.argtypes = result, args
        self.app = self.own(self.api.AXUIElementCreateApplication(_pid()))
        self.api.AXUIElementSetMessagingTimeout(self.app, 0.8)
        self.deadline = time.monotonic() + 6
        self.strings = {}
        self.buffer = ct.create_string_buffer(65536)

    def own(self, ref):
        if not ref:
            raise NativeError(_READER)
        self.release(self.cf.CFRelease, ref)
        return ref

    def string(self, text):
        if text not in self.strings:
            self.strings[text] = self.own(self.cf.CFStringCreateWithCString(None, text.encode(), 0x08000100))
        return self.strings[text]

    def read(self, element, attr):
        if time.monotonic() > self.deadline:
            raise NativeError("ima 阅读器响应超时，请稍后重试或使用「向 ima 提问」。")
        if attr == "AXRole":
            self.api.AXUIElementSetMessagingTimeout(element, 0.8)
        out = ct.c_void_p()
        code = self.api.AXUIElementCopyAttributeValue(element, self.string(attr), ct.byref(out))
        if code in (-25205, -25212):  # unsupported, absent
            return None
        if code != 0:
            raise NativeError(_READER)
        return self.own(out.value)

    def text(self, element, attr="AXValue"):
        ref = self.read(element, attr)
        if not ref or self.cf.CFGetTypeID(ref) != self.cf.CFStringGetTypeID():
            return None
        if not self.cf.CFStringGetCString(ref, self.buffer, len(self.buffer), 0x08000100):
            raise NativeError(_READER)
        return self.buffer.value.decode()

    def children(self, element):
        array = self.read(element, "AXChildren")
        if not array:
            return []
        if self.cf.CFGetTypeID(array) != self.cf.CFArrayGetTypeID() or self.cf.CFArrayGetCount(array) > 512:
            raise NativeError(_READER)
        return [self.cf.CFArrayGetValueAtIndex(array, i) for i in range(self.cf.CFArrayGetCount(array))]

    def same(self, left, right):
        return bool(left and right and self.cf.CFEqual(left, right))

    def set_value(self, field, before, value):
        if self.text(field) != before or self.api.AXUIElementSetAttributeValue(
                field, self.string("AXValue"), self.string(value)) or self.text(field) != value:
            raise NativeError("无法确认 ima 输入框的状态，请先在客户端核对。")

    def confirm_page(self, field):
        # Never send a Return key: focus may have moved to a chat composer.
        return self.api.AXUIElementPerformAction(field, self.string("AXConfirm")) == 0


def _walk(ax, root, stop):
    queue = [root]
    for _ in range(640):
        if not queue:
            return
        el = queue.pop()
        role = ax.text(el, "AXRole")
        yield role, el
        if role not in stop:
            queue.extend(reversed(ax.children(el)))
            if len(queue) > 640:
                break
    raise NativeError(_READER)


def _only(items, error):
    if len(items) != 1:
        raise NativeError(error)
    return items[0]


def _ima_label(text, prefix):
    # The Mac client sometimes inserts a space before its brand name.
    return bool(re.fullmatch(prefix + r"\s*ima", (text or "").strip(), re.I))


class _Reader:
    def __init__(self, ax, title):
        self.ax, self.title = ax, title
        self.window = ax.read(ax.app, "AXFocusedWindow")
        self.check_window()
        self.web = self.current_web()
        self.check_window()
        self.nodes = list(_walk(ax, self.web, _LEAVES))
        i, self.field = _only([(i, el) for i, (role, el) in enumerate(self.nodes)
                               if role == "AXTextField" and ax.text(el, "AXDescription") == "当前页码"], _READER)
        current = ax.text(self.field) or ""
        count = next((ax.text(el) for role, el in self.nodes[i+1:i+5] if role == "AXStaticText"), "")
        total = re.fullmatch(r"/\s*([1-9][0-9]{0,5})", count or "")
        if not total or not re.fullmatch(r"[1-9][0-9]{0,5}", current) or int(current) > int(total[1]):
            raise NativeError(_READER)
        self.page, self.total = int(current), int(total[1])

    def current_web(self):
        # The PDF and the chat extension are siblings in the Mac reader.
        # Never take an arbitrary text area from another tab or web surface.
        pages, chats = [], []
        for role, el in _walk(self.ax, self.window, {"AXWebArea", "AXTabGroup"}):
            if role != "AXWebArea":
                continue
            name = self.ax.text(el, "AXTitle") or self.ax.text(el, "AXDescription") or ""
            if name == self.title:
                pages.append(el)
            elif _ima_label(name, "问问"):
                chats.append(el)
            else:
                raise NativeError(_READER)
        if len(chats) > 1:
            raise NativeError(_CHAT)
        sidebar = chats[0] if chats else None
        if hasattr(self, "sidebar") and (self.sidebar or sidebar) and not self.ax.same(self.sidebar, sidebar):
            raise NativeError(_CHAT)
        self.sidebar = sidebar
        return _only(pages, _READER)

    def check_window(self):
        ax = self.ax
        if not ax.same(self.window, ax.read(ax.app, "AXFocusedWindow")) or ax.text(self.window, "AXTitle") not in (
                self.title, self.title + " - ima.copilot"):
            raise NativeError(_READER)
        if hasattr(self, "web"):
            label = ax.text(self.web, "AXTitle") or ax.text(self.web, "AXDescription")
            if label != self.title or not ax.same(self.web, self.current_web()):
                raise NativeError(_READER)

    def chat(self, *, refresh=False):
        if self.sidebar:
            nodes = list(_walk(self.ax, self.sidebar, _LEAVES | {"AXButton"}))
        else:
            nodes = list(_walk(self.ax, self.web, _LEAVES)) if refresh else self.nodes
        i, field = _only([(i, el) for i, (role, el) in enumerate(nodes) if role == "AXTextArea"], _CHAT)
        if self.ax.text(field) != "":
            raise NativeError("ima 问答框有内容或无法确认是否为空，请先在客户端核对。")
        if (not _ima_label(self.ax.text(field, "AXPlaceholderValue"), "有问题尽管问") and
                not any(_ima_label(self.ax.text(child), "有问题尽管问") for child in self.ax.children(field))):
            raise NativeError(_CHAT)
        for start, (role, el) in enumerate(nodes[:min(i, 64)]):
            if role == "AXStaticText" and _ima_label(self.ax.text(el), "问问"):
                return field, nodes[start+1:i]
        raise NativeError(_CHAT)


@contextmanager
def _reader(title):
    if sys.platform != "darwin":
        raise NativeError("仅支持 macOS 的 ima 阅读器，请使用「向 ima 提问」。")
    if not isinstance(title, str) or not title.lower().endswith(".pdf") or len(title) > 512 or re.search(r"[/\\\x00-\x1f]", title):
        raise NativeError(_READER)
    try:
        with ExitStack() as stack:
            yield _Reader(_AX(stack), title)
    except (OSError, AttributeError, UnicodeError, subprocess.SubprocessError):
        raise NativeError("无法操作 ima 阅读器，可直接使用「向 ima 提问」。") from None


def _question(text):
    if not isinstance(text, str) or not text.strip() or len(text) > 8000 or "\0" in text:
        raise NativeError("请输入不超过 8000 字的有效提问。")


def prefill(title, question):
    _question(question)
    with _reader(title) as reader:
        field, _ = reader.chat()
        reader.check_window()
        current, _ = reader.chat(refresh=True)
        if not reader.ax.same(field, current):
            raise NativeError(_CHAT)
        reader.check_window()
        reader.ax.set_value(field, "", question)
        reader.check_window()
        return {"prefilled": True, "page": reader.page}


def go_to(title, page):
    with _reader(title) as reader:
        if type(page) is not int or not 1 <= page <= reader.total:
            raise NativeError("页码超出当前 PDF 范围。")
        reader.check_window()
        reader.ax.set_value(reader.field, str(reader.page), str(page))
        reader.check_window()
        confirmed = reader.ax.confirm_page(reader.field)
        reader.check_window()
        if reader.ax.text(reader.field) != str(page):
            raise NativeError("页码未能定位，请查看原页。")
        return {"page": page, "needs_confirmation": not confirmed}


def _check_suggestions(suggestions):
    if len(set(suggestions)) != 3 or any(
            not text or len(text) > 120 or "\n" in text or not re.search(
                r"[?？]$|哪|怎么|怎样|如何|何[时处种人谓]|有何|为何|什么|是否|能否|可否|多少|多久|吗$", text)
            for text in suggestions):
        raise NativeError(_ANSWER)


def _completed_sidebar(ax, nodes, question):
    # A label is already present during generation. Require the newest turn,
    # its own content group and the three follow-ups inside this same group.
    last = next((i for i in range(len(nodes)-1, -1, -1)
                 if nodes[i][0] == "AXStaticText" and ax.text(nodes[i][1]) == "ima"), None)
    if last is None or last + 1 >= len(nodes) or nodes[last+1][0] != "AXGroup":
        raise NativeError(_ANSWER)
    before = (el for role, el in reversed(nodes[:last]) if role in ("AXImage", "AXStaticText"))
    avatar, prompt = next(before, None), next(before, None)
    if (not avatar or not prompt or ax.text(avatar, "AXRole") != "AXImage"
            or ax.text(prompt, "AXRole") != "AXStaticText"
            or " ".join((ax.text(prompt) or "").split()) != " ".join(question.split())):
        raise NativeError(_ANSWER)
    label = ax.text(avatar, "AXDescription") or ax.text(avatar, "AXTitle") or ax.text(avatar)
    if label != "answerRole":
        raise NativeError(_ANSWER)
    children = ax.children(nodes[last+1][1])
    if len(children) < 4:
        raise NativeError(_ANSWER)
    tail = children[-3:]
    end = next((i for i in range(last+2, len(nodes)) if ax.same(nodes[i][1], tail[0])), None)
    if end is None or end+3 > len(nodes) or any(role == "AXStaticText" for role, _ in nodes[end+3:]):
        raise NativeError(_ANSWER)
    suggestions = []
    for el, (role, seen) in zip(tail, nodes[end:end+3]):
        if role != "AXStaticText" or not ax.same(el, seen):
            raise NativeError(_ANSWER)
        suggestions.append((ax.text(el) or "").strip())
    _check_suggestions(suggestions)
    lines = [ax.text(el) for role, el in nodes[last+2:end] if role == "AXStaticText"]
    return lines, suggestions


def _completed_inline(ax, nodes, question):
    # Older clients have a toolbar and short suggestion list. When three
    # labels follow the toolbar, require the same complete set as the sidebar.
    lines, icons, suggestions = [], 0, None
    for role, el in reversed(nodes):
        if role == "AXImage":
            icons += 1
            if icons == 3:
                if suggestions is not None or len(lines) > 3:
                    raise NativeError(_ANSWER)
                if len(lines) == 3:
                    _check_suggestions(lines)
                suggestions, lines = lines, []
        elif role == "AXStaticText":
            icons = 0
            value = ax.text(el)
            if not value or _ima_label(value, "问问"):
                break
            if suggestions is None and value == "ima":
                raise NativeError(_ANSWER)
            if " ".join(value.split()) == " ".join(question.split()):
                if suggestions is None or not lines or lines.pop() != "ima" or "ima" in lines:
                    raise NativeError(_ANSWER)
                return lines[::-1], suggestions
            lines.append(value)
    raise NativeError(_ANSWER)


def _checked_answer(lines, title):
    answer = "\n".join(line for line in lines if line and line not in (title, "已浏览")).strip()
    if not answer or len(answer) > 16000 or re.search(
            r"(?i)://|\.pdf\b|www\.|mailto:|[a-z0-9-]+\.[a-z]{2,}(?![a-z])|"
            r"bearer\s|authorization|api[_ -]?key|client[_ -]?(?:secret|id)|access[_ -]?(?:token|key)|"
            r"\btoken\b|签名链接|密钥|[A-Za-z0-9_-]{36,}|"
            r"(?:cookie|password|passwd|secret|session[_ -]?id|密码)\s*[:：=]", answer):
        raise NativeError(_ANSWER)
    return answer


def capture(title, question):
    """Read only the last exact question/ima pair once the answer is complete."""
    _question(question)
    with _reader(title) as reader:
        field, nodes = reader.chat()
        completed = _completed_sidebar if reader.sidebar else _completed_inline
        first = completed(reader.ax, nodes, question)
        answer = _checked_answer(first[0], title)
        # Rewalk the live UI once, including clients with an inline chat.
        time.sleep(0.25)
        reader.check_window()
        current, nodes = reader.chat(refresh=True)
        if not reader.ax.same(field, current) or first != completed(reader.ax, nodes, question):
            raise NativeError(_ANSWER)
        reader.check_window()
        return {"answer": answer, "page": reader.page}
