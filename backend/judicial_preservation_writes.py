"""Case-bound source checks and grouped writes for judicial SMS preservations."""
from __future__ import annotations

import datetime as dt
import math
from pathlib import Path

from fastapi import HTTPException

from .judicial_sms_parsing import _norm
from .matter_local_links import RENEWAL_REFERENCE_SUFFIXES


def preservation_target(item_id: int) -> str:
    # The existing unique key is (message_id, target_type). Each independent
    # asset gets a slot; the API still exposes the common 'preservation' kind.
    return f"preservation:{item_id}"


def has_docket_conflict(doc: dict) -> bool:
    return doc["status"] != "archived" and "文书案号与短信不一致" in (doc.get("last_error") or "")


def remove_preservation_source(conn, item_id: int) -> None:
    conn.execute("DELETE FROM case_manager_message_links WHERE target_type=? AND target_id=?",
                 (preservation_target(item_id), item_id))


def preservation_links(conn, message_id: int) -> list[dict]:
    rows = conn.execute("""SELECT l.*,p.preservation_type,p.asset_content,p.deadline_at,
            (SELECT count(*) FROM case_manager_matter_local_links ml
             WHERE ml.preservation_id=p.id AND ml.reference_role<>'') AS renewal_material_count
        FROM case_manager_message_links l
        JOIN case_manager_preservations p ON p.id=l.target_id AND p.case_id=l.case_id
        WHERE l.message_id=? AND l.target_type='preservation:' || p.id ORDER BY l.id""",
        (message_id,)).fetchall()
    return [{**row, "target_type": "preservation"} for row in rows]


def confirmed_records(values) -> list[dict]:
    if not isinstance(values, list) or not 1 <= len(values) <= 100:
        raise HTTPException(400, "请确认需要写入的财产保全事项，每次最多 100 项")
    records = []
    for index, item in enumerate(values, 1):
        label = f"第 {index} 项财产保全"
        if not isinstance(item, dict):
            raise HTTPException(400, f"{label}格式不正确")
        fields = {}
        for key in ("preservation_type", "asset_content", "renewal_court", "start_at", "deadline_at"):
            if item.get(key) is not None and not isinstance(item[key], str):
                raise HTTPException(400, f"{label}格式不正确")
            fields[key] = _norm(item.get(key))
        if not fields["asset_content"] or not fields["preservation_type"]:
            raise HTTPException(400, f"请补全{label}的保全类型和具体财产")
        if len(fields["renewal_court"]) > 120 or len(fields["renewal_court"].splitlines()) > 1:
            raise HTTPException(400, f"请核对{label}的原保全法院")
        if not fields["renewal_court"]:
            del fields["renewal_court"]
        for key in ("start_at", "deadline_at"):
            if key == "start_at" and not fields[key]:
                continue
            try:
                if dt.date.fromisoformat(fields[key]).isoformat() != fields[key]:
                    raise ValueError
            except ValueError:
                raise HTTPException(400, f"请核对{label}的起止日期，必须明确截止日期") from None
        if fields["start_at"] > fields["deadline_at"]:
            raise HTTPException(400, f"{label}截止日期不能早于起始日期")
        years = item.get("period_years")
        if years not in (None, ""):
            try:
                value = float(years)
                if isinstance(years, bool) or not math.isfinite(value) or value <= 0:
                    raise ValueError
                fields["period_years"] = value
            except (TypeError, ValueError, OverflowError):
                raise HTTPException(400, f"请核对{label}的期限年数") from None
        ids = item.get("document_ids")
        if not isinstance(ids, list) or not ids or any(type(i) is not int or i <= 0 for i in ids):
            raise HTTPException(400, f"请为{label}选择对应的已下载送达文书")
        records.append({**fields, "document_ids": list(dict.fromkeys(ids))})
    return records


def source_path(conn, doc: dict, staging_dir: Path) -> Path | None:
    """Never use a caller-provided path, a document from another case, or a symlink escape."""
    from .case_files import _resolve_inside

    if has_docket_conflict(doc):
        return None
    try:
        if doc["status"] == "archived":
            row = conn.execute("""SELECT f.relative_path,f.absolute_path,b.real_path
                FROM case_manager_files f JOIN case_manager_folder_bindings b ON b.case_id=f.case_id
                WHERE f.id=? AND f.case_id=? AND f.category='court_document' AND f.sha256=?""",
                (doc["file_id"], doc["case_id"], doc["sha256"])).fetchone()
            if not row:
                return None
            root = Path(row["real_path"])
            if root.is_symlink():
                return None
            root = root.resolve(strict=True)
            path = _resolve_inside(root, row["relative_path"], allow_root=False)
            if path != root / row["relative_path"] or path != Path(row["absolute_path"]).resolve(strict=True):
                return None
        elif doc["status"] in {"waiting_confirmation", "downloaded", "verified"} and doc["staging_path"]:
            path = Path(doc["staging_path"]).resolve(strict=True)
            if path.parent != staging_dir.resolve(strict=True) or not path.name.startswith(f"{doc['id']}-"):
                return None
        else:
            return None
        return path if path.is_file() and path.suffix.lower() in RENEWAL_REFERENCE_SUFFIXES else None
    except (HTTPException, RuntimeError, OSError):
        return None


def verify_original(path: Path | None, digest: str) -> None:
    from .case_files import _file_sha256

    if not path:
        raise HTTPException(409, "保全文书尚未下载、已移动或当前不可用，请核对原文件")
    try:
        actual = _file_sha256(path)
    except OSError:
        raise HTTPException(409, "保全文书暂时无法读取，请核对原文件") from None
    if actual != digest:
        raise HTTPException(409, "保全文书内容与原件不符，请重新核对送达文书")


def checked_sources(conn, message_id: int, case_id: int, ids: set[int], hashes: dict, staging_dir: Path,
                    *, archived_only: bool = False) -> dict[int, Path]:
    """Validate the whole batch before any archive, then recheck it inside the write transaction."""
    if not isinstance(hashes, dict):
        raise HTTPException(400, "请刷新短信后核对送达文书")
    sources = {}
    for row in conn.execute("SELECT * FROM case_manager_message_documents WHERE message_id=?", (message_id,)):
        doc = dict(row)
        doc_id = doc["id"]
        if doc["case_id"] and doc["case_id"] != case_id and (doc_id in ids or doc["status"] == "archived"):
            raise HTTPException(409, "送达文书已关联其他案件，请核对后重试")
        if doc_id not in ids:
            continue
        if has_docket_conflict(doc):
            raise HTTPException(409, "文书案号与短信不一致，请先核对该文书并单独确认案件归档")
        if archived_only and doc["status"] != "archived":
            raise HTTPException(409, "文书尚未归档，请刷新短信后重试")
        digest = doc["sha256"]
        if not digest or hashes.get(str(doc_id)) != digest:
            raise HTTPException(409, "送达文书已变更，请刷新短信并重新核对保全内容")
        path = source_path(conn, doc, staging_dir)
        verify_original(path, digest)
        sources[doc_id] = path
    if sources.keys() != ids:
        raise HTTPException(409, "所选保全文书不属于这条短信，请刷新后重试")
    return sources
