"""Exercise production cache middleware with anonymous downstream responses."""
import asyncio
from types import SimpleNamespace
import unittest

from starlette.responses import Response

from backend.main import disable_frontend_asset_cache


class FrontendAssetCacheTests(unittest.TestCase):
    def response(self, *, status=200, media_type='text/css', version='abc123'):
        request = SimpleNamespace(url=SimpleNamespace(path='/static/case-workflows.css'),
                                  query_params={'v': version})
        original = Response(status_code=status, media_type=media_type,
                            headers={'WWW-Authenticate': 'Basic realm="Anonymous test"'} if status == 401 else {})

        async def downstream(_):
            return original

        return asyncio.run(disable_frontend_asset_cache(request, downstream))

    def test_failures_and_redirects_never_become_immutable(self):
        for status in (302, 401, 403, 404, 500, 503):
            with self.subTest(status=status):
                response = self.response(status=status)
                self.assertEqual(response.headers['Cache-Control'], 'no-store')
                if status == 401:
                    self.assertIn('WWW-Authenticate', response.headers)

    def test_login_html_never_occupies_a_versioned_asset_url(self):
        self.assertEqual(self.response(media_type='text/html').headers['Cache-Control'], 'no-store')

    def test_successful_asset_caching_and_revalidation_are_preserved(self):
        for status in (200, 206, 304):
            with self.subTest(status=status):
                self.assertEqual(self.response(status=status).headers['Cache-Control'],
                                 'public, max-age=31536000, immutable')
        for version in ('', 'invalid version'):
            with self.subTest(version=version):
                self.assertEqual(self.response(version=version).headers['Cache-Control'], 'no-cache')
