"""iCloud reminder rules, sync records, and the macOS calendar and contacts adapters."""

from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import tempfile
from contextlib import nullcontext
from pathlib import Path
from threading import RLock
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException

from .case_manager_values import norm, now_iso, parse_date, parse_datetime, row_dict
from .judicial_messages import judgment_reminder_status
from .native_helpers import macos_helper


DEFAULT_CALENDAR_NAME = "案件管理提醒"
ICLOUD_CALENDAR_SOURCE = "iCloud"
CALENDAR_BRIDGE = Path(__file__).with_name("calendar_bridge.swift")
CALENDAR_BRIDGE_BINARY = Path(__file__).resolve().parent.parent / "dist" / "Stella.app" / "Contents" / "MacOS" / "APEXCalendarBridge"
LEGACY_CALENDAR_BRIDGE_BINARY = Path(__file__).resolve().parent.parent / "dist" / "APEX.app" / "Contents" / "MacOS" / "APEXCalendarBridge"
CONTACTS_BRIDGE = Path(__file__).with_name("contacts_bridge.swift")
BASE_REMINDER_DAYS = [30, 15, 10, 5]
PRESERVATION_REMINDER_DAYS = [45, 30, 15, 10, 5]
DEFAULT_REMINDER_TIME = "09:00"
TODO_RECURRENCE_OPTIONS = {
    "": "不重复",
    "weekly": "每星期",
    "semimonthly": "每半个月",
    "monthly": "每月",
    "bimonthly": "每两个月",
    "quarterly": "每三个月",
    "semiannual": "每半年",
}
CALENDAR_RULE_DEFAULTS = {
    "todo": {"days": [0], "time": ""},
    "hearing": {"days": BASE_REMINDER_DAYS, "time": DEFAULT_REMINDER_TIME},
    "preservation": {"days": PRESERVATION_REMINDER_DAYS, "time": DEFAULT_REMINDER_TIME},
    "appeal": {"days": BASE_REMINDER_DAYS, "time": DEFAULT_REMINDER_TIME},
}


def normalize_todo_recurrence(value: Any) -> str:
    recurrence = norm(value).lower()
    if recurrence not in TODO_RECURRENCE_OPTIONS:
        raise HTTPException(status_code=400, detail="待办重复提醒方式无效")
    return recurrence


def script_quote(value: str) -> str:
    return '"' + (value or "").replace("\\", "\\\\").replace('"', '\\"') + '"'


def parse_reminder_days(value: Any, fallback: List[int]) -> List[int]:
    raw = value
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            raw = [part.strip() for part in raw.replace("，", ",").split(",")]
    if isinstance(raw, (int, float)):
        raw = [raw]
    if not isinstance(raw, list):
        raw = fallback
    days: List[int] = []
    for item in raw:
        try:
            day = int(float(item))
        except (TypeError, ValueError):
            continue
        if 0 <= day <= 365 and day not in days:
            days.append(day)
    return sorted(days, reverse=True) or fallback


def parse_reminder_time(value: Any, fallback: str = DEFAULT_REMINDER_TIME) -> dt.time:
    text = norm(value) or fallback
    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            parsed = dt.datetime.strptime(text, fmt)
            return dt.time(parsed.hour, parsed.minute)
        except ValueError:
            pass
    return dt.time(9, 0)


def calendar_rule(settings: Dict[str, Any], item_type: str) -> Dict[str, Any]:
    fallback = CALENDAR_RULE_DEFAULTS.get(item_type, CALENDAR_RULE_DEFAULTS["hearing"])
    return {
        "days": parse_reminder_days(settings.get(f"{item_type}_reminder_days"), fallback["days"]),
        "time": parse_reminder_time(settings.get(f"{item_type}_reminder_time"), fallback["time"]),
    }


def applescript_date(var_name: str, value: dt.datetime) -> str:
    month_names = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
    return "\n".join([
        f"set {var_name} to current date",
        f"set year of {var_name} to {value.year}",
        f"set month of {var_name} to {month_names[value.month - 1]}",
        f"set day of {var_name} to {value.day}",
        f"set time of {var_name} to {value.hour * 3600 + value.minute * 60 + value.second}",
    ])


