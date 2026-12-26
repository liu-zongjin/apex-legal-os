"""Case and reminder pickers, including the lists served to offline clients."""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, Iterable, List, Optional

from fastapi import HTTPException, Request

from .case_manager_queries import lookup_cases, lookup_parties
from .case_manager_values import norm, now_iso
from .case_stages import stage_options


COMMON_CIVIL_CASE_CAUSES = [
    "人格权纠纷",
    "生命权、身体权、健康权纠纷",
    "名誉权纠纷",
    "隐私权、个人信息保护纠纷",
    "婚姻家庭纠纷",
    "继承纠纷",
    "物权保护纠纷",
    "所有权纠纷",
    "用益物权纠纷",
    "担保物权纠纷",
    "占有保护纠纷",
    "合同纠纷",
    "买卖合同纠纷",
    "房屋买卖合同纠纷",
    "商品房预售合同纠纷",
    "商品房销售合同纠纷",
    "借款合同纠纷",
    "金融借款合同纠纷",
    "民间借贷纠纷",
    "保证合同纠纷",
    "抵押合同纠纷",
    "质押合同纠纷",
    "租赁合同纠纷",
    "房屋租赁合同纠纷",
    "融资租赁合同纠纷",
    "承揽合同纠纷",
    "建设工程合同纠纷",
    "建设工程施工合同纠纷",
    "建设工程分包合同纠纷",
    "装饰装修合同纠纷",
    "运输合同纠纷",
    "保管合同纠纷",
    "仓储合同纠纷",
    "委托合同纠纷",
    "物业服务合同纠纷",
    "服务合同纠纷",
    "法律服务合同纠纷",
    "居间合同纠纷",
    "合伙合同纠纷",
    "合资、合作开发房地产合同纠纷",
    "股权转让纠纷",
    "公司决议纠纷",
    "公司盈余分配纠纷",
    "损害公司利益责任纠纷",
    "股东损害公司债权人利益责任纠纷",
    "劳动争议",
    "劳务合同纠纷",
    "侵权责任纠纷",
    "机动车交通事故责任纠纷",
    "医疗损害责任纠纷",
    "产品责任纠纷",
    "环境污染责任纠纷",
    "高度危险责任纠纷",
    "饲养动物损害责任纠纷",
    "不当得利纠纷",
    "无因管理纠纷",
    "知识产权合同纠纷",
    "著作权权属、侵权纠纷",
    "商标权权属、侵权纠纷",
    "专利权权属、侵权纠纷",
    "不正当竞争纠纷",
    "票据纠纷",
    "证券纠纷",
    "保险纠纷",
    "海事海商纠纷",
    "破产债权确认纠纷",
    "申请破产清算",
    "执行异议之诉",
    "案外人执行异议之诉",
    "申请执行人执行异议之诉",
    "确认调解协议效力",
    "实现担保物权",
]
CASE_STAGE_OPTIONS = stage_options()
PARTY_ROLE_OPTIONS = [
    "原告",
    "被告",
    "申请人",
    "被申请人",
    "上诉人",
    "被上诉人",
    "申请执行人",
    "被执行人",
    "异议人",
    "被异议人",
    "再审申请人",
    "再审被申请人",
    "第三人",
    "原审原告",
    "原审被告",
    "原审第三人",
    "债权人",
    "债务人",
    "仲裁申请人",
    "仲裁被申请人",
]
CASE_NUMBER_TYPE_OPTIONS = [
    "一审",
    "二审",
    "再审审查",
    "再审",
    "再审执行",
    "仲裁",
    "执行",
    "执行异议",
    "执行复议",
    "诉前调解",
    "诉前财产保全",
    "财产保全",
    "破产",
    "破产清算",
    "破产重整",
]
PRESERVATION_TYPE_OPTIONS = [
    "查封",
    "冻结",
    "扣押",
    "续封",
    "续冻",
    "解除保全",
    "诉前保全",
    "诉中保全",
    "仲裁保全",
    "行为保全",
    "证据保全",
]


