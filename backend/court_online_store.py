"""Local SQLite schema, remote identity, and reconciliation for Court Online."""
from __future__ import annotations

import datetime as dt
import json
import re
from typing import Any, Callable


def _now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _parse_hearing_at(value: Any) -> str:
    """把官网返回的开庭时间转换为本地时间字符串（YYYY-MM-DD HH:MM）。

    兼容 ISO 8601 带时区/不带时区、以及常见的“2026年4月23日 15:30”等中文格式；
    无法识别时返回空字符串，由调用方决定是否落库。
    """
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        parsed = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone()
        return parsed.strftime("%Y-%m-%d %H:%M")
    except ValueError:
        pass
    match = re.search(r"(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})(?:日)?(?:\s+(\d{1,2})[:点时](\d{1,2})?)?", text)
    if match:
        year, month, day = int(match[1]), int(match[2]), int(match[3])
        hour = int(match[4] or 0)
        minute = int(match[5] or 0)
        try:
            return dt.datetime(year, month, day, hour, minute).strftime("%Y-%m-%d %H:%M")
        except ValueError:
            return ""
    return ""


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _scoped_remote_id(account_id: str, remote_id: Any) -> str:
    """Namespace a remote identifier because different accounts can share it."""
    return f"{account_id}:{str(remote_id)}"


def _canonical_hearing_remote_id(account_id: str, source: str, raw_json: str, fallback: str) -> str:
    """Build one stable local id for a hearing regardless of its import path."""
    try:
        raw = json.loads(raw_json or "{}")
    except (TypeError, ValueError):
        raw = {}
    def raw_value(*keys: str) -> str:
        for key in keys:
            value = raw.get(key) if isinstance(raw, dict) else None
            if value not in (None, ""):
                return str(value)
        return ""
    source = str(source or "")
    if source.startswith("case"):
        category = source.rsplit("_", 1)[-1] if "_" in source else "sp"
        if category not in {"sp", "zx", "pc"}:
            category = "sp"
        remote = raw_value("cbh", "cajbh", "id")
        if remote:
            return _scoped_remote_id(account_id, f"case:{category}:{remote}")
    if source == "kqtbaj":
        remote = raw_value("id", "cbh", "cajbh", "ahdm", "uuid")
        if remote:
            return _scoped_remote_id(account_id, f"kqtbaj:{remote}")
    return _scoped_remote_id(account_id, fallback)


def _merge_duplicate_court_hearings(conn: Any) -> int:
    """Collapse historic duplicate hearings while preserving the useful link/data.

    Older versions formed a hearing id from an already-prefixed case id.  Each
    account switch could add another prefix, making one court event appear two
    or three times.  Equal account/case/time/court rows are the same event.
    """
    groups = conn.execute(
        """SELECT account_id,case_number,case_name,court_name,hearing_at
           FROM case_manager_court_online_hearings
           GROUP BY account_id,case_number,case_name,court_name,hearing_at
           HAVING COUNT(*) > 1"""
    ).fetchall()
    if not groups:
        return 0
    hearing_table_exists = bool(conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='case_manager_hearings'"
    ).fetchone())
    removed = 0
    for group in groups:
        rows = conn.execute(
            """SELECT * FROM case_manager_court_online_hearings
               WHERE account_id=? AND case_number=? AND case_name=? AND court_name=? AND hearing_at=?
               ORDER BY CASE WHEN linked_case_id IS NULL OR linked_case_id=0 THEN 0 ELSE 1 END DESC,
                        datetime(updated_at) DESC,id DESC""",
            tuple(group),
        ).fetchall()
        survivor = dict(rows[0])
        survivor_id = int(survivor["id"])
        linked = next((row["linked_case_id"] for row in rows if row["linked_case_id"]), None)
        canonical = _canonical_hearing_remote_id(
            str(survivor["account_id"]), str(survivor["source"]), str(survivor["raw_json"]), str(survivor["remote_id"]),
        )
        duplicate_ids = [int(row["id"]) for row in rows[1:]]
        if duplicate_ids:
            if hearing_table_exists:
                for duplicate_id in duplicate_ids:
                    conn.execute(
                        "UPDATE OR IGNORE case_manager_hearings SET source_key=? WHERE source_key=?",
                        (f"court-hearing:{survivor_id}", f"court-hearing:{duplicate_id}"),
                    )
            conn.execute(
                f"DELETE FROM case_manager_court_online_hearings WHERE id IN ({','.join('?' for _ in duplicate_ids)})",
                duplicate_ids,
            )
            removed += len(duplicate_ids)
        conn.execute(
            "UPDATE case_manager_court_online_hearings SET remote_id=?,linked_case_id=COALESCE(?,linked_case_id),reminder_recorded=?,updated_at=? WHERE id=?",
            (canonical, linked, max(row["reminder_recorded"] for row in rows), _now(), survivor_id),
        )
    return removed


