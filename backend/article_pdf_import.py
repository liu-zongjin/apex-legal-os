"""Read PDF text and render page-preserving article imports."""

from __future__ import annotations

import asyncio
import html
import json
import os
import re
import shutil
import uuid
from pathlib import Path
from typing import Any, List

from fastapi import HTTPException

from .article_structure import classify_article_block
from .article_text import _extract_pdf_title, extract_title_from_text, normalize_content


def _strip_pdf_header(line: str, doc_title_prefix: str = '', doc_title_full: str = '') -> str:
    """去除 PDF 行中的页眉/页码部分，返回实际内容（可能为空字符串表示整行是页眉）。

    典型形式（四种）：
    1. "1/5国家税务总局..." → 去掉 "1/5"，返回 "国家税务总局..."
       若去掉后剩余内容与文档标题相同，则整行视为页眉，返回 ""
    2. "1 / 5国家税务总局..." → 同上（兼容空格）
    3. "2/42．区县级主管..." → 去掉 "2/4"，返回 "2．区县级主管..."
    4. 纯标题重复行（无页码） → 返回 ""
    """
    # 形如 "2/5..." 或 "2 / 5..." 的行：去掉页码前缀
    m = re.match(r'^(\d+\s*/\s*\d+)(.*)', line)
    if m:
        rest = m.group(2).strip()
        # 剩余内容是文档标题重复 → 纯页眉，丢弃
        if doc_title_prefix and rest.startswith(doc_title_prefix[:10]):
            return ''
        if not rest:
            return ''
        return rest
    # 纯标题重复行（无页码前缀）：整行内容与文档标题完全相同
    if doc_title_full and line == doc_title_full:
        return ''
    # 也处理标题被跨行截断后续部分：例如第一页 "1/5文件标题前半\n后半标题"
    # 如果行内容是标题后缀（前15字命中标题中间某段），且行长度 < 30，视为页眉碎片
    if doc_title_full and len(line) < 30 and doc_title_full.find(line) > 0:
        return ''
    return line


def _merge_pdf_page_text(page_text: str, doc_title_prefix: str = '', doc_title_full: str = '') -> tuple:
    """PDF 物理行合并：将 PDF 提取的碎片行智能拼合成段落。

    策略：
    0. 页眉/页码行（"2/5文件标题..."）→ 去掉页码前缀，仅保留有效内容
    0.5 文头元数据（"时效性：/发文机关：/文号：/发文日期：/施行日期：/效力级别："等）
        → 识别并收集为文头信息行，后续拼到正文最前面（每条信息一行）
    1. 空行 → 段落边界（flush 当前 buf）
    2. 以句末标点（。！？.!?）结尾 → 段落结束（flush）
    3. 行尾是半角连字符 → 去掉连字符，直接拼入下一行（跨行断词）
    4. 当前行以段落起始标记开头（一、二、三、摘要:等）→ 先 flush，再开新段
    5. 当前行 < 8 字且下一行非空 → 词内物理换行，直接无空格拼接
    6. 其他：直接拼入下一行（中文排版通常无词间空格）

    返回：(合并后的正文文本, 文头信息列表)
    """
    SENT_END = re.compile(r'[\u3002\uff01\uff1f\.!?]\s*$')
    # 法规文件常见段落起始标记（中文数字标题 + 数字编号标题 + 学术标记）
    SECTION_START = re.compile(
        r'^(摘[\u3000\s]*要|关键[\u3000\s]*词|目[\u3000\s]*次|'
        r'[一二三四五六七八九十百]+[、。]|引言|前言|结语|参考文献|致谢|附录)'
    )
    # 法律文件文头元数据标签（常见于法规/公告类PDF）
    # 两种格式：1) 标签独占一行："时效性：\n"  2) 标签值同行："时效性：现行有效"
    META_LABEL = re.compile(
        r'^(时效性|发文机关|文号|发文日期|施行日期|效力级别|发布日期|实施日期|'
        r'发文字号|制定机关|批准机关|批准日期|公布日期|修改日期|'
        r'主题分类|法规类别|时效状态|来源|字号)\s*[：:]'
    )
    lines = page_text.split('\n')
    processed = [line.strip() for line in lines]

    buf = []
    paragraphs = []
    n = len(processed)

    # 文头元数据收集状态
    in_meta_block = False   # 是否处于文头元数据区域内
    meta_lines = []         # 收集的文头信息行（每条"标签：值"一行）
    meta_label_buf = ''     # 当前正在收集的标签名（等下一行的值来拼接）

    for i, s in enumerate(processed):
        if not s:
            # 空行 → 段落边界
            if buf:
                paragraphs.append(''.join(buf))
                buf = []
            # 空行也结束文头元数据区域
            if in_meta_block:
                in_meta_block = False
                meta_label_buf = ''
            continue

        # 策略0：去除页眉/页码部分
        s = _strip_pdf_header(s, doc_title_prefix, doc_title_full)
        if not s:
            continue

        # ── 策略0.5：文头元数据检测与收集 ──
        # 检测连续的"标签：值"对模式（如"时效性：\n现行有效\n发文机关：\n..."）
        if META_LABEL.match(s):
            if not in_meta_block:
                in_meta_block = True
                # 如果之前 buf 中有内容，先 flush（如文头前的大标题残片）
                if buf:
                    buf_text = ''.join(buf)
                    if re.search(r'[\u4e00-\u9fffA-Za-z0-9]', buf_text):
                        paragraphs.append(buf_text)
                    buf = []
            # 判断标签行是否已经包含值（如"时效性：现行有效"）
            label_value_m = re.match(r'^(.+?)[：:]\s*(.+)$', s)
            if label_value_m and label_value_m.group(2).strip():
                # 标签和值在同一行，直接收集
                meta_lines.append(s)
            else:
                # 标签和值分行（标签在当前行，值在下一行）
                meta_label_buf = s.rstrip('：:')
            continue

        if in_meta_block:
            # 如果有等待值的标签，将当前行作为值拼接
            if meta_label_buf:
                meta_lines.append(f'{meta_label_buf}：{s}')
                meta_label_buf = ''
                continue
            # 在文头区域内，检查是否仍是元数据值行
            # 值行特征：较短（< 30字），紧跟标签行，不含正文标记
            # 退出条件：遇到正文特征行
            if (len(s) <= 30
                    and not SECTION_START.match(s)
                    and not re.match(r'^《', s)  # 不以书名号开头（引用法规）
                    and not re.match(r'^[（(]', s)  # 不以括号开头
                    and not re.search(r'[\u3002\uff01\uff1f]', s)  # 不含句末标点
                    and not re.match(r'^[^，。；：！？\s]{6,}', s)  # 不以长连续文字开头（>5字的正文句）
                    ):
                # 仍然在文头区域，但不记录（未匹配标签的非结构化短行）
                continue
            else:
                # 遇到正文内容，结束文头区域
                in_meta_block = False
                meta_label_buf = ''

        # 策略4：明确的标题、列表、元信息或传统段落标记开始新段。
        if (SECTION_START.match(s)
                or classify_article_block(s)
                or re.match(r'^第[一二三四五六七八九十百千零〇两\d]+条(?:\s|\u3000|$)', s)) and buf:
            paragraphs.append(''.join(buf))
            buf = []

        # 行尾半角连字符：跨行断词，去掉连字符直接拼
        if s.endswith('-'):
            buf.append(s[:-1])
            continue

        # 策略2：以句末标点结尾 → flush
        if SENT_END.search(s):
            buf.append(s)
            paragraphs.append(''.join(buf))
            buf = []
            continue

        # 策略5：当前行极短（< 8字），且下一行非空 → 词内物理换行，直接无空格拼接
        next_s = processed[i + 1] if i + 1 < n else ''
        if len(s) < 8 and next_s:
            buf.append(s)
            continue

        # 策略6：一般情况，直接拼入（中文排版无词间空格）
        buf.append(s)

    if buf:
        paragraphs.append(''.join(buf))

    return '\n\n'.join(p for p in paragraphs if p), meta_lines