COURT_OPTIONS = [
    "最高人民法院",
    "最高人民法院第一巡回法庭",
    "最高人民法院第二巡回法庭",
    "最高人民法院第三巡回法庭",
    "最高人民法院第四巡回法庭",
    "最高人民法院第五巡回法庭",
    "最高人民法院第六巡回法庭",
    "广东省高级人民法院",
    "广州铁路运输中级法院",
    "广州互联网法院",
    "广州知识产权法院",
    "广东自由贸易区南沙片区人民法院",
    "广州市中级人民法院",
    "广州市越秀区人民法院",
    "广州市荔湾区人民法院",
    "广州市海珠区人民法院",
    "广州市天河区人民法院",
    "广州市白云区人民法院",
    "广州市黄埔区人民法院",
    "广州市番禺区人民法院",
    "广州市花都区人民法院",
    "广州市南沙区人民法院",
    "广州市从化区人民法院",
    "广州市增城区人民法院",
    "深圳市中级人民法院",
    "深圳市福田区人民法院",
    "深圳市罗湖区人民法院",
    "深圳市南山区人民法院",
    "深圳市盐田区人民法院",
    "深圳市宝安区人民法院",
    "深圳市龙岗区人民法院",
    "深圳市龙华区人民法院",
    "深圳市坪山区人民法院",
    "深圳市光明区人民法院",
    "深圳前海合作区人民法院",
    "珠海市中级人民法院",
    "汕头市中级人民法院",
    "佛山市中级人民法院",
    "佛山市禅城区人民法院",
    "佛山市南海区人民法院",
    "佛山市顺德区人民法院",
    "佛山市三水区人民法院",
    "佛山市高明区人民法院",
    "韶关市中级人民法院",
    "河源市中级人民法院",
    "梅州市中级人民法院",
    "惠州市中级人民法院",
    "汕尾市中级人民法院",
    "东莞市中级人民法院",
    "东莞市第一人民法院",
    "东莞市第二人民法院",
    "东莞市第三人民法院",
    "中山市中级人民法院",
    "中山市第一人民法院",
    "中山市第二人民法院",
    "江门市中级人民法院",
    "阳江市中级人民法院",
    "湛江市中级人民法院",
    "茂名市中级人民法院",
    "肇庆市中级人民法院",
    "清远市中级人民法院",
    "潮州市中级人民法院",
    "揭阳市中级人民法院",
    "云浮市中级人民法院",
    "北京市高级人民法院",
    "北京市第一中级人民法院",
    "北京市第二中级人民法院",
    "北京市第三中级人民法院",
    "北京市第四中级人民法院",
    "北京金融法院",
    "北京互联网法院",
    "上海市高级人民法院",
    "上海市第一中级人民法院",
    "上海市第二中级人民法院",
    "上海市第三中级人民法院",
    "上海金融法院",
    "上海知识产权法院",
    "天津市高级人民法院",
    "重庆市高级人民法院",
    "河北省高级人民法院",
    "山西省高级人民法院",
    "内蒙古自治区高级人民法院",
    "辽宁省高级人民法院",
    "吉林省高级人民法院",
    "黑龙江省高级人民法院",
    "江苏省高级人民法院",
    "浙江省高级人民法院",
    "杭州互联网法院",
    "宁波海事法院",
    "安徽省高级人民法院",
    "福建省高级人民法院",
    "江西省高级人民法院",
    "山东省高级人民法院",
    "河南省高级人民法院",
    "湖北省高级人民法院",
    "湖南省高级人民法院",
    "广西壮族自治区高级人民法院",
    "海南省高级人民法院",
    "四川省高级人民法院",
    "贵州省高级人民法院",
    "云南省高级人民法院",
    "西藏自治区高级人民法院",
    "陕西省高级人民法院",
    "甘肃省高级人民法院",
    "青海省高级人民法院",
    "宁夏回族自治区高级人民法院",
    "新疆维吾尔自治区高级人民法院",
    "广州仲裁委员会",
    "深圳国际仲裁院",
    "中国国际经济贸易仲裁委员会",
    "中国国际经济贸易仲裁委员会华南分会",
    "北京仲裁委员会",
    "上海仲裁委员会",
    "深圳仲裁委员会",
    "佛山仲裁委员会",
    "珠海仲裁委员会",
    "东莞仲裁委员会",
    "中山仲裁委员会",
    "汕头仲裁委员会",
    "惠州仲裁委员会",
]


