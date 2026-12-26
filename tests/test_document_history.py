import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.document_generators import create_router
from backend.document_schema import _init_suohan_tables
from backend.migrations import migrate_database


def test_document_history_round_trip_and_write_failure():
    with TemporaryDirectory() as directory:
        root = Path(directory)
        database = root / 'test.db'
        migrate_database(database)
        def db():
            return sqlite3.connect(database)
        app = FastAPI()
        app.include_router(create_router(db, frontend_dir=root))
        client = TestClient(app)
        payload = {'court': '测试法院', 'clients': ['测试委托人'], 'lawyers': ['测试律师'],
                   'caseType': '测试案由', 'caseNumber': '测试案号', 'stages': ['一审'],
                   'date': '2026-12-02', 'repName': '测试代表', 'repTitle': '测试职务'}
        for prefix in ('suohan', 'power-attorney', 'rep-identity-cert'):
            endpoint = '/api/' + prefix
            response = client.post(endpoint + '/save-history', json=payload)
            assert response.status_code == 200
            history = client.get(endpoint + '/history').json()['history']
            assert history[0]['clients'] == payload['clients']
            assert history[0]['date'] == payload['date']
            if prefix == 'rep-identity-cert':
                assert (history[0]['repName'], history[0]['repTitle']) == ('测试代表', '测试职务')
            else:
                assert history[0]['caseNumber'] == '测试案号'
            assert client.delete(endpoint + '/history/' + str(history[0]['id'])).status_code == 200
            assert client.get(endpoint + '/history').json()['history'] == []
        with db() as conn:
            conn.execute('DROP TABLE document_history')
        for prefix in ('suohan', 'power-attorney', 'rep-identity-cert'):
            response = client.post('/api/' + prefix + '/save-history', json=payload)
            assert response.status_code == 500
            assert '保存失败' in response.json()['detail']


def test_history_skips_corrupt_rows_without_disclosing_content(tmp_path, caplog):
    database = tmp_path / "history.db"
    migrate_database(database)
    app = FastAPI()
    app.include_router(create_router(lambda: sqlite3.connect(database), frontend_dir=tmp_path))
    client = TestClient(app)
    for doc_type in ("suohan", "power_attorney", "rep_identity_cert"):
        with sqlite3.connect(database) as conn:
            conn.executemany(
                "INSERT INTO document_history(doc_type, clients, stages) VALUES (?, ?, ?)",
                [(doc_type, '["测试委托人"]', '["一审"]'), (doc_type, '破损记录内容', '[]'),
                 (doc_type, '{"name":"破损记录内容"}', '[]')],
            )
        result = client.get("/api/" + doc_type.replace("_", "-") + "/history").json()["history"]
        assert [item["clients"] for item in result] == [["测试委托人"]]
        if doc_type != "rep_identity_cert":
            assert result[0]["stages"] == ["一审"]
            assert result[0]["lawyerContacts"] == []
    assert caplog.text.count("field=clients") == 6
    assert "破损记录内容" not in caplog.text
    with sqlite3.connect(database) as conn:
        assert conn.execute("SELECT COUNT(*) FROM document_history").fetchone()[0] == 9


def test_suohan_option_types_and_request_errors(tmp_path):
    database = tmp_path / "options.db"
    with sqlite3.connect(database) as conn:
        _init_suohan_tables(conn)
    app = FastAPI()
    app.include_router(create_router(lambda: sqlite3.connect(database), frontend_dir=tmp_path))
    client = TestClient(app)
    url = "/api/suohan/options"
    options = {
        "court": {"name": "测试法院", "province": "测试省", "city": "测试市"},
        "client": {"name": "测试'委托人"},
        "lawyer": {"name": "测试律师", "phone": "001"},
        "party": {"name": "测试对方"},
        "caseType": {"name": "测试案由", "category": "测试分类"},
        "stage": {"name": "测试阶段"},
    }
    for kind, option in options.items():
        payload = {"type": kind, **option}
        assert client.post(url, json=payload).status_code == 200
        assert client.post(url, json=payload).status_code == 400
        assert client.get(url, params={"type": kind}).json() == {kind: [option]}
    invalid = {"type": "suohan_clients", "name": options["client"]["name"]}
    assert client.post(url, json=invalid).status_code == 400
    assert client.delete(url, params=invalid).status_code == 400
    expected = {kind: [option] for kind, option in options.items()}
    assert client.get(url).json() == client.get(url, params=invalid).json() == expected
    for kind, option in options.items():
        params = {"type": kind, "name": option["name"]}
        assert client.delete(url, params=params).status_code == 200
        assert client.delete(url, params=params).status_code == 404
    assert client.get(url).json() == {kind: [] for kind in options}

    response = client.post("/api/suohan/generate", json={
        "court": "测试法院", "clients": [], "lawyers": [], "parties": [], "caseType": "",
        "stages": [], "date": "", "lawyerContacts": [], "format": "pdf",
    })
    assert response.status_code == 400
    assert response.json()["detail"] == "暂不支持PDF格式"
