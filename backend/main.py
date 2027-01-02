from __future__ import annotations

import os
import re
import json
import sqlite3
import hashlib
import datetime
import functools
import httpx
from pathlib import Path
from typing import Optional, List, Dict, Any
import asyncio
import importlib

import requests
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, Response, JSONResponse
from .backup_management import (
    router as backup_management_router,
)

from .ai_config import (
    ALLOWED_MODELS,
    ARK_API_KEY,
    ARK_API_URL,
    DEFAULT_AI_MODEL,
    DEEPSEEK_API_KEY,
    DEEPSEEK_API_URL,
    QIANWEN_API_KEY,
    QIANWEN_API_URL,
    OPENCODE_API_KEY,
    OPENCODE_API_URL,
    SCNET_API_KEY,
    SCNET_API_URL,
    SILICONFLOW_API_KEY,
    SILICONFLOW_API_URL,
    opencode_request_headers,
)
from . import ai_config as ai_config_module
from . import ai_client as ai_client_module
from . import search_provider_routes
from .ai_provider_routes import (
    AI_PROVIDER_DEFINITIONS, _AI_PROVIDER_TEST_RESULTS, _AI_PROVIDER_BALANCES,
    AIProviderUpdate, AIProviderPreferences, AIPurposeModelsUpdate,
    AIModelVisibility, AIModelBulkVisibility, OpenAIModelQuery,
    _current_ai_value, _provider_payload, _write_local_ai_settings, _fetch_ai_provider_balance,
    create_router as create_ai_provider_router, create_balance_router as create_ai_balance_router,
)
from .ai_transport import (
    ai_http_client,
    provider_client,
    background_ai,
    close_ai_transport,
    DELTA,
    FINAL,
    streamed_response,
    supports_stream_usage,
)
from .ai_responses import extract_choice as _extract_ai_choice
from . import user_memory, ai_context, calculator_history, calculator_memos
from .ask_local_search import (
    _extract_provision_from_text,
    find_exact_provisions as _find_exact_provisions,
    build_paragraph_context,
    escape_like_pattern,
    load_all_article_paragraphs_for_qa,
    search_articles_for_qa,
    search_paragraphs_for_qa,
    supports_task_article_search,
)
from .ask_citations import finalize_qa_citations
from .ask_export_rendering import (
    WORD_LAYOUTS as _AI_ASK_WORD_LAYOUTS,
    build_markdown as _build_ai_ask_export_markdown,
    clean_answer_for_word as _clean_ai_answer_for_word,
    render_docx as render_ask_export_docx,
    safe_research_trace_text as _safe_research_trace_text,
    utf8_bom_markdown_bytes as _utf8_bom_markdown_bytes,
)
from .ask_context import DEFER_COMPLETION as _ASK_DEFER_COMPLETION
from .ask_context import normalise_conversation_context as _normalise_ask_conversation_context
from .ask_routing import (
    auto_mcp_allowed as _auto_mcp_allowed,
    explicit_external_lookup as _explicit_external_lookup,
    mandatory_auto_mcp_sources as _mandatory_auto_mcp_sources,
)
from .ask_intent import explicit_subquestions as _explicit_ask_subquestions
from .ask_intent import needs_intent_plan as _ask_needs_intent_plan
from .database import connect_database
from .article_catalog import create_router as create_article_catalog
from .article_import_routes import create_routers as create_article_import_routers
from .article_editor import create_router as create_article_editor_router
from .article_metadata import create_router as create_article_metadata_router
from .domain_routes import create_router as create_domain_router
from . import article_summary, domain_jobs
from .article_summary import summary_source_excerpt as _summary_source_excerpt
from .tag_routes import create_router as create_tag_router
from .article_notes import create_router as create_article_notes_router
from .article_question_routes import create_router as create_article_question_router
from .knowledge_center import create_router as create_knowledge_center
from .knowledge_jobs import KnowledgeJobs
from . import domain_taxonomy as domain_taxonomy_module
from .skill_manager import register_skill_manager_routes
from .ai_strategy import strategy_snapshot as ai_strategy_snapshot
from . import knowledge_search
from . import ai_strategy_routes, author_routes, case_library_routes, national_law_routes, preference_routes
from . import article_authors, article_pdf_import, article_proxy_routes, article_web_import
from .article_web_import import fetch_weixin_article_async
from .article_paragraphs import _plain_article_text, _split_article_paragraphs, rebuild_article_paragraphs
from .article_pdf_import import _merge_pdf_page_text, _pdf_join_words, _pdf_page_corner_title
from .article_text import (
    compute_hash,
    clean_ai_summary as _clean_ai_summary,
    extract_summary,
    extract_text_with_structure,
    html_to_processing_text,
    is_meaningful_article_text,
    normalize_content,
    text_to_article_html,
)
from .database_bootstrap import init_db as initialize_database
from . import explore_search, radar_digest, radar_tasks
from . import explore_routes, explore_workspace_routes, radar_routes
from .domain_classification import LEGAL_DOMAINS_V2, classify_domains
from .fada_catalog import FadaCatalog, _fada_query_tokens, _fada_score_item
from .fada_routes import create_router as create_fada_router
from .legal_provisions import _legal_provision_locators, _legal_provision_numbers
from .recommendations import create_router as create_recommendations_router
from .legal_knowledge import approved_knowledge_context, mark_article_claims_needs_review
from .finchina_mcp import query_company_intelligence
from .research_routes import create_case_brief_ai_router, create_router as create_research_router
from .authority_watch_routes import create_router as create_authority_watch_router
from .qcc_mcp import QccMCPError
from . import qq_mail_mcp
from . import mail_team_labels
from .national_law_workflow import NationalLawWorkflow
from .national_law_mcp import NationalLawError, get_national_law_hits, search_national_laws
from .mcp_manager import register_mcp_manager_routes
from . import interest_routes
from . import access_routes
from .access_routes import _login_page, _private_environment_path, _persist_private_environment, access_user_settings
from .security import (
    allow_remote_management,
    check_basic_auth_header,
    check_session_cookie,
    get_allowed_origins,
    get_session_cookie_name,
    is_local_access_trusted,
    is_loopback_client,
)
from . import server_routes, storage_routes
from .storage_inventory import (
    StorageInventory,
    _storage_is_browser_runtime_cache,
    _storage_is_upload_file,
    _storage_runtime_log_candidates,
    _storage_upload_associations,
)
from . import brand_routes, page_routes
from .runtime_paths import resolve_runtime_directories
from .runtime_version import application_source_monitor

# ─────────────────────────────────────────────
# 路径配置（兼容 PyInstaller 打包环境）
# ─────────────────────────────────────────────
import sys as _sys

_SOURCE_DIR, _RESOURCE_DIR, RUNTIME_DIR = resolve_runtime_directories()
BASE_DIR = RUNTIME_DIR
DB_PATH = Path(os.environ.get("LEGAL_KB_DB_PATH", str(RUNTIME_DIR / "legal_kb.db"))).expanduser().resolve()
UPLOAD_DIR = Path(os.environ.get("LEGAL_KB_UPLOAD_DIR", str(RUNTIME_DIR / "uploads"))).expanduser().resolve()
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
# 正文图片是知识内容的一部分，不放入可清理的原始上传文件目录。
ARTICLE_IMAGE_DIR = Path(
    os.environ.get("LEGAL_KB_ARTICLE_IMAGE_DIR", str(RUNTIME_DIR / "article_images"))
).expanduser().resolve()
ARTICLE_IMAGE_DIR.mkdir(parents=True, exist_ok=True)
APP_VERSION = "2026.08.02-debug-safety1"
DEFAULT_PORT = int(os.environ.get("PORT", "8000"))
_SOURCE_MONITOR = application_source_monitor(_SOURCE_DIR)
RUNTIME_SOURCE_VERSION = _SOURCE_MONITOR.runtime_version

def runtime_source_status(base_dir, runtime_version):
    _SOURCE_MONITOR.start()
    return _SOURCE_MONITOR.status(runtime_version)
RUNTIME_STARTED_AT = datetime.datetime.now().isoformat(timespec="seconds")


app = FastAPI(title="法律操作系统 API")
app.include_router(backup_management_router)


_cached_source_router, public_case_cached_source = case_library_routes.create_cached_source_router()
app.include_router(_cached_source_router)


from .source_statistics import install_source_statistics
install_source_statistics(app)

from backend.performance_monitor import install_performance_monitor