def _cross_page_join(page_texts: list) -> str:
    """跨页段落拼接：当上一页末段和下一页首段都没有句末标点时，拼接为同一段。

    PDF/OCR 按页处理时，一段文字可能被页面底部截断，下一页顶部继续。
    本函数检测这种情况并将截断的段落重新拼接。

    page_texts: 每页合并后的文本（'\n\n'分隔的段落字符串），可能包含空字符串。
    返回: 合并后的完整文本。
    """
    if not page_texts:
        return ''

    # 将每页文本拆成段落列表
    all_paras = []
    for pt in page_texts:
        if not pt or not pt.strip():
            continue
        paras = [p.strip() for p in pt.split('\n\n') if p.strip()]
        all_paras.extend(paras)

    if not all_paras:
        return ''

    # 从后向前扫描，如果当前段落不以句末标点结尾，且下一个段落也不以段落起始标记开头，
    # 则将两者拼接（跨页截断的特征）
    END_PUNCT = re.compile(r'[。！？.!?…」）》\u201d]$')

    # 段落起始标记（新一节、新条款的开头）
    SECTION_START = re.compile(
        r'^(一|二|三|四|五|六|七|八|九|十|十[一二三四五六七八九]|'
        r'第[一二三四五六七八九十百千万\d]+[条章节款项部分编]|'
        r'[（(][一二三四五六七八九十\d]+[)）]|'
        r'\d+[.、])'
    )

    merged = list(all_paras)
    i = 0
    while i < len(merged) - 1:
        cur = merged[i]
        nxt = merged[i + 1]

        # 当前段以句末标点结尾 → 正常段落结束，不需要拼接
        if END_PUNCT.search(cur):
            i += 1
            continue

        # 下一段以段落起始标记开头 → 新的一段，不拼接
        if SECTION_START.match(nxt):
            i += 1
            continue

        # 当前段不超过5个字且下一个段落很长 → 可能是独立短段落（如标题残片），不拼接
        if len(cur) <= 5 and len(nxt) > 30:
            i += 1
            continue

        # 两个段落之间有明显的标题或独立标记 → 不拼接
        # 如当前段是法规标题（以"关于"开头、包含"的通知/意见/规定"等）
        if re.match(r'^关于.*的通知$', cur):
            i += 1
            continue

        # 满足拼接条件：当前段没有句末标点 + 下一段不是新段落开头
        merged[i] = cur + nxt
        merged.pop(i + 1)
        # 不递增 i，继续检查合并后的段落是否还需要和再下一段拼接

    return '\n\n'.join(merged)


