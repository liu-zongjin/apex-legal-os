"""Application icons, web manifest and shared brand imagery."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Callable

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response

from . import mobile_brand


APPLE_TOUCH_SIZES = {f"{size}x{size}": size for size in (57, 60, 72, 76, 114, 120, 144, 152, 167, 180)}


def web_manifest(root: Path, revision: str) -> dict:
    value = json.loads((root / 'frontend/static/site.webmanifest').read_text(encoding='utf-8'))
    for icon in value['icons']:
        icon['src'] = icon['src'].split('?')[0] + '?v=' + revision
    return value


def create_router(resource_dir: Callable[[], Path]) -> APIRouter:
    router = APIRouter()

    @router.get("/favicon.ico")
    async def favicon():
        icon_path = resource_dir() / "frontend" / "static" / "app-icon-192.png"
        if icon_path.exists():
            return FileResponse(
                str(icon_path),
                media_type="image/png",
                headers={"Cache-Control": "public, max-age=86400"},
            )
        return Response(status_code=204)


    def _serve_web_app_icon(filename: str, media_type: str = "image/png"):
        if filename != 'site.webmanifest':
            match = re.search(r'(\d+)(?:x\d+)?\.png$', filename)
            size = int(match.group(1)) if match else 180
            return Response(mobile_brand.icon_bytes(resource_dir(), size), media_type='image/png', headers={'Cache-Control': 'no-cache'})
        icon_path = resource_dir() / "frontend" / "static" / filename
        if not icon_path.exists():
            raise HTTPException(status_code=404, detail="Icon not found")
        return FileResponse(
            str(icon_path),
            media_type=media_type,
            headers={"Cache-Control": "public, max-age=86400"},
        )


    @router.get("/apple-touch-icon.png")
    async def apple_touch_icon():
        return _serve_web_app_icon("apple-touch-icon.png")


    @router.get("/apple-touch-icon-precomposed.png")
    async def apple_touch_icon_precomposed():
        return _serve_web_app_icon("apple-touch-icon.png")


    @router.get("/apple-touch-icon-{size}.png")
    async def apple_touch_icon_sized(size: str):
        if size not in APPLE_TOUCH_SIZES:
            raise HTTPException(status_code=404, detail="Icon not found")
        return _serve_web_app_icon(f"apple-touch-icon-{size}.png")


    @router.get("/apple-touch-icon-{size}-precomposed.png")
    async def apple_touch_icon_sized_precomposed(size: str):
        if size not in APPLE_TOUCH_SIZES:
            raise HTTPException(status_code=404, detail="Icon not found")
        return _serve_web_app_icon(f"apple-touch-icon-{size}.png")


    @router.get("/app-icon-192.png")
    async def app_icon_192():
        return _serve_web_app_icon("app-icon-192.png")


    @router.get("/app-icon-512.png")
    async def app_icon_512():
        return _serve_web_app_icon("app-icon-512.png")


    @router.get("/manifest.webmanifest")
    async def web_app_manifest():
        root = resource_dir()
        value = web_manifest(root, mobile_brand.read_brand(root)['revision'])
        return JSONResponse(value, headers={'Cache-Control': 'no-cache'})


    @router.get('/api/brand')
    def shared_brand_status():
        brand = mobile_brand.read_brand(resource_dir())
        return {'revision': brand['revision'], 'custom': bool(brand['logo']), 'configured': brand['configured'], 'logo_url': '/brand-logo.png?v=' + brand['revision']}


    @router.put('/api/brand')
    def update_shared_brand(payload: dict = Body(...)):
        try:
            mobile_brand.save_brand(resource_dir(), payload.get('logo'))
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error))
        return shared_brand_status()


    @router.get('/brand-logo.png')
    def shared_brand_image():
        return Response(mobile_brand.logo_bytes(resource_dir()), media_type='image/png', headers={'Cache-Control': 'no-cache'})

    return router