if os.environ.get("LEGAL_KB_DEBUG_ACCESS_LOG"):
    import time as _time
    from starlette.middleware.base import BaseHTTPMiddleware

    class _DebugAccessLogMiddleware(BaseHTTPMiddleware):
        async def dispatch(self, request, call_next):
            start = _time.time()
            response = await call_next(request)
            path = request.url.path
            q = request.url.query
            try:
                with open("/tmp/legalkb_access.log", "a", encoding="utf-8") as f:
                    f.write(f"{_time.strftime('%H:%M:%S')} {request.method} {path}?{q} -> {response.status_code} ({(_time.time()-start)*1000:.0f}ms)\n")
            except Exception:
                pass
            return response

    app.add_middleware(_DebugAccessLogMiddleware)

app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=5)


@app.middleware("http")
async def prevent_stale_runtime(request: Request, call_next):
    """Never let a long-lived process serve business requests after source changes."""
    if request.url.path not in {
        "/api/server-status",
        "/api/restart-server",
        "/api/start-server",
    }:
        version = runtime_source_status(BASE_DIR, RUNTIME_SOURCE_VERSION)
        if version["restart_required"]:
            if request.method == "GET" and "text/html" in request.headers.get("accept", ""):
                return HTMLResponse(
                    """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Stella · 正在更新</title><style>
html,body{height:100%;margin:0}body{display:grid;place-items:center;
font-family:-apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif;
background:#f7f8fc;color:#334155;text-align:center}h1{font-size:20px}
p{font-size:14px;color:#64748b}
@media(prefers-color-scheme:dark){body{background:#111720;color:#e5e7eb}p{color:#94a3b8}}
</style><main><h1>Stella 正在更新</h1><p>本地服务更新完成后，页面将自动恢复。</p></main>
<script>async function check(){try{const r=await fetch('/api/server-status',{cache:'no-store'});
if(r.ok){const s=await r.json();if(s.source_status==='current'&&!s.restart_required){location.reload();return}}}
catch(e){}setTimeout(check,1500)}check()</script></html>""",
                    status_code=503,
                    headers={"Cache-Control": "no-store", "Retry-After": "2"},
                )
            return JSONResponse(
                status_code=503,
                content={
                    "detail": "检测到源码已更新，服务正在自动重启，请稍候重试",
                    **version,
                },
                headers={"Cache-Control": "no-store", "Retry-After": "2"},
            )
    if request.headers.get("user-agent") == "WorkBuddy-StellaBridge/1.0":
        return await log_skill_request(request, call_next, Activity(RUNTIME_DIR))
    return await call_next(request)


@app.middleware("http")
async def private_basic_auth(request: Request, call_next):
    # The connector transport applies its own loopback and scoped bearer checks.
    if request.method == "POST" and request.url.path in ("/api/workbuddy/call", "/api/codex/history-call"):
        return await call_next(request)
    # Desktop access through localhost must remain available even when
    # Tailscale is stopped. Only the actual socket peer is trusted here;
    # X-Forwarded-For is deliberately ignored so remote callers cannot spoof
    # a loopback address to bypass authentication.
    client_host = request.client.host if request.client else ""
    # The separate HTTPS gateway sets this ASGI scope value only after
    # verifying the device and allowing this exact method and path.
    if request.scope.get("stella.phone") or is_local_access_trusted(client_host):
        return await call_next(request)
    public_paths = {
        "/app-shell",
        "/static/app.js",
        "/static/app-bootstrap.js",
        "/static/home-workbench.js",
        "/static/mail-cache.js",
        "/static/home-workbench.css",
        "/static/settings-accordion.js",
        "/static/contract-template-settings.js",
        "/static/case-folder-settings.js",
        "/static/workbuddy-brand.png",
        "/static/codex-brand.png",
        "/static/kimi-brand.png",
        "/static/harness-brand.png",
        "/static/harness-tasks.js",
        "/static/pleading-plan.js",
        "/static/ai-task-center.js",
        "/static/workbuddy-settings.js",
        "/static/workbuddy-entry.js",
        "/static/workbuddy-entry.css",
        "/static/workbuddy-quick.js",
        "/static/workbuddy-guide.js",
        "/static/task-workspace-pins.js",
        "/static/task-progress.js",
        "/static/task-progress.css",
        "/static/filing-review.js",
        "/static/workbuddy-tasks.js",
        "/static/task-workspace.js",
        "/static/task-case-picker.js",
        "/static/case-question-presets.js",
        "/static/workbuddy-settings.css",
        "/static/settings-accordion.css",
        "/static/navigation-glass.css",
        "/static/navigation-glass.js",
        "/static/article-tables.js",
        "/static/article-tables.css",
        "/static/app-ai-lazy.js",
        "/static/apex-feature-loader.js",
        "/static/style.min.css",
        "/static/style.css",
        "/static/user-memory.css",
        "/static/user-memory.js",
        "/static/sidebar-directory.js",
        "/static/work-sidebar.css",
        "/static/work-sidebar.js",
        "/static/vendor/gsap-3.12.7.min.js",
        "/static/apex-performance.js",
        "/static/stella-brand.png",
        "/case-manager",
        "/case-manager-sw.js",
        "/login",
        "/login/biometric",
        "/api/login/biometric/status",
        "/api/login/biometric/challenge",
        "/api/login/biometric/verify",
        "/api/personal-center/biometric/challenge",
        "/api/personal-center/verify/biometric",
        "/logout",
        "/api/server-status",
        "/favicon.ico",
        "/apple-touch-icon.png",
        "/apple-touch-icon-precomposed.png",
        "/apple-touch-icon-57x57.png",
        "/apple-touch-icon-57x57-precomposed.png",
        "/apple-touch-icon-60x60.png",
        "/apple-touch-icon-60x60-precomposed.png",
        "/apple-touch-icon-72x72.png",
        "/apple-touch-icon-72x72-precomposed.png",
        "/apple-touch-icon-76x76.png",
        "/apple-touch-icon-76x76-precomposed.png",
        "/apple-touch-icon-114x114.png",
        "/apple-touch-icon-114x114-precomposed.png",
        "/apple-touch-icon-120x120.png",
        "/apple-touch-icon-120x120-precomposed.png",
        "/apple-touch-icon-144x144.png",
        "/apple-touch-icon-144x144-precomposed.png",
        "/apple-touch-icon-152x152.png",
        "/apple-touch-icon-152x152-precomposed.png",
        "/apple-touch-icon-167x167.png",
        "/apple-touch-icon-167x167-precomposed.png",
        "/apple-touch-icon-180x180.png",
        "/apple-touch-icon-180x180-precomposed.png",
        "/app-icon-192.png",
        "/app-icon-512.png",
        "/manifest.webmanifest",
        "/api/brand",
        "/brand-logo.png",
        "/static/mobile-brand.js",
        "/static/mobile-layout.js",
        "/static/mobile-layout.css",
        "/static/mobile-workspace.css",
        "/static/mobile-cases.css",
        "/static/brand-logo.js",
        "/api/pwa/session-status",
        "/static/case-manager.css",
        "/static/case-manager.js",
        "/static/series-table-advanced.js",
        "/static/apex-reorder.js",
        "/static/apex-reorder.css",
        "/static/color-theme.css",
        "/static/apex-design-tokens.css",
        "/static/apex-components.css",
        "/static/color-theme.js",
        "/static/apex-api.js",
        "/static/apex-client-picker.js",
        "/static/apex-appearance.js",
        "/static/apex-appearance.css",
        "/static/apex-system-messages.js",
        "/static/apex-platform.js",
        "/static/apex-windows-updates.js",
        "/static/apex-system-messages.css",
        "/static/apex-downloads.js",
        "/static/apex-downloads.css",
        "/static/apex-attachment-preview.css",
        "/static/apex-attachment-preview.js",
        "/static/apex-case-picker.js",
        "/static/apex-case-picker.css",
        "/static/apex-file-picker.js",
        "/static/apex-file-picker.css",
        "/static/apex-cause-picker.js",
        "/static/apex-cause-picker.css",
        "/static/apex-cause-catalog.json",
        "/static/apex-case-stage-picker.js",
        "/static/apex-case-stage-catalog.json",
        "/static/apex-case-record-editor.js",
        "/static/apex-case-record-editor.css",
        "/static/apex-record-typography.css",
        "/static/apex-page-lifecycle.js",
        "/static/apex-date-picker.js",
        "/static/search-shortcut.js",
    }
    if request.url.path in public_paths and (request.url.path != '/api/brand' or request.method == 'GET'):
        return await call_next(request)
    if check_basic_auth_header(request.headers.get("authorization")):
        return await call_next(request)
    if check_session_cookie(request.cookies.get(get_session_cookie_name())):
        return await call_next(request)
    accept = request.headers.get("accept", "")
    if request.method == "GET" and "text/html" in accept and not request.url.path.startswith("/api/"):
        return _login_page(next_path=request.url.path)
    return Response(
        content="Authentication required",
        status_code=401,
        headers={"WWW-Authenticate": 'Basic realm="Legal Knowledge Base"',
                 "X-Apex-Auth-Required": "local"},
    )


