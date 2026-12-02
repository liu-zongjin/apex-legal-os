"""Isolated case-manager HTTP fixture using the real schema and registrars."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.case_manager import register_case_manager_routes
from backend.database import connect_database
from backend.database_bootstrap import init_db
from backend.series_manager import register_series_manager_routes


def case_manager_client(db_path: Path, *, ai_call=None):
    def get_db():
        return connect_database(db_path, close_on_exit=True)

    init_db(db_path, get_db)
    app = FastAPI()
    frontend = Path(__file__).resolve().parents[1] / 'frontend'
    calendar_hooks = register_case_manager_routes(app, get_db, frontend, ai_call=ai_call)
    register_series_manager_routes(app, get_db, calendar_hooks=calendar_hooks)
    return TestClient(app), get_db