def run_osascript(script: str) -> str:
    try:
        proc = subprocess.run(["osascript", "-e", script], text=True, capture_output=True, timeout=30)
    except FileNotFoundError:
        raise HTTPException(status_code=500, detail="当前系统不支持 osascript，无法同步苹果日历")
    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=500, detail="日历同步超时，请确认日历 App 可正常打开")
    if proc.returncode != 0:
        message = (proc.stderr or proc.stdout or "日历同步失败").strip()
        raise HTTPException(status_code=500, detail=message)
    return (proc.stdout or "").strip()


def run_calendar_bridge(command: str, *args: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    bridge_binary = macos_helper('APEXCalendarBridge') or next((path for path in (CALENDAR_BRIDGE_BINARY, LEGACY_CALENDAR_BRIDGE_BINARY) if path.exists()), None)
    if not CALENDAR_BRIDGE.exists() and bridge_binary is None:
        raise HTTPException(status_code=500, detail="日历同步桥接程序不存在")
    payload_path = ""
    try:
        if bridge_binary is not None:
            # The helper lives inside the signed app bundle, so macOS can
            # retain consent under the unchanged bundle identifier.
            bridge_prefix = [str(bridge_binary), command]
        else:
            module_cache = Path(os.environ.get('LEGAL_KB_RUNTIME_DIR', str(CALENDAR_BRIDGE.parent.parent))) / ".swift-module-cache"
            module_cache.mkdir(parents=True, exist_ok=True)
            bridge_prefix = ["swift", "-module-cache-path", str(module_cache), str(CALENDAR_BRIDGE), command]
        bridge_args = [*bridge_prefix, *args]
        if payload is not None:
            with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as fh:
                json.dump(payload, fh, ensure_ascii=False)
                payload_path = fh.name
            bridge_args = [*bridge_prefix, payload_path, *args]
        proc = subprocess.run(bridge_args, text=True, capture_output=True, timeout=90)
    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=500, detail="iCloud 日历同步超时，请确认日历 App 和 iCloud 日历可正常访问")
    finally:
        if payload_path:
            try:
                Path(payload_path).unlink()
            except OSError:
                pass
    raw = (proc.stdout or proc.stderr or "").strip()
    try:
        data = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        data = {"ok": False, "error": raw or "无法解析日历同步结果"}
    if proc.returncode != 0 or not data.get("ok"):
        raise HTTPException(status_code=500, detail=data.get("error") or raw or "iCloud 日历同步失败")
    return data


def sync_icloud_contact(payload: Dict[str, Any]) -> Dict[str, Any]:
    from .platform_capabilities import enabled
    if not enabled('icloud_contacts'):
        raise HTTPException(status_code=501, detail='Windows 版不提供 iCloud 通讯录同步')
    bundled_binary = macos_helper('APEXContactsBridge')
    if bundled_binary is None and not CONTACTS_BRIDGE.exists():
        raise HTTPException(status_code=500, detail="通讯录同步桥接程序不存在")
    payload_path = ""
    try:
        cache_root = Path(os.environ.get('LEGAL_KB_RUNTIME_DIR', str(CONTACTS_BRIDGE.parent.parent)))
        module_cache = cache_root / ".swift-module-cache"
        module_cache.mkdir(parents=True, exist_ok=True)
        binary_dir = cache_root / ".swift-bin"
        binary_dir.mkdir(parents=True, exist_ok=True)
        binary_path = bundled_binary or binary_dir / "contacts_bridge"
        if bundled_binary is None and (not binary_path.exists() or binary_path.stat().st_mtime < CONTACTS_BRIDGE.stat().st_mtime):
            compile_proc = subprocess.run(
                ["xcrun", "swiftc", "-module-cache-path", str(module_cache), str(CONTACTS_BRIDGE), "-o", str(binary_path)],
                text=True, capture_output=True, timeout=90,
            )
            if compile_proc.returncode != 0:
                compile_error = (compile_proc.stderr or compile_proc.stdout or "通讯录桥接程序编译失败").strip()
                raise HTTPException(status_code=500, detail=compile_error)
        with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as fh:
            json.dump(payload, fh, ensure_ascii=False)
            payload_path = fh.name
        proc = subprocess.run(
            [str(binary_path), payload_path],
            text=True, capture_output=True, timeout=90,
        )
    except FileNotFoundError:
        raise HTTPException(status_code=500, detail="当前系统缺少 Swift 编译工具，无法同步 iCloud 通讯录")
    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=500, detail="iCloud 通讯录同步超时，请确认通讯录和 iCloud 可正常访问")
    finally:
        if payload_path:
            try:
                Path(payload_path).unlink()
            except OSError:
                pass
    raw = (proc.stdout or proc.stderr or "").strip()
    try:
        data = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        data = {"ok": False, "error": raw or "无法解析通讯录同步结果"}
    if proc.returncode != 0 or not data.get("ok"):
        raise HTTPException(status_code=500, detail=data.get("error") or raw or "iCloud 通讯录同步失败")
    return data