@app.middleware("http")
async def disable_frontend_asset_cache(request: Request, call_next):
    """Ensure the native WKWebView receives frontend changes immediately."""
    response = await call_next(request)
    if request.url.path.startswith('/static/'):
        # Authentication failures, missing files and login HTML must never be
        # retained under a year-long immutable asset URL.
        media_type = response.headers.get('Content-Type', '').split(';')[0].strip().lower()
        if response.status_code not in {200, 206, 304} or media_type == 'text/html':
            response.headers['Cache-Control'] = 'no-store'
            return response
        version = request.query_params.get('v', '')
        response.headers['Cache-Control'] = 'public, max-age=31536000, immutable' if version and re.fullmatch(r'[A-Za-z0-9._-]{1,80}', version) else 'no-cache'
        return response
    if request.url.path in {
        "/",
        "/index.html",
        "/case-manager",
        "/case-manager.html",
        "/kb-stats",
        "/case-stats",
        "/automation-filing",
        "/court-directory",
        "/static/app.js",
        "/static/app-bootstrap.js",
        "/static/app-ai-lazy.js",
        "/static/apex-feature-loader.js",
        "/static/style.min.css",
        "/static/sidebar-directory.js",
        "/static/style.css",
        "/static/user-memory.css",
        "/static/user-memory.js",
        "/static/search-shortcut.js",
        "/static/fee-calculator.js",
        "/ai-api-manager",
        "/search-api-manager",
        "/workbuddy-manager",
        "/mcp-manager",
        "/skill-manager",
    } or request.url.path.startswith("/api/calculator-history"):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response


# Put CORS outside the access and stale-runtime gates so allowed origins can
# inspect their error responses and Starlette can handle preflights directly.
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_allowed_origins(),
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Apex-Auth-Required", "Retry-After"],
)


app.include_router(access_routes.router)


def require_remote_management_enabled(request: Optional[Request] = None):
    # 私有部署只禁止从远端执行清理、启动等机器管理动作；浏览器通过
    # localhost 使用时仍应允许。只信任 socket 对端地址，不读取转发头。
    client_host = request.client.host if request and request.client else ""
    if request is not None and is_loopback_client(client_host):
        return
    if not allow_remote_management():
        raise HTTPException(status_code=403, detail="私有部署模式已禁用远程管理功能")


# ─────────────────────────────────────────────
# AI API 管理
# ─────────────────────────────────────────────

app.include_router(search_provider_routes.create_router(require_remote_management_enabled))


def _reload_ai_runtime() -> None:
    global DEEPSEEK_API_KEY, DEEPSEEK_API_URL, SILICONFLOW_API_KEY, SILICONFLOW_API_URL
    global QIANWEN_API_KEY, QIANWEN_API_URL
    global SCNET_API_KEY, SCNET_API_URL, ARK_API_KEY, ARK_API_URL
    global OPENCODE_API_KEY, OPENCODE_API_URL
    global DEFAULT_AI_MODEL
    previous_allowed = ALLOWED_MODELS
    importlib.reload(ai_config_module)
    previous_allowed.clear(); previous_allowed.update(ai_config_module.ALLOWED_MODELS)
    ai_config_module.ALLOWED_MODELS = previous_allowed
    for name in (
        "DEEPSEEK_API_KEY", "DEEPSEEK_API_URL", "SILICONFLOW_API_KEY", "SILICONFLOW_API_URL",
        "QIANWEN_API_KEY", "QIANWEN_API_URL",
        "SCNET_API_KEY", "SCNET_API_URL", "ARK_API_KEY", "ARK_API_URL",
        "OPENCODE_API_KEY", "OPENCODE_API_URL",
    ):
        value = getattr(ai_config_module, name)
        globals()[name] = value
        setattr(ai_client_module, name, value)
    default_model = ai_config_module.effective_default_model()
    ai_config_module.DEFAULT_AI_MODEL = default_model
    globals()["DEFAULT_AI_MODEL"] = default_model
    # 其他模块若在导入时快照了 DEFAULT_AI_MODEL，也会拿到最新值。
    for module_name in ("case_manager", "recording_routes", "judicial_messages"):
        module = _sys.modules.get(f"backend.{module_name}")
        if module is not None:
            setattr(module, "DEFAULT_AI_MODEL", default_model)


@app.on_event("startup")
async def _restore_ai_defaults_on_startup():
    """服务器重启后立即恢复管理页保存的 AI 默认模型，避免回落到官方 DeepSeek。"""
    _reload_ai_runtime()


_ai_providers = create_ai_provider_router(
    lambda request: require_remote_management_enabled(request),
    reload_runtime=lambda: _reload_ai_runtime(),
    write_settings=lambda values: _write_local_ai_settings(values),
    current_value=lambda *args: _current_ai_value(*args),
    opencode_request_headers=lambda key: opencode_request_headers(key),
)
app.include_router(_ai_providers.router)

# Direct callers and HTTP requests must use the same provider state and permission checks.
list_ai_providers = _ai_providers.list_ai_providers
sync_ai_provider_models = _ai_providers.sync_ai_provider_models
update_ai_provider_preferences = _ai_providers.update_ai_provider_preferences
list_ai_purpose_models = _ai_providers.list_ai_purpose_models
update_ai_purpose_models = _ai_providers.update_ai_purpose_models
update_ai_provider_model_visibility = _ai_providers.update_ai_provider_model_visibility
list_ai_ask_models = _ai_providers.list_ai_ask_models
update_ai_provider_all_models_visibility = _ai_providers.update_ai_provider_all_models_visibility
openai_models = _ai_providers.openai_models
add_custom_ai_provider = _ai_providers.add_custom_ai_provider
delete_custom_ai_provider = _ai_providers.delete_custom_ai_provider
update_ai_provider = _ai_providers.update_ai_provider
setup_ai_provider = _ai_providers.setup_ai_provider
test_ai_provider = _ai_providers.test_ai_provider


# OCR retains existing SCNet credentials by default, with an optional private override.
from .ocr_service import OcrSettings, register_ocr_routes


def _save_ocr_secrets(values):
    _write_local_ai_settings(values)
    _reload_ai_runtime()


ocr_settings = OcrSettings(lambda name, default="": ai_config_module._secret(name, default), _save_ocr_secrets)
# The page path is resolved without depending on the later static-file registration.
register_ocr_routes(app, ocr_settings, require_remote_management_enabled, _RESOURCE_DIR / "frontend")


_ai_balance_router, get_ai_provider_balance = create_ai_balance_router(
    lambda request: require_remote_management_enabled(request),
    fetch_balance=lambda provider_id: _fetch_ai_provider_balance(provider_id),
)
app.include_router(_ai_balance_router)

# ─────────────────────────────────────────────
# 数据库初始化
# ─────────────────────────────────────────────
def get_db():
    return connect_database(DB_PATH, close_on_exit=True)


app.include_router(user_memory.create_router(lambda: get_db()))
app.include_router(ai_context.create_router(lambda: get_db()))
app.include_router(mail_team_labels.create_router(lambda: get_db(), qq_mail_mcp))
app.include_router(calculator_history.create_router(lambda: get_db()))


def init_db():
    initialize_database(DB_PATH, get_db)


init_db()

def fetch_webpage(url: str) -> dict:
    return article_web_import.fetch_webpage(url, read_pdf=parse_pdf)


def _ocr_page_image(img_bytes: bytes, filename: str = "page.png", retry_count: int = 3) -> str:
    """材料解析与 OCR 设置测试共用同一凭据解析和识别实现。"""
    from .ocr_service import OcrError, recognize
    try:
        return recognize(img_bytes, api_key=ocr_settings.key(), filename=filename, retry_count=retry_count)
    except OcrError:
        # Keep the existing material-parser contract; the dedicated test reports details.
        return ""


async def _read_scanned_pdf_with_model(path: Path, pages: List[int]):
    return await article_pdf_import.read_scanned_pdf_with_model(path, pages, _case_file_call_ai)


def parse_pdf(file_path: str) -> dict:
    return article_pdf_import.parse_pdf(
        file_path, read_scanned_pdf=_read_scanned_pdf_with_model, ocr_page_image=_ocr_page_image,
    )


def parse_pdf_as_pages(file_path: str) -> dict:
    return article_pdf_import.parse_pdf_as_pages(file_path, image_dir=ARTICLE_IMAGE_DIR)

