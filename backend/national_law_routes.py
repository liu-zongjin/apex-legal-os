"""National law search, import, update review and rollback."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, HTTPException
from pydantic import BaseModel

from .authoritative_legal_search import AuthoritativeSearchError, search_authoritative_legal_web
from .national_law_mcp import (
    NationalLawError, client_status as national_law_client_status,
    probe_national_law_search, search_national_laws,
)
from .national_law_workflow import NationalLawWorkflow


class NationalLawSearchPayload(BaseModel):
    query: str
    search_scope: str = "title"
    exact: bool = False
    statuses: List[int] = [3, 4]
    limit: int = 10


class NationalLawImportPayload(BaseModel):
    bbbs: str
    conflict_action: str = "confirm"
    article_id: Optional[int] = None


class AuthoritativeLegalSearchPayload(BaseModel):
    query: str
    limit: int = 10


class NationalLawConfirmPayload(BaseModel):
    items: List[Dict[str, Any]]


class NationalLawCandidateSearchPayload(BaseModel):
    query: str


class NationalLawApplyPayload(BaseModel):
    items: List[Dict[str, Any]]


def create_router(workflow: NationalLawWorkflow) -> APIRouter:
    router = APIRouter()

    @router.get("/api/national-laws/status")
    async def national_laws_status():
        try:
            count = await probe_national_law_search()
            return {"connected": True, **national_law_client_status(), "sample_count": count}
        except NationalLawError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc


    @router.post("/api/national-laws/search")
    async def national_laws_search(payload: NationalLawSearchPayload):
        try:
            return await search_national_laws(
                payload.query, search_scope=payload.search_scope, exact=payload.exact,
                statuses=payload.statuses, limit=payload.limit,
            )
        except NationalLawError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc


    @router.post("/api/authoritative-legal-search")
    async def authoritative_legal_search(payload: AuthoritativeLegalSearchPayload):
        """Search a fixed allow-list of official legal websites for local-search fallback."""
        try:
            return await search_authoritative_legal_web(payload.query, payload.limit)
        except AuthoritativeSearchError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc


    @router.post("/api/national-laws/import")
    async def import_national_law(payload: NationalLawImportPayload):
        return await workflow.import_law(payload.bbbs, payload.conflict_action, payload.article_id)


    @router.post("/api/national-laws/update-scans")
    async def create_national_law_update_scan(payload: Optional[dict] = Body(default=None)):
        return await workflow.create_scan(payload)


    @router.post('/api/national-laws/update-scans/{scan_id}/stop')
    async def stop_national_law_scan(scan_id: int):
        return await workflow.stop_scan(scan_id)


    @router.get('/api/national-laws/library')
    def national_law_library():
        return workflow.library()


    @router.get('/api/national-laws/library/{article_id}')
    def national_law_library_article(article_id: int):
        return workflow.library_article(article_id)


    @router.get("/api/national-laws/update-scans/latest")
    def get_latest_national_law_update_scan():
        """Return the newest persisted manual or automatic scan for refresh-safe reminders."""
        return workflow.latest_scan()


    @router.get("/api/national-laws/update-scans/{scan_id}")
    def get_national_law_update_scan(scan_id: int):
        return workflow.get_scan(scan_id)


    @router.post('/api/national-laws/update-scans/{scan_id}/items/{item_id}/search')
    async def search_national_law_item_candidates(scan_id: int, item_id: int, payload: NationalLawCandidateSearchPayload):
        return await workflow.search_item_candidates(scan_id, item_id, payload.query)


    @router.post("/api/national-laws/update-scans/{scan_id}/confirm-matches")
    async def confirm_national_law_matches(scan_id: int, payload: NationalLawConfirmPayload):
        return await workflow.confirm_matches(scan_id, payload.items)


    @router.post("/api/national-laws/update-scans/{scan_id}/apply")
    async def apply_national_law_updates(scan_id: int, payload: NationalLawApplyPayload):
        return await workflow.apply_updates(scan_id, payload.items)


    @router.post("/api/national-laws/updates/{update_id}/rollback")
    async def rollback_national_law_update(update_id: int):
        return await workflow.rollback_update(update_id)

    return router
