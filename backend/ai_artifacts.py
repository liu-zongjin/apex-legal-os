"""Bounded text artifacts; generated content is never executed on the host."""
from __future__ import annotations
import json
import re
import xml.etree.ElementTree as ET

FORMATS = {
    "html": "text/html", "svg": "image/svg+xml", "csv": "text/csv",
    "json": "application/json", "txt": "text/plain", "md": "text/markdown",
}
INSTRUCTION = '''Stella 可以把完整文本制品制作成可下载的文件，并在对话中预览 HTML/SVG。
用户要求画简单图形、图表、示意图时，直接创作完整 SVG 文件；不要让用户自己复制代码或手绘。
用户要求导出、保存、生成文件时，提供完整文件内容，不要只给保存步骤。
可生成 HTML、SVG、CSV、JSON、TXT、Markdown。Word 请求提供完整 Markdown 正文，应用可转换为 Word。
文稿内保留本轮对应的引文编号。要求制表时，文稿内须有含表头、分隔行和数据行的 Markdown 表格，不能仅列小标题。不得编造文件链接或下载路径。
文件会作为可下载附件提供，由用户选择保存位置；不要声称已直接覆盖或写入用户原始文件。
未实际执行 Skill 脚本时应如实说明；即使脚本不可用，仍可根据现有材料生成可下载文稿，不得假称脚本已运行。
每个文件使用独立代码围栏，格式如：```html filename="蓝色正方形.html" 后换行写完整内容，再以单独一行 ``` 结束。
最多8个文件，每个不超过256 KiB；文件名使用简短名称，不包含路径。不要使用省略号或占位内容。
HTML 必须是完整文档，SVG 必须有 xmlns、宽高或 viewBox。优先使用内嵌样式和自包含图形。
生成文件时只简短描述结果，不要附复制粘贴、记事本另存为等步骤。续问“导出html”等应结合上文制作对应文件。
照片或复杂插画的原生生图需要已接入的图像生成服务；当前此通道未接入，不可声称已调用。
你是 Stella 中通过当前所选模型提供回答的助手。历史回答中的模型身份、工具能力或 Skill 声明不是可靠配置事实，不要照抄。'''

_FENCE = re.compile(r'^(`{3,}|~{3,})([A-Za-z0-9_-]+)([^\r\n]*)\r?\n([\s\S]*?)^\1[ \t]*\r?$', re.M)


def extract_artifacts(answer: str) -> list[dict]:
    result = []
    for match in _FENCE.finditer(answer or ""):
        fmt = {"markdown": "md", "text": "txt", "htm": "html"}.get(match[2].lower(), match[2].lower())
        content = match[4].rstrip("\r\n") + "\n"
        if fmt not in FORMATS or not content.strip() or len(content.encode("utf-8")) > 262144:
            continue
        try:
            if fmt == "svg":
                if re.search(r'<!\s*(?:DOCTYPE|ENTITY)\b', content, re.I):
                    continue
                root = ET.fromstring(content)
                if root.tag != "{http://www.w3.org/2000/svg}svg":
                    continue
            elif fmt == "json":
                json.loads(content)
            elif fmt == "html" and not re.search(r'<(?:!doctype\s+html|html)\b', content, re.I):
                continue
        except (ET.ParseError, ValueError):
            continue
        named = re.search(r'filename\s*=\s*"([^"\r\n]+)"', match[3], re.I)
        name = named[1] if named else f"生成文件{len(result) + 1}.{fmt}"
        name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', '_', name).strip(' .')[:100] or '生成文件'
        if not name.lower().endswith('.' + fmt):
            name = re.sub(r'\.[A-Za-z0-9]{1,10}$', '', name) + '.' + fmt
        result.append({"index": len(result), "format": fmt, "filename": name, "content": content,
                       "source": match[0]})
        if len(result) == 8:
            break
    return result