from . import article_store

save_article = functools.partial(
    article_store.save_article, get_db=lambda: get_db(), notify=lambda: _knowledge_jobs.notify(),
    rebuild_article_paragraphs=lambda *args: rebuild_article_paragraphs(*args),
)
get_articles_list_internal = functools.partial(article_store.get_articles_list_internal, get_db=lambda: get_db())


# ─────────────────────────────────────────────
# API 路由
# ─────────────────────────────────────────────

app.include_router(preference_routes.create_router(lambda: get_db()))


def _case_search_source_preference() -> str:
    return preference_routes.case_search_source_preference(get_db)


_article_imports = create_article_import_routers(
    lambda: get_db(), get_upload_dir=lambda: UPLOAD_DIR,
    save_article=lambda **kwargs: save_article(**kwargs),
    get_summary_task=lambda: _generate_and_store_ai_summary,
    fetch_webpage=lambda url: fetch_webpage(url),
    fetch_weixin_article_async=lambda url: fetch_weixin_article_async(url),
    parse_pdf=parse_pdf, parse_pdf_as_pages=parse_pdf_as_pages,
    require_remote_management_enabled=lambda request: require_remote_management_enabled(request),
)
app.include_router(_article_imports.submissions)
_submit_url = _article_imports.submit_url
_import_feishu_article_url = _article_imports.import_feishu_article_url

from .platform_capabilities import enabled as platform_enabled, register_routes as register_platform_routes
register_platform_routes(app)
if platform_enabled("feishu"):
    from .feishu_article_sync import register_feishu_article_routes
    register_feishu_article_routes(app, get_db, _import_feishu_article_url)


_fada_catalog = FadaCatalog(_RESOURCE_DIR / "fada-wang", RUNTIME_DIR / "fada-wang")
_load_fada_note_entries = _fada_catalog.load_note_entries
_load_fada_structured_items = _fada_catalog.load_structured_items


article_catalog = create_article_catalog(
    lambda: get_db(), save_article=save_article,
    load_fada_notes=lambda: _load_fada_note_entries(), frontend_dir=_RESOURCE_DIR / "frontend",
)
app.include_router(article_catalog.router)


app.include_router(_article_imports.local_files)

app.include_router(create_article_notes_router(
    lambda: get_db(), load_fada_notes=lambda: _load_fada_note_entries(),
    safe_export_filename=lambda *args: _safe_export_filename(*args),
))

app.include_router(create_article_question_router(
    lambda: get_db(), call_ai=lambda *args, **kwargs: _call_ai_with_fallback(*args, **kwargs),
))


app.include_router(create_article_editor_router(
    lambda: get_db(), image_dir=ARTICLE_IMAGE_DIR, upload_dir=UPLOAD_DIR,
    regenerate_summary=lambda article_id: _refresh_article_summary(article_id),
    call_ai_with_fallback=lambda *args, **kwargs: _call_ai_with_fallback(*args, **kwargs),
    extract_ai_choice=lambda result: _extract_ai_choice(result),
    rebuild_article_paragraphs=lambda *args: rebuild_article_paragraphs(*args),
    enqueue_knowledge_job=lambda *args, **kwargs: _enqueue_knowledge_job(*args, **kwargs),
    safe_export_filename=lambda *args: _safe_export_filename(*args),
    proxy_image=article_proxy_routes.proxy_image,
))


app.include_router(create_article_metadata_router(lambda: get_db()))


def _rule_domain_proposal(conn: sqlite3.Connection, article: sqlite3.Row, *, reasons=None) -> dict:
    return domain_jobs.rule_domain_proposal(
        conn, article, classify_domains=classify_domains, reasons=reasons,
    )


app.include_router(create_domain_router(
    lambda: get_db(),
    legal_domains=LEGAL_DOMAINS_V2,
    rule_domain_proposal=_rule_domain_proposal,
))


async def _classify_queued_article(article_id: int) -> None:
    await domain_jobs.classify_queued_article(
        article_id, get_db=get_db, rule_domain_proposal=_rule_domain_proposal, call_ai=_call_ai_with_fallback,
    )


_domain_classification_task = None


async def _domain_classification_loop():
    await domain_jobs.domain_classification_loop(
        get_db=lambda: get_db(), classify_article=lambda article_id: _classify_queued_article(article_id),
    )


@app.on_event("startup")
async def start_domain_classification_worker():
    global _domain_classification_task
    if _domain_classification_task is None or _domain_classification_task.done():
        _domain_classification_task = asyncio.create_task(_domain_classification_loop())


@app.on_event("shutdown")
async def stop_domain_classification_worker():
    global _domain_classification_task
    if _domain_classification_task:
        _domain_classification_task.cancel()
        _domain_classification_task = None


app.include_router(author_routes.create_router(lambda: get_db()))


app.include_router(create_tag_router(lambda: get_db()))


app.include_router(create_recommendations_router(lambda: get_db()))

app.include_router(create_fada_router(
    _fada_catalog,
    get_db=lambda: get_db(),
    compute_hash=compute_hash,
    call_ai=lambda *args, **kwargs: _call_ai_answer_with_continuation(*args, **kwargs),
    ensure_case_research_project=lambda conn, case_id: _ensure_case_research_project(conn, case_id),
))


app.include_router(article_proxy_routes.router)


# ─────────────────────────────────────────────
# AI增强接口（RAG）
# ─────────────────────────────────────────────

def _resolve_ask_model(model: str) -> str:
    selected = ai_config_module.request_model_id(model)
    return selected if selected in ALLOWED_MODELS else DEFAULT_AI_MODEL


def _get_api_config(model: str):
    """前台问答与后台任务共用同一套模型路由和服务商校验。"""
    return ai_client_module.api_config(model)


from . import ask_ai_runtime
from .ask_ai_runtime import (
    _effective_fallback_model, _get_timeout, _is_transient_dns_error,
    _looks_incomplete_ai_answer, _readable_exception_message,
)


def _ai_fallback_models(model: str) -> list:
    return ask_ai_runtime.fallback_models(model, _effective_fallback_model())


async def _call_ai_with_fallback(
    model: str,
    messages: list,
    temperature: float = 0.3,
    max_tokens: int = 1500,
    *,
    single_attempt: bool = False,
    quote_review: bool = False,
    native_web: bool = False,
):
    # Resolve the current provider settings and transports for each call.
    providers = ask_ai_runtime.AskProviders(
        api_config=_get_api_config, timeout_for=_get_timeout, fallback_models=_ai_fallback_models,
        opencode_headers=opencode_request_headers, provider_client=provider_client, pool=ai_http_client,
        supports_stream_usage=supports_stream_usage, streamed_response=streamed_response,
    )
    return await ask_ai_runtime._call_ai_with_fallback(
        model, messages, temperature, max_tokens, single_attempt=single_attempt,
        quote_review=quote_review, native_web=native_web, providers=providers,
    )


async def _call_ai_answer_with_continuation(
    model: str,
    messages: list,
    temperature: float = 0.3,
    max_tokens: int = 1500,
    continuation_tokens: int = 2500,
    max_continuations: int = 2,
    recover_blank: bool = True,
    *,
    foreground_final: bool = True,
):
    return await ask_ai_runtime._call_ai_answer_with_continuation(
        model, messages, temperature, max_tokens, continuation_tokens, max_continuations, recover_blank,
        foreground_final=foreground_final, call_ai=_call_ai_with_fallback, extract_choice=_extract_ai_choice,
    )


from .ask_research_answer import _audit_external_case_citations, _case_search_report_instruction


def _finalize_qa_citations(answer: str, question: str, id_title_map: dict,
                           allowed_article_ids: list = None, require_citations: bool = True, *,
                           visible=None, warnings=None):
    return finalize_qa_citations(
        answer, question, id_title_map, allowed_article_ids,
        get_db=get_db, search_paragraphs_for_qa=search_paragraphs_for_qa,
        visible=visible, warnings=warnings, require_citations=require_citations,
    )


# ── AI 自动生成摘要 ──────────────────────────────────────────────────
# 摘要模型在 AI API 管理页“各功能默认模型”中配置（purpose: summary）。


async def generate_ai_summary(title: str, content: str, metadata: Optional[dict] = None) -> Optional[str]:
    return await article_summary.generate_ai_summary(
        title, content, metadata, call_ai=_call_ai_with_fallback, readable_error=_readable_exception_message,
    )


async def _refresh_article_summary(article_id: int, *, title=None, content=None, expected_summary=None) -> dict:
    return await article_summary.refresh_article_summary(
        article_id, get_db=get_db, generate_summary=generate_ai_summary,
        title=title, content=content, expected_summary=expected_summary,
    )


