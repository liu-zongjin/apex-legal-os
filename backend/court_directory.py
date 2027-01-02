"""本地法院通讯录：公开来源与案件资料统一留痕、审核后入库。"""
from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import unicodedata
from bisect import bisect_right
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Dict, Optional
from urllib.parse import urlencode, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup
from fastapi import HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from .ai_client import call_ai_with_fallback
from .ai_config import effective_default_model
from .native_helpers import macos_helper
from .public_web_search import public_get

if TYPE_CHECKING:
    from PIL import Image


PROVINCES = [
    ("北京市", "直辖市"), ("天津市", "直辖市"), ("河北省", "省"), ("山西省", "省"),
    ("内蒙古自治区", "自治区"), ("辽宁省", "省"), ("吉林省", "省"), ("黑龙江省", "省"),
    ("上海市", "直辖市"), ("江苏省", "省"), ("浙江省", "省"), ("安徽省", "省"),
    ("福建省", "省"), ("江西省", "省"), ("山东省", "省"), ("河南省", "省"),
    ("湖北省", "省"), ("湖南省", "省"), ("广东省", "省"), ("广西壮族自治区", "自治区"),
    ("海南省", "省"), ("重庆市", "直辖市"), ("四川省", "省"), ("贵州省", "省"),
    ("云南省", "省"), ("西藏自治区", "自治区"), ("陕西省", "省"), ("甘肃省", "省"),
    ("青海省", "省"), ("宁夏回族自治区", "自治区"), ("新疆维吾尔自治区", "自治区"),
]
GUANGDONG_COURTS = [
    ("广州市中级人民法院", "广州市", "中级"), ("深圳市中级人民法院", "深圳市", "中级"),
    ("珠海市中级人民法院", "珠海市", "中级"), ("汕头市中级人民法院", "汕头市", "中级"),
    ("佛山市中级人民法院", "佛山市", "中级"), ("韶关市中级人民法院", "韶关市", "中级"),
    ("河源市中级人民法院", "河源市", "中级"), ("梅州市中级人民法院", "梅州市", "中级"),
    ("惠州市中级人民法院", "惠州市", "中级"), ("汕尾市中级人民法院", "汕尾市", "中级"),
    ("东莞市中级人民法院", "东莞市", "中级"), ("中山市中级人民法院", "中山市", "中级"),
    ("江门市中级人民法院", "江门市", "中级"), ("阳江市中级人民法院", "阳江市", "中级"),
    ("湛江市中级人民法院", "湛江市", "中级"), ("茂名市中级人民法院", "茂名市", "中级"),
    ("肇庆市中级人民法院", "肇庆市", "中级"), ("清远市中级人民法院", "清远市", "中级"),
    ("潮州市中级人民法院", "潮州市", "中级"), ("揭阳市中级人民法院", "揭阳市", "中级"),
    ("云浮市中级人民法院", "云浮市", "中级"), ("广州互联网法院", "广州市", "专门"),
    ("广州知识产权法院", "广州市", "专门"), ("广州铁路运输中级法院", "广州市", "专门"),
    ("广东自由贸易区南沙片区人民法院", "广州市", "基层"),
]
GUANGDONG_BASIC = [
    "广州市越秀区人民法院", "广州市荔湾区人民法院", "广州市海珠区人民法院", "广州市天河区人民法院", "广州市白云区人民法院", "广州市黄埔区人民法院", "广州市番禺区人民法院", "广州市花都区人民法院", "广州市南沙区人民法院", "广州市从化区人民法院", "广州市增城区人民法院",
    "深圳市福田区人民法院", "深圳市罗湖区人民法院", "深圳市南山区人民法院", "深圳市盐田区人民法院", "深圳市宝安区人民法院", "深圳市龙岗区人民法院", "深圳市龙华区人民法院", "深圳市坪山区人民法院", "深圳市光明区人民法院", "深圳前海合作区人民法院",
    "佛山市禅城区人民法院", "佛山市南海区人民法院", "佛山市顺德区人民法院", "佛山市三水区人民法院", "佛山市高明区人民法院", "东莞市第一人民法院", "东莞市第二人民法院", "东莞市第三人民法院", "中山市第一人民法院", "中山市第二人民法院",
]
DEPT_ALIASES = {"民一庭": "民事审判第一庭", "民二庭": "民事审判第二庭", "民三庭": "民事审判第三庭", "民四庭": "民事审判第四庭", "民五庭": "民事审判第五庭", "民六庭": "民事审判第六庭", "刑庭": "刑事审判庭", "刑一庭": "刑事审判第一庭", "刑二庭": "刑事审判第二庭", "行政庭": "行政审判庭", "审管办": "审判管理办公室", "法警队": "司法警察大队", "执行局": "执行局", "立案庭": "立案庭"}
PHONE_RE = re.compile(r"(?<!\d)(?:1[3-9]\d{9}|(?:0\d{2,3}\s*[-—–－]?\s*)?[2-9]\d{6,7})(?!\d)")
HOTLINE_RE = re.compile(r"(?<!\d)1\d{4}(?!\d)")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
NAME_RE = re.compile(r"(?:法官|法官助理|书记员|承办人|审判员)\s*[：:]?\s*([\u4e00-\u9fff]{2,4})|([\u4e00-\u9fff]{2,4})\s*(?:法官|法官助理|书记员|审判员)")
NON_PERSON_NAMES = {"一审", "二审", "再审", "执行", "民事", "刑事", "法院", "人民", "本院", "案件", "审判", "庭审", "联系", "电话", "书记员", "法官助理", "承办人", "保安", "保安室", "总机", "传真", "值班", "信访", "立案", "送达"}


def _enhance_ocr_image(img: Image.Image) -> Optional[Image.Image]:
    """对表格型照片做去表格线、去噪、放大与 Otsu 二值化增强；非表格或无有效增强时返回 None。

    先精确检测并抹除横竖长表格线（仅线像素，不误伤文字），再做去噪与 Otsu 二值化，
    使 Tesseract 能以“姓名 + 电话”同行方式识别通讯录表格。
    """
    try:
        import cv2
        import numpy as np
        from PIL import Image
    except Exception:
        return None
    arr = np.array(img.convert("L"))
    if max(arr.shape) > 2400:
        f = 2400 / max(arr.shape)
        big = cv2.resize(arr, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC)
    else:
        big = arr.copy()
    dn = cv2.fastNlMeansDenoising(big, None, 7, 7, 21)
    bw = cv2.adaptiveThreshold(dn, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 31, 8)
    h, w = bw.shape
    kh = max(6, int(w * 0.06))
    kv = max(6, int(h * 0.14))
    horiz = cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (kh, 1)))
    vert = cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, kv)))
    line = cv2.add(horiz, vert)
    if not line.any():
        return None
    clean = dn.copy().astype(np.int16)
    clean[line > 0] = 255
    clean = clean.astype(np.uint8)
    _, otsu = cv2.threshold(clean, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return Image.fromarray(otsu)


def _vision_ocr_image(data: bytes) -> str:
    """优先调用 macOS Vision 的本地中文 OCR，并按版面坐标还原表格行。

    Apple Vision 对拍照件的中文印刷体、反光和轻微透视比 Tesseract 稳定得多；
    所有处理仍在本机完成。非 macOS 或 Vision 不可用时返回空串，由 Tesseract 兜底。
    """
    helper = Path(__file__).with_name("court_directory_vision_ocr.swift")
    binary = macos_helper('APEXVisionOCR')
    if binary is None and (not helper.is_file() or not shutil.which("swift")):
        return ""
    try:
        run = subprocess.run(
            [str(binary)] if binary else ["swift", str(helper)], input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=20, check=True,
        )
        payload = json.loads(run.stdout.decode("utf-8"))
        items = payload.get("items", []) if isinstance(payload, dict) else []
    except Exception:
        return ""
    cells = []
    for item in items:
        try:
            text = str(item.get("text") or "").strip()
            x, y, height = float(item["x"]), float(item["y"]), float(item["height"])
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
        if text:
            cells.append((y, x, max(height, 0.001), text))
    if not cells:
        return ""
    # 以姓名列本身定位每行。左侧同时有部门列时，部门与姓名不能各开启一行。
    def center_y(cell: Any) -> float:
        return cell[0] + cell[2] / 2

    name_header = next((cell for cell in sorted(cells) if cell[3] in {"姓名", "人员姓名", "联系人"}), None)
    anchors = []
    if name_header and any(re.search(r"电[话話]|甩话|手机", cell[3])
                           and abs(center_y(cell) - center_y(name_header)) < name_header[2] for cell in cells):
        anchors = sorted(center_y(cell) for cell in cells
                         if abs(cell[1] - name_header[1]) < 0.065 and center_y(cell) >= center_y(name_header))
    if len(anchors) >= 2:
        tolerance = min(name_header[2] * 0.55, (anchors[1] - anchors[0]) / 4)
        boundaries = [anchor - tolerance for anchor in anchors]
        rows = [[] for _ in anchors]
        headings = []
        for cell in sorted(cells):
            index = bisect_right(boundaries, center_y(cell)) - 1
            if index < 0:
                headings.append([cell])
            else:
                rows[index].append(cell)
        lines = headings + rows
    else:
        lines = []
        for cell in sorted(cells, key=lambda value: (value[0], value[1])):
            if lines:
                previous = lines[-1]
                average_y = sum(value[0] for value in previous) / len(previous)
                tolerance = max(0.012, max(cell[2], *(value[2] for value in previous)) * 0.8)
                if abs(cell[0] - average_y) <= tolerance:
                    previous.append(cell)
                    continue
            lines.append([cell])
    return "\n".join(" | ".join(value[3] for value in sorted(line, key=lambda value: value[1])) for line in lines)


def ocr_image_bytes(data: bytes) -> str:
    """本机 Tesseract OCR（与“开庭提醒-上传截图识别”同方案，不联网、不收费）。

    对表格型通讯录照片自动去表格线、放大、去噪与 Otsu 二值化增强，再以
    psm 6 / psm 4 双模式识别拼接收敛结果；无 OpenCV 时回退为对比度增强直识别。
    """
    if os.name == 'nt':
        from .windows_components import local_text
        try:
            if result := local_text(data):
                return result
        except (ImportError, RuntimeError, ValueError, OSError):
            pass  # Existing external Tesseract installations still work.
    vision_text = _vision_ocr_image(data)
    vision_phones = len(PHONE_RE.findall(vision_text))
    if vision_phones >= 3:
        return vision_text
    try:
        from PIL import Image, ImageOps
        import pytesseract
    except ImportError as exc:
        if vision_text.strip():
            return vision_text
        raise HTTPException(status_code=503, detail="本机 OCR 组件不可用，可直接粘贴正文") from exc
    if not os.path.isabs(getattr(pytesseract.pytesseract, "tesseract_cmd", "") or ""):
        detected = shutil.which("tesseract") or next((c for c in ("/usr/local/bin/tesseract", "/opt/homebrew/bin/tesseract", "/usr/bin/tesseract") if os.path.isfile(c)), "")
        if detected:
            pytesseract.pytesseract.tesseract_cmd = detected
        elif vision_text.strip():
            return vision_text
    try:
        img = Image.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img).convert("L")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"图片无法解析：{exc}")
    candidates: list[Image.Image] = []
    enhanced = _enhance_ocr_image(img)
    if enhanced is not None:
        candidates.append(enhanced)
    else:
        candidates.append(ImageOps.autocontrast(img))
    texts: list[str] = []
    for candidate in candidates:
        candidate_texts: list[str] = []
        for config in ("--psm 6", "--psm 4"):
            try:
                text = pytesseract.image_to_string(candidate, lang="chi_sim", config=config)
            except Exception:
                continue
            if text.strip():
                candidate_texts.append(text)
        # 表格型通讯录用纯 chi_sim，让“姓名 + 电话”尽量落在同一行、姓名更准确；
        # psm 4 在 psm 6 未识别出电话时兜底。
        if candidate_texts and len(re.findall(PHONE_RE.pattern, candidate_texts[0])) >= 1:
            texts.append(candidate_texts[0])
        elif candidate_texts:
            texts.append("".join(candidate_texts))
    fallback = "\n".join(texts)
    return fallback if len(PHONE_RE.findall(fallback)) > vision_phones or not vision_text.strip() else vision_text


def _ocr_phone_leniency(text: str) -> str:
    """修正本机 OCR 对数字的常见误读，提高电话识别率。

    竖线（| ｜）是表格列分隔符或 OCR 残影，不转成数字，交由后续姓名/字段清洗剥离。
    """
    if not text:
        return text
    fixed = []
    for ch in text:
        if ch in "oO":
            fixed.append("0")
        elif ch in "lI":
            fixed.append("1")
        elif ch in "cC":
            fixed.append("0")
        elif ch in "sS":
            fixed.append("5")
        elif ch in "zZ":
            fixed.append("2")
        elif ch in "bB":
            fixed.append("8")
        elif ch in "gG":
            fixed.append("9")
        elif ch in "qQ":
            fixed.append("9")
        else:
            fixed.append(ch)
    return "".join(fixed)