def calendar_prelude(target_calendar: str) -> List[str]:
    return [
        "set targetCalendar to missing value",
        "repeat with candidateCalendar in calendars",
        f"  if (name of candidateCalendar as text) is {script_quote(target_calendar)} then",
        "    set targetCalendar to candidateCalendar",
        "    exit repeat",
        "  end if",
        "end repeat",
        "if targetCalendar is missing value then",
        f"  error {script_quote(f'未找到名为“{target_calendar}”的日历。请先在 macOS 日历 App 的 iCloud 分组下创建该日历，或在页面选择已有 iCloud 日历。')}",
        "end if",
    ]


def calendar_names_via_applescript() -> List[str]:
    script = "\n".join([
        'tell application "Calendar"',
        'set output to ""',
        'repeat with c in calendars',
        '  set output to output & (name of c as text) & linefeed',
        'end repeat',
        'return output',
        'end tell',
    ])
    out = run_osascript(script)
    return [line.strip() for line in out.splitlines() if line.strip()]


def create_calendar_event_via_applescript(target_calendar: str, spec: Dict[str, Any]) -> str:
    script_lines = [
        'tell application "Calendar"',
        *calendar_prelude(target_calendar),
        applescript_date("eventStart", spec["start"]),
        applescript_date("eventEnd", spec["end"]),
        f"set newEvent to make new event at end of events of targetCalendar with properties {{summary:{script_quote(spec['title'])}, start date:eventStart, end date:eventEnd, description:{script_quote(spec['description'])}}}",
    ]
    for idx, alarm_at in enumerate(spec["alarms"], start=1):
        script_lines.append(applescript_date(f"alarmDate{idx}", alarm_at))
        script_lines.append(f"make new display alarm at end of display alarms of newEvent with properties {{trigger date:alarmDate{idx}}}")
    script_lines.extend(["set uidValue to uid of newEvent", "return uidValue", "end tell"])
    return run_osascript("\n".join(script_lines))


def default_calendar_settings(stamp: str = "") -> Dict[str, Any]:
    return {
        "id": 1,
        "enabled": 0,
        "calendar_name": DEFAULT_CALENDAR_NAME,
        "todo_reminder_days": "[0]",
        "todo_reminder_time": "",
        "hearing_reminder_days": json.dumps(BASE_REMINDER_DAYS),
        "hearing_reminder_time": DEFAULT_REMINDER_TIME,
        "preservation_reminder_days": json.dumps(PRESERVATION_REMINDER_DAYS),
        "preservation_reminder_time": DEFAULT_REMINDER_TIME,
        "appeal_reminder_days": json.dumps(BASE_REMINDER_DAYS),
        "appeal_reminder_time": DEFAULT_REMINDER_TIME,
        "updated_at": stamp,
    }


def calendar_item_is_pending(item_type: str, item: Dict[str, Any]) -> bool:
    if item_type == "todo":
        if norm(item.get("status")) == "completed":
            return False
        start = parse_datetime(item.get("remind_at"))
        if normalize_todo_recurrence(item.get("recurrence")):
            return bool(start)
        return bool(start and start >= dt.datetime.now())
    if item_type == "hearing":
        start = parse_datetime(item.get("hearing_at"))
        return bool(start and start >= dt.datetime.now())
    status = judgment_reminder_status(item) if item_type == "appeal" else ""
    due = parse_date(item.get("start_at") if status else item.get("deadline_at"))
    return bool(due and due >= dt.date.today())


def delete_calendar_event(uid: str, calendar_name: str) -> None:
    from .platform_capabilities import enabled
    if not enabled('icloud_calendar'):
        return
    if not uid:
        return
    try:
        run_calendar_bridge("delete", uid)
        return
    except HTTPException:
        # Existing records may contain Calendar.app's UID instead of
        # EventKit's identifier, so retain the legacy cleanup fallback.
        pass
    script = f"""
tell application "Calendar"
  repeat with candidateCalendar in calendars
    try
      delete (first event of candidateCalendar whose uid is {script_quote(uid)})
    end try
  end repeat
end tell
"""
    run_osascript(script)


