"""Explore source selection, saved searches, custom domains and keyword management."""

from __future__ import annotations

import datetime
import json
import sqlite3
from typing import Callable

import httpx
from fastapi import APIRouter, HTTPException, Request

from . import ai_config, radar_digest, radar_tasks
from .explore_article import _EXPLORE_PUBLICATION_TZ
from .explore_search import (
    _EXPLORE_HISTORY_COVERAGE_KEY,
    _EXPLORE_HISTORY_QUERY_KEY,
    _expand_saved_articles,
)


# 默认来源（不可删除）
DEFAULT_SOURCES = [
    {"id": "spp_dxal",   "name": "最高检·典型案例",      "url": "https://www.spp.gov.cn/spp/zgjdxal/index.shtml",           "is_default": True},
    {"id": "spp_zdtxal", "name": "最高检·指导性案例",     "url": "https://www.spp.gov.cn/spp/jczdal/index.shtml",             "is_default": True},
    {"id": "spp_wsfbt",  "name": "最高检·司法解释发布",   "url": "https://www.spp.gov.cn/spp/wsfbt/index.shtml",              "is_default": True},
    {"id": "spp_qwfb",   "name": "最高检·权威发布",       "url": "https://www.spp.gov.cn/spp/qwfb/index.shtml",               "is_default": True},
    {"id": "court_jieshi", "name": "最高法·司法解释",     "url": "https://www.court.gov.cn/fabu/gengduo/16.html",            "is_default": True},
    {"id": "court_wenjian","name": "最高法·司法文件",     "url": "https://www.court.gov.cn/fabu/gengduo/17.html",            "is_default": True},
    {"id": "court_typical_cases","name": "最高法·典型案例发布", "url": "https://www.court.gov.cn/zixun/gengduo/104.html",       "is_default": True},
    {"id": "court_trial_updates","name": "最高法·审判业务动态", "url": "https://www.court.gov.cn/shenpan.html",                 "is_default": True},
    {"id": "court_gongbao_guiding","name": "最高法公报·指导性案例", "url": "http://gongbao.court.gov.cn/ArticleList.html?serial_no=al", "is_default": True},
    {"id": "gd_dxal",    "name": "广东法院·典型案例",     "url": "https://www.gdcourts.gov.cn/gsxx/quanweifabu/anlihuicui/index.html", "is_default": True},
    {"id": "npc",        "name": "全国人大网·法律草案",   "url": "http://www.npc.gov.cn/npc/c2/c12435/c12488/index.html",    "is_default": True},
    {"id": "spp_prosecution_business","name": "最高检·检察业务", "url": "https://www.spp.gov.cn/spp/jcyw/index.shtml",          "is_default": True},
    {"id": "chinacourt", "name": "中国法院网",            "url": "http://www.chinacourt.org/index.shtml",                     "is_default": True},
    {"id": "flk",        "name": "国家法律法规数据库",    "url": "https://flk.npc.gov.cn/",                                   "is_default": True},
    {"id": "chinalawinfo","name": "北大法宝·司法案例",    "url": "https://www.chinalawinfo.com/jindian-sifa/",                "is_default": True},
    {"id": "wechat_sogou","name": "微信公众号文章（搜狗微信）", "url": "https://weixin.sogou.com/",                              "is_default": True},
]


