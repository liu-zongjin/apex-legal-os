"""Split article text and rebuild the existing searchable paragraph records."""

from __future__ import annotations

import datetime
import re
import sqlite3

from bs4 import BeautifulSoup

from .article_structure import classify_article_block, is_heading_class
from .article_text import html_to_processing_text


def intelligent_split(text: str) -> list:
    """
    对单一文本块进行智能分段。

    返回分段后的段落列表。
    """
    if not text.strip():
        return []

    # 规则1：检测章节标题（一、二、三、1. 2.、（一）（二）等）
    # 支持中文数字（"一、"）和阿拉伯数字（"1."）两种序号格式
    # 匹配序号后的标题内容（最多25字），后面必须有句号
    # 重要：标题匹配结束位置（lookahead前）不能是逗号，否则是正文段落
    # 例如："1.在商事活动中，..." 中 "在商事活动中" 后紧跟逗号，不是标题
    CHAPTER_PATTERN = r'(?:^|\n)((?:[一二三四五六七八九十百千零〇]+|[0-9]+)[、.])([^。，\n]{0,25})(?=[^。]*[。])'
    SHORT_SENTENCE_PATTERN = r'[^。！？。！？]*[。！？]'

    # 规则3：检测语义转折词
    TRANSITION_WORDS = ['但是', '然而', '此外', '另外', '同时', '因此', '所以', '总之', '综上',
                       '另一方面', '不过', '反之', '相反', '其实', '事实上', '结果', '最终']

    # 先按章节标题切分
    parts = []
    current_pos = 0

    # 查找所有章节标题位置
    for match in re.finditer(CHAPTER_PATTERN, text, re.MULTILINE):
        number = match.group(1) if match.lastindex >= 1 else ''
        content = match.group(2) if match.lastindex >= 2 else ''
        # 跳过"标题"内容过长的匹配（>10字很可能是法规正文而非标题）
        # 例如："六、本公告自公布之日起施行" 是条文而非章节标题
        if len(content.strip()) > 10:
            continue
        # 【关键修复】跳过序号后紧跟逗号的匹配：说明这是正文段落，而非独立标题
        # 例如："1.在商事活动中，..." —— "在商事活动中" 后面是逗号，是正文句子的一部分
        # 判断方法：检查 match 结束位置后的第一个非空字符是否为逗号
        end_pos = match.end()
        rest_text = text[end_pos:end_pos + 5].lstrip()  # 向后取5字符
        if rest_text and rest_text[0] in '，,、':
            continue
        # 也跳过序号后内容本身以逗号结尾的情况（说明内容被截断，不是完整标题）
        content_stripped = content.strip()
        if content_stripped and content_stripped[-1] in '，,':
            continue
        title_start = match.start()
        if title_start > current_pos:
            # 保存标题前的内容
            content_before = text[current_pos:title_start].strip()
            if content_before:
                parts.append({
                    'type': 'content',
                    'text': content_before
                })
        # 保存标题：序号 + 内容
        title_text = (number + content).strip()
        # 移除开头的换行符
        title_text = re.sub(r'^\n+', '', title_text)
        if title_text:
            parts.append({
                'type': 'title',
                'text': title_text
            })
        current_pos = match.end()

    # 保存最后一段内容
    if current_pos < len(text):
        remaining = text[current_pos:].strip()
        if remaining:
            parts.append({
                'type': 'content',
                'text': remaining
            })

    # 如果没有检测到章节标题，整个文本作为content
    if not parts:
        parts = [{'type': 'content', 'text': text}]

    # 对每个content部分进行进一步分段
    result = []
    for part in parts:
        if part['type'] == 'title':
            result.append(part['text'])
        else:
            # 对content进行分段处理（不再使用语义转换词）
            sub_paragraphs = split_content_paragraphs(part['text'])
            result.extend(sub_paragraphs)

    return result