def _merge_ocr_page_text(page_text: str, is_first_page: bool = False) -> tuple:
    """OCR 扫描件单页物理行合并：将 OCR 识别的碎片行智能拼合成段落。

    与 _merge_pdf_page_text 的区别：
    - 无页眉/页码过滤（扫描件图片不会有页眉文字被重复识别）
    - 仅对第一页执行文头元数据收集（签发人、文号、日期等公文文头）
    - OCR 可能输出半行文字（跨页断行），需要特殊处理

    返回：(合并后的正文文本, 文头信息列表)
    """
    SENT_END = re.compile(r'[\u3002\uff01\uff1f\.!?]\s*$')
    # 法规文件常见段落起始标记
    SECTION_START = re.compile(
        r'^(摘[\u3000\s]*要|关键[\u3000\s]*词|目[\u3000\s]*次|'
        r'[一二三四五六七八九十百]+[、。]|引言|前言|结语|参考文献|致谢|附录)'
    )
    # 法律文件文头元数据标签（用于第一页文头过滤）
    OCR_META_LABELS = re.compile(
        r'^(签发人|等级|发文字号|发文机关|发文日期|施行日期|效力级别|'
        r'发布日期|实施日期|批准机关|批准日期|公布日期|修改日期|'
        r'主题分类|法规类别|时效状态|来源|字号|秘密|紧急程度|抄送|'
        r'印发机关|印发日期|主送|抄送机关)\s*[：:]'
    )
    # 文号模式（法明传〔2022〕297号、国发〔2022〕1号 等）
    DOC_NUMBER_RE = re.compile(
        r'^[〔\[（(]\d{4}[）\]〕)]\s*\d+\s*号$'
    )
    # 简短日期模式（5月25日、2022年5月25日 等）
    DATE_RE = re.compile(
        r'^\d{1,4}年\d{1,2}月\d{1,2}日?$'
    )
    # 机关名称残片（如"最高人民法院明传"中的"明传"等）
    DOC_TYPE_SUFFIX = re.compile(
        r'^(明传|通知|公告|决定|规定|意见|批复|函|令)$'
    )

    lines = page_text.split('\n')
    processed = [line.strip() for line in lines]

    buf = []
    paragraphs = []
    n = len(processed)

    # 文头元数据收集状态（仅第一页）
    in_meta_block = is_first_page
    meta_line_count = 0  # 文头区域已扫描的行数
    META_MAX_LINES = 15  # 文头区域最多15行，超过则退出文头检测
    meta_lines = []      # 收集的文头信息行
    meta_label_buf = ''  # 当前正在收集的标签名

    for i, s in enumerate(processed):
        if not s:
            # 空行 → 段落边界
            if buf:
                paragraphs.append(''.join(buf))
                buf = []
            # 空行也结束文头元数据区域
            if in_meta_block and meta_line_count > 2:
                in_meta_block = False
            continue

        # ── OCR 噪音行过滤（在所有策略之前）──
        # 页面底部的纯数字（页码）：如 "2"、"3"
        if re.match(r'^\d{1,3}$', s):
            meta_line_count += 1
            continue
        # 破折号/装饰线包裹的页码：如 "- 2 -"、"—3—"、"- 2"、"2 -"
        # （扫描件页脚常见样式，整行仅由数字和装饰线构成）
        if re.search(r'[-—–―]', s) and re.match(r'^[-—–―\s]*\d{1,4}[-—–―\s]*$', s):
            meta_line_count += 1
            continue
        # "(共 X 页)" 或 "共 X 页" — 页面底部打印信息
        if re.match(r'^[（(]共\s*\d+\s*页[)）]$', s):
            meta_line_count += 1
            continue
        # "承办单位: XXX" — 页面底部打印信息
        if re.match(r'^承办单位\s*[：:]', s):
            meta_line_count += 1
            continue
        # 纯日期行（落款日期）：如"2022 年 5 月 20 日"
        # 仅在非第一页或文头区域外才过滤
        if re.match(r'^\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日?$', s):
            if not is_first_page or not in_meta_block:
                meta_line_count += 1
                continue
        # 纯机关名称短行（落款）：如最后一页的"最高人民法院"
        if len(s) < 20 and not re.search(r'[\u3002\uff01\uff1f]', s):
            gov_names = ['最高人民法院', '最高人民检察院', '全国人大', '国务院',
                         '国家税务总局', '财政部', '司法部', '公安部']
            if s in gov_names and (not is_first_page or meta_line_count > 3):
                meta_line_count += 1
                continue

        # ── 第一页文头元数据检测与收集 ──
        if in_meta_block and meta_line_count < META_MAX_LINES:
            # 检测文头元数据标签行（"签发人: 周强" 等）
            if OCR_META_LABELS.match(s):
                meta_line_count += 1
                # 判断是否包含值（如"签发人：周强"）
                label_value_m = re.match(r'^(.+?)[：:]\s*(.+)$', s)
                if label_value_m and label_value_m.group(2).strip():
                    meta_lines.append(s)
                else:
                    meta_label_buf = s.rstrip('：:')
                continue

            # 如果有等待值的标签，将当前行作为值拼接
            if meta_label_buf:
                meta_lines.append(f'{meta_label_buf}：{s}')
                meta_label_buf = ''
                meta_line_count += 1
                continue

            # 检测文号行（"法明传〔2022〕297号" 等）
            if DOC_NUMBER_RE.match(s):
                meta_lines.append(f'文号：{s}')
                meta_line_count += 1
                continue

            # 检测日期行（"5月25日" 等）
            if DATE_RE.match(s):
                meta_lines.append(f'日期：{s}')
                meta_line_count += 1
                continue

            # 检测"等级"等短文头标记（可能是独立一行）
            if s in ('等级', '加急', '特急', '平急'):
                meta_lines.append(f'紧急程度：{s}')
                meta_line_count += 1
                continue

            # 检测法规标题格式（"关于...的通知"）→ 文头结束，这是真正的标题
            title_match = re.match(
                r'^(关于[^\n，。；]{5,60}?(?:通知|意见|规定|公告|批复|纪要|决定|若干意见|若干规定|解释|解答|函|复函))\s*$',
                s
            )
            if title_match:
                # 这是一个法规标题，结束文头区域
                # buf 中可能有机关名称残片，忽略它
                if buf:
                    buf = []
                # 标题直接作为独立段落
                paragraphs.append(s)
                in_meta_block = False
                meta_label_buf = ''
                continue

            # 未带明确标签的短行可能是法院名、文件题名或栏目标题，不能仅因
            # 位于第一页顶部就丢弃。结束元数据区，交给正文规则保留。
            in_meta_block = False
            meta_label_buf = ''

        meta_line_count += 1

        # 策略3.5：法规标题行检测 → flush buf，标题单独成段
        # 匹配"关于...的通知/公告/规定"等法规标题格式（整行就是标题，不含正文内容）
        law_title_re = re.compile(
            r'^(关于[^\n，。；：]{5,60}?(?:通知|意见|规定|公告|批复|纪要|决定|若干意见|若干规定|解释|解答|函|复函))\s*$'
        )
        law_title_match = law_title_re.match(s)
        if law_title_match and buf:
            # 标题前有 buf 内容（如"最高人民法院明传"被保留的情况），先 flush
            buf_text = ''.join(buf)
            # 如果 buf 中只是机关名称残片（< 20字且不含句末标点），丢弃它
            if len(buf_text) < 20 and not re.search(r'[\u3002\uff01\uff1f]', buf_text):
                buf = []
            else:
                paragraphs.append(''.join(buf))
                buf = []
            paragraphs.append(s)  # 标题单独成段
            continue

        # 策略4：当前行以段落起始标记开头 → 先 flush 上一段，再开新段
        if (SECTION_START.match(s)
                or classify_article_block(s)
                or re.match(r'^第[一二三四五六七八九十百千零〇两\d]+条(?:\s|\u3000|$)', s)) and buf:
            paragraphs.append(''.join(buf))
            buf = []

        # 行尾半角连字符：跨行断词，去掉连字符直接拼
        if s.endswith('-'):
            buf.append(s[:-1])
            continue

        # 策略2：以句末标点结尾 → flush
        if SENT_END.search(s):
            buf.append(s)
            paragraphs.append(''.join(buf))
            buf = []
            continue

        # 策略5：当前行极短（< 8字），且下一行非空 → 词内物理换行，直接无空格拼接
        next_s = processed[i + 1] if i + 1 < n else ''
        if len(s) < 8 and next_s:
            buf.append(s)
            continue

        # 策略6：一般情况，直接拼入（中文排版无词间空格）
        buf.append(s)

    if buf:
        paragraphs.append(''.join(buf))

    # ── OCR 噪音清理 ──
    # 过滤常见的 PDF 页面底部打印信息（OCR 会识别出来但不是正文内容）
    cleaned = []
    for p in paragraphs:
        s = p.strip()
        if not s:
            continue
        # 页面底部的纯数字（页码）：如 "2"、"3"
        if re.match(r'^\d{1,3}$', s):
            continue
        # "(共 X 页)" 或 "共 X 页"
        if re.match(r'^[（(]共\s*\d+\s*页[)）]$', s):
            continue
        # "承办单位: XXX" — 页面底部打印信息
        if re.match(r'^承办单位\s*[：:]', s):
            continue
        # 纯日期行（如"2022 年 5 月 20 日"）— 文件末尾的落款日期
        # 注意：仅在段落数>5时才过滤，避免误删短文档的唯一日期信息
        if len(paragraphs) > 5 and re.match(r'^\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日?$', s):
            continue
        # 纯机关名称短行（如最后一页的"最高人民法院"）— 落款
        # 仅当它在最后两个段落且长度<20字时过滤
        if len(paragraphs) > 5 and len(s) < 20 and not re.search(r'[\u3002\uff01\uff1f]', s):
            gov_names = ['最高人民法院', '最高人民检察院', '全国人大', '国务院',
                         '国家税务总局', '财政部', '司法部', '公安部']
            if s in gov_names:
                continue
        cleaned.append(s)

    return '\n\n'.join(p for p in cleaned if p), meta_lines