def calendar_item_label(item_type: str, item: Dict[str, Any]) -> str:
    label = {"todo": "待办", "hearing": "开庭", "preservation": "财产保全", "appeal": "上诉/异议"}.get(item_type, item_type)
    if item_type == "appeal":
        label = judgment_reminder_status(item) or label
    title = norm(item.get("title")) or f"记录 {item.get('id')}"
    return f"{label}：{title}"


class CaseCalendar:
    def __init__(self, get_db):
        self.get_db = get_db
        self.preservation_sync_lock = RLock()

    def _sync_lock(self, item_type: str):
        return self.preservation_sync_lock if item_type == "preservation" else nullcontext()

    def calendar_settings(self) -> Dict[str, Any]:
        with self.get_db() as conn:
            row = conn.execute("SELECT * FROM case_manager_calendar_settings WHERE id=1").fetchone()
            if row:
                data = default_calendar_settings()
                data.update(row_dict(row))
                return data
            stamp = now_iso()
            conn.execute(
                """INSERT OR IGNORE INTO case_manager_calendar_settings
                   (id, enabled, calendar_name, hearing_reminder_days, hearing_reminder_time,
                    preservation_reminder_days, preservation_reminder_time,
                    appeal_reminder_days, appeal_reminder_time, updated_at)
                   VALUES (1, 0, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    DEFAULT_CALENDAR_NAME,
                    json.dumps(BASE_REMINDER_DAYS),
                    DEFAULT_REMINDER_TIME,
                    json.dumps(PRESERVATION_REMINDER_DAYS),
                    DEFAULT_REMINDER_TIME,
                    json.dumps(BASE_REMINDER_DAYS),
                    DEFAULT_REMINDER_TIME,
                    stamp,
                ),
            )
            conn.commit()
        return default_calendar_settings(stamp)

    def calendar_item(self, item_type: str, item_id: int) -> Optional[Dict[str, Any]]:
        if item_type == "todo":
            sql = """SELECT t.* FROM case_manager_todos t LEFT JOIN case_manager_cases c ON c.id=t.case_id
                     WHERE (t.case_id IS NULL OR c.id IS NOT NULL) AND t.id=? AND COALESCE(t.status, 'pending')<>'completed'
                       AND COALESCE(c.source_status, 'active')='active'"""
        elif item_type == "hearing":
            sql = """SELECT h.* FROM case_manager_hearings h JOIN case_manager_cases c ON c.id=h.case_id
                     WHERE h.id=? AND COALESCE(c.source_status, 'active')='active'"""
        elif item_type == "preservation":
            sql = """SELECT p.* FROM case_manager_preservations p JOIN case_manager_cases c ON c.id=p.case_id
                     WHERE p.id=? AND COALESCE(c.source_status, 'active')='active'"""
        elif item_type == "appeal":
            sql = """SELECT a.* FROM case_manager_appeals a JOIN case_manager_cases c ON c.id=a.case_id
                     WHERE a.id=? AND COALESCE(c.source_status, 'active')='active'"""
        else:
            return None
        with self.get_db() as conn:
            row = conn.execute(sql, (item_id,)).fetchone()
            return row_dict(row) if row else None

    def calendar_event_spec(self, item_type: str, item: Dict[str, Any], settings: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
        settings = settings or self.calendar_settings()
        rule = calendar_rule(settings, item_type)
        alarm_time = rule["time"]
        if item_type == "todo":
            start = parse_datetime(item.get("remind_at"))
            if not start:
                return None
            end = start + dt.timedelta(minutes=30)
            title = f"待办：{item.get('todo_title') or item.get('title') or ''}"
            details = [item.get("title") or "", item.get("notes") or ""]
            # An empty rule time preserves the original todo reminder hour.
            if not norm(settings.get("todo_reminder_time")):
                alarm_time = start.time()
            days = rule["days"]
            all_day = False
        elif item_type == "hearing":
            start = parse_datetime(item.get("hearing_at"))
            if not start:
                return None
            end = start + dt.timedelta(hours=1)
            title = f"开庭：{item.get('title') or ''}"
            details = [item.get("location") or "", item.get("case_no") or "", item.get("court") or ""]
            days = rule["days"]
            all_day = False
        elif item_type == "preservation":
            due = parse_date(item.get("deadline_at"))
            if not due:
                return None
            start = dt.datetime.combine(due, alarm_time)
            end = start + dt.timedelta(hours=1)
            title = f"财产保全到期：{item.get('title') or ''}"
            details = [item.get("preservation_type") or "", item.get("asset_content") or ""]
            days = rule["days"]
            all_day = False
        else:
            status = judgment_reminder_status(item)
            due = parse_date(item.get("start_at") if status else item.get("deadline_at"))
            if not due:
                return None
            start = dt.datetime.combine(due, alarm_time)
            end = start + dt.timedelta(hours=1)
            label = status or f"{item.get('appeal_type') or '上诉/异议期'}到期"
            title = f"{label}：{item.get('title') or ''}"
            details = [item.get("case_no") or "", item.get("court") or "", item.get("notes") if status else ""]
            days = [0] if status else rule["days"]
            all_day = False
        description = "\n".join([f"案件管理记录：{item_type}:{item.get('id')}", *[d for d in details if d]])
        alarms: List[dt.datetime] = []
        now = dt.datetime.now()
        due_day = start.date()
        for days_before in days:
            alarm_at = dt.datetime.combine(due_day - dt.timedelta(days=days_before), alarm_time)
            if alarm_at > now:
                alarms.append(alarm_at)
        recurrence = normalize_todo_recurrence(item.get("recurrence")) if item_type == "todo" else ""
        return {"title": title[:220], "start": start, "end": end, "description": description, "days": days, "alarms": alarms, "all_day": all_day, "recurrence": recurrence}

    def sync_calendar_item(self, item_type: str, item_id: int, calendar_name: Optional[str] = None) -> Dict[str, Any]:
        with self._sync_lock(item_type):
            return self._sync_calendar_item(item_type, item_id, calendar_name)

    def _sync_calendar_item(self, item_type: str, item_id: int, calendar_name: Optional[str]) -> Dict[str, Any]:
        from .platform_capabilities import enabled
        if not enabled('icloud_calendar'):
            return {'ok': False, 'skipped': True, 'reason': 'platform_unsupported'}
        settings = self.calendar_settings()
        target_calendar = calendar_name or settings.get("calendar_name") or DEFAULT_CALENDAR_NAME
        item = self.calendar_item(item_type, item_id)
        if not item:
            raise HTTPException(status_code=404, detail="提醒记录不存在")
        if not calendar_item_is_pending(item_type, item):
            self.delete_calendar_sync_record(item_type, item_id)
            return {"ok": True, "skipped": True, "reason": "已超过截止期限或开庭时间，未同步到 iCloud 日历"}
        spec = self.calendar_event_spec(item_type, item, settings)
        if not spec:
            raise HTTPException(status_code=400, detail="该记录缺少可同步的日期")
        with self.get_db() as conn:
            existing = conn.execute("SELECT * FROM case_manager_calendar_sync WHERE item_type=? AND item_id=?", (item_type, item_id)).fetchone()
        uid = existing["calendar_uid"] if existing else ""
        if uid:
            try:
                delete_calendar_event(uid, target_calendar)
            except HTTPException:
                pass
        bridge_payload = {
            "calendarName": target_calendar,
            "title": spec["title"],
            "start": spec["start"].isoformat(),
            "end": spec["end"].isoformat(),
            "notes": spec["description"],
            "alarms": [alarm.isoformat() for alarm in spec["alarms"]],
            "existingIdentifier": uid or None,
            "recurrence": spec.get("recurrence") or None,
        }
        # EventKit is the preferred path because it can verify that the target
        # belongs to iCloud.  The API runs in a Swift subprocess, however, and
        # macOS can deny that helper even when the long-running Python service
        # already has permission to control Calendar.app.  In that situation
        # do not leave newly-created reminders unsynchronised: use the same
        # Calendar.app automation path that successfully supplies the calendar
        # list to this page.  The selected calendar name is intentionally kept
        # unchanged, so a uniquely named iCloud calendar remains the target.
        method = "EventKit"
        warning = ""
        try:
            new_uid = run_calendar_bridge("upsert", payload=bridge_payload).get("identifier") or ""
        except HTTPException as bridge_error:
            try:
                new_uid = create_calendar_event_via_applescript(target_calendar, spec)
                method = "Calendar App"
                warning = "EventKit 未获系统授权，已通过 macOS 日历 App 写入 iCloud 日历。"
            except HTTPException as calendar_error:
                raise HTTPException(
                    status_code=500,
                    detail=(
                        f"iCloud 日历写入失败：{bridge_error.detail}；"
                        f"日历 App 备用写入也失败：{calendar_error.detail}"
                    ),
                )
        if not new_uid:
            raise HTTPException(status_code=500, detail="iCloud 日历未返回事件标识")
        stamp = now_iso()
        with self.get_db() as conn:
            conn.execute(
                """INSERT INTO case_manager_calendar_sync
                   (item_type,item_id,calendar_uid,calendar_name,event_title,event_start,event_end,reminder_days,status,last_error,synced_at,updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(item_type,item_id) DO UPDATE SET
                     calendar_uid=excluded.calendar_uid, calendar_name=excluded.calendar_name, event_title=excluded.event_title,
                     event_start=excluded.event_start, event_end=excluded.event_end, reminder_days=excluded.reminder_days,
                     status=excluded.status, last_error='', synced_at=excluded.synced_at, updated_at=excluded.updated_at""",
                (
                    item_type, item_id, new_uid, target_calendar, spec["title"], spec["start"].isoformat(sep=" "),
                    spec["end"].isoformat(sep=" "), json.dumps(spec["days"]), "synced", "", stamp, stamp,
                ),
            )
            conn.commit()
        return {
            "ok": True,
            "uid": new_uid,
            "title": spec["title"],
            "item_title": calendar_item_label(item_type, item),
            "due_at": spec["start"].isoformat(sep=" "),
            "alarms": [a.isoformat(sep=" ") for a in spec["alarms"]],
            "calendar_name": target_calendar,
            "method": method,
            "warning": warning,
        }

    def delete_calendar_sync_record(self, item_type: str, item_id: int) -> None:
        with self._sync_lock(item_type), self.get_db() as conn:
            row = conn.execute("SELECT * FROM case_manager_calendar_sync WHERE item_type=? AND item_id=?", (item_type, item_id)).fetchone()
            settings = self.calendar_settings()
            if row and row["calendar_uid"]:
                try:
                    delete_calendar_event(row["calendar_uid"], row["calendar_name"] or settings.get("calendar_name") or DEFAULT_CALENDAR_NAME)
                except HTTPException:
                    pass
            conn.execute("DELETE FROM case_manager_calendar_sync WHERE item_type=? AND item_id=?", (item_type, item_id))
            conn.commit()

    def auto_sync_if_enabled(self, item_type: str, item_id: int, force: bool = False) -> None:
        with self._sync_lock(item_type):
            settings = self.calendar_settings()
            if not force and int(settings.get("enabled") or 0) != 1:
                return
            try:
                self.sync_calendar_item(item_type, item_id, settings.get("calendar_name") or DEFAULT_CALENDAR_NAME)
            except Exception as exc:
                stamp = now_iso()
                with self.get_db() as conn:
                    conn.execute(
                        """INSERT INTO case_manager_calendar_sync (item_type,item_id,status,last_error,updated_at)
                           VALUES (?,?,?,?,?)
                           ON CONFLICT(item_type,item_id) DO UPDATE SET status=excluded.status,last_error=excluded.last_error,updated_at=excluded.updated_at""",
                        (item_type, item_id, "failed", str(exc)[:500], stamp),
                    )
                    conn.commit()

    def case_reminder_ids(self, case_id: int) -> List[Tuple[str, int]]:
        with self.get_db() as conn:
            return (
                [("todo", int(r[0])) for r in conn.execute("SELECT id FROM case_manager_todos WHERE case_id=?", (case_id,)).fetchall()]
                +
                [("hearing", int(r[0])) for r in conn.execute("SELECT id FROM case_manager_hearings WHERE case_id=?", (case_id,)).fetchall()]
                + [("preservation", int(r[0])) for r in conn.execute("SELECT id FROM case_manager_preservations WHERE case_id=?", (case_id,)).fetchall()]
                + [("appeal", int(r[0])) for r in conn.execute("SELECT id FROM case_manager_appeals WHERE case_id=?", (case_id,)).fetchall()]
            )

    def clear_case_calendar_items(self, case_id: int) -> None:
        for item_type, item_id in self.case_reminder_ids(case_id):
            self.delete_calendar_sync_record(item_type, item_id)

    def sync_case_calendar_items_if_enabled(self, case_id: int) -> None:
        settings = self.calendar_settings()
        if int(settings.get("enabled") or 0) != 1:
            return
        for item_type, item_id in self.case_reminder_ids(case_id):
            self.auto_sync_if_enabled(item_type, item_id)
