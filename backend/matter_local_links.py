"""Local shortcuts owned by individual case reminders; never copy source files."""
from pathlib import Path
from typing import List
from urllib.parse import urlsplit
import shutil
import subprocess
from .platform_files import run as run_desktop, has_picker, has_opener

from fastapi import HTTPException, Request
from .security import is_loopback_client

KINDS = {kind: ('case_manager_' + kind, column) for kind, column in (
    ('todos', 'todo_id'), ('hearings', 'hearing_id'),
    ('preservations', 'preservation_id'), ('appeals', 'appeal_id'))}

RENEWAL_REFERENCE_ROLES = {'preservation_notice': '财产保全情况告知书',
                           'initial_application': '原财产保全申请书'}
# Only the SMS confirmation flow can assign this multi-file role. The two
# editable slots above are replaced independently by the preservation editor.
JUDICIAL_PRESERVATION_ROLE = 'judicial_preservation'
RENEWAL_REFERENCE_SUFFIXES = {'.pdf', '.doc', '.docx', '.txt', '.png', '.jpg', '.jpeg', '.webp'}


def add_schema(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS case_manager_matter_local_links (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        todo_id INTEGER REFERENCES case_manager_todos(id) ON DELETE CASCADE,
        hearing_id INTEGER REFERENCES case_manager_hearings(id) ON DELETE CASCADE,
        preservation_id INTEGER REFERENCES case_manager_preservations(id) ON DELETE CASCADE,
        appeal_id INTEGER REFERENCES case_manager_appeals(id) ON DELETE CASCADE,
        path TEXT NOT NULL, name TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('file','folder')),
        reference_role TEXT NOT NULL DEFAULT '',
        CHECK((todo_id IS NOT NULL)+(hearing_id IS NOT NULL)+
              (preservation_id IS NOT NULL)+(appeal_id IS NOT NULL)=1))''')
    for _, column in KINDS.values():
        conn.execute(f'CREATE UNIQUE INDEX IF NOT EXISTS idx_matter_links_{column} '
                     f'ON case_manager_matter_local_links({column},path)')


def move_links(conn, matter_kind, old_id, new_id):
    """Reminder edits can replace their row ID; retain shortcuts atomically."""
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='case_manager_matter_local_links'").fetchone():
        return
    column = KINDS[matter_kind][1]
    conn.execute(f'INSERT OR IGNORE INTO case_manager_matter_local_links ({column},path,name,kind) '
                 f'SELECT ?,path,name,kind FROM case_manager_matter_local_links WHERE {column}=?',
                 (new_id, old_id))


def local(request):
    # Authentication remains owned by middleware, including private mode.
    # A reverse proxy also connects from loopback, so check its target and
    # forwarding headers before permitting desktop filesystem actions.
    peer = request.client.host if request.client else None
    forwarded = any(name in request.headers for name in
                    ('forwarded', 'x-forwarded-for', 'x-forwarded-host', 'x-forwarded-proto'))
    origin = request.headers.get('origin')
    local_origin = not origin or is_loopback_client(urlsplit(origin).hostname)
    if not (is_loopback_client(peer) and is_loopback_client(request.url.hostname)
            and local_origin and not forwarded):
        raise HTTPException(403, '请在本机 Stella 中管理和打开本地文件')

def path_info(value):
    raw = str(value or '').strip()
    if not raw or '\x00' in raw or len(raw) > 4096:
        raise HTTPException(400, '请填写有效的本地绝对路径')
    path = Path(raw).expanduser()
    if not path.is_absolute():
        raise HTTPException(400, '请填写本地绝对路径')
    try:
        path = path.resolve(strict=True)
    except (OSError, RuntimeError):
        raise HTTPException(400, '文件或文件夹不存在，请重新绑定')
    if not (path.is_file() or path.is_dir()):
        raise HTTPException(400, '请选择普通文件或文件夹')
    return path


def choose_local_path(kind: str):
    if kind not in ('file', 'folder'):
        raise HTTPException(400, '请选择文件或文件夹')
    if not has_picker():
        raise HTTPException(501, '当前系统不支持选择器，请粘贴路径')
    script = f'POSIX path of (choose {kind} with prompt "选择事项关联的本地文件或文件夹")'
    try:
        result = run_desktop(['osascript', '-e', script], capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        raise HTTPException(408, '选择超时，请重试')
    if result.returncode:
        if '-128' in result.stderr:
            return {'cancelled': True}
        raise HTTPException(500, '选择失败，请粘贴路径重试')
    return {'path': str(path_info(result.stdout))}


def renewal_material_paths(request, values, *, get_db=None, case_id=None):
    local(request)
    if not isinstance(values, dict) or values.keys() - RENEWAL_REFERENCE_ROLES.keys():
        raise HTTPException(400, '续封参考材料的类型无效')
    paths = {}
    for role, value in values.items():
        if isinstance(value, dict) and set(value) == {'case_relative_path'}:
            relative_path = value['case_relative_path']
            if not get_db or not case_id or not isinstance(relative_path, str) or not relative_path:
                raise HTTPException(400, '请先选择关联案件和案件文件')
            from .case_files import _bound_root, _resolve_inside
            path = _resolve_inside(_bound_root(get_db, case_id), relative_path, allow_root=False)
        elif isinstance(value, str):
            path = path_info(value) if value else None
        else:
            raise HTTPException(400, '续封参考材料须为有效路径')
        if path and (not path.is_file() or path.suffix.lower() not in RENEWAL_REFERENCE_SUFFIXES):
            raise HTTPException(400, '续封参考材料须为 Word、PDF、文本或图片文件')
        paths[role] = path
    if len(set(path for path in paths.values() if path)) != sum(bool(path) for path in paths.values()):
        raise HTTPException(400, '请为两种材料分别选择文件')
    return paths


def save_renewal_materials(conn, item_id, paths):
    if not paths:
        return
    selected = {str(path) for path in paths.values() if path}
    rows = conn.execute('''SELECT path,reference_role FROM case_manager_matter_local_links
        WHERE preservation_id=? AND reference_role<>'' ''', (item_id,)).fetchall()
    if any(row['path'] in selected and row['reference_role'] == JUDICIAL_PRESERVATION_ROLE for row in rows):
        raise HTTPException(400, '该文书已通过司法短信绑定为续封材料，无需重复选择')
    if any(row['path'] in selected and row['reference_role'] not in paths for row in rows):
        raise HTTPException(400, '请为两种材料分别选择文件')
    for role in paths:
        conn.execute('DELETE FROM case_manager_matter_local_links WHERE preservation_id=? AND reference_role=?',
                     (item_id, role))
    for role, path in paths.items():
        if path:
            conn.execute('''INSERT INTO case_manager_matter_local_links
                (preservation_id,path,name,kind,reference_role) VALUES (?,?,?,'file',?)
                ON CONFLICT(preservation_id,path) DO UPDATE SET reference_role=excluded.reference_role''',
                         (item_id, str(path), path.name, role))
    conn.execute('''UPDATE case_manager_preservation_renewals SET retry_at=''
                    WHERE preservation_id=? AND status='failed' ''', (item_id,))


def add_renewal_notices(conn, preservation_id: int, paths: List[Path]) -> int:
    """Append the confirmed message's archived files inside its write transaction."""
    added = 0
    for path in dict.fromkeys(paths):
        if path_info(path) != path or not path.is_file() or path.suffix.lower() not in RENEWAL_REFERENCE_SUFFIXES:
            raise HTTPException(400, '请核对归档文书，续封材料须为 Word、PDF、文本或图片文件')
        added += conn.execute('''INSERT INTO case_manager_matter_local_links
            (preservation_id,path,name,kind,reference_role) VALUES (?,?,?,'file',?)
            ON CONFLICT(preservation_id,path) DO UPDATE SET reference_role=excluded.reference_role
            WHERE reference_role='' AND kind='file' ''',
            (preservation_id, str(path), path.name, JUDICIAL_PRESERVATION_ROLE)).rowcount
    if added:
        conn.execute('''UPDATE case_manager_preservation_renewals SET retry_at=''
                        WHERE preservation_id=? AND status='failed' ''', (preservation_id,))
    return added


def register_routes(app, get_db):
    def owner(conn, matter_kind, item_id):
        if matter_kind not in KINDS:
            raise HTTPException(404, '事项类型不存在')
        table, column = KINDS[matter_kind]
        if not conn.execute(f'SELECT 1 FROM {table} WHERE id=?', (item_id,)).fetchone():
            raise HTTPException(404, '事项不存在')
        return column

    @app.get('/api/case-manager/matters/{matter_kind}/{item_id}/local-links')
    def list_links(matter_kind: str, item_id: int, request: Request):
        local(request)
        with get_db() as conn:
            column = owner(conn, matter_kind, item_id)
            rows = conn.execute(f'SELECT id,path,name,kind,reference_role FROM case_manager_matter_local_links '
                                f'WHERE {column}=? ORDER BY id', (item_id,)).fetchall()
        items = []
        for row in rows:
            item = dict(row)
            path = Path(item['path'])
            item['exists'] = path.is_dir() if item['kind'] == 'folder' else path.is_file()
            items.append(item)
        return {'items': items}

    @app.post('/api/case-manager/matters/{matter_kind}/{item_id}/local-links/select')
    def select_link(matter_kind: str, item_id: int, request: Request, kind: str = 'file'):
        local(request)
        with get_db() as conn:
            owner(conn, matter_kind, item_id)
        return choose_local_path(kind)

    @app.post('/api/case-manager/matters/{matter_kind}/{item_id}/local-links')
    async def save_link(matter_kind: str, item_id: int, request: Request):
        local(request)
        body = await request.json()
        path = path_info(body.get('path'))
        with get_db() as conn:
            column = owner(conn, matter_kind, item_id)
            role = body.get('reference_role')
            if role:
                if matter_kind != 'preservations' or not isinstance(role, str) or role not in RENEWAL_REFERENCE_ROLES:
                    raise HTTPException(400, '续封参考材料的类型无效')
                save_renewal_materials(conn, item_id, renewal_material_paths(request, {role: str(path)}))
            else:
                conn.execute(f'INSERT OR IGNORE INTO case_manager_matter_local_links '
                             f'({column},path,name,kind) VALUES (?,?,?,?)',
                             (item_id, str(path), path.name or str(path), 'folder' if path.is_dir() else 'file'))
            conn.commit()
        return {'ok': True}

    @app.post('/api/case-manager/matters/{matter_kind}/{item_id}/local-links/{link_id}/open')
    def open_link(matter_kind: str, item_id: int, link_id: int, request: Request):
        local(request)
        with get_db() as conn:
            column = owner(conn, matter_kind, item_id)
            row = conn.execute(f'SELECT path,kind FROM case_manager_matter_local_links '
                               f'WHERE {column}=? AND id=?', (item_id, link_id)).fetchone()
        if not row:
            raise HTTPException(404, '绑定不存在')
        path = path_info(row['path'])
        if ('folder' if path.is_dir() else 'file') != row['kind']:
            raise HTTPException(409, '绑定的文件类型已改变，请重新绑定')
        if not has_opener():
            raise HTTPException(501, '当前系统不支持打开本地文件')
        try:
            run_desktop(['open', '--', str(path)], check=True, capture_output=True, timeout=15)
        except (subprocess.SubprocessError, OSError):
            raise HTTPException(500, '打开失败，请检查文件权限或默认应用')
        return {'ok': True}

    @app.delete('/api/case-manager/matters/{matter_kind}/{item_id}/local-links/{link_id}')
    def remove_link(matter_kind: str, item_id: int, link_id: int, request: Request):
        local(request)
        with get_db() as conn:
            column = owner(conn, matter_kind, item_id)
            conn.execute(f'DELETE FROM case_manager_matter_local_links WHERE {column}=? AND id=?',
                         (item_id, link_id))
            conn.commit()
        return {'ok': True}