def init_workspace_tables(conn: sqlite3.Connection) -> None:
    cursor = conn.cursor()
    # 扩充自检自定义来源表
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS expand_custom_sources (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            url TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    # 扩充自检自定义领域表
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS expand_custom_domains (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    # 扩充自检领域关键词表（永久存储用户添加的关键词）
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS expand_domain_keywords (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            domain TEXT NOT NULL,
            keyword TEXT NOT NULL,
            source TEXT DEFAULT 'user',  -- 'user'=用户添加, 'ai'=AI生成
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(domain, keyword)
        )
    """)
    # 来源名称/网址覆盖表（用于覆盖默认来源，或修改自定义来源）
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS expand_source_overrides (
            source_id TEXT PRIMARY KEY,  -- 默认来源用原id，自定义来源用 custom_{n}
            name TEXT NOT NULL,
            url TEXT NOT NULL,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    # 探索检索历史
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS expand_search_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            searched_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            domains TEXT DEFAULT '[]',
            sources TEXT DEFAULT '[]',
            keywords TEXT DEFAULT '{}',
            date_range TEXT DEFAULT '',
            days INTEGER,
            date_from TEXT DEFAULT '',
            date_to TEXT DEFAULT '',
            result_count INTEGER DEFAULT 0,
            results_json TEXT DEFAULT '[]'
        )
    """)



def _list_expand_sources(conn):
    rows = conn.execute("SELECT id, name, url FROM expand_custom_sources ORDER BY id ASC")
    sources = [{**source, "is_default": True} for source in DEFAULT_SOURCES]
    sources.extend({"id": f"custom_{row[0]}", "name": row[1], "url": row[2], "is_default": False} for row in rows)
    overrides = {row[0]: (row[1], row[2]) for row in conn.execute(
        "SELECT source_id, name, url FROM expand_source_overrides"
    )}
    results = []
    for source in sources:
        original_name, original_url = source["name"], source["url"]
        name, url = overrides.get(source["id"], (original_name, original_url))
        results.append({
            "id": source["id"], "name": name, "url": url, "is_default": source["is_default"],
            "original_name": original_name, "original_url": original_url,
        })
    return results


def _check_expand_source_name(conn, name, source_id=None):
    if any(source["name"].casefold() == name.casefold() and source["id"] != source_id
           for source in _list_expand_sources(conn)):
        raise HTTPException(status_code=409, detail="该来源名称已被使用")


def _expand_history_value(raw, fallback):
    try:
        decoded = json.loads(raw or "")
    except (TypeError, ValueError):
        return fallback
    return decoded if isinstance(decoded, type(fallback)) else fallback


def _expand_history_entry(row, *, include_coverage=False) -> dict:
    domains = _expand_history_value(row["domains"], [])
    sources = _expand_history_value(row["sources"], [])
    keywords = _expand_history_value(row["keywords"], {})
    query = keywords.pop(_EXPLORE_HISTORY_QUERY_KEY, "")
    if not isinstance(query, str):
        query = ""
    coverage = keywords.pop(_EXPLORE_HISTORY_COVERAGE_KEY, None)
    config = {"query": query, "domains": domains, "sources": sources, "keywords": keywords}
    if row["date_from"] and row["date_to"]:
        config.update(date_from=row["date_from"], date_to=row["date_to"])
    else:
        config["days"] = row["days"] or 3
    searched_at = row["searched_at"]
    if searched_at:
        try:
            stamp = datetime.datetime.fromisoformat(searched_at)
        except ValueError:
            pass
        else:
            # SQLite's historical CURRENT_TIMESTAMP values are UTC.
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=datetime.timezone.utc)
            searched_at = stamp.astimezone(_EXPLORE_PUBLICATION_TZ).strftime("%Y-%m-%d %H:%M:%S")
    entry = {
        "id": row["id"], "searched_at": searched_at, "domains": domains,
        "sources": sources, "date_range": row["date_range"] or "",
        "result_count": row["result_count"] or 0, "query": query, "search_config": config,
    }
    if include_coverage and isinstance(coverage, dict):
        entry.update(source_stats=coverage.get("source_stats", []), total_candidates=coverage.get("total_candidates", 0))
    return entry


def _expand_history_rows(conn, limit: int) -> list[dict]:
    rows = conn.execute(
        """SELECT id, searched_at, domains, sources, keywords, date_range, days, date_from, date_to, result_count
           FROM expand_search_history ORDER BY searched_at DESC, id DESC LIMIT ?""",
        (limit,),
    ).fetchall()
    return [_expand_history_entry(row) for row in rows]


