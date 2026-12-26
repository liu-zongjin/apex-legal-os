import asyncio
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from fastapi import HTTPException
from backend.mingsi_chapter_service import _load_metadata

from backend.business_profile import KEY, chapter_approver, firm_defaults
from backend.automated_filing import _ensure_schema
from backend.document_schema import _init_power_attorney_tables
from backend.main import _init_suohan_defaults, _init_suohan_tables


class BusinessProfileTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / 'anonymous.db'

    def tearDown(self):
        self.directory.cleanup()

    def get_db(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def test_unconfigured_installation_has_no_business_identity(self):
        with self.get_db() as conn:
            self.assertTrue(all(not value for value in firm_defaults(conn).values()))
        self.assertEqual(chapter_approver(self.get_db), '')

    def test_identity_and_bank_are_read_from_database(self):
        with self.get_db() as conn:
            conn.execute('CREATE TABLE app_preferences(preference_key TEXT PRIMARY KEY,value_json TEXT,updated_at TEXT)')
            conn.execute('INSERT INTO app_preferences VALUES(?,?,?)',
                         (KEY, json.dumps({'firm': {'name': '匿名测试律所', 'account': 'TEST-ACCOUNT'},
                                           'chapter_approver': '匿名审批人'}), 'fixture'))
        with self.get_db() as conn:
            self.assertEqual(firm_defaults(conn)['account'], 'TEST-ACCOUNT')
            self.assertEqual(firm_defaults(conn)['address'], '')
        self.assertEqual(chapter_approver(self.get_db), '匿名审批人')
        other = sqlite3.connect(':memory:')
        self.assertEqual(firm_defaults(other)['account'], '')
        other.close()

    def test_filing_initialization_never_seeds_people_or_contacts(self):
        _ensure_schema(self.get_db)
        with self.get_db() as conn:
            for table in ('automated_filing_agent_profiles', 'automated_filing_service_contacts',
                          'automated_filing_legal_rep_phones'):
                self.assertEqual(conn.execute('SELECT COUNT(*) FROM ' + table).fetchone()[0], 0)
            conn.execute('INSERT INTO automated_filing_agent_profiles(name,updated_at) VALUES(?,?)',
                         ('匿名律师', 'fixture'))
        _ensure_schema(self.get_db)
        with self.get_db() as conn:
            self.assertEqual(conn.execute('SELECT name FROM automated_filing_agent_profiles').fetchone()[0], '匿名律师')

    def test_missing_approver_stops_before_external_requests(self):
        with self.assertRaises(HTTPException) as raised:
            asyncio.run(_load_metadata(object(), ''))
        self.assertEqual(raised.exception.status_code, 422)

    def test_document_initialization_preserves_only_public_taxonomies(self):
        with self.get_db() as conn:
            _init_suohan_tables(conn)
            _init_suohan_defaults(conn)
            conn.execute("UPDATE suohan_courts SET city='自定义' WHERE id=1")
            _init_suohan_defaults(conn)
            self.assertEqual(conn.execute("SELECT city FROM suohan_courts WHERE id=1").fetchone()[0], '自定义')
            for table in ('suohan_lawyers', 'suohan_clients', 'suohan_parties'):
                self.assertEqual(conn.execute('SELECT COUNT(*) FROM ' + table).fetchone()[0], 0)
            self.assertGreater(conn.execute('SELECT COUNT(*) FROM suohan_case_types').fetchone()[0], 0)
            self.assertGreater(conn.execute('SELECT COUNT(*) FROM suohan_stages').fetchone()[0], 0)

    def test_failed_taxonomy_insert_rolls_back_the_batch(self):
        with self.get_db() as conn:
            _init_suohan_tables(conn)
            conn.execute("""CREATE TRIGGER stop_seed BEFORE INSERT ON suohan_case_types
                            BEGIN SELECT RAISE(ABORT, 'seed failed'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, 'seed failed'), self.get_db() as conn:
            _init_suohan_defaults(conn)
        with self.get_db() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM suohan_courts").fetchone()[0], 0)

    def test_legacy_client_title_is_added_once_and_preserved(self):
        with self.get_db() as conn:
            conn.execute("CREATE TABLE power_attorney_client_details(name TEXT UNIQUE)")
            conn.execute("INSERT INTO power_attorney_client_details VALUES ('测试委托人')")
            _init_power_attorney_tables(conn)
            self.assertEqual(conn.execute("SELECT title FROM power_attorney_client_details").fetchone()[0], '')
            conn.execute("UPDATE power_attorney_client_details SET title='测试职务'")
            _init_power_attorney_tables(conn)
            row = conn.execute("SELECT name, title FROM power_attorney_client_details").fetchone()
            self.assertEqual(tuple(row), ('测试委托人', '测试职务'))