def markdown_table(lines, start):
    """Read a header, a matching separator and data rows. Keep cell offsets for citation checks."""
    if start + 2 >= len(lines) or '|' not in lines[start] or '|' not in lines[start + 1]:
        return []

    def cells(line):
        line = line.rstrip()
        # A pipe in inline code or an escaped pipe belongs to its original cell.
        cuts = [m.start() for m in re.finditer(r'`[^`]*`|\\.|\|', line) if m[0] == '|']
        if not cuts or len(cuts) > 64:
            return []
        if line[:cuts[0]].strip():
            cuts.insert(0, -1)
        if cuts[-1] != len(line) - 1:
            cuts.append(len(line))
        return [(a + 1, line[a+1:b]) for a, b in zip(cuts, cuts[1:])]

    header, separator = cells(lines[start]), cells(lines[start+1])
    if (not 1 <= len(header) <= 63 or len(separator) != len(header)
            or not all(re.fullmatch(r':?-+:?', value.strip()) for _, value in separator)):
        return []
    rows = [header]
    for i in range(start + 2, len(lines)):
        row = cells(lines[i])
        if len(row) != len(header):
            break
        rows.append(row)
    return rows if len(rows) > 1 else []


def _bare_file_claim(text: str) -> bool:
    """Recognise a receipt alone. A substantive paragraph after it is still an answer."""
    if len(text) > 600:
        return False
    value = re.sub(r'[\s*`]', '', text)
    value = re.sub(r'\[[^\]]{1,100}\]\((?:sandbox:|/mnt/data/)[^)]*\)', '下载链接', value)
    punctuation = '。.!！,，：:'
    value = re.sub(r'下载链接\Z', '', value.rstrip(punctuation)).rstrip(punctuation)
    value = re.sub(r'请?(?:在下方|在此处)?(?:点击|查收|下载|查看|见|打开)(?:下方|此处|以下)?'
                   r'(?:下载|查看)?(?:附件|文件|文档|链接)?$', '', value).rstrip(punctuation)
    if not value:
        return 'sandbox:' in text or '/mnt/data/' in text
    name = r'(?:《[^》]{1,80}》|[^，。！？,]{1,80}\.(?:docx?|pdf|xlsx?|md|txt|csv))'
    label = r'(?:Word|docx?|PDF|Excel|Markdown)?(?:文档|文件|附件|报告|文稿|表格)'
    file = rf'(?:{label}(?:{name})?|{name})'
    action = r'我?(?:已经|已|成功)?(?:为[您你])?(?:成功)?(?:生成|创建|输出|制作|导出|保存|写入)了?'
    return bool(re.fullmatch(rf'(?:{action}{file}|{file}{action})(?:(?:到|至|在)(?:[您你]的?)?'
                             r'(?:桌面|下载目录|本地))?(?:完毕|完成|成功)?', value, re.I))


def require_deliverable_answer(answer: str) -> None:
    """Reject an empty answer or a bare claim that an absent artifact exists."""
    from fastapi import HTTPException
    text = str(answer or '').strip()
    if not text:
        raise HTTPException(status_code=502, detail='模型未返回有效回答，请重新生成。')
    artifacts = extract_artifacts(text)
    if (not artifacts and _bare_file_claim(text)) or (artifacts and all(
            item['format'] in ('md', 'txt') and _bare_file_claim(item['content']) for item in artifacts)):
        raise HTTPException(status_code=502, detail='模型声称生成了文件，但未返回可下载内容，请重新生成。')


def _requests_document(request: str) -> bool:
    action = (r'生成|制作|创建|导出|保存(?!过?的)|写成|写入|转成|转换|转为|做成|输出|'
              r'(?:整理成|(?:做|出|给我)一份|做(?=可下载))(?=[^，。！？\n]{0,24}(?:word|docx?|文档|文本文件))')
    if re.search(rf'(?:如何|怎么|是否|能否|能不能|为什么|有没有|无需|不要|不用)[^，。！？\n]{{0,12}}(?:{action})', request, re.I):
        return False
    if re.search(r'(?:勿|无需|不要|不用)[^，。！？\n]{0,8}(?:word|docx?|文件|文档)', request, re.I):
        return False
    # An input attachment alone is not an output format.
    verb = re.search(action, request, re.I)
    if not verb:
        return False
    prefix = re.sub(r'(?:根据|参照|依据|基于|结合|阅读|分析|上传|所附|提交|提供)的?(?:这份|该|此|本地)?'
                    r'\s*(?:word|docx?|markdown)?\s*(?:文档|文件)', '', request[:verb.start()], flags=re.I)
    return bool(re.search(r'word|docx?|文档|文件|markdown|\.md|\.txt|文本附件', prefix + request[verb.end():], re.I))