async def _generate_and_store_ai_summary(
    article_id: int,
    title: str,
    content: str,
    expected_summary: str,
) -> bool:
    return await article_summary.generate_and_store_ai_summary(
        article_id, title, content, expected_summary, refresh=_refresh_article_summary,
    )


# The knowledge queue is shared by the HTTP router and article importers.
_knowledge_jobs = KnowledgeJobs(
    lambda: get_db(), default_model=lambda: DEFAULT_AI_MODEL,
    fallback_model=_effective_fallback_model,
    call_ai=lambda *args, **kwargs: _call_ai_answer_with_continuation(*args, **kwargs),
    rebuild_article_paragraphs=lambda *args: rebuild_article_paragraphs(*args),
)
_enqueue_knowledge_job = _knowledge_jobs.enqueue
knowledge_center = create_knowledge_center(
    lambda: get_db(), knowledge_jobs=_knowledge_jobs, frontend_dir=_RESOURCE_DIR / "frontend",
    ensure_case_research_project=lambda *args: _ensure_case_research_project(*args),
)
app.include_router(knowledge_center.router)


from . import ask_local_evidence
from .ask_local_evidence import _exact_provision_response, _get_kb_meta, _is_kb_meta_question, _is_casual_chat

_search_ask_articles = functools.partial(
    ask_local_evidence._search_ask_articles, supports_tasks=lambda: supports_task_article_search(),
    search=lambda *args, **kwargs: search_articles_for_qa(*args, **kwargs),
)


from . import research_records
from .research_records import (
    CaseTimelineEntryPayload, _case_client_names, _ensure_case_research_project, _timeline_public_entry,
)


app.include_router(calculator_memos.create_router(get_db, _ensure_case_research_project))


from . import ask_history_routes, ask_export_routes, word_layout_routes
from .ask_history_routes import AIAskHistoryPayload, AIAskHistoryCasePayload
from .word_layout_routes import _validated_custom_word_layout

_ask_history = ask_history_routes.create_router(lambda: get_db())
app.include_router(_ask_history.router)
get_ai_ask_history = _ask_history.get_ai_ask_history
save_ai_ask_history = _ask_history.save_ai_ask_history
file_ai_ask_history_case = _ask_history.file_ai_ask_history_case
delete_ai_ask_history = _ask_history.delete_ai_ask_history
_load_ai_ask_export = _ask_history.load_ai_ask_export


_word_layouts = word_layout_routes.create_router(
    lambda: get_db(), resolve_model=lambda value: _resolve_ask_model(value),
    call_ai=lambda *args, **kwargs: _call_ai_with_fallback(*args, **kwargs),
)
app.include_router(_word_layouts.router)
get_word_export_layouts = _word_layouts.get_word_export_layouts
create_word_export_layout = _word_layouts.create_word_export_layout
update_word_export_layout = _word_layouts.update_word_export_layout
recognize_word_export_layout = _word_layouts.recognize_word_export_layout
_load_custom_word_layouts = _word_layouts.load_custom_word_layouts


_ask_exports = ask_export_routes.create_router(
    lambda: get_db(), load_message=lambda message_id: _load_ai_ask_export(message_id),
    load_layouts=lambda: _load_custom_word_layouts(),
    call_ai=lambda *args, **kwargs: _call_ai_with_fallback(*args, **kwargs),
)
app.include_router(_ask_exports.router)
_generate_ai_ask_export_docx = _ask_exports.generate_ai_ask_export_docx
preview_public_case_source = _ask_exports.preview_public_case_source
prepare_case_report = _ask_exports.prepare_case_report
export_case_report = _ask_exports.export_case_report
export_ai_ask_message = _ask_exports.export_ai_ask_message


_save_timeline_entry = functools.partial(research_records._save_timeline_entry, get_db=lambda: get_db())
_delete_timeline_entry = functools.partial(research_records._delete_timeline_entry, get_db=lambda: get_db())


from backend.case_entry_resources import register_routes as register_case_entry_resource_routes
register_case_entry_resource_routes(app, get_db, UPLOAD_DIR / 'case-entry-resources',
                                    _save_timeline_entry, CaseTimelineEntryPayload)


from . import research_exports
from .research_exports import (
    _add_article_to_docx, _article_docx_bytes, _build_research_questions_export_markdown, _safe_export_filename,
)

_research_questions_docx = functools.partial(
    research_exports._research_questions_docx, render_docx=_generate_ai_ask_export_docx,
)
_answer_with_paragraphs = functools.partial(
    research_exports._answer_with_paragraphs, fallback_model=_effective_fallback_model,
    call_answer=lambda *args, **kwargs: _call_ai_answer_with_continuation(*args, **kwargs),
)


_fetch_watch_candidates = explore_workspace_routes._fetch_watch_candidates


_national_law_workflow = NationalLawWorkflow(
    get_db=get_db,
    save_article=save_article,
    compute_hash=compute_hash,
    enqueue_knowledge_job=_enqueue_knowledge_job,
    generate_and_store_ai_summary=_generate_and_store_ai_summary,
)


app.include_router(national_law_routes.create_router(_national_law_workflow))
app.include_router(case_library_routes.create_router(lambda: get_db()))


from . import ask_legal_evidence


async def _national_law_qa_context(question: str, limit: int = 6) -> tuple[str, list]:
    return await ask_legal_evidence.national_law_context(
        question, limit, load_document=_national_law_workflow.load_official_law_document,
        search_national_laws=search_national_laws, get_national_law_hits=get_national_law_hits,
    )


from . import ask_progress_routes
from .ask_progress_routes import (
    _AI_ASK_PROGRESS, _AI_STRATEGY_REQUEST_SNAPSHOT, _ask_progress_event, _ask_store_result,
    cancel_ask_question, get_ask_progress,
)
_cancellable_ask_endpoint = functools.partial(
    ask_progress_routes.cancellable_endpoint, get_db=lambda: get_db(),
    strategy_snapshot=lambda db: ai_strategy_snapshot(db),
    resolve_model=lambda model: _resolve_ask_model(model),
    plan_intent=lambda *args: _plan_ask_intent(*args),
    review_coverage=lambda *args, **kwargs: _review_ask_task_coverage(*args, **kwargs),
)


from . import ask_combined_routes


def _ask_source_services():
    return ask_combined_routes.SourceServices(
        allowed_models=ALLOWED_MODELS,
        default_model=DEFAULT_AI_MODEL,
        get_db=get_db,
        resolve_follow_up=_resolve_follow_up_question,
        skill_instruction=_ask_skill_instruction,
        progress=_ask_progress_event,
        call_answer=_call_ai_answer_with_continuation,
        call_with_fallback=_call_ai_with_fallback,
        extract_choice=_extract_ai_choice,
        case_folder_plan=_case_folder_plan,
        parse_case_file=_parse_case_local_file,
        search_ask_articles=_search_ask_articles,
        search_articles_for_qa=search_articles_for_qa,
        national_law_context=_national_law_qa_context,
        load_fada_items=_load_fada_structured_items,
        fada_query_tokens=_fada_query_tokens,
        fada_score_item=_fada_score_item,
        safe_export_filename=_safe_export_filename,
        article_docx_bytes=_article_docx_bytes,
    )


_ask_sources = ask_combined_routes.create_router(_cancellable_ask_endpoint, _ask_source_services)
app.include_router(_ask_sources.router)
ask_combined_sources = _ask_sources.ask_combined_sources
export_case_hub_knowledge_pack = _ask_sources.export_case_hub_knowledge_pack
fada_ask_question = _ask_sources.fada_ask_question


app.include_router(ask_progress_routes.router)


app.include_router(ai_strategy_routes.create_router(
    lambda: get_db(), ask_question=lambda **kwargs: ask_question(**kwargs),
))


from . import ask_direct, ask_planning, ask_routes
from .ask_planning import _ask_skill_instruction, _ask_source_coverage, _enterprise_mcp_query_text


def _ask_model_call(*args, **kwargs):
    return _call_ai_with_fallback(*args, **kwargs)


def _ask_answer_call(*args, **kwargs):
    return _call_ai_answer_with_continuation(*args, **kwargs)