def _normalize_court_remote_ids(conn: Any) -> int:
    """Finish the account-id migration without displaying duplicate records.

    Court record ids used to be stored as the raw id returned by the website.
    They are now namespaced by account so that two court accounts can safely
    contain the same remote id.  A service update could run in between those
    two conventions, leaving both ``id`` and ``account:id`` for one item.
    Normalize the historic rows on startup and retain the newer scoped row
    where both exist.
    """
    def canonical_id(table: str, account_id: str, remote_id: str, category: Any = "") -> str:
        source = str(remote_id or "")
        account_prefix = f"{account_id}:"
        # A transitional migration prefixed some ids more than once.  Strip
        # only this account's own prefix, never another account's namespace.
        while source.startswith(account_prefix):
            source = source[len(account_prefix):]
        if table == "case_manager_court_online_cases":
            category = str(category or "sp")
            if category not in {"sp", "zx", "pc"}:
                category = "sp"
            while True:
                if source.startswith(account_prefix):
                    source = source[len(account_prefix):]
                    continue
                if source.startswith(("sp:", "zx:", "pc:")):
                    source = source[3:]
                    continue
                break
            source = f"{category}:{source}"
        return _scoped_remote_id(account_id, source)

    tables = (
        ("case_manager_court_online_records", "case_manager_court_online_attachments", "record_id", "kind"),
        ("case_manager_court_online_cases", "", "", ""),
        ("case_manager_court_online_layy", "case_manager_court_online_layy_audits", "layy_id", ""),
        ("case_manager_court_online_hearings", "", "", ""),
    )
    merged = 0
    for table, child_table, child_fk, type_column in tables:
        columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if not {"id", "remote_id", "account_id"}.issubset(columns):
            continue
        rows = conn.execute(
            f"SELECT * FROM {table} WHERE COALESCE(account_id,'')<>'' AND COALESCE(remote_id,'')<>''"
        ).fetchall()
        for source_row in rows:
            source = dict(source_row)
            account_id = str(source["account_id"])
            remote_id = str(source["remote_id"])
            scoped_id = canonical_id(table, account_id, remote_id, source.get("ajlb"))
            if remote_id == scoped_id:
                continue
            target_sql = f"SELECT * FROM {table} WHERE remote_id=?"
            target_params: list[Any] = [scoped_id]
            if type_column:
                target_sql += f" AND {type_column}=?"
                target_params.append(source[type_column])
            target_row = conn.execute(target_sql, target_params).fetchone()
            if not target_row:
                conn.execute(f"UPDATE {table} SET remote_id=? WHERE id=?", (scoped_id, source["id"]))
                continue

            target = dict(target_row)
            if int(target["id"]) == int(source["id"]):
                continue
            # Preserve child rows whenever they do not already exist on the
            # scoped item.  Conflicting child rows are equivalent snapshots and
            # are safely removed with the old parent below.
            if child_table:
                conn.execute(
                    f"UPDATE OR IGNORE {child_table} SET {child_fk}=? WHERE {child_fk}=?",
                    (target["id"], source["id"]),
                )
            updates = ["linked_case_id=COALESCE(linked_case_id, ?)"]
            params: list[Any] = [source.get("linked_case_id")]
            if "first_seen" in columns:
                updates.append(
                    "first_seen=CASE WHEN COALESCE(NULLIF(first_seen,''),'')='' THEN ? "
                    "WHEN ?<>'' AND ?<first_seen THEN ? ELSE first_seen END"
                )
                first_seen = str(source.get("first_seen") or "")
                params.extend([first_seen, first_seen, first_seen, first_seen])
            if table == "case_manager_court_online_layy":
                # Detail calls are deliberately throttled.  Keep an existing
                # legacy detail snapshot if the newly namespaced row has not
                # fetched it yet.
                updates.append(
                    "detail_json=CASE WHEN COALESCE(NULLIF(detail_json,''),'{}')='{}' "
                    "AND COALESCE(NULLIF(?,''),'{}')<>'{}' THEN ? ELSE detail_json END"
                )
                detail_json = str(source.get("detail_json") or "{}")
                params.extend([detail_json, detail_json])
                for field in ("apply_time", "judge", "filing_method", "claim_amount", "lawsuit_request", "case_number"):
                    updates.append(f"{field}=COALESCE(NULLIF({field},''), ?)")
                    params.append(source.get(field) or "")
            params.append(target["id"])
            conn.execute(f"UPDATE {table} SET {', '.join(updates)} WHERE id=?", params)
            conn.execute(f"DELETE FROM {table} WHERE id=?", (source["id"],))
            merged += 1
    return merged


