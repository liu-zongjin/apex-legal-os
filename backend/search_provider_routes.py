"""Search engine settings, usage and connection tests."""

from __future__ import annotations

import datetime
from typing import Optional

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from . import search_api
from .ai_custom import ensure_same_origin


class SearchProviderUpdate(BaseModel):
    api_key: Optional[str] = None
    clear_key: bool = False
    enable: bool = False
    show_in_ai: Optional[bool] = None


class SearchProviderSelection(BaseModel):
    provider: str


def create_router(require_remote_management_enabled) -> APIRouter:
    router = APIRouter()

    def _check_search_config_access(request: Request):
        require_remote_management_enabled(request)
        ensure_same_origin(request)


    @router.get('/api/search-providers')
    async def list_search_providers(request: Request):
        _check_search_config_access(request)
        try:
            return search_api.public_config()
        except ValueError as exc:
            raise HTTPException(500, str(exc)) from None


    @router.put('/api/search-providers/selection')
    async def select_search_provider(payload: SearchProviderSelection, request: Request):
        _check_search_config_access(request)
        try:
            return search_api.select(payload.provider)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None


    @router.put('/api/search-providers/{provider_id}')
    async def save_search_provider(provider_id: str, payload: SearchProviderUpdate, request: Request):
        _check_search_config_access(request)
        try:
            return search_api.save_provider(provider_id, api_key=payload.api_key,
                                            clear_key=payload.clear_key, enable=payload.enable,
                                            show_in_ai=payload.show_in_ai)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None


    @router.get('/api/search-providers/{provider_id}/usage')
    async def search_provider_usage(provider_id: str, request: Request):
        _check_search_config_access(request)
        try:
            async with httpx.AsyncClient(timeout=8, follow_redirects=False) as client:
                return await search_api.provider_usage(client, provider_id)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None


    @router.post('/api/search-providers/{provider_id}/test')
    async def test_search_provider(provider_id: str, request: Request):
        _check_search_config_access(request)
        try:
            key = search_api.provider_key(provider_id)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        if not key:
            raise HTTPException(400, '请先保存 API 密钥')
        started = datetime.datetime.now(datetime.timezone.utc)
        try:
            async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
                pages = await search_api.search(client, provider_id, key, '中华人民共和国民法典')
            result = {'ok': True, 'message': f'连接成功，返回 {len(pages)} 条结果',
                      'latency_ms': int((datetime.datetime.now(datetime.timezone.utc) - started).total_seconds() * 1000)}
            search_api.TEST_RESULTS[provider_id] = result
            return result
        except search_api.SearchServiceError as exc:
            result = {'ok': False, 'message': str(exc)}
            search_api.TEST_RESULTS[provider_id] = result
            raise HTTPException(502, result['message']) from None

    return router
