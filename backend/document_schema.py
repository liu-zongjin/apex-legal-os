"""Compatibility tables for document generation and saved choices."""

from __future__ import annotations

import sqlite3


def _init_suohan_tables(conn: sqlite3.Connection):
    """初始化所函生成器备选库表"""
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS suohan_courts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            province TEXT DEFAULT '',
            city TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS suohan_clients (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS suohan_lawyers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            phone TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS suohan_parties (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS suohan_case_types (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            category TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS suohan_stages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.commit()


def _init_suohan_defaults(conn: sqlite3.Connection):
    """初始化所函备选库默认数据"""
    cursor = conn.cursor()

    # 默认法院（广东省、广州市、佛山市）
    default_courts = [
        # 广东省高院
        ("广东省高级人民法院", "广东省", "广州市"),
        # 广州市法院
        ("广州市中级人民法院", "广东省", "广州市"),
        ("广州市越秀区人民法院", "广东省", "广州市"),
        ("广州市天河区人民法院", "广东省", "广州市"),
        ("广州市海珠区人民法院", "广东省", "广州市"),
        ("广州市荔湾区人民法院", "广东省", "广州市"),
        ("广州市白云区人民法院", "广东省", "广州市"),
        ("广州市黄埔区人民法院", "广东省", "广州市"),
        ("广州市番禺区人民法院", "广东省", "广州市"),
        ("广州市花都区人民法院", "广东省", "广州市"),
        ("广州市南沙区人民法院", "广东省", "广州市"),
        ("广州市增城区人民法院", "广东省", "广州市"),
        ("广州市从化区人民法院", "广东省", "广州市"),
        ("广州互联网法院", "广东省", "广州市"),
        ("广州知识产权法院", "广东省", "广州市"),
        # 佛山市法院
        ("佛山市中级人民法院", "广东省", "佛山市"),
        ("佛山市禅城区人民法院", "广东省", "佛山市"),
        ("佛山市南海区人民法院", "广东省", "佛山市"),
        ("佛山市顺德区人民法院", "广东省", "佛山市"),
        ("佛山市三水区人民法院", "广东省", "佛山市"),
        ("佛山市高明区人民法院", "广东省", "佛山市"),
    ]
    cursor.executemany(
        "INSERT OR IGNORE INTO suohan_courts (name, province, city) VALUES (?, ?, ?)",
        default_courts,
    )

    # 默认案由（常用民事案由）
    default_case_types = [
        ("民间借贷纠纷", "合同纠纷"),
        ("买卖合同纠纷", "合同纠纷"),
        ("建设工程施工合同纠纷", "建设工程合同纠纷"),
        ("建设工程分包合同纠纷", "建设工程合同纠纷"),
        ("房屋租赁合同纠纷", "合同纠纷"),
        ("商品房预售合同纠纷", "合同纠纷"),
        ("劳动争议", "劳动争议"),
        ("追索劳动报酬纠纷", "劳动争议"),
        ("劳动合同纠纷", "劳动争议"),
        ("离婚纠纷", "婚姻家庭纠纷"),
        ("继承纠纷", "婚姻家庭纠纷"),
        ("侵权责任纠纷", "侵权责任纠纷"),
        ("机动车交通事故责任纠纷", "侵权责任纠纷"),
        ("名誉权纠纷", "侵权责任纠纷"),
        ("股东资格确认纠纷", "与公司有关的纠纷"),
        ("股权转让纠纷", "与公司有关的纠纷"),
        ("公司决议纠纷", "与公司有关的纠纷"),
        ("损害公司利益责任纠纷", "与公司有关的纠纷"),
        ("知识产权权属、侵权纠纷", "知识产权纠纷"),
        ("不正当竞争纠纷", "不正当竞争纠纷"),
    ]
    cursor.executemany(
        "INSERT OR IGNORE INTO suohan_case_types (name, category) VALUES (?, ?)",
        default_case_types,
    )

    # 默认代理阶段
    default_stages = ["一审", "二审", "再审审查", "再审", "强制执行", "执行异议", "破产清算"]
    cursor.executemany(
        "INSERT OR IGNORE INTO suohan_stages (name) VALUES (?)",
        ((stage,) for stage in default_stages),
    )

    conn.commit()


def _init_power_attorney_tables(conn: sqlite3.Connection):
    """初始化授权委托书相关表"""
    cursor = conn.cursor()
    # 委托人详细信息表
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS power_attorney_client_details (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            type TEXT DEFAULT 'legal',
            credit_code TEXT DEFAULT '',
            address TEXT DEFAULT '',
            legal_representative TEXT DEFAULT '',
            id_card TEXT DEFAULT '',
            title TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS power_attorney_authority_templates (
            entrust_type TEXT PRIMARY KEY,
            authorities_json TEXT NOT NULL DEFAULT '[]',
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS power_attorney_custom_entrust_types (
            id TEXT PRIMARY KEY,
            label TEXT NOT NULL UNIQUE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    # 如果 title 字段不存在，添加它
    columns = {row[1].lower() for row in cursor.execute("PRAGMA table_info(power_attorney_client_details)")}
    if "title" not in columns:
        cursor.execute("ALTER TABLE power_attorney_client_details ADD COLUMN title TEXT DEFAULT ''")