_resolve_follow_up_question = functools.partial(ask_planning._resolve_follow_up_question, call_ai=_ask_model_call, default_model=lambda: DEFAULT_AI_MODEL)
_plan_enterprise_mcp_query = functools.partial(ask_planning._plan_enterprise_mcp_query, call_ai=_ask_model_call, default_model=lambda: DEFAULT_AI_MODEL)
_plan_auto_mcp_sources = functools.partial(ask_planning._plan_auto_mcp_sources, call_ai=_ask_model_call, default_model=lambda: DEFAULT_AI_MODEL)
_plan_ask_intent = functools.partial(ask_planning._plan_ask_intent, call_ai=_ask_model_call)
_review_ask_task_coverage = functools.partial(ask_planning._review_ask_task_coverage, call_ai=_ask_model_call)
_plan_direct_web_search = functools.partial(ask_direct._plan_direct_web_search, call_ai=_ask_model_call)
_ask_direct_ai = functools.partial(
    ask_direct._ask_direct_ai, call_answer=_ask_answer_call,
    skill_instruction=lambda *args: _ask_skill_instruction(*args),
    plan_web=lambda *args: _plan_direct_web_search(*args),
)


from .ask_knowledge import KnowledgeServices


def _knowledge_services() -> KnowledgeServices:
    return KnowledgeServices(
        quark_enabled=platform_enabled("quark"),
        load_document=_national_law_workflow.load_official_law_document,
        case_sources=lambda: preference_routes.CASE_SEARCH_SOURCE_SOURCES[_case_search_source_preference()],
        get_db=get_db, strategy_snapshot=ai_strategy_snapshot, plan_intent=_plan_ask_intent,
        resolve_follow_up=_resolve_follow_up_question, plan_sources=_plan_auto_mcp_sources,
        direct_answer=_ask_direct_ai, load_catalog=_get_kb_meta, search_articles=_search_ask_articles,
        national_laws=_national_law_qa_context, plan_company=_plan_enterprise_mcp_query,
        approved_knowledge=approved_knowledge_context, skill_instruction=_ask_skill_instruction,
        fallback_model=_effective_fallback_model, call_answer=_call_ai_answer_with_continuation,
        finalize_citations=_finalize_qa_citations,
    )


_ask_routes = ask_routes.create_router(
    lambda: get_db(), cancellable=_cancellable_ask_endpoint, default_model=lambda: DEFAULT_AI_MODEL,
    call_ai=_ask_model_call, call_answer=_ask_answer_call, knowledge_services=_knowledge_services,
    direct_answer=lambda *args, **kwargs: _ask_direct_ai(*args, **kwargs),
    get_skill_instruction=lambda *args: _ask_skill_instruction(*args),
    resolve_follow_up=lambda *args: _resolve_follow_up_question(*args),
    finalize_citations=_finalize_qa_citations, strategy_snapshot=lambda db: ai_strategy_snapshot(db),
)
app.include_router(_ask_routes.router)
ask_question = _ask_routes.ask_question
ask_article_question = _ask_routes.ask_article_question
ask_tag_question = _ask_routes.ask_tag_question
ask_category_question = _ask_routes.ask_category_question
ask_domain_question = _ask_routes.ask_domain_question
ask_author_question = _ask_routes.ask_author_question
standalone_case_sources = _ask_routes.standalone_case_sources


def _storage_inventory() -> StorageInventory:
    return StorageInventory(BASE_DIR, DB_PATH, UPLOAD_DIR, ARTICLE_IMAGE_DIR)


def _storage_is_db_backup_file(path: Path, kb_dir: Path) -> bool:
    return _storage_inventory().is_history_backup_file(path, kb_dir)


def _storage_history_backup_candidates(kb_dir: Path) -> list[Path]:
    return _storage_inventory().history_backup_candidates(kb_dir)


def _storage_db_backup_candidates(kb_dir: Path) -> list[Path]:
    return _storage_history_backup_candidates(kb_dir)


def _storage_classify_path(path: Path, kb_dir: Path) -> str:
    return _storage_inventory().classify_path(path, kb_dir)


_storage_routes = storage_routes.create_router(
    lambda: get_db(), inventory=_storage_inventory, runtime_state=app.state,
    require_remote_management_enabled=lambda request: require_remote_management_enabled(request),
)
app.include_router(_storage_routes.router)
get_storage_info = _storage_routes.get_storage_info
get_history_backup_files = _storage_routes.get_history_backup_files
cleanup_storage = _storage_routes.cleanup_storage


# ─────────────────────────────────────────────
# 一键启动服务器接口（用于前端按钮触发）
# ─────────────────────────────────────────────
FRONTEND_DIR = _RESOURCE_DIR / "frontend"
app.include_router(server_routes.create_router(
    source_dir=_SOURCE_DIR, base_dir=BASE_DIR, runtime_dir=RUNTIME_DIR, frontend_dir=FRONTEND_DIR,
    default_port=DEFAULT_PORT, app_version=APP_VERSION, runtime_started_at=RUNTIME_STARTED_AT,
    runtime_state=app.state, source_status=lambda: runtime_source_status(BASE_DIR, RUNTIME_SOURCE_VERSION),
    require_remote_management_enabled=lambda request: require_remote_management_enabled(request),
))


app.include_router(brand_routes.create_router(lambda: _RESOURCE_DIR))


app.include_router(access_routes.create_session_router())


app.include_router(page_routes.create_asset_router(FRONTEND_DIR))


from .case_manager import register_case_manager_routes
from .preservation_renewals import PreservationRenewals, register_manual_routes
case_manager_services = register_case_manager_routes(
    app, get_db, FRONTEND_DIR, ai_call=_call_ai_with_fallback, require_management=require_remote_management_enabled,
)

from .workbuddy_activity import Activity, log_skill_request
from .workbuddy_actions import perform_action as perform_workbuddy_action
from .workbuddy_connector import create_router as create_workbuddy_router
app.include_router(create_workbuddy_router(
    RUNTIME_DIR, get_db, article_catalog.list_articles, html_to_processing_text, database_path=DB_PATH,
    app_state=app.state,
    fada_items=_load_fada_structured_items, render_study=_generate_ai_ask_export_docx,
    parse_file=lambda path, allow: _parse_case_local_file(path, allow),
    action=lambda name, args, **options: perform_workbuddy_action(
        name, args, get_db=get_db, case_services=case_manager_services, save_article=save_article, **options,
    ),
    search_cards=lambda query, offset: knowledge_center.search_cards(query, "", None, None, 5, offset, False, record_usage=False),
))


from .document_editor import create_router as create_document_editor_router
from .document_revision import create_router as create_document_revision_router
app.include_router(create_document_editor_router())
app.include_router(create_document_revision_router())

from .court_directory import register_court_directory_routes
register_court_directory_routes(app, get_db, FRONTEND_DIR, weixin_fetcher=fetch_weixin_article_async)

from .personal_center import register_personal_center_routes
register_personal_center_routes(app, get_db, FRONTEND_DIR)
if platform_enabled("feishu"):
    from .feishu_family_finance_sync import register_feishu_family_finance_sync
    register_feishu_family_finance_sync(app, get_db)

# 案件本地文件工作区复用现有解析器和模型，但解析结果只进入案件文件专用索引。
from . import case_file_parser


def _parse_case_local_file(path: Path, allow_cloud_ocr: bool = False) -> Dict[str, Any]:
    return case_file_parser.parse_file(path, allow_cloud_ocr, ocr_page=_ocr_page_image)


async def _case_folder_plan(model, messages):
    response, actual = await _call_ai_with_fallback(model, messages, temperature=0.0, max_tokens=800)
    return _extract_ai_choice(response)[0], '', actual


async def _case_file_call_ai(model: str, messages: List[Dict[str, str]]):
    requested = _resolve_ask_model(model)
    actual_request = _effective_fallback_model() if requested == "workbuddy" else requested
    answer, reasoning, actual = await _call_ai_answer_with_continuation(
        actual_request, messages, temperature=0.2, max_tokens=5000, continuation_tokens=3000
    )
    return answer, reasoning, ("workbuddy" if requested == "workbuddy" else actual)


_preservation_renewals = PreservationRenewals(
    lambda: get_db(), _call_ai_with_fallback, _parse_case_local_file, _case_file_call_ai,
    lambda: ai_config_module.effective_default_model(),
)
register_manual_routes(app, _preservation_renewals)
app.on_event("startup")(_preservation_renewals.start)
app.on_event("shutdown")(_preservation_renewals.stop)