MANAGED_OPTION_LABELS = {
    "case_type": "案件类型",
    "current_stage": "当前阶段",
    "opponent": "对方当事人名称",
}


def hidden_managed_options(conn, option_kind: str) -> set[str]:
    return {
        norm(row[0])
        for row in conn.execute(
            "SELECT option_value FROM case_manager_managed_options WHERE option_kind=? AND is_hidden=1",
            (option_kind,),
        ).fetchall()
        if norm(row[0])
    }


def set_managed_option_hidden(conn, option_kind: str, option_value: str, hidden: bool) -> None:
    value = norm(option_value)
    if not value:
        return
    stamp = now_iso()
    conn.execute(
        """INSERT INTO case_manager_managed_options
           (option_kind, option_value, is_hidden, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?)
           ON CONFLICT(option_kind, option_value) DO UPDATE SET
             is_hidden=excluded.is_hidden, updated_at=excluded.updated_at""",
        (option_kind, value, 1 if hidden else 0, stamp, stamp),
    )


def activate_case_managed_options(conn, case_type: str, current_stage: str, parties: Iterable[Dict[str, Any]]) -> None:
    set_managed_option_hidden(conn, "case_type", case_type, False)
    set_managed_option_hidden(conn, "current_stage", current_stage, False)
    for party in parties or []:
        if norm(party.get("party_group")) != "client":
            set_managed_option_hidden(conn, "opponent", norm(party.get("name")), False)


def option_matches(query: str, text: str) -> bool:
    q = re.sub(r"\s+", "", norm(query))
    target = re.sub(r"\s+", "", norm(text))
    if not q:
        return True
    if q in target:
        return True
    pos = 0
    for ch in q:
        found = target.find(ch, pos)
        if found < 0:
            return False
        pos = found + 1
    return True