def _merge_duplicate_court_layy(conn: Any) -> int:
    """Merge indistinguishable filing appointments returned under different ids.

    The court service can occasionally return an identical appointment more
    than once with different internal ids.  Keep those ids internally only
    when their business data differs; otherwise one card is enough for the
    user and avoids inflated tab counts.
    """
    rows = [dict(row) for row in conn.execute("SELECT * FROM case_manager_court_online_layy").fetchall()]
    groups: dict[tuple[str, ...], list[dict[str, Any]]] = {}
    identity_fields = (
        "account_id", "category", "court_name", "case_type", "parties", "case_name", "status",
        "cause", "review_comment", "filed_date", "update_date", "applicant", "submit_time",
        "withdraw_time", "material_count", "material_time", "cause_code", "filing_method", "case_number",
    )
    for row in rows:
        key = tuple(str(row.get(field) or "").strip() for field in identity_fields)
        # Do not merge incomplete placeholders that have no meaningful party
        # or case information to establish a business identity.
        if not any(key[index] for index in (3, 4, 5, 10)):
            continue
        groups.setdefault(key, []).append(row)

    removed = 0
    for group in groups.values():
        if len(group) < 2:
            continue
        group.sort(
            key=lambda row: (
                str(row.get("detail_json") or "{}") not in ("", "{}"),
                bool(row.get("linked_case_id")),
                str(row.get("updated_at") or ""),
                int(row["id"]),
            ),
            reverse=True,
        )
        survivor = group[0]
        for duplicate in group[1:]:
            conn.execute(
                "UPDATE OR IGNORE case_manager_court_online_layy_audits SET layy_id=? WHERE layy_id=?",
                (survivor["id"], duplicate["id"]),
            )
            detail_json = str(duplicate.get("detail_json") or "{}")
            conn.execute(
                """UPDATE case_manager_court_online_layy SET
                     linked_case_id=COALESCE(linked_case_id, ?),
                     detail_json=CASE WHEN COALESCE(NULLIF(detail_json,''),'{}')='{}'
                                      AND COALESCE(NULLIF(?,''),'{}')<>'{}' THEN ? ELSE detail_json END,
                     first_seen=CASE WHEN COALESCE(NULLIF(first_seen,''),'')='' THEN ?
                                     WHEN ?<>'' AND ?<first_seen THEN ? ELSE first_seen END
                   WHERE id=?""",
                (
                    duplicate.get("linked_case_id"), detail_json, detail_json,
                    duplicate.get("first_seen") or "", duplicate.get("first_seen") or "",
                    duplicate.get("first_seen") or "", duplicate.get("first_seen") or "", survivor["id"],
                ),
            )
            conn.execute("DELETE FROM case_manager_court_online_layy WHERE id=?", (duplicate["id"],))
            removed += 1
    return removed


