"""Exercise the actual opponent creation route against a disposable database."""
import tempfile
import unittest
from pathlib import Path

from tests.case_manager_fixture import case_manager_client


class OpponentCreationTests(unittest.TestCase):
    def test_create_company_and_person(self):
        with tempfile.TemporaryDirectory() as directory:
            client, _ = case_manager_client(Path(directory) / 'test.sqlite')
            self.addCleanup(client.close)
            for name, kind in [('匿名公司', '单位'), ('匿名个人', '个人')]:
                response = client.post('/api/case-manager/opponents', json={'name': name, 'opponent_type': kind, 'contacts': [{'name': '联系人', 'phone': '123'}]})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()['name'], name)
                self.assertEqual(response.json()['contact_person'], '联系人')
                self.assertEqual(client.post('/api/case-manager/opponents', json={'name': name}).status_code, 409)


if __name__ == '__main__':
    unittest.main()