# OCR 识别常见噪音：孤立偏旁残片（OCR 常把合体字拆成"偏旁+正字"，
# 如"律"被识别为"彳律"；这些偏旁在中文法律文本中不会作为独立字出现，
# 紧邻汉字时可以安全移除）
_OCR_LONE_RADICAL_RE = re.compile(
    r'(?<=[\u4e00-\u9fff\u3000\s])([彳亻纟讠钅忄氵灬犭扌攵阝刂宀辶艹皿丬])(?=[\u4e00-\u9fff])'
)


def _clean_ocr_garbage(text: str) -> str:
    """清理扫描件 OCR 常见的字符级噪音，保持正文与原文一致。

    仅处理高置信度的噪音模式，不做任何语义改写：
    1. 中文之间的反斜杠（OCR 常把竖线/分栏线误识别为 \\）
    2. 紧邻汉字的孤立偏旁残片（如"第六条 彳律师事务所"中的"彳"）
    3. 章节/条款标题中的"一"误读（"第一章一总则"→"第一章 总则"、"第二十七条一当事人"→"第二十七条 当事人"）
    4. "第X条条"重复字误读（"第十五条条"→"第十五条"）
    5. 条款标题丢失的空格（"第七条律师事务所"→"第七条 律师事务所"；
       后随字为 规/的/之/内/所/中/上/下 时属于正文引用如"第二条规定事项"，不补空格）
    6. 连续标点噪音（"。;," 等表格残留 → 句号）
    """
    # 正文引用常见后随字：这些情况下"第X条/章"后面不应补空格
    _CITE_FOLLOWERS = r'规的之内所中上下'
    # 1) 中文之间的反斜杠噪音
    text = re.sub(r'(?<=[\u4e00-\u9fff])\\(?=[\u4e00-\u9fff])', '', text)
    # 2) 紧邻汉字的孤立偏旁残片
    text = _OCR_LONE_RADICAL_RE.sub('', text)
    # 3) "第X章一Y"/"第X条一Y" → "第X章 Y"/"第X条 Y"（"一"为误识别）
    text = re.sub(r'(第[一二三四五六七八九十百千零〇两\d]+[章条])一(?=[\u4e00-\u9fff])', r'\1 ', text)
    # 4) "第X条条Y" → "第X条 Y"（重复字误读，第二个"条"为纯噪音）
    text = re.sub(r'(第[一二三四五六七八九十百千零〇两\d]+条)条(?=[\u4e00-\u9fff\s（(])', r'\1 ', text)
    # 5) 条款/章节标题补空格（正文引用形式不补）
    text = re.sub(
        r'(第[一二三四五六七八九十百千零〇两\d]+[章条])(?![\s%1])'
        r'(?=[\u4e00-\u9fff])'.replace('%1', _CITE_FOLLOWERS),
        r'\1 ', text,
    )
    # 6) 连续标点噪音（表格残留的 "。;,"、",,," 等）
    text = re.sub(r'[。．.!！?？;；,，]{2,}', '。', text)
    # 7) 规整连续空格（上述规则可能产生双空格）
    text = re.sub(r' {2,}', ' ', text)
    return text


