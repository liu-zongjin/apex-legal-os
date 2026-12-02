import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from backend.database import connect_database, read_snapshot, reset_runtime_configuration_for_tests


class DatabaseRuntimeTests(unittest.TestCase):
    def setUp(self):
        reset_runtime_configuration_for_tests()

    def test_connection_enables_foreign_keys_busy_timeout_and_wal(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "runtime.db"
            with connect_database(path) as connection:
                self.assertEqual(connection.execute("PRAGMA foreign_keys").fetchone()[0], 1)
                self.assertEqual(connection.execute("PRAGMA busy_timeout").fetchone()[0], 5000)
                self.assertEqual(connection.execute("PRAGMA journal_mode").fetchone()[0].lower(), "wal")
                self.assertEqual(connection.execute("PRAGMA synchronous").fetchone()[0], 1)

    def test_request_connection_commits_or_rolls_back_and_closes(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "runtime.db"
            with connect_database(path, close_on_exit=True) as connection:
                connection.execute("CREATE TABLE item (id INTEGER PRIMARY KEY)")
                connection.execute("INSERT INTO item VALUES (1)")
            with self.assertRaises(sqlite3.ProgrammingError):
                connection.execute("SELECT 1")

            with self.assertRaisesRegex(ValueError, "fixture rollback"):
                with connect_database(path, close_on_exit=True) as failed:
                    failed.execute("INSERT INTO item VALUES (2)")
                    raise ValueError("fixture rollback")
            with self.assertRaises(sqlite3.ProgrammingError):
                failed.execute("SELECT 1")
            with connect_database(path, close_on_exit=True) as fresh:
                self.assertEqual([row[0] for row in fresh.execute("SELECT id FROM item")], [1])

    def test_request_context_inside_snapshot_does_not_close_borrowed_connection(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "runtime.db"
            def get_db():
                return connect_database(path, close_on_exit=True)

            with get_db() as connection:
                connection.execute("CREATE TABLE item (id INTEGER PRIMARY KEY)")
                with connection:
                    connection.execute("INSERT INTO item VALUES (1)")
                self.assertEqual(connection.execute("SELECT id FROM item").fetchone()[0], 1)

            with read_snapshot(get_db):
                with get_db() as borrowed:
                    self.assertEqual(borrowed.execute("SELECT id FROM item").fetchone()[0], 1)
                self.assertIs(get_db(), borrowed)
                self.assertEqual(borrowed.execute("PRAGMA query_only").fetchone()[0], 1)
            with self.assertRaises(sqlite3.ProgrammingError):
                borrowed.execute("SELECT 1")

    def test_wal_can_be_disabled_for_compatibility(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch.dict(
            os.environ, {"LEGAL_KB_SQLITE_WAL": "0"}
        ):
            path = Path(directory) / "runtime.db"
            with sqlite3.connect(path) as seed:
                seed.execute("CREATE TABLE item (id INTEGER PRIMARY KEY)")
            with connect_database(path) as connection:
                self.assertNotEqual(connection.execute("PRAGMA journal_mode").fetchone()[0].lower(), "wal")


if __name__ == "__main__":
    unittest.main()