async def _automated_filing_call_ai(model: str, messages: List[Dict[str, str]]):
    """Use the model selected for automated filing in AI API 管理."""
    requested = ai_config_module.effective_purpose_model("automated_filing")
    # Preserve the model resolved for these pages, even if settings change
    # after the caller has checked its image capability.
    from .ai_capabilities import document_model, has_image_input
    if has_image_input(messages):
        requested = document_model(model or requested)
    if requested not in ALLOWED_MODELS:
        raise RuntimeError("自动化立案未配置可用的 AI API 或模型")
    result, actual = await _call_ai_with_fallback(
        requested, messages, temperature=0.0, max_tokens=4000
    )
    answer, _, finish_reason = _extract_ai_choice(result)
    if finish_reason in {"length", "max_tokens"}:
        raise HTTPException(status_code=502, detail="AI 识别结果超过输出长度限制，可能不完整；请减少材料后重试")
    return answer, "", actual or requested


async def _case_file_authoritative_answer(question: str, model: str):
    return await ask_question(
        question=question,
        model=_resolve_ask_model(model),
        source_mode="mcp:aluris,national_law,yuandian_case,yuandian_law",
        case_search=False,
        memory_enabled=False,
    )


async def _context_model_call(model, messages):
    async with background_ai():
        data, actual = await _call_ai_with_fallback(model,messages,temperature=0.0,max_tokens=2500)
    return _extract_ai_choice(data)[0]

ai_context.CALL_AI = _context_model_call

from .case_files import register_case_file_routes
register_case_file_routes(
    app,
    get_db,
    FRONTEND_DIR,
    parse_file=_parse_case_local_file,
    call_ai=_case_file_call_ai,
    folder_planner=_case_folder_plan,
    authoritative_answer=_case_file_authoritative_answer,
    store_ask_result=_ask_store_result,
    progress_event=_ask_progress_event,
    require_management=require_remote_management_enabled,
    plan_intent=lambda *args: _plan_ask_intent(*args),
    review_intent=lambda *args: _review_ask_task_coverage(*args),
    needs_intent=lambda question: _ask_needs_intent_plan(question),
)
from .case_intake import register_case_intake_routes
register_case_intake_routes(app, parse_file=_parse_case_local_file, call_ai=_case_file_call_ai,
                            require_management=require_remote_management_enabled, get_db=get_db)
from .case_workflows import register_case_workflow_routes
case_workflow_service = register_case_workflow_routes(
    app, get_db, FRONTEND_DIR, parse_file=_parse_case_local_file,
    call_ai=_case_file_call_ai, require_action=require_remote_management_enabled,
)

from .agent_tasks import register_agent_task_routes


def _agent_task_models():
    items = []
    seen = set()
    for provider in ai_config_module.ASK_MODEL_CATALOG:
        for model, label in provider['models']:
            model = ai_config_module.canonical_model_id(model)
            if model != 'workbuddy' and model not in seen and ai_client_module.model_available(model):
                url, key, actual_model = ai_client_module.api_config(model)
                revision = hashlib.sha256(json.dumps([url, actual_model, key], ensure_ascii=False).encode()).hexdigest()
                items.append({'value': model, 'label': label, 'revision': revision})
                seen.add(model)
    default = ai_config_module.canonical_model_id(ai_config_module.effective_default_model())
    return {'items': items, 'default_model': default if default in seen else (items[0]['value'] if items else '')}


register_agent_task_routes(app, get_db, case_workflow_service,
                           require_action=require_remote_management_enabled, models=_agent_task_models)

from . import folder_organizer
from .ocr_service import recognize as _organizer_ocr


async def _organizer_ai(model, messages):
    response, actual = await _call_ai_with_fallback(
        model, messages, temperature=0.0, max_tokens=6200, single_attempt=True,
    )
    answer, _, finish = _extract_ai_choice(response)
    if finish in ('length', 'max_tokens'):
        raise HTTPException(422, '模型未能完整返回本批内容，请减少材料后重试。')
    return answer, '', actual


folder_organizer.register(app, lambda: get_db(), models=_agent_task_models, parse_file=_parse_case_local_file,
                          call_ai=_organizer_ai, require_action=require_remote_management_enabled,
                          ocr_config=ocr_settings, ocr_page=_organizer_ocr)

from .download_center import register_download_center_routes
register_download_center_routes(app, get_db)

from .case_archive import register_case_archive_routes
register_case_archive_routes(app, get_db, FRONTEND_DIR, require_remote_management_enabled)
from .scanner_inbox import register_scanner_inbox_routes
register_scanner_inbox_routes(
    app,
    get_db,
    FRONTEND_DIR,
    parse_file=_parse_case_local_file,
    require_action=require_remote_management_enabled,
)
from .court_online_service import register_court_online_service_routes
from .judicial_automation import register_routes as register_judicial_automation_routes

register_judicial_automation_routes(app, get_db)
register_court_online_service_routes(app, get_db, case_services=case_manager_services)
from .filing_workspace import register_filing_workspace_routes
register_filing_workspace_routes(app, get_db)
from .automated_filing import register_automated_filing_routes
register_automated_filing_routes(
    app,
    get_db,
    parse_file=_parse_case_local_file,
    call_ai=_automated_filing_call_ai,
)
from .appearance import register_appearance_routes
register_appearance_routes(app, get_db)

from .mingsi_meeting_service import register_mingsi_meeting_routes
register_mingsi_meeting_routes(app, get_db)
from .mingsi_chapter_service import register_mingsi_chapter_routes
register_mingsi_chapter_routes(app, get_db)
from .series_manager import register_series_manager_routes
register_series_manager_routes(app, get_db, calendar_hooks=case_manager_services)


async def _series_review_call_ai(messages):
    model = ai_config_module.effective_default_model()
    if model == "workbuddy":
        model = _effective_fallback_model()
    response, actual_model = await _call_ai_with_fallback(
        model, messages, temperature=0.2, max_tokens=1800, single_attempt=True,
    )
    return response["choices"][0]["message"]["content"], ai_config_module.ask_model_label(actual_model)


from .series_ai import register_series_ai_routes
register_series_ai_routes(app, get_db, call_ai=_series_review_call_ai, require_remote=require_remote_management_enabled)
register_mcp_manager_routes(app, require_remote_management_enabled)
register_skill_manager_routes(app)
if platform_enabled("recording"):
    from .recording_routes import register_recording_routes
    register_recording_routes(app, get_db, save_article, UPLOAD_DIR)
from .health_maintenance import register_recovery_routes
register_recovery_routes(app, get_db, FRONTEND_DIR)
app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

app.include_router(page_routes.create_shell_router(FRONTEND_DIR))


from .qq_mail_routes import create_router as create_qq_mail_router

_qq_mail_routes = create_qq_mail_router(RUNTIME_DIR, frontend_dir=FRONTEND_DIR)
app.include_router(_qq_mail_routes.router)


app.include_router(page_routes.create_utility_router(FRONTEND_DIR))


from . import home_reminder_routes
from .home_reminder_routes import (
    _HOME_REMINDER_CACHE, _home_reminder_item, _home_reminder_response, _read_home_reminder_mail,
)
_home_routes = home_reminder_routes.create_router(lambda: get_db())
app.include_router(_home_routes.router)
app.on_event("shutdown")(home_reminder_routes._stop_home_reminder_mail)
home_reminder_center = _home_routes.home_reminder_center
_home_reminder_local = functools.partial(home_reminder_routes._home_reminder_local, lambda: get_db())
_home_reminder_local_signature = functools.partial(home_reminder_routes._home_reminder_local_signature, lambda: get_db())
_build_home_local_reminders = functools.partial(home_reminder_routes._build_home_local_reminders, lambda: get_db())


_interest_routes = interest_routes.create_router(
    ocr_key=lambda: ocr_settings.key(), call_ai=lambda *args, **kwargs: _case_file_call_ai(*args, **kwargs),
)
app.include_router(_interest_routes.router)
recognize_interest_image = _interest_routes.recognize_interest_image
recognize_interest_parameters = _interest_routes.recognize_interest_parameters


app.include_router(page_routes.create_manual_router(FRONTEND_DIR))


from .document_schema import _init_power_attorney_tables, _init_suohan_defaults, _init_suohan_tables

with get_db() as conn:
    _init_suohan_tables(conn)
    _init_suohan_defaults(conn)

with get_db() as conn:
    _init_power_attorney_tables(conn)
    explore_workspace_routes.init_workspace_tables(conn)
    conn.commit()


from . import document_authorization_routes
from .document_authorization import BusinessApprovalRequest, generate_business_approval_docx as _render_business_approval_docx


from .document_generators import create_router as create_document_generator_router
from .document_rendering import SuohanRequest, generate_power_attorney_docx, generate_suohan_docx


app.include_router(create_document_generator_router(lambda: get_db(), frontend_dir=FRONTEND_DIR))

# Case-folder and bundle endpoints use the same renderers as standalone downloads.
_generate_suohan_docx = functools.partial(generate_suohan_docx, get_db=lambda: get_db())
_generate_power_attorney_docx = functools.partial(
    generate_power_attorney_docx, get_db=lambda: get_db(), frontend_dir=FRONTEND_DIR,
)


