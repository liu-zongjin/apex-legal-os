"""Keep source provenance and existing form bindings explicit."""
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class TribunalCatalogTests(unittest.TestCase):
    def test_catalog_is_deduplicated_and_source_dated(self):
        data = json.loads((ROOT / 'frontend/apex-tribunal-arbitration.json').read_text())
        items = data['items']
        names = [item['name'] for item in items]
        self.assertEqual(len(names), len(set(names)))
        self.assertTrue(all(item['source'] in data['sources'] and item['province'] for item in items))
        self.assertTrue(all(source['url'].startswith('https://') and source['year'] for source in data['sources'].values()))
        self.assertTrue(set(data['priority']).issubset(names))
        for name in ('北京仲裁委员会','上海仲裁委员会','广州仲裁委员会','深圳国际仲裁院',
                     '武汉仲裁委员会','南京仲裁委员会','佛山仲裁委员会','宁德仲裁委员会'):
            self.assertIn(name, names)
        self.assertNotIn('莱芜仲裁委员会', names)
        self.assertTrue(any(item.get('branch') for item in items))

    def test_consumers_load_the_same_picker(self):
        for name in ('case-manager.html','suohan-generator.html','document-bundle-generator.html','automation-filing.html'):
            page = (ROOT / 'frontend' / name).read_text()
            self.assertIn('/static/apex-tribunal-picker.js?v=1',page,name)
            self.assertIn('/static/apex-tribunal-picker.css?v=1',page,name)
        manager = (ROOT / 'frontend/case-manager.js').read_text()
        self.assertIn('data-apex-tribunal', manager)
        self.assertIn('chooseSeriesCellTribunal', manager)
        self.assertIn("row.querySelector('[data-series-lookup=\"courts\"]')", manager)
        self.assertIn('data-apex-tribunal="court"', (ROOT / 'frontend/automation-filing.html').read_text())


if __name__ == '__main__': unittest.main()