async def read_scanned_pdf_with_model(path: Path, pages: List[int], call_ai):
    """Return original-page readings; None means the configured model is text-only."""
    from .ai_capabilities import document_model, resolve_image_input
    from .ai_transport import close_ai_transport
    from .file_vision import read_visual_pages

    try:
        model = document_model()
        if not await resolve_image_input(model):
            return None
        readings = await read_visual_pages(
            [{'path': path, 'name': path.name, 'visual_pages': pages}], model, call_ai,
        )
    except HTTPException as exc:
        if exc.status_code in (409, 413):
            raise
        raise HTTPException(502, '所选模型未能完整识读 PDF 原页，请核对扫描质量或拆分文件后重试。') from exc
    except (RuntimeError, asyncio.TimeoutError, OSError, ValueError) as exc:
        raise HTTPException(502, '所选模型未能完整识读 PDF 原页，请核对扫描质量或拆分文件后重试。') from exc
    finally:
        # parse_pdf opens a worker-local loop, so close its borrowed sockets
        # before asyncio.run tears down that loop.
        await close_ai_transport()
    texts = {row['chunk_index']: row['chunk_text'] for row in readings}
    if set(texts) != set(pages) or any(not text.replace('［无法辨认］', '').strip() for text in texts.values()):
        raise HTTPException(422, '部分 PDF 原页无法辨认，请核对扫描质量或提交有可复制文字的版本。')
    return texts


def parse_pdf(file_path: str, *, read_scanned_pdf, ocr_page_image) -> dict:
    """Extract native text before reading sparse scanned pages with the configured model."""
    import PyPDF2

    path = Path(file_path)
    with path.open('rb') as handle:
        reader = PyPDF2.PdfReader(handle)
        text_parts = [page.extract_text() or '' for page in reader.pages]
    page_count = len(text_parts)
    scanned = []
    try:
        import fitz
    except ImportError:
        fitz = None
    if fitz is not None:
        with fitz.open(path) as document:
            for index, page in enumerate(document):
                native = page.get_text(sort=True) or ''
                if len(native.strip()) > len(text_parts[index].strip()):
                    text_parts[index] = native
                if len(text_parts[index].strip()) < 50 and (page.get_images() or page.get_drawings()):
                    scanned.append(index)

    ocr_pages = set()
    vision_used = False
    if scanned:
        # The upload, local-path, and public-import entry points dispatch this
        # synchronous reader to a worker, so its provider call owns its loop.
        transcriptions = asyncio.run(read_scanned_pdf(path, scanned))
        if transcriptions is None:
            import time

            with fitz.open(path) as document:
                for offset, index in enumerate(scanned):
                    pixmap = document[index].get_pixmap(matrix=fitz.Matrix(2, 2), colorspace=fitz.csGRAY)
                    text = ocr_page_image(pixmap.tobytes('png'), filename=f'page_{index + 1}.png')
                    if not text.strip():
                        raise HTTPException(422, f'第 {index + 1} 页云端 OCR 未读到文字，请核对 OCR 配置和扫描质量。')
                    text_parts[index] = text
                    ocr_pages.add(index)
                    if offset + 1 < len(scanned):
                        time.sleep(2)
        else:
            for index, text in transcriptions.items():
                text_parts[index] = text
            vision_used = True

    # 从第一页提取文档标题（第一行非空文字），用于识别和过滤后续各页重复的页眉行
    doc_title_full = ''
    doc_title_prefix = ''
    if text_parts:
        first_lines = [l.strip() for l in text_parts[0].split('\n') if l.strip()]
        if first_lines:
            doc_title_full = first_lines[0]          # 完整标题
            doc_title_prefix = doc_title_full[:20]   # 前20字作为快速匹配前缀

    # 收集所有页面的文头信息，拼到正文最前面
    all_meta_lines = []
    merged_texts = []
    for index, text in enumerate(text_parts):
        if not text.strip():
            continue
        if index in ocr_pages:
            page_text, page_meta = _merge_ocr_page_text(text, is_first_page=(index == 0))
            page_text = _clean_ocr_garbage(page_text)
        else:
            page_text, page_meta = _merge_pdf_page_text(text, doc_title_prefix, doc_title_full)
        merged_texts.append(page_text)
        all_meta_lines.extend(page_meta)
    raw = _cross_page_join(merged_texts)
    if not raw.strip() and not all_meta_lines:
        # A short single-line document may have no separate title. Keep its
        # only readable line when the header de-duplication consumed it.
        raw = '\n\n'.join(text.strip() for text in text_parts if text.strip())
    # 将文头信息拼到正文最前面
    if all_meta_lines:
        header_text = '\n'.join(all_meta_lines)
        raw = header_text + '\n\n' + raw
    content = normalize_content(raw)
    # 标题提取：优先使用 PDF 首行大标题（如果它像法规标题的话），否则从正文中提取
    title = _extract_pdf_title(doc_title_full, content, path.stem)
    return {"title": title, "content": content, "ocr_used": bool(ocr_pages),
            "vision_used": vision_used, "page_count": page_count}