def _generate_business_approval_docx(data: BusinessApprovalRequest) -> bytes:
    return _render_business_approval_docx(data, get_db=get_db, frontend_dir=FRONTEND_DIR)


app.include_router(document_authorization_routes.create_router(
    lambda: get_db(), frontend_dir=FRONTEND_DIR,
    render_approval=_generate_business_approval_docx,
    render_power_attorney=_generate_power_attorney_docx,
    render_suohan=_generate_suohan_docx,
))


app.include_router(explore_routes.create_router(
    lambda: get_db(), frontend_dir=FRONTEND_DIR, save_article=save_article,
    generate_summary=_generate_and_store_ai_summary,
))


# ── 探索持续法律雷达 ─────────────────────────
async def _run_knowledge_expand_internal(config: dict) -> dict:
    """复用探索完整检索流水线，但不写入普通检索历史。"""
    raw = json.dumps({**config, "_persist_history": False}, ensure_ascii=False).encode("utf-8")
    sent = False
    async def receive():
        nonlocal sent
        if sent:
            return {"type": "http.disconnect"}
        sent = True
        return {"type": "http.request", "body": raw, "more_body": False}
    req = Request({"type": "http", "method": "POST", "path": "/api/knowledge-expand/search", "headers": [(b"content-type", b"application/json")]}, receive)
    return await explore_search.search(req, get_db=get_db, extract_text_with_structure=extract_text_with_structure)


def _radar_now() -> datetime.datetime:
    """雷达调度固定使用北京时间，避免部署机器时区改变运行时刻。"""
    shanghai = datetime.timezone(datetime.timedelta(hours=8))
    return datetime.datetime.now(shanghai).replace(tzinfo=None)


async def _run_radar_task(task_id: int, *, scheduled: bool = False) -> Optional[dict]:
    return await radar_tasks.run_radar_task(
        task_id, scheduled=scheduled, get_db=get_db, clock=_radar_now,
        query_legal=_run_knowledge_expand_internal, query_company_intelligence=query_company_intelligence,
        compute_hash=compute_hash,
    )


_radar_digest_lock = asyncio.Lock()


async def _generate_daily_radar_digest(force: bool = False) -> Optional[dict]:
    if _radar_digest_lock.locked():
        if force:
            raise HTTPException(status_code=409, detail="简报正在生成，请稍后查看")
        return None
    async with _radar_digest_lock:
        return await _store_daily_radar_digest(force)


async def _store_daily_radar_digest(force: bool) -> Optional[dict]:
    return await radar_digest.store_daily_digest(
        force, get_db=get_db, clock=_radar_now, call_ai=_call_ai_with_fallback,
        ai_enabled=any((DEEPSEEK_API_KEY, QIANWEN_API_KEY, SILICONFLOW_API_KEY, SCNET_API_KEY, ARK_API_KEY)),
    )


app.include_router(radar_routes.create_router(
    lambda: get_db(), clock=lambda: _radar_now(),
    run_task=lambda task_id: _run_radar_task(task_id),
    import_result=lambda result_id: _authority_watch_routes.import_result(result_id),
    generate_digest=_generate_daily_radar_digest,
))


_radar_scheduler_task = None


app.on_event("startup")(_qq_mail_routes.start_invoice_scheduler)
app.on_event("shutdown")(_qq_mail_routes.stop_invoice_scheduler)


async def _maybe_run_daily_national_law_scan():
    return await _national_law_workflow.maybe_run_daily_scan()


async def _radar_scheduler_loop():
    await asyncio.sleep(3)
    while True:
        try:
            now = _radar_now().isoformat()
            with get_db() as conn:
                due = [r[0] for r in conn.execute("SELECT id FROM authority_watch_tasks WHERE enabled=1 AND (next_run_at IS NULL OR next_run_at<=?)", (now,)).fetchall()]
            for task_id in due:
                try: await _run_radar_task(task_id, scheduled=True)
                except Exception as exc: print(f"[radar] task {task_id} failed: {exc}")
            await _generate_daily_radar_digest(False)
            try:
                await _maybe_run_daily_national_law_scan()
            except Exception as exc:
                print(f"[national-law] daily scan failed: {exc}")
        except Exception as exc: print(f"[radar] scheduler failed: {exc}")
        await asyncio.sleep(600)


@app.on_event("startup")
async def start_radar_scheduler():
    global _radar_scheduler_task
    if os.environ.get("RADAR_SCHEDULER_DISABLED") == "1":
        return
    if _radar_scheduler_task is None or _radar_scheduler_task.done():
        _radar_scheduler_task = asyncio.create_task(_radar_scheduler_loop())


@app.on_event("shutdown")
async def stop_radar_scheduler():
    global _radar_scheduler_task
    if _radar_scheduler_task:
        _radar_scheduler_task.cancel()


app.on_event("startup")(_knowledge_jobs.start)
app.on_event("shutdown")(_knowledge_jobs.stop)


app.include_router(explore_workspace_routes.create_router(lambda: get_db()))


# ─────────────────────────────────────────────
# 知识库可视化统计页面
# ─────────────────────────────────────────────


app.include_router(page_routes.create_statistics_router(FRONTEND_DIR))


app.include_router(article_proxy_routes.create_page_router())


@app.on_event("startup")
async def start_runtime_health_monitor():
    # The initial fingerprint is already available. Windows can refresh metadata
    # in the existing sampler without delaying loopback readiness.
    if os.name != "nt":
        await run_in_threadpool(_SOURCE_MONITOR.refresh)
    _SOURCE_MONITOR.start()
    if os.environ.get("STELLA_SEARCH_INDEX_DISABLED") != "1":
        with get_db() as conn:
            index = knowledge_search.index_for(conn)
            if index:
                index.schedule()

@app.on_event("shutdown")
async def stop_runtime_health_monitor():
    _SOURCE_MONITOR.close()
    knowledge_search.shutdown()
    await close_ai_transport()

from .ask_stream import register_ask_stream
register_ask_stream(app, ask_question)
from .ask_presets import register_ask_presets
register_ask_presets(app, get_db, ALLOWED_MODELS)

# Knowledge article workbooks share the article indexing/invalidation contract.
from .article_spreadsheets import register_article_spreadsheet_routes
register_article_spreadsheet_routes(app, get_db, UPLOAD_DIR, FRONTEND_DIR, rebuild_article_paragraphs, mark_article_claims_needs_review)

_research_routes = create_research_router(
    lambda: get_db(),
    timeline_entry_payload=CaseTimelineEntryPayload,
    ensure_case_research_project=_ensure_case_research_project,
    case_client_names=_case_client_names,
    timeline_public_entry=_timeline_public_entry,
    save_timeline_entry=_save_timeline_entry,
    delete_timeline_entry=_delete_timeline_entry,
    escape_like_pattern=escape_like_pattern,
    resolve_model=_resolve_ask_model,
    ask_question=lambda **kwargs: ask_question(**kwargs),
    answer_with_paragraphs=_answer_with_paragraphs,
    build_questions_markdown=_build_research_questions_export_markdown,
    render_questions_docx=_research_questions_docx,
    safe_export_filename=_safe_export_filename,
    utf8_bom_markdown_bytes=_utf8_bom_markdown_bytes,
    add_article_to_docx=_add_article_to_docx,
    article_docx_bytes=_article_docx_bytes,
)
app.include_router(_research_routes.router)
app.include_router(create_case_brief_ai_router(
    lambda: get_db(), workflows=case_workflow_service, call_ai=_case_file_call_ai,
    require_action=lambda request: require_remote_management_enabled(request),
))

_authority_watch_routes = create_authority_watch_router(
    lambda: get_db(),
    run_radar_task=lambda task_id: _run_radar_task(task_id),
    delete_radar_task=lambda task_id: radar_tasks.delete_radar(task_id, get_db=get_db, clock=_radar_now),
    fetch_webpage=lambda url: fetch_webpage(url),
    plain_article_text=_plain_article_text,
    normalize_content=normalize_content,
    compute_hash=compute_hash,
    classify_domains=classify_domains,
    extract_summary=extract_summary,
    save_article=save_article,
    is_meaningful_article_text=is_meaningful_article_text,
    generate_and_store_ai_summary=lambda *args: _generate_and_store_ai_summary(*args),
    add_article_to_research_project=_research_routes.add_article_to_project,
)
app.include_router(_authority_watch_routes.router)

# Install last so timing includes every application middleware and body transfer.
install_performance_monitor(app)
