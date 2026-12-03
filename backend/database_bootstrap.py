"""Initialize the Stella schema and backfill legacy state on startup."""

from __future__ import annotations

import datetime
import json

from . import calculator_history, calculator_memos
from . import domain_taxonomy as domain_taxonomy_module
from .ai_strategy import ensure_schema as ensure_ai_strategy_schema
from .domain_classification import LEGAL_DOMAINS_V2, _domain_assignment_state, _normalize_domain_list
from .knowledge_relations import ensure_schema as ensure_relation_schema
from .legal_knowledge import ensure_schema as ensure_knowledge_schema
from .migrations import migrate_database
from .search_index import ensure_articles_fts


def init_db(db_path, get_db):
    # Keep numbered migrations as the schema source of truth while making
    # explicit init_db() calls (including isolated test databases) safe.
    migrate_database(db_path)
    conn = get_db()
    # 创建表
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS articles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            content TEXT NOT NULL,
            summary TEXT,
            domains TEXT DEFAULT '[]',
            source_type TEXT NOT NULL,
            source_url TEXT,
            source_filename TEXT,
            source_hash TEXT UNIQUE,
            created_at TEXT NOT NULL,
            tags TEXT DEFAULT '[]',
            manual_domains TEXT DEFAULT '[]',
            excluded_auto_domains TEXT DEFAULT '[]',
            pinned INTEGER DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS idx_created_at ON articles(created_at);
        CREATE INDEX IF NOT EXISTS idx_pinned ON articles(pinned);
        CREATE INDEX IF NOT EXISTS idx_source_hash ON articles(source_hash);
        CREATE TABLE IF NOT EXISTS notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            article_id INTEGER NOT NULL,
            content TEXT NOT NULL,
            selected_text TEXT,
            selection_anchor TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY (article_id) REFERENCES articles(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_article_id ON notes(article_id);
        CREATE TABLE IF NOT EXISTS case_reading_notes (
            note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
            case_id INTEGER NOT NULL REFERENCES case_manager_cases(id) ON DELETE CASCADE,
            PRIMARY KEY(note_id, case_id)
        );
        CREATE INDEX IF NOT EXISTS idx_case_reading_notes_case ON case_reading_notes(case_id);


        CREATE TABLE IF NOT EXISTS app_preferences (
            preference_key TEXT PRIMARY KEY,
            value_json TEXT NOT NULL DEFAULT 'null',
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS article_paragraphs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            article_id INTEGER NOT NULL,
            paragraph_index INTEGER NOT NULL,
            text TEXT NOT NULL,
            char_start INTEGER DEFAULT 0,
            char_end INTEGER DEFAULT 0,
            heading TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            UNIQUE(article_id, paragraph_index),
            FOREIGN KEY (article_id) REFERENCES articles(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_article_paragraphs_article ON article_paragraphs(article_id);

        CREATE TABLE IF NOT EXISTS research_projects (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            case_id INTEGER,
            name TEXT NOT NULL,
            client TEXT DEFAULT '',
            case_info TEXT DEFAULT '',
            issues TEXT DEFAULT '',
            status TEXT DEFAULT 'active',
            notes TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS research_project_articles (
            project_id INTEGER NOT NULL,
            article_id INTEGER NOT NULL,
            added_from TEXT DEFAULT 'manual',
            created_at TEXT NOT NULL,
            PRIMARY KEY (project_id, article_id),
            FOREIGN KEY (project_id) REFERENCES research_projects(id) ON DELETE CASCADE,
            FOREIGN KEY (article_id) REFERENCES articles(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS research_project_questions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id INTEGER NOT NULL,
            question TEXT NOT NULL,
            answer TEXT DEFAULT '',
            model TEXT DEFAULT '',
            sources_json TEXT DEFAULT '[]',
            cited_sources_json TEXT DEFAULT '[]',
            source_type TEXT DEFAULT '',
            source_ref TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY (project_id) REFERENCES research_projects(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS ai_ask_conversations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            history_key TEXT NOT NULL UNIQUE,
            context_json TEXT DEFAULT 'null',
            filed_case_id INTEGER,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS ai_ask_messages (
            id TEXT PRIMARY KEY,
            conversation_id INTEGER NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            sources_json TEXT DEFAULT 'null',
            cited_sources_json TEXT DEFAULT 'null',
            reasoning TEXT DEFAULT '',
            is_reasoning_model INTEGER DEFAULT 0,
            model TEXT DEFAULT '',
            case_id INTEGER,
            research_question_id INTEGER,
            strategy_version_id INTEGER,
            strategy_version TEXT DEFAULT '',
            strategy_decision_json TEXT DEFAULT 'null',
            created_at_ms INTEGER NOT NULL,
            FOREIGN KEY (conversation_id) REFERENCES ai_ask_conversations(id) ON DELETE CASCADE,
            FOREIGN KEY (research_question_id) REFERENCES research_project_questions(id) ON DELETE SET NULL
        );
        CREATE INDEX IF NOT EXISTS idx_ai_ask_messages_conversation
            ON ai_ask_messages(conversation_id, created_at_ms, id);
        CREATE INDEX IF NOT EXISTS idx_ai_ask_messages_case ON ai_ask_messages(case_id);
        CREATE TABLE IF NOT EXISTS research_project_notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id INTEGER NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (project_id) REFERENCES research_projects(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS research_memos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            question TEXT DEFAULT '',
            markdown TEXT NOT NULL,
            sources_json TEXT DEFAULT '[]',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (project_id) REFERENCES research_projects(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_research_memos_project ON research_memos(project_id);
        CREATE TABLE IF NOT EXISTS case_search_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id INTEGER,
            query TEXT NOT NULL,
            query_plan_json TEXT NOT NULL DEFAULT '{}',
            cases_json TEXT NOT NULL DEFAULT '[]',
            coverage_json TEXT NOT NULL DEFAULT '{}',
            metrics_json TEXT NOT NULL DEFAULT '{}',
            result_markdown TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY (project_id) REFERENCES research_projects(id) ON DELETE SET NULL
        );
        CREATE INDEX IF NOT EXISTS idx_case_search_runs_created ON case_search_runs(created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_case_search_runs_project ON case_search_runs(project_id, created_at DESC);
        CREATE TABLE IF NOT EXISTS research_case_ledgers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id INTEGER NOT NULL,
            title TEXT DEFAULT '',
            content TEXT NOT NULL,
            happened_at TEXT DEFAULT '',
            source_type TEXT DEFAULT '',
            source_id INTEGER,
            created_at TEXT NOT NULL,
            resources_json TEXT NOT NULL DEFAULT '[]',
            updated_at TEXT NOT NULL,
            FOREIGN KEY (project_id) REFERENCES research_projects(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_research_case_ledgers_project ON research_case_ledgers(project_id, happened_at, created_at);
        CREATE TABLE IF NOT EXISTS research_case_memo_entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id INTEGER NOT NULL,
            title TEXT DEFAULT '',
            content TEXT NOT NULL,
            happened_at TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            resources_json TEXT NOT NULL DEFAULT '[]',
            updated_at TEXT NOT NULL,
            FOREIGN KEY (project_id) REFERENCES research_projects(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_research_case_memo_entries_project ON research_case_memo_entries(project_id, happened_at, created_at);

        CREATE TABLE IF NOT EXISTS authority_watch_tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            domains TEXT DEFAULT '[]',
            keywords TEXT DEFAULT '[]',
            sources TEXT DEFAULT '[]',
            frequency_hours INTEGER DEFAULT 24,
            enabled INTEGER DEFAULT 1,
            last_checked_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS authority_watch_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER,
            title TEXT NOT NULL,
            url TEXT NOT NULL,
            source_name TEXT DEFAULT '',
            published_at TEXT DEFAULT '',
            summary TEXT DEFAULT '',
            domain TEXT DEFAULT '',
            content_hash TEXT NOT NULL UNIQUE,
            body_text TEXT DEFAULT '',
            is_read INTEGER DEFAULT 0,
            is_imported INTEGER DEFAULT 0,
            imported_article_id INTEGER,
            is_ignored INTEGER DEFAULT 0,
            created_at TEXT NOT NULL,
            FOREIGN KEY (task_id) REFERENCES authority_watch_tasks(id) ON DELETE SET NULL
        );
        CREATE INDEX IF NOT EXISTS idx_authority_watch_results_task ON authority_watch_results(task_id);
        CREATE TABLE IF NOT EXISTS authority_watch_result_tasks (
            result_id INTEGER NOT NULL,
            task_id INTEGER NOT NULL,
            first_seen_at TEXT NOT NULL,
            PRIMARY KEY (result_id, task_id),
            FOREIGN KEY(result_id) REFERENCES authority_watch_results(id) ON DELETE CASCADE,
            FOREIGN KEY(task_id) REFERENCES authority_watch_tasks(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_watch_result_tasks_task ON authority_watch_result_tasks(task_id, first_seen_at);
        CREATE INDEX IF NOT EXISTS idx_watch_results_inbox ON authority_watch_results(is_read, is_ignored, created_at);
        CREATE TABLE IF NOT EXISTS radar_digests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            digest_date TEXT NOT NULL UNIQUE,
            title TEXT NOT NULL,
            markdown TEXT NOT NULL,
            result_ids_json TEXT DEFAULT '[]',
            task_ids_json TEXT DEFAULT '[]',
            is_read INTEGER DEFAULT 0,
            feishu_status TEXT DEFAULT 'disabled',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS recommendation_feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            article_id INTEGER NOT NULL,
            action TEXT NOT NULL,
            context TEXT DEFAULT 'recommendations',
            recommendation_date TEXT NOT NULL,
            extra_json TEXT DEFAULT '{}',
            created_at TEXT NOT NULL,
            FOREIGN KEY(article_id) REFERENCES articles(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_recommendation_feedback_article ON recommendation_feedback(article_id, recommendation_date);
        CREATE INDEX IF NOT EXISTS idx_recommendation_feedback_action ON recommendation_feedback(action, created_at);

        CREATE TABLE IF NOT EXISTS national_law_articles (
            article_id INTEGER PRIMARY KEY,
            bbbs TEXT NOT NULL UNIQUE,
            official_title TEXT NOT NULL,
            normalized_title TEXT NOT NULL,
            status_code INTEGER,
            status_label TEXT DEFAULT '',
            category TEXT DEFAULT '',
            issuer TEXT DEFAULT '',
            published_at TEXT DEFAULT '',
            effective_at TEXT DEFAULT '',
            official_content_hash TEXT DEFAULT '',
            last_checked_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY(article_id) REFERENCES articles(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_national_law_title ON national_law_articles(normalized_title);
        CREATE INDEX IF NOT EXISTS idx_national_law_checked ON national_law_articles(last_checked_at);

        CREATE TABLE IF NOT EXISTS national_law_update_scans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            mode TEXT NOT NULL DEFAULT 'manual',
            status TEXT NOT NULL DEFAULT 'queued',
            total INTEGER DEFAULT 0,
            processed INTEGER DEFAULT 0,
            pending_matches INTEGER DEFAULT 0,
            updates_found INTEGER DEFAULT 0,
            current_count INTEGER DEFAULT 0,
            failed_count INTEGER DEFAULT 0,
            error TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            started_at TEXT,
            completed_at TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_national_law_scans_created ON national_law_update_scans(created_at DESC);

        CREATE TABLE IF NOT EXISTS national_law_update_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            scan_id INTEGER NOT NULL,
            article_id INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending_match',
            local_title TEXT NOT NULL,
            matched_bbbs TEXT DEFAULT '',
            candidates_json TEXT DEFAULT '[]',
            detail_json TEXT DEFAULT '{}',
            error TEXT DEFAULT '',
            confirmed INTEGER DEFAULT 0,
            action TEXT DEFAULT 'replace',
            applied_article_id INTEGER,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(scan_id, article_id),
            FOREIGN KEY(scan_id) REFERENCES national_law_update_scans(id) ON DELETE CASCADE,
            FOREIGN KEY(article_id) REFERENCES articles(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_national_law_update_items_scan ON national_law_update_items(scan_id, status);

        CREATE TABLE IF NOT EXISTS national_law_update_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            update_item_id INTEGER,
            article_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            content TEXT NOT NULL,
            summary TEXT,
            domains TEXT DEFAULT '[]',
            tags TEXT DEFAULT '[]',
            source_type TEXT NOT NULL,
            source_url TEXT,
            source_filename TEXT,
            source_localpath TEXT,
            source_hash TEXT,
            metadata_json TEXT DEFAULT '{}',
            restored_at TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY(update_item_id) REFERENCES national_law_update_items(id) ON DELETE SET NULL,
            FOREIGN KEY(article_id) REFERENCES articles(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_national_law_snapshots_article ON national_law_update_snapshots(article_id, created_at DESC);

        CREATE TABLE IF NOT EXISTS case_manager_cases (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            case_type TEXT DEFAULT '',
            current_stage TEXT DEFAULT '',
            court_contact TEXT DEFAULT '',
            party_contact TEXT DEFAULT '',
            memo TEXT DEFAULT '',
            source_status TEXT DEFAULT 'active',
            deleted_at TEXT DEFAULT '',
            archived_at TEXT DEFAULT '',
            pinned INTEGER DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(title)
        );
        CREATE TABLE IF NOT EXISTS case_manager_parties (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            case_id INTEGER NOT NULL,
            party_group TEXT NOT NULL DEFAULT 'client',
            role TEXT DEFAULT '',
            name TEXT DEFAULT '',
            credit_code TEXT DEFAULT '',
            sort_order INTEGER DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(case_id, party_group, role, name),
            FOREIGN KEY(case_id) REFERENCES case_manager_cases(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS case_manager_case_numbers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            case_id INTEGER NOT NULL,
            number_type TEXT DEFAULT '',
            case_no TEXT DEFAULT '',
            court TEXT DEFAULT '',
            handler_contact TEXT DEFAULT '',
            sort_order INTEGER DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(case_id, number_type, case_no, court),
            FOREIGN KEY(case_id) REFERENCES case_manager_cases(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS case_manager_hearings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            case_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            reminder_type TEXT DEFAULT '开庭',
            hearing_at TEXT,
            location TEXT DEFAULT '',
            case_no TEXT DEFAULT '',
            court TEXT DEFAULT '',
            court_contact TEXT DEFAULT '',
            party_contact TEXT DEFAULT '',
            notes TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            source_key TEXT UNIQUE,
            FOREIGN KEY(case_id) REFERENCES case_manager_cases(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS case_manager_todos (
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
        );
        CREATE TABLE IF NOT EXISTS case_manager_preservations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            case_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            preservation_type TEXT DEFAULT '',
            asset_content TEXT DEFAULT '',
            start_at TEXT,
            deadline_at TEXT,
            period_years REAL,
            renewal_court TEXT NOT NULL DEFAULT '',
            notes TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            source_key TEXT UNIQUE,
            FOREIGN KEY(case_id) REFERENCES case_manager_cases(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS case_manager_appeals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            case_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            appeal_type TEXT DEFAULT '',
            start_at TEXT,
            period_days INTEGER,
            deadline_at TEXT,
            case_no TEXT DEFAULT '',
            court TEXT DEFAULT '',
            court_contact TEXT DEFAULT '',
            party_contact TEXT DEFAULT '',
            notes TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            source_key TEXT UNIQUE,
            FOREIGN KEY(case_id) REFERENCES case_manager_cases(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS case_manager_import_batches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            imported_at TEXT NOT NULL,
            file_names TEXT DEFAULT '[]',
            summary_json TEXT DEFAULT '{}'
        );
        CREATE TABLE IF NOT EXISTS case_manager_calendar_settings (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            enabled INTEGER DEFAULT 0,
            calendar_name TEXT DEFAULT '案件管理提醒',
            todo_reminder_days TEXT DEFAULT '[0]',
            todo_reminder_time TEXT DEFAULT '',
            hearing_reminder_days TEXT DEFAULT '[30, 15, 10, 5]',
            hearing_reminder_time TEXT DEFAULT '09:00',
            preservation_reminder_days TEXT DEFAULT '[45, 30, 15, 10, 5]',
            preservation_reminder_time TEXT DEFAULT '09:00',
            appeal_reminder_days TEXT DEFAULT '[30, 15, 10, 5]',
            appeal_reminder_time TEXT DEFAULT '09:00',
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS case_manager_calendar_sync (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            item_type TEXT NOT NULL,
            item_id INTEGER NOT NULL,
            calendar_uid TEXT DEFAULT '',
            calendar_name TEXT DEFAULT '',
            event_title TEXT DEFAULT '',
            event_start TEXT DEFAULT '',
            event_end TEXT DEFAULT '',
            reminder_days TEXT DEFAULT '[]',
            status TEXT DEFAULT 'pending',
            last_error TEXT DEFAULT '',
            synced_at TEXT,
            updated_at TEXT NOT NULL,
            UNIQUE(item_type, item_id)
        );
        CREATE TABLE IF NOT EXISTS case_manager_audit_logs (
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
        );
        CREATE INDEX IF NOT EXISTS idx_case_manager_cases_updated ON case_manager_cases(updated_at);
        CREATE INDEX IF NOT EXISTS idx_case_manager_hearings_at ON case_manager_hearings(hearing_at);
        CREATE INDEX IF NOT EXISTS idx_case_manager_todos_remind_at ON case_manager_todos(remind_at);
        CREATE INDEX IF NOT EXISTS idx_case_manager_preservations_deadline ON case_manager_preservations(deadline_at);
        CREATE INDEX IF NOT EXISTS idx_case_manager_appeals_deadline ON case_manager_appeals(deadline_at);
        CREATE INDEX IF NOT EXISTS idx_case_manager_audit_case_time ON case_manager_audit_logs(case_id, created_at DESC, id DESC);
    """)

    # 专业领域既包含自动分类结果，也允许用户手动增删。二者必须分开保存，
    # 否则服务器启动时的自动重分类会覆盖用户选择。
    article_cols = {c[1] for c in conn.execute("PRAGMA table_info(articles)").fetchall()}
    domain_metadata_needs_backfill = False
    if 'manual_domains' not in article_cols:
        conn.execute("ALTER TABLE articles ADD COLUMN manual_domains TEXT DEFAULT '[]'")
        domain_metadata_needs_backfill = True
    if 'excluded_auto_domains' not in article_cols:
        conn.execute("ALTER TABLE articles ADD COLUMN excluded_auto_domains TEXT DEFAULT '[]'")
        domain_metadata_needs_backfill = True
    migration_key = "article_domain_metadata_v1"
    migration_done = conn.execute(
        "SELECT 1 FROM app_preferences WHERE preference_key = ?", (migration_key,)
    ).fetchone()
    if not migration_done:
        # A marker makes the migration resumable if a previous startup added the
        # columns but stopped before article data had been backfilled.
        domain_metadata_needs_backfill = True
    ensure_knowledge_schema(conn)
    ensure_relation_schema(conn)
    ensure_ai_strategy_schema(conn)
    ai_message_columns = {row[1] for row in conn.execute("PRAGMA table_info(ai_ask_messages)").fetchall()}
    for name, ddl in (
        ("strategy_version_id", "INTEGER"),
        ("strategy_version", "TEXT DEFAULT ''"),
        ("strategy_decision_json", "TEXT DEFAULT 'null'"),
    ):
        if name not in ai_message_columns:
            conn.execute(f"ALTER TABLE ai_ask_messages ADD COLUMN {name} {ddl}")

    cursor = conn.cursor()

    cursor.execute("PRAGMA table_info(authority_watch_tasks)")
    watch_columns = {column[1] for column in cursor.fetchall()}
    for name, ddl in {
        "next_run_at": "TEXT",
        "last_status": "TEXT DEFAULT 'idle'",
        "last_error": "TEXT DEFAULT ''",
        "last_digest_at": "TEXT",
        "delivery_channels": "TEXT DEFAULT '[\"in_app\"]'",
        "search_config": "TEXT DEFAULT '{}'",
    }.items():
        if name not in watch_columns:
            conn.execute(f"ALTER TABLE authority_watch_tasks ADD COLUMN {name} {ddl}")
    cursor.execute("PRAGMA table_info(authority_watch_results)")
    result_columns = {column[1] for column in cursor.fetchall()}
    if "verification_level" not in result_columns:
        conn.execute("ALTER TABLE authority_watch_results ADD COLUMN verification_level TEXT DEFAULT 'source_verified'")

    cursor.execute("PRAGMA table_info(research_projects)")
    research_project_columns = [column[1] for column in cursor.fetchall()]
    if "case_id" not in research_project_columns:
        conn.execute("ALTER TABLE research_projects ADD COLUMN case_id INTEGER")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_research_projects_case ON research_projects(case_id)")

    cursor.execute("PRAGMA table_info(research_project_questions)")
    research_question_columns = {column[1] for column in cursor.fetchall()}
    if "reasoning" not in research_question_columns:
        conn.execute("ALTER TABLE research_project_questions ADD COLUMN reasoning TEXT DEFAULT ''")
    if "is_reasoning_model" not in research_question_columns:
        conn.execute("ALTER TABLE research_project_questions ADD COLUMN is_reasoning_model INTEGER DEFAULT 0")
    if "source_type" not in research_question_columns:
        conn.execute("ALTER TABLE research_project_questions ADD COLUMN source_type TEXT DEFAULT ''")
    if "source_ref" not in research_question_columns:
        conn.execute("ALTER TABLE research_project_questions ADD COLUMN source_ref TEXT DEFAULT ''")
    conn.execute(
        """CREATE UNIQUE INDEX IF NOT EXISTS idx_research_questions_source_ref
           ON research_project_questions(project_id, source_ref)
           WHERE source_ref<>''"""
    )

    cursor.execute("PRAGMA table_info(case_manager_todos)")
    todo_columns = {column[1] for column in cursor.fetchall()}
    if "completed_at" not in todo_columns:
        conn.execute("ALTER TABLE case_manager_todos ADD COLUMN completed_at TEXT DEFAULT ''")
    if "completed_ledger_id" not in todo_columns:
        conn.execute("ALTER TABLE case_manager_todos ADD COLUMN completed_ledger_id INTEGER")
    if "recurrence" not in todo_columns:
        conn.execute("ALTER TABLE case_manager_todos ADD COLUMN recurrence TEXT DEFAULT ''")

    cursor.execute("PRAGMA table_info(case_manager_cases)")
    case_manager_case_columns = {column[1] for column in cursor.fetchall()}
    if "current_stage" not in case_manager_case_columns:
        conn.execute("ALTER TABLE case_manager_cases ADD COLUMN current_stage TEXT DEFAULT ''")
    conn.execute(
        """UPDATE case_manager_cases
           SET current_stage=COALESCE((
               SELECT n.number_type FROM case_manager_case_numbers n
               WHERE n.case_id=case_manager_cases.id AND COALESCE(n.number_type, '')<>''
               ORDER BY n.sort_order DESC,n.id DESC LIMIT 1
           ), '')
           WHERE COALESCE(current_stage, '')=''"""
    )
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS research_case_ledgers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id INTEGER NOT NULL,
            title TEXT DEFAULT '',
            content TEXT NOT NULL,
            happened_at TEXT DEFAULT '',
            source_type TEXT DEFAULT '',
            source_id INTEGER,
            created_at TEXT NOT NULL,
            resources_json TEXT NOT NULL DEFAULT '[]',
            updated_at TEXT NOT NULL,
            FOREIGN KEY (project_id) REFERENCES research_projects(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_research_case_ledgers_project ON research_case_ledgers(project_id, happened_at, created_at);
        CREATE TABLE IF NOT EXISTS research_case_memo_entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id INTEGER NOT NULL,
            title TEXT DEFAULT '',
            content TEXT NOT NULL,
            happened_at TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            resources_json TEXT NOT NULL DEFAULT '[]',
            updated_at TEXT NOT NULL,
            FOREIGN KEY (project_id) REFERENCES research_projects(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_research_case_memo_entries_project ON research_case_memo_entries(project_id, happened_at, created_at);
    """)
    calculator_history.add_schema(conn)
    calculator_memos.add_schema(conn)
    cursor.execute("PRAGMA table_info(research_case_ledgers)")
    research_ledger_columns = {column[1] for column in cursor.fetchall()}
    if "source_type" not in research_ledger_columns:
        conn.execute("ALTER TABLE research_case_ledgers ADD COLUMN source_type TEXT DEFAULT ''")
    if "source_id" not in research_ledger_columns:
        conn.execute("ALTER TABLE research_case_ledgers ADD COLUMN source_id INTEGER")
    conn.execute(
        """CREATE UNIQUE INDEX IF NOT EXISTS idx_research_case_ledgers_source
           ON research_case_ledgers(source_type, source_id)
           WHERE COALESCE(source_type, '')<>'' AND source_id IS NOT NULL"""
    )

    # 将旧版“权威来源监控”的结果无损接入雷达关联表。结果仍只保留一份，
    # 这里只补充它最初所属的任务，避免升级后历史情报在收件箱中消失。
    conn.execute("DELETE FROM authority_watch_result_tasks WHERE result_id NOT IN (SELECT id FROM authority_watch_results) OR task_id NOT IN (SELECT id FROM authority_watch_tasks)")
    conn.execute(
        """INSERT OR IGNORE INTO authority_watch_result_tasks (result_id, task_id, first_seen_at)
           SELECT id, task_id, created_at FROM authority_watch_results
           WHERE task_id IS NOT NULL"""
    )

    # 检查并添加 selected_text 列到 notes 表（如果不存在）
    cursor.execute("PRAGMA table_info(notes)")
    note_columns = [column[1] for column in cursor.fetchall()]
    if 'selected_text' not in note_columns:
        conn.execute("ALTER TABLE notes ADD COLUMN selected_text TEXT")
    if 'selection_anchor' not in note_columns:
        conn.execute("ALTER TABLE notes ADD COLUMN selection_anchor TEXT")

    # 检查并添加 source_localpath 列（如果不存在）
    cursor.execute("PRAGMA table_info(articles)")
    columns = [column[1] for column in cursor.fetchall()]
    if 'source_localpath' not in columns:
        conn.execute("ALTER TABLE articles ADD COLUMN source_localpath TEXT")

    # 检查并添加 pinned 列（如果不存在）
    if 'pinned' not in columns:
        conn.execute("ALTER TABLE articles ADD COLUMN pinned INTEGER DEFAULT 0")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_pinned ON articles(pinned)")

    # ── 三层结构表 ──
    # tag_categories：二级目录（标签组容器，用户可新建）
    # tag_groups：三级目录（具体标签，隶属于某个 tag_category）
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS tag_categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            sort_order INTEGER DEFAULT 0,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS tag_groups (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            category_id INTEGER NOT NULL DEFAULT 1,
            sort_order INTEGER DEFAULT 0,
            created_at TEXT NOT NULL,
            UNIQUE(name, category_id)
        );
    """)

    # 迁移：检查 tag_groups 是否有 category_id 列
    tg_cols = [c[1] for c in conn.execute("PRAGMA table_info(tag_groups)").fetchall()]
    if 'category_id' not in tg_cols:
        conn.execute("ALTER TABLE tag_groups ADD COLUMN category_id INTEGER NOT NULL DEFAULT 1")

    # ── 文章×标签组置顶关联表 ──
    # 用于实现：同一篇文章在不同标签组下可以有不同的置顶状态
    conn.execute("""
        CREATE TABLE IF NOT EXISTS article_tag_pins (
            article_id INTEGER NOT NULL,
            tag_group_id INTEGER NOT NULL,
            pinned INTEGER DEFAULT 1,
            PRIMARY KEY (article_id, tag_group_id)
        )
    """)

    # ── 文章×列表置顶关联表 ──
    # 用于实现：置顶只在当前文章列表生效（领域/作者/自定义标签/二级目录/全部知识等互不影响）
    conn.execute("""
        CREATE TABLE IF NOT EXISTS article_list_pins (
            article_id INTEGER NOT NULL,
            list_key TEXT NOT NULL,
            pinned INTEGER DEFAULT 1,
            PRIMARY KEY (article_id, list_key)
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_article_list_pins_key ON article_list_pins(list_key)")
    # 兼容历史数据：旧的标签组置顶迁移到通用列表置顶；旧全局置顶只保留在“全部知识”列表中。
    conn.execute("""
        INSERT OR IGNORE INTO article_list_pins (article_id, list_key, pinned)
        SELECT article_id, 'tag_group:' || tag_group_id, pinned
        FROM article_tag_pins
    """)
    conn.execute("""
        INSERT OR IGNORE INTO article_list_pins (article_id, list_key, pinned)
        SELECT id, 'view:all', pinned
        FROM articles
        WHERE pinned = 1
    """)

    ensure_articles_fts(conn)
    domain_taxonomy_module.ensure_article_triggers(conn)
    domain_taxonomy_module.ensure_roots(conn, LEGAL_DOMAINS_V2)
    from .health_maintenance import install_relation_revisions
    install_relation_revisions(conn)

    now = datetime.datetime.now().isoformat()

    # Legacy provenance backfill runs only once. Ongoing classification is
    # handled by the durable article queue so AI and manual choices survive a restart.
    try:
        all_articles = conn.execute(
            "SELECT id, title, content, domains, manual_domains, excluded_auto_domains FROM articles"
        ).fetchall() if domain_metadata_needs_backfill else []
        updated_count = 0

        for art in all_articles:
            title = art["title"] or ""
            content = art["content"] or ""
            # 将标题放在最前面，使标题区权重生效
            full_text = title + " " + content

            new_domains, manual_domains, excluded_domains = _domain_assignment_state(
                full_text,
                selected_domains=art["domains"] if domain_metadata_needs_backfill else None,
                manual_domains=art["manual_domains"],
                excluded_auto_domains=art["excluded_auto_domains"],
                migrate_legacy=domain_metadata_needs_backfill,
            )
            old_domains = _normalize_domain_list(art["domains"])

            if domain_metadata_needs_backfill or new_domains != old_domains:
                conn.execute(
                    """UPDATE articles
                       SET domains = ?, manual_domains = ?, excluded_auto_domains = ?
                       WHERE id = ?""",
                    (
                        json.dumps(new_domains, ensure_ascii=False),
                        json.dumps(manual_domains, ensure_ascii=False),
                        json.dumps(excluded_domains, ensure_ascii=False),
                        art["id"],
                    )
                )
                updated_count += 1

        if updated_count:
            print(f"[init_db] 域重分类完成，更新了 {updated_count} 篇文章（已保留人工领域）")
        if domain_metadata_needs_backfill:
            conn.execute(
                """INSERT OR REPLACE INTO app_preferences
                   (preference_key, value_json, updated_at) VALUES (?, 'true', ?)""",
                (migration_key, datetime.datetime.now().isoformat())
            )
    except Exception as e:
        print(f"[init_db] 自动打标异常: {e}")

    conn.commit()
    conn.close()