def _configure_tesseract_cmd(pytesseract_module: Any) -> None:
    """把 tesseract 指向系统可执行文件（Homebrew 与官方安装路径都可能）。"""
    configured = getattr(pytesseract_module.pytesseract, "tesseract_cmd", "") or ""
    if configured and os.path.isfile(str(configured)):
        return
    candidates = []
    detected = shutil.which("tesseract")
    if detected:
        candidates.append(detected)
    # launchd 启动的服务 PATH 里通常没有 Homebrew 目录，显式补充常见安装位置
    candidates.extend(["/usr/local/bin/tesseract", "/opt/homebrew/bin/tesseract"])
    for candidate in candidates:
        if candidate and os.path.isfile(candidate):
            pytesseract_module.pytesseract.tesseract_cmd = candidate
            return


def _ocr_words_from_page_image(image_path: str):
    """对渲染好的 PDF 页面图片跑本机 OCR，返回 (词坐标列表, 识别文本)。

    词坐标为渲染图像素坐标：[x0, y0, x1, y1, text]。
    仅用于生成「可拖动选中」的文字层，不参与正文内容本身。
    """
    try:
        import pytesseract
        from pytesseract import Output
        from PIL import Image
    except Exception as exc:
        print(f"[pdf-pages] OCR 依赖不可用: {exc}")
        return [], ""
    _configure_tesseract_cmd(pytesseract)
    try:
        with Image.open(image_path) as source:
            gray = source.convert("L")
        data = pytesseract.image_to_data(
            gray, lang="chi_sim+eng", config="--psm 6",
            output_type=Output.DICT,
        )
    except Exception as exc:
        print(f"[pdf-pages] OCR 识别失败 {image_path}: {exc}")
        return [], ""

    words = []
    lines: List[List[str]] = []
    current_line: List[str] = []
    current_top = None
    raw_items = list(zip(
        data.get("left", []), data.get("top", []),
        data.get("width", []), data.get("height", []),
        data.get("conf", []), data.get("text", []),
    ))
    for left, top, width, height, conf, text in raw_items:
        text = (text or "").strip()
        try:
            conf_value = float(conf or -1)
        except (TypeError, ValueError):
            conf_value = -1
        if not text or conf_value <= 0:
            continue
        left = int(left)
        top = int(top)
        width = int(width)
        height = int(height)
        words.append([left, top, left + width, top + height, text])
        # 按行归并成纯文本，供摘要与全文检索使用
        if current_top is None:
            current_top = top
        elif abs(top - current_top) > max(4, height * 0.6):
            lines.append(current_line)
            current_line = []
            current_top = top
        current_line.append(text)
    if current_line:
        lines.append(current_line)

    words = _filter_ocr_word_fragments(words, gray)

    def _join_line(parts: List[str]) -> str:
        joined = ""
        for part in parts:
            if joined and re.search(r"[A-Za-z0-9)]$", joined) and re.match(r"^[A-Za-z0-9(]", part):
                joined += " "
            joined += part
        return joined

    full_text = "\n".join(_join_line(line) for line in lines if line)
    return words, full_text


def _filter_ocr_word_fragments(words: List[list], gray_image: Any) -> List[list]:
    """剔除 OCR 双读碎片，避免选中层与页面文字错位。

    - 被更大词框覆盖超过自身面积一半的小框（同一文字被不同尺度重复识别）；
    - 框内几乎没有墨迹的幽灵框（tesseract 对背景噪声的误读）。
    """
    def area(w):
        return max(0.0, float(w[2]) - float(w[0])) * max(0.0, float(w[3]) - float(w[1]))

    def inter(a, b):
        ix = min(float(a[2]), float(b[2])) - max(float(a[0]), float(b[0]))
        iy = min(float(a[3]), float(b[3])) - max(float(a[1]), float(b[1]))
        return max(0.0, ix) * max(0.0, iy)

    width, height = gray_image.size
    pixels = gray_image.load()
    filtered = []
    for i, w in enumerate(words):
        own = area(w)
        if own <= 0:
            continue
        covered = False
        for j, o in enumerate(words):
            if i == j:
                continue
            if inter(w, o) > own * 0.5 and (area(o) > own or (area(o) == own and j < i)):
                covered = True
                break
        if covered:
            continue
        x0 = max(0, int(w[0]))
        y0 = max(0, int(w[1]))
        x1 = min(width, max(x0 + 1, int(w[2])))
        y1 = min(height, max(y0 + 1, int(w[3])))
        dark = 0
        total = 0
        for y in range(y0, y1, 2):
            for x in range(x0, x1, 2):
                total += 1
                if pixels[x, y] < 200:
                    dark += 1
        if total and dark / total < 0.02:
            continue
        filtered.append(w)
    return filtered


