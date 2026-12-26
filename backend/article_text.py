"""Extract and normalize text, author names, and structure in imported articles."""

from __future__ import annotations

import hashlib
import logging
import re
from urllib.parse import urlparse

import jieba
from bs4 import BeautifulSoup, ParserRejectedMarkup

from .article_authors import identify_author, page_byline, sanitize_author_name
from .article_structure import classify_article_block


logger = logging.getLogger(__name__)


def clean_ai_summary(raw_summary: str, *, require_outline: bool = True) -> str | None:
    """规范化并检查 AI 摘要，拒绝重复数字、Markdown 符号等退化输出。"""
    summary = (raw_summary or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    summary = re.sub(r"^```(?:markdown|md)?\s*\n?", "", summary, flags=re.IGNORECASE)
    summary = re.sub(r"\n?```$", "", summary).strip()
    summary = re.sub(r"^(?:摘要|文章摘要)：\s*", "", summary)
    prompt_leak_markers = (
        "\nuser\n", "\nassistant\n", "【正文节选】", "【文章标题】",
        "请为以下法律文章生成", "直接给出摘要内容", "不要使用代码块",
    )
    lowered_summary = summary.lower()
    if not summary or (require_outline and not 50 <= len(summary) <= 1000):
        return None
    if any(marker.lower() in lowered_summary for marker in prompt_leak_markers):
        return None

    lines = [line.strip() for line in summary.splitlines() if line.strip()]
    if not lines:
        return None
    noise_lines = [
        line for line in lines
        if not re.search(r"[\u4e00-\u9fffA-Za-z]{2,}", line)
    ]
    if len(noise_lines) >= 4 and len(noise_lines) / len(lines) > 0.2:
        return None

    normalized_lines = [re.sub(r"\s+", "", line) for line in lines]
    if max((normalized_lines.count(line) for line in set(normalized_lines)), default=0) >= 4:
        return None

    ordered_items = re.findall(r"(?m)^\s*\d+[.、]\s*\S+", summary)
    if require_outline and (not ordered_items or not re.search(r"[。！？；）】]$", summary)):
        return None

    compact = re.sub(r"\s+", "", summary)
    if not require_outline:
        # Agent imports use the same prompt-leak safeguards, without the AI panel's outline style.
        if not any(ch.isalpha() for ch in compact) or re.fullmatch(r"(.{1,100}?)\1{3,}", compact):
            return None
        return summary
    meaningful_chars = len(re.findall(r"[\u4e00-\u9fffA-Za-z]", compact))
    if not compact or meaningful_chars / len(compact) < 0.45:
        return None
    return summary


def extract_summary(text: str, max_sentences: int = 5, max_length: int = 500) -> str:
    """
    提取关键句作为摘要，使用改进的TextRank算法，针对法律文章优化。

    策略：
    - 将文本按句号、问号、感叹号分割成句子
    - 优先选择包含法律关键词的句子（如"裁判要旨""争议焦点""法院认为"等）
    - 使用TextRank算法计算句子权重，结合位置权重（开头的句子权重更高）
    - 过滤无关句子（如"编者按""本文"等）
    """
    if re.search(r'<\w+[^>]*>', text[:2000]):
        text = html_to_processing_text(text)

    # 清理多余空白
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    text = re.sub(r'[ \t]+', ' ', text)

    # 分句（保留句末标点）
    sentences = re.split(r'([。！？.!?]+)', text)
    # 重新组合：句子 + 标点
    sentence_list = []
    skip_until_double_newline = False  # 标记是否跳过直到遇到空行
    for i in range(0, len(sentences) - 1, 2):
        sentence = (sentences[i] + sentences[i+1]).strip()
        if len(sentence) <= 8:  # 过滤太短的句子
            continue

        # 检测"编者按"等非核心内容段落
        if re.match(r'^编者按|^按：|^注：|^来源：|^作者：|^未经授权', sentence):
            skip_until_double_newline = True
            continue

        # 如果遇到空行（段间分隔），停止跳过
        if skip_until_double_newline and (not sentences[i] or sentences[i] in ['', '\n']):
            skip_until_double_newline = False

        if not skip_until_double_newline:
            sentence_list.append(sentence)

    if not sentence_list:
        return (text[:max_length] + "……") if len(text) > max_length else text

    # 如果句子数量不多，直接返回
    if len(sentence_list) <= max_sentences:
        summary = ''.join(sentence_list)
        return summary[:max_length] + "……" if len(summary) > max_length else summary

    # 法律文章中的高价值关键词句
    IMPORTANT_PATTERNS = [
        r'裁判要旨', r'争议焦点', r'法院(经审理)?认为', r'本案的争议焦点',
        r'裁判规则', r'裁判观点', r'法官认为', r'判决认为',
        r'法律关系', r'法律后果', r'构成.*违约', r'不构成.*',
        r'应当', r'可以', r'属于', r'不属于',
    ]

    # 计算每个句子的重要性得分
    def calculate_sentence_score(sentence, index, total):
        score = 0

        # 1. 位置权重：开头20%和结尾10%的句子权重更高
        if index < total * 0.2:
            score += 1.5
        elif index > total * 0.9:
            score += 1.0

        # 2. 长度权重：20-100字的句子最合适
        length = len(sentence)
        if 20 <= length <= 100:
            score += 1.0
        elif 10 <= length < 20 or 100 < length <= 150:
            score += 0.5
        elif length > 150:
            score -= 0.5  # 太长可能包含太多无关信息

        # 3. 关键词权重
        for pattern in IMPORTANT_PATTERNS:
            if re.search(pattern, sentence):
                score += 3.0
                break

        # 4. 法律术语权重
        legal_terms = ['合同', '股东', '公司', '法院', '判决', '违约', '赔偿', '责任', '决议', '效力', '出资', '法律']
        for term in legal_terms:
            if term in sentence:
                score += 0.3
                if score > 3.0:  # 防止关键词权重过高
                    break

        # 5. 数字权重：包含日期、金额、法条等
        if re.search(r'\d{4}年|\d+万元|第\d+条', sentence):
            score += 0.2

        # 6. 负面权重：过滤无关句子
        noise_patterns = [
            r'^编者按|^按：', r'^注：', r'^本文', r'^一、基本案情$',
            r'^二、', r'^三、', r'^四、', r'^五、',
            r'^律师|作者：|来源：', r'^未经授权',
        ]
        for pattern in noise_patterns:
            if re.match(pattern, sentence):
                score -= 5.0
                break

        return max(0, score)  # 确保分数非负

    # 计算所有句子的初始分数
    sentence_scores = [
        calculate_sentence_score(s, i, len(sentence_list))
        for i, s in enumerate(sentence_list)
    ]

    # 使用分数最高的句子进行TextRank迭代（而不是对所有句子都计算）
    # 只选择分数前60%的句子参与TextRank计算，提高效率
    top_count = max(min(len(sentence_list) * 3 // 5, 30), max_sentences * 2)
    top_indices = sorted(range(len(sentence_scores)), key=lambda i: sentence_scores[i], reverse=True)[:top_count]
    top_indices_set = set(top_indices)

    # 分词并计算句子向量（只对候选句子）
    def tokenize(sentence):
        words = jieba.lcut(sentence)
        # 过滤停用词和单字
        stopwords = {'的', '了', '在', '是', '我', '有', '和', '就', '不', '人', '都', '一', '一个', '上', '也', '很', '到', '说', '要', '去', '你', '会', '着', '没有', '看', '好', '自己', '这', '那', '它', '或', '但', '因', '为', '等', '及', '与', '或', '而', '以及', '及其', '其中', '此外', '另外', '同时', '因此', '所以', '然而', '但是', '不过', '虽然', '尽管', '如果', '只要', '只有', '除非', '无论', '即使', '因为', '由于', '为了', '以便', '以免', '使得', '让', '使', '对', '对于', '关于', '把', '被', '给', '向', '往', '从', '在', '于', '自', '至', '到', '当', '比', '跟', '同', '和', '跟', '与', '及', '或', '或者', '还是', '和', '与', '及'}
        return [w for w in words if len(w) > 1 and w not in stopwords]

    candidate_indices = list(top_indices_set)
    candidate_sentences = [sentence_list[i] for i in candidate_indices]
    sentence_words = [tokenize(s) for s in candidate_sentences]

    # 计算候选句子之间的相似度
    def sentence_similarity(words1, words2):
        if not words1 or not words2:
            return 0
        set1, set2 = set(words1), set(words2)
        intersection = set1 & set2
        if not intersection:
            return 0
        # Jaccard相似度
        return len(intersection) / (len(set1) + len(set2) - len(intersection))

    n = len(candidate_indices)
    if n > max_sentences:
        # 构建相似度矩阵
        similarity_matrix = [[0] * n for _ in range(n)]
        for i in range(n):
            for j in range(n):
                if i != j:
                    similarity_matrix[i][j] = sentence_similarity(sentence_words[i], sentence_words[j])

        # TextRank算法计算句子权重
        d = 0.85  # 阻尼系数
        scores = [1.0] * n
        max_iter = 30
        tolerance = 1e-6

        for _ in range(max_iter):
            new_scores = []
            for i in range(n):
                row_sum = sum(similarity_matrix[i][j] for j in range(n) if i != j)
                if row_sum == 0:
                    new_score = 1 - d
                else:
                    new_score = (1 - d) + d * sum(
                        similarity_matrix[i][j] * scores[j] / row_sum
                        for j in range(n) if i != j
                    )
                new_scores.append(new_score)

            # 检查收敛
            if max(abs(new_scores[i] - scores[i]) for i in range(n)) < tolerance:
                break
            scores = new_scores

        # 将TextRank分数和初始位置分数结合
        final_scores = []
        for idx, textrank_score in enumerate(scores):
            original_idx = candidate_indices[idx]
            combined_score = textrank_score * 0.6 + sentence_scores[original_idx] * 0.4
            final_scores.append((original_idx, combined_score))

        # 选择权重最高的top-N句子
        final_scores.sort(key=lambda x: x[1], reverse=True)
        top_indices = [x[0] for x in final_scores[:max_sentences]]
    else:
        top_indices = candidate_indices[:max_sentences]

    top_indices = sorted(top_indices)  # 按原文顺序排序

    # 拼接摘要
    summary = ''.join(sentence_list[i] for i in top_indices)

    # 限制总长度
    if len(summary) > max_length:
        # 尝试在句号处截断
        last_period = summary.rfind('。')
        if last_period > max_length * 0.8:
            summary = summary[:last_period + 1]
        else:
            summary = summary[:max_length]
        summary = summary.rstrip('……') + "……"

    return summary.strip() or (text[:max_length] + "……" if len(text) > max_length else text)


def extract_title_from_text(text: str, fallback: str = "未命名文章") -> str:
    """从文本中提取标题（首行或首句）。

    对 OCR 扫描件：智能过滤"签发人"、"等级"、"日期"等文头信息，
    从剩余文本中找到真正的标题行（如"关于...的通知"、"关于...的意见"）。
    """
    lines = [l.strip() for l in text.split('\n') if l.strip()]
    if not lines:
        return fallback

    # 合并前几行为一个字符串，尝试用正则提取法规文件标题
    head_text = '\n'.join(lines[:5])
    # 法规/公文常见标题格式："关于...的通知/意见/规定/公告/批复/纪要"
    title_match = re.search(
        r'(关于[^\n，。；]{5,60}?(?:的通知|的意见|的规定|的公告|的批复|的纪要|的决定|的若干意见|的若干规定|的解释|的解答))',
        head_text
    )
    if title_match:
        title = title_match.group(1)
        return title

    # 普通文档：取首行
    first = lines[0]
    if len(first) <= 80:
        return first
    return first[:80]


def _extract_pdf_title(doc_title_full: str, content: str, fallback: str) -> str:
    """从 PDF 中提取标题。

    优先级：
    1. doc_title_full 本身像法规标题 → 直接使用
    2. 从正文内容中用 extract_title_from_text 提取
    3. 使用 fallback（文件名）
    """
    if doc_title_full:
        # 法规标题特征：包含"关于...的"结构 或 以发文机关开头
        law_title_match = re.search(
            r'(关于[^\n，。；]{5,60}?(?:的通知|的意见|的规定|的公告|的批复|的纪要|的决定|的若干意见|的若干规定|的解释|的解答|的复函|的函|的答复))',
            doc_title_full
        )
        if law_title_match:
            return law_title_match.group(1)
        # 以常见发文机关开头且长度合理（>8字）→ 也是标题
        gov_orgs = ['最高人民法院', '最高人民检察院', '全国人大', '全国人大常委会',
                     '国务院', '国家税务总局', '财政部', '司法部', '公安部',
                     '中国人民银行', '中国银保监会', '中国证监会', '国家市场监督管理总局',
                     '国家发展改革委', '人力资源社会保障部', '住房城乡建设部', '自然资源部',
                     '海关总署', '国家外汇管理局', '全国人大常委会法工委']
        for org in gov_orgs:
            if doc_title_full.startswith(org) and len(doc_title_full) > 8:
                return doc_title_full
    # 降级到从正文提取
    return extract_title_from_text(content, fallback)


def clean_article_text_noise(text: str) -> str:
    """清理网页正文抽取时混入的站点导航、编辑器标记和装饰图片占位。"""
    if not text:
        return ""

    text = text.replace('\r\n', '\n').replace('\r', '\n').replace('\xa0', ' ')
    text = re.sub(r'[\u200b-\u200f\u202a-\u202e\u2060\ufeff]', '', text)
    text = re.sub(r'ewebeditor:page\s+title="[^"]*"', '\n\n', text, flags=re.I)
    text = re.sub(r'/ewebeditor:page\s+title="[^"]*"', '\n\n', text, flags=re.I)
    text = re.split(r'\n\s*/?ewebeditor:page\b', text, maxsplit=1, flags=re.I)[0]

    cleaned_blocks = []
    for raw_block in re.split(r'\n{2,}', text):
        block = re.sub(r'[ \t]+', ' ', raw_block).strip()
        if not block:
            continue

        # 站点 logo、专题图、二维码等装饰图片不应进入正文；正文图片多为绝对 URL 或 data URL。
        block = re.sub(r'\[图片:\s*(?:/[^]]*|[^]]*(?:logo|wsfbt|banner|nav|qrcode|qr|wxcode)[^]]*)\]', '', block, flags=re.I).strip()
        if not block:
            continue
        img_match = re.fullmatch(r'\[图片:\s*([^\]]+)\]', block)
        if img_match:
            src = img_match.group(1).strip()
            if src.startswith('/') or re.search(r'(logo|wsfbt|banner|nav|qrcode|qr|wxcode)', src, re.I):
                continue

        compact = re.sub(r'\s+', '', block)
        nav_phrases = (
            '首页最高检新闻地方动态',
            '通知公告直播访谈',
            '图片专题法律规章',
        )
        if any(phrase in compact for phrase in nav_phrases):
            continue
        if re.fullmatch(r'(首页|新闻|地方动态|通知公告|直播访谈|图片专题|法律规章|权威发布){2,}', compact):
            continue
        if compact in {'权威发布', '图片专题', '通知公告', '直播访谈'}:
            continue

        cleaned_blocks.append(block)

    return '\n\n'.join(cleaned_blocks).strip()


def html_to_processing_text(content: str) -> str:
    """把入库 HTML 转成用于摘要、打标和有效性判断的纯正文。"""
    if not content:
        return ""
    text = content
    if re.search(r'<\w+[^>]*>', text[:2000]):
        try:
            soup = BeautifulSoup(text, 'html.parser')
            for tag in soup(['script', 'style', 'noscript', 'iframe', 'svg', 'button', 'form']):
                tag.decompose()
            # 图片和图片容器只用于正文展示，不参与摘要/打标，避免 URL、alt、样式污染文本。
            for tag in soup.select('.body-image, img, figure, figcaption, picture'):
                tag.decompose()
            if soup.select_one('.body-web-import'):
                # Keep inline words together and break at actual block boundaries.
                for node in soup.select('div,p,li,h1,h2,h3,h4,h5,h6,blockquote,pre,table,tr,td,th,br,hr'):
                    node.insert_before('\n')
                    node.insert_after('\n')
                text = soup.get_text()
            else:
                text = soup.get_text('\n')
        except (ParserRejectedMarkup, ValueError, RecursionError):
            text = re.sub(r'<[^>]+>', '\n', text)

    text = re.sub(r'https?://\S+', '', text)
    text = re.sub(r'\bdata:image/[^ \n]+', '', text, flags=re.I)
    text = re.sub(r'[ \t]+', ' ', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return clean_article_text_noise(text).strip()


def text_to_article_html(text: str) -> str:
    """把浏览器渲染得到的纯文本转成知识库正文 HTML。"""
    if not text:
        return ""
    import html as html_module
    text = clean_article_text_noise(text)
    paragraphs = []
    for raw_line in text.splitlines():
        line = re.sub(r'[ \t]+', ' ', raw_line).strip()
        if not line:
            continue
        escaped = html_module.escape(line)
        # 浏览器 innerText 已经按页面块级结构给出换行，保留这些边界比再次智能拆分更可靠。
        block_class = classify_article_block(line)
        class_attr = f' class="{block_class}"' if block_class else ''
        paragraphs.append(f'<p{class_attr}>{escaped}</p>')
    return '\n'.join(paragraphs)


def is_meaningful_article_text(text: str, min_len: int = 50) -> bool:
    """判断文本是否足以作为可检索正文，过滤纯符号/图片说明/抓取噪声。"""
    if not text:
        return False
    compact = re.sub(r'\s+', '', text)
    chinese_count = len(re.findall(r'[\u4e00-\u9fff]', compact))
    if chinese_count < min_len:
        return False
    d_noise_count = len(re.findall(r'D[，。,.、]?', compact))
    if d_noise_count >= 12 and d_noise_count > chinese_count * 0.25:
        return False
    latin_count = len(re.findall(r'[A-Za-z]', compact))
    if latin_count > max(120, chinese_count * 1.2):
        return False
    # 微信图片型文章失败时常只剩 D、标点和少量词，中文占比会异常低。
    visible_chars = re.sub(r'[\s，。！？、；：,.!?;:<>/=\"\'\-_\dA-Za-z]', '', compact)
    return len(visible_chars) >= max(12, min_len // 3)


def ensure_meaningful_weixin_content(content: str, url: str = "") -> str:
    """微信公众号正文质量闸门：拒绝只抓到装饰图、尾图或 OCR 乱码的结果。"""
    text = html_to_processing_text(content)
    compact = re.sub(r'\s+', '', text)
    decorative_words = ("来源：", "本文仅供交流学习", "END", "指导性案例", "欢迎分享到朋友圈")
    decorative_hits = sum(1 for word in decorative_words if word in compact)
    image_count = len(re.findall(r'<img\b', content or '', flags=re.I))
    text_len = len(re.findall(r'[\u4e00-\u9fff]', compact))

    # 常见失败形态：只抓到来源说明、尾部装饰图或图片容器。
    if image_count and text_len < 180 and decorative_hits >= 1:
        raise Exception(
            "微信公众号正文抓取质量不足，当前结果像是只抓到了来源说明或尾部图片。"
            "请确认后端已重启到最新版本；如果仍失败，可复制网页正文后用粘贴/文件方式导入。"
        )

    if is_meaningful_article_text(text, min_len=120):
        return text
    image_hint = "，页面返回内容主要是图片或装饰元素" if '<img' in (content or '') else ""
    raise Exception(
        f"微信公众号正文抓取质量不足{image_hint}。请确认后端已重启到最新版本；"
        "如果仍失败，可复制网页正文后用粘贴/文件方式导入。"
    )


def normalize_content(text: str) -> str:
    """
    基于文本内容的智能分段算法。

    核心策略：
    1. 首先按HTML提取的原始段落分隔（\\n\\n）切分成块
    2. 对每个段落块进行智能再分段：
       - 检测章节标题（一、二、三、1. 2. 3.等）
       - 检测连续短句（句号结尾的句子过多时自动分段）
       - 检测语义边界（关联词转折、话题转换）
       - 检测过长段落（超过300字时寻找合理切分点）
    3. 过滤噪音段落
    """
    # ── HTML 安全网：如果输入包含原始HTML标签，先用 extract_text_with_structure 提取纯文本 ──
    # 这是兜底保护，确保无论上游传入什么格式，最终都是结构化纯文本
    if re.search(r'<\w+[^>]*>', text[:1000]):
        try:
            soup = BeautifulSoup(text, 'html.parser')
            # 优先找正文容器
            for sel in ['.article-content', '.article-body', '.content', '.post-content',
                        '.news-content', '.detail-content', '.TRS_Editor', '.zoom',
                        'article', '.main-content', 'body']:
                el = soup.select_one(sel)
                if el and len(el.get_text(strip=True)) > 200:
                    text = extract_text_with_structure(el)
                    break
            else:
                # 没有找到合适的容器，用 body 兜底
                text = extract_text_with_structure(soup.body if soup.body else soup)
            logger.debug("Article HTML converted to text, length=%d", len(text))
        except (ParserRejectedMarkup, ValueError, RecursionError) as e:
            logger.debug("Article HTML conversion failed, using original text (%s)", type(e).__name__)

    # Step 1: 统一换行符、清理网页噪音，并按原始HTML段落切分
    text = clean_article_text_noise(text)
    raw_blocks = re.split(r'\n{2,}', text)

    # Step 1.5: 尊重上游已经给出的段落边界。
    #
    # 旧逻辑会把所有不足 8 字的块无条件粘到下一块，这会破坏“目录”、
    # 章节标题、署名和 Word 原生分段。只修复可以明确判定的拆字标签，
    # 其他空行/双换行一律视为作者或来源给出的真实分段。
    blocks = [blk.strip() for blk in raw_blocks if blk.strip()]
    split_labels = {
        ("摘", "要"): "摘要", ("摘", "要："): "摘要：",
        ("关", "键词"): "关键词", ("关键", "词"): "关键词",
        ("目", "录"): "目录", ("引", "言"): "引言",
        ("结", "语"): "结语", ("结", "论"): "结论",
    }
    merged_blocks = []
    i = 0
    while i < len(blocks):
        current = blocks[i]
        if i + 1 < len(blocks):
            key = (re.sub(r'\s+', '', current), re.sub(r'\s+', '', blocks[i + 1]))
            if key in split_labels:
                merged_blocks.append(split_labels[key])
                i += 2
                continue
        merged_blocks.append(current)
        i += 1

    # Step 2: 保守恢复段落。来源已有的双换行是最高可信边界；块内单换行
    # 可能是 PDF/OCR 的物理折行，只在没有句末标点、也不是结构行时合并。
    final_paragraphs = []

    for block in merged_blocks:
        lines = [l.strip() for l in block.split('\n') if l.strip()]
        if not lines:
            continue
        current = ""

        def flush_current():
            nonlocal current
            if current.strip():
                final_paragraphs.append(current.strip())
            current = ""

        for line in lines:
            block_class = classify_article_block(line)
            if block_class:
                flush_current()
                final_paragraphs.append(line)
                continue

            if current and re.search(r'[。！？；;：:]$', current):
                flush_current()
            if current:
                separator = ' ' if re.search(r'[A-Za-z0-9]$', current) and re.match(r'^[A-Za-z0-9]', line) else ''
                current += separator + line
            else:
                current = line
            if re.search(r'[。！？]$', current):
                flush_current()
        flush_current()

    # 修复来源把标点或谓语另起一行造成的明确断句残片。
    repaired_paragraphs = []
    for paragraph in final_paragraphs:
        if repaired_paragraphs and re.match(r'^[，,；;。！？?!、]', paragraph):
            repaired_paragraphs[-1] += paragraph
            continue
        repaired_paragraphs.append(paragraph)
    final_paragraphs = repaired_paragraphs

    # Step 3: 过滤噪音段落
    NOISE_RE = re.compile(r'^[\d\s\-\|·•◆▪※★☆○●\[\]【】]*$')
    filtered_paragraphs = []
    for p in final_paragraphs:
        stripped = p.strip()
        if not stripped:
            continue
        # 过滤：3字以内且不含中文
        if len(stripped) <= 3 and not re.search(r'[\u4e00-\u9fff]', stripped):
            continue
        # 过滤：纯符号/数字噪音行
        if NOISE_RE.match(stripped) and len(stripped) <= 10:
            continue
        filtered_paragraphs.append(stripped)

    # Step 3.5: 只移除相邻且完全相同的段落。不得在段内用重复正则
    # 改写文字，因为法律名称、主体名称也可能合法连续重复。
    final_deduped_paragraphs = []
    prev_paragraph = None
    for p in filtered_paragraphs:
        if p != prev_paragraph:
            final_deduped_paragraphs.append(p)
            prev_paragraph = p
    filtered_paragraphs = final_deduped_paragraphs

    # Step 4: 清理孤立标点段落
    # 移除开头或结尾的孤立标点片段（1-3个标点符号的段落）
    # 例如："，" 或 "。" 或 "》，" 不应单独成段，应合并到前后段落中
    cleaned = []
    for p in filtered_paragraphs:
        stripped = p.strip()
        # 孤立标点判断：仅含中文标点，1-3个字符
        if re.fullmatch(r'^[，。；：、！？""''（）【】《》「」『』]{1,3}$', stripped):
            if cleaned:
                # 合并到前一段末尾
                cleaned[-1] = cleaned[-1] + stripped
        else:
            cleaned.append(p)
    filtered_paragraphs = cleaned

    # Step 5: 用双换行重新拼合
    return '\n\n'.join(filtered_paragraphs)


# 块级标签：遇到这些标签时应该产生段落分隔（用双换行标记）
BLOCK_TAGS = {
    'p', 'div', 'section', 'article', 'blockquote',
    'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
    'li', 'dt', 'dd', 'tr', 'td', 'th',
    'br',
}


def extract_text_with_structure(element) -> str:
    """
    提取文本并保留段落结构，支持图片提取。

    核心策略：
    - 用显式栈（迭代）遍历DOM，彻底避免 RecursionError（深嵌套HTML可超过1000层）
    - 遇到段落级标签（p, h1-6, li等）时输出双换行
    - 遇到图片时插入[图片: URL]标记
    - 保持原始段落结构，不合并
    - 跳过文章开头的元数据区域（作者简介、相关阅读等）
    - 注意: section标签主要用于布局（如微信公众号），不应该产生段落分隔，但仍需遍历其子元素
    """
    from bs4 import Tag, NavigableString

    # 块级段落标签（这些标签关闭时会插入双换行）
    # 注意: section标签主要用于布局（如微信公众号），不应该产生段落分隔
    PARAGRAPH_TAGS = {'p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'li', 'th', 'td'}
    # 要完全跳过的标签（不提取内容）
    SKIP_TAGS = {'script', 'style', 'noscript', 'iframe'}

    result_parts = []

    # 迭代栈：每条目为 (node, is_close)
    # is_close=True 表示"正在关闭该节点"（用于段落后插入双换行）
    stack = [(element, False)]

    while stack:
        node, is_close = stack.pop()

        # ── 关闭事件：段落级标签结束时插入双换行 ──
        if is_close:
            # 只有段落级标签需要关闭事件
            if result_parts and result_parts[-1] not in ('\n\n', ''):
                result_parts.append('\n\n')
            continue

        # ── 文本节点 ──
        if isinstance(node, NavigableString):
            text = str(node).strip()
            if text:
                if '\n\n' in text:
                    parts = re.split(r'\n{2,}', text)
                    for i, part in enumerate(parts):
                        part = part.strip()
                        if part:
                            result_parts.append(part)
                        if i < len(parts) - 1:
                            result_parts.append('\n\n')
                else:
                    if (result_parts and result_parts[-1] not in ('\n\n', '')
                            and re.search(r'[A-Za-z0-9]$', result_parts[-1])
                            and re.match(r'^[A-Za-z0-9]', text)):
                        result_parts.append(' ')
                    result_parts.append(text)
            continue

        if not isinstance(node, Tag):
            continue

        tag_name = node.name.lower() if node.name else ''

        # ── 跳过无关标签 ──
        if tag_name in SKIP_TAGS:
            continue

        # ── 图片标签 ──
        if tag_name == 'img':
            src = node.get('data-src') or node.get('src')
            if src:
                result_parts.append(f"[图片: {src}]")
                result_parts.append('\n\n')
            continue

        # ── 换行标签：<br> 作为段落分隔 ──
        # 中国法院网等政府网站常用 <br> 分隔大型段落内的子章节
        if tag_name == 'br':
            # 只有当前面已经有内容时才插入双换行（避免开头多余空行）
            if result_parts and result_parts[-1] != '\n\n':
                result_parts.append('\n\n')
            continue

        # ── 段落级标签：先压入关闭事件，再逆序压入子节点 ──
        # 布局 div 不应天然制造段落；只有不再包含其他块级子节点的叶子 div
        # 才按段落处理，避免多层网页容器把同一正文切成大量碎片。
        is_leaf_div = tag_name == 'div' and node.find(
            ['p', 'div', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'li', 'table'],
            recursive=True,
        ) is None
        if tag_name in PARAGRAPH_TAGS or is_leaf_div:
            children = list(node.children)
            if children:
                # 关闭事件（最后执行）
                stack.append((node, True))
                # 子节点逆序入栈（保证先进先出顺序）
                for child in reversed(children):
                    stack.append((child, False))
        else:
            # 非段落级标签：直接展开子节点
            children = list(node.children)
            for child in reversed(children):
                stack.append((child, False))

    # 拼接结果
    full_text = ''.join(result_parts)

    # 清理：连续多个双换行合并为一个
    full_text = re.sub(r'\n{3,}', '\n\n', full_text)

    # 去重：移除连续重复的段落/文本块
    # 例如："结论\n\n结论\n\n结论" -> "结论"
    blocks = full_text.split('\n\n')
    deduped_blocks = []
    prev_block = None
    for block in blocks:
        if block != prev_block:
            deduped_blocks.append(block)
            prev_block = block
    full_text = '\n\n'.join(deduped_blocks)

    # 清理开头和结尾的换行
    full_text = full_text.strip()

    # ── 跳过前端元数据区域 ─────────────────────────────
    # 检测并跳过"作者简介""相关阅读""编者按"等元数据
    # 找到第一个真正的正文段落（通常以"摘要""关键词""导语""一、"等开头，或超过100字）
    blocks = full_text.split('\n\n')
    if len(blocks) > 5:  # 至少有5个段落才考虑跳过元数据
        # 元数据标记（这些块本身不是正文）
        META_KEYWORDS = ['作者简介', '相关阅读', '栏目介绍', '编辑团队', '本期校对',
                        '栏目主持人', '投稿邮箱', '订阅', '关注', '扫码', '点击名片',
                        '本栏目由', '本文由', '文章来源', '转载自', '推荐阅读']

        # 正文开头信号（遇到这些标记后开始保留内容）
        content_indicators = ['摘要', '关键词', '目次', '编者按', '导语', '引言',
                             '裁判要旨', '法院观点', '本院认为', '基本案情', '裁判理由',
                             '裁判结果', '争议焦点', '典型意义',
                             '一、', '二、', '三、', '四、', '五、', '六、',
                             '（一）', '（二）', '（三）', '（四）', '（五）',
                             '1.', '2.', '3.', '4.', '5.',
                             '第[一二三四五六七八九十]+[章节条款部分]', '前言', '序言']

        # 从第一个正文开头信号开始保留内容
        content_start_idx = -1
        for i, block in enumerate(blocks):
            # 检查是否是正文开头信号
            is_content_start = False
            for ci in content_indicators:
                if re.search(ci, block):
                    is_content_start = True
                    break

            # 正文长段落（>100字）也认为是正文开头
            if len(block) > 100:
                is_content_start = True

            if is_content_start:
                content_start_idx = i
                break

        if content_start_idx >= 0:
            # 从正文开头开始保留，同时跳过纯元数据块
            final_blocks = []
            for block in blocks[content_start_idx:]:
                # 检查是否是元数据块（要跳过）
                is_meta = False
                for kw in META_KEYWORDS:
                    if kw in block:
                        is_meta = True
                        break

                if not is_meta:
                    final_blocks.append(block)

            # ── 跳过末尾元数据 ─────────────────────────────
            # 过滤末尾的推荐阅读、期刊信息、二维码等内容
            # 识别末尾元数据的特征：
            # 1. 包含期刊信息（如"《现代法学》2015年第5期"）
            # 2. 包含"推荐阅读"相关关键词
            # 3. 短段落且不包含正文特征词
            end_meta_keywords = ['期刊', '卷', '推荐阅读', '往期回顾',
                                '扫码关注', '点击名片', '长按识别', '二维码', '微信公众号',
                                '欢迎关注', '订阅号', '服务号', '原创', '转载', '文章来源']

            # 从后往前查找,找到连续的元数据段落
            content_end_idx = len(final_blocks)
            consecutive_meta_count = 0

            for i in range(len(final_blocks) - 1, -1, -1):
                block = final_blocks[i]
                # 检查是否是元数据特征
                is_end_meta = False
                for kw in end_meta_keywords:
                    if kw in block:
                        is_end_meta = True
                        break

                # 短段落（<100字）且包含期刊引用模式，认为是元数据
                # 只匹配明确的期刊引用："《刊名》年份年第期" 或 "第X卷第X期"
                # 不匹配普通正文中的书名号引用（如"《解释》"、"《公司法》"）
                if len(block) < 100 and re.search(r'《[^》]+》\s*\d{4}\s*年|第\d+卷|总第\d+期', block):
                    is_end_meta = True

                # 精确匹配期刊期号模式（如"第5期"、"2026年第3期"），不误匹配"起诉期限"中的"期"
                if len(block) < 100 and re.search(r'第\d+期|总第\d+期', block):
                    is_end_meta = True

                # 短段落（<30字）且以"■"开头（推荐阅读标题）,认为是元数据
                if len(block) < 30 and block.startswith('■'):
                    is_end_meta = True

                if is_end_meta:
                    consecutive_meta_count += 1
                else:
                    # 遇到非元数据段落,检查是否已经累计了足够的连续元数据
                    if consecutive_meta_count >= 2:
                        # 至少有2段连续元数据,截断到正文结尾
                        content_end_idx = i + 1
                        break
                    else:
                        # 元数据不足2段,继续往前查找
                        consecutive_meta_count = 0

            # 只保留正文部分
            final_blocks = final_blocks[:content_end_idx]

            full_text = '\n\n'.join(final_blocks)

    return full_text


def extract_author(soup, content: str, url: str = "") -> str:
    """Compatibility entry for articles whose metadata is still in the full page."""
    heading = soup.select_one("#activity-name, h1") or soup.select_one("meta[property='og:title'], title")
    title = (heading.get("content") or heading.get_text(strip=True)) if heading else ""
    return identify_author(title, html_to_processing_text(content), url, **page_byline(soup, url)).name


def compute_hash(text: str) -> str:
    return hashlib.md5(text.encode('utf-8')).hexdigest()


def _valid_explore_original(url: str) -> bool:
    try:
        parsed = urlparse(url)
        return (parsed.scheme in ("https", "http") and bool(parsed.hostname)
                and parsed.username is None and parsed.password is None)
    except (AttributeError, TypeError, ValueError):
        return False


def _find_explore_article(conn, url: str, content: str = "") -> int | None:
    row = conn.execute("SELECT id FROM articles WHERE source_url=? ORDER BY id DESC LIMIT 1", (url,)).fetchone()
    if row is None and content:
        row = conn.execute("SELECT id FROM articles WHERE source_hash=? AND content=?",
                           (compute_hash(content[:2000]), content)).fetchone()
    return row[0] if row else None