def _reconcile_layy_snapshot(
    conn: Any,
    account_id: str,
    remote_ids_by_category: dict[str, set[str]],
) -> int:
    """Remove appointments absent from successfully refreshed official categories.

    The official ``layy`` endpoint is the source of truth for the active
    "我的立案" view. Earlier versions retained every local appointment unless
    the endpoint explicitly returned ``isDel=1``. The site commonly omits
    withdrawn, expired, or otherwise closed appointments from that list
    without returning a tombstone, causing the local view to grow indefinitely.

    Only categories whose request completed successfully are reconciled. That
    means a transient failure for, say, execution cases can never erase their
    cached rows while the successfully returned trial list still mirrors the
    official page.
    """
    categories = [category for category in remote_ids_by_category if category in {"sp", "zx", "pc"}]
    removed = 0
    for category in categories:
        remote_ids = remote_ids_by_category[category]
        clauses = ["account_id=?", "category=?"]
        params: list[Any] = [account_id, category]
        if remote_ids:
            placeholders = ",".join("?" for _ in remote_ids)
            clauses.append(f"remote_id NOT IN ({placeholders})")
            params.extend(sorted(remote_ids))
        where = " AND ".join(clauses)
        stale = conn.execute(
            f"SELECT id FROM case_manager_court_online_layy WHERE {where}", params
        ).fetchall()
        if not stale:
            continue
        stale_ids = [int(row["id"]) for row in stale]
        placeholders = ",".join("?" for _ in stale_ids)
        conn.execute(
            f"DELETE FROM case_manager_court_online_layy_audits WHERE layy_id IN ({placeholders})",
            stale_ids,
        )
        conn.execute(
            f"DELETE FROM case_manager_court_online_layy WHERE id IN ({placeholders})",
            stale_ids,
        )
        removed += len(stale_ids)
    return removed


