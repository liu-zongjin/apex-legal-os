from __future__ import annotations

import datetime as dt
import asyncio
import base64
from decimal import Decimal
import hashlib
import json
import logging
import mimetypes
import os
import re
import shutil
import sqlite3
import subprocess
from .platform_files import run as run_desktop, has_opener, has_picker
import sys
import tempfile
import unicodedata
import uuid
import zipfile
from collections import Counter
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from threading import RLock
from typing import AbstractSet, Any, Callable, Dict, Iterable

from fastapi import File, HTTPException, Request, UploadFile
from starlette.concurrency import run_in_threadpool
from . import contract_word_template
from .appearance import logo_stream, read_appearance_profile
from .case_stages import normalize_stage
from .contract_builtin import (
    BUNDLED_CONTRACT, _amount_upper_wan, _amount_upper_yuan, _amount_yuan,
    _legacy_threshold_clauses, _risk_tier_clause, _risk_tier_items, _stage_fee_items,
    builtin_contract_template,
)
from .contract_document import contract_preview_anchors, render_reading_preview
from . import case_folder_native as native
from .case_folder_migration import recover_mac_home
from .case_folder_recovery import (
    find_candidates, recover_binding, pending_notice, consume_notice, missing_original, moved_candidate,
)
from .matter_local_links import local as require_local_request
from fastapi.responses import FileResponse, Response


COURT_DOCUMENT_SUBDIR = "#Stella短信电子送达"
LEGACY_COURT_DOCUMENT_SUBDIRS = ("#Stella电子送达归档", "#APEX电子送达归档", "#法院文书")
CONTRACT_SUBDIR = "#委托合同及授权"
CASE_ARCHIVE_SUBDIR = "#Stella案卷归档"
LEGACY_CASE_ARCHIVE_SUBDIR = "APEX案卷归档"
LEGACY_CASE_WORK_PRODUCT_SUBDIR = "Stella办案成果"
PREVIOUS_CASE_WORK_PRODUCT_SUBDIR = "#Stella办案成果"
CASE_PROCESS_SUBDIR = "过程文件"
CASE_FOLDER_NAMES = {
    "ai_answer": ("stella办案工作成果", "Stella 办案工作成果", "案件问答、时间轴、诉讼可视化及其他工作成果"),
    "mail_material": ("#Stella邮箱材料", "邮箱案件材料", "电子邮箱收取并归档到案件的附件"),
    "court_document": (COURT_DOCUMENT_SUBDIR, "电子送达归档", "司法短信、仲裁短信及法院在线服务文书"),
    "download_material": ("#Stella下载材料", "下载材料", "下载中心保存到案件的材料和扫描仪导入件"),
    "contract": (CONTRACT_SUBDIR, "委托合同及授权", "委托合同、授权文书及文书合集"),
    "case_archive": (CASE_ARCHIVE_SUBDIR, "案卷归档", "结案材料、卷内目录和办案小结"),
}
_DEFAULT_FOLDER_NAMES = {key: spec[0] for key, spec in CASE_FOLDER_NAMES.items()}
_LEGACY_FOLDER_NAMES = {**_DEFAULT_FOLDER_NAMES, "ai_answer": LEGACY_CASE_WORK_PRODUCT_SUBDIR, "mail_material": "#邮箱案件材料", "court_document": "#Stella电子送达归档", "download_material": "#下载材料", "case_archive": "Stella案卷归档"}
_FOLDER_NAMES_PREFERENCE = "case_folder_names"
case_folder_lock = RLock()
case_folder_in_use: Counter[tuple[Path, str]] = Counter()
_LOG = logging.getLogger(__name__)
DATA_DIR = Path(os.environ.get("LEGAL_KB_DATA_DIR", str(Path(__file__).resolve().parent)))
TEMPLATE_DIR = DATA_DIR / "contract_templates"
PREVIEW_DIR = DATA_DIR / "contract_previews"
MAX_TEMPLATE_BYTES = 20 * 1024 * 1024
CONTRACT_DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
DEFAULT_CONTRACT_TEMPLATE = "stella.contract-template.default.v1"
BUILTIN_CONTRACT = {"id": -1, "name": "Stella 内置民事委托代理合同", "version": 3, "kind": "builtin"}
CUSTOM_CONTRACT_FORMAT = "stella-word-v1"
contract_export_lock = RLock()
contract_pagination_lock = RLock()

AUTHORIZATION_OPTIONS = [
    {"id": "investigate", "label": "调查、收集证据", "keyword": "调查取证"},
    {"id": "file_case", "label": "提起诉讼或仲裁", "keyword": "提起诉讼"},
    {"id": "respond", "label": "应诉、答辩", "keyword": "应诉答辩"},
    {"id": "change_claims", "label": "变更、放弃诉讼请求", "keyword": "变更或者放弃诉讼请求"},
    {"id": "admit_claims", "label": "承认对方诉讼请求", "keyword": "承认诉讼请求"},
    {"id": "counterclaim", "label": "提起反诉", "keyword": "提起反诉"},
    {"id": "settle", "label": "参与调解、和解并签署相关文书", "keyword": "调解或者和解"},
    {"id": "appeal", "label": "提起上诉", "keyword": "提起上诉"},
    {"id": "enforce", "label": "申请执行及参与执行程序", "keyword": "申请执行"},
    {"id": "documents", "label": "签署、送达、接受法律文书", "keyword": "签署、送达、接受法律文书"},
]

ENTRUST_TYPE_DEFINITIONS = [
    {"id": "plaintiff", "label": "一审原告", "stage": "一审",
     "matter": "在本案一审程序中担任原告的委托代理人",
     "authority_lines": [
         "代为申请财产保全；", "代为起诉、出庭；", "代为收集、提供证据，进行辩论；",
         "代为查阅本案有关材料；", "代为提出回避申请、管辖权异议申请；",
         "代为签署、递交、接收法律文书；", "代为上诉，进行和解，请求调解，提起反诉。",
     ]},
    {"id": "defendant", "label": "一审被告", "stage": "一审",
     "matter": "在本案一审程序中担任被告的委托代理人",
     "authority_lines": [
         "代为应诉、答辩、出庭；", "代为收集、提供证据，进行辩论；",
         "代为查阅本案有关材料；", "代为提出回避申请、管辖权异议申请；",
         "代为签署、递交、接收法律文书；", "代为提起反诉或上诉；",
         "代为进行和解，请求调解。",
     ]},
    {"id": "appellant", "label": "二审上诉人", "stage": "二审",
     "matter": "在本案二审程序中担任上诉人的委托代理人",
     "authority_lines": [
         "代为上诉、答辩、出庭；", "代为收集、提供证据，进行辩论；",
         "代为查阅本案有关材料；", "代为提出回避申请、管辖权异议申请；",
         "代为签署、递交、接收法律文书；",
         "代为承认、变更、放弃上诉请求，代为进行和解，请求调解。",
     ]},
    {"id": "appellee", "label": "二审被上诉人", "stage": "二审",
     "matter": "在本案二审程序中担任被上诉人的委托代理人",
     "authority_lines": [
         "代为答辩、出庭；", "代为收集、提供证据，进行辩论；",
         "代为查阅本案有关材料；", "代为提出回避申请、管辖权异议申请；",
         "代为签署、递交、接收法律文书；", "代为进行和解，请求调解。",
     ]},
    {"id": "arbApplicant", "label": "仲裁申请人", "stage": "仲裁",
     "matter": "在本案仲裁程序中担任申请人的委托代理人",
     "authority_lines": [
         "代为提起仲裁、出庭；", "代为选择仲裁员；",
         "代为收集、提供证据，进行辩论；", "代为查阅本案有关材料；",
         "代为提出回避申请、主管权异议申请；", "代为签署、递交、接收法律文书；",
         "代为和解，请求调解。",
     ]},
    {"id": "arbRespondent", "label": "仲裁被申请人", "stage": "仲裁",
     "matter": "在本案仲裁程序中担任被申请人的委托代理人",
     "authority_lines": [
         "代为应诉（裁）、出庭；", "代为选择仲裁员；",
         "代为收集、提供证据，进行辩论；", "代为查阅本案有关材料；",
         "代为提出回避申请；", "代为签署、递交、接收法律文书；",
         "代为和解，请求调解。",
     ]},
    {"id": "execApplicant", "label": "申请执行人", "stage": "强制执行",
     "matter": "在本案强制执行程序中担任申请执行人的委托代理人",
     "authority_lines": [
         "代为申请强制执行、参与执行程序、代为协助法院执行；",
         "代为调解或执行和解；", "代为签收相关法律文件；", "代为领取案款；",
         "代为投诉、提出申诉、控告；", "代为参与执行相关的活动；代为查阅、复制档案等。",
     ]},
    {"id": "execRespondent", "label": "被执行人", "stage": "强制执行",
     "matter": "在本案强制执行程序中担任被执行人的委托代理人",
     "authority_lines": [
         "代为调查取证；", "代为提出回避申请；", "代为参加执行和解、执行调解；",
         "代为提出执行异议及复议；", "代为提出申诉、投诉、举报、控告；",
         "代为签署、递交、接收法律文书。",
     ]},
    {"id": "execObjection", "label": "执行异议", "stage": "执行异议",
     "matter": "在本案执行异议程序中担任申请人的委托代理人",
     "authority_lines": [
         "代为提出执行异议申请（申请排除执行）；", "代为出庭接受询问；",
         "代为收集、提供证据，进行辩论；", "代为查阅本案有关材料；",
         "代为承认、变更、放弃异议申请；", "代为签署、递交、接收法律文书。",
     ]},
    {"id": "bankruptcy", "label": "破产清算", "stage": "破产清算",
     "matter": "在本案破产程序中担任债权人的委托代理人",
     "authority_lines": [
         "申报债权、对债权审核意见提出异议；", "进行调解、和解；",
         "参加债权人会议、行使表决权；",
         "审查/表决重整计划（草案）、财产处置方案、分配方案等各项方案议案，提出异议或意见；",
         "参与财产分配，领取分配所得；", "提交、签收有关法律文件；",
         "其他与破产有关的事宜。",
     ]},
]

FEE_PLAN_DEFINITIONS = [
    {"id": "fixed", "label": "固定收费", "description": "约定一个固定律师服务费"},
    {"id": "staged_fixed", "label": "分阶段固定收费", "description": "自由选择一个或多个代理阶段"},
    {"id": "base_risk", "label": "基础费＋责任减免风险费", "description": "基础费加责任减免结果收费"},
    {"id": "recovery_tiered", "label": "基础费＋分段回款风险费", "description": "自由设置一档或多档回款费率"},
]

RISK_METHOD_DEFINITIONS = [
    {"id": "recovery_rate", "label": "按实际回款比例", "description": "以实际收回款项为基数乘以约定比例"},
    {"id": "reduction_rate", "label": "按减免金额比例", "description": "以对方主张金额与最终承担金额之差为基数"},
    {"id": "success_fixed", "label": "达到特定结果收固定成功费", "description": "达到无需承担责任等明确结果时收取固定金额"},
    {"id": "recovery_tiered", "label": "按回款金额分段计费", "description": "根据实际回款落入的区间适用不同比例"},
]


def _authority_ids_from_lines(lines: Iterable[str]) -> list[str]:
    text = "\n".join(str(item) for item in lines)
    matches: list[str] = []
    keyword_groups = {
        "investigate": ("调查", "收集、提供证据", "查阅"),
        "file_case": ("代为起诉", "提起诉讼", "提起仲裁"),
        "respond": ("应诉", "答辩"),
        "change_claims": ("变更", "放弃"),
        "admit_claims": ("承认",),
        "counterclaim": ("反诉",),
        "settle": ("调解", "和解"),
        "appeal": ("提起上诉", "代为上诉", "提起反诉或上诉"),
        "enforce": ("强制执行", "执行程序"),
        "documents": ("法律文书", "法律文件", "签收"),
    }
    for item in AUTHORIZATION_OPTIONS:
        if any(keyword in text for keyword in keyword_groups[item["id"]]):
            matches.append(item["id"])
    return matches


def _chinese_year_month(value: dt.date) -> str:
    digits = "〇一二三四五六七八九"
    year = "".join(digits[int(char)] for char in str(value.year))
    month = (
        digits[value.month]
        if value.month < 10
        else ("十" if value.month == 10 else f"十{digits[value.month - 10]}")
    )
    return f"{year}年{month}月"


SEMANTIC_FIELDS: dict[str, dict[str, Any]] = {
    "case.title": {"label": "案件名称", "patterns": ("案件名称", "案件", "案名")},
    "case.type": {"label": "案由/案件类型", "patterns": ("案由", "案件类型", "纠纷类型")},
    "case.stage": {"label": "代理阶段", "patterns": ("代理阶段", "委托阶段", "诉讼阶段")},
    "case.number": {"label": "案号", "patterns": ("案号",)},
    "case.court": {"label": "法院/仲裁机构", "patterns": ("受理法院", "法院", "仲裁委", "受理机构")},
    "case.subject_amount": {"label": "争议标的额", "patterns": ("争议标的", "标的额")},
    "client.name": {"label": "委托人", "patterns": ("委托人", "甲方")},
    "client.identity_code": {"label": "委托人证件号码", "patterns": ("统一社会信用代码", "身份证号码", "证件号码")},
    "client.address": {"label": "委托人地址", "patterns": ("委托人地址", "甲方地址", "住所地", "住所")},
    "client.email": {"label": "委托人电子邮箱", "patterns": ("委托人邮箱", "甲方邮箱", "电子邮箱", "Email")},
    "client.legal_representative": {"label": "法定代表人", "patterns": ("法定代表人", "负责人")},
    "client.phone": {"label": "委托人联系电话", "patterns": ("委托人电话", "甲方电话", "联系电话")},
    "opponents.names": {"label": "对方当事人", "patterns": ("对方当事人", "相对方")},
    "firm.name": {"label": "律师事务所", "patterns": ("律师事务所", "承办律所", "乙方")},
    "firm.address": {"label": "律所地址", "patterns": ("律所地址", "事务所地址")},
    "firm.credit_code": {"label": "律所统一社会信用代码", "patterns": ("律所统一社会信用代码",)},
    "firm.bank": {"label": "开户银行", "patterns": ("开户银行", "开户行")},
    "firm.account": {"label": "银行账号", "patterns": ("银行账号", "收款账号", "账户")},
    "engagement.lawyers": {"label": "代理律师", "patterns": ("代理律师", "承办律师", "受委托人")},
    "engagement.scope": {"label": "委托代理事项", "patterns": ("委托范围", "委托事项", "委托代理事项", "代理事项")},
    "engagement.fee_type": {"label": "收费方式", "patterns": ("收费方式", "收费模式")},
    "engagement.fee_amount": {"label": "律师费", "patterns": ("律师费", "代理费", "服务费")},
    "engagement.payment_terms": {"label": "付款安排", "patterns": ("付款安排", "付款方式", "支付方式")},
    "engagement.authorization": {"label": "代理权限", "patterns": ("代理权限", "授权范围")},
    "engagement.fee_clause": {"label": "收费条款", "patterns": ("收费条款", "律师费方案")},
    "engagement.copies": {"label": "合同份数", "patterns": ("合同份数", "一式")},
    "engagement.sign_date": {"label": "签署日期", "patterns": ("签署日期", "签订日期", "日期")},
}
SEMANTIC_FIELDS.update({
    key: {"label": label, "patterns": (label,)} for key, label in {
        "client.details": "各委托人的名称、证件号码及法定代表人",
        "client.legal_representative_title": "委托人法定代表人职务",
        "client.contact_person": "委托人联系人",
        "firm.phone": "律所联系电话",
        "firm.code": "律所文书字号",
        "firm.logo": "律所标识",
        "engagement.lawyer_phones": "代理律师联系电话",
        "engagement.entrust_role": "委托身份",
        "engagement.background_matter": "合同背景事项",
        "engagement.background_stage": "合同背景代理阶段",
        "engagement.matter_label": "案件或事项",
        "engagement.authority_lines": "逐项列出的代理权限",
        "engagement.fee_plan": "收费方案代码",
        "engagement.fee_base_amount": "固定或基础律师费金额",
        "engagement.fee_stage_items": "分阶段律师费明细",
        "engagement.fee_risk_items": "风险代理费明细",
        "engagement.risk_rate": "风险代理费比例",
        "contract.current_year": "合同年份",
        "contract.cover_month": "合同封面年月",
    }.items()
})
for prefix, options in (("engagement.authorization", AUTHORIZATION_OPTIONS),
                        ("engagement.fee_plan", FEE_PLAN_DEFINITIONS),
                        ("engagement.matter_kind", ({"id": "case", "label": "案件"},
                                                     {"id": "matter", "label": "事项"}))):
    for option in options:
        SEMANTIC_FIELDS[f"{prefix}.{option['id']}"] = {
            "label": f"勾选 · {option['label']}", "patterns": (), "type": "boolean",
        }


def _now() -> str:
    return dt.datetime.now().replace(microsecond=0).isoformat(sep=" ")


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _loads(value: Any, default: Any) -> Any:
    try:
        return json.loads(value or "")
    except (TypeError, ValueError, json.JSONDecodeError):
        return default


def _row(row: Any) -> dict[str, Any]:
    return dict(row) if row else {}


def safe_filename(value: str, fallback: str = "文件") -> str:
    text = re.sub(r"[\x00-\x1f<>:\"/\\|?*]+", "_", str(value or "")).strip(" ._")
    text = re.sub(r"\s+", " ", text)
    return (text[:180] or fallback)