def register_case_option_routes(app, get_db: Callable[[], Any]) -> Callable[[], Dict[str, List[str]]]:
    @app.get("/api/case-manager/case-types")
    def get_case_types(q: str = "", limit: int = 120):
        query = norm(q)
        max_items = max(20, min(int(limit or 120), 300))
        seen = set()
        options: List[str] = []
        with get_db() as conn:
            hidden = hidden_managed_options(conn, "case_type")
            managed = [
                r[0] for r in conn.execute(
                    "SELECT option_value FROM case_manager_managed_options WHERE option_kind='case_type' AND is_hidden=0 ORDER BY option_value"
                ).fetchall()
            ]
            existing = [
                r[0]
                for r in conn.execute(
                    "SELECT DISTINCT case_type FROM case_manager_cases WHERE case_type<>'' ORDER BY case_type"
                ).fetchall()
            ]
        for value in [*existing, *managed, *COMMON_CIVIL_CASE_CAUSES]:
            text = norm(value)
            if not text or text in seen or text in hidden:
                continue
            if query and not option_matches(query, text):
                continue
            seen.add(text)
            options.append(text)
            if len(options) >= max_items:
                break
        return {"items": options}

    @app.get("/api/case-manager/case-stages")
    def get_case_stages(q: str = "", limit: int = 120):
        query = norm(q)
        max_items = max(20, min(int(limit or 120), 300))
        with get_db() as conn:
            hidden = hidden_managed_options(conn, "current_stage")
            managed = [
                r[0] for r in conn.execute(
                    "SELECT option_value FROM case_manager_managed_options WHERE option_kind='current_stage' AND is_hidden=0 ORDER BY option_value"
                ).fetchall()
            ]
            existing = [
                r[0]
                for r in conn.execute(
                    "SELECT DISTINCT current_stage FROM case_manager_cases WHERE current_stage<>'' ORDER BY current_stage"
                ).fetchall()
            ]
        seen = set()
        options = []
        for value in [*CASE_STAGE_OPTIONS, *existing, *managed]:
            text = norm(value)
            if not text or text in seen or (text in hidden and text not in CASE_STAGE_OPTIONS) or (query and not option_matches(query, text)):
                continue
            seen.add(text)
            options.append(text)
            if len(options) >= max_items:
                break
        return {"items": options}

    @app.get("/api/case-manager/case-lookup")
    def case_lookup(q: str = "", limit: int = 20, offset: int = 0):
        return lookup_cases(get_db, q=q, limit=limit, offset=offset)

    @app.get("/api/case-manager/party-roles")
    def party_roles(q: str = "", limit: int = 120):
        query = norm(q)
        max_items = max(20, min(int(limit or 120), 300))
        seen = set()
        options: List[str] = []
        with get_db() as conn:
            existing = [
                r[0]
                for r in conn.execute(
                    "SELECT DISTINCT role FROM case_manager_parties WHERE role<>'' ORDER BY role"
                ).fetchall()
            ]
        for value in [*PARTY_ROLE_OPTIONS, *existing]:
            text = norm(value)
            if not text or text in seen:
                continue
            if query and not option_matches(query, text):
                continue
            seen.add(text)
            options.append(text)
            if len(options) >= max_items:
                break
        return {"items": options}

    @app.get("/api/case-manager/party-lookup")
    def party_lookup(q: str = "", party_group: str = "", limit: int = 20):
        return lookup_parties(get_db, q=q, party_group=party_group, limit=limit)

    def managed_option_rows(option_kind: str, q: str = "") -> List[Dict[str, Any]]:
        if option_kind not in MANAGED_OPTION_LABELS:
            raise HTTPException(status_code=404, detail="不支持的管理类型")
        query = norm(q)
        with get_db() as conn:
            hidden = hidden_managed_options(conn, option_kind)
            managed = [
                norm(row[0])
                for row in conn.execute(
                    "SELECT option_value FROM case_manager_managed_options WHERE option_kind=? AND is_hidden=0 ORDER BY option_value",
                    (option_kind,),
                ).fetchall()
                if norm(row[0])
            ]
            if option_kind == "case_type":
                counts = {
                    norm(row[0]): int(row[1] or 0)
                    for row in conn.execute(
                        "SELECT case_type, count(*) FROM case_manager_cases WHERE COALESCE(case_type, '')<>'' GROUP BY case_type"
                    ).fetchall()
                }
                values = [*counts.keys(), *managed, *COMMON_CIVIL_CASE_CAUSES]
            elif option_kind == "current_stage":
                counts = {
                    norm(row[0]): int(row[1] or 0)
                    for row in conn.execute(
                        "SELECT current_stage, count(*) FROM case_manager_cases WHERE COALESCE(current_stage, '')<>'' GROUP BY current_stage"
                    ).fetchall()
                }
                values = [*counts.keys(), *managed, *CASE_STAGE_OPTIONS]
            else:
                counts = {
                    norm(row[0]): int(row[1] or 0)
                    for row in conn.execute(
                        """SELECT name, count(DISTINCT case_id) FROM case_manager_parties
                           WHERE party_group<>'client' AND COALESCE(name, '')<>'' GROUP BY name"""
                    ).fetchall()
                }
                values = [*counts.keys(), *managed]
        seen = set()
        items = []
        for raw_value in values:
            value = norm(raw_value)
            fixed_stage = option_kind == "current_stage" and value in CASE_STAGE_OPTIONS
            if not value or value in seen or (value in hidden and not fixed_stage):
                continue
            if query and not option_matches(query, value):
                continue
            seen.add(value)
            items.append({"value": value, "use_count": counts.get(value, 0), "fixed": fixed_stage})
        items.sort(key=lambda item: (-int(item["use_count"]), item["value"]))
        return items

    @app.get("/api/case-manager/managed-options/{option_kind}")
    def get_managed_options(option_kind: str, q: str = ""):
        return {
            "kind": option_kind,
            "label": MANAGED_OPTION_LABELS.get(option_kind, ""),
            "items": managed_option_rows(option_kind, q),
        }

    @app.put("/api/case-manager/managed-options/{option_kind}")
    async def rename_managed_option(option_kind: str, request: Request):
        if option_kind not in MANAGED_OPTION_LABELS:
            raise HTTPException(status_code=404, detail="不支持的管理类型")
        body = await request.json()
        old_value = norm(body.get("old_value"))
        new_value = norm(body.get("new_value"))
        if not old_value or not new_value:
            raise HTTPException(status_code=400, detail="原名称和新名称不能为空")
        if option_kind == "current_stage" and old_value in CASE_STAGE_OPTIONS and old_value != new_value:
            raise HTTPException(status_code=400, detail="固定阶段不能修改，可创建自定义阶段")
        if old_value == new_value:
            return {"updated": 0, "value": new_value}
        stamp = now_iso()
        with get_db() as conn:
            if option_kind == "case_type":
                cur = conn.execute(
                    "UPDATE case_manager_cases SET case_type=?, updated_at=? WHERE case_type=?",
                    (new_value, stamp, old_value),
                )
                updated = int(cur.rowcount or 0)
            elif option_kind == "current_stage":
                cur = conn.execute(
                    "UPDATE case_manager_cases SET current_stage=?, updated_at=? WHERE current_stage=?",
                    (new_value, stamp, old_value),
                )
                updated = int(cur.rowcount or 0)
            else:
                rows = conn.execute(
                    """SELECT id,case_id,party_group,role FROM case_manager_parties
                       WHERE party_group<>'client' AND name=? ORDER BY id""",
                    (old_value,),
                ).fetchall()
                updated = 0
                for row in rows:
                    duplicate = conn.execute(
                        """SELECT id FROM case_manager_parties
                           WHERE case_id=? AND party_group=? AND role=? AND name=? AND id<>? LIMIT 1""",
                        (row["case_id"], row["party_group"], row["role"], new_value, row["id"]),
                    ).fetchone()
                    if duplicate:
                        conn.execute("DELETE FROM case_manager_parties WHERE id=?", (row["id"],))
                    else:
                        conn.execute(
                            "UPDATE case_manager_parties SET name=?, updated_at=? WHERE id=?",
                            (new_value, stamp, row["id"]),
                        )
                    updated += 1
            set_managed_option_hidden(conn, option_kind, old_value, True)
            set_managed_option_hidden(conn, option_kind, new_value, False)
            conn.commit()
        return {"updated": updated, "value": new_value}

    @app.delete("/api/case-manager/managed-options/{option_kind}")
    async def delete_managed_option(option_kind: str, request: Request):
        if option_kind not in MANAGED_OPTION_LABELS:
            raise HTTPException(status_code=404, detail="不支持的管理类型")
        body = await request.json()
        value = norm(body.get("value"))
        if not value:
            raise HTTPException(status_code=400, detail="名称不能为空")
        if option_kind == "current_stage" and value in CASE_STAGE_OPTIONS:
            raise HTTPException(status_code=400, detail="固定阶段不能删除")
        stamp = now_iso()
        with get_db() as conn:
            if option_kind == "case_type":
                cur = conn.execute(
                    "UPDATE case_manager_cases SET case_type='', updated_at=? WHERE case_type=?",
                    (stamp, value),
                )
            elif option_kind == "current_stage":
                cur = conn.execute(
                    "UPDATE case_manager_cases SET current_stage='', updated_at=? WHERE current_stage=?",
                    (stamp, value),
                )
            else:
                cur = conn.execute(
                    "DELETE FROM case_manager_parties WHERE party_group<>'client' AND name=?",
                    (value,),
                )
            deleted = int(cur.rowcount or 0)
            set_managed_option_hidden(conn, option_kind, value, True)
            conn.commit()
        return {"deleted": deleted, "value": value}

    def snapshot_options() -> Dict[str, List[str]]:
        return {
            "case_types": get_case_types(limit=300).get("items", []),
            "case_stages": get_case_stages(limit=300).get("items", []),
            "party_roles": party_roles(limit=300).get("items", []),
        }

    return snapshot_options