def split_content_paragraphs(text: str, _depth: int = 0) -> list:
    """
    对普通文本内容进行智能分段。

    深化后的策略（按优先级从高到低）：
    0. **最高优先级：逗号保护规则** - 如果一句话中有逗号则不在逗号处分段
    1. 特殊标记分段：编者按、内容提要、关键词、摘要、目次等
    2. 序号分段：①②③④⑤⑥⑦⑧⑨⑩
    3. 标题识别：
       - 中文数字序号：一、二、三、四、五、六...
       - 阿拉伯数字序号：1. 2. 3. 4. 5. 6...
       - 括号序号：（一）（二）（三）（四）（五）...
       - 学术文章标题：论XXX的YYY
    4. 部分标题：第一部分、前言、引言、摘要等
    5. 列表项：
       - 短横线：- 或 —
       - 圆点：• 或 ●
       - 星号：* 或 ★
    6. 引用标记："或「
    7. 转折词分段：然而、但是、此外、另外、再者、总之、综上
    8. 长句分段：超过200字且包含逗号的句子
    9. 连续短句分段：连续3个以上短句（每句<50字）
    10. 句号分段：按句号、感叹号、问号分段
    """

    # 递归深度保护：超过3层直接返回原文，防止无限递归
    MAX_DEPTH = 3
    if _depth >= MAX_DEPTH:
        return [text] if text.strip() else []

    # ─────────────────────────────────────────────
    # 策略0：逗号保护规则（最高优先级）
    # ─────────────────────────────────────────────
    # 如果一句话中有逗号（，）则不在逗号处分段
    # 检测文本中是否包含逗号
    has_comma = re.search(r'[,，]', text)
    if has_comma:
        # 如果有逗号，直接跳过"策略8：长句分段"，不执行逗号分段
        # 设置一个标记，用于后续策略判断
        pass
    # 注意：这个规则通过修改"策略8"的逻辑来实现，见策略8部分

    # ─────────────────────────────────────────────
    # 策略1：特殊标记分段
    # ─────────────────────────────────────────────
    SPECIAL_MARKERS = [
        r'编者按',
        r'内容提要\s*[:：]',
        r'关键词\s*[:：]',
        r'目\s*次\s*[:：]?',
        r'摘要\s*[:：]',
        r'作者\s*[:：]',
        r'作者简介\s*[:：]',
        r'参考文献',
        r'致谢',
        r'附录',
        r'注：',
        r'注\s*\d+[:：]',
        r'📷\s*查看图片',
    ]

    has_special_marker = any(re.search(marker, text) for marker in SPECIAL_MARKERS)

    if has_special_marker:
        marker_pattern = '|'.join(SPECIAL_MARKERS)
        paragraphs = []
        current_pos = 0

        for match in re.finditer(f'({marker_pattern})', text):
            marker_start = match.start()
            if marker_start > current_pos:
                content_before = text[current_pos:marker_start].strip()
                if content_before:
                    paragraphs.append(content_before)

            marker_text = match.group(1).strip()
            if marker_text:
                paragraphs.append(marker_text)

            current_pos = match.end()

        if current_pos < len(text):
            remaining = text[current_pos:].strip()
            if remaining:
                paragraphs.append(remaining)

        # 对每个段落进一步处理（深度+1，防止无限递归）
        final_paragraphs = []
        for para in paragraphs:
            sub_paragraphs = split_content_paragraphs(para, _depth + 1)
            final_paragraphs.extend(sub_paragraphs)

        return final_paragraphs

    # ─────────────────────────────────────────────
    # 策略2：序号①②③④⑤⑥⑦⑧⑨⑩分段
    # ─────────────────────────────────────────────
    if re.search(r'[①②③④⑤⑥⑦⑧⑨⑩]', text):
        parts = re.split(r'([①②③④⑤⑥⑦⑧⑨⑩])', text)
        paragraphs = []

        if parts[0] == '':
            for i in range(1, len(parts), 2):
                number = parts[i] if i < len(parts) else ''
                content = parts[i + 1] if i + 1 < len(parts) else ''
                if number and content.strip():
                    paragraphs.append(number + content.strip())
        else:
            if parts[0].strip():
                paragraphs.append(parts[0].strip())
            for i in range(1, len(parts), 2):
                number = parts[i] if i < len(parts) else ''
                content = parts[i + 1] if i + 1 < len(parts) else ''
                if number and content.strip():
                    paragraphs.append(number + content.strip())

        return paragraphs

    # ─────────────────────────────────────────────
    # 策略3：标题识别分段
    # ─────────────────────────────────────────────
    # 3.1 中文数字序号：一、二、三、四、五、六、七、八、九、十、十一...
    # 注意：匹配 "一、" "二、" 等开头（仅在文字开头，使用 ^ 锚点）
    # 只有当文本中有多个中文序号时才拆分，避免"一、内容"被拆成"一、"孤立行
    # 注意："第一条""第二条"在正文中通常是法规引用（"本公告第一条规定的"），
    # 不应视为章节标题，因此不匹配"条"字
    chinese_number_pattern = r'([一二三四五六七八九十百千]+、|第[一二三四五六七八九十百千]+[章节款部分、])'
    cn_matches = re.findall(chinese_number_pattern, text)
    if len(cn_matches) > 1 and re.search(r'^' + chinese_number_pattern, text):
        # 按中文数字序号分段（re.split 保留分隔符）
        # 注意：split pattern 只有一层捕获组，步长为 2（前缀 + 捕获符 + 内容 交替）
        parts = re.split(chinese_number_pattern, text)
        paragraphs = []

        if parts[0].strip():
            paragraphs.append(parts[0].strip())

        for i in range(1, len(parts), 2):
            number = parts[i] if i < len(parts) else ''
            content = parts[i + 1] if i + 1 < len(parts) else ''
            if number:
                para = number + (content or '').strip()
                if para:
                    paragraphs.append(para)

        return paragraphs

    # 3.2 阿拉伯数字序号（全角句号）：1．2．3．等（法规常见格式），步长同上
    # 只有当文本中有多个编号时才拆分，避免单个编号被拆成孤立编号行
    arabic_number_pattern = r'(\d+[．])'
    arabic_matches = re.findall(arabic_number_pattern, text)
    if len(arabic_matches) > 1 and re.search(r'^' + arabic_number_pattern, text):
        parts = re.split(arabic_number_pattern, text)
        paragraphs = []

        if parts[0].strip():
            paragraphs.append(parts[0].strip())

        for i in range(1, len(parts), 2):
            number = parts[i] if i < len(parts) else ''
            content = parts[i + 1] if i + 1 < len(parts) else ''
            if number:
                para = number + (content or '').strip()
                if para:
                    paragraphs.append(para)

        return paragraphs

    # 3.3 括号序号：（一）（二）（三）...
    bracket_number_pattern = r'^（[一二三四五六七八九十]+）|^\([一二三四五六七八九十\d]+\)'

    # 3.4 学术文章标题：论XXX的YYY 作者 职位
    title_pattern = r'^([论].*?的.+?)\s+([^\s]{2,3})\s+([^\s]{3,20})'
    title_match = re.search(title_pattern, text)
    if title_match:
        title_start = title_match.start(1)
        title_end = title_match.end(1)

        before_title = text[:title_start].strip()
        title = title_match.group(1).strip()
        author = title_match.group(2).strip()
        position = title_match.group(3).strip()
        after_title = text[title_match.end():].strip()

        paragraphs = []
        if before_title:
            paragraphs.append(before_title)
        if title:
            paragraphs.append(title)
        if author:
            paragraphs.append(author)
        if position:
            paragraphs.append(position)
        if after_title:
            # 对标题后的内容继续分段（深度+1，防止无限递归）
            sub_paragraphs = split_content_paragraphs(after_title, _depth + 1)
            paragraphs.extend(sub_paragraphs)

        return paragraphs

    # 3.5 典型案例/指导案例标题：案例一刘某某、邹某某非国家工作人员受贿案
    case_heading_pattern = r'^(案例[一二三四五六七八九十百千\d]+[^。\n]{4,60}(?:案|案例|纠纷|争议))'
    if re.search(case_heading_pattern, text):
        parts = re.split(case_heading_pattern, text)
        paragraphs = []
        for part in parts:
            part = part.strip()
            if part:
                paragraphs.append(part)
        if len(paragraphs) > 1:
            return paragraphs

    # ─────────────────────────────────────────────
    # 策略4：部分标题分段
    # ─────────────────────────────────────────────
    part_heading_pattern = r'^((第?[一二三四五六七八九十百千]+部分?)|(序言|前言|引言|绪论|导论|结语|总结|结论|摘要|关键词|参考文献|致谢|附录|后记))'
    if re.search(part_heading_pattern, text):
        parts = re.split(f'({part_heading_pattern})', text)
        paragraphs = []

        if parts[0].strip():
            paragraphs.append(parts[0].strip())

        for i in range(1, len(parts), 2):
            heading = parts[i] if i < len(parts) else ''
            content = parts[i + 1] if i + 1 < len(parts) else ''
            if heading:
                paragraphs.append(heading.strip())
            if content and content.strip():
                paragraphs.append(content.strip())

        return paragraphs

    # ─────────────────────────────────────────────
    # 策略5：列表项分段
    # ─────────────────────────────────────────────
    # 5.1 短横线列表：- 或 —
    dash_list_pattern = r'^[-—]'
    if re.search(dash_list_pattern, text):
        parts = re.split(r'([-—])', text)
        paragraphs = []

        if parts[0].strip():
            paragraphs.append(parts[0].strip())

        for i in range(1, len(parts), 2):
            marker = parts[i] if i < len(parts) else ''
            content = parts[i + 1] if i + 1 < len(parts) else ''
            if marker and content and content.strip():
                paragraphs.append(marker + content.strip())

        return paragraphs

    # 5.2 圆点列表：• 或 ●
    bullet_list_pattern = r'^[•●○▪▫◇◆]'
    if re.search(bullet_list_pattern, text):
        parts = re.split(r'([•●○▪▫◇◆])', text)
        paragraphs = []

        if parts[0].strip():
            paragraphs.append(parts[0].strip())

        for i in range(1, len(parts), 2):
            marker = parts[i] if i < len(parts) else ''
            content = parts[i + 1] if i + 1 < len(parts) else ''
            if marker and content and content.strip():
                paragraphs.append(marker + content.strip())

        return paragraphs

    # 5.3 星号列表：* 或 ★
    star_list_pattern = r'^[*★☆]'
    if re.search(star_list_pattern, text):
        parts = re.split(r'([*★☆])', text)
        paragraphs = []

        if parts[0].strip():
            paragraphs.append(parts[0].strip())

        for i in range(1, len(parts), 2):
            marker = parts[i] if i < len(parts) else ''
            content = parts[i + 1] if i + 1 < len(parts) else ''
            if marker and content and content.strip():
                paragraphs.append(marker + content.strip())

        return paragraphs

    # ─────────────────────────────────────────────
    # 策略6：引用标记分段
    # ─────────────────────────────────────────────
    # 检测引用：""「」『』
    quote_pattern = r'^["「『]'
    if re.search(quote_pattern, text):
        parts = re.split(r'(["「『』」])', text)
        paragraphs = []

        if parts[0].strip():
            paragraphs.append(parts[0].strip())

        for i in range(1, len(parts), 2):
            quote_start = parts[i] if i < len(parts) else ''
            content = parts[i + 1] if i + 1 < len(parts) else ''
            if quote_start and content and content.strip():
                paragraphs.append(quote_start + content.strip())

        return paragraphs

    # ─────────────────────────────────────────────
    # 策略7：转折词分段
    # ─────────────────────────────────────────────
    # 常见转折词：然而、但是、此外、另外、再者、总之、综上、概括来说、总体而言
    # 匹配模式：句末标点 + 转折词，在句末标点处切分，转折词保留在下一段开头
    transition_pattern = r'([。！？;；])\s*(然而|但是|此外|另外|再者|总之|综上|概括来说|总体而言|总的来说|从整体来看|最后)'
    if re.search(transition_pattern, text):
        # 使用 re.sub 先在"句末标点+转折词"前插入分隔符，再 split
        # 这样句末标点保留在前一段，转折词保留在后一段开头
        _SEP = '\u2060'  # Word Joiner，正文中不会出现的 Unicode 字符，用作临时分隔符
        marked = re.sub(transition_pattern, r'\1' + _SEP + r'\2', text)
        parts = marked.split(_SEP)
        paragraphs = [p.strip() for p in parts if p.strip()]
        if len(paragraphs) > 1:
            return paragraphs

    # ─────────────────────────────────────────────
    # 策略8：长句分段
    # ─────────────────────────────────────────────
    # 超过200字的长句尝试分段
    # 【逗号保护规则优先级最高】：如果一句话中有逗号（，）则不在逗号处分段
    # 因此，本规则不执行逗号分段，仅作为长句处理的fallback
    # 实际逗号分段已被"策略0：逗号保护规则"禁止
    pass  # 本规则被逗号保护规则覆盖，不执行逗号分段

    # ─────────────────────────────────────────────
    # 策略9：连续短句分段
    # ─────────────────────────────────────────────
    # 按句号、感叹号、问号分句
    sentences = re.split(r'([。！？.!?]+)', text)
    sentence_pairs = []
    for i in range(0, len(sentences) - 1, 2):
        if i + 1 < len(sentences):
            sentence = sentences[i].strip()
            punctuation = sentences[i + 1]
            if sentence:
                sentence_pairs.append(sentence + punctuation)

    # 检测连续短句（每句<50字，且至少含1个中文或4个英文字符，排除纯标点）
    # 孤立标点如 "，" 或 "。" 不应视为有效短句，会导致孤立标点段落
    short_sentence_indices = []
    for i, sent in enumerate(sentence_pairs):
        # 排除纯标点：不含中文且非4字以上英文句子
        if len(sent) <= 50:
            has_chinese = re.search(r'[\u4e00-\u9fff]', sent)
            has_meaningful_english = re.search(r'[a-zA-Z]{4,}', sent)
            if has_chinese or has_meaningful_english:
                short_sentence_indices.append(i)

    # 如果有连续3个以上短句，在它们之间分段
    if len(short_sentence_indices) >= 3:
        paragraphs = []
        current_start = 0
        consecutive_short = 0

        for i in range(len(sentence_pairs)):
            if i in short_sentence_indices:
                consecutive_short += 1
            else:
                if consecutive_short >= 3:
                    segment = ''.join(sentence_pairs[current_start:i])
                    if segment.strip():
                        paragraphs.append(segment.strip())
                    current_start = i
                consecutive_short = 0

        # 添加剩余内容
        if current_start < len(sentence_pairs):
            remaining = ''.join(sentence_pairs[current_start:])
            if remaining.strip():
                paragraphs.append(remaining.strip())

        if paragraphs:
            return paragraphs

    # ─────────────────────────────────────────────
    # 策略10：句号分段（仅超长段落）
    # ─────────────────────────────────────────────
    # 没有匹配到任何规则，按句号、感叹号、问号分段
    # 阈值设为300字：法规文件单个条文通常在150-250字之间，不应被拆分
    if len(text) > 300:
        sentences = re.split(r'([。！？.!?]+)', text)
        paragraphs = []
        current = ''

        for i in range(0, len(sentences) - 1, 2):
            if i + 1 < len(sentences):
                sentence = sentences[i].strip()
                punctuation = sentences[i + 1]
                if sentence:
                    current += sentence + punctuation
                    # 如果当前段落超过100字，或者遇到明显的段落结束标记，则分段
                    if len(current) > 100 and re.search(r'[。！？]$', current):
                        paragraphs.append(current.strip())
                        current = ''

        if current.strip():
            paragraphs.append(current.strip())

        if paragraphs:
            return paragraphs

    # ─────────────────────────────────────────────
    # 最终fallback：整个文本作为一个段落
    # ─────────────────────────────────────────────
    return [text] if text.strip() else []


