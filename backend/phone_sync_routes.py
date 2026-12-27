"""Mobile surface, including HTTP verbs. New desktop features are not implicitly shared."""
import re

_CASE = '/api/case-manager/'
_LISTS = r'(?:cases|todos|hearings|appeals|preservations)'
_READ = {
    '/', '/case-manager', '/manifest.webmanifest', '/brand-logo.png', '/favicon.ico',
    '/api/brand', '/api/home-backgrounds', '/api/pwa/session-status',
    '/api/platform-capabilities', '/api/preferences/default-search-scope', '/api/domains/pending-count',
    '/api/appearance', '/api/appearance/logo', '/user-manual', '/user-manual.md',
    '/api/home/reminder-center', '/api/case-stats', '/api/stats', '/api/articles',
    '/api/domains', '/api/domains/discovery-status', '/api/authors', '/api/custom-tags',
    '/api/tag-categories', '/api/notes/all', '/api/notes/search', '/api/preferences/saved-views',
    '/api/national-laws/directory', '/api/kb-stats', '/kb-stats', '/recommendations',
    '/api/recommendations', '/api/preferences/legal-assistant-tool-order',
}
_READ.update(_CASE + name for name in (
    'dashboard', 'cases', 'events', 'offline-snapshot', 'todos', 'hearings', 'appeals',
    'preservations', 'case-lookup', 'case-number-types', 'case-stages', 'case-types',
    'clients', 'client-case-numbers', 'opponents', 'party-lookup', 'party-roles',
    'court-options', 'preservation-types', 'series-options', 'judicial-messages',
    'prepaid-expenses', 'prepaid-expenses/categories', 'prepaid-expenses/presets',
))
_RULES = {
    'GET': (
        r'/static/(?:[\w.-]+/)*[\w. ()-]+\.(?:js|css|png|svg|webp|gif|jpg|jpeg|ico|json|woff2?|ttf)',
        r'/(?:apple-touch-icon|app-icon)(?:-[0-9x]+)?(?:-precomposed)?\.png',
        r'/api/(?:notes|case-reading-notes|reading-note-links)/[0-9]+',
        r'/api/article-images/[\w.-]+', r'/api/articles/[0-9]+(?:/summary|/editor-layout)?',
        _CASE + r'(?:clients|opponents|judicial-messages|cases|todos|hearings|appeals|preservations)/[0-9]+',
        _CASE + r'managed-options/[\w-]+',
        _CASE + r'series/[0-9]+(?:/overview|/children(?:/[0-9]+)?|/daily-reminders)?',
    ),
    'POST': (
        r'/api/notes', r'/api/articles/blank',
        _CASE + _LISTS, _CASE + r'clients', _CASE + r'todos/[0-9]+/complete', _CASE + r'preservations/batch',
    ),
    'PUT': (
        r'/api/notes/[0-9]+', r'/api/articles/[0-9]+/(?:editor|pinned|title|author|summary)',
        r'/api/preferences/saved-views', _CASE + r'clients/[0-9]+',
        _CASE + _LISTS + r'/[0-9]+', _CASE + r'cases/[0-9]+/pinned',
    ),
    'DELETE': (r'/api/notes/[0-9]+',),
}


def allowed_request(method, path):
    if '..' in path or '\\' in path or '//' in path:
        return False
    if method == 'GET' and path in _READ:
        return True
    return any(re.fullmatch(pattern, path) for pattern in _RULES.get(method, ()))


def change_areas(path):
    # Called only for successful writes. Exclude probes, search and preview requests.
    if re.fullmatch(r'/api/case-research/(?:projects/\d+/(?:ledgers|memo-entries)|(?:ledgers|memo-entries)/\d+)', path):
        return ('cases',)
    if path.startswith(_CASE):
        name = path[len(_CASE):].split('/')[0]
        if '/local-files/' in path or '/folder-binding' in path:
            return ('files', 'cases')
        if name in ('cases','todos','hearings','preservations','appeals','series','judicial-messages',
                    'clients','opponents','prepaid-expenses','import'):
            return ('cases', 'reminders')
    if path.startswith(('/api/notes', '/api/reading-note-links', '/api/case-reading-notes')):
        return ('notes', 'articles')
    if path.startswith(('/api/articles/', '/api/import', '/api/upload', '/api/domains/', '/api/custom-tags')):
        return ('articles',)
    return ()