def register_court_directory_routes(app: Any, get_db: Callable[[], Any], frontend_dir: Path, weixin_fetcher: Optional[Callable[[str], Any]] = None) -> None:
    def now() -> str:
        return dt.datetime.now().isoformat(timespec="seconds")

    def norm(value: Any) -> str:
        return re.sub(r"\s+", "", str(value or "")).strip()

    def canonical_department(value: Any) -> str:
        text = norm(value)
        # 去掉“政治部(机关党委)”“立案庭（诉讼服务中心）”等括号说明，归并到主体部门。
        m = re.match(r"^([\u4e00-\u9fff]{2,12})[（(]", text)
        if m:
            text = m.group(1)
        return DEPT_ALIASES.get(text, text)

    def normalized_phone(value: Any) -> str:
        return re.sub(r"[^0-9]", "", unicodedata.normalize("NFKC", str(value or "")))

    def valid_phone(value: Any) -> bool:
        if not re.fullmatch(r"[0-9\s()\-—–－]+", unicodedata.normalize("NFKC", str(value or ""))):
            return False
        digits = normalized_phone(value)
        # 全国法院诉讼服务热线。它是有效的五位号码，不应被通用座机规则过滤。
        if digits == "12368":
            return True
        # 8 位日期（例如 20240603）不能误识别成座机分机。
        if re.fullmatch(r"20\d{6}", digits):
            return False
        if re.fullmatch(r"1[3-9]\d{9}", digits):
            return True
        if re.fullmatch(r"0\d{9,11}", digits):
            return True
        return bool(re.fullmatch(r"[2-9]\d{6,7}", digits))

    def normalize_published(value: Any) -> str:
        """把各种发布时间写法统一成 ISO 格式（2026-07-31T08:00:00）。"""
        text = norm(value)
        if not text:
            return ""
        m = re.search(r"(\d{4})[-/年.](\d{1,2})[-/月.](\d{1,2})", text)
        if not m:
            return text[:60]
        date_part = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
        t = re.search(r"(\d{1,2})[:：](\d{2})", text)
        time_part = f"T{int(t.group(1)):02d}:{t.group(2)}:00" if t else "T00:00:00"
        return date_part + time_part

    def extract_publish_time(soup: Any, weixin_time: str = "") -> str:
        """从页面元数据或显式时间节点中提取公开来源的发布时间。"""
        if weixin_time:
            return normalize_published(weixin_time)
        for attrs in ({"property": "article:published_time"}, {"name": "article:published_time"},
                      {"property": "og:article:published_time"}, {"name": "og:article:published_time"},
                      {"property": "og:release_date"}, {"name": "parsely-pub-date"}, {"name": "publish_date"},
                      {"name": "date"}, {"itemprop": "datePublished"}):
            tag = soup.find("meta", attrs=attrs)
            if tag and tag.get("content") and re.search(r"\d{4}", str(tag["content"])):
                return normalize_published(tag["content"])
        node = soup.find(id="publish_time") or soup.find("time")
        if not node:
            node = soup.find(attrs={"class": re.compile(r"publish[_ ]?time|entry[_ -]?date|post[_ -]?date", re.I)})
        if node:
            text = norm(node.get_text(" ", strip=True))
            if re.search(r"\d{4}", text):
                return normalize_published(text)
        return ""

    def ensure_schema() -> None:
        with get_db() as conn:
            conn.executescript("""
            CREATE TABLE IF NOT EXISTS court_directory_courts (
              id INTEGER PRIMARY KEY AUTOINCREMENT, parent_id INTEGER, name TEXT NOT NULL, normalized_name TEXT NOT NULL UNIQUE,
              court_level TEXT NOT NULL DEFAULT '', province TEXT DEFAULT '', city TEXT DEFAULT '', is_phase_one INTEGER DEFAULT 0,
              created_at TEXT NOT NULL, updated_at TEXT NOT NULL, FOREIGN KEY(parent_id) REFERENCES court_directory_courts(id));
            CREATE INDEX IF NOT EXISTS idx_court_directory_courts_parent ON court_directory_courts(parent_id);
            CREATE TABLE IF NOT EXISTS court_directory_departments (
              id INTEGER PRIMARY KEY AUTOINCREMENT, court_id INTEGER NOT NULL, name TEXT NOT NULL, normalized_name TEXT NOT NULL,
              aliases_json TEXT DEFAULT '[]', created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
              UNIQUE(court_id, normalized_name), FOREIGN KEY(court_id) REFERENCES court_directory_courts(id));
            CREATE TABLE IF NOT EXISTS court_directory_people (
              id INTEGER PRIMARY KEY AUTOINCREMENT, court_id INTEGER NOT NULL, name TEXT NOT NULL, normalized_name TEXT NOT NULL,
              manual_status TEXT DEFAULT '', status_note TEXT DEFAULT '', status_at TEXT DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
              UNIQUE(court_id, normalized_name), FOREIGN KEY(court_id) REFERENCES court_directory_courts(id));
            CREATE TABLE IF NOT EXISTS court_directory_affiliations (
              id INTEGER PRIMARY KEY AUTOINCREMENT, person_id INTEGER NOT NULL, department_id INTEGER, position TEXT DEFAULT '',
              status TEXT DEFAULT 'unknown', effective_at TEXT DEFAULT '', ended_at TEXT DEFAULT '', source_id INTEGER, created_at TEXT NOT NULL,
              UNIQUE(person_id, department_id, position, source_id));
            CREATE TABLE IF NOT EXISTS court_directory_sources (
              id INTEGER PRIMARY KEY AUTOINCREMENT, source_kind TEXT NOT NULL, source_url TEXT DEFAULT '', title TEXT DEFAULT '', raw_text TEXT DEFAULT '',
              published_at TEXT DEFAULT '', collected_at TEXT NOT NULL, fingerprint TEXT NOT NULL UNIQUE, case_id INTEGER, case_title TEXT DEFAULT '', case_number TEXT DEFAULT '');
            CREATE TABLE IF NOT EXISTS court_directory_contacts (
              id INTEGER PRIMARY KEY AUTOINCREMENT, owner_kind TEXT NOT NULL, owner_id INTEGER NOT NULL, phone TEXT NOT NULL, normalized_phone TEXT NOT NULL,
              email TEXT DEFAULT '', manual_status TEXT DEFAULT '', status_note TEXT DEFAULT '', status_at TEXT DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
              UNIQUE(owner_kind, owner_id, normalized_phone));
            CREATE TABLE IF NOT EXISTS court_directory_contact_observations (
              id INTEGER PRIMARY KEY AUTOINCREMENT, contact_id INTEGER NOT NULL, source_id INTEGER NOT NULL, observed_at TEXT DEFAULT '', evidence TEXT DEFAULT '', created_at TEXT NOT NULL,
              UNIQUE(contact_id, source_id), FOREIGN KEY(contact_id) REFERENCES court_directory_contacts(id), FOREIGN KEY(source_id) REFERENCES court_directory_sources(id));
            CREATE TABLE IF NOT EXISTS court_directory_import_batches (
              id INTEGER PRIMARY KEY AUTOINCREMENT, url TEXT NOT NULL, title TEXT DEFAULT '', raw_text TEXT DEFAULT '', published_at TEXT DEFAULT '',
              status TEXT NOT NULL DEFAULT 'preview', extraction_json TEXT DEFAULT '[]', created_at TEXT NOT NULL, confirmed_at TEXT DEFAULT '');
            CREATE TABLE IF NOT EXISTS court_directory_audit_logs (
              id INTEGER PRIMARY KEY AUTOINCREMENT, target_kind TEXT NOT NULL, target_id INTEGER NOT NULL, action TEXT NOT NULL, detail_json TEXT DEFAULT '{}', created_at TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS idx_court_directory_people_court_name ON court_directory_people(court_id, normalized_name);
            CREATE INDEX IF NOT EXISTS idx_court_directory_contacts_owner ON court_directory_contacts(owner_kind, owner_id);
            """)
            # 兼容早期库：为 contacts 补充 email 列。
            try:
                if "email" not in {r["name"] for r in conn.execute("PRAGMA table_info(court_directory_contacts)").fetchall()}:
                    conn.execute("ALTER TABLE court_directory_contacts ADD COLUMN email TEXT DEFAULT ''")
            except Exception:
                pass
            seed_courts(conn)
            conn.commit()

    def court_id(conn: Any, name: str, create: bool = False) -> int | None:
        value = norm(name)
        if not value:
            return None
        row = conn.execute("SELECT id FROM court_directory_courts WHERE normalized_name=? AND court_level<>'分组'", (value,)).fetchone()
        if row:
            return int(row[0])
        if not create:
            # 公开资料常省略城市前缀，例如“南山区人民法院”。仅在唯一命中既有法院时归入，
            # 绝不据此新增或跨法院合并。
            if value in {"法院", "人民法院", "法庭"}:
                return None
            candidates = conn.execute("""SELECT id FROM court_directory_courts
                WHERE SUBSTR(normalized_name, -LENGTH(?))=? AND court_level<>'分组' LIMIT 2""", (value, value)).fetchall()
            if len(candidates) == 1:
                return int(candidates[0][0])
            return None
        stamp = now()
        # 按省份（含直辖市）找对应高级人民法院作为父级；无法识别省份时挂顶层。
        province = next((p for p, _ in PROVINCES if p in value), "")
        parent = None
        if province:
            parent = conn.execute("SELECT id FROM court_directory_courts WHERE normalized_name=? AND court_level='高级'", (f"{province}高级人民法院",)).fetchone()
        cur = conn.execute("INSERT INTO court_directory_courts(parent_id,name,normalized_name,court_level,province,is_phase_one,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)", (int(parent[0]) if parent else None, value, value, "基层", province, 1, stamp, stamp))
        return int(cur.lastrowid)

    def insert_court(conn: Any, name: str, parent_id: int | None, level: str, province: str = "", city: str = "", phase: int = 0) -> int:
        stamp = now()
        conn.execute("INSERT OR IGNORE INTO court_directory_courts(parent_id,name,normalized_name,court_level,province,city,is_phase_one,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)", (parent_id, name, norm(name), level, province, city, phase, stamp, stamp))
        return int(conn.execute("SELECT id FROM court_directory_courts WHERE normalized_name=?", (norm(name),)).fetchone()[0])

    def seed_courts(conn: Any) -> None:
        supreme = insert_court(conn, "最高人民法院", None, "最高")
        circuit_group = insert_court(conn, "巡回法庭", supreme, "分组")
        for idx in range(1, 7):
            insert_court(conn, f"最高人民法院第{idx}巡回法庭", circuit_group, "巡回法庭")
        # 兼容早期版本：把曾直接挂在最高院下的六个巡回法庭归入统一折叠组。
        conn.execute("UPDATE court_directory_courts SET parent_id=? WHERE name GLOB '最高人民法院第*巡回法庭'", (circuit_group,))
        for province, kind in PROVINCES:
            high_name = f"{province}高级人民法院" if kind != "直辖市" else f"{province}高级人民法院"
            high = insert_court(conn, high_name, supreme, "高级", province)
            if province == "广东省":
                for name, city, level in GUANGDONG_COURTS:
                    insert_court(conn, name, high, level, province, city, 1)
                for name in GUANGDONG_BASIC:
                    city = next((c for c in ("广州市", "深圳市", "佛山市", "东莞市", "中山市") if c[:2] in name), "")
                    insert_court(conn, name, high, "基层", province, city, 1)
        rebuild_hierarchy(conn)

    def rebuild_hierarchy(conn: Any) -> None:
        """把广东节点修正为 高院 → 中院 → 基层院，兼容早期扁平初始化的数据。"""
        high = conn.execute("SELECT id FROM court_directory_courts WHERE normalized_name='广东省高级人民法院'").fetchone()
        if not high:
            return
        high_id = int(high[0])
        rows = conn.execute("SELECT id,name,city,court_level FROM court_directory_courts WHERE province='广东省'").fetchall()
        intermediate_by_city = {}
        for row in rows:
            if row["court_level"] == "中级":
                intermediate_by_city[norm(row["city"])] = int(row["id"])
                conn.execute("UPDATE court_directory_courts SET parent_id=? WHERE id=?", (high_id, row["id"]))
        # 广州互联网法院、广州知识产权法院归入广州市中级人民法院下级。
        gz_mid = conn.execute("SELECT id FROM court_directory_courts WHERE normalized_name='广州市中级人民法院'").fetchone()
        if gz_mid:
            for name in ("广州互联网法院", "广州知识产权法院"):
                conn.execute("UPDATE court_directory_courts SET parent_id=? WHERE normalized_name=?", (gz_mid[0], name))
        for row in rows:
            if row["court_level"] != "基层":
                continue
            city = norm(row["city"])
            parent_id = intermediate_by_city.get(city)
            if not parent_id:
                parent_id = next((value for key, value in intermediate_by_city.items() if key and (key[:2] in norm(row["name"]) or key in norm(row["name"]))), None)
            if parent_id:
                conn.execute("UPDATE court_directory_courts SET parent_id=? WHERE id=?", (parent_id, row["id"]))

    def source_fingerprint(kind: str, url: str, raw: str) -> str:
        return hashlib.sha256(f"{kind}|{url}|{raw}".encode()).hexdigest()

    def source_upsert(conn: Any, kind: str, url: str, title: str, raw: str, published_at: str = "", case_id: int | None = None, case_title: str = "", case_number: str = "") -> int:
        fingerprint = source_fingerprint(kind, url, raw)
        row = conn.execute("SELECT id FROM court_directory_sources WHERE fingerprint=?", (fingerprint,)).fetchone()
        if row:
            if case_number:
                conn.execute("UPDATE court_directory_sources SET case_number=? WHERE id=? AND COALESCE(case_number,'')=''",
                             (case_number, row[0]))
            return int(row[0])
        cur = conn.execute("INSERT INTO court_directory_sources(source_kind,source_url,title,raw_text,published_at,collected_at,fingerprint,case_id,case_title,case_number) VALUES(?,?,?,?,?,?,?,?,?,?)", (kind, url, title[:300], raw[:120000], published_at, now(), fingerprint, case_id, case_title[:300], case_number[:200]))
        return int(cur.lastrowid)

    def entry_problem(cid: int | None, entry: dict[str, Any]) -> str:
        if not cid:
            return "请填写通讯录内可识别的法院名称"
        if not valid_phone(entry.get("phone")):
            return "联系电话格式不正确"
        if not (norm(entry.get("name")) or canonical_department(entry.get("department"))):
            return "请填写姓名或部门"
        return ""

    def upsert_entry(conn: Any, source_id: int, entry: dict[str, Any]) -> dict[str, Any]:
        court_name, name = norm(entry.get("court")), str(entry.get("name") or "").strip()
        dept_name, position = canonical_department(entry.get("department")), norm(entry.get("position"))
        phone, observed = norm(entry.get("phone")), norm(entry.get("observed_at"))
        email = norm(entry.get("email"))[:120]
        # 法院树是受控主数据；自由文本只能匹配既有法院，绝不据此反向创建节点。
        cid = court_id(conn, court_name, create=False)
        problem = entry_problem(cid, entry)
        if problem:
            return {"ok": False, "reason": problem}
        did = None
        if dept_name:
            stamp = now()
            conn.execute("INSERT OR IGNORE INTO court_directory_departments(court_id,name,normalized_name,aliases_json,created_at,updated_at) VALUES(?,?,?,?,?,?)", (cid, dept_name, dept_name, json.dumps([k for k, v in DEPT_ALIASES.items() if v == dept_name], ensure_ascii=False), stamp, stamp))
            did = int(conn.execute("SELECT id FROM court_directory_departments WHERE court_id=? AND normalized_name=?", (cid, dept_name)).fetchone()[0])
        owner_kind, owner_id = "department", did
        person_id = None
        if name:
            stamp = now()
            conn.execute("INSERT OR IGNORE INTO court_directory_people(court_id,name,normalized_name,created_at,updated_at) VALUES(?,?,?,?,?)", (cid, name, norm(name), stamp, stamp))
            person_id = int(conn.execute("SELECT id FROM court_directory_people WHERE court_id=? AND normalized_name=?", (cid, norm(name))).fetchone()[0])
            aff_exists = conn.execute("SELECT id FROM court_directory_affiliations WHERE person_id=? AND COALESCE(department_id,-1)=? AND position=? AND COALESCE(source_id,-1)=?", (person_id, did if did is not None else -1, position, source_id if source_id is not None else -1)).fetchone()
            if not aff_exists:
                conn.execute("INSERT INTO court_directory_affiliations(person_id,department_id,position,status,effective_at,source_id,created_at) VALUES(?,?,?,?,?,?,?)", (person_id, did, position, "unknown", observed, source_id, stamp))
            owner_kind, owner_id = "person", person_id
        if not owner_id:
            return {"ok": False, "reason": "缺少人员或部门"}
        clean_phone, stamp = normalized_phone(phone), now()
        conn.execute("INSERT OR IGNORE INTO court_directory_contacts(owner_kind,owner_id,phone,normalized_phone,email,created_at,updated_at) VALUES(?,?,?,?,?,?,?)", (owner_kind, owner_id, phone, clean_phone, email, stamp, stamp))
        contact_id = int(conn.execute("SELECT id FROM court_directory_contacts WHERE owner_kind=? AND owner_id=? AND normalized_phone=?", (owner_kind, owner_id, clean_phone)).fetchone()[0])
        if email:
            conn.execute("UPDATE court_directory_contacts SET email=? WHERE id=? AND COALESCE(email,'')=''", (email, contact_id))
        observation = conn.execute("INSERT OR IGNORE INTO court_directory_contact_observations(contact_id,source_id,observed_at,evidence,created_at) VALUES(?,?,?,?,?)", (contact_id, source_id, observed, str(entry.get("evidence") or "").strip()[:800], stamp))
        return {"ok": True, "added": observation.rowcount == 1, "court_id": cid, "person_id": person_id, "department_id": did, "contact_id": contact_id}

    def detect_court_names(text: str) -> list[str]:
        """从正文中检测法院全称（如“北京市朝阳区人民法院”），按出现顺序去重返回。"""
        names: list[str] = []
        for m in re.finditer(r"[\u4e00-\u9fff]{2,10}人民法院", text or ""):
            name = m.group(0)
            if name not in names:
                names.append(name)
        if not names:
            for m in re.finditer(r"[\u4e00-\u9fff]{2,8}法院(?!电话|通讯录|联系|办公|地址|诉讼|接待)", text or ""):
                name = m.group(0)
                if name not in names:
                    names.append(name)
        return names

    def split_court_segments(conn: Any, text: str, default_court: str = "", *, keep_columns: bool = False) -> list[tuple[str, list[str]]]:
        """按法院名把正文切成段，每段内的行归属该法院，避免跨院串号。"""
        segments: list[tuple[str, list[str]]] = []
        if not text:
            return segments
        # 公众号的“法院名称：部门电话”常不是表格；文章还会同时出现已预置和
        # 未预置的法院。逐行识别标题可避免未预置法院的号码继续归入上一家法院，
        # 也避免 ``str.find`` 只找到同名法院的第一次出现。
        known_names = [str(row[0]) for row in conn.execute(
            "SELECT name FROM court_directory_courts ORDER BY LENGTH(name) DESC"
        )]
        headings: list[tuple[int, str]] = []
        offset = 0
        for raw_line in text.splitlines(keepends=True):
            line = norm(raw_line) if not re.search(r"[\t|｜]", raw_line) else ""
            # 仅接受行首的项目符号/编号后的法院名，避免正文中提及其他法院时误切段。
            match = re.search(
                r"^(?:[⚫●•#\-—、\d０-９一二三四五六七八九十\ufe0f]+[.．、:：]?\s*)?"
                r"([\u4e00-\u9fff]{2,16}(?:人民法院|法院))(?=[：:\s]|通讯录|联系方式|联系电话|$)",
                line,
            )
            if match:
                candidate = match.group(1)
                # “韶关市乐昌市人民法院”一类带地市前缀的写法，优先归并到已
                # 收录的标准院名；没有标准名时仍保留原标题，待确认写入时建节点。
                court_name = next((name for name in known_names if name in candidate), "")
                if not court_name:
                    # 来源有时将基层院写作“湛江市廉江法院”；数据库标准名则是
                    # “廉江市人民法院”。仅在末段地名能唯一匹配时归并，避免猜测。
                    short_tail = re.sub(r"(?:人民)?法院$", "", candidate).rsplit("市", 1)[-1]
                    aliases = [name for name in known_names
                               if short_tail and re.sub(r"(?:人民)?法院$", "", name).startswith(short_tail)]
                    court_name = aliases[0] if len(aliases) == 1 else candidate
                headings.append((offset, court_name))
            offset += len(raw_line)
        def segment_lines(value: str) -> list[str]:
            return [line if keep_columns else norm(line) for line in value.splitlines() if norm(line)]

        if headings and headings[0][0] and keep_columns:
            prefix = text[:headings[0][0]]
            if re.search(r"[\t|｜]", prefix):
                segments.append(("", segment_lines(prefix)))
            else:
                headings[0] = (0, headings[0][1])
        for i, (idx, name) in enumerate(headings):
            end = headings[i + 1][0] if i + 1 < len(headings) else len(text)
            segments.append((name, segment_lines(text[idx:end])))
        if not segments:
            segments.append((default_court, segment_lines(text)))
        return segments

    court_pattern = re.compile(r"[\u4e00-\u9fff]{2,6}法庭")
    dept_names_sorted = sorted(("立案庭", "诉讼服务中心", "执行局", "执行一庭", "执行二庭", "执行三庭", "综合办公室", "审判管理办公室", "审管办", "政治部", "督察室", "法警队", "司法警察大队", "法院诉讼服务热线", "刑事审判庭", "民事审判一庭", "民事审判二庭", "民事审判三庭", "综合审判庭", "综审判庭", "立案大厅", "送达组", "民庭内勤", "刑庭内勤", "信访投诉", "立案窗口", "信访接待室", "值班室", "总机", "传真", *DEPT_ALIASES.keys()), key=len, reverse=True)

    def line_department(line: str) -> str:
        """本行若为部门行（部门名开头，可带括号说明或紧跟电话），返回部门名；否则返回空串。"""
        m = court_pattern.match(line)
        if m and (len(line) == len(m.group(0)) or line[len(m.group(0))] in "(（"):
            return m.group(0)
        # “执行电话：0757-88266655、88266680”“立案咨询：0757-12368”这类“职能+电话”行。
        m = re.match(r"^(立案咨询|立案|信访|执行|办公|值班|咨询)(?:电话)?[：:]", line)
        if m:
            return {"立案咨询": "立案庭", "立案": "立案庭", "信访": "信访接待室", "执行": "执行局", "办公": "综合办公室", "值班": "值班室", "咨询": "法院诉讼服务热线"}[m.group(1)]
        # “…快速搜索部门姓名/事项电话综合信息总机”这类行尾部门词，其电话通常在下一行。
        if line.endswith("总机") or line.endswith("综合信息"):
            return "总机"
        for name in dept_names_sorted:
            if not line.startswith(name):
                continue
            rest = line[len(name):]
            # 部门名后紧跟括号说明（立案庭（诉讼服务中心）…）、冒号、或直接是电话数字（送达组83009829）。
            if not rest or rest[0] in "(（：:，,、" or rest[0].isdigit():
                return name
        return ""

    def extract_phones(line: str, hotline: bool = False) -> list[str]:
        """提取行内电话；热线段允许 12368 等 5 位政务热线。"""
        if hotline:
            phones = HOTLINE_RE.findall(line)
        else:
            phones = PHONE_RE.findall(line)
            for extra in HOTLINE_RE.findall(line):
                if extra not in phones:
                    phones.append(extra)
        return phones

    def phones_on_line(line: str, hotline: bool = False) -> list[str]:
        """提取同一行号码，并补全“0759-2290369/2290556”后的省略区号。"""
        phones = extract_phones(line, hotline=hotline)
        prefix_match = re.search(r"(?<!\d)(0\d{2,3})\s*[-—－]\s*[2-9]\d{6,7}", line)
        if prefix_match and re.search(r"[/、,，]\s*[2-9]\d{6,7}(?!\d)", line):
            prefix = prefix_match.group(1)
            phones = [f"{prefix}-{phone}" if re.fullmatch(r"[2-9]\d{6,7}", normalized_phone(phone)) else phone
                      for phone in phones]
        return phones

    def local_extract(conn: Any, text: str, default_court: str = "") -> list[dict[str, str]]:
        entries: list[dict[str, str]] = []
        for court_name, lines in split_court_segments(conn, text, default_court):
            last_dept = ""
            for line in lines:
                inline_dept = line_department(line)
                if inline_dept:
                    last_dept = inline_dept
                # 本机 OCR 把数字误读成字母时，先做一次宽容修正，再提取电话与姓名，提升表格识别率。
                lenient = _ocr_phone_leniency(line)
                matches = list(PHONE_RE.finditer(lenient))
                phones = extract_phones(lenient, hotline=(inline_dept == "法院诉讼服务热线"))
                role_first = re.search(r"(?:法官助理|书记员|承办人|审判员|法官)\s*[：:]?\s*([\u4e00-\u9fff]{2,4})", lenient)
                name_first = re.search(r"([\u4e00-\u9fff]{2,4})\s*(?:法官助理|书记员|审判员|法官)", lenient)
                name_phone = re.search(r"([\u4e00-\u9fff]{2,4})[，,\s]*电话[：:]", lenient)
                # 无职务、无“电话：”字样的纯“姓名 电话”表格行（如 张焕然 86302380）。
                # 本机 OCR 会在列间残留竖线/空格，先剥离分隔符，再取电话前末尾的中文姓名。
                name_inline = None
                if lenient and not (role_first or name_first or name_phone) and matches and not line_department(line):
                    seg = re.sub(r"[|｜\s]+", "", lenient[:matches[0].start()])
                    nm = re.search(r"([\u4e00-\u9fff]{2,3})$", seg)
                    if nm and nm.group(1) not in NON_PERSON_NAMES:
                        name_inline = nm
                name = role_first.group(1) if role_first else (name_first.group(1) if name_first else (name_phone.group(1) if name_phone else (name_inline.group(1) if name_inline else "")))
                evidence = line.strip()
                if name in NON_PERSON_NAMES or name.endswith(("大队", "法庭", "立案庭", "执行局", "办公室", "法警队", "督察室", "政治部", "服务热线", "审判庭", "一庭", "二庭", "三庭", "四庭", "五庭", "六庭", "团队", "庭")) or any(w in name for w in ("查询", "咨询", "办公", "值班", "信访", "档案", "立案", "诉讼", "监督", "受理", "接待", "总机", "留言", "服务", "热线", "传真", "应急", "保全", "投诉", "大厅", "窗口", "送达", "内勤", "外勤", "电话", "信息", "综合", "部门", "号码", "事项", "保安", "值班室", "信访接待")) or any(token in name for token in ("法院", "审", "执行", "案件")):
                    name = ""
                # “庭长刘黎电话：010-85998733”等带职务前缀的姓名，剥离职务后保留姓名。
                if name:
                    for prefix in ("副庭长", "庭长", "副局长", "局长", "副院长", "院长", "审判长", "法官助理", "书记员", "审判员", "承办人", "内勤", "外勤", "法官"):
                        if name.startswith(prefix) and len(name) > len(prefix):
                            name = name[len(prefix):]
                            break
                # 部门名开头却紧接着大量“姓名+电话”连续串的行（如“立案庭（诉讼服务中心）朱江83009801吴宇晖…”）
                # 是人员列表而非部门电话行；本行无姓名可配对时，不能把整行电话当作该部门的号码，
                # 否则会把所有人员电话都挂到部门下。这类行由结构化解析处理，这里直接跳过。
                if not name and len([
                    m for m in re.findall(r"([\u4e00-\u9fff]{2,3})(?:[2-9]\d{6,7}|1[3-9]\d{9})", line)
                    if m not in NON_PERSON_NAMES
                    and not any(w in m for w in ("法院", "电话", "通讯", "人民", "部门", "法官", "助理", "庭长", "局长", "查询", "咨询", "办公", "值班", "信访", "档案", "立案", "诉讼", "监督", "受理", "接待", "总机", "留言", "服务", "热线", "传真", "应急", "保全", "投诉", "大厅", "窗口", "送达", "内勤", "外勤", "信息", "综合", "号码", "事项"))
                    and not m.endswith(("庭", "局", "组", "厅", "窗口", "室", "队", "所", "内勤", "外勤"))
                ]) >= 2:
                    continue
                position = next((x for x in ("法官助理", "书记员", "法官", "审判员", "承办人") if x in lenient), "")
                department = inline_dept or last_dept
                emails = EMAIL_RE.findall(line)
                for phone in phones:
                    entries.append({"court": court_name, "department": department, "name": name, "position": position, "phone": phone, "email": emails[0] if emails else "", "evidence": evidence})
        return entries

    def table_directory_extract(conn: Any, text: str, default_court: str = "") -> list[dict[str, str]]:
        """解析 OCR 输出的“姓名｜外线电话｜内线电话”表格。

        通用正文解析会把表格标题、列标题和每一行拼成连续文字，从而让部门只落到
        少数联系人，甚至把内线号码当作另一条记录。这里以列标题为锚点逐行取第一
        个有效电话（外线），并把表格标题中的庭室信息应用到整张表。
        """
        rows = [line.strip() for line in (text or "").splitlines() if norm(line)]
        header_index = next((i for i, line in enumerate(rows)
                             if "姓名" in line and "电话" in line), -1)
        if header_index < 0:
            return []

        def title_department() -> str:
            title = "".join(rows[:header_index])
            # 旧版通讯录常以“刑庭通讯录”“民一庭通讯录”为标题；补足常用简称。
            aliases = {"刑庭": "刑事审判庭", "民庭": "民事审判庭"}
            for short, full in aliases.items():
                if short in title:
                    return full
            candidates = sorted((*DEPT_ALIASES.keys(), "刑事审判庭", "民事审判庭",
                                 "执行局", "立案庭", "综合审判庭"), key=len, reverse=True)
            matched = next((value for value in candidates if value in title), "")
            return canonical_department(matched)

        department = title_department()
        entries: list[dict[str, str]] = []
        seen: set[tuple[str, str]] = set()
        for line in rows[header_index + 1:]:
            lenient = _ocr_phone_leniency(line)
            phone_matches = list(PHONE_RE.finditer(lenient))
            if not phone_matches:
                continue
            # 表格第二列是外线电话；最后一列为内线分机，不能写入联系人电话。
            phone = phone_matches[0].group(0)
            if not valid_phone(phone):
                continue
            name_cell = lenient[:phone_matches[0].start()]
            name_cell = re.sub(r"[（(〔\[][^）)〕\]]*[）)〕\]]", "", name_cell)
            name = "".join(re.findall(r"[\u4e00-\u9fff]", name_cell))
            if not name:
                continue
            key = (name, normalized_phone(phone))
            if key in seen:
                continue
            seen.add(key)
            entries.append({"court": default_court, "department": department, "name": name,
                            "position": "", "phone": phone, "email": "", "evidence": line})
        # 至少三行才可确信这是人员表格，避免把正文中的偶然列标题误作通讯录。
        return entries if len(entries) >= 3 else []

    def delimited_directory_extract(conn: Any, text: str, default_court: str = "") -> list[dict[str, str]] | None:
        """Use the original cell boundaries from HTML, a pasted table or local OCR."""
        if not re.search(r"[\t|｜]", text):
            return None
        recognized = False
        entries = []
        for court, lines in split_court_segments(conn, text, default_court, keep_columns=True):
            prefix_match = re.search(r"((?:0\d{2,3}\s*[-—－]\s*)?\d{3,5})\s*\+\s*(?:以下\s*)?([4-6])\s*位", "\n".join(lines))
            prefix = normalized_phone(prefix_match.group(1)) if prefix_match else ""
            extension_length = int(prefix_match.group(2)) if prefix_match else 0
            columns = None
            current_department = ""
            for line in lines:
                tabular = "\t" in line
                cells = [value.strip() for value in (line.split("\t") if tabular else re.split(r"[|｜]", line))]
                labels = [norm(value) for value in cells]
                if not tabular:
                    labels = [label.replace("甩话", "电话") for label in labels]
                if len(cells) < 2:
                    columns = None
                    current_department = line_department(re.sub(r"(通讯录|联系方式|联系电话)$", "", labels[0]))
                    continue

                department_col = next((i for i, cell in enumerate(labels)
                                       if cell in {"部门", "庭室", "科室", "机构", "单位", "部门名称"}), None)
                name_col = next((i for i, cell in enumerate(labels)
                                 if cell in {"姓名", "人员", "联系人", "人员姓名", "法官姓名"}), None)
                phone_cols = [i for i, cell in enumerate(labels)
                              if re.fullmatch(r"外线(?:电话)?|办公电话|联系电话|电话号码?|电话|手机号(?:码)?|手机|座机|值班电话", cell)]
                if any("外线" in labels[i] for i in phone_cols):
                    phone_cols = [i for i in phone_cols if "外线" in labels[i] or labels[i].startswith("手机")]
                if phone_cols and (department_col is not None or name_col is not None):
                    position_col = next((i for i, cell in enumerate(labels) if cell in {"职位", "职务", "岗位"}), None)
                    columns = (department_col, name_col, position_col, phone_cols)
                    recognized = True
                    continue

                if columns:
                    department_col, name_col, position_col, phone_cols = columns
                    if department_col == 0 and current_department and len(cells) == max(phone_cols) and valid_phone(
                            cells[-1] if not prefix else (prefix + cells[-1] if len(cells[-1]) == extension_length else cells[-1])):
                        cells.insert(0, "")
                elif len(cells) == 3 and line_department(labels[0]):
                    department_col, name_col, position_col, phone_cols = 0, 1, None, [2]
                else:
                    continue

                department = cells[department_col] if department_col is not None and department_col < len(cells) else ""
                name = cells[name_col] if name_col is not None and name_col < len(cells) else ""
                if not tabular:
                    name = re.sub(r"〔[^〕]+〕$", "", name).strip()
                position = cells[position_col] if position_col is not None and position_col < len(cells) else ""
                current_department = department or current_department
                for column in phone_cols:
                    if column >= len(cells):
                        continue
                    value = unicodedata.normalize("NFKC", cells[column])
                    if not tabular:
                        value = _ocr_phone_leniency(value)
                    phones = phones_on_line(value)
                    if prefix and re.fullmatch(rf"\d{{{extension_length}}}", value):
                        phones = [prefix + value]
                    for phone in phones:
                        if valid_phone(phone) and (name or current_department):
                            entries.append({"court": court, "department": canonical_department(current_department),
                                            "name": name, "position": position, "phone": phone, "evidence": line})
        return dedupe_entries(entries) if recognized or entries else None

    def structured_directory_extract(text: str, default_court: str = "") -> list[dict[str, str]]:
        """解析公众号常见的连续排版通讯录，按“职务 + 姓名 + 电话”就近配对。"""
        if not default_court:
            detected = detect_court_names(text)
            default_court = detected[0] if detected else ""
        if not default_court:
            return []
        compact = re.sub(r"\s+", "", text or "")
        if not compact:
            return []
        position_terms = "法官助理|书记员|审判员|副庭长|庭长|副局长|局长|辅助人员|法警|内勤|外勤|法官|助理"
        phone_pattern = r"((?:0\d{2,3}[-— ]?)?[2-9]\d{6,7}|1[3-9]\d{9})"
        role_first = re.compile(rf"({position_terms})[：:]?([\u4e00-\u9fff]{{2,3}})[（(]*[^0-9\u4e00-\u9fff]{{0,8}}{phone_pattern}")
        name_first = re.compile(rf"(?<![\u4e00-\u9fff])([\u4e00-\u9fff]{{2,3}})({position_terms})[：:]?[^0-9\u4e00-\u9fff]{{0,8}}{phone_pattern}")
        department_markers = tuple(sorted((*DEPT_ALIASES.keys(), "民事审判第一庭", "民事审判第二庭", "民事审判第三庭", "民事审判一庭", "民事审判二庭", "民事审判三庭", "刑事审判庭", "民事庭", "刑庭", "少年庭", "速裁庭", "执行局", "立案庭", "立案大厅", "送达组", "民庭内勤", "刑庭内勤", "信访投诉", "立案窗口", "诉前联调室", "执行一庭", "执行二庭", "执行三庭"), key=len, reverse=True))
        entries: list[dict[str, str]] = []
        seen: set[tuple[str, str]] = set()

        def nearby_department(index: int) -> str:
            prefix = compact[max(0, index - 120):index]
            found = [(prefix.rfind(marker), marker) for marker in department_markers if prefix.rfind(marker) >= 0]
            m = court_pattern.search(prefix)
            if m:
                found.append((m.start(), m.group(0)))
            return canonical_department(max(found)[1]) if found else ""

        def append(name: str, position: str, phone: str, index: int, evidence: str, department: str = "") -> None:
            # “庭长刘黎电话：010-85998733”这类带职务前缀的姓名，剥离职务后按姓名入库，
            # 与 role_first 模式提取的“刘黎”去重合并，避免一人两条。
            for prefix in ("副庭长", "庭长", "副局长", "局长", "副庭长", "院长", "审判长", "法官助理", "书记员", "审判员", "承办人", "内勤", "外勤", "法官"):
                if name.startswith(prefix) and len(name) > len(prefix):
                    name = name[len(prefix):]
                    break
            non_person_cells = set(department_markers) | {"传真号", "扫描员", "银行收费", "调解室", "内勤", "咨询", "电话", "总机", "传真", "大厅", "窗口", "送达组", "信访投诉"}
            # 部门名残片（如“司法警察大队”被拆成“法警+察大队”）不能当人员入库。
            dept_suffix = name.endswith(("大队", "法庭", "立案庭", "执行局", "办公室", "法警队", "督察室", "政治部", "服务热线", "审判庭", "一庭", "二庭", "三庭", "四庭", "五庭", "六庭", "团队", "庭", "组", "厅", "窗口", "室", "内勤", "外勤"))
            function_words = ("查询", "咨询", "办公", "值班", "信访", "档案", "立案", "诉讼", "监督", "受理", "接待", "总机", "留言", "服务", "热线", "传真", "应急", "保全", "投诉", "大厅", "窗口", "送达", "内勤", "外勤", "电话", "信息", "综合", "部门", "号码", "事项", "庭内勤", "值班室", "信访接待")
            if not valid_phone(phone) or name in NON_PERSON_NAMES or name in non_person_cells or dept_suffix or any(w in name for w in function_words) or any(token in name for token in ("法院", "电话", "通讯", "人民", "部门", "庭长", "局长", "法官", "助理", "法庭", "保安", "总机", "传真", "值班", "信访", "送达", "大厅", "窗口", "内勤", "外勤")):
                return
            key = (name, normalized_phone(phone))
            if key in seen:
                return
            seen.add(key)
            entries.append({"court": default_court, "department": canonical_department(department) if department else nearby_department(index), "name": name, "position": position, "phone": phone, "evidence": evidence[:240]})

        for match in role_first.finditer(compact):
            append(match.group(2), match.group(1), match.group(3), match.start(), match.group(0))
        for match in name_first.finditer(compact):
            append(match.group(1), match.group(2), match.group(3), match.start(), match.group(0))
        # 很多法院通讯录就是“部门 + 姓名 + 电话”的三列表格，姓名旁没有职务。
        # 这类记录不能依赖职务词，否则会遗漏绝大多数立案庭、速裁庭等工作人员。
        department_pattern = "|".join(re.escape(marker) for marker in department_markers)
        generic_row = re.compile(rf"({department_pattern})([\u4e00-\u9fff]{{2,3}}){phone_pattern}")
        for match in generic_row.finditer(compact):
            append(match.group(2), "", match.group(3), match.start(), match.group(0), match.group(1))
        # “刘胜军电话：010-85998944”“张伟 电话：010-85998929”“黄泽群，电话：010-86377507”等无职务的姓名+电话行。
        # 按原始行匹配：这类行通常独占一行，行内匹配不会把“房间刘胜军电话”粘连误配。
        name_phone = re.compile(rf"([\u4e00-\u9fff]{{2,4}})[，,\s]*电话[：:]?\s*{phone_pattern}")
        for line in re.split(r"[\n；;]", text or ""):
            for match in name_phone.finditer(line):
                append(match.group(1), "", match.group(2), compact.find(line), line.strip())
        # 微信编辑器常把整段“姓名+电话”放进同一段落，人名与号码之间无空格/换行，
        # 例如“立案庭（诉讼服务中心）朱江83009801吴宇晖83009662…”。
        # 以部门标记/法庭名把紧凑文本切块，块内按“姓名(2-3字)+电话”贪心配对。
        # 注意：块边界只放真正的部门节点，不能把“送达组/民庭内勤/信访投诉”等职能电话词
        # 当作人员边界，否则会把紧跟在职能电话后的人员误归入该职能部门。
        compact_markers = tuple(sorted((*DEPT_ALIASES.keys(), "民事审判第一庭", "民事审判第二庭", "民事审判第三庭",
                                        "民事审判一庭", "民事审判二庭", "民事审判三庭", "刑事审判庭", "民事庭", "刑庭",
                                        "少年庭", "速裁庭", "执行局", "执行一庭", "执行二庭", "执行三庭", "立案庭",
                                        "诉讼服务中心", "诉前联调室", "综合审判庭", "综审判庭"), key=len, reverse=True))
        marker_hits: list[tuple[int, str]] = []
        for marker in compact_markers:
            pos = 0
            while True:
                i = compact.find(marker, pos)
                if i < 0:
                    break
                # 跳过括号内的部门说明（如“立案庭（诉讼服务中心）”里的“诉讼服务中心”）。
                if compact[i - 1] not in ("（", "("):
                    marker_hits.append((i, marker))
                pos = i + 1
        for m in court_pattern.finditer(compact):
            if compact[m.start() - 1] not in ("（", "("):
                marker_hits.append((m.start(), m.group(0)))
        marker_hits.sort(key=lambda x: x[0])
        block_markers: dict[int, str] = {}
        for pos, marker in marker_hits:
            if pos not in block_markers or len(marker) > len(block_markers[pos]):
                block_markers[pos] = marker
        block_positions = sorted(block_markers)
        name_tel = re.compile(rf"([\u4e00-\u9fff]{{2,3}})([2-9]\d{{6,7}}|1[3-9]\d{{9}})")
        for i, pos in enumerate(block_positions):
            end = block_positions[i + 1] if i + 1 < len(block_positions) else len(compact)
            seg = compact[pos:end]
            dept = block_markers[pos]
            for match in name_tel.finditer(seg):
                append(match.group(1), "", match.group(2), pos + match.start(), match.group(0), dept)
        return entries

    def line_directory_extract(conn: Any, text: str, default_court: str = "") -> list[dict[str, str]]:
        """解析“部门／职务／姓名／电话”逐行排版的通讯录。

        公众号文章常将每个字段拆成独立段落。例如“法官助理、示七某、83210000”
        会被普通逐行扫描误判为部门电话。这里仅在姓名紧邻电话时建立人员记录，
        并把同一庭室下的团队、窗口和传真等子标题保留为上下文，不作为部门覆盖。
        """
        department_titles = tuple(sorted((
            "立案庭", "刑事审判第一庭", "刑事审判第二庭", "刑事审判第三庭",
            "少年家事审判庭", "民事审判庭", "商事审判庭", "金融审判庭",
            "涉外商事审判庭", "房地产审判庭", "行政审判庭", "审判监督庭",
            "执行局", "审判管理办公室", "综合办公室", "政治部", "研究室",
            "司法警察大队", "赔偿委员会办公室", "环境资源审判庭", "知识产权审判庭",
        ), key=len, reverse=True))
        role_titles = {
            "法官助理", "书记员", "审判员", "法官", "员额法官", "返聘法官", "法警",
            "速录员", "辅助人员", "助理", "内勤", "外勤", "庭长", "副庭长", "院长",
            "副院长", "局长", "副局长", "审判长", "组长", "负责人",
        }
        one_person_roles = {"庭长", "副庭长", "院长", "副院长", "局长", "副局长", "审判长", "组长", "负责人"}
        non_person_labels = role_titles | {
            "传真", "传真号", "传真号码", "电话传真号", "办公电话", "诉讼服务热线",
            "团队", "综合组", "指导组", "速录组", "内勤组", "一审立案组", "二审立案组",
            "信访组", "材料接收室", "日常接访室", "律师接访室", "律师调解工作室",
            "东导诉区", "西导诉区", "查询咨询", "诉讼材料收转", "诉讼材料扫描",
            "便民服务岗", "法律咨询援助岗", "邮政专递", "立案窗口", "公证司法辅助",
            "诉讼费缴纳",
        }

        def department_title(line: str) -> str:
            for title in department_titles:
                if line == title or line.startswith(f"{title}（") or line.startswith(f"{title}("):
                    return canonical_department(title)
            return ""

        def role_title(line: str) -> tuple[str, bool]:
            value = re.sub(r"[（(].*?[）)]", "", line)
            # “员额法官（组长）”中的组长是团队说明，不能令后续所有人员都成为组长。
            if value == "员额法官":
                return value, False
            if value in role_titles:
                return value, value in one_person_roles
            return "", False

        def person_name(line: str) -> str:
            value = re.sub(r"[（(].*?[）)]", "", line)
            # 逐行通讯录中的姓名字段不限制字数和内容；是否属于人员由该行与电话
            # 的结构关系决定，而不是按预设词表否决来源原文。
            value = value.strip()
            # 这是表格列/线路标签而非姓名字段，排除不属于姓名内容校验。
            if value.endswith(("外线", "内线", "电话", "传真")):
                return ""
            return value

        entries: list[dict[str, str]] = []
        for court_name, lines in split_court_segments(conn, text, default_court):
            department = ""
            base_position = ""
            position = ""
            one_shot_position = False
            pending_name = ""
            court_general_pending = False
            department_phone_continuation = False
            for line in lines:
                # 分段首行通常就是“1.某某人民法院：”。它是归属标题，绝不能作为
                # 下一行“立案庭：电话”的联系人姓名；若标题自身或紧随下一行有号码，
                # 则以“法院总机”这一部门条目保存。
                is_court_heading = bool(re.search(r"[\u4e00-\u9fff]{2,16}(?:人民法院|法院)[：:]?", line))
                if is_court_heading:
                    phones = [phone for phone in phones_on_line(line) if valid_phone(phone)]
                    if phones:
                        for phone in phones:
                            entries.append({"court": court_name, "department": "法院总机", "name": "",
                                            "position": "", "phone": phone, "evidence": line})
                    department = "法院总机"
                    base_position = position = ""
                    one_shot_position = False
                    pending_name = ""
                    court_general_pending = not bool(phones)
                    department_phone_continuation = False
                    continue

                # “立案庭：0757-…”、“执行局：0757-…”属于部门电话，不是前一行
                # 标题所述法院的人员电话。先识别部门，阻止其被 pending_name 吸收。
                inline_department = line_department(line)
                if inline_department:
                    department = canonical_department(inline_department)
                    base_position = position = ""
                    one_shot_position = False
                    pending_name = ""
                    court_general_pending = False
                    phones = [phone for phone in phones_on_line(line, hotline=(department == "法院诉讼服务热线")) if valid_phone(phone)]
                    for phone in phones:
                        entries.append({"court": court_name, "department": department, "name": "",
                                        "position": "", "phone": phone, "evidence": line})
                    # 紧跟的纯号码行（如“执行局：0757-88266655”下一行
                    # “0757-88266680”）仍属于同一部门。
                    department_phone_continuation = bool(phones)
                    continue

                title = department_title(line)
                if title:
                    department = title
                    base_position = position = ""
                    one_shot_position = False
                    pending_name = ""
                    court_general_pending = False
                    department_phone_continuation = False
                    continue

                role, is_one_shot = role_title(line)
                if role:
                    position = role
                    one_shot_position = is_one_shot
                    if not is_one_shot:
                        base_position = role
                    pending_name = ""
                    department_phone_continuation = False
                    continue

                phones = [phone for phone in phones_on_line(line) if valid_phone(phone)]
                if phones:
                    name = pending_name
                    # 同一行的“姓名 电话”表格仍可由此分支处理。
                    direct = re.match(r"^([\u4e00-\u9fff]{2,4})[，,、\s]*((?:0\d{2,3}[-— ]?)?[2-9]\d{6,7}|1[3-9]\d{9})$", line)
                    if direct:
                        name = person_name(direct.group(1))
                    if name:
                        for phone in phones:
                            entries.append({"court": court_name, "department": department, "name": name,
                                            "position": position, "phone": phone, "evidence": line})
                    elif court_general_pending:
                        for phone in phones:
                            entries.append({"court": court_name, "department": "法院总机", "name": "",
                                            "position": "", "phone": phone, "evidence": line})
                    elif department_phone_continuation and department:
                        for phone in phones:
                            entries.append({"court": court_name, "department": department, "name": "",
                                            "position": "", "phone": phone, "evidence": line})
                    pending_name = ""
                    court_general_pending = False
                    department_phone_continuation = False
                    if one_shot_position:
                        position = base_position
                        one_shot_position = False
                    continue

                candidate = person_name(line)
                if candidate:
                    pending_name = candidate
                    department_phone_continuation = False
                else:
                    # 新的栏目说明不能与前一位人员跨行配对。
                    pending_name = ""
                    department_phone_continuation = False
        return entries

    def case_extract(conn: Any, text: str, default_court: str = "") -> list[dict[str, str]]:
        """仅从案件资料中提取明确标为经办人员的记录。

        案件备注常包含当事人、金额和流程文字；不能把它们当成法院树或人员资料。
        因此，案件同步必须已有系统内的法院匹配，且姓名旁须出现职务标记。
        """
        if not default_court or not court_id(conn, default_court):
            return []
        lines = [norm(line) for line in re.split(r"[\n；;]", text or "") if norm(line)]
        results = []
        roles = r"法官助理|书记员|审判员|承办法官|法官|承办人"
        pattern = re.compile(
            rf"(?<![\u4e00-\u9fff])(?:(?:一审|二审|再审|执行)?({roles})[：:]?"
            rf"([\u4e00-\u9fff]{{2,4}}?)(?=联系电话|电话|[^\u4e00-\u9fff]|$)"
            rf"|([\u4e00-\u9fff]{{2,4}}?)({roles})(?=联系电话|电话|[^\u4e00-\u9fff]|$))"
        )
        for index, line in enumerate(lines):
            matches = list(pattern.finditer(line))
            for i, match in enumerate(matches):
                name = match.group(2) or match.group(3)
                if name in NON_PERSON_NAMES or line_department(name) or name.endswith(("电话", "保安室", "接待室")):
                    continue
                position = match.group(1) or match.group(4)
                end = matches[i + 1].start() if i + 1 < len(matches) else len(line)
                numbers = phones_on_line(line[match.end():end])
                if not numbers and i == len(matches) - 1 and index + 1 < len(lines):
                    if re.match(r"^(?:联系电话|电话)[:：]", lines[index + 1]):
                        numbers = phones_on_line(lines[index + 1])
                for phone in numbers:
                    if valid_phone(phone):
                        results.append({"court": default_court, "department": "", "name": name,
                                        "position": "法官" if position == "承办法官" else position,
                                        "phone": phone, "evidence": line[match.start():end]})
        return dedupe_entries(results)

    def department_directory_extract(conn: Any, text: str, default_court: str = "") -> list[dict[str, str]]:
        """识别'部门名 + 联系电话'的职能部门通讯录条目（不依赖姓名）。

        公众号排版常为“部门名 / 电话”交替的表格；按法院分段后，
        把部门名与紧跟的电话行配对。
        """
        entries: list[dict[str, str]] = []
        seen: set[tuple[str, str, str]] = set()
        for court_name, lines in split_court_segments(conn, text, default_court):
            for i, line in enumerate(lines):
                if "地址" in line or "保安" in line:
                    continue
                dept = line_department(line)
                if not dept:
                    continue
                phones = extract_phones(line, hotline=(dept == "法院诉讼服务热线"))
                if not phones:
                    for j in range(i + 1, min(i + 8, len(lines))):
                        nxt = lines[j]
                        if "地址" in nxt or re.match(r"^(部门|办公电话|电话|法院)", nxt):
                            break
                        # “臧德胜电话：010-85998638”这类行是人员电话，由人员提取处理，不并入部门电话。
                        if re.match(r"[\u4e00-\u9fff]{2,4}[，,\s]*电话[：:]", nxt):
                            break
                        # 下一行已是新的部门行（如“送达组83009829…”），其电话交给它自己处理，不能跨部门累积。
                        if line_department(nxt):
                            break
                        got = extract_phones(nxt, hotline=(dept == "法院诉讼服务热线"))
                        if not got:
                            break
                        phones.extend(got)
                # 行内出现多个“姓名+电话”连续串（如“立案庭（诉讼服务中心）朱江83009801吴宇晖83009662…”）
                # 说明该行是人员列表而非部门电话行，全部交给人员提取，避免把每个人员的号码误挂到部门下。
                # 匹配到的姓名需排除“送达组/民庭内勤/传真/投诉”等职能词，避免部门电话行被误判为人员行。
                _person_marks = re.findall(r"([\u4e00-\u9fff]{2,3})(?:[2-9]\d{6,7}|1[3-9]\d{9})", line)
                _person_marks = [m for m in _person_marks
                                 if m not in NON_PERSON_NAMES
                                 and not any(w in m for w in ("法院", "电话", "通讯", "人民", "部门", "法官", "助理", "庭长", "局长"))
                                 and not any(w in m for w in ("查询", "咨询", "办公", "值班", "信访", "档案", "立案", "诉讼", "监督", "受理", "接待", "总机", "留言", "服务", "热线", "传真", "应急", "保全", "投诉", "大厅", "窗口", "送达", "内勤", "外勤", "电话", "信息", "综合", "部门", "号码", "事项", "庭内勤", "值班室"))
                                 and not m.endswith(("庭", "局", "组", "厅", "窗口", "室", "队", "所", "内勤", "外勤"))]
                if len(_person_marks) >= 2:
                    continue
                for phone in phones:
                    key = (court_name, canonical_department(dept), normalized_phone(phone))
                    if key in seen:
                        continue
                    seen.add(key)
                    entries.append({"court": court_name, "department": dept, "name": "", "position": "", "phone": phone, "email": "", "evidence": line})
        return entries

    def dedupe_entries(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """按 法院+部门+电话+姓名 去重；部门条目排在前面，重复时保留部门行证据。"""
        seen: set[tuple[str, str, str, str]] = set()
        out: list[dict[str, Any]] = []
        for e in entries:
            key = (norm(e.get("court")), canonical_department(e.get("department")), normalized_phone(e.get("phone")), norm(e.get("name")))
            if key in seen:
                continue
            seen.add(key)
            out.append(e)
        return out

    async def extract_entries(conn: Any, raw: str, default_court: str = "", *,
                              force_court: bool = False, allow_ai: bool = True) -> list[dict[str, Any]]:
        entries = await parse_entries(conn, raw, default_court, allow_ai)
        if force_court:
            entries = dedupe_entries([{**entry, "court": default_court} for entry in entries])
        return entries

    async def parse_entries(conn: Any, raw: str, default_court: str, allow_ai: bool) -> list[dict[str, Any]]:
        delimited_entries = delimited_directory_extract(conn, raw, default_court)
        if delimited_entries is not None:
            return delimited_entries
        table_entries = table_directory_extract(conn, raw, default_court)
        if table_entries:
            return table_entries
        line_based = line_directory_extract(conn, raw, default_court)
        # 多个相邻“姓名—电话”对已足以确认是分行通讯录。此时紧凑文本解析会跨越
        # 段落边界，把“内勤组王智”“刑一庭外线”等栏目文字误当姓名，故不再混用。
        separated_directory = len(line_based) >= 3
        structured = [] if separated_directory else structured_directory_extract(raw, default_court)
        departments = [] if separated_directory else department_directory_extract(conn, raw, default_court)
        # “部门／职务／姓名／电话”分行的公众号正文必须优先用相邻行配对。
        # local_extract 为 OCR 和紧凑表格兜底，会将这种正文中大量独立电话行误挂到最近部门，
        # 因此仅在未发现任何可靠的逐行人员记录时启用它。
        local = [] if separated_directory else local_extract(conn, raw, default_court)
        # 邮箱/电话表格照片、公众号连续排版等混杂来源：逐行配对 + 结构化配对 + 部门条目互补。
        merged = dedupe_entries(line_based + structured + departments + local)
        if merged or not allow_ai:
            return merged
        try:
            result, _ = await call_ai_with_fallback(effective_default_model(), [{"role": "system", "content": "从中国法院公开通讯录中提取联系人。仅返回 JSON 数组，每项字段 court,department,name,position,phone,email,observed_at,evidence；没有明确字段用空字符串，禁止猜测。"}, {"role": "user", "content": raw[:24000]}], temperature=0, max_tokens=2200)
            content = result.get("choices", [{}])[0].get("message", {}).get("content", "")
            start, end = content.find("["), content.rfind("]")
            data = json.loads(content[start:end + 1]) if start >= 0 and end >= start else []
            items = [x for x in data if isinstance(x, dict) and valid_phone(x.get("phone"))]
            for item in items:
                item["evidence"] = norm(item.get("evidence"))[:800]
                if not norm(item.get("court")):
                    item["court"] = default_court
            return dedupe_entries(departments + (items or local))
        except Exception:
            return dedupe_entries(departments + local)

    def directory_page_text(soup: BeautifulSoup) -> str:
        body = soup.select_one("#js_content, .rich_media_content, article, main") or soup.body or soup
        for tag in body(["script", "style", "noscript", "nav", "footer"]):
            tag.decompose()
        for table in body.find_all("table"):
            if table.parent is None or table.find("table"):
                continue
            rows = []
            merged_cells = {}
            for row in table.find_all("tr"):
                cells = []
                column = 0
                for cell in row.find_all(["th", "td"], recursive=False):
                    while column in merged_cells:
                        value, remaining = merged_cells[column]
                        cells.append(value)
                        if remaining == 1:
                            del merged_cells[column]
                        else:
                            merged_cells[column] = (value, remaining - 1)
                        column += 1
                    value = " ".join(cell.stripped_strings)
                    cells.append(value)
                    span = str(cell.get("rowspan", "1"))
                    if span.isascii() and span.isdecimal() and len(span) <= 3 and int(span) > 1:
                        merged_cells[column] = (value, int(span) - 1)
                    column += 1
                if len(cells) >= 2:
                    rows.append("\t".join(cells))
            table.replace_with("\n".join(rows))
        return body.get_text("\n", strip=True)

    def article_url(url: str) -> str:
        parsed = urlparse(url)
        if parsed.scheme == "http" and parsed.hostname == "mp.weixin.qq.com" and parsed.port is None:
            return parsed._replace(scheme="https").geturl()
        return url

    async def fetch_url(url: str) -> tuple[str, str, str]:
        try:
            async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
                response = await public_get(client, article_url(url))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except httpx.HTTPStatusError as exc:
            raise HTTPException(status_code=502, detail=f"来源网页返回 HTTP {exc.response.status_code}，可在浏览器打开并粘贴正文") from exc
        except httpx.RequestError as exc:
            raise HTTPException(status_code=502, detail="暂时无法连接来源网页，可在浏览器打开并粘贴正文") from exc

        final_url = str(response.url)
        host = response.url.host
        soup = BeautifulSoup(response.text, "html.parser")
        if host == "weixin.sogou.com" and response.url.path.startswith("/link"):
            raise HTTPException(status_code=422, detail="搜狗中转链接未返回文章正文。请在浏览器打开原文，复制公众号链接或正文。")
        weixin = host == "mp.weixin.qq.com"
        weixin_body = soup.select_one("#js_content, .rich_media_content") if weixin else None
        path_requires_verification = re.search(r"antispider|captcha", response.url.path, re.I)
        if weixin and (path_requires_verification or not weixin_body):
            page_hint = norm(soup.get_text(" ", strip=True))[:400]
            if path_requires_verification or re.search(r"环境异常|完成验证后|请进行安全验证", page_hint):
                raise HTTPException(status_code=422, detail="微信要求完成访问验证后才能读取原文。")
            if re.search(r"(?:内容|文章)已被.{0,10}删除|因违规无法查看|链接已(?:失效|过期)", page_hint):
                raise HTTPException(status_code=422, detail="微信提示文章已下架或链接已失效。")
            raise HTTPException(status_code=422, detail="微信页面未返回可读取的文章正文。")
        if path_requires_verification:
            raise HTTPException(status_code=422, detail="来源网站要求完成访问验证后才能读取原文。")

        title_node = soup.select_one("#activity-name, h1, title")
        title = title_node.get_text(" ", strip=True) if title_node else "公开法院通讯录"
        published = extract_publish_time(soup)
        image_only = (weixin_body and weixin_body.find("img") and not weixin_body.find("table")
                      and len(weixin_body.get_text(strip=True)) < 180)
        if image_only and weixin_fetcher:
            try:
                article = await weixin_fetcher(final_url)
                content = BeautifulSoup(str(article.get("content") or ""), "html.parser")
                raw = directory_page_text(content)
                if raw:
                    return str(article.get("title") or title).strip(), raw, normalize_published(article.get("publish_time")) or published
            except Exception:
                pass
            raise HTTPException(status_code=422, detail="未读取到图片中的通讯录，可保存图片后使用本机识别")
        return title, directory_page_text(soup), published

    court_scope = """WITH RECURSIVE court_scope(id) AS (
        SELECT id FROM court_directory_courts WHERE id=:court OR :court=0
        UNION
        SELECT c.id FROM court_directory_courts c JOIN court_scope s ON c.parent_id=s.id
    )"""

    observation_date = """COALESCE(NULLIF(s.published_at,''), NULLIF(o.observed_at,''),
                                   NULLIF(s.collected_at,''), ct.created_at)"""

    def query_results(conn: Any, q: str, court: int, department: int, position: str,
                      include_history: bool, limit: int, offset: int) -> tuple[list[dict[str, Any]], int]:
        compact_q = re.sub(r"\s+", "", unicodedata.normalize("NFKC", q)).lower()
        phone_q = normalized_phone(compact_q) if re.fullmatch(r"[0-9()\-—–]+", compact_q) else ""
        court_q = re.sub(r"[省市区县]", "", compact_q.replace("人民法院", "法院").replace("中院", "中级法院").replace("高院", "高级法院"))
        if court_q == "最高法":
            court_q = "最高法院"
        params = dict(court=court, department=department, position=position, history=include_history,
                      q=compact_q, phone_q=phone_q, dept_q=canonical_department(compact_q),
                      court_q=court_q, limit=limit, offset=offset)
        order = "latest_at DESC, name, entity_kind, owner_id"
        rows = conn.execute(f"""{court_scope},
            affiliation_choices AS (
                SELECT a.person_id, a.department_id, a.position, d.name department,
                       ROW_NUMBER() OVER (PARTITION BY a.person_id ORDER BY
                         (:q<>'' AND (INSTR(d.name,:dept_q)>0 OR INSTR(d.aliases_json,:q)>0)) DESC,
                         (COALESCE(a.ended_at,'')='') DESC, (a.source_id IS NULL) DESC,
                         a.department_id IS NOT NULL DESC,
                         COALESCE(NULLIF(a.effective_at,''), NULLIF(s.published_at,''), a.created_at) DESC,
                         a.id DESC) choice
                FROM court_directory_affiliations a
                JOIN court_directory_people p ON p.id=a.person_id
                LEFT JOIN court_directory_departments d ON d.id=a.department_id
                LEFT JOIN court_directory_sources s ON s.id=a.source_id
                WHERE p.court_id IN court_scope AND (:history OR COALESCE(a.ended_at,'')='')
                  AND (:department=0 OR a.department_id=:department)
                  AND (:position='' OR a.position=:position)
            ),
            owners AS (
                SELECT 'person' entity_kind, p.id owner_id, p.id person_id, p.name, p.court_id,
                       a.department_id, a.department, a.position, p.manual_status person_status
                FROM court_directory_people p
                LEFT JOIN affiliation_choices a ON a.person_id=p.id AND a.choice=1
                WHERE p.court_id IN court_scope AND (:history OR COALESCE(p.manual_status,'')<>'departed')
                  AND ((:department=0 AND :position='') OR a.person_id IS NOT NULL)
                UNION ALL
                SELECT 'department', d.id, NULL, d.name, d.court_id, d.id, d.name, '', ''
                FROM court_directory_departments d
                WHERE d.court_id IN court_scope AND (:department=0 OR d.id=:department) AND :position=''
            ),
            matched_contacts AS (
                SELECT ct.id, ct.owner_kind, ct.owner_id, ct.phone, ct.email, ct.manual_status,
                       (INSTR(LOWER(ct.phone),:q)>0
                        OR (:phone_q<>'' AND INSTR(ct.normalized_phone,:phone_q)>0)) phone_match,
                       MAX({observation_date}) latest_at
                FROM owners x JOIN court_directory_contacts ct ON ct.owner_kind=x.entity_kind AND ct.owner_id=x.owner_id
                LEFT JOIN court_directory_contact_observations o ON o.contact_id=ct.id
                LEFT JOIN court_directory_sources s ON s.id=o.source_id
                WHERE (:history OR COALESCE(ct.manual_status,'') NOT IN ('invalid','disabled'))
                  AND (COALESCE(ct.phone,'')<>'' OR COALESCE(ct.email,'')<>'')
                GROUP BY ct.id
            ),
            ordered_contacts AS (
                SELECT ct.*, ROW_NUMBER() OVER (PARTITION BY ct.owner_kind,ct.owner_id ORDER BY
                    (:q<>'' AND ct.phone_match) DESC,
                    COALESCE(ct.manual_status,'') NOT IN ('invalid','disabled') DESC,
                    ct.phone<>'' DESC, ct.latest_at DESC, ct.id DESC) preferred
                FROM matched_contacts ct
            ),
            results AS (
                SELECT x.*, c.name court_name, GROUP_CONCAT(DISTINCT NULLIF(ct.phone,'')) phones,
                       GROUP_CONCAT(DISTINCT NULLIF(ct.email,'')) emails,
                       GROUP_CONCAT(DISTINCT ct.manual_status) contact_statuses,
                       MAX(CASE WHEN ct.preferred=1 THEN ct.phone END) primary_phone,
                       MAX(CASE WHEN ct.preferred=1 THEN ct.manual_status END) primary_phone_status,
                       MAX(ct.latest_at) latest_at
                FROM owners x JOIN court_directory_courts c ON c.id=x.court_id
                JOIN ordered_contacts ct ON ct.owner_kind=x.entity_kind AND ct.owner_id=x.owner_id
                LEFT JOIN court_directory_departments d ON d.id=x.department_id
                GROUP BY x.entity_kind,x.owner_id
                HAVING :q='' OR INSTR(LOWER(REPLACE(x.name,' ','')),:q)>0 OR INSTR(c.name,:q)>0
                    OR (:court_q<>'' AND INSTR(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(
                        c.name,'人民法院','法院'),'省',''),'市',''),'区',''),'县',''),:court_q)>0)
                    OR INSTR(x.department,:dept_q)>0 OR INSTR(d.aliases_json,:q)>0
                    OR MAX(ct.phone_match) OR MAX(INSTR(LOWER(ct.email),:q))>0
            ),
            page AS (SELECT * FROM results ORDER BY {order} LIMIT :limit OFFSET :offset)
            SELECT page.*, counts.total
            FROM (SELECT COUNT(*) total FROM results) counts LEFT JOIN page ON 1=1
            ORDER BY {order}
            """, params).fetchall()
        items = []
        for row in rows:
            if row["entity_kind"] is not None:
                item = dict(row)
                del item["total"], item["owner_id"]
                items.append(item)
        return items, rows[0]["total"]

    def backfill_cases() -> dict[str, int]:
        count = {"sources": 0, "contacts": 0}
        with get_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute("""
                SELECT '案件' label,c.id,c.title,
                       (SELECT cn.court FROM case_manager_case_numbers cn
                        WHERE cn.case_id=c.id AND COALESCE(cn.court,'')<>'' LIMIT 1) court,
                       '' case_number,c.court_contact text,c.updated_at
                FROM case_manager_cases c WHERE COALESCE(c.court_contact,'')<>'' AND COALESCE(c.deleted_at,'')=''
                  AND (SELECT COUNT(DISTINCT NULLIF(cn.court,'')) FROM case_manager_case_numbers cn WHERE cn.case_id=c.id)=1
                UNION ALL
                SELECT '案件',c.id,c.title,cn.court,cn.case_no,cn.handler_contact,cn.updated_at
                FROM case_manager_case_numbers cn JOIN case_manager_cases c ON c.id=cn.case_id
                WHERE COALESCE(cn.handler_contact,'')<>'' AND COALESCE(c.deleted_at,'')=''
                UNION ALL
                SELECT '开庭提醒',c.id,c.title,h.court,h.case_no,h.court_contact,h.updated_at
                FROM case_manager_hearings h JOIN case_manager_cases c ON c.id=h.case_id
                WHERE COALESCE(h.court_contact,'')<>'' AND COALESCE(c.deleted_at,'')=''
                UNION ALL
                SELECT '上诉节点',c.id,c.title,a.court,a.case_no,a.court_contact,a.updated_at
                FROM case_manager_appeals a JOIN case_manager_cases c ON c.id=a.case_id
                WHERE COALESCE(a.court_contact,'')<>'' AND COALESCE(c.deleted_at,'')=''
                """).fetchall()
            cases = {}
            for row in rows:
                base_url = f"case://{row['id']}/{row['label']}/{hashlib.sha1(row['text'].encode()).hexdigest()}"
                cases.setdefault(base_url, {})[(row["court"] or "", row["case_number"] or "")] = row
            count["sources"] = len(rows)
            for base_url, scopes in cases.items():
                raw = next(iter(scopes.values()))["text"]
                legacy = conn.execute("""SELECT s.id,s.case_number,MIN(p.court_id) court_id
                    FROM court_directory_sources s
                    LEFT JOIN court_directory_contact_observations o ON o.source_id=s.id
                    LEFT JOIN court_directory_contacts ct ON ct.id=o.contact_id AND ct.owner_kind='person'
                    LEFT JOIN court_directory_people p ON p.id=ct.owner_id
                    WHERE s.fingerprint=?
                    GROUP BY s.id HAVING COUNT(DISTINCT p.court_id)<=1""",
                    (source_fingerprint("case_manager", base_url, raw),)).fetchone()
                for (court, case_number), row in scopes.items():
                    entries = case_extract(conn, raw, court)
                    if not entries:
                        continue
                    cid = court_id(conn, court)
                    discriminator = hashlib.sha256(f"{cid}|{case_number}".encode()).hexdigest()[:16]
                    url = f"{base_url}/{discriminator}"
                    if legacy and (legacy["court_id"] == cid or (legacy["court_id"] is None and len(scopes) == 1)):
                        same_number = (legacy["case_number"] or "") == case_number
                        legacy_without_number = not legacy["case_number"] and len(scopes) == 1
                        if same_number or legacy_without_number:
                            existing = conn.execute("SELECT 1 FROM court_directory_sources WHERE fingerprint=?",
                                                    (source_fingerprint("case_manager", url, raw),)).fetchone()
                            if not existing:
                                url = base_url
                    sid = source_upsert(conn, "case_manager", url, f"{row['label']}：{row['title']}", raw,
                                        row["updated_at"] or "", row["id"], row["title"], case_number)
                    if conn.execute("SELECT 1 FROM court_directory_contact_observations WHERE source_id=? LIMIT 1", (sid,)).fetchone():
                        continue
                    for entry in entries:
                        count["contacts"] += int(upsert_entry(conn, sid, entry).get("added", False))
        return count

    ensure_schema()

    @app.get("/court-directory")
    def court_directory_page():
        return FileResponse(str(frontend_dir / "court-directory.html"), headers={"Cache-Control": "no-cache"})

    @app.get("/api/court-directory/courts")
    def courts(include_history: bool = True):
        with get_db() as conn:
            direct = dict(conn.execute("""
                WITH contact_owners AS (
                    SELECT DISTINCT ct.owner_kind,ct.owner_id FROM court_directory_contacts ct
                    WHERE (? OR COALESCE(ct.manual_status,'') NOT IN ('invalid','disabled'))
                      AND (COALESCE(ct.phone,'')<>'' OR COALESCE(ct.email,'')<>'')
                ), owner_courts AS (
                    SELECT p.court_id FROM contact_owners ct JOIN court_directory_people p
                    ON ct.owner_kind='person' AND ct.owner_id=p.id
                    WHERE ? OR COALESCE(p.manual_status,'')<>'departed'
                    UNION ALL
                    SELECT d.court_id FROM contact_owners ct JOIN court_directory_departments d
                    ON ct.owner_kind='department' AND ct.owner_id=d.id
                )
                SELECT court_id,COUNT(*) FROM owner_courts GROUP BY court_id
                """, (include_history, include_history)).fetchall())
            totals: dict[int, int] = {}
            children: dict[int | None, list[int]] = {}
            for r in conn.execute("SELECT id,parent_id FROM court_directory_courts"):
                children.setdefault(r["parent_id"], []).append(int(r["id"]))

            def accumulate(node: int) -> int:
                total = direct.get(node, 0)
                for kid in children.get(node, []):
                    total += accumulate(kid)
                totals[node] = total
                return total

            for r in conn.execute("SELECT id FROM court_directory_courts WHERE parent_id IS NULL"):
                accumulate(int(r["id"]))
            items = [dict(r) for r in conn.execute("""SELECT * FROM court_directory_courts
                ORDER BY CASE WHEN name='巡回法庭' THEN 0 WHEN name='广东省高级人民法院' THEN 1 ELSE 2 END,
                parent_id,
                CASE WHEN name IN ('广州市中级人民法院','广州铁路运输中级法院','佛山市中级人民法院','深圳市中级人民法院')
                     THEN CASE name WHEN '广州市中级人民法院' THEN 0 WHEN '广州铁路运输中级法院' THEN 1 WHEN '佛山市中级人民法院' THEN 2 ELSE 3 END
                     ELSE 4 END,
                court_level, name""").fetchall()]
            for item in items:
                item["contact_count"] = totals.get(int(item["id"]), 0)
            return {"items": items}

    @app.get("/api/court-directory/filters")
    def filters(court_id: str = "", include_history: bool = False):
        cid = int(court_id) if str(court_id or "").isdigit() else 0
        with get_db() as conn:
            params = {"court": cid, "history": include_history}
            departments = conn.execute(f"""{court_scope}
                SELECT d.id,d.name,c.name court_name FROM court_directory_departments d
                JOIN court_directory_courts c ON c.id=d.court_id
                WHERE d.court_id IN court_scope ORDER BY d.name,c.name,d.id""", params)
            positions = conn.execute(f"""{court_scope}
                SELECT DISTINCT a.position FROM court_directory_affiliations a
                JOIN court_directory_people p ON p.id=a.person_id
                WHERE p.court_id IN court_scope AND a.position<>''
                  AND (:history OR (COALESCE(a.ended_at,'')='' AND COALESCE(p.manual_status,'')<>'departed'))
                ORDER BY a.position""", params)
            return {"departments": [dict(r) for r in departments], "positions": [r[0] for r in positions]}

    @app.get("/api/court-directory/contacts")
    def contacts(q: str = "", court_id: str = "", department_id: str = "", position: str = "",
                 include_history: bool = False, limit: int = Query(default=500, ge=1, le=500),
                 offset: int = Query(default=0, ge=0)):
        cid = int(court_id) if str(court_id or "").isdigit() else 0
        did = int(department_id) if str(department_id or "").isdigit() else 0
        with get_db() as conn:
            items, total = query_results(conn, q.strip(), cid, did, position.strip(), include_history, limit, offset)
            return {"items": items, "total": total}

    def contact_details(conn: Any, kind: str, owner_id: int) -> list[dict[str, Any]]:
        return [dict(row) for row in conn.execute(f"""
            SELECT ct.*,o.observed_at,o.evidence,s.source_kind,s.source_url,s.title,s.published_at,
                   s.collected_at,s.case_id,s.case_title,s.case_number,{observation_date} recorded_at
            FROM court_directory_contacts ct
            LEFT JOIN court_directory_contact_observations o ON o.contact_id=ct.id
            LEFT JOIN court_directory_sources s ON s.id=o.source_id
            WHERE ct.owner_kind=? AND ct.owner_id=? ORDER BY recorded_at DESC,o.id DESC,ct.id DESC
            """, (kind, owner_id))]

    @app.get("/api/court-directory/people/{person_id}")
    def person_detail(person_id: int):
        with get_db() as conn:
            person = conn.execute("SELECT p.*,c.name court_name FROM court_directory_people p JOIN court_directory_courts c ON c.id=p.court_id WHERE p.id=?", (person_id,)).fetchone()
            if not person: raise HTTPException(status_code=404, detail="未找到人员")
            affiliations = [dict(r) for r in conn.execute("""SELECT a.*,d.name department,
                COALESCE(NULLIF(a.effective_at,''),NULLIF(s.published_at,''),a.created_at) recorded_at
                FROM court_directory_affiliations a LEFT JOIN court_directory_departments d ON d.id=a.department_id
                LEFT JOIN court_directory_sources s ON s.id=a.source_id
                WHERE a.person_id=? ORDER BY (COALESCE(a.ended_at,'')='') DESC, (a.source_id IS NULL) DESC,
                (a.department_id IS NOT NULL) DESC, recorded_at DESC,a.id DESC""", (person_id,))]
            logs = [dict(r) for r in conn.execute("""SELECT target_kind,target_id,action,detail_json,created_at FROM court_directory_audit_logs
                WHERE (target_kind='person' AND target_id=?) OR (target_kind='contact' AND target_id IN (SELECT id FROM court_directory_contacts WHERE owner_kind='person' AND owner_id=?))
                ORDER BY created_at DESC, id DESC LIMIT 30""", (person_id, person_id)).fetchall()]
            return {"person": dict(person), "affiliations": affiliations, "contacts": contact_details(conn, "person", person_id), "logs": logs}

    @app.get("/api/court-directory/departments/{department_id}")
    def department_detail(department_id: int):
        with get_db() as conn:
            department = conn.execute("SELECT d.*,c.name court_name FROM court_directory_departments d JOIN court_directory_courts c ON c.id=d.court_id WHERE d.id=?", (department_id,)).fetchone()
            if not department: raise HTTPException(status_code=404, detail="未找到部门")
            logs = [dict(r) for r in conn.execute("""SELECT target_kind,target_id,action,detail_json,created_at FROM court_directory_audit_logs
                WHERE (target_kind='department' AND target_id=?) OR (target_kind='contact' AND target_id IN (SELECT id FROM court_directory_contacts WHERE owner_kind='department' AND owner_id=?))
                ORDER BY created_at DESC, id DESC LIMIT 30""", (department_id, department_id)).fetchall()]
            return {"department": dict(department), "contacts": contact_details(conn, "department", department_id), "logs": logs}

    def audit(conn: Any, kind: str, target_id: int, action: str, detail: dict) -> None:
        conn.execute("""INSERT INTO court_directory_audit_logs(target_kind,target_id,action,detail_json,created_at)
            VALUES(?,?,?,?,?)""", (kind, target_id, action, json.dumps(detail, ensure_ascii=False), now()))

    def save_contact(conn: Any, contact: Any, body: dict) -> None:
        phone = norm(body["phone"]) if "phone" in body else contact["phone"]
        email = norm(body["email"]) if "email" in body else (contact["email"] or "")
        if phone == contact["phone"] and email == (contact["email"] or ""):
            return
        if not phone and not email:
            raise HTTPException(status_code=400, detail="请保留至少一种联系方式")
        if "phone" in body and phone and not valid_phone(phone):
            raise HTTPException(status_code=400, detail="联系电话格式不正确")
        if "email" in body and email and not EMAIL_RE.fullmatch(email):
            raise HTTPException(status_code=400, detail="电子邮箱格式不正确")
        digits = normalized_phone(phone) if "phone" in body else contact["normalized_phone"]
        duplicate = conn.execute("""SELECT id FROM court_directory_contacts
            WHERE owner_kind=? AND owner_id=? AND normalized_phone=? AND id<>?""",
            (contact["owner_kind"], contact["owner_id"], digits, contact["id"])).fetchone()
        if duplicate:
            detail = "该号码已存在" if digits else "已有仅填写邮箱的联系方式"
            raise HTTPException(status_code=400, detail=detail)
        conn.execute("UPDATE court_directory_contacts SET phone=?,normalized_phone=?,email=?,updated_at=? WHERE id=?",
                     (phone, digits, email, now(), contact["id"]))
        audit(conn, "contact", contact["id"], "manual_update", {
            "phone_before": contact["phone"], "phone_after": phone,
            "email_before": contact["email"] or "", "email_after": email,
        })

    def save_status(conn: Any, kind: str, target_id: int, body: dict) -> None:
        table, allowed = {
            "person": ("court_directory_people", {"", "active", "departed"}),
            "contact": ("court_directory_contacts", {"", "valid", "invalid", "disabled"}),
        }[kind]
        status = norm(body.get("status"))
        if status not in allowed:
            raise HTTPException(status_code=400, detail="状态无效")
        row = conn.execute(f"SELECT manual_status FROM {table} WHERE id=?", (target_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="未找到修订对象")
        if status == (row["manual_status"] or ""):
            return
        note, at = str(body.get("note") or "").strip(), norm(body.get("status_at")) or now()
        conn.execute(f"UPDATE {table} SET manual_status=?,status_note=?,status_at=?,updated_at=? WHERE id=?",
                     (status, note, at, now(), target_id))
        audit(conn, kind, target_id, "manual_status", {"status": status, "note": note, "status_at": at})

    def save_affiliation(conn: Any, person: Any, department: str, position: str, effective_at: str) -> int | None:
        person_id, court = person["id"], person["court_id"]
        stamp = now()
        department_id = None
        if department:
            aliases = json.dumps([key for key, value in DEPT_ALIASES.items() if value == department], ensure_ascii=False)
            conn.execute("""INSERT OR IGNORE INTO court_directory_departments
                (court_id,name,normalized_name,aliases_json,created_at,updated_at) VALUES(?,?,?,?,?,?)""",
                (court, department, department, aliases, stamp, stamp))
            department_id = conn.execute("SELECT id FROM court_directory_departments WHERE court_id=? AND normalized_name=?",
                                         (court, department)).fetchone()[0]
        already_active = conn.execute("""SELECT 1 FROM court_directory_affiliations WHERE person_id=?
            AND department_id IS ? AND position=? AND source_id IS NULL AND COALESCE(ended_at,'')=''""",
            (person_id, department_id, position)).fetchone()
        if not already_active:
            conn.execute("""UPDATE court_directory_affiliations SET ended_at=?,status='transferred'
                WHERE person_id=? AND COALESCE(ended_at,'')=''""", (effective_at, person_id))
            conn.execute("""INSERT INTO court_directory_affiliations
                (person_id,department_id,position,status,effective_at,created_at) VALUES(?,?,?,?,?,?)""",
                (person_id, department_id, position, "active", effective_at, stamp))
            audit(conn, "person", person_id, "manual_transfer", {
                "department": department, "position": position, "effective_at": effective_at,
            })
        return department_id

    def save_name(conn: Any, person: Any, name: str) -> None:
        if not name:
            raise HTTPException(status_code=400, detail="姓名不能为空")
        if name == person["name"]:
            return
        duplicate = conn.execute("SELECT id FROM court_directory_people WHERE court_id=? AND normalized_name=? AND id<>?",
                                 (person["court_id"], norm(name), person["id"])).fetchone()
        if duplicate:
            raise HTTPException(status_code=400, detail=f"该法院下已存在同名人员「{name}」")
        conn.execute("UPDATE court_directory_people SET name=?,normalized_name=?,updated_at=? WHERE id=?",
                     (name, norm(name), now(), person["id"]))
        audit(conn, "person", person["id"], "manual_rename", {"name_before": person["name"], "name_after": name})

    def save_owner_contacts(conn: Any, kind: str, owner_id: int, updates: Any) -> None:
        if not isinstance(updates, list):
            raise HTTPException(status_code=400, detail="联系方式无效")
        for update in updates:
            if not isinstance(update, dict) or type(update.get("id")) is not int:
                raise HTTPException(status_code=400, detail="联系方式无效")
            contact = conn.execute("SELECT * FROM court_directory_contacts WHERE owner_kind=? AND owner_id=? AND id=?",
                                   (kind, owner_id, update["id"])).fetchone()
            if not contact:
                raise HTTPException(status_code=404, detail="未找到联系方式")
            save_contact(conn, contact, update)
            if "status" in update:
                save_status(conn, "contact", contact["id"], update)

    @app.put("/api/court-directory/people/{person_id}")
    def edit_person(person_id: int, body: Dict[str, Any]):
        with get_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            person = conn.execute("SELECT * FROM court_directory_people WHERE id=?", (person_id,)).fetchone()
            if not person:
                raise HTTPException(status_code=404, detail="未找到人员")
            if "name" in body:
                save_name(conn, person, str(body["name"] or "").strip())
            if "department" in body and "position" in body:
                save_affiliation(conn, person, canonical_department(body["department"]), norm(body["position"]), now())
            if "status" in body:
                save_status(conn, "person", person_id, body)
            save_owner_contacts(conn, "person", person_id, body.get("contacts", []))
        return {"ok": True}

    @app.put("/api/court-directory/departments/{department_id}")
    def edit_department(department_id: int, body: Dict[str, Any]):
        with get_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if not conn.execute("SELECT 1 FROM court_directory_departments WHERE id=?", (department_id,)).fetchone():
                raise HTTPException(status_code=404, detail="未找到部门")
            save_owner_contacts(conn, "department", department_id, body.get("contacts", []))
        return {"ok": True}

    @app.put("/api/court-directory/contacts/{contact_id}")
    def update_contact(contact_id: int, body: Dict[str, Any]):
        with get_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            contact = conn.execute("SELECT * FROM court_directory_contacts WHERE id=?", (contact_id,)).fetchone()
            if not contact:
                raise HTTPException(status_code=404, detail="未找到联系方式")
            save_contact(conn, contact, body)
        return {"ok": True}

    @app.put("/api/court-directory/status")
    def update_status(body: Dict[str, Any]):
        kind, target = norm(body.get("target_kind")), norm(body.get("target_id"))
        if kind not in {"person", "contact"} or not target.isdecimal():
            raise HTTPException(status_code=400, detail="修订对象无效")
        with get_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            save_status(conn, kind, int(target), body)
        return {"ok": True}

    @app.post("/api/court-directory/people/{person_id}/transfer")
    def manual_transfer(person_id: int, body: Dict[str, Any]):
        department = canonical_department(body.get("department"))
        position, effective_at = norm(body.get("position")), norm(body.get("effective_at")) or now()
        if not department:
            raise HTTPException(status_code=400, detail="请填写调整后的部门")
        with get_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            person = conn.execute("SELECT * FROM court_directory_people WHERE id=?", (person_id,)).fetchone()
            if not person:
                raise HTTPException(status_code=404, detail="未找到人员")
            department_id = save_affiliation(conn, person, department, position, effective_at)
        return {"ok": True, "department_id": department_id}

    @app.put("/api/court-directory/people/{person_id}/name")
    def rename_person(person_id: int, body: Dict[str, Any]):
        with get_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            person = conn.execute("SELECT * FROM court_directory_people WHERE id=?", (person_id,)).fetchone()
            if not person:
                raise HTTPException(status_code=404, detail="未找到人员")
            save_name(conn, person, str(body.get("name") or "").strip())
        return {"ok": True}

    def match_court_text(conn: Any, *texts: str) -> str:
        """按顺序在标题/正文中匹配已知法院全称；优先数据库既存法院，其次正则检测法院名。

        公众号正文常不写法院全称（标题“广州市黄埔区人民法院通讯录…”才出现），
        因此要把标题与正文一起用于归集，避免整批联系人没有法院归属。
        """
        known = conn.execute("SELECT name FROM court_directory_courts ORDER BY LENGTH(name) DESC").fetchall()
        # 先在所有文本中查找已收录的法院全称，避免“广州各法院”这类泛称抢先命中。
        names = [str(row[0]) for row in known]
        for text in texts:
            match = next((name for name in names if name in text), "")
            if match:
                return match
        # 其次仅接受“X人民法院”规范名，泛称不能当作法院节点。
        for text in texts:
            for name in detect_court_names(text):
                if "人民法院" in name:
                    return name
        return ""

    def preview_match(conn: Any, entry: dict[str, Any]) -> dict[str, Any]:
        cid = court_id(conn, norm(entry.get("court")))
        problem = entry_problem(cid, entry)
        match = ""
        if not problem:
            name = norm(entry.get("name"))
            table = "court_directory_people" if name else "court_directory_departments"
            key = name or canonical_department(entry.get("department"))
            exists = conn.execute(f"SELECT 1 FROM {table} WHERE court_id=? AND normalized_name=?", (cid, key)).fetchone()
            match = ("已有" if exists else "新增") + ("人员" if name else "部门")
        return {**entry, "match": match, "problem": problem}

    @app.post("/api/court-directory/import-preview")
    async def import_preview(body: Dict[str, Any]):
        url, pasted = str(body.get("url") or "").strip(), str(body.get("raw_text") or "").strip()
        if url:
            try:
                parsed = urlparse(url)
                valid = parsed.scheme in {"http", "https"} and parsed.hostname and not parsed.username
            except ValueError:
                valid = False
            if not valid:
                raise HTTPException(status_code=400, detail="请填写公开 HTTP/HTTPS 链接")
        if pasted:
            title, raw = str(body.get("title") or "").strip() or "粘贴的通讯录正文", pasted
            pasted_html = body.get("raw_html")
            if isinstance(pasted_html, str) and len(pasted_html) <= 1_000_000:
                copied = BeautifulSoup(pasted_html, "html.parser")
                if copied.find("table"):
                    raw = directory_page_text(copied) or pasted
            url = url or f"manual://pasted-public-text/{hashlib.sha256(raw.encode()).hexdigest()[:16]}"
            published_at = normalize_published(body.get("published_at"))
        else:
            if not url:
                raise HTTPException(status_code=400, detail="请粘贴公开链接，或粘贴文章正文")
            title, raw, published_at = await fetch_url(url)
        with get_db() as conn:
            explicit_court = norm(body.get("court"))
            default_court = explicit_court or match_court_text(conn, title, raw)
            entries = await extract_entries(conn, raw, default_court, force_court=bool(explicit_court))
            cur = conn.execute("INSERT INTO court_directory_import_batches(url,title,raw_text,published_at,status,extraction_json,created_at) VALUES(?,?,?,?,?,?,?)", (url,title,raw[:120000],published_at,"preview",json.dumps(entries,ensure_ascii=False),now()))
            conn.commit()
            preview = [preview_match(conn, x) for x in entries]
        return {"batch_id": int(cur.lastrowid), "title": title, "entries": preview, "unrecognized": max(0, len(raw.splitlines()) - len(entries))}

    @app.post("/api/court-directory/import-image-preview")
    async def import_image_preview(file: UploadFile, court: str = ""):
        """上传/粘贴表格型法院通讯录照片，本机 OCR 识别后按同一规则分析、去重并预览。"""
        max_size = 20 * 1024 * 1024
        data = await file.read(max_size + 1)
        if not data:
            raise HTTPException(status_code=400, detail="空文件")
        if len(data) > max_size:
            raise HTTPException(status_code=413, detail="请上传 20 MB 以内的图片")
        suffix = Path(file.filename or "").suffix.lower()
        if suffix not in {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"} and not (file.content_type or "").startswith("image/"):
            raise HTTPException(status_code=400, detail="仅支持 PNG/JPG/JPEG/WebP/BMP/TIFF 图片")
        raw = await run_in_threadpool(ocr_image_bytes, data)
        if not raw.strip():
            raise HTTPException(status_code=422, detail="未能从图片识别出文字，请换用更清晰的照片、调整角度后再试，或直接粘贴正文")
        title = f"照片识别：{norm(file.filename) or '法院通讯录照片'}"
        default_court = norm(court)
        with get_db() as conn:
            if not default_court:
                default_court = match_court_text(conn, raw, title)
            entries = await extract_entries(conn, raw, default_court, force_court=bool(norm(court)), allow_ai=False)
            cur = conn.execute("INSERT INTO court_directory_import_batches(url,title,raw_text,published_at,status,extraction_json,created_at) VALUES(?,?,?,?,?,?,?)",
                (f"image-ocr://{hashlib.sha256(data).hexdigest()[:16]}", title, raw[:120000], "", "preview", json.dumps(entries, ensure_ascii=False), now()))
            conn.commit()
            preview = [preview_match(conn, x) for x in entries]
        return {"batch_id": int(cur.lastrowid), "title": title, "entries": preview, "unrecognized": max(0, len(raw.splitlines()) - len(entries)), "ocr_text": raw}

    @app.post("/api/court-directory/import-batches/{batch_id}/confirm")
    def confirm_import(batch_id: int, body: Optional[Dict[str, Any]] = None):
        with get_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            batch = conn.execute("SELECT * FROM court_directory_import_batches WHERE id=?", (batch_id,)).fetchone()
            if not batch: raise HTTPException(status_code=404, detail="导入批次不存在")
            if batch["status"] == "confirmed":
                return {"ok": True, "imported": 0, "duplicates": 0, "already_confirmed": True}
            raw_entries = json.loads(batch["extraction_json"] or "[]")
            edited = (body or {}).get("entries")
            if edited is not None:
                if not isinstance(edited, list) or not edited:
                    raise HTTPException(status_code=400, detail="请保留至少一条可导入的记录")
                # 用户可能在预览列表里改过法院/部门/姓名/电话，逐条合并原始条目，保留未编辑字段（邮箱、依据、时间等）。
                by_idx = {i: e for i, e in enumerate(raw_entries)}
                cleaned = []
                for i, e in enumerate(edited, 1):
                    if not isinstance(e, dict):
                        raise HTTPException(status_code=400, detail=f"第 {i} 行数据无效")
                    index = e.get("_i")
                    base = dict(by_idx.get(index) or {}) if type(index) is int else {}
                    for k in ("court", "department", "name", "position", "phone"):
                        if e.get(k) is not None:
                            base[k] = e.get(k)
                    cleaned.append(base)
            else:
                cleaned = raw_entries
            valid_entries = []
            for i, entry in enumerate(cleaned, 1):
                problem = entry_problem(court_id(conn, norm(entry.get("court"))), entry)
                if problem and edited is not None:
                    raise HTTPException(status_code=400, detail=f"第 {i} 行：{problem}，请在预览中修改后重试")
                if not problem:
                    valid_entries.append(entry)
            imported = 0
            if valid_entries:
                sid = source_upsert(conn, "public_url", batch["url"], batch["title"], batch["raw_text"], batch["published_at"])
                imported = sum(1 for entry in valid_entries if upsert_entry(conn, sid, entry).get("added"))
            conn.execute("UPDATE court_directory_import_batches SET status='confirmed',confirmed_at=? WHERE id=?", (now(), batch_id))
        return {"ok": True, "imported": imported, "duplicates": len(valid_entries) - imported,
                "skipped": len(cleaned) - len(valid_entries)}

    @app.post("/api/court-directory/backfill-cases")
    def backfill_case_contacts(): return {"ok": True, **backfill_cases()}

    @app.post("/api/court-directory/backfill-publish-times")
    async def backfill_publish_times():
        """为早期导入的公开来源回填文章发布时间（同一链接只抓取一次）。"""
        with get_db() as conn:
            rows = conn.execute("SELECT id,source_url FROM court_directory_sources WHERE source_kind='public_url' AND COALESCE(published_at,'')='' AND source_url LIKE 'http%'").fetchall()
        by_url: dict[str, list[int]] = {}
        for row in rows:
            by_url.setdefault(str(row["source_url"]), []).append(int(row["id"]))
        updated, failed = 0, 0
        for url, ids in by_url.items():
            try:
                _, _, published = await fetch_url(url)
                if not published:
                    failed += 1
                    continue
                with get_db() as conn:
                    conn.execute("UPDATE court_directory_sources SET published_at=? WHERE id IN (%s)" % ",".join("?" * len(ids)), [published] + ids)
                    conn.commit()
                updated += len(ids)
            except Exception:
                failed += 1
        return {"ok": True, "sources": len(rows), "updated": updated, "failed": failed}

    directory_signals = r"通讯录|通信录|联系(?:方式|电话|号码)|联络(?:表|电话)|(?:办公|服务|咨询|立案|值班)电话|电话(?:一览|表)"
    court_signal = re.compile(r"法院|法庭|中院|高院")
    non_directory_title = re.compile(r"招聘|招考|招录|资格初审|资格审查|聘用公告|录用公示|考生名单")

    def directory_candidate_priority(title: str, snippet: str, terms: list[str]) -> tuple[int, int] | None:
        headline, description = norm(title), norm(snippet)
        if non_directory_title.search(headline) or not court_signal.search(headline):
            return None
        if re.search(directory_signals, headline):
            kind = 2
        elif re.search(r"(?:庭室|部门|执行局|立案庭|诉讼服务中心|法院).{0,12}(?:电话|联系方式|通讯录)", description):
            kind = 1
        else:
            return None
        scope = sum(2 if term in headline else int(term in description) for term in terms)
        return (scope, kind) if scope or not terms else None

    @app.post("/api/court-directory/discover")
    async def discover_sources(body: Dict[str, Any]):
        query = " ".join(str(body.get("query") or "").split())[:40] or "法院 联系电话"
        search_url = "https://weixin.sogou.com/weixin?" + urlencode({
            "type": 2, "s_from": "input", "ie": "utf8", "query": query,
        })
        result = {"query": query, "search_url": search_url, "items": []}
        try:
            async with httpx.AsyncClient(timeout=12, follow_redirects=False) as client:
                response = await public_get(client, search_url)
        except httpx.HTTPStatusError as exc:
            result["status"] = "limited" if exc.response.status_code in {403, 429} else "unavailable"
            return result
        except (httpx.RequestError, ValueError):
            return {**result, "status": "unavailable"}

        soup = BeautifulSoup(response.text, "html.parser")
        page_text = soup.get_text(" ", strip=True)
        if (re.search(r"antispider|captcha|verify", response.url.path, re.I)
                or soup.select_one('form[action*="antispider"], input[name="captcha"]')):
            return {**result, "status": "limited"}

        # /weixin may redirect to /iweixin, whose server-rendered cards
        # share the article link between the title, snippet and publisher.
        anchors = soup.select(".news-list h3 a, .news-box h3 a, .txt-box h3 a")
        for card in soup.select("article.result-card"):
            anchor = card.select_one("a.text-yb-h2[href]") or card.select_one("a[href]")
            if anchor:
                anchors.append(anchor)
        terms = [word for word in dict.fromkeys(re.split(
            rf"{directory_signals}|人民法院|法院|中院|高院|法庭|[省市区县\W_]+", query))
            if len(word) > 1 and word not in {"中级", "高级", "基层", "最新", "全国", "人员",
                                               "各级", "公开", "对外", "庭室", "部门", "电话", "号码"}]
        seen_urls = set()
        ranked = []
        for anchor in anchors:
            try:
                url = article_url(urljoin(str(response.url), str(anchor.get("href") or "").strip()))
                parsed = urlparse(url)
            except ValueError:
                continue
            if parsed.scheme not in {"http", "https"} or parsed.username or url in seen_urls:
                continue
            weixin_article = parsed.hostname == "mp.weixin.qq.com" and (parsed.path == "/s" or parsed.path.startswith("/s/"))
            sogou_link = parsed.hostname == "weixin.sogou.com" and parsed.path == "/link" and parsed.query
            title = anchor.get_text(" ", strip=True)
            if not title or not (weixin_article or sogou_link):
                continue
            seen_urls.add(url)
            node = anchor.find_parent("article") or anchor.find_parent("li") or anchor.find_parent(class_="txt-box")
            snippet_node = (node.select_one(".txt-info, .news-desc") or node) if node else None
            snippet = snippet_node.get_text(" ", strip=True) if snippet_node else ""
            if snippet.startswith(title):
                snippet = snippet[len(title):].lstrip()
            if re.search(r"</?[A-Za-z][^>]*>", snippet):
                snippet = BeautifulSoup(snippet, "html.parser").get_text(" ", strip=True)
            priority = directory_candidate_priority(title, snippet, terms)
            if priority is not None:
                ranked.append((priority, {"url": url, "title": title, "snippet": snippet[:500]}))
        if ranked:
            result["items"] = [item for _, item in sorted(ranked, key=lambda row: row[0], reverse=True)]
            return {**result, "status": "ok"}
        if seen_urls:
            return {**result, "status": "no_directory"}
        if re.search(r"请输入验证码|访问过于频繁|人机验证|完成安全验证", page_text[:1000]):
            return {**result, "status": "limited"}
        if soup.select_one(".no-result, .no-results, .noresult, #no-result") or re.search(
                r"未找到相关|没有找到相关|没有搜到相关|抱歉.{0,15}没有找到|暂无符合条件的结果", page_text):
            return {**result, "status": "empty"}
        return {**result, "status": "unreadable"}