def create_router(get_db: Callable[[], sqlite3.Connection]) -> APIRouter:
    router = APIRouter()

    @router.get("/api/knowledge-expand/sources")
    async def get_sources():
        """获取生效的检索来源，包括用户修改。"""
        with get_db() as conn:
            return {"sources": _list_expand_sources(conn)}


    @router.get("/api/knowledge-expand/history")
    async def get_expand_search_history(limit: int = 80):
        """获取探索检索历史列表。"""
        limit = max(1, min(int(limit or 80), 200))
        with get_db() as conn:
            return {"history": _expand_history_rows(conn, limit)}


    @router.get("/api/knowledge-expand/history/{history_id}")
    async def get_expand_search_history_detail(history_id: int):
        """获取某次探索检索的完整结果。"""
        with get_db() as conn:
            row = conn.execute(
                """
            SELECT id, searched_at, domains, sources, keywords, date_range,
                   days, date_from, date_to, result_count, results_json
            FROM expand_search_history
            WHERE id = ?
            """,
                (history_id,)
            ).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="检索历史不存在")
            entry = _expand_history_entry(row, include_coverage=True)
            results = [item for item in _expand_history_value(row["results_json"], []) if isinstance(item, dict)]
            _expand_saved_articles(conn, results)

        return {
            **entry,
            "keywords": entry["search_config"]["keywords"],
            "days": row["days"],
            "date_from": row["date_from"] or "",
            "date_to": row["date_to"] or "",
            "results": results,
        }


    @router.get("/api/knowledge-expand/workspace")
    def knowledge_expand_workspace():
        with get_db() as conn:
            unread = radar_tasks.unread_count(conn)
            active_tasks = conn.execute("SELECT COUNT(*) FROM authority_watch_tasks WHERE enabled=1").fetchone()[0]
            digest_count = conn.execute("SELECT COUNT(*) FROM radar_digests").fetchone()[0]
            latest_digest = radar_digest.digest_index(conn, 1)
            recent_history = _expand_history_rows(conn, 3)
        return {
            "unread": unread, "active_tasks": active_tasks, "digest_count": digest_count,
            "latest_digest": latest_digest[0] if latest_digest else None, "recent_history": recent_history,
        }


    @router.post("/api/knowledge-expand/sources")
    async def add_source(request: Request):
        """添加自定义来源"""
        try:
            body = await request.json()
        except Exception:
            raise HTTPException(status_code=400, detail="请求格式错误")

        name = body.get("name", "").strip()
        url = body.get("url", "").strip()

        if not name:
            raise HTTPException(status_code=400, detail="请输入来源名称")
        if not url:
            raise HTTPException(status_code=400, detail="请输入来源网址")
        if not url.startswith(("http://", "https://")):
            raise HTTPException(status_code=400, detail="网址必须以 http:// 或 https:// 开头")

        with get_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            _check_expand_source_name(conn, name)
            # 检查是否已存在
            existing = conn.execute(
                "SELECT id FROM expand_custom_sources WHERE name = ? OR url = ?",
                (name, url)
            ).fetchone()
            if existing:
                raise HTTPException(status_code=400, detail="该来源名称或网址已存在")

            cursor = conn.execute(
                "INSERT INTO expand_custom_sources (name, url) VALUES (?, ?)",
                (name, url)
            )
            new_id = cursor.lastrowid

        return {"id": f"custom_{new_id}", "name": name, "url": url, "is_default": False}


    @router.delete("/api/knowledge-expand/sources/{source_id}")
    async def delete_source(source_id: str):
        """删除自定义来源（默认来源不可删除）"""
        if not source_id.startswith("custom_"):
            raise HTTPException(status_code=400, detail="默认来源不可删除")

        try:
            db_id = int(source_id.replace("custom_", ""))
        except ValueError:
            raise HTTPException(status_code=400, detail="无效的来源ID")

        with get_db() as conn:
            cursor = conn.execute("DELETE FROM expand_custom_sources WHERE id = ?", (db_id,))
            if cursor.rowcount == 0:
                raise HTTPException(status_code=404, detail="来源不存在")
            # 同时清除该来源的覆盖记录
            conn.execute("DELETE FROM expand_source_overrides WHERE source_id = ?", (source_id,))

        return {"ok": True}


    @router.put("/api/knowledge-expand/sources/{source_id}")
    async def update_source(source_id: str, request: Request):
        """编辑来源名称和URL（默认来源和自定义来源均支持）"""
        try:
            body = await request.json()
        except Exception:
            raise HTTPException(status_code=400, detail="请求格式错误")

        name = (body.get("name") or "").strip()
        url = (body.get("url") or "").strip()

        if not name:
            raise HTTPException(status_code=400, detail="来源名称不能为空")
        if not url:
            raise HTTPException(status_code=400, detail="网址不能为空")
        if not url.startswith(("http://", "https://")):
            raise HTTPException(status_code=400, detail="网址必须以 http:// 或 https:// 开头")

        # 判断是默认来源还是自定义来源
        default_ids = {s["id"] for s in DEFAULT_SOURCES}
        is_default = source_id in default_ids
        is_custom = source_id.startswith("custom_")

        if not is_default and not is_custom:
            raise HTTPException(status_code=400, detail="无效的来源ID")

        with get_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            _check_expand_source_name(conn, name, source_id)
            if is_custom:
                # 自定义来源：同时更新主表和覆盖表
                try:
                    db_id = int(source_id.replace("custom_", ""))
                except ValueError:
                    raise HTTPException(status_code=400, detail="无效的来源ID")
                result = conn.execute(
                    "UPDATE expand_custom_sources SET name = ?, url = ? WHERE id = ?",
                    (name, url, db_id)
                )
                if result.rowcount == 0:
                    raise HTTPException(status_code=404, detail="来源不存在")
            # 统一写入覆盖表（默认来源用覆盖表，自定义来源也写入方便统一读取）
            conn.execute(
                """INSERT INTO expand_source_overrides (source_id, name, url, updated_at)
               VALUES (?, ?, ?, CURRENT_TIMESTAMP)
               ON CONFLICT(source_id) DO UPDATE SET name=excluded.name, url=excluded.url, updated_at=CURRENT_TIMESTAMP""",
                (source_id, name, url)
            )

        return {"ok": True, "id": source_id, "name": name, "url": url}


    @router.put("/api/knowledge-expand/sources/{source_id}/reset")
    async def reset_source(source_id: str):
        """将来源恢复为默认值（仅默认来源支持）"""
        source = next((source for source in DEFAULT_SOURCES if source["id"] == source_id), None)
        if not source:
            raise HTTPException(status_code=400, detail="仅支持重置默认来源")
        with get_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            _check_expand_source_name(conn, source["name"], source_id)
            conn.execute("DELETE FROM expand_source_overrides WHERE source_id = ?", (source_id,))
        return {"ok": True}


    # ─────────────────────────────────────────────
    # 扩充自检自定义领域管理 API
    # ─────────────────────────────────────────────

    @router.get("/api/knowledge-expand/domains")
    async def get_custom_domains():
        """获取所有自定义领域"""
        with get_db() as conn:
            cursor = conn.execute("SELECT id, name, created_at FROM expand_custom_domains ORDER BY id DESC")
            rows = cursor.fetchall()
            domains = [{"id": r[0], "name": r[1], "created_at": r[2]} for r in rows]
        return {"domains": domains}


    @router.post("/api/knowledge-expand/domains")
    async def add_custom_domain(request: Request):
        """添加自定义领域"""
        try:
            body = await request.json()
        except Exception:
            raise HTTPException(status_code=400, detail="请求格式错误")

        name = body.get("name", "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="请输入领域名称")

        # 检查是否已存在（区分大小写）
        with get_db() as conn:
            existing = conn.execute(
                "SELECT id FROM expand_custom_domains WHERE name = ? COLLATE NOCASE",
                (name,)
            ).fetchone()
            if existing:
                raise HTTPException(status_code=400, detail="该领域已存在")

            cursor = conn.execute(
                "INSERT INTO expand_custom_domains (name) VALUES (?)",
                (name,)
            )
            new_id = cursor.lastrowid

        return {"id": new_id, "name": name}


    @router.delete("/api/knowledge-expand/domains/{domain_id}")
    async def delete_custom_domain(domain_id: int):
        """删除自定义领域"""
        with get_db() as conn:
            domain = conn.execute("DELETE FROM expand_custom_domains WHERE id = ? RETURNING name", (domain_id,)).fetchone()
            if not domain:
                raise HTTPException(status_code=404, detail="领域不存在")
            conn.execute("DELETE FROM expand_domain_keywords WHERE domain = ?", (domain[0],))

        return {"ok": True}


    # ─────────────────────────────────────────────
    # 领域关键词管理 API（永久存储）
    # ─────────────────────────────────────────────

    @router.get("/api/knowledge-expand/keywords")
    async def get_domain_keywords():
        """获取所有领域的关键词（按领域分组）"""
        with get_db() as conn:
            cursor = conn.execute(
                "SELECT domain, keyword, source FROM expand_domain_keywords ORDER BY domain, keyword"
            )
            rows = cursor.fetchall()

        # 按领域分组
        result = {}
        for row in rows:
            domain, keyword, source = row
            if domain not in result:
                result[domain] = []
            result[domain].append({"keyword": keyword, "source": source})

        return {"keywords": result}


    @router.post("/api/knowledge-expand/keywords")
    async def save_domain_keywords(request: Request):
        """批量保存领域关键词（去重后永久存储）"""
        try:
            body = await request.json()
        except Exception:
            raise HTTPException(status_code=400, detail="请求格式错误")

        keywords_data = body.get("keywords") if isinstance(body, dict) else None
        if not isinstance(keywords_data, dict) or not keywords_data:
            raise HTTPException(status_code=400, detail="请提供关键词数据")
        source = body.get("source", "user")
        if source not in ("user", "ai"):
            raise HTTPException(status_code=400, detail="关键词来源无效")

        with get_db() as conn:
            saved_count = 0
            for domain, keywords in keywords_data.items():
                if not domain.strip() or not isinstance(keywords, list) or any(not isinstance(word, str) for word in keywords):
                    raise HTTPException(status_code=400, detail="领域关键词格式无效")
                for keyword in keywords:
                    keyword = keyword.strip()
                    if not keyword:
                        continue
                    if len(keyword) > 120:
                        raise HTTPException(status_code=400, detail="单个关键词最多 120 字")
                    cursor = conn.execute(
                        """INSERT INTO expand_domain_keywords (domain, keyword, source) VALUES (?, ?, ?)
                       ON CONFLICT(domain, keyword) DO UPDATE SET source=excluded.source
                       WHERE expand_domain_keywords.source='excluded'""",
                        (domain.strip(), keyword, source)
                    )
                    if cursor.rowcount > 0:
                        saved_count += 1

        return {"ok": True, "saved": saved_count}


    @router.delete("/api/knowledge-expand/keywords")
    async def delete_domain_keyword(request: Request):
        """删除指定的领域关键词"""
        try:
            body = await request.json()
        except Exception:
            raise HTTPException(status_code=400, detail="请求格式错误")

        if not isinstance(body, dict) or not all(isinstance(body.get(field), str) for field in ("domain", "keyword")):
            raise HTTPException(status_code=400, detail="请提供领域和关键词")
        domain = body["domain"].strip()
        keyword = body["keyword"].strip()

        if not domain or not keyword:
            raise HTTPException(status_code=400, detail="请提供领域和关键词")

        with get_db() as conn:
            if body.get("exclude_default") is True:
                conn.execute(
                    """INSERT INTO expand_domain_keywords (domain, keyword, source) VALUES (?, ?, 'excluded')
                   ON CONFLICT(domain, keyword) DO UPDATE SET source='excluded'""", (domain, keyword)
                )
                return {"ok": True}
            cursor = conn.execute(
                "DELETE FROM expand_domain_keywords WHERE domain = ? AND keyword = ?",
                (domain, keyword)
            )
            if cursor.rowcount == 0:
                raise HTTPException(status_code=404, detail="关键词不存在")

        return {"ok": True}


    @router.delete("/api/knowledge-expand/keywords/{domain}")
    async def delete_domain_all_keywords(domain: str):
        """删除某领域的所有关键词"""
        with get_db() as conn:
            cursor = conn.execute("DELETE FROM expand_domain_keywords WHERE domain = ?", (domain,))

        return {"ok": True, "deleted": cursor.rowcount if cursor.rowcount else 0}


    # ─────────────────────────────────────────────
    # AI 关键词生成 API
    # ─────────────────────────────────────────────

    @router.post("/api/knowledge-expand/ai-keywords")
    async def generate_ai_keywords(request: Request):
        """为指定专业领域生成检索关键词（按领域分组返回）"""
        try:
            body = await request.json()
        except Exception:
            raise HTTPException(status_code=400, detail="请求格式错误")

        domains = body.get("domains", []) if isinstance(body, dict) else []
        if not isinstance(domains, list) or not domains or any(not isinstance(domain, str) or not domain.strip() for domain in domains):
            raise HTTPException(status_code=400, detail="请至少选择一个专业领域")
        domains = list(dict.fromkeys(domain.strip() for domain in domains))

        # 默认关键词库
        default_keywords = {
            "建设工程": ["建设工程", "施工合同", "工程款", "竣工验收", "招投标", "分包", "挂靠", "监理", "造价", "工程质量", "工期", "实际施工人", "优先受偿权", "违法分包", "总承包", "工程验收", "施工资质", "工程监理", "造价咨询", "工程招标"],
            "破产": ["破产清算", "重整", "债权人", "债权申报", "管理人", "债务人", "别除权", "撤销权", "共益债务", "取回权", "和解", "宣告破产", "破产费用", "债权人会议", "破产撤销", "破产债权", "破产财产", "债权清偿", "重整计划", "破产申请"],
            "财税": ["税务稽查", "增值税", "企业所得税", "个人所得税", "发票管理", "偷税漏税", "税务筹划", "印花税", "土地增值税", "税务处罚", "纳税申报", "税务登记", "税务代理", "避税", "税务处理", "消费税", "税务争议", "税务行政复议", "税务行政处罚", "发票虚开"],
            "公司与股权": ["股权转让", "股东权利", "公司治理", "董事会", "股东大会", "股权激励", "关联交易", "注册资本", "公司章程", "公司合并", "公司分立", "公司解散", "清算", "同业竞争", "信息披露", "公司决议", "公司担保", "公司借贷", "股权代持", "股权质押"],
            "土地与房产": ["土地使用权", "土地出让", "宅基地", "征地拆迁", "商品房买卖", "不动产登记", "房产证", "物业管理", "租赁合同", "房屋买卖", "土地承包", "农用地", "土地流转", "小产权", "安置房", "土地征收", "土地租赁", "房产抵押", "房屋租赁", "住房公积金"],
            "城市更新": ["城市更新", "旧城改造", "棚户区改造", "城中村", "拆迁补偿", "三旧改造", "土地整备", "微改造", "集体土地", "留用地", "征拆", "改造项目", "补偿标准", "安置", "村改", "城市更新办法", "拆迁安置", "土地收储", "改造主体", "安置补偿"],
            "民事诉讼程序": ["管辖", "立案", "证据规则", "举证责任", "诉讼时效", "财产保全", "先予执行", "强制执行", "执行异议", "二审", "再审", "仲裁", "调解", "诉讼请求", "反诉", "一审", "上诉", "第三人", "缺席判决", "诉讼保全"],
            "行政诉讼程序": ["行政复议", "行政处罚", "行政许可", "行政强制", "行政赔偿", "政府信息公开", "行政登记", "行政确认", "规范性文件", "具体行政行为", "抽象行政行为", "行政主体", "行政裁决", "行政收费", "红头文件", "行政复议决定", "行政诉讼判决", "行政行为效力", "行政程序违法", "行政不作为"],
            "刑民交叉": ["刑民交叉", "合同诈骗", "非法吸收公众存款", "集资诈骗", "挪用资金", "职务侵占", "非法经营", "经济犯罪", "先刑后民", "刑事附带民事", "追赃挽损", "涉案财产", "刑民并行", "经济纠纷", "刑事犯罪", "诈骗罪", "非法集资", "票据诈骗", "信用卡诈骗", "洗钱"]
        }

        # 结果：按领域分组的关键词
        keywords_by_domain = {}
        preset_domains = []
        fallback_domains = []

        # 调用 AI 为每个领域生成关键词（使用硅基流动 API）
        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                for domain in domains:
                    # 检查是否有默认关键词库
                    if domain in default_keywords:
                        # 使用默认关键词
                        keywords_by_domain[domain] = default_keywords[domain][:20]
                        preset_domains.append(domain)
                        continue

                    # 为自定义领域调用 AI 生成关键词（使用硅基流动 API）
                    prompt = f"""请为法律专业领域「{domain}」生成20个高频检索关键词。

要求：
1. 考虑该领域可能涉及的相关法律主题、案件类型、程序问题等
2. 关键词应为2-4个字的法律专业术语
3. 直接输出关键词列表，每行一个，不需要编号或其他说明
4. 必须包含领域名称本身

请输出20个关键词："""

                    messages = [{"role": "user", "content": prompt}]

                    try:
                        resp = await client.post(
                            ai_config.SILICONFLOW_API_URL,
                            headers={
                                "Authorization": f"Bearer {ai_config.SILICONFLOW_API_KEY}",
                                "Content-Type": "application/json"
                            },
                            json={
                                "model": "deepseek-ai/DeepSeek-V3",
                                "messages": messages,
                                "temperature": 0.7,
                                "max_tokens": 500
                            }
                        )

                        if resp.status_code == 200:
                            data = resp.json()
                            content = data.get("choices", [{}])[0].get("message", {}).get("content", "")

                            # 解析关键词
                            keywords = []
                            for line in content.strip().split("\n"):
                                line = line.strip().strip("・、.。1234567890、●○》《")
                                if line and 2 <= len(line) <= 6:
                                    keywords.append(line)
                            if not keywords:
                                fallback_domains.append(domain)

                            # 确保包含领域名本身
                            if domain not in keywords:
                                keywords.insert(0, domain)

                            keywords_by_domain[domain] = keywords[:20]
                        else:
                            # API 失败，使用领域名本身
                            keywords_by_domain[domain] = [domain]
                            fallback_domains.append(domain)

                    except Exception:
                        # 单个领域失败，使用领域名本身
                        keywords_by_domain[domain] = [domain]
                        fallback_domains.append(domain)

            return {"keywords": keywords_by_domain, "preset_domains": preset_domains, "fallback_domains": fallback_domains}

        except Exception as e:
            raise HTTPException(status_code=500, detail=f"AI 生成失败: {str(e)}")

    return router


def _fetch_watch_candidates(source_names: list, keywords: list, domains: list) -> list:
    import re
    from urllib.parse import urljoin

    import requests
    from bs4 import BeautifulSoup
    from .article_web_import import HEADERS

    source_pool = DEFAULT_SOURCES
    if source_names:
        source_pool = [s for s in source_pool if s["name"] in source_names or s["id"] in source_names]
    terms = [str(x).strip() for x in (keywords or []) + (domains or []) if str(x).strip()]
    candidates = []
    for src in source_pool[:8]:
        try:
            resp = requests.get(src["url"], headers=HEADERS, timeout=12)
            resp.encoding = resp.apparent_encoding or "utf-8"
            soup = BeautifulSoup(resp.text, "html.parser")
            for a in soup.find_all("a", href=True)[:120]:
                title = re.sub(r'\s+', ' ', a.get_text(" ", strip=True))
                if len(title) < 6:
                    continue
                if terms and not any(t in title for t in terms):
                    continue
                url = urljoin(src["url"], a["href"])
                if not url.startswith("http"):
                    continue
                candidates.append({
                    "title": title[:200],
                    "url": url,
                    "source_name": src["name"],
                    "published_at": "",
                    "summary": title,
                    "domain": next((d for d in domains if d in title), domains[0] if domains else ""),
                    "body_text": "",
                })
        except Exception as e:
            print(f"[authority-watch] source failed {src.get('name')}: {e}")
    seen, unique = set(), []
    for c in candidates:
        key = c["url"].rstrip("/")
        if key not in seen:
            seen.add(key)
            unique.append(c)
    return unique[:50]