def _hash_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def ensure_case_automation_schema(get_db: Callable[[], Any]) -> None:
    with get_db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS app_preferences (
                preference_key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL DEFAULT 'null',
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS case_manager_folder_bindings (
                case_id INTEGER PRIMARY KEY,
                folder_path TEXT NOT NULL,
                real_path TEXT NOT NULL,
                device_id INTEGER,
                inode INTEGER,
                status TEXT NOT NULL DEFAULT 'active',
                subdirs_json TEXT NOT NULL DEFAULT '{}',
                last_verified_at TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(case_id) REFERENCES case_manager_cases(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS case_manager_folder_recovery_notices (
                case_id INTEGER PRIMARY KEY,
                token TEXT NOT NULL,
                old_path TEXT NOT NULL,
                new_path TEXT NOT NULL,
                FOREIGN KEY(case_id) REFERENCES case_manager_cases(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS case_manager_folder_migrations (
                case_id INTEGER NOT NULL REFERENCES case_manager_folder_bindings(case_id) ON DELETE CASCADE,
                previous_inode INTEGER NOT NULL,
                previous_locator TEXT NOT NULL,
                current_inode INTEGER NOT NULL,
                current_locator TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS case_manager_folder_path_changes (
                id INTEGER PRIMARY KEY,
                root_path TEXT NOT NULL,
                old_path TEXT NOT NULL,
                new_path TEXT NOT NULL,
                source_inode TEXT NOT NULL,
                applied_names_json TEXT,
                completed_at REAL
            );
            CREATE INDEX IF NOT EXISTS idx_case_manager_folder_path_changes_old
                ON case_manager_folder_path_changes(old_path, id);
            CREATE TABLE IF NOT EXISTS case_manager_files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                case_id INTEGER NOT NULL,
                category TEXT NOT NULL,
                relative_path TEXT NOT NULL,
                absolute_path TEXT NOT NULL,
                original_filename TEXT DEFAULT '',
                sha256 TEXT NOT NULL,
                size_bytes INTEGER NOT NULL DEFAULT 0,
                mime_type TEXT DEFAULT '',
                source_type TEXT DEFAULT '',
                source_id INTEGER,
                metadata_json TEXT DEFAULT '{}',
                created_at TEXT NOT NULL,
                UNIQUE(case_id, relative_path),
                FOREIGN KEY(case_id) REFERENCES case_manager_cases(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_case_manager_files_case
                ON case_manager_files(case_id, category, created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_case_manager_files_hash
                ON case_manager_files(case_id, sha256);

            CREATE TABLE IF NOT EXISTS contract_templates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                original_filename TEXT NOT NULL,
                stored_path TEXT NOT NULL,
                sha256 TEXT NOT NULL UNIQUE,
                version INTEGER NOT NULL DEFAULT 1,
                active INTEGER NOT NULL DEFAULT 1,
                analysis_status TEXT NOT NULL DEFAULT 'pending',
                structure_json TEXT DEFAULT '{}',
                warnings_json TEXT DEFAULT '[]',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS contract_template_mappings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                template_id INTEGER NOT NULL,
                semantic_key TEXT NOT NULL,
                label TEXT NOT NULL,
                locator_json TEXT NOT NULL,
                fill_type TEXT NOT NULL DEFAULT 'replace_token',
                token_text TEXT DEFAULT '',
                required INTEGER NOT NULL DEFAULT 0,
                confidence REAL NOT NULL DEFAULT 0,
                confirmed INTEGER NOT NULL DEFAULT 0,
                sort_order INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(template_id) REFERENCES contract_templates(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_contract_template_mappings
                ON contract_template_mappings(template_id, sort_order, id);
            CREATE TABLE IF NOT EXISTS case_manager_contract_profiles (
                case_id INTEGER PRIMARY KEY,
                template_id INTEGER,
                lawyers_json TEXT DEFAULT '[]',
                entrust_type TEXT DEFAULT '',
                representation_stage TEXT DEFAULT '',
                engagement_scope TEXT DEFAULT '',
                background_matter TEXT DEFAULT '',
                background_stage TEXT DEFAULT '',
                matter_kind TEXT DEFAULT 'case',
                fee_type TEXT DEFAULT '',
                fee_amount TEXT DEFAULT '',
                payment_terms TEXT DEFAULT '',
                contract_copies TEXT DEFAULT '',
                sign_date TEXT DEFAULT '',
                firm_json TEXT DEFAULT '{}',
                custom_values_json TEXT DEFAULT '{}',
                fee_plan TEXT DEFAULT '',
                fee_config_json TEXT DEFAULT '{}',
                authorization_json TEXT DEFAULT '[]',
                authority_lines_json TEXT DEFAULT '[]',
                subject_amount TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(case_id) REFERENCES case_manager_cases(id) ON DELETE CASCADE,
                FOREIGN KEY(template_id) REFERENCES contract_templates(id) ON DELETE SET NULL
            );
            CREATE TABLE IF NOT EXISTS contract_profile_presets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                source_case_id INTEGER,
                profile_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(source_case_id) REFERENCES case_manager_cases(id) ON DELETE SET NULL
            );
            CREATE INDEX IF NOT EXISTS idx_contract_profile_presets_updated
                ON contract_profile_presets(updated_at DESC, id DESC);
            CREATE TABLE IF NOT EXISTS case_manager_contract_previews (
                token TEXT PRIMARY KEY,
                case_id INTEGER NOT NULL,
                template_id INTEGER NOT NULL,
                file_path TEXT NOT NULL,
                profile_fingerprint TEXT DEFAULT '',
                values_json TEXT NOT NULL,
                missing_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                FOREIGN KEY(case_id) REFERENCES case_manager_cases(id) ON DELETE CASCADE,
                FOREIGN KEY(template_id) REFERENCES contract_templates(id) ON DELETE CASCADE
            );
            """
        )
        if 'native_locator' not in {row[1] for row in conn.execute("PRAGMA table_info(case_manager_folder_bindings)")}:
            conn.execute("ALTER TABLE case_manager_folder_bindings ADD COLUMN native_locator TEXT")
        # Earlier versions recorded only the old and new paths. Preserve those
        # records, but do not treat them as resumable moves: their root, inode
        # and completion time were never recorded.
        change_columns = {
            row[1] for row in conn.execute("PRAGMA table_info(case_manager_folder_path_changes)")
        }
        for column, declaration in {
            "root_path": "TEXT",
            "source_inode": "TEXT",
            "applied_names_json": "TEXT",
            "completed_at": "REAL",
        }.items():
            if column not in change_columns:
                conn.execute(f"ALTER TABLE case_manager_folder_path_changes ADD COLUMN {column} {declaration}")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_case_manager_folder_path_changes_pending "
            "ON case_manager_folder_path_changes(root_path) WHERE completed_at IS NULL"
        )
        profile_columns = {
            row[1] for row in conn.execute("PRAGMA table_info(case_manager_contract_profiles)").fetchall()
        }
        migrations = {
            "entrust_type": "TEXT DEFAULT ''",
            "background_matter": "TEXT DEFAULT ''",
            "background_stage": "TEXT DEFAULT ''",
            "matter_kind": "TEXT DEFAULT 'case'",
            "fee_plan": "TEXT DEFAULT ''",
            "fee_config_json": "TEXT DEFAULT '{}'",
            "authorization_json": "TEXT DEFAULT '[]'",
            "authority_lines_json": "TEXT DEFAULT '[]'",
            "subject_amount": "TEXT DEFAULT ''",
        }
        for column, declaration in migrations.items():
            if column not in profile_columns:
                conn.execute(
                    f"ALTER TABLE case_manager_contract_profiles ADD COLUMN {column} {declaration}"
                )
        preview_columns = {
            row[1] for row in conn.execute("PRAGMA table_info(case_manager_contract_previews)").fetchall()
        }
        if "profile_fingerprint" not in preview_columns:
            conn.execute(
                "ALTER TABLE case_manager_contract_previews ADD COLUMN profile_fingerprint TEXT DEFAULT ''"
            )
        conn.commit()


def _case_exists(conn: Any, case_id: int) -> bool:
    return bool(conn.execute("SELECT 1 FROM case_manager_cases WHERE id=?", (case_id,)).fetchone())


def safe_subfolder_name(name: str) -> str:
    """Strip path separators so a requested folder name cannot escape its root."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(name or "")).strip(" ._")
    return cleaned[:120]


def series_child_folder_name(parent_title: str, child_title: str) -> str:
    """Derive a subfolder name for a series child from its display title."""
    child = str(child_title or "").strip()
    parent = str(parent_title or "").strip()
    if parent and child.startswith(parent):
        child = child[len(parent):].lstrip("·•\u00b7\u2022 -_—").strip()
    return child or parent or "子案"


def _folder_identity_to_db(value: Any) -> Any:
    """Preserve filesystem identifiers that exceed SQLite's signed integer range."""
    if value is None:
        return None
    number = _folder_identity_from_db(value)
    return number if -(1 << 63) <= number < (1 << 63) else f"fsid:{number}"


def _folder_identity_from_db(value: Any) -> int:
    if isinstance(value, str) and value.startswith("fsid:"):
        value = value[5:]
    return int(value or 0)


def _folder_names(conn: Any) -> dict[str, str]:
    row = conn.execute(
        "SELECT value_json FROM app_preferences WHERE preference_key=?", (_FOLDER_NAMES_PREFERENCE,),
    ).fetchone()
    if row:
        stored = _loads(row[0], {})
        names = {key: stored.get(key, default) for key, default in _DEFAULT_FOLDER_NAMES.items()}
        if names["ai_answer"] in (LEGACY_CASE_WORK_PRODUCT_SUBDIR, PREVIOUS_CASE_WORK_PRODUCT_SUBDIR):
            names["ai_answer"] = _DEFAULT_FOLDER_NAMES["ai_answer"]
        return names
    existing = conn.execute("SELECT 1 FROM case_manager_folder_bindings LIMIT 1").fetchone()
    return {**(_LEGACY_FOLDER_NAMES if existing else _DEFAULT_FOLDER_NAMES), "ai_answer": _DEFAULT_FOLDER_NAMES["ai_answer"]}


def case_work_product_names(output_name: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys((output_name, _DEFAULT_FOLDER_NAMES["ai_answer"],
                                LEGACY_CASE_WORK_PRODUCT_SUBDIR, PREVIOUS_CASE_WORK_PRODUCT_SUBDIR)))


def get_case_folder_names(get_db: Callable[[], Any], root: Path | None = None) -> dict[str, str]:
    with get_db() as conn:
        if root is None:
            return _folder_names(conn)
        row = conn.execute(
            "SELECT subdirs_json FROM case_manager_folder_bindings WHERE real_path=? LIMIT 1", (str(root),),
        ).fetchone()
        return _applied_folder_names(row[0] if row else None)


def _applied_folder_names(raw: str | None) -> dict[str, str]:
    stored = _loads(raw, {})
    return {key: stored.get(key, default) for key, default in _LEGACY_FOLDER_NAMES.items()}


def _folder_name_key(name: str) -> str:
    return unicodedata.normalize("NFC", name).casefold()


def _validate_folder_names(value: Any, current: dict[str, str]) -> dict[str, str]:
    if not isinstance(value, dict) or not value or value.keys() - CASE_FOLDER_NAMES.keys():
        raise HTTPException(status_code=400, detail="请提供有效的案件子文件夹名称")
    reserved = {_folder_name_key(name): key for key, name in _DEFAULT_FOLDER_NAMES.items()}
    reserved.update({_folder_name_key(name): None for name in (*LEGACY_COURT_DOCUMENT_SUBDIRS, LEGACY_CASE_ARCHIVE_SUBDIR)})
    reserved.update({_folder_name_key(name): None
                     for name in (LEGACY_CASE_WORK_PRODUCT_SUBDIR, PREVIOUS_CASE_WORK_PRODUCT_SUBDIR)})
    names = dict(current)
    for key, name in value.items():
        label = CASE_FOLDER_NAMES[key][1]
        if (not isinstance(name, str) or not name or name != name.strip()
                or name.startswith(".") or name.endswith(".")
                or re.search(r'[<>:"/\\|?*\x00-\x1f\x7f]', name)
                or re.match(r"(?i)^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)", name)
                or len(name.encode("utf-8", errors="replace")) > 255
                or re.search(r"[\ud800-\udfff]", name)):
            raise HTTPException(status_code=400, detail=f"“{label}”请输入有效的文件夹名称，不能包含路径或文件系统保留字符")
        normalized = _folder_name_key(name)
        if normalized in reserved and reserved[normalized] != key:
            raise HTTPException(status_code=400, detail=f"“{name}”已保留给其他案件目录或旧版归档")
        names[key] = name
    if len({_folder_name_key(name) for name in names.values()}) != len(names):
        raise HTTPException(status_code=400, detail="各类案件子文件夹的名称不能重复")
    for key, name in names.items():
        if name != current[key] and any(other != key and _folder_name_key(previous) == _folder_name_key(name)
                                        for other, previous in current.items()):
            raise HTTPException(status_code=400, detail=f"“{name}”当前用于另一类材料，请先为原目录另设名称并保存")
    return names


def bind_case_folder(
    get_db: Callable[[], Any],
    case_id: int,
    folder_path: str,
    real: Path,
    stat_result: os.stat_result,
) -> None:
    """Insert or refresh one case's folder binding row (shared by all bind paths)."""
    stamp = _now()
    with case_folder_lock, get_db() as conn:
        previous = conn.execute(
            "SELECT real_path,device_id,inode FROM case_manager_folder_bindings WHERE case_id=?", (case_id,)
        ).fetchone()
        same_root = conn.execute(
            "SELECT subdirs_json FROM case_manager_folder_bindings WHERE real_path=? ORDER BY updated_at DESC LIMIT 1",
            (str(real),),
        ).fetchone()
        subdirs = _applied_folder_names(same_root[0]) if same_root else _folder_names(conn)
        # Freeze the initial defaults for a new installation before adding its first binding.
        if not conn.execute("SELECT 1 FROM case_manager_folder_bindings LIMIT 1").fetchone():
            conn.execute(
                "INSERT OR IGNORE INTO app_preferences(preference_key,value_json,updated_at) VALUES (?,?,?)",
                (_FOLDER_NAMES_PREFERENCE, _json(subdirs), stamp),
            )
        conn.execute(
            """INSERT INTO case_manager_folder_bindings
               (case_id,folder_path,real_path,device_id,inode,status,subdirs_json,
                last_verified_at,created_at,updated_at,native_locator)
               VALUES (?,?,?,?,?,'active',?,?,?,?,?)
               ON CONFLICT(case_id) DO UPDATE SET
                 folder_path=excluded.folder_path,real_path=excluded.real_path,
                 device_id=excluded.device_id,inode=excluded.inode,status='active',
                 subdirs_json=excluded.subdirs_json,last_verified_at=excluded.last_verified_at,
                 updated_at=excluded.updated_at,native_locator=excluded.native_locator""",
            (
                case_id, str(folder_path or real), str(real),
                _folder_identity_to_db(stat_result.st_dev), _folder_identity_to_db(stat_result.st_ino),
                _json(subdirs), stamp, stamp, stamp, native.capture(real, stat_result),
            ),
        )
        conn.execute("DELETE FROM case_manager_folder_migrations WHERE case_id=?", (case_id,))
        if previous and (str(previous["real_path"] or "") != str(real)
                         or _folder_identity_from_db(previous["inode"]) != stat_result.st_ino
                         or _folder_identity_from_db(previous["device_id"]) != stat_result.st_dev):
            try:
                conn.execute("DELETE FROM case_manager_local_file_index WHERE case_id=?", (case_id,))
            except sqlite3.OperationalError:
                pass
        conn.execute("DELETE FROM case_manager_folder_recovery_notices WHERE case_id=?", (case_id,))
        conn.commit()


def validate_case_folder(path_text: str) -> tuple[Path, os.stat_result]:
    if not path_text or "\x00" in path_text:
        raise HTTPException(status_code=400, detail="请选择案件文件夹")
    path = Path(path_text).expanduser()
    try:
        real = path.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=f"文件夹不存在或当前不可访问：{exc}") from exc
    home = Path.home().resolve()
    forbidden = {Path("/"), home, home.parent}
    if real in forbidden or len(real.parts) < 3:
        raise HTTPException(status_code=400, detail="请选择具体的案件文件夹，不能绑定系统根目录或用户主目录")
    if not real.is_dir():
        raise HTTPException(status_code=400, detail="所选路径不是文件夹")
    if not os.access(real, os.R_OK | os.W_OK | os.X_OK):
        raise HTTPException(status_code=400, detail="当前程序没有该文件夹的读写权限")
    return real, real.stat()


def get_folder_binding(get_db: Callable[[], Any], case_id: int, required: bool = False, *, _retry: bool = True) -> dict[str, Any]:
    with case_folder_lock:
        return _get_folder_binding(get_db, case_id, required, _retry)


def _get_folder_binding(get_db: Callable[[], Any], case_id: int, required: bool, retry: bool) -> dict[str, Any]:
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM case_manager_folder_bindings WHERE case_id=?", (case_id,)
        ).fetchone()
    if not row:
        if required:
            raise HTTPException(status_code=409, detail="请先为案件绑定本地文件夹")
        return {"case_id": case_id, "bound": False, "available": False}
    item = dict(row)
    path = Path(item["real_path"])
    locator = item.pop("native_locator", None)
    refreshed = locator
    original_device, original_inode = item.get("device_id"), item.get("inode")
    available = not path.is_symlink() and path.is_dir() and os.access(path, os.R_OK | os.W_OK | os.X_OK)
    status = "offline"
    if available:
        try:
            stat = path.stat()
            stored_inode = _folder_identity_from_db(item.get("inode"))
            stored_device = _folder_identity_from_db(item.get("device_id"))
            # st_dev can change after a macOS volume is remounted or its mount
            # topology changes.  The directory inode remains the useful identity
            # signal in that situation; requiring both values would incorrectly
            # take every otherwise valid binding offline.  Older bindings without
            # an inode still fall back to the stored device identifier.
            same_identity = (
                int(stat.st_ino) == stored_inode
                if stored_inode
                else (not stored_device or int(stat.st_dev) == stored_device)
            )
            if same_identity and locator:
                same_identity = native.matches(locator, path, stat)
            elif same_identity and stored_inode and stored_device == stat.st_dev:
                # Upgrade existing verified bindings at startup or first access.
                refreshed = native.capture(path, stat)
            available = same_identity
            status = "active" if same_identity else "replaced"
            if same_identity:
                item["device_id"] = int(stat.st_dev)
                item["inode"] = int(stat.st_ino)
        except OSError:
            available = False
    recovery = None
    if not available and missing_original(path):
        internal = dict(item, native_locator=locator)
        candidate = moved_candidate(internal)
        if candidate is None:
            recovery = find_candidates(dict(item, status=status))
            if recovery['parent_available'] and not recovery['truncated'] and len(recovery['exact']) == 1:
                candidate = recovery['exact'][0]
        if candidate:
            try:
                if recover_binding(get_db, internal, candidate, automatic=True):
                    return get_folder_binding(get_db, case_id, required=required, _retry=False)
            except (HTTPException, sqlite3.Error, OSError):
                pass
            # Another caller may have rebound the same case while we scanned.
            if retry:
                with get_db() as conn:
                    current = conn.execute("SELECT real_path FROM case_manager_folder_bindings WHERE case_id=?", (case_id,)).fetchone()
                if current and current['real_path'] != item['real_path']:
                    return get_folder_binding(get_db, case_id, required=required, _retry=False)
    elif status == 'replaced':
        if retry and locator:
            try:
                if recover_mac_home(get_db, dict(row)):
                    return get_folder_binding(get_db, case_id, required=required, _retry=False)
            except sqlite3.Error:
                _LOG.warning("Could not verify migrated case folder bindings", exc_info=True)
        recovery = find_candidates(dict(item, status=status))
    elif not available and not os.path.lexists(path):
        recovery = find_candidates(item)
    stamp = _now()
    try:
        with get_db() as conn:
            updated = conn.execute(
                """UPDATE case_manager_folder_bindings
                   SET device_id=?,inode=?,status=?,last_verified_at=?,native_locator=?
                   WHERE case_id=? AND real_path=? AND device_id IS ? AND inode IS ? AND native_locator IS ?""",
                (
                    _folder_identity_to_db(item.get("device_id")),
                    _folder_identity_to_db(item.get("inode")),
                    status if available or status == "replaced" else "offline",
                    stamp, refreshed, case_id, item['real_path'], original_device, original_inode, locator,
                ),
            )
            conn.commit()
            if not updated.rowcount:
                if retry:
                    return get_folder_binding(get_db, case_id, required=required, _retry=False)
                raise HTTPException(status_code=409, detail="案件文件夹绑定正在变化，请重试")
    except sqlite3.Error:
        pass
    for identity_field in ("device_id", "inode"):
        if item.get(identity_field) is not None:
            item[identity_field] = _folder_identity_from_db(item[identity_field])
    item["status"] = status if available or status == "replaced" else "offline"
    item["last_verified_at"] = stamp
    item["bound"] = True
    item["available"] = available
    item['recovery'] = ({key: recovery[key] for key in ('parent_available', 'truncated', 'candidates')}
                        if recovery is not None else None)
    item['recovery_notice'] = pending_notice(get_db, case_id)
    names = _applied_folder_names(item.pop("subdirs_json", None))
    item["subdirs"] = names
    with get_db() as conn:
        desired = _folder_names(conn)
        changes = conn.execute(
            "SELECT * FROM case_manager_folder_path_changes WHERE root_path=? AND completed_at IS NULL ORDER BY id",
            (str(path),),
        ).fetchall()
    if available:
        renamed, issues = _reconcile_case_folders(get_db, path, names, desired, changes)
        item["renamed_subdirs"] = renamed
        item["folder_name_issues"] = issues
    elif names != desired or changes:
        item["folder_name_issues"] = ["案件文件夹当前不可访问"]
    if required and not available:
        if status == 'replaced':
            raise HTTPException(status_code=409, detail="原路径的文件夹标识已变化，请在案件详情核对文件夹后重新绑定")
        raise HTTPException(status_code=409, detail="案件文件夹当前不可访问，请在案件详情检查候选文件夹或重新绑定")
    return item


def _unique_destination(directory: Path, filename: str, *, reserved: AbstractSet[str] = frozenset()) -> Path:
    stem = Path(filename).stem
    suffix = Path(filename).suffix
    candidate = directory / filename
    index = 2
    while _folder_name_key(candidate.name) in reserved or os.path.lexists(candidate):
        candidate = directory / f"{stem}_{index}{suffix}"
        index += 1
    return candidate


def resolve_moved_case_path(conn: Any, path: str, recorded_at: str | None = None) -> str:
    """Resolve historical references stored outside the managed file tables."""
    return moved_case_reference(conn, path, recorded_at)[0]


def moved_case_reference(conn: Any, path: str, recorded_at: str | None) -> tuple[str, str]:
    """Follow the ordered history, retaining the identity of a moved file only."""
    candidate = Path(path)
    try:
        recorded = dt.datetime.fromisoformat((recorded_at or "").replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        recorded = None
    if (not candidate.is_absolute() or (recorded is None and candidate.exists()) or not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name='case_manager_folder_path_changes'",
    ).fetchone()):
        return path, ""
    change_id, file_id = 0, ""
    while True:
        prefixes = [str(part) for part in (candidate, *candidate.parents)]
        markers = ",".join("?" for _ in prefixes)
        change = conn.execute(
            f"SELECT id,old_path,new_path,source_inode FROM case_manager_folder_path_changes "
            f"WHERE id>? AND completed_at>? AND old_path IN ({markers}) ORDER BY id LIMIT 1",
            (change_id, recorded or 0, *prefixes),
        ).fetchone()
        if not change:
            return (str(candidate) if change_id else path), file_id
        change_id, old, new, identity = change
        suffix = candidate.relative_to(old)
        if not suffix.parts and not file_id:
            file_id = str(identity or "")
        candidate = Path(new) / suffix


def _rewrite_path_prefix(conn: Any, table: str, column: str, old: str, new: str, case_id: int | None = None) -> None:
    # Both identifiers are internal constants. Compare a literal prefix so names
    # containing SQL wildcard characters remain ordinary folder names.
    separator = os.sep if Path(old).is_absolute() else "/"
    scope = "case_id=? AND " if case_id is not None else ""
    params = (case_id,) if case_id is not None else ()
    conn.execute(
        f"UPDATE {table} SET {column}=? || substr({column}, ?) WHERE {scope}"
        f"({column}=? OR substr({column},1,?)=?)",
        (new, len(old) + 1, *params, old, len(old) + 1, old + separator),
    )


def _move_managed_folder(
    get_db: Callable[[], Any], root: Path, source: Path, target: Path, bindings: list,
    applied: dict[str, str] | None = None,
) -> None:
    with get_db() as conn:
        change = conn.execute(
            "INSERT INTO case_manager_folder_path_changes "
            "(root_path,old_path,new_path,source_inode,applied_names_json) VALUES (?,?,?,?,?)",
            (str(root), str(source), str(target), str(source.lstat().st_ino), _json(applied) if applied else None),
        ).lastrowid
        conn.commit()
    _complete_managed_folder_move(get_db, change, source, target, bindings, applied)


def _rewrite_managed_paths(conn: Any, source: Path, target: Path, bindings: list) -> None:
    """Update live file references in the same transaction as the move journal."""
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for row in bindings:
        case_id, bound_path = row
        bound_root = Path(bound_path)
        if bound_root not in source.parents:
            continue
        old, new = source.relative_to(bound_root).as_posix(), target.relative_to(bound_root).as_posix()
        if "case_manager_local_file_index" in tables:
            if source.name != target.name:
                conn.execute(
                    "UPDATE case_manager_local_file_index SET display_name=? WHERE case_id=? AND relative_path=?",
                    (target.name, case_id, old),
                )
            _rewrite_path_prefix(conn, "case_manager_local_file_index", "relative_path", old, new, case_id)
        if "case_archive_exports" in tables:
            _rewrite_path_prefix(conn, "case_archive_exports", "relative_directory", old, new, case_id)
        if "case_archive_materials" in tables:
            _rewrite_path_prefix(conn, "case_archive_materials", "relative_path", old, new, case_id)
        if "case_manager_files" not in tables:
            continue
        old_relative = str(source.relative_to(bound_root))
        rows = conn.execute(
            "SELECT id,absolute_path FROM case_manager_files WHERE case_id=? "
            "AND (relative_path=? OR substr(relative_path,1,?)=?)",
            (case_id, old_relative, len(old_relative) + 1, old_relative + os.sep),
        )
        for file in rows.fetchall():
            previous = Path(file["absolute_path"])
            try:
                suffix = (previous.parent.resolve() / previous.name).relative_to(source)
            except ValueError:
                continue  # A former binding may retain files with the same relative path.
            destination = target / suffix
            conn.execute(
                "UPDATE case_manager_files SET relative_path=?,absolute_path=? WHERE id=?",
                (str(destination.relative_to(bound_root)), str(destination), file["id"]),
            )
    if "case_manager_court_online_attachments" in tables:
        _rewrite_path_prefix(conn, "case_manager_court_online_attachments", "staging_path", str(source), str(target))
    if "case_manager_matter_local_links" in tables:
        _rewrite_path_prefix(conn, "case_manager_matter_local_links", "path", str(source), str(target))
        conn.execute(
            "UPDATE case_manager_matter_local_links SET name=? WHERE path=? AND name=?",
            (target.name, str(target), source.name),
        )


def _complete_managed_folder_move(
    get_db: Callable[[], Any], change: int, source: Path, target: Path, bindings: list,
    applied: dict[str, str] | None, *, already_moved: bool = False,
) -> None:
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        _rewrite_managed_paths(conn, source, target, bindings)
        conn.execute(
            "UPDATE case_manager_folder_path_changes SET completed_at=? WHERE id=?",
            (dt.datetime.now().timestamp(), change),
        )
        if applied is not None:
            conn.execute(
                "UPDATE case_manager_folder_bindings SET subdirs_json=? WHERE real_path=?",
                (_json(applied), str(source.parent)),
            )
        if not already_moved:
            if os.path.lexists(target) and not source.samefile(target):
                raise FileExistsError(target)
            source.rename(target)
        try:
            conn.commit()
        except sqlite3.Error:
            if not already_moved:
                target.rename(source)
            raise


def _recover_managed_folder_moves(
    get_db: Callable[[], Any], changes: list, bindings: list, applied: dict[str, str],
) -> tuple[int, list[str]]:
    recovered = 0
    issues = []
    for change in changes:
        source, target = Path(change["old_path"]), Path(change["new_path"])
        inode = change["source_inode"]
        try:
            source_here = os.path.lexists(source) and str(source.lstat().st_ino) == inode
            target_here = os.path.lexists(target) and str(target.lstat().st_ino) == inode
            if source_here and target_here and _folder_name_key(source.name) == _folder_name_key(target.name):
                source_here = source.name in os.listdir(source.parent)
            if source_here:
                with get_db() as conn:
                    conn.execute("DELETE FROM case_manager_folder_path_changes WHERE id=?", (change["id"],))
                    conn.commit()
            elif target_here:
                saved_names = _loads(change["applied_names_json"], None)
                _complete_managed_folder_move(
                    get_db, change["id"], source, target, bindings, saved_names, already_moved=True,
                )
                if saved_names:
                    applied.update(saved_names)
                    recovered += 1
            else:
                issues.append(f"“{source.name}”的上次改名尚待恢复，请核对原目录与目标目录")
        except (OSError, sqlite3.Error):
            _LOG.warning("Could not resume pending case folder rename", exc_info=True)
            issues.append(f"暂时无法恢复“{source.name}”的上次改名")
    return recovered, issues


def _reconcile_case_folders(
    get_db: Callable[[], Any], root: Path, applied: dict[str, str], desired: dict[str, str], changes: list,
) -> tuple[int, list[str]]:
    legacy_names = {"court_document": LEGACY_COURT_DOCUMENT_SUBDIRS}
    if (applied["ai_answer"] == LEGACY_CASE_WORK_PRODUCT_SUBDIR and
            desired["ai_answer"] == _DEFAULT_FOLDER_NAMES["ai_answer"] and
            not os.path.lexists(root / applied["ai_answer"]) and
            not os.path.lexists(root / desired["ai_answer"])):
        # Bindings created before folder names were recorded can still hold the
        # previous standard directory. Recover it as the applied location first.
        if (root / PREVIOUS_CASE_WORK_PRODUCT_SUBDIR).is_dir():
            applied["ai_answer"] = PREVIOUS_CASE_WORK_PRODUCT_SUBDIR
    if applied["case_archive"] != desired["case_archive"]:
        legacy_names["case_archive"] = (LEGACY_CASE_ARCHIVE_SUBDIR,)
    legacy_present = {key: [root / name for name in names if name not in (applied[key], desired[key]) and (root / name).is_dir() and not (root / name).is_symlink()]
                      for key, names in legacy_names.items()}
    if not changes and applied == desired and not any(legacy_present.values()):
        return 0, []
    with get_db() as conn:
        bindings = conn.execute("SELECT case_id,real_path FROM case_manager_folder_bindings").fetchall()
    renamed, issues = _recover_managed_folder_moves(get_db, changes, bindings, applied)
    if issues:
        return renamed, issues
    persisted = dict(applied)
    bound_paths = [Path(row["real_path"]) for row in bindings]

    def contains_binding(folder: Path) -> bool:
        # Compare names as well so case-only aliases on an insensitive volume
        # cannot accidentally turn a series child into an output directory.
        folder_parts = tuple(map(_folder_name_key, folder.parts))
        return any(tuple(map(_folder_name_key, path.parts[:len(folder_parts)])) == folder_parts for path in bound_paths)

    for key, name in desired.items():
        old, new = root / applied[key], root / name
        aliases = legacy_present.get(key, [])
        changed = applied[key] != name
        if not changed and not aliases:
            continue
        if case_folder_in_use[root, key]:
            issues.append(f"“{old.name}”正在使用，当前任务结束后重试")
            continue
        try:
            if any(contains_binding(path) for path in (old, new, *aliases)):
                issues.append(f"“{old.name}”或“{new.name}”涉及其他已绑定的案件文件夹")
                continue
            if any(path.is_symlink() or (path.exists() and not path.is_dir()) for path in (old, new)):
                issues.append(f"“{old.name}”或“{new.name}”已被同名文件或链接占用")
                continue
            if changed and any(other != key and _folder_name_key(current) == _folder_name_key(name)
                               for other, current in applied.items()):
                issues.append(f"“{new.name}”仍用于其他类型的材料")
                continue
            if changed and new.exists() and (not old.exists() or not old.samefile(new)):
                issues.append(f"“{new.name}”已存在，请先处理同名文件夹再重试")
                continue
            for legacy in aliases:
                if old.exists():
                    for entry in legacy.iterdir():
                        _move_managed_folder(get_db, root, entry, _unique_destination(old, entry.name), bindings)
                    legacy.rmdir()
                else:
                    _move_managed_folder(get_db, root, legacy, old, bindings)
            if aliases and key == "court_document":
                _set_court_document_default_tag(old)
            if not changed:
                continue
            updated = {**applied, key: name}
            if old.exists():
                _move_managed_folder(get_db, root, old, new, bindings, updated)
                persisted = updated
                renamed += 1
            applied[key] = name
        except sqlite3.IntegrityError:
            _LOG.warning("Conflicting references for case output folder %s", key, exc_info=True)
            issues.append(f"“{old.name}”存在同名的历史文件记录，原目录已保留")
        except (OSError, sqlite3.Error):
            _LOG.warning("Could not apply case output folder name for %s", key, exc_info=True)
            issues.append(f"暂时无法更新“{old.name}”，请检查文件夹访问权限后重试")
    if applied != persisted:
        with get_db() as conn:
            conn.execute(
                "UPDATE case_manager_folder_bindings SET subdirs_json=? WHERE real_path=?",
                (_json(applied), str(root)),
            )
            conn.commit()
    return renamed, issues


def _set_court_document_default_tag(directory: Path) -> None:
    """Mark only the archive folder as Important/red, retaining other tags."""
    if sys.platform != "darwin" or directory.is_symlink():
        return
    try:
        # Import lazily: case_files uses get_folder_binding from this module.
        # Its optional search/AI dependencies must not block document archiving.
        from .case_files import _finder_tags_for_path, _write_finder_tag_values, _set_finder_info_color

        tags = _finder_tags_for_path(directory)
        values = []
        for tag in tags:
            name = str(tag.get("name") or "")
            if not name or name == "重要":
                continue
            color = tag.get("color_index")
            values.append(f"{name}\n{color}" if color else name)
        values.append("重要\n6")
        _write_finder_tag_values(directory, values)
        _set_finder_info_color(directory, 6)
    except (ImportError, OSError):
        # Some environments lack optional tag helpers/dependencies; external
        # volumes may not support tags. Neither may prevent saving case files.
        pass


def ensure_case_output_directory(root: Path, name: str, *, court: bool = False) -> Path:
    directory = root / name
    if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
        raise HTTPException(status_code=400, detail="非法的案件子目录")
    created = not directory.exists()
    directory.mkdir(parents=False, exist_ok=True)
    if directory.resolve().parent != root.resolve():
        raise HTTPException(status_code=400, detail="非法的案件子目录")
    if court and created:
        _set_court_document_default_tag(directory)
    return directory


def ensure_court_document_directory(root: Path, name: str = COURT_DOCUMENT_SUBDIR) -> Path:
    return ensure_case_output_directory(root, name, court=True)


def _folder_settings_payload(names: dict[str, str]) -> dict[str, Any]:
    return {"folders": [
        {"key": key, "name": names[key], "default_name": default, "label": label, "description": description}
        for key, (default, label, description) in CASE_FOLDER_NAMES.items()
    ]}


def save_case_folder_names(get_db: Callable[[], Any], requested: Any) -> dict[str, Any]:
    with case_folder_lock:
        with get_db() as conn:
            current = _folder_names(conn)
            names = _validate_folder_names(requested, current)
            if names != current:
                conn.execute(
                    """INSERT INTO app_preferences(preference_key,value_json,updated_at) VALUES (?,?,?)
                       ON CONFLICT(preference_key) DO UPDATE SET
                           value_json=excluded.value_json,updated_at=excluded.updated_at""",
                    (_FOLDER_NAMES_PREFERENCE, _json(names), _now()),
                )
                conn.commit()
            bindings = conn.execute(
                """SELECT b.case_id,c.title FROM case_manager_folder_bindings b
                   JOIN case_manager_cases c ON c.id=b.case_id ORDER BY b.case_id""",
            ).fetchall()
        pending = []
        renamed = 0
        for case_id, title in bindings:
            try:
                binding = get_folder_binding(get_db, case_id)
                renamed += binding.get("renamed_subdirs", 0)
                issues = binding.get("folder_name_issues", [])
            except (OSError, sqlite3.Error, HTTPException):
                _LOG.warning("Could not verify case folder during settings save", exc_info=True)
                issues = ["暂时无法验证案件文件夹"]
            if issues:
                pending.append({"case_id": case_id, "case_label": title, "reason": "；".join(issues)})
        return {**_folder_settings_payload(names), "renamed_count": renamed,
                "pending_count": len(pending), "pending_cases": pending}


def store_case_file(
    get_db: Callable[[], Any],
    case_id: int,
    category: str,
    filename: str,
    content: bytes,
    *,
    mime_type: str = "",
    source_type: str = "",
    source_id: int | None = None,
    original_filename: str = "",
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    with case_folder_lock:
        binding = get_folder_binding(get_db, case_id, required=True)
        root = Path(binding["real_path"])
        name = binding["subdirs"].get(category, binding["subdirs"]["contract"])
        directory = ensure_case_output_directory(root, name, court=category == "court_document")
        final_path = _unique_destination(directory, safe_filename(filename))
        fd, temporary = tempfile.mkstemp(prefix=".legal-kb-", suffix=".tmp", dir=str(directory))
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, final_path)
        except Exception:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise
        relative = str(final_path.relative_to(root))
        stamp = _now()
        digest = _hash_bytes(content)
        with get_db() as conn:
            cur = conn.execute(
                """INSERT INTO case_manager_files
                   (case_id,category,relative_path,absolute_path,original_filename,sha256,size_bytes,
                    mime_type,source_type,source_id,metadata_json,created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    case_id, category, relative, str(final_path), original_filename, digest, len(content),
                    mime_type, source_type, source_id, _json(metadata or {}), stamp,
                ),
            )
            conn.commit()
            file_id = int(cur.lastrowid)
        return {
            "id": file_id,
            "case_id": case_id,
            "category": category,
            "relative_path": relative,
            "absolute_path": str(final_path),
            "sha256": digest,
            "size_bytes": len(content),
            "created_at": stamp,
        }


def _iter_doc_paragraphs(doc: Any) -> Iterable[tuple[dict[str, Any], Any]]:
    for index, paragraph in enumerate(doc.paragraphs):
        yield {"scope": "body", "kind": "paragraph", "paragraph": index}, paragraph
    for table_index, table in enumerate(doc.tables):
        for row_index, row in enumerate(table.rows):
            seen: set[int] = set()
            for col_index, cell in enumerate(row.cells):
                cell_key = id(cell._tc)
                if cell_key in seen:
                    continue
                seen.add(cell_key)
                for paragraph_index, paragraph in enumerate(cell.paragraphs):
                    yield {
                        "scope": "body", "kind": "cell", "table": table_index,
                        "row": row_index, "col": col_index, "paragraph": paragraph_index,
                    }, paragraph
    for section_index, section in enumerate(doc.sections):
        for scope, container in (("header", section.header), ("footer", section.footer)):
            for paragraph_index, paragraph in enumerate(container.paragraphs):
                yield {
                    "scope": scope, "kind": "paragraph", "section": section_index,
                    "paragraph": paragraph_index,
                }, paragraph
            for table_index, table in enumerate(container.tables):
                for row_index, row in enumerate(table.rows):
                    seen: set[int] = set()
                    for col_index, cell in enumerate(row.cells):
                        cell_key = id(cell._tc)
                        if cell_key in seen:
                            continue
                        seen.add(cell_key)
                        for paragraph_index, paragraph in enumerate(cell.paragraphs):
                            yield {
                                "scope": scope, "kind": "cell", "section": section_index,
                                "table": table_index, "row": row_index, "col": col_index,
                                "paragraph": paragraph_index,
                            }, paragraph


def _semantic_for_text(text: str) -> tuple[str, float]:
    normalized = re.sub(r"\s+", "", text or "")
    best_key = ""
    best_score = 0.0
    for key, info in SEMANTIC_FIELDS.items():
        for pattern in info["patterns"]:
            if pattern in normalized:
                score = min(0.98, 0.72 + len(pattern) / 30)
                if score > best_score:
                    best_key, best_score = key, score
    return best_key, best_score


def analyze_docx(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]], list[str]]:
    from docx import Document

    doc = Document(str(path))
    structure: dict[str, Any] = {"paragraphs": [], "tables": len(doc.tables), "sections": len(doc.sections)}
    mappings: list[dict[str, Any]] = []
    warnings: list[str] = []
    token_pattern = re.compile(r"(\{\{\s*([^{}]+?)\s*\}\}|【\s*([^【】]+?)\s*】)")
    for order, (locator, paragraph) in enumerate(_iter_doc_paragraphs(doc)):
        text = paragraph.text or ""
        if not text.strip():
            continue
        structure["paragraphs"].append({"locator": locator, "text": text[:1000]})
        tokens = list(token_pattern.finditer(text))
        if tokens:
            for token in tokens:
                token_text = token.group(1)
                token_label = token.group(2) or token.group(3) or ""
                key, confidence = _semantic_for_text(token_label)
                if not key and token_label in SEMANTIC_FIELDS:
                    key, confidence = token_label, 0.99
                mappings.append({
                    "semantic_key": key,
                    "label": SEMANTIC_FIELDS.get(key, {}).get("label", token_label),
                    "locator": locator,
                    "fill_type": "replace_token",
                    "token_text": token_text,
                    "required": bool(key in {"client.name", "case.title"}),
                    "confidence": confidence,
                    "confirmed": False,
                    "sort_order": order,
                })
            continue
        key, confidence = _semantic_for_text(text)
        has_blank = bool(re.search(r"_{3,}|〔\s*〕|（\s*）|:\s*$|：\s*$", text))
        if key and has_blank:
            mappings.append({
                "semantic_key": key,
                "label": SEMANTIC_FIELDS[key]["label"],
                "locator": locator,
                "fill_type": "fill_blank",
                "token_text": "",
                "required": bool(key in {"client.name", "case.title"}),
                "confidence": confidence,
                "confirmed": False,
                "sort_order": order,
            })
    with zipfile.ZipFile(path) as archive:
        raw = b"\n".join(
            archive.read(name) for name in archive.namelist() if name.startswith("word/") and name.endswith(".xml")
        )
    if b"w:txbxContent" in raw:
        warnings.append("模板包含文本框；第一版不会自动填充文本框中的字段")
    if b"w:sdt" in raw:
        warnings.append("模板包含内容控件或复杂域；请重点核对预览，不能稳定映射的位置不会自动填写")
    if any(marker in raw for marker in ("□".encode(), "☐".encode(), "☑".encode())):
        warnings.append("模板包含复选框；只有设置了明确占位符并确认映射的复选框文字才会填充，系统不会自行勾选条款")
    if not mappings:
        warnings.append("未检测到明确占位符或可填写空白，请在字段映射中手动添加")
    return structure, mappings, warnings


def _get_paragraph(doc: Any, locator: dict[str, Any]) -> Any:
    scope = locator.get("scope", "body")
    if scope in {"header", "footer"}:
        section = doc.sections[int(locator.get("section", 0))]
        container = section.header if scope == "header" else section.footer
        if locator.get("kind") == "cell":
            cell = container.tables[int(locator["table"])].rows[int(locator["row"])].cells[int(locator["col"])]
            return cell.paragraphs[int(locator.get("paragraph", 0))]
        return container.paragraphs[int(locator["paragraph"])]
    if locator.get("kind") == "cell":
        cell = doc.tables[int(locator["table"])].rows[int(locator["row"])].cells[int(locator["col"])]
        return cell.paragraphs[int(locator.get("paragraph", 0))]
    return doc.paragraphs[int(locator["paragraph"])]


def _replace_across_runs(paragraph: Any, old: str, new: str) -> bool:
    if not old:
        return False
    replaced = False
    search_from = 0
    while True:
        runs = list(paragraph.runs)
        full = "".join(run.text for run in runs)
        start = full.find(old, search_from)
        if start < 0:
            return replaced
        end = start + len(old)
        offsets: list[tuple[int, int]] = []
        cursor = 0
        for run in runs:
            offsets.append((cursor, cursor + len(run.text)))
            cursor += len(run.text)
        start_index = next(index for index, (_, stop) in enumerate(offsets) if start < stop)
        end_index = next(index for index, (_, stop) in enumerate(offsets) if end <= stop)
        start_run_start = offsets[start_index][0]
        end_run_start = offsets[end_index][0]
        prefix = runs[start_index].text[: start - start_run_start]
        suffix = runs[end_index].text[end - end_run_start :]
        runs[start_index].text = prefix + new + (suffix if start_index == end_index else "")
        for index in range(start_index + 1, end_index):
            runs[index].text = ""
        if end_index != start_index:
            runs[end_index].text = suffix
        replaced = True
        # Do not search inside the replacement text. In particular, replacing
        # an unchecked checkbox "☐" with "☐" must not loop forever.
        search_from = start + len(new)


def _replace_first_across_runs(paragraph: Any, old: str, new: str) -> bool:
    if not old:
        return False
    runs = list(paragraph.runs)
    full = "".join(run.text for run in runs)
    start = full.find(old)
    if start < 0:
        return False
    end = start + len(old)
    offsets: list[tuple[int, int]] = []
    cursor = 0
    for run in runs:
        offsets.append((cursor, cursor + len(run.text)))
        cursor += len(run.text)
    start_index = next(index for index, (_, stop) in enumerate(offsets) if start < stop)
    end_index = next(index for index, (_, stop) in enumerate(offsets) if end <= stop)
    start_run_start = offsets[start_index][0]
    end_run_start = offsets[end_index][0]
    prefix = runs[start_index].text[: start - start_run_start]
    suffix = runs[end_index].text[end - end_run_start :]
    runs[start_index].text = prefix + new + (suffix if start_index == end_index else "")
    for index in range(start_index + 1, end_index):
        runs[index].text = ""
    if end_index != start_index:
        runs[end_index].text = suffix
    return True


def _fill_blank(paragraph: Any, value: str) -> None:
    text = paragraph.text or ""
    match = re.search(r"_{3,}|〔\s*〕|（\s*）", text)
    if match and _replace_across_runs(paragraph, match.group(0), value):
        return
    if paragraph.runs:
        paragraph.runs[-1].text += value
    else:
        paragraph.add_run(value)


def _money(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return "【待填写】"
    if re.fullmatch(r"[\d,.]+", text):
        return f"{text}元"
    return text


def build_fee_clause(profile: dict[str, Any]) -> str:
    plan = str(profile.get("fee_plan") or profile.get("fee_type") or "fixed")
    config = profile.get("fee_config") or {}
    payment = str(
        config.get("payment_terms")
        or profile.get("payment_terms")
        or "本合同签订后3日内支付"
    ).strip()
    base_amount = _money(config.get("base_amount") or profile.get("fee_amount"))
    if plan == "fixed":
        return f"本案律师服务费采用固定收费方式，共计{base_amount}；{payment}。"
    if plan == "staged_fixed":
        stages = "；".join(f"{item['stage']}代理费为{_money(item['amount'])}" for item in _stage_fee_items(config))
        return f"本案按代理阶段固定收费：{stages or '【待填写】'}；{payment}。"
    if plan == "base_risk" and not config.get("risk_method"):
        rate = str(config.get("rate") or "【待填写】").strip().rstrip("%％")
        claim = config.get("claim_amount_wan")
        comparison = f"对方主张金额{claim}万元" if claim else "对方主张金额"
        baseline = config.get("baseline_amount_wan")
        condition = f"，且最终承担金额低于{baseline}万元" if baseline else ""
        payee = config.get("payee_name") or "对方当事人"
        action = config.get("liability_action") or "承担付款责任"
        success = config.get("no_liability_action") or "承担付款责任"
        examples = f"（{config['liability_examples']}）" if config.get("liability_examples") else ""
        success_amount = f"{config['success_amount_wan']}万元" if config.get("success_amount_wan") else "【待填写】"
        return (
            f"基础律师服务费为{base_amount}，{payment}。\n"
            f"如生效裁判确定甲方应向{payee}{action}{condition}，"
            f"按{comparison}与甲方最终承担金额的差额的{rate}%计收风险代理费。\n"
            f"如甲方无需{success}{examples}，风险代理费为{success_amount}。"
        )
    if plan == "recovery_tiered" or (plan == "pure_risk" and not config.get("risk_method")):
        lines = [f"基础律师服务费为{base_amount}，{payment}。"] if plan == "recovery_tiered" else []
        threshold, guarantee_fee = config.get("guarantee_threshold_wan"), config.get("guarantee_fee_wan")
        if threshold and guarantee_fee:
            lines.append(f"实际回款达到{threshold}万元时，风险代理费为{guarantee_fee}万元；"
                         "未达到该金额时，按以下分段标准计收。")
        tiers = _risk_tier_items(config)
        lines.extend(_risk_tier_clause(item).rstrip("；") + "。" for item in tiers)
        if not tiers:
            lines.append("回款风险代理费：【待填写】")
        return "\n".join(lines)

    method = str(config.get("risk_method") or "recovery_rate")
    rate = str(config.get("rate") or "【待填写】").strip().rstrip("%％")
    if method == "reduction_rate":
        risk = (
            f"以对方主张金额与生效裁判或经确认和解方案中委托人最终承担金额之差额"
            f"作为计费基数，按{rate}%计收风险代理费"
        )
    elif method == "success_fixed":
        result = str(config.get("success_condition") or "委托人无需承担付款责任")
        risk = f"如实现“{result}”的约定结果，收取成功代理费{_money(config.get('success_amount'))}"
    elif method == "recovery_tiered":
        risk = "；".join(_legacy_threshold_clauses(config)) or "按双方确认的实际回款分段比例计收风险代理费"
    else:
        risk = f"以委托人实际收回的款项为计费基数，按{rate}%计收风险代理费"
    prefix = {"base_risk": f"基础律师服务费为{base_amount}；",
              "pure_risk": "本案采用纯风险代理方式，不预先收取基础律师服务费；"}.get(plan, "")
    return f"{prefix}{risk}；{payment}。"


def _contract_firm(conn: Any) -> tuple[dict[str, Any], bytes | None]:
    appearance = read_appearance_profile(conn)
    firm = {field: appearance[f"firm_{field}"]
            for field in ("name", "address", "phone", "code", "credit_code", "bank", "account")}
    logo = logo_stream(appearance)
    return {**firm, "has_logo": logo is not None}, logo.getvalue() if logo else None


CONTRACT_CLIENT_FIELDS = {
    "identity_code": "client_identity_code",
    "address": "client_address",
    "email": "client_email",
    "legal_representative": "client_legal_representative",
    "legal_representative_title": "client_legal_representative_title",
    "contact_person": "client_contact_person",
    "phone": "client_phone",
}


def _contract_parties(conn: Any, case_id: int) -> list[dict[str, Any]]:
    return [dict(row) for row in conn.execute(
        """SELECT p.*,c.client_type AS client_type,c.identity_code AS client_identity_code,
                  c.address AS client_address,c.legal_representative AS client_legal_representative,
                  c.phone AS client_phone,c.legal_representative_title AS client_legal_representative_title,
                  c.contact_person AS client_contact_person
           FROM case_manager_parties p
           LEFT JOIN case_manager_clients c ON c.id=p.client_id
           WHERE p.case_id=? ORDER BY p.sort_order,p.id""", (case_id,),
    ).fetchall()]


def _contract_client_fields(party: dict[str, Any], overrides: dict[str, Any], prefix: str) -> dict[str, str]:
    return {
        key: str(overrides.get(f"{prefix}.{key}", party.get(column) or (
            party.get("credit_code") if key == "identity_code" else ""
        )) or "")
        for key, column in CONTRACT_CLIENT_FIELDS.items()
    }


def _contract_client_prefix(party: dict[str, Any]) -> str:
    linked_id = party.get("client_id")
    return f"client.id:{linked_id}" if linked_id else f"client.name:{str(party.get('name') or '').strip()}"


def _contract_clients(parties: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    clients = {}
    for party in parties:
        if party["party_group"] == "client":
            clients.setdefault(_contract_client_prefix(party), party)
    return clients


def contract_context(conn: Any, case_id: int, profile: dict[str, Any] | None = None) -> dict[str, Any]:
    profile = profile or {}
    parties = _contract_parties(conn, case_id)
    values = build_contract_values(conn, case_id, profile, parties=parties)
    clients = _contract_clients(parties)
    overrides = profile.get("custom_values") or {}
    case_numbers = [
        dict(row) for row in conn.execute(
            """SELECT case_no,court,number_type,sort_order
               FROM case_manager_case_numbers
               WHERE case_id=? ORDER BY sort_order,id""",
            (case_id,),
        ).fetchall()
    ]
    lawyers = [
        dict(row) for row in conn.execute(
            "SELECT id,name,phone FROM suohan_lawyers ORDER BY id"
        ).fetchall()
    ]
    stages = [
        dict(row) for row in conn.execute(
            "SELECT id,name FROM suohan_stages ORDER BY id"
        ).fetchall()
    ]
    courts = [
        dict(row) for row in conn.execute(
            "SELECT id,name,province,city FROM suohan_courts ORDER BY id"
        ).fetchall()
    ]
    authority_templates: dict[str, list[str]] = {}
    for row in conn.execute(
        "SELECT entrust_type,authorities_json FROM power_attorney_authority_templates"
    ).fetchall():
        authority_templates[str(row["entrust_type"])] = _loads(row["authorities_json"], [])
    entrust_types = []
    for definition in ENTRUST_TYPE_DEFINITIONS:
        item = dict(definition)
        item["authority_lines"] = authority_templates.get(
            item["id"], list(definition.get("authority_lines") or [])
        )
        item["authorization_ids"] = _authority_ids_from_lines(item["authority_lines"])
        entrust_types.append(item)
    return {
        "case": {
            "title": values["case.title"],
            "type": values["case.type"],
            "stage": values["case.stage"],
            "number": values["case.number"],
            "court": values["case.court"],
            "subject_amount": values["case.subject_amount"],
        },
        "client": {
            "name": values["client.name"],
            "identity_code": values["client.identity_code"],
            "address": values["client.address"],
            "email": values["client.email"],
            "legal_representative": values["client.legal_representative"],
            "legal_representative_title": values["client.legal_representative_title"],
            "contact_person": values["client.contact_person"],
            "phone": values["client.phone"],
            "type": values["client.type"],
        },
        "clients": [
            {
                "id": party["id"], "name": party["name"], "type": party["client_type"] or "",
                "override_prefix": prefix, **_contract_client_fields(party, overrides, prefix),
            }
            for prefix, party in clients.items()
        ] if len(clients) > 1 else [],
        "opponents": {"names": values["opponents.names"]},
        "suggested_entrust_type": values["engagement.entrust_type"],
        "defaults": {
            "firm": _contract_firm(conn)[0],
            "authorizations": [],
            "selected_lawyers": profile.get("lawyers") or [],
            "contract_copies": "3",
        },
        "case_numbers": case_numbers,
        "lawyers": lawyers,
        "stages": stages,
        "courts": courts,
        "entrust_types": entrust_types,
        "authorization_options": AUTHORIZATION_OPTIONS,
        "fee_plans": FEE_PLAN_DEFINITIONS,
        "risk_methods": RISK_METHOD_DEFINITIONS,
    }


def build_contract_values(
    conn: Any, case_id: int, profile: dict[str, Any], *, parties: list[dict[str, Any]] | None = None,
) -> dict[str, str]:
    case = conn.execute("SELECT * FROM case_manager_cases WHERE id=?", (case_id,)).fetchone()
    if not case:
        raise HTTPException(status_code=404, detail="案件不存在")
    if parties is None:
        parties = _contract_parties(conn, case_id)
    numbers = [dict(row) for row in conn.execute(
        "SELECT * FROM case_manager_case_numbers WHERE case_id=? ORDER BY sort_order,id", (case_id,)
    ).fetchall()]
    clients = _contract_clients(parties)
    opponents = [item for item in parties if item.get("party_group") != "client"]
    client = next(iter(clients.values())) if len(clients) == 1 else {}
    stage = str(profile.get("representation_stage") or case["current_stage"] or "")
    populated = [item for item in reversed(numbers) if item.get("case_no") or item.get("court")]
    if stage.strip():
        target = normalize_stage(stage) or stage.strip()
        typed = [item for item in populated if str(item.get("number_type") or "").strip()]
        if typed:
            populated = [item for item in typed if (
                normalize_stage(item["number_type"]) or item["number_type"].strip()
            ) == target]
    number = next((item for item in populated if item.get("case_no")), populated[0] if populated else {})
    firm, _ = _contract_firm(conn)
    lawyers = profile.get("lawyers") or []
    lawyer_names = [str((item.get("name") if isinstance(item, dict) else item) or "").strip() for item in lawyers]
    lawyer_phones = {
        item["name"]: item["phone"] for item in conn.execute("SELECT name,phone FROM suohan_lawyers")
    }
    role_map = {
        "一审": {"原告": "plaintiff", "被告": "defendant"},
        "二审": {"上诉人": "appellant", "被上诉人": "appellee"},
        "仲裁": {"申请人": "arbApplicant", "仲裁申请人": "arbApplicant",
                 "被申请人": "arbRespondent", "仲裁被申请人": "arbRespondent"},
        "执行": {"申请执行人": "execApplicant", "被执行人": "execRespondent"},
        "执行异议": {"申请人": "execObjection", "异议申请人": "execObjection", "执行异议申请人": "execObjection"},
        "破产清算": {"债权人": "bankruptcy"},
    }
    roles = role_map.get(normalize_stage(stage) or stage, {})
    client_roles = {roles.get(str(item.get("role") or "").strip(), "") for item in parties if item["party_group"] == "client"}
    inferred = next(iter(client_roles)) if len(client_roles) == 1 else ""
    entrust_type = str(profile.get("entrust_type", inferred) or "")
    definition = next(
        (item for item in ENTRUST_TYPE_DEFINITIONS if item["id"] == entrust_type), {}
    )
    authority_lines = profile.get("authority_lines")
    if authority_lines is None:
        authority_lines = definition.get("authority_lines") or []
        if entrust_type:
            custom_authority = conn.execute(
                "SELECT authorities_json FROM power_attorney_authority_templates WHERE entrust_type=?", (entrust_type,),
            ).fetchone()
            if custom_authority is not None:
                authority_lines = _loads(custom_authority["authorities_json"], authority_lines)
    authorizations = (
        profile.get("authorizations")
        or _authority_ids_from_lines(authority_lines)
    )
    authorization_labels = [
        item["label"] for item in AUTHORIZATION_OPTIONS if item["id"] in authorizations
    ]
    config = profile.get("fee_config") or {}
    fee_plan = str(profile.get("fee_plan") or "fixed")
    base_amount = (str(config.get("base_amount") or profile.get("fee_amount") or "").strip()
                   if fee_plan in {"fixed", "base_risk", "recovery_tiered"} else "")
    fee_method = config.get("risk_method") if fee_plan in {"base_risk", "pure_risk"} else None
    risk_items = []
    if fee_method == "recovery_tiered":
        risk_items = _legacy_threshold_clauses(config)
    elif fee_plan in {"recovery_tiered", "pure_risk"} and not fee_method:
        risk_items = [_risk_tier_clause(item) for item in _risk_tier_items(config)]
    matter_kind = "matter" if profile.get("matter_kind") == "matter" else "case"
    case_type = str(case["case_type"] or "")
    default_background = f"{case_type}一案" if case_type and matter_kind == "case" else case_type
    overrides = profile.get("custom_values") or {}
    client_fields = _contract_client_fields(client, overrides, "client")
    client_details = []
    for prefix, party in clients.items():
        fields = client_fields if len(clients) == 1 else _contract_client_fields(
            party, overrides, prefix,
        )
        details = [str(party.get("name") or "")]
        for label, key in (
            ("身份证号" if party["client_type"] == "个人" else "证件号码", "identity_code"),
            ("法定代表人", "legal_representative"), ("法定代表人职务", "legal_representative_title"),
            ("送达地址", "address"), ("电子邮箱", "email"), ("联系人", "contact_person"), ("联系电话", "phone"),
        ):
            if fields[key]:
                details.append(f"{label}：{fields[key]}")
        client_details.append("，".join(details))
    values = {
        "case.title": str(case["title"] or ""),
        "case.type": case_type,
        "case.stage": stage,
        "case.number": str(number.get("case_no") or ""),
        "case.court": str(number.get("court") or ""),
        "case.subject_amount": str(profile.get("subject_amount") or ""),
        "client.name": "、".join(item.get("name") or "" for item in clients.values()).strip("、"),
        "client.details": "\n".join(client_details),
        **{f"client.{key}": value for key, value in client_fields.items()},
        "client.multiple": str(len(clients) > 1).lower(),
        "client.type": client.get("client_type") or "",
        "opponents.names": "、".join(item.get("name") or "" for item in opponents).strip("、"),
        "firm.name": str(firm.get("name") or ""),
        "firm.address": str(firm.get("address") or ""),
        "firm.credit_code": str(firm.get("credit_code") or ""),
        "firm.bank": str(firm.get("bank") or ""),
        "firm.account": str(firm.get("account") or ""),
        "firm.phone": str(firm["phone"]),
        "firm.code": str(firm["code"]),
        "firm.logo": "已配置" if firm["has_logo"] else "",
        "engagement.lawyers": "、".join(filter(None, lawyer_names)),
        "engagement.lawyer_phones": "、".join(str(lawyer_phones[name]) for name in lawyer_names if lawyer_phones.get(name)),
        "engagement.scope": str(profile.get("engagement_scope") or ""),
        "engagement.entrust_type": entrust_type,
        "engagement.entrust_role": str(definition.get("label") or ""),
        "engagement.background_matter": str(
            profile.get("background_matter") or default_background
        ),
        "engagement.background_stage": str(
            profile.get("background_stage") or stage
        ),
        "engagement.matter_kind": matter_kind,
        "engagement.matter_label": "事项" if matter_kind == "matter" else "案件",
        "engagement.fee_type": str(profile.get("fee_type") or next(
            (plan["label"] for plan in FEE_PLAN_DEFINITIONS if plan["id"] == fee_plan), "")),
        "engagement.fee_amount": base_amount,
        "engagement.payment_terms": str(config.get("payment_terms") or profile.get("payment_terms") or "本合同签订后3日内支付"),
        "engagement.authorization": "；".join(authorization_labels),
        "engagement.authority_lines": "\n".join(str(item) for item in authority_lines),
        "engagement.authorization_ids": ",".join(str(item) for item in authorizations),
        "engagement.fee_clause": build_fee_clause({**profile, "fee_config": {
            **config, "payee_name": config.get("payee_name") or "、".join(item["name"] for item in opponents if item.get("name")),
        }}),
        "engagement.fee_plan": fee_plan,
        "engagement.fee_base_amount": base_amount,
        "engagement.fee_stage_items": "\n".join(
            f"{item['stage']}：{_money(item['amount'])}" for item in _stage_fee_items(config)
        ) if fee_plan == "staged_fixed" else "",
        "engagement.fee_risk_items": "\n".join(risk_items),
        "engagement.risk_rate": str(config.get("rate") or ""),
        "engagement.fee_config_json": _json(profile.get("fee_config") or {}),
        "engagement.copies": str(profile.get("contract_copies") or "3"),
        "engagement.sign_date": str(profile.get("sign_date") or dt.date.today().isoformat()),
        "contract.current_year": str(dt.date.today().year),
        "contract.cover_month": _chinese_year_month(dt.date.today()),
    }
    for key in SEMANTIC_FIELDS:
        if key.startswith("engagement.authorization."):
            values[key] = str(key.rsplit(".", 1)[1] in authorizations).lower()
        elif key.startswith("engagement.fee_plan."):
            values[key] = str(key.rsplit(".", 1)[1] == fee_plan).lower()
        elif key.startswith("engagement.matter_kind."):
            values[key] = str(key.rsplit(".", 1)[1] == matter_kind).lower()
    for key in ("case.court", "case.number"):
        if key in overrides:
            values[key] = str(overrides[key] or "")
    return values


def _iter_all_paragraphs(doc: Any) -> Iterable[Any]:
    for paragraph in doc.paragraphs:
        yield paragraph
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                yield from cell.paragraphs
    for section in doc.sections:
        yield from section.header.paragraphs
        yield from section.footer.paragraphs


def _fill_known_contract_labels(doc: Any, values: dict[str, str]) -> None:
    replacements = {
        "【委托人】": values.get("client.name", ""),
        "【对方当事人】": values.get("opponents.names", ""),
        "【案由】": values.get("case.type", ""),
        "【法院/仲裁机构】": values.get("case.court", ""),
        "【受理机构】": values.get("case.court", ""),
        "【案号】": values.get("case.number", ""),
        "【代理律师】": values.get("engagement.lawyers", ""),
    }
    label_values = {
        "法定代表人": values.get("client.legal_representative", ""),
        "统一社会信用代码": values.get("client.identity_code", ""),
        "住所": values.get("client.address", ""),
        "争议标的": values.get("case.subject_amount", ""),
    }
    for paragraph in _iter_all_paragraphs(doc):
        for token, value in replacements.items():
            if value:
                _replace_across_runs(paragraph, token, value)
        text = paragraph.text or ""
        direct_labels = (
            ("法定代表人：", values.get("client.legal_representative", "")),
            ("统一社会信用代码：", values.get("client.identity_code", "")),
            ("对方当事人名称或者姓名：", values.get("opponents.names", "")),
            ("案由：", values.get("case.type", "")),
            ("受理机关：", values.get("case.court", "")),
            ("涉及标的：", values.get("case.subject_amount", "")),
        )
        for label, value in direct_labels:
            if value and label in text and not text.split(label, 1)[1].strip():
                if paragraph.runs:
                    paragraph.runs[-1].text += value
                else:
                    paragraph.add_run(value)
                text = paragraph.text or ""
                break
        if values.get("engagement.background_matter") and "甲方因" in text and "根据中华" in text:
            matched = re.search(r"(?<=甲方因).*?(?=，?\s*根据中华)", text)
            if matched:
                _replace_across_runs(
                    paragraph,
                    matched.group(0),
                    f" {values['engagement.background_matter']} ",
                )
                text = paragraph.text or ""
        if values.get("engagement.background_stage") and "聘请乙方" in text and "阶段的委托代理人" in text:
            matched = re.search(r"(?<=作为).*?(?=阶段的委托代理人)", text)
            if matched:
                _replace_across_runs(
                    paragraph,
                    matched.group(0),
                    f" {values['engagement.background_stage']} ",
                )
                text = paragraph.text or ""
        if "在下列" in text and "担任甲方的委托代理人" in text:
            kind = "事项" if values.get("engagement.matter_kind") == "matter" else "案件"
            fixed_clause = f"乙方接受甲方委托，委派律师在下列{kind}中担任甲方的委托代理人："
            _replace_across_runs(
                paragraph,
                text,
                fixed_clause,
            )
            text = paragraph.text or ""
        if values.get("engagement.lawyers") and "作为上述案件" in text and "乙方委派" in text:
            matched = re.search(r"委派\s*.+?\s*律师(?:团队)?作为上述案件", text)
            if matched:
                lawyer_names = [
                    item.strip()
                    for item in values["engagement.lawyers"].split("、")
                    if item.strip()
                ]
                designation = f"{'、'.join(lawyer_names)} 律师"
                _replace_across_runs(
                    paragraph,
                    matched.group(0),
                    f"委派 {designation}作为上述案件",
                )
                text = paragraph.text or ""
        if (
            values.get("client.name")
            and text.strip().startswith("甲方：")
            and "乙方：" in text
        ):
            replaced = re.sub(
                r"甲方：.*?(?=\s+乙方：)",
                f"甲方：{values['client.name']}",
                text,
                count=1,
            )
            if replaced != text:
                _replace_across_runs(paragraph, text, replaced)
                text = paragraph.text or ""
        contract_year = values.get("contract.current_year", str(dt.date.today().year))
        year_match = re.search(r"（\d{4}）[^：:\r\n]{0,20}?律民字第", text)
        if year_match:
            _replace_across_runs(
                paragraph,
                year_match.group(0),
                f"（{contract_year}）{values['firm.code'] + '律民字第' if values.get('firm.code') else year_match.group(0).split('）', 1)[1]}",
            )
            text = paragraph.text or ""
        if re.fullmatch(
            r"[二〇零一二三四五六七八九十]+年[一二三四五六七八九十]+月",
            text.strip(),
        ):
            _replace_across_runs(
                paragraph, text, values.get("contract.cover_month", "")
            )
            text = paragraph.text or ""
        for label, value in label_values.items():
            if value and label in text and re.search(r"_{3,}|〔\s*〕|（\s*）", text):
                _fill_blank(paragraph, value)
                break
    address = values.get("client.address", "").strip()
    email = values.get("client.email", "").strip()
    for index, paragraph in enumerate(doc.paragraphs[:-1]):
        if not (paragraph.text or "").strip().startswith("统一社会信用代码："):
            continue
        target = doc.paragraphs[index + 1]
        if (target.text or "").strip():
            continue
        _set_paragraph_text(
            target,
            f"送达地址：{address}    电子邮箱：{email}",
            style_source=paragraph,
        )
        break


def _apply_authorization_checks(doc: Any, selected: set[str]) -> None:
    for paragraph in _iter_all_paragraphs(doc):
        text = paragraph.text or ""
        for item in AUTHORIZATION_OPTIONS:
            if item.get("keyword", item["label"][:4]) not in text:
                continue
            checked = item["id"] in selected
            marker = "☑" if checked else "☐"
            if not re.sub(r"^[\s□☐☑√×]+", "", text).strip():
                continue
            for old in ("□", "☐", "☑", "√", "×"):
                if old in paragraph.text:
                    _replace_across_runs(paragraph, old, marker)
                    break


def _replace_authority_lines(doc: Any, authority_lines: Iterable[str]) -> bool:
    """Make the contract permission list exactly match the current editor selection."""
    paragraphs = list(doc.paragraphs)
    start = next(
        (
            index for index, paragraph in enumerate(paragraphs)
            if "特别授权" in (paragraph.text or "")
            and "选择项" in (paragraph.text or "")
        ),
        None,
    )
    if start is None:
        return False
    end = next(
        (
            index for index in range(start + 1, len(paragraphs))
            if "第三条" in (paragraphs[index].text or "")
        ),
        None,
    )
    if end is None:
        return False
    destinations = list(paragraphs[start + 1:end])
    if not destinations:
        return False
    lines = [
        re.sub(r"^[\s□☐☑√×]+", "", str(line or "")).strip()
        for line in authority_lines
    ]
    lines = [line for line in lines if line]
    while len(destinations) < len(lines):
        destinations.append(_clone_paragraph_after(destinations[-1]))
    for index, line in enumerate(lines):
        _set_paragraph_text(destinations[index], f"☑{line}")
    for paragraph in destinations[len(lines):]:
        _remove_paragraph(paragraph)
    return True


def _replace_fee_blanks(paragraph: Any, replacements: Iterable[Any]) -> None:
    for value in replacements:
        text = paragraph.text or ""
        matched = re.search(r"【\s*】", text)
        if not matched:
            return
        value_text = str(value or "").strip()
        if value_text:
            _replace_first_across_runs(paragraph, matched.group(0), value_text)


def _set_paragraph_text(paragraph: Any, text: str, style_source: Any | None = None) -> None:
    original = paragraph.text or ""
    if original:
        _replace_across_runs(paragraph, original, text)
    else:
        source = style_source or paragraph
        source_run = next((run for run in source.runs if run.text), None)
        run = paragraph.add_run(text)
        if source_run is not None and source_run._r.rPr is not None:
            if run._r.rPr is not None:
                run._r.remove(run._r.rPr)
            run._r.insert(0, deepcopy(source_run._r.rPr))


def _clone_paragraph_after(paragraph: Any) -> Any:
    from docx.text.paragraph import Paragraph

    element = deepcopy(paragraph._element)
    paragraph._element.addnext(element)
    return Paragraph(element, paragraph._parent)


def _remove_paragraph(paragraph: Any) -> None:
    element = paragraph._element
    parent = element.getparent()
    if parent is not None:
        parent.remove(element)


def _strip_fee_brackets(paragraph: Any) -> None:
    text = paragraph.text or ""
    for matched in list(re.finditer(r"【([^【】]*)】", text))[::-1]:
        _replace_across_runs(paragraph, matched.group(0), matched.group(1).strip())
    text = paragraph.text or ""
    matched = re.match(r"方案\s*[A-DＡ-Ｄ]\s*[.．、]?\s*", text)
    if matched:
        _replace_first_across_runs(paragraph, matched.group(0), "")


def _replace_fee_section(doc: Any, values: dict[str, str]) -> None:
    paragraphs = list(doc.paragraphs)
    markers = {}
    for label in ("方案A", "方案B", "方案C", "方案D"):
        markers[label] = next(
            (
                index for index, paragraph in enumerate(paragraphs)
                if label in (paragraph.text or "")
            ),
            None,
        )
    if any(markers[label] is None for label in markers):
        return
    end = next(
        (
            index for index in range(markers["方案A"] + 1, len(paragraphs))
            if "收款账号" in (paragraphs[index].text or "")
            or "收款账户" in (paragraphs[index].text or "")
        ),
        None,
    )
    if end is None:
        return
    plan = values.get("engagement.fee_plan") or "fixed"
    selected_label = {
        "fixed": "方案A",
        "staged_fixed": "方案B",
        "base_risk": "方案C",
        "recovery_tiered": "方案D",
        "pure_risk": "方案D",
    }.get(plan, "方案A")
    ordered = ["方案A", "方案B", "方案C", "方案D"]
    selected_start = markers[selected_label]
    marker_position = ordered.index(selected_label)
    selected_end = (
        markers[ordered[marker_position + 1]]
        if marker_position + 1 < len(ordered)
        else end
    )
    selected_paragraphs = paragraphs[selected_start:selected_end]
    try:
        config = json.loads(values.get("engagement.fee_config_json") or "{}")
    except json.JSONDecodeError:
        config = {}

    if selected_label == "方案A":
        _replace_fee_blanks(
            selected_paragraphs[0],
            (
                _amount_yuan(config.get("base_amount")),
                _amount_upper_yuan(config.get("base_amount")),
            ),
        )
    elif selected_label == "方案B":
        stage_fees = _stage_fee_items(config)
        destinations = list(selected_paragraphs[1:3])
        while len(destinations) < len(stage_fees):
            destinations.append(_clone_paragraph_after(destinations[-1]))
        for index, item in enumerate(stage_fees):
            stage = item["stage"]
            amount = item["amount"]
            if index == 0:
                payment = "甲方应于本合同签订之日起三日内向乙方一次性支付"
            elif "二审" in stage:
                payment = "甲方应在收到二审法院开庭传票之日起三日内向乙方一次性支付"
            else:
                payment = f"甲方应在进入{stage}阶段之日起三日内向乙方一次性支付"
            _set_paragraph_text(
                destinations[index],
                f"{stage}代理费人民币 {_amount_yuan(amount)} 元"
                f"（大写人民币 {_amount_upper_wan(amount)} 万元整），{payment}"
                f"{'。' if index == len(stage_fees) - 1 else '；'}",
            )
        for paragraph in destinations[len(stage_fees):]:
            _remove_paragraph(paragraph)
    elif selected_label == "方案C":
        _replace_fee_blanks(
            selected_paragraphs[1],
            (
                _amount_yuan(config.get("base_amount")),
                _amount_upper_wan(config.get("base_amount")),
            ),
        )
        _replace_fee_blanks(
            selected_paragraphs[3],
            (
                config.get("liability_action"),
                config.get("payee_name") or values.get("opponents.names"),
                config.get("claim_amount_wan"),
                config.get("claim_amount_wan"),
                config.get("baseline_amount_wan"),
                str(config.get("rate") or "").rstrip("%"),
            ),
        )
        _replace_fee_blanks(
            selected_paragraphs[4],
            (
                config.get("no_liability_action"),
                config.get("liability_examples"),
                config.get("success_amount_wan"),
            ),
        )
    else:
        _replace_fee_blanks(
            selected_paragraphs[1],
            (
                _amount_yuan(config.get("base_amount")),
                _amount_upper_wan(config.get("base_amount")),
            ),
        )
        guarantee = selected_paragraphs[2]
        if config.get("guarantee_threshold_wan") and config.get("guarantee_fee_wan"):
            _replace_fee_blanks(
                guarantee,
                (
                    config.get("guarantee_threshold_wan"),
                    config.get("guarantee_fee_wan"),
                    config.get("guarantee_threshold_wan"),
                ),
            )
        else:
            _remove_paragraph(guarantee)
        tiers = _risk_tier_items(config)
        destinations = list(selected_paragraphs[3:7])
        while len(destinations) < len(tiers):
            destinations.append(_clone_paragraph_after(destinations[-1]))
        for index, item in enumerate(tiers):
            clause = _risk_tier_clause(item)
            if index == len(tiers) - 1:
                clause = clause[:-1] + "。"
            _set_paragraph_text(destinations[index], clause)
        for paragraph in destinations[len(tiers):]:
            _remove_paragraph(paragraph)

    for paragraph in selected_paragraphs:
        if paragraph._element.getparent() is not None:
            _strip_fee_brackets(paragraph)
    for index, paragraph in enumerate(paragraphs):
        if markers["方案A"] <= index < end and not (
            selected_start <= index < selected_end
        ):
            _remove_paragraph(paragraph)


def _adjust_cover_floating_box(doc: Any) -> None:
    """Keep the template artwork while leaving room for the cover month."""
    for shape in doc._element.xpath(".//*[local-name()='shape']"):
        style = str(shape.get("style") or "")
        if "position:absolute" not in style or "z-index:" not in style:
            continue
        style = re.sub(r"z-index:\s*-?\d+", "z-index:251659264", style)
        # The uploaded cover's law-firm introduction box extends over the date
        # paragraph in WPS/QuickLook. Its text needs less height than the legacy box.
        style = re.sub(r"height:\s*230(?:\.75)?pt", "height:180pt", style)
        shape.set("style", style)
    for element in doc._element.xpath(
        ".//*[local-name()='extent' or local-name()='ext']"
    ):
        if element.get("cy") == "2930525":
            element.set("cy", "2286000")


def _append_word_field(paragraph: Any, instruction: str, cached: str = "1") -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    begin_run = OxmlElement("w:r")
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    begin_run.append(begin)
    paragraph._p.append(begin_run)

    instr_run = OxmlElement("w:r")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = f" {instruction} \\* MERGEFORMAT "
    instr_run.append(instr)
    paragraph._p.append(instr_run)

    separate_run = OxmlElement("w:r")
    separate = OxmlElement("w:fldChar")
    separate.set(qn("w:fldCharType"), "separate")
    separate_run.append(separate)
    paragraph._p.append(separate_run)

    value_run = OxmlElement("w:r")
    value_text = OxmlElement("w:t")
    value_text.text = cached
    value_run.append(value_text)
    paragraph._p.append(value_run)

    end_run = OxmlElement("w:r")
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    end_run.append(end)
    paragraph._p.append(end_run)


def _ensure_dynamic_page_fields(doc: Any) -> None:
    """Replace the template's fixed '共11页' footer with PAGE/NUMPAGES fields."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.text.paragraph import Paragraph

    footer_roots: list[Any] = []
    seen: set[int] = set()
    for section in doc.sections:
        for footer in (section.footer, section.first_page_footer, section.even_page_footer):
            root = footer._element
            if id(root) not in seen:
                seen.add(id(root))
                footer_roots.append(root)
    for root in footer_roots:
        for paragraph_element in root.xpath(".//*[local-name()='p']"):
            text = "".join(paragraph_element.xpath(".//*[local-name()='t']/text()"))
            if "页 共" not in text or "页" not in text:
                continue
            paragraph = Paragraph(paragraph_element, paragraph_element.getparent())
            for child in list(paragraph_element):
                if child.tag != qn("w:pPr"):
                    paragraph_element.remove(child)
            paragraph.add_run("第 ")
            _append_word_field(paragraph, "PAGE")
            paragraph.add_run(" 页 共 ")
            _append_word_field(paragraph, "NUMPAGES")
            paragraph.add_run(" 页")
    settings = doc.settings._element
    update_fields = settings.find(qn("w:updateFields"))
    if update_fields is None:
        update_fields = OxmlElement("w:updateFields")
        settings.append(update_fields)
    update_fields.set(qn("w:val"), "true")


def fill_contract_docx(
    template_path: Path,
    mappings: list[dict[str, Any]],
    values: dict[str, str],
) -> tuple[bytes, list[str]]:
    from docx import Document

    doc = Document(str(template_path))
    missing: list[str] = []
    for mapping in mappings:
        key = mapping.get("semantic_key") or ""
        value = values.get(key, "")
        if mapping.get("required") and not value:
            missing.append(mapping.get("label") or key)
        if not value:
            continue
        paragraph = _get_paragraph(doc, mapping.get("locator") or {})
        if mapping.get("fill_type") == "replace_token":
            _replace_across_runs(paragraph, mapping.get("token_text") or "", value)
        else:
            _fill_blank(paragraph, value)
    _fill_known_contract_labels(doc, values)
    authority_lines = [
        line for line in values.get("engagement.authority_lines", "").splitlines()
        if line.strip()
    ]
    if not authority_lines or not _replace_authority_lines(doc, authority_lines):
        _apply_authorization_checks(
            doc, set(filter(None, values.get("engagement.authorization_ids", "").split(",")))
        )
    _replace_fee_section(doc, values)
    _adjust_cover_floating_box(doc)
    _ensure_dynamic_page_fields(doc)
    output = BytesIO()
    doc.save(output)
    return output.getvalue(), list(dict.fromkeys(missing))


def validate_contract_profile(
    values: dict[str, str], profile: dict[str, Any], *, mapped_fields: AbstractSet[str] | None = None,
) -> list[str]:
    missing: list[str] = []
    required_values = (
        ("委托人", values.get("client.name")),
        ("代理律师", values.get("engagement.lawyers")),
        ("代理阶段", values.get("case.stage")),
        ("代理权限", values.get("engagement.authority_lines") or values.get("engagement.authorization")),
    )
    if mapped_fields is None:
        missing.extend(label for label, value in required_values if not str(value or "").strip())
    plan = str(profile.get("fee_plan") or "fixed")
    config = profile.get("fee_config") or {}
    whole_fee = mapped_fields is None or "engagement.fee_clause" in mapped_fields
    mapped_fields = mapped_fields or set()

    def valid_rate(value: Any) -> bool:
        normalized = str(value if value is not None else "").strip().rstrip("%％")
        return bool(re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", normalized) and Decimal(normalized) <= 100)

    if whole_fee and plan in {"fixed", "base_risk", "recovery_tiered"} and not values.get("engagement.fee_base_amount"):
        missing.append("固定律师费" if plan == "fixed" else "基础律师费")

    if plan == "staged_fixed" and (whole_fee or "engagement.fee_stage_items" in mapped_fields):
        if whole_fee and not _stage_fee_items(config):
            missing.append("至少一个代理阶段及对应律师费")
        for item in config.get("stage_fees") or []:
            stage = str(item.get("stage") or item.get("name") or "").strip()
            if stage and not str(item.get("amount") or "").strip():
                missing.append(f"{stage}阶段律师费")

    method = config.get("risk_method") if plan in {"base_risk", "pure_risk"} else None
    if method == "recovery_tiered" and (whole_fee or "engagement.fee_risk_items" in mapped_fields):
        tiers = config.get("tiers") or []
        if (whole_fee and not tiers) or any(not str(tier.get("threshold") or "").strip()
                                           or not valid_rate(tier.get("rate")) for tier in tiers):
            missing.append("历史回款收费方案的分段金额或费率")
    elif method and whole_fee:
        if method == "success_fixed":
            if not str(config.get("success_amount") or "").strip():
                missing.append("成功代理费")
        elif not valid_rate(config.get("rate")):
            missing.append("风险代理费比例（0–100%）")

    if plan == "base_risk" and not method and whole_fee:
        if not valid_rate(config.get("rate")):
            missing.append("风险代理费比例（0–100%）")
        if not str(config.get("success_amount_wan") or "").strip():
            missing.append("无需承担付款责任时的风险代理费")
    if "engagement.risk_rate" in mapped_fields and config.get("rate") and not valid_rate(config.get("rate")):
        missing.append("风险代理费比例（0–100%）")

    if plan in {"recovery_tiered", "pure_risk"} and not method and (whole_fee or "engagement.fee_risk_items" in mapped_fields):
        tiers = _risk_tier_items(config)
        if whole_fee and not tiers:
            missing.append("至少一档回款风险费率")
        if whole_fee and bool(config.get("guarantee_threshold_wan")) != bool(config.get("guarantee_fee_wan")):
            missing.append("同时填写回款判断线及对应固定风险费")
        intervals = []
        for index, tier in enumerate(config.get("tiers") or tiers, 1):
            if not valid_rate(tier.get("rate")):
                missing.append(f"第{index}档回款费率（0–100%）")
            lower, upper = (str(tier.get(key) or "").strip() for key in ("lower", "upper"))
            if any(value and not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value) for value in (lower, upper)):
                missing.append(f"第{index}档回款金额区间（以万元填写数字）")
                continue
            lower_value, upper_value = Decimal(lower or "0"), Decimal(upper or "Infinity")
            if lower_value >= upper_value:
                missing.append(f"第{index}档回款金额上限须大于下限")
            else:
                intervals.append((lower_value, upper_value))
        intervals.sort()
        if any(previous[1] > current[0] for previous, current in zip(intervals, intervals[1:])):
            missing.append("回款费率档位区间重叠")
    return missing


def _contract_profile_fingerprint(case_id: int, template_id: int, profile: dict[str, Any]) -> str:
    relevant_keys = (
        "lawyers", "entrust_type", "representation_stage",
        "engagement_scope", "background_matter", "background_stage", "matter_kind",
        "fee_type", "fee_amount", "payment_terms",
        "contract_copies", "sign_date", "custom_values", "fee_plan",
        "fee_config", "authorizations", "authority_lines", "subject_amount",
    )
    payload = {
        "case_id": int(case_id),
        "template_id": int(template_id),
        "profile": {key: profile.get(key) for key in relevant_keys},
    }
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _render_contract_pdf(docx_path: Path) -> Path:
    candidate = os.environ.get("LEGAL_KB_SOFFICE") or shutil.which("soffice")
    if not candidate and sys.platform == "darwin":
        installed = Path("/Applications/LibreOffice.app/Contents/MacOS/soffice")
        if installed.is_file():
            candidate = str(installed)
    if not candidate:
        raise OSError("未找到合同预览转换组件")
    with tempfile.TemporaryDirectory(prefix="stella-contract-") as render_dir:
        temporary = Path(render_dir)
        environment = os.environ.copy()
        if sys.platform == "darwin":
            from xml.sax.saxutils import escape

            font_config = temporary / "fonts.conf"
            font_config.write_text(
                '<?xml version="1.0"?><!DOCTYPE fontconfig SYSTEM "fonts.dtd">'
                '<fontconfig><dir>/System/Library/Fonts</dir><dir>/Library/Fonts</dir>'
                f'<dir>{escape(str(Path.home() / "Library" / "Fonts"))}</dir>'
                f'<cachedir>{escape(str(temporary / "font-cache"))}</cachedir></fontconfig>',
                encoding="utf-8",
            )
            environment["FONTCONFIG_FILE"] = str(font_config)
        result = run_desktop(
            [
                candidate, f"-env:UserInstallation={(temporary / 'profile').as_uri()}",
                "--headless", "--convert-to", "pdf", "--outdir", str(temporary),
                str(docx_path.resolve()),
            ],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=14, check=False, env=environment,
        )
        rendered = temporary / docx_path.with_suffix(".pdf").name
        if result.returncode or not rendered.is_file():
            raise OSError("Word 转换组件未能生成 PDF")
        pdf_path = docx_path.with_suffix(".pdf")
        shutil.copyfile(rendered, pdf_path)
    return pdf_path


def _render_contract_exact_html(docx_path: Path, anchors: dict[str, str] | None = None) -> Path:
    """Render the generated DOCX page-for-page, then add non-destructive focus overlays."""
    import fitz

    pdf_path = _render_contract_pdf(docx_path)
    html_path = docx_path.with_suffix(".html")
    pages: list[str] = []
    scale = 1.65
    matrix = fitz.Matrix(scale, scale)
    with fitz.open(pdf_path) as document:
        lines = [
            (page_index, line["bbox"], "".join(span["text"] for span in line["spans"]))
            for page_index, page in enumerate(document)
            for block in page.get_text("dict", flags=fitz.TEXTFLAGS_TEXT)["blocks"]
            for line in block.get("lines", [])
        ]
        locations: dict[int, list[tuple[str, Any]]] = {}
        for section, index in contract_preview_anchors((text for _, _, text in lines), anchors or {}).items():
            page_index, box, _ = lines[index]
            locations.setdefault(page_index, []).append((section, fitz.Rect(box)))
        for page_index, page in enumerate(document):
            pixmap = page.get_pixmap(matrix=matrix, alpha=False)
            encoded = base64.b64encode(pixmap.tobytes("png")).decode("ascii")
            overlays: list[str] = []
            for section, rect in locations.get(page_index, []):
                left = max(0.0, rect.x0 / page.rect.width * 100)
                top = max(0.0, rect.y0 / page.rect.height * 100)
                width = min(100.0 - left, max(14.0, rect.width / page.rect.width * 100))
                height = max(2.2, rect.height / page.rect.height * 100)
                overlays.append(
                    f'<div class="contract-focus-target" data-contract-section="{section}" '
                    f'style="left:{left:.4f}%;top:{top:.4f}%;width:{width:.4f}%;height:{height:.4f}%"></div>'
                )
            pages.append(
                '<section class="contract-rendered-page">'
                f'<img alt="合同第{page_index + 1}页" width="{pixmap.width}" height="{pixmap.height}" '
                f'src="data:image/png;base64,{encoded}">'
                f'{"".join(overlays)}</section>'
            )
    content = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<style>
html,body{{margin:0;background:#e8ebf0;scroll-behavior:auto}}
body{{padding:14px 0 38px}}
.contract-rendered-page{{position:relative;width:min(94vw,794px);margin:0 auto 18px;
  background:#fff;box-shadow:0 3px 18px rgba(15,23,42,.18);line-height:0}}
.contract-rendered-page img{{display:block;width:100%;height:auto}}
.contract-focus-target{{position:absolute;z-index:3;pointer-events:none;border-radius:3px;
  opacity:0;transition:opacity .15s ease,background-color .15s ease}}
.contract-focus-target.contract-focus{{opacity:1;background:rgba(255,225,64,.42);
  outline:3px solid rgba(190,122,18,.42);outline-offset:2px}}
</style></head><body>{"".join(pages)}
<script>
function focusSection(name){{
  document.querySelectorAll('.contract-focus').forEach(node=>node.classList.remove('contract-focus'));
  const target=document.querySelector(`[data-contract-section="${{name}}"]`);
  if(!target)return;
  target.classList.add('contract-focus');
  const top=target.getBoundingClientRect().top+window.scrollY
    -Math.max(18,(window.innerHeight-target.offsetHeight)/2);
  window.scrollTo({{top:Math.max(0,top),behavior:'auto'}});
}}
addEventListener('DOMContentLoaded',()=>parent.postMessage({{type:'contract-preview-ready'}},'*'));
addEventListener('message',event=>{{
  if(event.source===parent&&event.origin===location.origin&&event.data?.type==='contract-focus'
     &&typeof event.data.section==='string'&&/^[a-z-]+$/.test(event.data.section))
    focusSection(event.data.section);
}});
</script></body></html>"""
    html_path.write_text(content, encoding="utf-8")
    return html_path


def _render_contract_html(docx_path: Path, anchors: dict[str, str] | None = None) -> str:
    try:
        _render_contract_exact_html(docx_path, anchors)
        return "exact"
    except (OSError, RuntimeError, ImportError, subprocess.TimeoutExpired):
        _LOG.info("Word pagination unavailable, showing the document reading preview", exc_info=True)
        docx_path.with_suffix(".pdf").unlink(missing_ok=True)
        render_reading_preview(docx_path, anchors=anchors)
        return "approximate"


def register_case_automation_routes(
    app: Any,
    get_db: Callable[[], Any],
    *,
    add_audit_log: Callable[..., Any] | None = None,
) -> None:
    ensure_case_automation_schema(get_db)
    # Registering routes must not wait for every mounted/offline case volume.
    binding_verification = {"task": None}
    async def verify_bindings():
        await asyncio.sleep(2)
        with get_db() as conn:
            ids = [int(row[0]) for row in conn.execute("SELECT case_id FROM case_manager_folder_bindings")]
        for case_id in ids:
            try:
                await asyncio.get_running_loop().run_in_executor(None, get_folder_binding, get_db, case_id)
            except Exception:
                pass  # First access retries and reports the actual binding error.
            await asyncio.sleep(0)
    @app.on_event("startup")
    async def start_binding_verification():
        if os.environ.get('CASE_BINDING_VERIFICATION_DISABLED') != '1':
            binding_verification['task'] = asyncio.create_task(verify_bindings())
    @app.on_event("shutdown")
    async def stop_binding_verification():
        task = binding_verification['task']
        if task is not None:
            task.cancel()
    TEMPLATE_DIR.mkdir(parents=True, exist_ok=True)
    PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
    with get_db() as conn:
        stamp = _now()
        conn.execute(
            """INSERT OR IGNORE INTO contract_templates
               (id,name,original_filename,stored_path,sha256,version,active,analysis_status,created_at,updated_at)
               VALUES (?,?,?,'','stella-builtin-word',?,1,'ready',?,?)""",
            (BUILTIN_CONTRACT["id"], BUILTIN_CONTRACT["name"], "Stella 委托代理合同.docx",
             BUILTIN_CONTRACT["version"], stamp, stamp),
        )
        conn.commit()

    @app.get("/api/case-manager/folder-names")
    def read_folder_names(request: Request):
        require_local_request(request)
        with case_folder_lock, get_db() as conn:
            names = _folder_names(conn)
            rows = conn.execute(
                """SELECT b.subdirs_json, EXISTS(SELECT 1 FROM case_manager_folder_path_changes p
                    WHERE p.root_path=b.real_path AND p.completed_at IS NULL)
                   FROM case_manager_folder_bindings b""",
            )
            pending = sum(bool(row[1]) or _applied_folder_names(row[0]) != names for row in rows)
        return {**_folder_settings_payload(names), "pending_count": pending}

    @app.put("/api/case-manager/folder-names")
    def update_folder_names(request: Request, body: Dict[str, Any]):
        require_local_request(request)
        return save_case_folder_names(get_db, body.get("names"))

    @app.get("/api/case-manager/cases/{case_id}/folder-binding")
    def read_folder_binding(case_id: int):
        return get_folder_binding(get_db, case_id)

    def apply_folder_recovery(case_id: int, body: dict[str, Any]):
        with case_folder_lock:
            binding = get_folder_binding(get_db, case_id)
            if not binding.get('bound') or binding.get('available') or binding.get('real_path') != body.get('old_path'):
                raise HTTPException(status_code=409, detail='原绑定已变化，请重新检查')
            candidates = find_candidates(binding)['candidates']
            candidate = next((entry for entry in candidates if entry['path'] == body.get('path')
                              and entry['device_id'] == str(body.get('device_id', ''))
                              and entry['inode'] == str(body.get('inode', ''))), None)
            if not candidate or not recover_binding(get_db, binding, candidate, automatic=False):
                raise HTTPException(status_code=409, detail='候选文件夹或原绑定已变化，请重新检查')
            return get_folder_binding(get_db, case_id)

    @app.post("/api/case-manager/cases/{case_id}/folder-binding/recover")
    async def confirm_folder_recovery(case_id: int, request: Request):
        body = await request.json()
        return await asyncio.get_running_loop().run_in_executor(None, apply_folder_recovery, case_id, body)

    @app.post("/api/case-manager/cases/{case_id}/folder-binding/recovery-notice")
    async def take_folder_recovery_notice(case_id: int, request: Request):
        body = await request.json()
        notice = consume_notice(get_db, case_id, str(body.get('token') or ''))
        return {'notice': notice}

    def require_series_child_binding(case_id: int, unbound_detail: str):
        """Validate a series child and return its row plus the parent binding."""
        with get_db() as conn:
            case_row = conn.execute(
                """SELECT c.id,c.title,c.case_kind,c.parent_series_id,p.title AS parent_title
                   FROM case_manager_cases c LEFT JOIN case_manager_cases p ON p.id=c.parent_series_id
                   WHERE c.id=?""",
                (case_id,),
            ).fetchone()
        if not case_row:
            raise HTTPException(status_code=404, detail="案件不存在")
        if case_row["case_kind"] != "series_child" or not int(case_row["parent_series_id"] or 0):
            raise HTTPException(
                status_code=400,
                detail="只有系列案件下的子案才能在系列文件夹内创建或选择文件夹",
            )
        try:
            parent_binding = get_folder_binding(get_db, int(case_row["parent_series_id"]), required=True)
        except HTTPException as exc:
            raise HTTPException(status_code=exc.status_code, detail=unbound_detail) from exc
        if not parent_binding.get("available"):
            raise HTTPException(status_code=409, detail=unbound_detail)
        return case_row, parent_binding

    def reserved_case_output_names(binding: dict[str, Any]) -> set[str]:
        return {_folder_name_key(name) for name in (
            *binding["subdirs"].values(), *get_case_folder_names(get_db).values(),
            *LEGACY_COURT_DOCUMENT_SUBDIRS, LEGACY_CASE_ARCHIVE_SUBDIR,
            *case_work_product_names(binding["subdirs"]["ai_answer"]),
        )}

    @app.put("/api/case-manager/cases/{case_id}/folder-binding")
    async def save_folder_binding(case_id: int, request: Request):
        body = await request.json()
        with case_folder_lock:
            with get_db() as conn:
                if not _case_exists(conn, case_id):
                    raise HTTPException(status_code=404, detail="案件不存在")
            real, stat = validate_case_folder(str(body.get("folder_path") or ""))
            bind_case_folder(get_db, case_id, str(body.get("folder_path") or real), real, stat)
            return get_folder_binding(get_db, case_id)

    @app.post("/api/case-manager/cases/{case_id}/folder-binding/create-in-series")
    async def create_series_child_folder_binding(case_id: int, request: Request):
        """Create a subfolder named after the child inside the series folder and bind it.

        Lets every sub-case of a series case keep its own delivery archive without
        asking the user to pick the same parent tree again in the folder dialog.
        """
        body = await request.json()
        with case_folder_lock:
            case_row, parent_binding = require_series_child_binding(
                case_id, "请先为系列案件绑定可用的本地文件夹，再为子案创建文件夹"
            )
            name = (
                safe_subfolder_name(str(body.get("name") or ""))
                or series_child_folder_name(case_row["parent_title"], case_row["title"])
                or f"子案-{case_id}"
            )
            root = Path(parent_binding["real_path"])
            directory = _unique_destination(root, name, reserved=reserved_case_output_names(parent_binding))
            try:
                directory.mkdir(parents=True)
            except OSError as exc:
                raise HTTPException(status_code=500, detail=f"创建子案文件夹失败：{exc}") from exc
            real = directory.resolve()
            bind_case_folder(get_db, case_id, str(directory), real, real.stat())
            return get_folder_binding(get_db, case_id)

    @app.get("/api/case-manager/cases/{case_id}/folder-binding/series-options")
    def series_folder_options(case_id: int):
        """List existing first-level folders inside the series parent's folder."""
        with get_db() as conn:
            case_row = conn.execute(
                "SELECT case_kind,parent_series_id FROM case_manager_cases WHERE id=?",
                (case_id,),
            ).fetchone()
        if not case_row:
            raise HTTPException(status_code=404, detail="案件不存在")
        if case_row["case_kind"] != "series_child" or not int(case_row["parent_series_id"] or 0):
            raise HTTPException(status_code=400, detail="只有系列案件下的子案可以查看系列文件夹")
        parent = get_folder_binding(get_db, int(case_row["parent_series_id"]), required=False)
        if not (parent.get("bound") and parent.get("available")):
            return {"bound": False, "real_path": "", "folders": []}
        root = Path(parent["real_path"])
        reserved = reserved_case_output_names(parent)
        folders: list[dict[str, str]] = []
        try:
            for entry in sorted(root.iterdir()):
                if _folder_name_key(entry.name) in reserved or entry.name.startswith("."):
                    continue
                # Only real directories; symlinks could point outside the series folder.
                if not entry.is_dir() or entry.is_symlink():
                    continue
                folders.append({"name": entry.name, "path": str(entry)})
        except OSError:
            folders = []
        return {"bound": True, "real_path": str(root), "folders": folders[:200]}

    @app.post("/api/case-manager/cases/{case_id}/folder-binding/bind-in-series")
    async def bind_existing_series_folder(case_id: int, request: Request):
        """Bind one of the existing folders inside the series folder to this child."""
        body = await request.json()
        with case_folder_lock:
            case_row, parent_binding = require_series_child_binding(
                case_id, "请先为系列案件绑定可用的本地文件夹，再为子案选择文件夹"
            )
            name = safe_subfolder_name(str(body.get("name") or ""))
            if not name:
                raise HTTPException(status_code=400, detail="请选择总文件夹内的文件夹")
            if _folder_name_key(name) in reserved_case_output_names(parent_binding):
                raise HTTPException(status_code=409, detail="此文件夹用于保存系列案件材料，请选择子案文件夹")
            root = Path(parent_binding["real_path"])
            target = root / name
            if not target.is_dir() or target.is_symlink():
                raise HTTPException(status_code=404, detail="总文件夹内找不到该子文件夹")
            real = target.resolve()
            bind_case_folder(get_db, case_id, str(target), real, real.stat())
            return get_folder_binding(get_db, case_id)

    @app.delete("/api/case-manager/cases/{case_id}/folder-binding")
    def delete_folder_binding(case_id: int):
        with case_folder_lock, get_db() as conn:
            cur = conn.execute("DELETE FROM case_manager_folder_bindings WHERE case_id=?", (case_id,))
            conn.execute("DELETE FROM case_manager_folder_recovery_notices WHERE case_id=?", (case_id,))
            try:
                conn.execute("DELETE FROM case_manager_local_file_index WHERE case_id=?", (case_id,))
            except sqlite3.OperationalError:
                pass
            conn.commit()
        return {"ok": True, "deleted": bool(cur.rowcount)}

    @app.post("/api/case-manager/cases/{case_id}/folder-binding/select")
    def select_folder_binding(case_id: int):
        with get_db() as conn:
            if not _case_exists(conn, case_id):
                raise HTTPException(status_code=404, detail="案件不存在")
        if not has_picker():
            raise HTTPException(status_code=501, detail="当前系统不支持系统文件夹选择器，请手动粘贴路径")
        script = 'POSIX path of (choose folder with prompt "选择案件文件夹")'
        result = run_desktop(
            ["osascript", "-e", script], text=True, capture_output=True, timeout=120
        )
        if result.returncode != 0:
            if "-128" in result.stderr:
                return {"ok": False, "cancelled": True}
            raise HTTPException(status_code=500, detail=result.stderr.strip() or "选择文件夹失败")
        return {"ok": True, "folder_path": result.stdout.strip().rstrip("/")}

    @app.post("/api/case-manager/cases/{case_id}/folder-binding/open")
    def open_folder_binding(case_id: int):
        binding = get_folder_binding(get_db, case_id, required=True)
        if not has_opener():
            raise HTTPException(status_code=501, detail="当前系统不支持打开本地文件夹")
        try:
            run_desktop(["open", binding["real_path"]], check=True)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail="没有权限打开案件文件夹，请检查文件夹的访问权限。") from exc
        except (OSError, subprocess.SubprocessError) as exc:
            detail = "无法打开案件文件夹，请确认文件夹仍在原位置。"
            path = binding["real_path"]
            if path.startswith("\\\\") and (not path.startswith("\\\\?\\") or path[:8].upper() == "\\\\?\\UNC\\"):
                detail = "无法打开案件文件夹，请检查共享文件夹是否已连接，再试一次。"
            raise HTTPException(status_code=409, detail=detail) from exc
        return {"ok": True}

    @app.get("/api/case-manager/cases/{case_id}/files")
    def list_case_files(case_id: int):
        get_folder_binding(get_db, case_id)
        with get_db() as conn:
            rows = conn.execute(
                "SELECT * FROM case_manager_files WHERE case_id=? ORDER BY datetime(created_at) DESC,id DESC",
                (case_id,),
            ).fetchall()
        items = []
        for row in rows:
            item = dict(row)
            item["metadata"] = _loads(item.pop("metadata_json", "{}"), {})
            item["exists"] = Path(item["absolute_path"]).is_file()
            items.append(item)
        return {"items": items}

    def _template_metadata(template: Any) -> dict[str, Any]:
        return {key: template[key] for key in ("id", "name", "original_filename", "version",
                                               "active", "analysis_status", "updated_at") if key in template.keys()}

    def _template_row(conn: Any, template_id: int):
        row = conn.execute("SELECT * FROM contract_templates WHERE id=? AND id>0", (template_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="合同模板不存在")
        return row

    def _template_mappings(conn: Any, template_id: int) -> list[dict[str, Any]]:
        items = []
        for row in conn.execute(
            "SELECT * FROM contract_template_mappings WHERE template_id=? ORDER BY sort_order,id",
            (template_id,),
        ):
            item = dict(row)
            item["locator"] = _loads(item.pop("locator_json"), {})
            items.append(item)
        return items

    def _custom_template_info(conn: Any, template: Any) -> dict[str, Any]:
        mappings = conn.execute(
            """SELECT semantic_key,locator_json FROM contract_template_mappings
               WHERE template_id=? AND confirmed=1 ORDER BY semantic_key""", (template["id"],),
        ).fetchall()
        return {
            **_template_metadata(template), "kind": "custom",
            "fields": list(dict.fromkeys(row["semantic_key"] for row in mappings)),
            "fee_blocks": _loads(template["structure_json"], {}).get("fee_blocks", []),
            "has_generic_fee_clause": any(row["semantic_key"] == "engagement.fee_clause"
                and not _loads(row["locator_json"], {}).get("fee_plan") for row in mappings),
        }

    def _effective_template(conn: Any) -> dict[str, Any]:
        row = conn.execute("SELECT value_json FROM app_preferences WHERE preference_key=?",
                           (DEFAULT_CONTRACT_TEMPLATE,)).fetchone()
        template_id = _loads(row[0], None) if row else None
        if template_id is None:
            return dict(BUILTIN_CONTRACT)
        return _custom_template_info(conn, _template_row(conn, template_id))

    def _set_default_template(conn: Any, template_id: int | None) -> None:
        conn.execute(
            """INSERT INTO app_preferences(preference_key,value_json,updated_at) VALUES(?,?,?)
               ON CONFLICT(preference_key) DO UPDATE SET value_json=excluded.value_json,
               updated_at=excluded.updated_at""", (DEFAULT_CONTRACT_TEMPLATE, _json(template_id), _now()),
        )

    def _prepared_template(template: Any) -> bool:
        return (template["analysis_status"] == "ready"
                and _loads(template["structure_json"], {}).get("format") == CUSTOM_CONTRACT_FORMAT)

    def _require_contract_settings_origin(request: Request) -> None:
        if request.headers.get("origin") not in (None, str(request.base_url).rstrip("/")):
            raise HTTPException(status_code=403, detail="请从 Stella 设置页面操作合同模板")

    @app.get("/api/contract-templates/default")
    def get_default_contract_template():
        with get_db() as conn:
            return {"default_template": _effective_template(conn)}

    @app.put("/api/contract-templates/default")
    async def set_default_contract_template(request: Request):
        _require_contract_settings_origin(request)
        body = await request.json()
        template_id = body.get("template_id")
        if template_id == BUILTIN_CONTRACT["id"]:
            template_id = None
        if template_id is not None and (type(template_id) is not int or template_id <= 0):
            raise HTTPException(status_code=400, detail="模板编号无效")
        with get_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if template_id is not None:
                template = _template_row(conn, template_id)
                if not _prepared_template(template) or not Path(template["stored_path"]).is_file():
                    raise HTTPException(status_code=409, detail="请先完成模板识别和字段确认")
            _set_default_template(conn, template_id)
            result = _effective_template(conn)
            conn.commit()
        return {"default_template": result}

    @app.post("/api/contract-templates")
    async def upload_contract_template(request: Request, name: str = "", file: UploadFile = File(...)):
        _require_contract_settings_origin(request)
        filename = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
        filename = filename or "委托代理合同.docx"
        content = await file.read(MAX_TEMPLATE_BYTES + 1)
        if len(content) > MAX_TEMPLATE_BYTES:
            raise HTTPException(status_code=413, detail="模板文件不能超过 20 MB。")
        if not content:
            raise HTTPException(status_code=400, detail="文件为空，请选择包含正文的 Word 文件。")
        if content.startswith((b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", b"{\\rtf")):
            raise HTTPException(
                status_code=400,
                detail="文件使用旧版 Office、富文本或加密格式。请在 Word 或 WPS 中将合同另存为普通 .docx 后上传。",
            )
        has_docx_suffix = unicodedata.normalize("NFKC", filename[-5:]).lower() == ".docx"
        stem = filename[:-5].rstrip() if has_docx_suffix else filename
        name = (name.strip() or stem or "委托代理合同")[:120]
        digest = _hash_bytes(content)

        def store_upload() -> dict[str, Any]:
            with get_db() as conn:
                existing = conn.execute("SELECT * FROM contract_templates WHERE sha256=?", (digest,)).fetchone()
                if existing and Path(existing["stored_path"]).is_file():
                    return _template_metadata(existing)
            stored_path = TEMPLATE_DIR / f"{uuid.uuid4().hex}.docx"
            stored_path.write_bytes(content)
            keep = False
            try:
                try:
                    contract_word_template.validate_docx(stored_path)
                except ValueError as exc:
                    raise HTTPException(status_code=400, detail=str(exc)) from exc
                with get_db() as conn:
                    conn.execute("BEGIN IMMEDIATE")
                    existing = conn.execute("SELECT * FROM contract_templates WHERE sha256=?", (digest,)).fetchone()
                    if existing:
                        if not Path(existing["stored_path"]).is_file():
                            conn.execute("UPDATE contract_templates SET stored_path=? WHERE id=?",
                                         (str(stored_path), existing["id"]))
                            conn.commit()
                            keep = True
                        return _template_metadata(existing)
                    stamp = _now()
                    version = conn.execute(
                        "SELECT COALESCE(MAX(version),0)+1 FROM contract_templates WHERE name=?", (name,),
                    ).fetchone()[0]
                    cursor = conn.execute(
                        """INSERT INTO contract_templates
                           (name,original_filename,stored_path,sha256,version,created_at,updated_at)
                           VALUES (?,?,?,?,?,?,?)""",
                        (name, filename, str(stored_path), digest, version, stamp, stamp),
                    )
                    result = _template_metadata(_template_row(conn, cursor.lastrowid))
                    conn.commit()
                    keep = True
                    return result
            finally:
                if not keep:
                    stored_path.unlink(missing_ok=True)

        return await run_in_threadpool(store_upload)

    @app.get("/api/contract-templates")
    def list_contract_templates():
        with get_db() as conn:
            rows = conn.execute(
                """SELECT t.*,(SELECT COUNT(*) FROM contract_template_mappings m
                   WHERE m.template_id=t.id AND m.confirmed=1) AS mapping_count
                   FROM contract_templates t WHERE t.id>0 ORDER BY t.updated_at DESC,t.id DESC"""
            ).fetchall()
            return {
                "items": [{**_template_metadata(row), "mapping_count": row["mapping_count"],
                           "needs_review": not _prepared_template(row)} for row in rows],
                "default_template": _effective_template(conn),
            }

    def _replace_template_mappings(conn: Any, template_id: int, items: list[dict[str, Any]], stamp: str):
        conn.execute("DELETE FROM contract_template_mappings WHERE template_id=?", (template_id,))
        conn.executemany(
            """INSERT INTO contract_template_mappings
               (template_id,semantic_key,label,locator_json,fill_type,token_text,required,
                confidence,confirmed,sort_order,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            ((template_id, item["semantic_key"], item["label"], _json(item["locator"]),
              item["fill_type"], item["token_text"], int(bool(item["required"])), item["confidence"],
              int(bool(item["confirmed"])), order, stamp, stamp) for order, item in enumerate(items)),
        )

    def _template_review(conn: Any, template_id: int, *, document_view: bool = False) -> dict[str, Any]:
        template = _template_row(conn, template_id)
        items = _template_mappings(conn, template_id)
        structure = _loads(template["structure_json"], {})
        if document_view and structure.get("format") == CUSTOM_CONTRACT_FORMAT and structure.get("view_version") != 2:
            try:
                display, _, _ = contract_word_template.analyze_docx(Path(template["stored_path"]), SEMANTIC_FIELDS)
            except (ValueError, OSError) as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            structure = {**structure, **display}
        return {
            "template_id": template_id, "template": _template_metadata(template),
            "items": items, "mappings": items, "semantic_fields": SEMANTIC_FIELDS,
            "structure": structure,
            "warnings": _loads(template["warnings_json"], []),
        }

    @app.post("/api/contract-templates/{template_id}/analyze")
    def analyze_contract_template(template_id: int, request: Request):
        _require_contract_settings_origin(request)
        with get_db() as conn:
            template = _template_row(conn, template_id)
            structure = _loads(template["structure_json"], {})
            if structure.get("format") == CUSTOM_CONTRACT_FORMAT and (
                template["analysis_status"] == "ready" or structure.get("view_version") == 2
            ):
                return _template_review(conn, template_id, document_view=True)
        try:
            structure, mappings, warnings = contract_word_template.analyze_docx(
                Path(template["stored_path"]), SEMANTIC_FIELDS,
            )
        except (ValueError, OSError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        stamp = _now()
        with get_db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            current = _template_row(conn, template_id)
            current_structure = _loads(current["structure_json"], {})
            if current_structure.get("format") != CUSTOM_CONTRACT_FORMAT or (
                current["analysis_status"] != "ready" and current_structure.get("view_version") != 2
            ):
                _replace_template_mappings(conn, template_id, mappings, stamp)
                conn.execute(
                    """UPDATE contract_templates SET analysis_status='review',structure_json=?,
                       warnings_json=?,updated_at=? WHERE id=?""",
                    (_json({**structure, "format": CUSTOM_CONTRACT_FORMAT, "view_version": 2,
                            "mapping_revision": uuid.uuid4().hex}),
                     _json(warnings), stamp, template_id),
                )
            result = _template_review(conn, template_id)
            conn.commit()
            return result

    @app.get("/api/contract-templates/{template_id}/mappings")
    def get_template_mappings(template_id: int):
        with get_db() as conn:
            return _template_review(conn, template_id, document_view=True)

    def _validate_template_edits(conn: Any, template: Any, items: Any) -> list[dict[str, Any]]:
        if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
            raise HTTPException(status_code=400, detail="模板字段清单无效")
        previous = {item["id"]: item for item in _template_mappings(conn, template["id"])}
        submitted = []
        for item in items:
            item_id = item.get("id")
            old = previous.get(item_id) if type(item_id) is int else None
            submitted.append({
                **old, **{key: item[key] for key in ("semantic_key", "required", "confirmed") if key in item},
            } if old else item)
        try:
            return contract_word_template.validate_mappings(Path(template["stored_path"]), submitted, SEMANTIC_FIELDS)
        except (ValueError, OSError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/contract-templates/{template_id}/preview")
    def preview_template_mapping(template_id: int, request: Request, body: dict, format: str = "html"):
        _require_contract_settings_origin(request)
        if format not in ("html", "docx"):
            raise HTTPException(status_code=400, detail="预览格式无效")
        values = body.get("values", {})
        if not isinstance(values, dict) or any(
            key not in SEMANTIC_FIELDS or not isinstance(value, str) or len(value) > 1000
            for key, value in values.items()
        ):
            raise HTTPException(status_code=400, detail="合同预览示例值无效")
        with get_db() as conn:
            template = _template_row(conn, template_id)
            fee_blocks = _loads(template["structure_json"], {}).get("fee_blocks", [])
            items = body.get("items", [])
            mappings = _validate_template_edits(conn, template, items)
        source = Path(template["stored_path"])
        try:
            if fee_blocks or any(item["confirmed"] for item in mappings):
                logo = None
                if values.get("firm.logo") and any(
                    item["confirmed"] and item["semantic_key"] == "firm.logo" for item in mappings
                ):
                    from PIL import Image, ImageDraw

                    sample = Image.new("RGBA", (180, 60))
                    draw = ImageDraw.Draw(sample)
                    draw.rounded_rectangle((5, 5, 55, 55), radius=8, fill="#66588d")
                    draw.line([(19, 31), (27, 38), (41, 22)], fill="white", width=4)
                    draw.rounded_rectangle((67, 17, 169, 25), radius=4, fill="#66588d")
                    draw.rounded_rectangle((67, 34, 140, 41), radius=3, fill="#a59bc1")
                    buffer = BytesIO()
                    sample.save(buffer, "PNG")
                    logo = buffer.getvalue()
                content, _ = contract_word_template.fill_docx(source, mappings, values, logo=logo)
            else:
                content = source.read_bytes()
        except (ValueError, OSError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if format == "docx":
            return Response(content, media_type=CONTRACT_DOCX_MEDIA_TYPE, headers={"Cache-Control": "no-store"})
        with tempfile.TemporaryDirectory(prefix="stella-template-preview-") as folder:
            path = Path(folder) / "contract.docx"
            path.write_bytes(content)
            renderer = _render_contract_html(path)
            return {
                "html": path.with_suffix(".html").read_text(encoding="utf-8"),
                "renderer": "paginated" if renderer == "exact" else "reading",
            }

    @app.put("/api/contract-templates/{template_id}/mappings")
    async def save_template_mappings(template_id: int, request: Request):
        _require_contract_settings_origin(request)
        body = await request.json()
        items = body.get("items")

        def save() -> dict[str, Any]:
            stamp = _now()
            with get_db() as conn:
                conn.execute("BEGIN IMMEDIATE")
                template = _template_row(conn, template_id)
                structure = _loads(template["structure_json"], {})
                if structure.get("format") != CUSTOM_CONTRACT_FORMAT:
                    raise HTTPException(status_code=409, detail="请先识别 Word 模板")
                if body.get("mapping_revision") and structure.get("mapping_revision") != body["mapping_revision"]:
                    raise HTTPException(status_code=409, detail="字段映射已更新，请重新打开模板核对")
                normalized = _validate_template_edits(conn, template, items)
                _replace_template_mappings(conn, template_id, normalized, stamp)
                conn.execute(
                    "UPDATE contract_templates SET analysis_status='ready',structure_json=?,updated_at=? WHERE id=?",
                    (_json({**structure, "mapping_revision": uuid.uuid4().hex}), stamp, template_id),
                )
                if body.get("make_default") is True:
                    _set_default_template(conn, template_id)
                result = _template_review(conn, template_id)
                result["default_template"] = _effective_template(conn)
                conn.commit()
                return result

        return await run_in_threadpool(save)

    def _read_profile(conn: Any, case_id: int) -> dict[str, Any]:
        row = conn.execute("SELECT * FROM case_manager_contract_profiles WHERE case_id=?", (case_id,)).fetchone()
        if not row:
            return {
                "case_id": case_id,
                "lawyers": [],
                "background_matter": "",
                "background_stage": "",
                "matter_kind": "case",
                "firm": _contract_firm(conn)[0],
                "custom_values": {},
                "fee_plan": "fixed",
                "fee_config": {},
                "authorizations": [],
                "contract_copies": "3",
                "sign_date": dt.date.today().isoformat(),
            }
        item = dict(row)
        item["lawyers"] = _loads(item.pop("lawyers_json"), [])
        item.pop("firm_json", None)
        item["firm"] = _contract_firm(conn)[0]
        item["custom_values"] = _loads(item.pop("custom_values_json"), {})
        item["fee_config"] = _loads(item.pop("fee_config_json", "{}"), {})
        item["authorizations"] = _loads(item.pop("authorization_json", "[]"), [])
        item["authority_lines"] = _loads(item.pop("authority_lines_json", "[]"), [])
        item["fee_plan"] = item.get("fee_plan") or "fixed"
        item["matter_kind"] = (
            "matter" if item.get("matter_kind") == "matter" else "case"
        )
        item["contract_copies"] = item.get("contract_copies") or "3"
        return item

    @app.get("/api/case-manager/cases/{case_id}/contract-profile")
    def get_contract_profile(case_id: int):
        with get_db() as conn:
            if not _case_exists(conn, case_id):
                raise HTTPException(status_code=404, detail="案件不存在")
            profile = _read_profile(conn, case_id)
            profile["context"] = contract_context(conn, case_id, profile)
            profile.setdefault("entrust_type", "")
            profile["default_template"] = _effective_template(conn)
            rows = conn.execute("SELECT * FROM contract_templates WHERE id>0 AND analysis_status='ready' ORDER BY name,version DESC,id DESC")
            profile["available_templates"] = [dict(BUILTIN_CONTRACT)] + [
                _custom_template_info(conn, row) for row in rows
                if _prepared_template(row) and Path(row["stored_path"]).is_file()
            ]
            return profile

    @app.get("/api/contract-fee-plans")
    def get_contract_fee_plans():
        return {
            "fee_plans": FEE_PLAN_DEFINITIONS,
            "risk_methods": RISK_METHOD_DEFINITIONS,
            "authorization_options": AUTHORIZATION_OPTIONS,
        }

    @app.get("/api/contract-profile-presets")
    def get_contract_profile_presets():
        with get_db() as conn:
            rows = conn.execute(
                """SELECT id,name,source_case_id,profile_json,created_at,updated_at
                   FROM contract_profile_presets ORDER BY updated_at DESC,id DESC"""
            ).fetchall()
        return {
            "items": [
                {
                    **{key: value for key, value in dict(row).items() if key != "profile_json"},
                    "profile": _loads(row["profile_json"], {}),
                }
                for row in rows
            ]
        }

    @app.post("/api/contract-profile-presets")
    async def save_contract_profile_preset(request: Request):
        body = await request.json()
        name = str(body.get("name") or "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="请填写合同方案名称")
        profile = body.get("profile") or {}
        preset_id = int(body.get("id") or 0)
        source_case_id = int(body.get("source_case_id") or 0) or None
        stamp = _now()
        with get_db() as conn:
            if preset_id:
                row = conn.execute(
                    "SELECT 1 FROM contract_profile_presets WHERE id=?", (preset_id,)
                ).fetchone()
                if not row:
                    raise HTTPException(status_code=404, detail="合同方案不存在")
                conn.execute(
                    """UPDATE contract_profile_presets
                       SET name=?,source_case_id=?,profile_json=?,updated_at=? WHERE id=?""",
                    (name, source_case_id, _json(profile), stamp, preset_id),
                )
            else:
                cur = conn.execute(
                    """INSERT INTO contract_profile_presets
                       (name,source_case_id,profile_json,created_at,updated_at)
                       VALUES (?,?,?,?,?)""",
                    (name, source_case_id, _json(profile), stamp, stamp),
                )
                preset_id = int(cur.lastrowid)
            conn.commit()
        return {"id": preset_id, "name": name, "source_case_id": source_case_id, "profile": profile}

    @app.delete("/api/contract-profile-presets/{preset_id}")
    def delete_contract_profile_preset(preset_id: int):
        with get_db() as conn:
            conn.execute("DELETE FROM contract_profile_presets WHERE id=?", (preset_id,))
            conn.commit()
        return {"ok": True}

    @app.get("/api/case-manager/cases/{case_id}/authorization-material-context")
    def get_authorization_material_context(case_id: int):
        with get_db() as conn:
            if not _case_exists(conn, case_id):
                raise HTTPException(status_code=404, detail="案件不存在")
            profile = _read_profile(conn, case_id)
            return contract_context(conn, case_id, profile)

    @app.put("/api/case-manager/cases/{case_id}/contract-profile")
    async def save_contract_profile(case_id: int, request: Request):
        body = await request.json()
        stamp = _now()
        with get_db() as conn:
            if not _case_exists(conn, case_id):
                raise HTTPException(status_code=404, detail="案件不存在")
            conn.execute(
                """INSERT INTO case_manager_contract_profiles
                   (case_id,template_id,lawyers_json,entrust_type,representation_stage,engagement_scope,
                    background_matter,background_stage,matter_kind,
                    fee_type,fee_amount,payment_terms,contract_copies,sign_date,firm_json,
                    custom_values_json,fee_plan,fee_config_json,authorization_json,authority_lines_json,subject_amount,
                    created_at,updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(case_id) DO UPDATE SET
                    template_id=excluded.template_id,lawyers_json=excluded.lawyers_json,
                    entrust_type=excluded.entrust_type,
                    representation_stage=excluded.representation_stage,
                    engagement_scope=excluded.engagement_scope,fee_type=excluded.fee_type,
                    background_matter=excluded.background_matter,
                    background_stage=excluded.background_stage,
                    matter_kind=excluded.matter_kind,
                    fee_amount=excluded.fee_amount,payment_terms=excluded.payment_terms,
                    contract_copies=excluded.contract_copies,sign_date=excluded.sign_date,
                    firm_json=excluded.firm_json,custom_values_json=excluded.custom_values_json,
                    fee_plan=excluded.fee_plan,fee_config_json=excluded.fee_config_json,
                    authorization_json=excluded.authorization_json,
                    authority_lines_json=excluded.authority_lines_json,
                    subject_amount=excluded.subject_amount,
                    updated_at=excluded.updated_at""",
                (
                    case_id, body.get("template_id"), _json(body.get("lawyers") or []),
                    str(body.get("entrust_type") or ""),
                    str(body.get("representation_stage") or ""), str(body.get("engagement_scope") or ""),
                    str(body.get("background_matter") or ""),
                    str(body.get("background_stage") or ""),
                    "matter" if str(body.get("matter_kind") or "case") == "matter" else "case",
                    str(body.get("fee_type") or ""), str(body.get("fee_amount") or ""),
                    str(body.get("payment_terms") or ""), str(body.get("contract_copies") or ""),
                    str(body.get("sign_date") or ""), "{}",
                    _json(body.get("custom_values") or {}),
                    str(body.get("fee_plan") or "fixed"),
                    _json(body.get("fee_config") or {}),
                    _json(body.get("authorizations") or []),
                    _json(body.get("authority_lines") or []),
                    str(body.get("subject_amount") or ""),
                    stamp, stamp,
                ),
            )
            conn.commit()
            return _read_profile(conn, case_id)

    def _contract_render_inputs(conn: Any, case_id: int, body: dict[str, Any]):
        profile = _read_profile(conn, case_id)
        profile.update(body.get("profile") or {})
        explicit_id = body.get("template_id")
        if explicit_id is None:
            selection = (profile.get("custom_values") or {}).get("template.selection")
            if selection:
                try:
                    explicit_id = int(selection)
                except (TypeError, ValueError) as exc:
                    raise HTTPException(status_code=400, detail="模板编号无效") from exc
        if explicit_id is not None and type(explicit_id) is not int:
            raise HTTPException(status_code=400, detail="模板编号无效")
        template = (_template_row(conn, explicit_id) if explicit_id and explicit_id != BUILTIN_CONTRACT["id"]
                    else BUILTIN_CONTRACT if explicit_id == BUILTIN_CONTRACT["id"]
                    else _effective_template(conn))
        template_id = template["id"]
        is_builtin = template_id == BUILTIN_CONTRACT["id"]
        values = build_contract_values(conn, case_id, profile)
        fill_values = values
        transform = None
        if is_builtin:
            try:
                path, mappings, fill_values, digest, transform = builtin_contract_template(TEMPLATE_DIR, values, profile)
            except (OSError, ValueError) as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            revision = f"{template['version']}:{digest}"
        else:
            template = _template_row(conn, template_id)
            path = Path(template["stored_path"])
            if not _prepared_template(template) or not path.is_file():
                raise HTTPException(status_code=409, detail="请去设置重新上传或确认委托合同模板")
            mappings = [item for item in _template_mappings(conn, template_id) if item["confirmed"]]
            structure = _loads(template["structure_json"], {})
            revision = template["sha256"] + structure.get("mapping_revision", "")
        _, logo = _contract_firm(conn)
        fingerprint = _hash_bytes(_json({
            "form": _contract_profile_fingerprint(case_id, template_id, profile),
            "actual_values": values, "template_revision": revision,
            "logo": _hash_bytes(logo) if logo else "",
        }).encode("utf-8"))
        return template, path, mappings, profile, values, fill_values, logo, fingerprint, transform

    def _remove_contract_preview(path: Path) -> None:
        for suffix in (".docx", ".html", ".pdf", ".paginated.html"):
            try:
                path.with_suffix(suffix).unlink(missing_ok=True)
            except OSError:
                _LOG.warning("Unable to clean up a contract preview", exc_info=True)

    @app.post("/api/case-manager/cases/{case_id}/contracts/preview")
    async def preview_contract(case_id: int, request: Request):
        body = await request.json()
        live = body.get("preview_mode") == "live"

        def generate():
            with get_db() as conn:
                conn.execute("BEGIN")
                template, path, mappings, profile, values, fill_values, logo, fingerprint, transform = _contract_render_inputs(
                    conn, case_id, body,
                )
            template_id = template["id"]
            anchors: dict[str, str] = {}
            try:
                content, missing = contract_word_template.fill_docx(
                    path, mappings, fill_values, logo=logo, transform=transform, anchors=anchors,
                )
                if template_id == BUILTIN_CONTRACT["id"]:
                    missing += validate_contract_profile(values, profile)
                    if path == BUNDLED_CONTRACT and not values["firm.name"]:
                        missing.append("律所名称（在设置中填写）")
                else:
                    plan = values["engagement.fee_plan"]
                    missing.extend(validate_contract_profile(
                        values, profile, mapped_fields={item["semantic_key"] for item in mappings
                            if item["locator"].get("fee_plan") in (None, plan)},
                    ))
            except (ValueError, OSError) as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

            missing = list(dict.fromkeys(missing))
            token = uuid.uuid4().hex
            preview_path = PREVIEW_DIR / f"{token}.docx"
            try:
                preview_path.write_bytes(content)
                anchors = {**values, **anchors}
                if live:
                    render_reading_preview(preview_path, anchors=anchors)
                    renderer = "reading"
                else:
                    renderer = _render_contract_html(preview_path, anchors)
                stamp = _now()
                cutoff = (dt.datetime.now() - dt.timedelta(hours=24)).isoformat(sep=" ")
                with contract_export_lock, get_db() as conn:
                    conn.execute(
                        """INSERT INTO case_manager_contract_previews
                           (token,case_id,template_id,file_path,profile_fingerprint,values_json,missing_json,created_at)
                           VALUES (?,?,?,?,?,?,?,?)""",
                        (token, case_id, template_id, str(preview_path), fingerprint, _json(anchors), _json(missing), stamp),
                    )
                    supersedes = str(body.get("supersedes_token") or "")
                    stale = conn.execute(
                        """SELECT token,file_path FROM case_manager_contract_previews
                           WHERE case_id=? AND token<>? AND (token=? OR created_at < ?)""",
                        (case_id, token, supersedes, cutoff),
                    ).fetchall()
                    conn.executemany("DELETE FROM case_manager_contract_previews WHERE token=?",
                                     ((item["token"],) for item in stale))
                    conn.commit()
                    for item in stale:
                        _remove_contract_preview(Path(item["file_path"]))
            except Exception:
                _remove_contract_preview(preview_path)
                raise
            return {
                "preview_token": token,
                "download_url": f"/api/case-manager/cases/{case_id}/contracts/preview/{token}",
                "pdf_url": f"/api/case-manager/cases/{case_id}/contracts/preview/{token}/pdf" if renderer == "exact" else None,
                "html_url": f"/api/case-manager/cases/{case_id}/contracts/preview/{token}/html",
                "pagination_url": f"/api/case-manager/cases/{case_id}/contracts/preview/{token}/paginate" if live else None,
                "profile_fingerprint": fingerprint,
                "template_id": template_id, "template_name": template["name"],
                "renderer": renderer, "values": values, "missing": missing, "can_export": not missing,
            }

        return await run_in_threadpool(generate)

    @app.get("/api/case-manager/cases/{case_id}/contracts/preview/{token}")
    def download_contract_preview(case_id: int, token: str):
        with get_db() as conn:
            row = conn.execute(
                "SELECT * FROM case_manager_contract_previews WHERE token=? AND case_id=?",
                (token, case_id),
            ).fetchone()
        if not row or not Path(row["file_path"]).is_file():
            raise HTTPException(status_code=404, detail="预览文件不存在或已经失效")
        return FileResponse(
            row["file_path"],
            media_type=CONTRACT_DOCX_MEDIA_TYPE,
            filename="委托代理合同_预览.docx",
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/api/case-manager/cases/{case_id}/contracts/preview/{token}/pdf")
    def view_contract_preview_pdf(case_id: int, token: str):
        with get_db() as conn:
            row = conn.execute(
                "SELECT * FROM case_manager_contract_previews WHERE token=? AND case_id=?",
                (token, case_id),
            ).fetchone()
        pdf_path = Path(row["file_path"]).with_suffix(".pdf") if row else Path("")
        if not row or not pdf_path.is_file():
            raise HTTPException(status_code=404, detail="合同实时预览不存在或已经失效")
        return FileResponse(pdf_path, media_type="application/pdf", headers={"Cache-Control": "no-store"})

    @app.post("/api/case-manager/cases/{case_id}/contracts/preview/{token}/paginate")
    def paginate_contract_preview(case_id: int, token: str, request: Request):
        _require_contract_settings_origin(request)
        result = {"html_url": f"/api/case-manager/cases/{case_id}/contracts/preview/{token}/html?paginated=true"}
        with contract_pagination_lock, tempfile.TemporaryDirectory(prefix="stella-contract-pagination-") as folder:
            with contract_export_lock, get_db() as conn:
                row = conn.execute(
                    "SELECT file_path,values_json FROM case_manager_contract_previews WHERE token=? AND case_id=?",
                    (token, case_id),
                ).fetchone()
                if not row or not Path(row["file_path"]).is_file():
                    raise HTTPException(status_code=404, detail="合同预览已经更新，请查看当前版本")
                source = Path(row["file_path"])
                target = source.with_suffix(".paginated.html")
                if target.is_file():
                    return result
                copy = Path(folder) / source.name
                shutil.copyfile(source, copy)
            try:
                rendered = _render_contract_exact_html(copy, _loads(row["values_json"], {}))
            except (OSError, RuntimeError, ImportError, subprocess.TimeoutExpired) as exc:
                _LOG.info("Word pagination unavailable", exc_info=True)
                raise HTTPException(status_code=503, detail="暂时无法生成分页预览，可下载 Word 查看原版式") from exc
            with contract_export_lock:
                if not source.is_file():
                    raise HTTPException(status_code=404, detail="合同预览已经更新，请查看当前版本")
                shutil.copyfile(copy.with_suffix(".pdf"), source.with_suffix(".pdf"))
                shutil.copyfile(rendered, target)
        return result

    @app.get("/api/case-manager/cases/{case_id}/contracts/preview/{token}/html")
    def view_contract_preview_html(case_id: int, token: str, paginated: bool = False):
        with get_db() as conn:
            row = conn.execute(
                "SELECT * FROM case_manager_contract_previews WHERE token=? AND case_id=?",
                (token, case_id),
            ).fetchone()
        html_path = Path(row["file_path"]).with_suffix(".paginated.html" if paginated else ".html") if row else Path("")
        if not row or not html_path.is_file():
            raise HTTPException(status_code=404, detail="合同实时预览不存在或已经失效")
        return FileResponse(html_path, media_type="text/html; charset=utf-8", headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'none'; img-src data:; style-src 'unsafe-inline'; "
                                       "script-src 'unsafe-inline'; frame-ancestors 'self'",
        })

    @app.post("/api/case-manager/cases/{case_id}/contracts/export")
    async def export_contract(case_id: int, request: Request):
        body = await request.json()
        token = str(body.get("preview_token") or "")

        def archive():
            with contract_export_lock:
                with get_db() as conn:
                    conn.execute("BEGIN")
                    preview = conn.execute(
                        "SELECT * FROM case_manager_contract_previews WHERE token=? AND case_id=?",
                        (token, case_id),
                    ).fetchone()
                    if not preview:
                        raise HTTPException(status_code=404, detail="合同预览不存在")
                    template, _, _, _, values, _, _, fingerprint, _ = _contract_render_inputs(conn, case_id, body)
                if preview["template_id"] != template["id"] or preview["profile_fingerprint"] != fingerprint:
                    raise HTTPException(status_code=409, detail="合同内容、模板或品牌设置已变化，请刷新预览后再归档")
                missing = _loads(preview["missing_json"], [])
                if missing:
                    raise HTTPException(status_code=409, detail=f"以下必填字段尚未填写：{'、'.join(missing)}")
                preview_path = Path(preview["file_path"])
                if not preview_path.is_file():
                    raise HTTPException(status_code=404, detail="合同预览文件已经失效，请重新预览")
                filename = f"{dt.date.today():%Y%m%d}_委托代理合同_{safe_filename(values['case.title'], '案件')}.docx"
                item = store_case_file(
                    get_db, case_id, "contract", filename, preview_path.read_bytes(),
                    mime_type=CONTRACT_DOCX_MEDIA_TYPE,
                    source_type="contract_template", source_id=int(template["id"]),
                    original_filename=filename,
                    metadata={"template_id": int(template["id"]), "template_name": template["name"], "values": values},
                )
                with get_db() as conn:
                    conn.execute("DELETE FROM case_manager_contract_previews WHERE token=?", (token,))
                    conn.commit()
                _remove_contract_preview(preview_path)
                return item

        return await run_in_threadpool(archive)

    @app.get("/api/case-manager/cases/{case_id}/contracts")
    def list_case_contracts(case_id: int):
        with get_db() as conn:
            rows = conn.execute(
                """SELECT * FROM case_manager_files
                   WHERE case_id=? AND category='contract'
                   ORDER BY datetime(created_at) DESC,id DESC""", (case_id,)
            ).fetchall()
        return {"items": [dict(row) for row in rows]}
