"""Compatibility initialization for existing series records and tables."""

from __future__ import annotations

from typing import Any, Callable

from .series_profile import DEFAULT_TABLE_SETTINGS, _default_columns_json, _json


def _case_columns(conn: Any) -> set[str]:
    return {r[1] for r in conn.execute("PRAGMA table_info(case_manager_cases)").fetchall()}


def ensure_series_schema(get_db: Callable[[], Any]) -> None:
    """Idempotent additive migration. Existing rows remain ordinary cases."""
    with get_db() as conn:
        columns = _case_columns(conn)
        additions = {
            "case_kind": "TEXT NOT NULL DEFAULT 'ordinary'",
            "parent_series_id": "INTEGER",
            "series_code": "TEXT DEFAULT ''",
            "series_order": "INTEGER DEFAULT 0",
            "series_display_name": "TEXT DEFAULT ''",
            "facts_mode": "TEXT DEFAULT 'inherit'",
            "facts_difference": "TEXT DEFAULT ''",
            "contract_mode": "TEXT DEFAULT 'inherit'",
            "contract_difference": "TEXT DEFAULT ''",
            "other_differences": "TEXT DEFAULT ''",
            "case_focus": "TEXT DEFAULT ''",
            "pre_delete_status": "TEXT DEFAULT ''",
            "detail_contact_selection_json": "TEXT DEFAULT '{}'",
            "series_row_hidden": "INTEGER NOT NULL DEFAULT 0",
        }
        for name, declaration in additions.items():
            if name not in columns:
                conn.execute(f"ALTER TABLE case_manager_cases ADD COLUMN {name} {declaration}")
        conn.execute("UPDATE case_manager_cases SET case_kind='ordinary' WHERE COALESCE(case_kind, '')='' OR case_kind NOT IN ('ordinary','series','series_child')")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_cases_kind_parent ON case_manager_cases(case_kind,parent_series_id,series_order,id)")
        conn.execute(
            """CREATE TABLE IF NOT EXISTS case_manager_series_profiles (
                series_case_id INTEGER PRIMARY KEY,
                common_facts TEXT DEFAULT '',
                common_contract_terms TEXT DEFAULT '',
                series_memo TEXT DEFAULT '',
                custom_fields_json TEXT DEFAULT '[]',
                public_field_order_json TEXT DEFAULT '[]',
                public_field_settings_json TEXT DEFAULT '[]',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(series_case_id) REFERENCES case_manager_cases(id) ON DELETE CASCADE
            )"""
        )
        profile_columns = {r[1] for r in conn.execute("PRAGMA table_info(case_manager_series_profiles)").fetchall()}
        if "table_columns_json" not in profile_columns:
            conn.execute("ALTER TABLE case_manager_series_profiles ADD COLUMN table_columns_json TEXT DEFAULT '[]'")
        if "table_settings_json" not in profile_columns:
            conn.execute("ALTER TABLE case_manager_series_profiles ADD COLUMN table_settings_json TEXT DEFAULT '{}'")
        if "custom_fields_json" not in profile_columns:
            conn.execute("ALTER TABLE case_manager_series_profiles ADD COLUMN custom_fields_json TEXT DEFAULT '[]'")
        if "public_field_order_json" not in profile_columns:
            conn.execute("ALTER TABLE case_manager_series_profiles ADD COLUMN public_field_order_json TEXT DEFAULT '[]'")
        if "public_field_settings_json" not in profile_columns:
            conn.execute("ALTER TABLE case_manager_series_profiles ADD COLUMN public_field_settings_json TEXT DEFAULT '[]'")
        if "detail_field_mappings_json" not in profile_columns:
            conn.execute("ALTER TABLE case_manager_series_profiles ADD COLUMN detail_field_mappings_json TEXT DEFAULT '[]'")
        conn.execute(
            "UPDATE case_manager_series_profiles SET table_columns_json=? WHERE COALESCE(table_columns_json,'') IN ('','[]')",
            (_default_columns_json(),),
        )
        conn.execute(
            "UPDATE case_manager_series_profiles SET table_settings_json=? WHERE COALESCE(table_settings_json,'') IN ('','{}')",
            (_json(DEFAULT_TABLE_SETTINGS),),
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS case_manager_series_cell_values (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                series_case_id INTEGER NOT NULL,
                child_case_id INTEGER NOT NULL,
                column_key TEXT NOT NULL,
                value_text TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(child_case_id,column_key),
                FOREIGN KEY(series_case_id) REFERENCES case_manager_cases(id) ON DELETE CASCADE,
                FOREIGN KEY(child_case_id) REFERENCES case_manager_cases(id) ON DELETE CASCADE
            )"""
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_series_cells_parent_child ON case_manager_series_cell_values(series_case_id,child_case_id,column_key)")
        conn.execute(
            """CREATE TABLE IF NOT EXISTS case_manager_series_cell_formats (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                series_case_id INTEGER NOT NULL,
                child_case_id INTEGER NOT NULL,
                column_key TEXT NOT NULL,
                format_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(child_case_id,column_key),
                FOREIGN KEY(series_case_id) REFERENCES case_manager_cases(id) ON DELETE CASCADE,
                FOREIGN KEY(child_case_id) REFERENCES case_manager_cases(id) ON DELETE CASCADE
            )"""
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_series_cell_formats_parent_child ON case_manager_series_cell_formats(series_case_id,child_case_id,column_key)")
        conn.execute(
            """CREATE TABLE IF NOT EXISTS case_manager_claims (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                case_id INTEGER NOT NULL,
                parent_claim_id INTEGER,
                claim_mode TEXT NOT NULL DEFAULT 'add',
                claim_code TEXT DEFAULT '',
                claim_text TEXT NOT NULL DEFAULT '',
                amount_text TEXT DEFAULT '',
                currency TEXT DEFAULT 'CNY',
                calculation_basis TEXT DEFAULT '',
                legal_basis TEXT DEFAULT '',
                notes TEXT DEFAULT '',
                sort_order INTEGER DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(case_id) REFERENCES case_manager_cases(id) ON DELETE CASCADE,
                FOREIGN KEY(parent_claim_id) REFERENCES case_manager_claims(id) ON DELETE CASCADE
            )"""
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_claims_case_sort ON case_manager_claims(case_id,sort_order,id)")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_claim_override_unique ON case_manager_claims(case_id,parent_claim_id) WHERE parent_claim_id IS NOT NULL")
        conn.execute(
            """CREATE TABLE IF NOT EXISTS case_manager_milestones (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                case_id INTEGER NOT NULL,
                milestone_type TEXT NOT NULL DEFAULT '自定义',
                title TEXT NOT NULL DEFAULT '',
                milestone_status TEXT NOT NULL DEFAULT 'completed',
                happened_at TEXT DEFAULT '',
                notes TEXT DEFAULT '',
                sort_order INTEGER DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(case_id) REFERENCES case_manager_cases(id) ON DELETE CASCADE
            )"""
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_milestones_case_time ON case_manager_milestones(case_id,happened_at,id)")
        conn.execute(
            """CREATE TABLE IF NOT EXISTS case_manager_series_batches (
                batch_id TEXT PRIMARY KEY,
                series_case_id INTEGER NOT NULL,
                operation TEXT NOT NULL,
                summary_json TEXT DEFAULT '{}',
                created_at TEXT NOT NULL,
                FOREIGN KEY(series_case_id) REFERENCES case_manager_cases(id) ON DELETE CASCADE
            )"""
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS case_manager_series_history (
                history_id INTEGER PRIMARY KEY AUTOINCREMENT,
                series_case_id INTEGER NOT NULL,
                operation TEXT NOT NULL DEFAULT 'excel_import',
                summary_json TEXT NOT NULL DEFAULT '{}',
                snapshot_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY(series_case_id) REFERENCES case_manager_cases(id) ON DELETE CASCADE
            )"""
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_series_history_series_time ON case_manager_series_history(series_case_id,created_at DESC,history_id DESC)")
        conn.commit()
