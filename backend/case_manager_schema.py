"""Apply the case manager's legacy schema compatibility at registration."""

from __future__ import annotations

import json
from typing import Any, Callable

from .case_manager_values import norm


def ensure_case_manager_schema(
    get_db: Callable[[], Any],
    *,
    base_reminder_days: list[int],
    preservation_reminder_days: list[int],
    default_reminder_time: str,
) -> None:
    with get_db() as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS case_manager_clients (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    client_type TEXT NOT NULL DEFAULT '单位',
                    name TEXT NOT NULL UNIQUE,
                    identity_code TEXT DEFAULT '',
                    address TEXT DEFAULT '',
                    legal_representative TEXT DEFAULT '',
                    legal_representative_title TEXT DEFAULT '',
                    registered_capital TEXT DEFAULT '',
                    establishment_date TEXT DEFAULT '',
                    registration_status TEXT DEFAULT '',
                    business_scope TEXT DEFAULT '',
                    enterprise_nature TEXT DEFAULT '',
                    industry TEXT DEFAULT '',
                    region TEXT DEFAULT '',
                    data_source TEXT DEFAULT '',
                    source_checked_at TEXT DEFAULT '',
                    contact_person TEXT DEFAULT '',
                    phone TEXT DEFAULT '',
                    invoice_info TEXT DEFAULT '',
                    contacts_json TEXT DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )"""
        )
        client_cols = {r[1] for r in conn.execute("PRAGMA table_info(case_manager_clients)").fetchall()}
        if "contacts_json" not in client_cols:
            conn.execute("ALTER TABLE case_manager_clients ADD COLUMN contacts_json TEXT DEFAULT '[]'")
        if "legal_representative" not in client_cols:
            conn.execute("ALTER TABLE case_manager_clients ADD COLUMN legal_representative TEXT DEFAULT ''")
        if "legal_representative_title" not in client_cols:
            conn.execute("ALTER TABLE case_manager_clients ADD COLUMN legal_representative_title TEXT DEFAULT ''")
        company_profile_columns = {
            "document_type": "TEXT DEFAULT ''",
            "nationality": "TEXT DEFAULT '中国'",
            "gender": "TEXT DEFAULT ''",
            "legal_representative_document_type": "TEXT DEFAULT ''",
            "legal_representative_document_number": "TEXT DEFAULT ''",
            "legal_representative_mobile": "TEXT DEFAULT ''",
            "registered_capital": "TEXT DEFAULT ''",
            "establishment_date": "TEXT DEFAULT ''",
            "registration_status": "TEXT DEFAULT ''",
            "business_scope": "TEXT DEFAULT ''",
            "enterprise_nature": "TEXT DEFAULT ''",
            "industry": "TEXT DEFAULT ''",
            "region": "TEXT DEFAULT ''",
            "data_source": "TEXT DEFAULT ''",
            "source_checked_at": "TEXT DEFAULT ''",
        }
        for column, declaration in company_profile_columns.items():
            if column not in client_cols:
                conn.execute(f"ALTER TABLE case_manager_clients ADD COLUMN {column} {declaration}")
        for row in conn.execute(
            """SELECT id,contact_person,phone FROM case_manager_clients
                   WHERE COALESCE(contacts_json, '') IN ('', '[]')
                     AND (COALESCE(contact_person, '')<>'' OR COALESCE(phone, '')<>'')"""
        ).fetchall():
            contacts = [{"name": norm(row["contact_person"]), "phone": norm(row["phone"])}]
            conn.execute(
                "UPDATE case_manager_clients SET contacts_json=? WHERE id=?",
                (json.dumps(contacts, ensure_ascii=False), row["id"]),
            )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_case_manager_clients_name ON case_manager_clients(name)")
        conn.execute(
            """CREATE TABLE IF NOT EXISTS case_manager_opponents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    opponent_type TEXT NOT NULL DEFAULT '单位',
                    name TEXT NOT NULL UNIQUE,
                    identity_code TEXT DEFAULT '',
                    address TEXT DEFAULT '',
                    legal_representative TEXT DEFAULT '',
                    registered_capital TEXT DEFAULT '',
                    establishment_date TEXT DEFAULT '',
                    registration_status TEXT DEFAULT '',
                    business_scope TEXT DEFAULT '',
                    enterprise_nature TEXT DEFAULT '',
                    industry TEXT DEFAULT '',
                    region TEXT DEFAULT '',
                    data_source TEXT DEFAULT '',
                    source_checked_at TEXT DEFAULT '',
                    contact_person TEXT DEFAULT '',
                    phone TEXT DEFAULT '',
                    notes TEXT DEFAULT '',
                    contacts_json TEXT DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )"""
        )
        opponent_cols = {r[1] for r in conn.execute("PRAGMA table_info(case_manager_opponents)").fetchall()}
        opponent_profile_columns = {
            "document_type": "TEXT DEFAULT ''",
            "nationality": "TEXT DEFAULT '中国'",
            "gender": "TEXT DEFAULT ''",
            "legal_representative_document_type": "TEXT DEFAULT ''",
            "legal_representative_document_number": "TEXT DEFAULT ''",
            "legal_representative_mobile": "TEXT DEFAULT ''",
            "legal_representative": "TEXT DEFAULT ''",
            "registered_capital": "TEXT DEFAULT ''",
            "establishment_date": "TEXT DEFAULT ''",
            "registration_status": "TEXT DEFAULT ''",
            "business_scope": "TEXT DEFAULT ''",
            "enterprise_nature": "TEXT DEFAULT ''",
            "industry": "TEXT DEFAULT ''",
            "region": "TEXT DEFAULT ''",
            "data_source": "TEXT DEFAULT ''",
            "source_checked_at": "TEXT DEFAULT ''",
            "contacts_json": "TEXT DEFAULT '[]'",
            "notes": "TEXT DEFAULT ''",
        }
        for column, declaration in opponent_profile_columns.items():
            if column not in opponent_cols:
                conn.execute(f"ALTER TABLE case_manager_opponents ADD COLUMN {column} {declaration}")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_case_manager_opponents_name ON case_manager_opponents(name)")
        party_cols = {r[1] for r in conn.execute("PRAGMA table_info(case_manager_parties)").fetchall()}
        if "client_id" not in party_cols:
            conn.execute("ALTER TABLE case_manager_parties ADD COLUMN client_id INTEGER")
        if "opponent_id" not in party_cols:
            conn.execute("ALTER TABLE case_manager_parties ADD COLUMN opponent_id INTEGER")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_case_manager_parties_client_id ON case_manager_parties(client_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_case_manager_parties_opponent_id ON case_manager_parties(opponent_id)")
        conn.execute(
            """INSERT OR IGNORE INTO case_manager_clients
                   (client_type, name, identity_code, address, contact_person, phone, invoice_info, created_at, updated_at)
                   SELECT '单位', p.name, MAX(COALESCE(p.credit_code, '')), '', '', '', '',
                          MIN(COALESCE(NULLIF(p.created_at, ''), CURRENT_TIMESTAMP)),
                          MAX(COALESCE(NULLIF(p.updated_at, ''), CURRENT_TIMESTAMP))
                   FROM case_manager_parties p
                   WHERE p.party_group='client' AND COALESCE(p.name, '')<>''
                   GROUP BY p.name"""
        )
        conn.execute(
            """UPDATE case_manager_parties
                   SET client_id=(SELECT c.id FROM case_manager_clients c WHERE c.name=case_manager_parties.name)
                   WHERE party_group='client' AND client_id IS NULL AND COALESCE(name, '')<>''"""
        )
        # 历史案件中已关联委托人库的当事人可能仍保留空的统一社会信用代码；
        # 委托人库是该字段的主数据来源，初始化时一次性补齐这些旧记录。
        conn.execute(
            """UPDATE case_manager_parties
                   SET credit_code=(SELECT c.identity_code FROM case_manager_clients c WHERE c.id=case_manager_parties.client_id),
                       updated_at=CURRENT_TIMESTAMP
                   WHERE party_group='client' AND COALESCE(credit_code, '')=''
                     AND client_id IS NOT NULL
                     AND EXISTS (SELECT 1 FROM case_manager_clients c
                                 WHERE c.id=case_manager_parties.client_id
                                   AND COALESCE(c.identity_code, '')<>'')"""
        )
        conn.execute(
            """INSERT OR IGNORE INTO case_manager_opponents
                   (opponent_type, name, identity_code, address, contact_person, phone, notes, created_at, updated_at)
                   SELECT '单位', p.name, MAX(COALESCE(p.credit_code, '')), '', '', '', '',
                          MIN(COALESCE(NULLIF(p.created_at, ''), CURRENT_TIMESTAMP)),
                          MAX(COALESCE(NULLIF(p.updated_at, ''), CURRENT_TIMESTAMP))
                   FROM case_manager_parties p
                   WHERE p.party_group<>'client' AND COALESCE(p.name, '')<>''
                   GROUP BY p.name"""
        )
        conn.execute(
            """UPDATE case_manager_parties
                   SET opponent_id=(SELECT o.id FROM case_manager_opponents o WHERE o.name=case_manager_parties.name)
                   WHERE party_group<>'client' AND opponent_id IS NULL AND COALESCE(name, '')<>''"""
        )
        cols = {r[1] for r in conn.execute("PRAGMA table_info(case_manager_cases)").fetchall()}
        if "source_status" not in cols:
            conn.execute("ALTER TABLE case_manager_cases ADD COLUMN source_status TEXT DEFAULT 'active'")
        if "deleted_at" not in cols:
            conn.execute("ALTER TABLE case_manager_cases ADD COLUMN deleted_at TEXT DEFAULT ''")
        if "archived_at" not in cols:
            conn.execute("ALTER TABLE case_manager_cases ADD COLUMN archived_at TEXT DEFAULT ''")
        if "pinned" not in cols:
            conn.execute("ALTER TABLE case_manager_cases ADD COLUMN pinned INTEGER DEFAULT 0")
        if "current_stage" not in cols:
            conn.execute("ALTER TABLE case_manager_cases ADD COLUMN current_stage TEXT DEFAULT ''")
        conn.execute("UPDATE case_manager_cases SET source_status='active' WHERE COALESCE(source_status, '')=''")
        conn.execute(
            """UPDATE case_manager_cases
                   SET current_stage=COALESCE((
                       SELECT n.number_type FROM case_manager_case_numbers n
                       WHERE n.case_id=case_manager_cases.id AND COALESCE(n.number_type, '')<>''
                       ORDER BY n.sort_order DESC,n.id DESC LIMIT 1
                   ), '')
                   WHERE COALESCE(current_stage, '')=''"""
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_case_manager_cases_pinned_updated ON case_manager_cases(pinned, updated_at)")
        conn.execute(
            """CREATE TABLE IF NOT EXISTS case_manager_managed_options (
                    option_kind TEXT NOT NULL,
                    option_value TEXT NOT NULL,
                    is_hidden INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY(option_kind, option_value)
                )"""
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_case_manager_managed_options_kind_hidden "
            "ON case_manager_managed_options(option_kind, is_hidden, option_value)"
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS case_manager_todos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    case_id INTEGER,
                    title TEXT NOT NULL,
                    todo_title TEXT DEFAULT '',
                    remind_at TEXT,
                    recurrence TEXT DEFAULT '',
                    notes TEXT DEFAULT '',
                    status TEXT DEFAULT 'pending',
                    completed_at TEXT DEFAULT '',
                    completed_ledger_id INTEGER,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    source_key TEXT UNIQUE,
                    FOREIGN KEY(case_id) REFERENCES case_manager_cases(id) ON DELETE CASCADE
                )"""
        )
        todo_cols = {r[1] for r in conn.execute("PRAGMA table_info(case_manager_todos)").fetchall()}
        if "completed_at" not in todo_cols:
            conn.execute("ALTER TABLE case_manager_todos ADD COLUMN completed_at TEXT DEFAULT ''")
        if "completed_ledger_id" not in todo_cols:
            conn.execute("ALTER TABLE case_manager_todos ADD COLUMN completed_ledger_id INTEGER")
        if "recurrence" not in todo_cols:
            conn.execute("ALTER TABLE case_manager_todos ADD COLUMN recurrence TEXT DEFAULT ''")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_case_manager_todos_remind_at ON case_manager_todos(remind_at)")
        ledger_cols = {r[1] for r in conn.execute("PRAGMA table_info(research_case_ledgers)").fetchall()}
        if "source_type" not in ledger_cols:
            conn.execute("ALTER TABLE research_case_ledgers ADD COLUMN source_type TEXT DEFAULT ''")
        if "source_id" not in ledger_cols:
            conn.execute("ALTER TABLE research_case_ledgers ADD COLUMN source_id INTEGER")
        conn.execute(
            """CREATE UNIQUE INDEX IF NOT EXISTS idx_research_case_ledgers_source
                   ON research_case_ledgers(source_type, source_id)
                   WHERE COALESCE(source_type, '')<>'' AND source_id IS NOT NULL"""
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS case_manager_audit_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    case_id INTEGER NOT NULL,
                    entity_type TEXT NOT NULL DEFAULT 'case',
                    entity_id INTEGER DEFAULT 0,
                    action TEXT NOT NULL DEFAULT 'updated',
                    summary TEXT DEFAULT '',
                    changes_json TEXT DEFAULT '[]',
                    actor TEXT DEFAULT '本机用户',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(case_id) REFERENCES case_manager_cases(id) ON DELETE CASCADE
                )"""
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_case_manager_audit_case_time ON case_manager_audit_logs(case_id, created_at DESC, id DESC)")
        conn.execute(
            """INSERT INTO case_manager_audit_logs
                   (case_id, entity_type, entity_id, action, summary, changes_json, actor, created_at)
                   SELECT c.id, 'case', c.id, 'created', '创建或导入案件', '[]', '本机用户',
                          COALESCE(NULLIF(c.created_at, ''), CURRENT_TIMESTAMP)
                   FROM case_manager_cases c
                   WHERE NOT EXISTS (
                       SELECT 1 FROM case_manager_audit_logs l WHERE l.case_id=c.id
                   )"""
        )
        case_no_cols = {r[1] for r in conn.execute("PRAGMA table_info(case_manager_case_numbers)").fetchall()}
        for column in ("first_filing_at", "first_judgment_served_at", "second_filing_at", "second_judgment_effective_at"):
            if column not in case_no_cols:
                conn.execute(f"ALTER TABLE case_manager_case_numbers ADD COLUMN {column} TEXT DEFAULT ''")
        calendar_cols = {r[1] for r in conn.execute("PRAGMA table_info(case_manager_calendar_settings)").fetchall()}
        calendar_defaults = {
            "hearing_reminder_days": json.dumps(base_reminder_days),
            "hearing_reminder_time": default_reminder_time,
            "preservation_reminder_days": json.dumps(preservation_reminder_days),
            "preservation_reminder_time": default_reminder_time,
            "appeal_reminder_days": json.dumps(base_reminder_days),
            "appeal_reminder_time": default_reminder_time,
        }
        for column, default in calendar_defaults.items():
            if column not in calendar_cols:
                conn.execute(f"ALTER TABLE case_manager_calendar_settings ADD COLUMN {column} TEXT DEFAULT ''")
            conn.execute(
                f"UPDATE case_manager_calendar_settings SET {column}=? WHERE COALESCE({column}, '')=''",
                (default,),
            )
        conn.commit()