def ensure_court_online_schema(
    get_db: Callable[[], Any], active_account_id: Callable[[], str],
) -> None:
    with get_db() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS case_manager_court_online_settings (
          id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL DEFAULT 1,
          sync_interval_minutes INTEGER NOT NULL DEFAULT 5,
          auto_login_enabled INTEGER NOT NULL DEFAULT 1, ocr_enabled INTEGER NOT NULL DEFAULT 1,
          session_logged_in_at TEXT DEFAULT '', last_sync_at TEXT DEFAULT '', last_error TEXT DEFAULT '',
          download_directory TEXT DEFAULT '',
          updated_at TEXT NOT NULL
        );
        INSERT OR IGNORE INTO case_manager_court_online_settings(id,updated_at) VALUES(1,datetime('now'));
        CREATE TABLE IF NOT EXISTS case_manager_court_online_records (
          id INTEGER PRIMARY KEY AUTOINCREMENT, remote_id TEXT NOT NULL, kind TEXT NOT NULL,
          title TEXT DEFAULT '', content TEXT DEFAULT '', published_at TEXT DEFAULT '', unread INTEGER NOT NULL DEFAULT 1,
          delivery_status TEXT DEFAULT '', case_number TEXT DEFAULT '', case_name TEXT DEFAULT '', court_name TEXT DEFAULT '',
          case_space_url TEXT DEFAULT '', chat_context_json TEXT DEFAULT '{}', raw_json TEXT DEFAULT '{}',
          linked_case_id INTEGER, stored_at TEXT NOT NULL, updated_at TEXT NOT NULL,
          UNIQUE(kind,remote_id), FOREIGN KEY(linked_case_id) REFERENCES case_manager_cases(id) ON DELETE SET NULL
        );
        CREATE INDEX IF NOT EXISTS idx_court_online_records_kind_date ON case_manager_court_online_records(kind,published_at DESC);
        CREATE TABLE IF NOT EXISTS case_manager_court_online_attachments (
          id INTEGER PRIMARY KEY AUTOINCREMENT, record_id INTEGER NOT NULL, remote_id TEXT NOT NULL,
          filename TEXT NOT NULL, extension TEXT DEFAULT '', source_url TEXT DEFAULT '', staging_path TEXT DEFAULT '',
          size_bytes INTEGER DEFAULT 0, status TEXT NOT NULL DEFAULT 'available', downloaded_at TEXT DEFAULT '', last_error TEXT DEFAULT '',
          UNIQUE(record_id,remote_id), FOREIGN KEY(record_id) REFERENCES case_manager_court_online_records(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS case_manager_court_online_logs (
          id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL, level TEXT NOT NULL, message TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS case_manager_court_online_probe_routes (
          id INTEGER PRIMARY KEY AUTOINCREMENT, method TEXT NOT NULL, url TEXT NOT NULL,
          status INTEGER DEFAULT 0, hit_count INTEGER NOT NULL DEFAULT 1,
          first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, body_keys TEXT DEFAULT '',
          UNIQUE(method,url)
        );
        CREATE TABLE IF NOT EXISTS case_manager_court_online_cases (
          id INTEGER PRIMARY KEY AUTOINCREMENT, remote_id TEXT NOT NULL,
          ajlb TEXT NOT NULL DEFAULT 'sp', case_number TEXT DEFAULT '', case_name TEXT DEFAULT '', cause TEXT DEFAULT '',
          business_type TEXT DEFAULT '', court_name TEXT DEFAULT '', judge TEXT DEFAULT '',
          department TEXT DEFAULT '', stage TEXT DEFAULT '', adjudication TEXT DEFAULT '',
          status INTEGER DEFAULT 0, parties TEXT DEFAULT '', filing_date TEXT DEFAULT '',
          judgment_date TEXT DEFAULT '', update_date TEXT DEFAULT '', raw_json TEXT DEFAULT '{}',
          linked_case_id INTEGER, first_seen TEXT NOT NULL, updated_at TEXT NOT NULL,
          UNIQUE(remote_id), FOREIGN KEY(linked_case_id) REFERENCES case_manager_cases(id) ON DELETE SET NULL
        );
        CREATE TABLE IF NOT EXISTS case_manager_court_online_layy (
          id INTEGER PRIMARY KEY AUTOINCREMENT, remote_id TEXT NOT NULL,
          court_name TEXT DEFAULT '', case_type TEXT DEFAULT '', parties TEXT DEFAULT '',
          case_name TEXT DEFAULT '', status TEXT DEFAULT '', cause TEXT DEFAULT '',
          category TEXT DEFAULT '', review_comment TEXT DEFAULT '', filed_date TEXT DEFAULT '',
          update_date TEXT DEFAULT '', raw_json TEXT DEFAULT '{}',
          linked_case_id INTEGER, first_seen TEXT NOT NULL, updated_at TEXT NOT NULL,
          UNIQUE(remote_id), FOREIGN KEY(linked_case_id) REFERENCES case_manager_cases(id) ON DELETE SET NULL
        );
        CREATE TABLE IF NOT EXISTS case_manager_court_online_layy_audits (
          id INTEGER PRIMARY KEY AUTOINCREMENT, layy_id INTEGER NOT NULL, remote_id TEXT NOT NULL DEFAULT '',
          shjg TEXT DEFAULT '', shjg_text TEXT DEFAULT '', review_comment TEXT DEFAULT '',
          review_time TEXT DEFAULT '', reviewer TEXT DEFAULT '', reviewer_id TEXT DEFAULT '',
          remark_term TEXT DEFAULT '', reject_reason TEXT DEFAULT '', raw_json TEXT DEFAULT '{}',
          created_at TEXT NOT NULL,
          UNIQUE(layy_id, remote_id),
          FOREIGN KEY(layy_id) REFERENCES case_manager_court_online_layy(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS case_manager_court_online_hearings (
          id INTEGER PRIMARY KEY AUTOINCREMENT, remote_id TEXT NOT NULL,
          source TEXT NOT NULL DEFAULT 'case_list', case_number TEXT DEFAULT '',
          case_name TEXT DEFAULT '', court_name TEXT DEFAULT '', hearing_type TEXT DEFAULT '',
          hearing_at TEXT DEFAULT '', location TEXT DEFAULT '', judge TEXT DEFAULT '',
          status TEXT DEFAULT '', raw_json TEXT DEFAULT '{}',
          reminder_recorded INTEGER NOT NULL DEFAULT 0,
          linked_case_id INTEGER, first_seen TEXT NOT NULL, updated_at TEXT NOT NULL,
          UNIQUE(remote_id), FOREIGN KEY(linked_case_id) REFERENCES case_manager_cases(id) ON DELETE SET NULL
        );
        CREATE INDEX IF NOT EXISTS idx_court_online_hearings_at ON case_manager_court_online_hearings(hearing_at);
        """)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(case_manager_court_online_probe_routes)").fetchall()}
        if "body_keys" not in columns:
            conn.execute("ALTER TABLE case_manager_court_online_probe_routes ADD COLUMN body_keys TEXT DEFAULT ''")
        columns = {row[1] for row in conn.execute("PRAGMA table_info(case_manager_court_online_settings)").fetchall()}
        if "download_directory" not in columns:
            conn.execute("ALTER TABLE case_manager_court_online_settings ADD COLUMN download_directory TEXT DEFAULT ''")
        hearing_columns = {row[1] for row in conn.execute("PRAGMA table_info(case_manager_court_online_hearings)")}
        if "reminder_recorded" not in hearing_columns:
            conn.execute("ALTER TABLE case_manager_court_online_hearings ADD COLUMN reminder_recorded INTEGER NOT NULL DEFAULT 0")
        # Separate every account's local records. Existing records are assigned
        # to the account that was already configured before this upgrade.
        legacy_account_id = active_account_id()
        for table in (
            "case_manager_court_online_records", "case_manager_court_online_cases",
            "case_manager_court_online_layy", "case_manager_court_online_hearings",
        ):
            table_columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
            if "account_id" not in table_columns:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN account_id TEXT NOT NULL DEFAULT 'legacy'")
            conn.execute(f"UPDATE {table} SET account_id=? WHERE account_id='' OR account_id='legacy'", (legacy_account_id,))
            conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_account ON {table}(account_id)")
        # “我的案件”在官网区分审判/执行/破产三类：ajlb 列记录类别
        # （sp=审判、zx=执行、pc=破产），remote_id 加类别前缀防止跨类别冲突。
        case_columns = {row[1] for row in conn.execute("PRAGMA table_info(case_manager_court_online_cases)").fetchall()}
        if "ajlb" not in case_columns:
            conn.execute("ALTER TABLE case_manager_court_online_cases ADD COLUMN ajlb TEXT NOT NULL DEFAULT 'sp'")
        # 兼容旧格式数据：官网记录无类别前缀时补上 'sp:' 前缀并标记为审判案件。
        # 若同一条记录已存在带前缀版本（例如运行中的旧服务刚写入的无前缀行），
        # 先删除无前缀副本避免 UNIQUE 冲突，保留带前缀版本。
        conn.execute(
            """DELETE FROM case_manager_court_online_cases
               WHERE ajlb='sp' AND remote_id NOT LIKE 'sp:%' AND remote_id NOT LIKE 'zx:%' AND remote_id NOT LIKE 'pc:%'
                 AND EXISTS (SELECT 1 FROM case_manager_court_online_cases t WHERE t.remote_id='sp:'||case_manager_court_online_cases.remote_id)"""
        )
        conn.execute(
            """UPDATE case_manager_court_online_cases SET remote_id='sp:'||remote_id, ajlb='sp'
               WHERE ajlb='sp' AND remote_id NOT LIKE 'sp:%' AND remote_id NOT LIKE 'zx:%' AND remote_id NOT LIKE 'pc:%'"""
        )
        # 立案预约详情字段：官网列表接口之外，详情接口（layyxq）还返回申请人、
        # 申请/提交时间、承办人、立案方式、标的额、案号等，审核记录单独存子表。
        layy_columns = {row[1] for row in conn.execute("PRAGMA table_info(case_manager_court_online_layy)").fetchall()}
        for name, ddl in {
            "applicant": "TEXT DEFAULT ''",
            "apply_time": "TEXT DEFAULT ''",
            "submit_time": "TEXT DEFAULT ''",
            "judge": "TEXT DEFAULT ''",
            "filing_method": "TEXT DEFAULT ''",
            "claim_amount": "TEXT DEFAULT ''",
            "lawsuit_request": "TEXT DEFAULT ''",
            "case_number": "TEXT DEFAULT ''",
            "cause_code": "TEXT DEFAULT ''",
            "material_count": "INTEGER DEFAULT 0",
            "material_time": "TEXT DEFAULT ''",
            "withdraw_time": "TEXT DEFAULT ''",
            "detail_json": "TEXT DEFAULT '{}'",
        }.items():
            if name not in layy_columns:
                conn.execute(f"ALTER TABLE case_manager_court_online_layy ADD COLUMN {name} {ddl}")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_court_online_layy_category ON case_manager_court_online_layy(category)")
        _normalize_court_remote_ids(conn)
        _merge_duplicate_court_layy(conn)
        _merge_duplicate_court_hearings(conn)
        conn.commit()