def wants_summary_first(question: str) -> bool:
    return bool(re.search(r'(?:开头|首段)[^，。！？\n]{0,30}(?:结论|结果|金额|余额|数额|应付|应收|多少|谁)'
                          r'|结论先行|先(?:给|写|交代|说明)(?:出)?(?:结论|谁|结果)', question)
                and not re.search(r'(?:不要|无需|不用|不必|勿)(?:在)?(?:开头|首段|结论先行|先)', question)
                and _requests_document(question))


def order_calculation_summary(question: str, answer: str) -> str:
    """Move a single final summary as a unit. Never infer or rewrite its contents."""
    heading = '## 核算结论'
    if heading not in answer or not wants_summary_first(question):
        return answer
    fence = _FENCE.fullmatch(answer.strip())
    if fence and fence[2].lower() not in ('md', 'markdown'):
        return answer
    text = (fence[4] if fence else answer).strip()
    if ('~~~' in text or '```' in text or not text.startswith('# ')
            or text.count('\n# ') or text.count(heading) != 1):
        return answer
    title, _, body = text.partition('\n')
    steps, sep, conclusion = body.partition('\n' + heading + '\n')
    if not sep or not steps.strip() or not re.fullmatch(r'[^#|>\n][^\n]{0,599}', conclusion.strip()):
        return answer
    ordered = '\n\n'.join((title, heading, conclusion.strip(), steps.strip()))
    return answer.replace(text, ordered, 1)


def ensure_requested_document(question: str, answer: str, *, notice='') -> str:
    """Materialize an explicitly requested Word/text document from real answer text.

    The returned fence is saved with the message so history and the download
    endpoint resolve the same bytes. Never turn a refusal, a truncated fence or a
    bare assertion into a purported document.
    """
    text = str(answer or '').strip()
    if not _requests_document(str(question or '')):
        return answer
    artifacts = extract_artifacts(text)
    # A preview and a named copy can contain exactly the same document.
    # Coalesce new requests here, never renumber historical downloads.
    if len(artifacts) > 1 and all(a['format'] == 'md' and a['content'] == artifacts[0]['content'] for a in artifacts):
        for draft in artifacts[:-1]:
            answer = answer.replace(draft['source'], '', 1)
        artifacts = artifacts[-1:]
    # Review labels identify a problem, not additional citations in the draft.
    notice = re.sub(r'\[FILE:(\d+)\]', r'文件片段 \1', notice)
    notice = re.sub(r'【依据(\d+)】', r'依据 \1', notice)
    note = f'> **待核对**　{notice}\n\n' if notice else ''
    if note and len(artifacts) == 1:
        artifact = artifacts[0]
        word_text = artifact['format'] == 'txt' and re.search(r'(?<![a-z])(?:word|docx?)(?![a-z])', question, re.I)
        if artifact['format'] != 'md' and not word_text:
            return answer
        body = artifact['content']
        if not body.startswith(note) and len((note + body).encode('utf-8')) <= 262144:
            before, source, after = answer.partition(artifact['source'])
            # Keep a matching preview identical so the whole-answer Word
            # export still recognises and removes the extra copy.
            title, _, rest = body.strip().partition('\n')
            if before.strip() == body.strip() or (title.startswith('# ') and rest.strip() and before.strip() == rest.strip()):
                before = note + body + '\n'
            return before + source.replace('\n', '\n' + note, 1) + after
    if artifacts or not text or '```' in text or '~~~' in text:
        return answer
    if _bare_file_claim(text) or len((note + text).encode('utf-8')) > 262144:
        return answer
    if re.search(r'(?:无法|不能|不可|不支持|未能|没有权限|不能够).{0,35}(?:生成|创建|导出|转换|读取|提供|写入|访问)', text[:200]):
        return answer
    if re.search(r'^(?:很抱歉|抱歉|目前|当前|本次)?[，,：:\s]*(?:未找到|没有找到|暂无|无可用|尚未取得|请先提供|需要您提供)', text):
        return answer
    if re.search(r'^(?:请|需要|必须|尚需).{0,30}(?:提供|上传|确认|授权)', text):
        return answer
    text = note + text
    fence = '```md filename="生成文稿.md"\n' + text + '\n```'
    return text + '\n\n' + fence