def _plain_article_text(content: str) -> str:
    """Convert stored HTML/plain content to searchable plain text."""
    if not content:
        return ""
    if "<" in content and ">" in content:
        try:
            return html_to_processing_text(content)
        except Exception:
            return BeautifulSoup(content, "html.parser").get_text("\n")
    return content


def _split_article_paragraphs(content: str) -> list:
    text = _plain_article_text(content)
    text = re.sub(r'\r\n?', '\n', text or '')
    blocks = []
    if re.search(r'<\w+[^>]*>', content[:2000] if content else ''):
        soup = BeautifulSoup(content, 'html.parser')
        for node in soup.select('p, h1, h2, h3, h4, h5, h6, li, blockquote, .body-web-import td, .body-web-import th'):
            source_web = node.find_parent(class_='body-web-import') is not None
            if source_web and (
                {'body-web-toc-label', 'body-web-toc-entry'} & set(node.get('class', []))
                or node.find_parent(class_='body-web-toc')
                or node.find(['p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6'])
            ):
                continue
            clean = re.sub(r'\s+', ' ', node.get_text('' if source_web else ' ', strip=not source_web)).strip()
            if not clean:
                continue
            tag = (node.name or '').lower()
            if source_web:
                block_class = 'body-heading' if re.fullmatch(r'h[1-6]', tag) else ''
            else:
                block_class = classify_article_block(clean, source_tag=tag, explicit_heading=tag.startswith('h'))
            blocks.append((clean, block_class))
    else:
        raw_blocks = [b.strip() for b in re.split(r'\n{2,}', text) if b.strip()]
        for raw in raw_blocks:
            lines = [line.strip() for line in raw.split('\n') if line.strip()]
            if len(lines) > 1 and sum(bool(classify_article_block(line)) for line in lines) >= 1:
                candidates = lines
            else:
                candidates = [re.sub(r'\s+', ' ', raw).strip()]
            for clean in candidates:
                blocks.append((clean, classify_article_block(clean)))

    paragraphs = []
    offset = 0
    heading = ""
    for clean, block_class in blocks:
        if is_heading_class(block_class):
            heading = clean[:80]
        # 纯目录标题、元信息和过短装饰符不作为可引用正文段落。
        if block_class in {'body-toc-heading', 'body-document-meta', 'body-meta-line'}:
            continue
        if len(clean) < 2 or not re.search(r'[\u4e00-\u9fffA-Za-z0-9]', clean):
            continue
        start = text.find(clean, offset)
        if start < 0:
            start = offset
        end = start + len(clean)
        paragraphs.append({
            "paragraph_index": len(paragraphs) + 1,
            "text": clean[:4000],
            "char_start": start,
            "char_end": end,
            "heading": heading,
        })
        offset = end
    if not paragraphs and text.strip():
        compact = re.sub(r'\s+', ' ', text).strip()
        for i in range(0, len(compact), 1800):
            chunk = compact[i:i + 1800].strip()
            if chunk:
                paragraphs.append({
                    "paragraph_index": len(paragraphs) + 1,
                    "text": chunk,
                    "char_start": i,
                    "char_end": i + len(chunk),
                    "heading": "",
                })
    return paragraphs


def rebuild_article_paragraphs(conn: sqlite3.Connection, article_id: int, content: str = None) -> int:
    if content is None:
        row = conn.execute("SELECT content FROM articles WHERE id=?", (article_id,)).fetchone()
        if not row:
            return 0
        content = row["content"] or ""
    now = datetime.datetime.now().isoformat()
    paragraphs = _split_article_paragraphs(content)
    conn.execute("DELETE FROM article_paragraphs WHERE article_id=?", (article_id,))
    conn.executemany(
        """
        INSERT INTO article_paragraphs
        (article_id, paragraph_index, text, char_start, char_end, heading, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                article_id,
                p["paragraph_index"],
                p["text"],
                p["char_start"],
                p["char_end"],
                p.get("heading", ""),
                now,
            )
            for p in paragraphs
        ]
    )
    return len(paragraphs)
