"""Static contracts for the system appearance theme synchronisation."""

from pathlib import Path
import re
import subprocess
import unittest
from backend.pwa import PWA_SHELL_VERSION


ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"


class ThemeSyncContractTests(unittest.TestCase):
    def test_shared_theme_script_reads_and_listens_to_system_appearance(self):
        source = (FRONTEND / "color-theme.js").read_text(encoding="utf-8")

        self.assertIn("(prefers-color-scheme: dark)", source)
        self.assertIn("systemThemeMedia.addEventListener('change'", source)
        self.assertIn("systemThemeMedia.addListener", source)
        self.assertIn("applyMode(currentDarkMode())", source)
        self.assertIn("if (!savedMode()) applyMode(!!event.matches)", source)

    def test_main_app_reads_system_appearance_and_reacts_to_changes(self):
        source = (FRONTEND / "app.js").read_text(encoding="utf-8")

        self.assertIn("const APEX_SYSTEM_THEME_QUERY = '(prefers-color-scheme: dark)'", source)
        self.assertIn("state.darkMode = getPreferredDarkMode()", source)
        self.assertIn("const syncSystemTheme = event =>", source)
        self.assertIn("systemThemeMedia.addEventListener('change', syncSystemTheme)", source)
        self.assertIn("saveTheme(false)", source)

    def test_offline_shell_precaches_the_updated_theme_assets(self):
        worker = (FRONTEND / "case-manager-sw.js").read_text(encoding="utf-8")

        # The main shell and case shell retain their own completion markers;
        # the home bundle version must match the online entry point.
        index = (FRONTEND / 'index.html').read_text()
        self.assertIn(f'/static/case-manager.js?v={PWA_SHELL_VERSION}', worker)
        for asset in ("app-bootstrap.js", "color-theme.js", "apex-design-tokens.css"):
            pattern = r'/static/' + re.escape(asset) + r'\?v=[\w.-]+'
            expected = re.search(pattern, index)
            self.assertIsNotNone(expected, asset)
            self.assertIn(expected[0], re.findall(pattern, worker))

    def test_all_page_entries_load_the_same_palette_and_preference_listener(self):
        index = (FRONTEND / "index.html").read_text()
        pages = list(FRONTEND.glob('*.html')) + [ROOT / "fada-wang" / "fada_wang_search.html"]
        for asset in ("color-theme.js", "apex-design-tokens.css"):
            pattern = r'/static/' + re.escape(asset) + r'\?v=[\w.-]+'
            expected = re.search(pattern, index)[0]
            for path in pages:
                with self.subTest(page=path.name, asset=asset):
                    self.assertEqual(re.findall(pattern, path.read_text()), [expected])

    def test_accent_settings_apply_on_startup_and_across_open_pages(self):
        index = (FRONTEND / "index.html").read_text()
        options = re.findall(r'class="theme-option"[^>]*data-color-theme="([^"]+)"', index)
        self.assertIn('black', options)
        script = r'''
const fs = require('fs'), vm = require('vm'), assert = require('assert/strict');
const events = {}, channels = {};
const root = {dataset: {}, classList: {toggle() {}}};
const context = {
  document: {documentElement: root, body: {dataset: {}, classList: root.classList},
    readyState: 'complete', querySelector: () => null, getElementById: () => null},
  localStorage: {getItem: key => key === 'legal_kb_color_theme' ? 'black' : 'light'},
  location: {origin: 'https://fixture.test', pathname: '/fada-wang'},
  addEventListener: (name, listener) => events[name] = listener,
  BroadcastChannel: class {
    constructor(name) { this.name = name; }
    addEventListener(_, listener) { channels[this.name] = listener; }
  }
};
context.window = context;
vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), context);
function check(theme) {
  assert.equal(root.dataset.colorTheme, theme);
  assert.equal(context.document.body.dataset.colorTheme, theme);
  assert.equal(context.document.body.dataset.themeSurface, undefined);
}
check('black');
const options = process.argv.slice(2);
assert.deepEqual(Array.from(context.apexColorThemes).sort(), options.sort());
for (const theme of options) {
  events.message({origin: context.location.origin, data: {type: 'colorTheme', theme}});
  check(theme);
  events.storage({key: 'legal_kb_color_theme', newValue: 'blue'});
  check('blue');
  channels['legal-kb-color-theme']({data: theme});
  check(theme);
}
events.storage({key: 'legal_kb_color_theme', newValue: 'unknown'});
check('red');
'''
        subprocess.run(['node', '-e', script, str(FRONTEND / 'color-theme.js'), *options], check=True)

    def test_shared_theme_follows_system_until_user_picks_a_mode(self):
        script = r'''
const fs = require('fs'), vm = require('vm');
let saved = null, systemDark = true;
const events = {}, media = {matches: true, addEventListener: (_, callback) => events.system = callback};
const root = {classList: {values: new Set(), toggle(name, on) {on ? this.values.add(name) : this.values.delete(name);}}, dataset: {}};
const context = {
  document: {documentElement: root, body: null, readyState: 'complete', querySelector: () => null, getElementById: () => null},
  localStorage: {getItem: () => saved}, location: {pathname: '/'},
  matchMedia: () => media, addEventListener: (name, callback) => events[name] = callback,
  BroadcastChannel: class {addEventListener() {}},
};
context.window = context;
vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), context);
const dark = () => root.classList.values.has('dark-mode');
if (!dark()) throw Error('system dark was not applied');
saved = 'light'; events.storage({key: 'theme', newValue: 'light'});
if (dark()) throw Error('explicit light was not applied');
events.system({matches: true});
if (dark()) throw Error('system change overrode explicit light');
saved = 'dark'; events.storage({key: 'theme', newValue: 'dark'});
if (!dark()) throw Error('explicit dark was not applied');
saved = null; systemDark = false; media.matches = false;
events.storage({key: 'theme', newValue: null});
if (dark()) throw Error('clearing preference did not return to system light');
'''
        subprocess.run(['node', '-e', script, str(FRONTEND / 'color-theme.js')], check=True)


if __name__ == "__main__":
    unittest.main()