def register_reminder_option_routes(app, get_db: Callable[[], Any]) -> Callable[[], Dict[str, List[str]]]:
    def option_response(
        static_options: List[str],
        existing_options: List[str],
        q: str = "",
        limit: int = 160,
        priority_options: Optional[List[str]] = None,
    ):
        query = norm(q)
        max_items = max(20, min(int(limit or 160), 500))
        seen = set()
        items: List[str] = []
        for value in [*(priority_options or []), *static_options, *existing_options]:
            text = norm(value)
            if not text or text in seen:
                continue
            if query and not option_matches(query, text):
                continue
            seen.add(text)
            items.append(text)
            if len(items) >= max_items:
                break
        return {"items": items}

    def split_options(values: List[str]) -> List[str]:
        items: List[str] = []
        for value in values:
            items.extend([part.strip() for part in norm(value).splitlines() if part.strip()])
        return items

    @app.get("/api/case-manager/case-number-types")
    def case_number_types(q: str = "", limit: int = 160):
        with get_db() as conn:
            existing = [
                r[0]
                for r in conn.execute(
                    "SELECT DISTINCT number_type FROM case_manager_case_numbers WHERE number_type<>'' ORDER BY number_type"
                ).fetchall()
            ]
        return option_response(CASE_NUMBER_TYPE_OPTIONS, split_options(existing), q, limit)

    @app.get("/api/case-manager/preservation-types")
    def preservation_types(q: str = "", limit: int = 160):
        with get_db() as conn:
            existing = [
                r[0]
                for r in conn.execute(
                    "SELECT DISTINCT preservation_type FROM case_manager_preservations WHERE preservation_type<>'' ORDER BY preservation_type"
                ).fetchall()
            ]
        return option_response(PRESERVATION_TYPE_OPTIONS, split_options(existing), q, limit)

    def contact_unit_values(value: str) -> List[str]:
        units: List[str] = []
        for match in re.finditer(r"^单位[：:]\s*(.+)$", str(value or ""), re.M):
            unit = norm(match.group(1))
            if unit:
                units.append(unit)
        return units

    @app.get("/api/case-manager/court-options")
    def court_options(q: str = "", limit: int = 180, case_id: int = 0, include_contacts: int = 0):
        priority: List[str] = []
        contact_units: List[str] = []
        with get_db() as conn:
            existing_case_numbers = [
                r[0]
                for r in conn.execute(
                    "SELECT DISTINCT court FROM case_manager_case_numbers WHERE court<>'' ORDER BY court"
                ).fetchall()
            ]
            existing_reminders = [
                r[0]
                for sql in (
                    "SELECT DISTINCT court FROM case_manager_hearings WHERE court<>'' ORDER BY court",
                    "SELECT DISTINCT court FROM case_manager_appeals WHERE court<>'' ORDER BY court",
                )
                for r in conn.execute(sql).fetchall()
            ]
            if case_id:
                row = conn.execute(
                    "SELECT court_contact, party_contact FROM case_manager_cases WHERE id=?",
                    (case_id,),
                ).fetchone()
                if row:
                    priority.extend(contact_unit_values(row["court_contact"]))
                    priority.extend(contact_unit_values(row["party_contact"]))
                priority.extend(
                    r[0]
                    for sql in (
                        "SELECT DISTINCT court FROM case_manager_case_numbers WHERE case_id=? AND court<>'' ORDER BY court",
                        "SELECT DISTINCT court FROM case_manager_hearings WHERE case_id=? AND court<>'' ORDER BY court",
                        "SELECT DISTINCT court FROM case_manager_appeals WHERE case_id=? AND court<>'' ORDER BY court",
                    )
                    for r in conn.execute(sql, (case_id,)).fetchall()
                )
            if include_contacts:
                for row in conn.execute("SELECT court_contact, party_contact FROM case_manager_cases").fetchall():
                    contact_units.extend(contact_unit_values(row["court_contact"]))
                    contact_units.extend(contact_unit_values(row["party_contact"]))
        existing_options = split_options([*existing_case_numbers, *existing_reminders])
        first_options = [*priority, *contact_units] if include_contacts else priority
        return option_response(COURT_OPTIONS, existing_options, q, limit, priority_options=first_options)

    def snapshot_options() -> Dict[str, List[str]]:
        return {
            "case_number_types": case_number_types(limit=300).get("items", []),
            "preservation_types": preservation_types(limit=300).get("items", []),
            "courts": court_options(limit=500).get("items", []),
        }

    return snapshot_options
