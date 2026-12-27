"""The paired phone can read case details without copying desktop-only resources."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from backend import main
from backend.case_manager_schema import ensure_case_manager_schema
from backend.database import connect_database
from backend.database_bootstrap import init_db
from backend.judicial_judgment_reminders import judgment_deadline_fields
from backend.phone_offline import case_index, read_cases
from backend.series_schema import ensure_series_schema


class PhoneOfflineTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / 'fixture.db'
        init_db(self.path, self.db)
        ensure_case_manager_schema(self.db, base_reminder_days=[1], preservation_reminder_days=[7],
                                   default_reminder_time='09:00')
        ensure_series_schema(self.db)
        self.enterContext(patch.object(main, 'get_db', self.db))

    def db(self):
        return connect_database(self.path, close_on_exit=True)

    def test_readonly_index_keeps_summary_and_adds_details_and_reminders(self):
        with self.db() as db:
            db.executescript("""
                INSERT INTO case_manager_cases
                    (id,title,case_type,current_stage,memo,court_contact,party_contact,created_at,updated_at)
                    VALUES (1,'匿名案','合同纠纷','二审','<p>已核对</p>','【诉讼阶段】
【联系人组】
组ID：勿传
身份：法官
姓名：示例甲
电话：00000
邮箱：
排序：1','联系人乙 <contact@example.test>','a','b');
                INSERT INTO case_manager_parties(case_id,party_group,role,name,credit_code,created_at,updated_at)
                    VALUES (1,'client','被告','某公司','勿传','a','b'),(1,'other','原告','示例丙','勿传','a','b');
                INSERT INTO case_manager_case_numbers
                    (case_id,number_type,case_no,court,handler_contact,first_filing_at,created_at,updated_at)
                    VALUES (1,'一审','甲号','甲院','示例甲 00000','2026-01-01','a','b'),
                           (1,'二审','乙号','乙院','示例乙 00011','','a','b');
                INSERT INTO case_manager_todos(case_id,title,todo_title,status,remind_at,notes,created_at,updated_at)
                    VALUES (1,'匿名案','阅卷','completed','2026-10-01','已办','a','b'),
                           (1,'匿名案','备庭','pending','2026-11-02 10:00','需要原件','a','b');
                INSERT INTO case_manager_hearings(case_id,title,hearing_at,location,case_no,created_at,updated_at)
                    VALUES (1,'匿名案','2026-11-05 10:00','第一庭','乙号','a','b');
                INSERT INTO case_manager_preservations
                    (case_id,title,deadline_at,asset_content,renewal_court,created_at,updated_at)
                    VALUES (1,'匿名案','2027-10-05','房产','甲院','a','b');
                INSERT INTO case_manager_milestones(case_id,title,happened_at,created_at,updated_at)
                    VALUES (1,'交换证据','2026-10-13','a','b');
            """)
            pending = judgment_deadline_fields('first', recorded_start=None, received_at='2026-11-01')
            db.execute("""INSERT INTO case_manager_appeals
                          (case_id,title,appeal_type,start_at,notes,created_at,updated_at)
                          VALUES (1,'匿名案','上诉',:start_at,:notes,'a','b')""", pending)
        case, = case_index()
        self.assertEqual(case['client'], '某公司')
        self.assertEqual(case['opponent'], '示例丙')
        self.assertEqual(case['todos'], ['2026-11-02 备庭'])
        self.assertEqual(case['case_number'], '甲号、乙号')
        self.assertNotIn('勿传', json.dumps(case, ensure_ascii=False))
        data = case['details']
        self.assertEqual((data['case_type'], data['current_stage'], data['memo']), ('合同纠纷', '二审', '已核对'))
        self.assertEqual(data['court_contact'], '【诉讼阶段】\n身份：法官\n姓名：示例甲\n电话：00000')
        self.assertEqual(data['party_contact'], '联系人乙 <contact@example.test>')
        self.assertEqual(data['parties'][0], {'party_group': 'client', 'role': '被告', 'name': '某公司'})
        self.assertEqual(data['case_numbers'][0]['first_filing_at'], '2026-01-01')
        self.assertEqual(data['case_numbers'][1]['handler_contact'], '示例乙 00011')
        self.assertCountEqual([todo['notes'] for todo in data['todos']], ['需要原件', '已办'])
        self.assertEqual(data['hearings'][0]['location'], '第一庭')
        self.assertEqual(data['preservations'][0]['deadline_at'], '2027-10-05')
        self.assertEqual(data['milestones'][0]['title'], '交换证据')
        appeal, = data['appeals']
        self.assertEqual(appeal['reminder_status'], '待核送达日')
        self.assertFalse(appeal.get('start_at') or appeal.get('deadline_at'))
        with self.db() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM research_projects').fetchone()[0], 0)

    def test_full_history_plain_text_latest_project_only_no_resources_or_raw_sms(self):
        with self.db() as db:
            db.executescript("""
                INSERT INTO case_manager_cases(id,title,created_at,updated_at) VALUES (1,'匿名案','a','b');
                INSERT INTO research_projects(id,case_id,name,created_at,updated_at)
                    VALUES (1,1,'旧','a','a'),(2,1,'新','a','b');
                INSERT INTO research_case_ledgers(project_id,title,content,resources_json,source_type,created_at,updated_at)
                    VALUES (1,'旧台账','勿传','[]','','a','b'),
                           (2,'进展','<div>归档<a href="file:///勿传">清单</a></div>','["/勿传"]','','a','b'),
                           (2,'司法短信','勿传','[]','case_manager_sms','b','b');
            """)
            db.executemany("""INSERT INTO research_case_memo_entries
                (project_id,title,content,happened_at,resources_json,created_at,updated_at)
                VALUES (2,?,?,?,'["/勿传"]','a','b')""",
                [(f'记录{i}', '说明<img src="data:image/png;base64,勿传">', f'2026-10-0{i}') for i in range(1, 8)])
        case, = case_index()
        self.assertNotIn('勿传', json.dumps(case, ensure_ascii=False))
        self.assertNotIn('记录2', case['notes'])
        self.assertIn('记录3', case['notes'])
        data = case['details']
        self.assertEqual([e['title'] for e in data['records']], [f'记录{i}' for i in range(7, 0, -1)])
        self.assertEqual(data['records'][0]['content'], '说明')
        self.assertEqual(data['ledgers'][0]['title'], '司法短信')
        self.assertEqual(data['ledgers'][1]['content'], '归档清单')

    def test_archived_series_children_claim_overrides_deleted_parents_and_bounded_queries(self):
        def count_queries(db):
            queries = []
            db.set_trace_callback(queries.append)
            cases = read_cases(db)
            db.set_trace_callback(None)
            return len(queries), cases

        with self.db() as db:
            db.executescript("""
                INSERT INTO case_manager_cases(id,title,case_kind,parent_series_id,source_status,created_at,updated_at)
                    VALUES (1,'母案','series',NULL,'archived','a','b'),(2,'子案','series_child',1,'active','a','b'),
                           (3,'已删母案','series',NULL,'deleted','a','b'),(4,'隐藏案','series_child',3,'active','a','b'),
                           (5,'已删子案','series_child',1,'deleted','a','b');
                INSERT INTO case_manager_series_profiles(series_case_id,common_facts,created_at,updated_at)
                    VALUES (1,'共同事实','a','b');
                INSERT INTO case_manager_claims(id,case_id,parent_claim_id,claim_mode,claim_text,created_at,updated_at)
                    VALUES (1,1,NULL,'common','请求甲','a','b'),(2,1,NULL,'common','请求乙','a','b'),
                           (3,2,1,'exclude','','a','b'),(4,2,2,'supplement','补充乙','a','b');
                INSERT INTO case_manager_todos(case_id,title,todo_title,created_at,updated_at)
                    VALUES (4,'隐藏案','勿传','a','b');
            """)
            count, cases = count_queries(db)
            self.assertEqual({item['id'] for item in cases}, {1, 2})
            self.assertTrue(all(item['archived'] for item in cases))
            self.assertNotIn('勿传', json.dumps(cases, ensure_ascii=False))
            parent, child = [c['details'] for c in sorted(cases, key=lambda c: c['id'])]
            self.assertEqual(parent['common_facts'], '共同事实')
            self.assertEqual(child['parent_series_id'], 1)
            self.assertEqual([c['claim_text'] for c in child['claims']], ['请求乙\n补充乙'])
            db.executemany("""INSERT INTO case_manager_cases(title,created_at,updated_at)
                              VALUES (?,'a','b')""", [(f'普通案{i}',) for i in range(100)])
            self.assertEqual(count_queries(db)[0], count)
