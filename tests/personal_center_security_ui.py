"""Isolated personal-center startup and biometric regression checks.

Run directly with Playwright's bundled Chromium; no live data or native app required.
"""
from pathlib import Path
import os
from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parents[1] / 'frontend'
with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, **({"executable_path": os.environ["STELLA_TEST_CHROMIUM"]} if os.environ.get("STELLA_TEST_CHROMIUM") else {}))
        context = browser.new_context()
        context.add_init_script('''
          window.__calls = [];
          window.webkit = {messageHandlers: {biometric: {postMessage(message) {
            window.__calls.push(message.action);
            if (message.action === 'available') window.__availableId = message.requestId;
            if (message.action === 'verify') {
              setTimeout(() => window.__pcBiometricReply(window.__availableId, {available:true}), 10);
              setTimeout(() => window.__pcBiometricReply(message.requestId, {token:'valid'}), 20);
            }
          }}}};
          const originalFetch = window.fetch;
          window.fetch = async (url, options = {}) => {
            if (!String(url).startsWith('/api/personal-center/')) return originalFetch(url, options);
            window.__calls.push(String(url));
            if (String(url).endsWith('/security/status')) {
              await new Promise(resolve => setTimeout(resolve, 300));
              return new Response(JSON.stringify({protected:true, needs_setup:false, password_set:true, biometric_enabled:true, remember_session:true, session_valid:options.headers?.['x-pc-token'] === 'valid'}));
            }
            if (String(url).endsWith('/password-vault')) return new Response(JSON.stringify({payload:null, revision:0}));
            if (String(url).endsWith('/password-vault/key')) return new Response(JSON.stringify({key:'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA'}));
            return new Response('{}');
          };
        ''')
        page = context.new_page()
        def serve(route):
            name = route.request.url.rsplit('/', 1)[-1].split('?', 1)[0]
            path = root / name
            if path.is_file():
                route.fulfill(body=path.read_bytes(), content_type='text/html' if name.endswith('.html') else 'application/javascript')
            else:
                route.fulfill(status=404, body='')
        page.route('http://localhost/**', serve)
        page.goto('http://localhost/personal-center.html')
        page.evaluate("window.postMessage({type:'apex:personal-center-open'}, location.origin)")
        page.wait_for_selector('#gatePassword', timeout=2500)
        assert page.evaluate("!window.__calls.some(x => x.endsWith('/password-vault'))")
        # A biometric request can complete while the availability probe is still pending.
        page.get_by_role('button', name='使用指纹解锁').click()
        page.wait_for_selector('.vault-workspace', timeout=2500)
        assert page.evaluate("localStorage.getItem('pc_session_token')") == 'valid'
        page.reload()
        page.wait_for_selector('.vault-workspace', timeout=2500)
        assert page.locator('#gate').is_hidden()
        # An invalid saved token must not be accepted merely because status returned 200.
        page.evaluate("localStorage.setItem('pc_session_token', 'expired')")
        page.reload()
        page.wait_for_selector('#gatePassword', timeout=2500)
        assert page.locator('#gate').is_visible()
        assert page.evaluate("localStorage.getItem('pc_session_token')") is None
        browser.close()
        print('Personal center startup, biometric, and session checks passed')
