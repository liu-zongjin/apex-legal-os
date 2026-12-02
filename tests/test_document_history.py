import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.document_generators import create_router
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