def _pdf_join_words(parts: List[str]) -> str:
    """按中英文习惯拼接词列表：中文无缝拼接，英文/数字与中文相邻补空格。"""
    joined = ""
    for part in parts:
        if joined and re.search(r"[A-Za-z0-9)]$", joined) and re.match(r"^[A-Za-z0-9(]", part):
            joined += " "
        joined += part
    return joined


_PDF_TITLE_ABBR = frozenset({
    "ppt", "pptx", "pdf", "ai", "app", "api", "web", "vip", "okr", "kpi", "faq",
    "hr", "pr", "ceo", "cfo", "cto", "cio", "coo", "cmo", "gdp", "ip", "pc", "tv",
    "3d", "2d", "epc", "ppp", "bim", "bt", "bot", "tot", "roi", "id", "idc", "ui",
    "ux", "oa", "erp", "crm", "saas", "iso", "qc", "qa", "rd", "un", "eu", "us",
    "uk", "cn", "wg", "sql", "csv", "html", "vpn", "ipo", "vr", "ar", "mr", "git",
    "wps", "no", "ok", "vs", "new", "top", "db", "bi", "cc", "kd", "nb",
    "a", "b", "c", "d", "e", "f", "g", "h", "i", "j", "k", "l", "m", "n", "o",
    "p", "q", "r", "s", "t", "u", "v", "w", "x", "y", "z",
})
_PDF_TITLE_COMMON_WORDS = frozenset({
    "about", "after", "again", "against", "among", "before", "between", "case",
    "cases", "court", "courts", "china", "chinese", "construction", "contract",
    "contracts", "content", "contents", "discussion", "during", "executive",
    "financial", "general", "having", "however", "introduction", "judicial",
    "justice", "legal", "litigation", "management", "national", "people",
    "overview", "points", "practice", "summary", "training", "through",
    "within", "without", "and", "for", "the", "of", "in", "on", "at", "to",
    "by", "or", "as", "is", "are", "was", "were", "be", "been", "being", "have",
    "has", "had", "will", "would", "could", "should", "shall", "must", "can",
    "may", "might", "not", "but", "also", "then", "than", "this", "that",
    "these", "those", "there", "their", "they", "them", "with", "from", "over",
    "under", "your", "you", "our", "which", "what", "when", "where", "why",
    "how", "who", "whom", "whose", "his", "her", "its",
})


def _pdf_title_is_noise(title: str) -> bool:
    """识别 PDF 文字层错序产生的乱码标题（中英碎片穿插、随机字母串）。

    - 全拉丁标题：必须有命中常用英文词表的 4+ 字母单词，否则视为乱码；
    - 中英混合标题：非白名单缩写/字母碎片每个计 4 分，碎片段数、中英
      交替边界数、超长与中文字数再各加分，总分 >= 5 视为乱码。
    """
    raw = title or ""
    compact = re.sub(r"\s+", "", raw)
    if not compact:
        return False
    frags = re.findall(r"[A-Za-z]+", raw)
    if not frags:
        return False
    cjk = len(re.findall(r"[\u4e00-\u9fff]", compact))
    if cjk == 0:
        return not any(f.lower() in _PDF_TITLE_COMMON_WORDS for f in frags if len(f) >= 4)
    score = 0
    for frag in frags:
        if frag.lower() in _PDF_TITLE_ABBR:
            continue
        score += 4
    if len(frags) >= 3:
        score += 2
    if len(re.findall(r"[\u4e00-\u9fff][A-Za-z]|[A-Za-z][\u4e00-\u9fff]", compact)) >= 4:
        score += 2
    if len(compact) > 30:
        score += 1
    if cjk >= 4:
        score += 1
    return score >= 5


def _pdf_page_corner_title(words: List[list], page_width: float, page_height: float, page_text: str = "") -> str:
    """提取 PDF 页面左上角小标题，供「页面N：标题」智能目录使用。

    规则：取页面顶部 18% 高度、左起 80% 宽度区域内最靠上的第一行文字
    （PPT/文档每页左上角的小标题通常位于此处）。词坐标为空时退回取
    页面文本的首个非空行。返回空字符串表示该页没有可用的标题。
    """
    region = [
        w for w in words
        if len(w) >= 5 and str(w[4] or "").strip()
        and float(w[1]) < page_height * 0.18 and float(w[0]) < page_width * 0.8
    ]
    title = ""
    if region:
        region.sort(key=lambda w: (float(w[1]), float(w[0])))
        first_y = float(region[0][1])
        tolerance = max(3.0, (float(region[0][3]) - float(region[0][1])) * 0.5)
        line_words = [str(w[4]) for w in region if abs(float(w[1]) - first_y) <= tolerance]
        title = _pdf_join_words(line_words).strip()
    if not title and page_text:
        for raw_line in (page_text or "").splitlines():
            line = raw_line.strip()
            if line:
                title = line
                break
    title = re.sub(r"[\s\u00a0\u3000]+", " ", title).strip(" ：:、·-—~")
    if _pdf_title_is_noise(title):
        return ""
    if len(title) > 40:
        title = title[:40].rstrip() + "…"
    return title


def parse_pdf_as_pages(file_path: str, *, image_dir: Path) -> dict:
    """
    「PDF 不解析为文本」模式：
    - 逐页渲染为 JPEG（150 DPI，最长边不超过 2000px，质量 85）保留原排版，
      阅读页按页平铺图片；相比无损 PNG 可节省约 5 倍页面图片空间；
    - 文字层优先取 PDF 自带文字层（词级坐标）；扫描件才用本机 OCR，
      且 OCR 只用于生成阅读时可拖动选中、作笔记的文字层；
    - 页面图片与文字层坐标 JSON 写入 article_images/pdf-<token>/；
    - 智能目录：按「页面N：页面左上角小标题」生成逐页目录（隐藏段落
      pdf-page-toc-entry），渲染时转入左侧智能目录栏，点击跳转对应页面；
    - 返回 content 为按页平铺的 HTML，末尾附隐藏纯文本段供全文检索、摘要与打标。
    """
    import fitz

    dpi = 150
    max_dim = 2000

    doc = fitz.open(file_path)
    page_count = len(doc)
    if page_count <= 0:
        doc.close()
        raise HTTPException(status_code=400, detail="PDF 文档为空，无法按页收录")

    # 预检：是否有文字层。扫描件页数太多时逐页 OCR 会超时。
    layer_words_total = 0
    for page in doc:
        layer_words_total += len(page.get_text("words") or [])
    is_scanned = layer_words_total < max(page_count, 1) * 8
    if is_scanned and page_count > 60:
        doc.close()
        raise HTTPException(
            status_code=400,
            detail="该 PDF 无文字层且超过 60 页，逐页 OCR 生成选中文字层耗时过长，"
                   "建议关闭「PDF 不解析为文本」后按普通方式收录",
        )

    token = uuid.uuid4().hex
    page_dir = image_dir / f"pdf-{token}"
    page_dir.mkdir(parents=True, exist_ok=True)

    try:
        pages_html = []
        page_texts = []
        page_titles = []
        ocr_used = False
        for idx, page in enumerate(doc):
            page_no = idx + 1
            zoom = dpi / 72.0
            if max(page.rect.width, page.rect.height) * zoom > max_dim:
                zoom = max_dim / max(page.rect.width, page.rect.height)
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
            img_name = f"page-{page_no:03d}.jpg"
            img_path = page_dir / img_name
            pix.save(str(img_path), jpg_quality=85)

            # 优先使用 PDF 自带文字层。
            # 关键对齐细节：
            # 1. get_text 返回未旋转页面的坐标，而渲染图已按页面旋转输出，
            #    必须先用 rotation_matrix 变换到渲染坐标系；
            # 2. 渲染图尺寸 = page.rect（已含旋转）× zoom，缩放比例逐页
            #    按实际输出像素计算，避免四舍五入的累积误差。
            words = []
            rm = page.rotation_matrix
            sx = pix.width / page.rect.width
            sy = pix.height / page.rect.height
            for item in (page.get_text("words") or []):
                x0, y0, x1, y1, word = item[0], item[1], item[2], item[3], item[4]
                p0 = fitz.Point(x0, y0) * rm
                p1 = fitz.Point(x1, y1) * rm
                words.append([
                    round(min(p0.x, p1.x) * sx, 1), round(min(p0.y, p1.y) * sy, 1),
                    round(max(p0.x, p1.x) * sx, 1), round(max(p0.y, p1.y) * sy, 1),
                    str(word),
                ])
            page_text = (page.get_text("text") or "").strip()

            # OCR 只在页面完全没有文字层时启用（真扫描件）。有原生文字层的
            # 页面即使词数较少也保留 PDF 文字层：原生层与渲染图逐像素对齐，
            # 而 OCR 会把描边/填充双绘制的标题和图片内文字误读成重叠碎片，
            # 混入选中层后导致文字层与页面视觉“错位”、无法准确选中。
            if not words and len(re.sub(r"\s+", "", page_text or "")) < 20:
                ocr_words, ocr_text = _ocr_words_from_page_image(str(img_path))
                if ocr_words:
                    words = ocr_words
                    ocr_used = True
                if ocr_text:
                    page_text = ocr_text

            layer_payload = {"width": pix.width, "height": pix.height, "words": words}
            with open(page_dir / f"page-{page_no:03d}.words.json", "w", encoding="utf-8") as layer_file:
                json.dump(layer_payload, layer_file, ensure_ascii=False)

            page_texts.append(page_text)
            page_titles.append((page_no, _pdf_page_corner_title(words, pix.width, pix.height, page_text)))
            pages_html.append(
                f'<figure class="pdf-page">'
                f'<img class="pdf-page-image" style="display:block;width:100%;height:auto;margin:0;border-radius:0" '
                f'src="/api/article-pdf/{token}/page-{page_no:03d}.jpg" alt="第 {page_no} 页">'
                f'</figure>'
            )

        full_text = "\n".join(t for t in page_texts if t)
        # 隐藏纯文本段按块拆分，保证段落级检索粒度
        hidden_blocks = []
        for start in range(0, len(full_text), 1500):
            chunk = full_text[start:start + 1500]
            if chunk.strip():
                hidden_blocks.append(
                    f'<p class="pdf-source-text" style="display:none">{html.escape(chunk)}</p>'
                )
        # 智能目录隐藏条目：渲染时转入左侧目录栏并从正文中移除
        toc_entries_html = "\n".join(
            f'<p class="pdf-page-toc-entry" style="display:none">页面{page_no}：{html.escape(title)}</p>'
            for page_no, title in page_titles
        )
        content = (
            '<div class="pdf-page-gallery">' + "\n".join(pages_html) + '</div>\n'
            + toc_entries_html + "\n"
            + "\n".join(hidden_blocks)
        )
        title = extract_title_from_text(full_text, Path(file_path).stem) or Path(file_path).stem
        return {
            "title": title,
            "content": content,
            "text": full_text,
            "ocr_used": ocr_used,
            "page_count": page_count,
        }
    finally:
        doc.close()
