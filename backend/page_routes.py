"""Stella shell, manager and utility entry pages."""

from __future__ import annotations

import subprocess
from pathlib import Path

import aiofiles
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel

from .pwa import PWA_SHELL_VERSION


_NO_CACHE = {"Cache-Control": "no-cache, no-store, must-revalidate"}
_PAGE_HEADERS = {**_NO_CACHE, "Pragma": "no-cache", "Expires": "0"}


async def _html(path: Path, missing: str, *, headers=_PAGE_HEADERS):
    if not path.exists():
        raise HTTPException(status_code=404, detail=missing)
    async with aiofiles.open(path, mode="r", encoding="utf-8") as file:
        return HTMLResponse(content=await file.read(), headers=headers)


class DownloadCenterOpenFolderRequest(BaseModel):
    name: str


def create_shell_router(frontend_dir: Path) -> APIRouter:
    router = APIRouter()

    @router.get("/app-shell")
    @router.get("/")
    def index(request: Request):
        html_path = frontend_dir / "index.html"
        content = html_path.read_text(encoding="utf-8")
        if hasattr(request.app.state, 'phone_sync'):
            from .phone_sync import render_page
            content = render_page(content, request, workspace=True)
        return HTMLResponse(
            content=content,
            headers={
                "X-APEX-Shell-Version": PWA_SHELL_VERSION,
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Pragma": "no-cache",
                "Expires": "0",
            }
        )


    @router.get("/recording")
    async def recording_page():
        """会议录音 · 实时转写独立页面。"""
        return await _html(frontend_dir / "recording.html", "会议录音页面不存在")


    @router.get("/automation-filing")
    async def automation_filing_page():
        """效率中心 · 自动化立案独立工作台。"""
        return await _html(frontend_dir / "automation-filing.html", "自动化立案页面不存在")


    @router.get("/ai-api-manager")
    async def ai_api_manager_page():
        """AI API 管理独立页面。"""
        return await _html(frontend_dir / "ai-api-manager.html", "AI API 管理页面不存在")


    @router.get('/search-api-manager')
    async def search_api_manager_page():
        return await _html(frontend_dir / "search-api-manager.html", "搜索引擎 API 管理页面不存在", headers=_NO_CACHE)


    @router.get('/workbuddy-manager')
    async def workbuddy_manager_page():
        return await _html(frontend_dir / "workbuddy-manager.html", "WorkBuddy 连接器页面不存在", headers=_NO_CACHE)


    @router.get("/mcp-manager")
    async def mcp_manager_page():
        """MCP 服务管理独立页面。"""
        return await _html(frontend_dir / "mcp-manager.html", "MCP 管理页面不存在")


    @router.get("/skill-manager")
    async def skill_manager_page():
        """Skill 管理独立页面。"""
        return await _html(frontend_dir / "skill-manager.html", "Skill 管理页面不存在")


    @router.get("/recommendations")
    async def recommendations_page():
        """今日推荐独立页面"""
        return await _html(frontend_dir / "recommendations.html", "今日推荐页面不存在")


    @router.get("/interest-calculator")
    async def interest_calculator():
        """计算工具页面"""
        return await _html(frontend_dir / "interest-calculator.html", "计算工具页面不存在")

    return router


def create_utility_router(frontend_dir: Path) -> APIRouter:
    router = APIRouter()

    @router.get("/invoice-center")
    async def invoice_center_page():
        """发票中心页面"""
        return await _html(frontend_dir / "invoice-center.html", "发票中心页面不存在")


    @router.get("/mingsi-meeting")
    async def mingsi_meeting_page(request: Request):
        """明思会议室预定页面。"""
        if request.query_params.get('experience') != '1':
            from .customization import customization_notice
            return customization_notice('/mingsi-meeting', '会议室预定')
        return await _html(frontend_dir / "mingsi-meeting.html", "会议室预定页面不存在")


    @router.get("/quick-approval")
    async def quick_approval_page(request: Request):
        """效率中心 · 文书 · 快速报批页面。"""
        if request.query_params.get('experience') != '1':
            from .customization import customization_notice
            return customization_notice('/quick-approval', '快速报批')
        return await _html(frontend_dir / "quick-approval.html", "快速报批页面不存在")


    @router.get("/download-center")
    async def download_center_page():
        """APEX 下载中心页面。"""
        return await _html(frontend_dir / "download-center.html", "下载中心页面不存在")


    @router.post("/api/download-center/open-folder")
    async def open_download_center_file_folder(payload: DownloadCenterOpenFolderRequest):
        """在 macOS Finder 中定位下载文件；找不到时打开默认下载目录。"""
        filename = Path(payload.name or "").name
        if not filename or filename != payload.name or len(filename) > 255:
            raise HTTPException(status_code=400, detail="无效的文件名")

        downloads_dir = Path.home() / "Downloads"
        downloads_dir.mkdir(parents=True, exist_ok=True)
        target = downloads_dir / filename
        try:
            if target.is_file():
                subprocess.run(["open", "-R", str(target)], check=True, timeout=10)
                return {"ok": True, "found": True}
            subprocess.run(["open", str(downloads_dir)], check=True, timeout=10)
            return {"ok": True, "found": False}
        except (OSError, subprocess.SubprocessError) as exc:
            raise HTTPException(status_code=500, detail=f"无法打开下载目录：{exc}")

    return router


def create_manual_router(frontend_dir: Path) -> APIRouter:
    router = APIRouter()

    @router.get("/oa-system")
    async def oa_system():
        """OA系统嵌入页面"""
        return await _html(frontend_dir / "oa-system.html", "OA系统页面不存在")


    @router.get("/user-manual")
    async def user_manual_page():
        """「关于我」使用说明书阅读页（Markdown 渲染 + 悬浮目录）"""
        return await _html(frontend_dir / "user-manual.html", "使用说明书页面不存在")


    @router.get("/user-manual.md")
    async def user_manual_markdown():
        """使用说明书 Markdown 源文档"""
        file_path = frontend_dir / "user-manual.md"
        if not file_path.exists():
            raise HTTPException(status_code=404, detail="使用说明书文档不存在")
        async with aiofiles.open(str(file_path), mode='r', encoding='utf-8') as f:
            content = await f.read()
        headers = {
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
            "Expires": "0",
        }
        return Response(content=content, media_type="text/markdown; charset=utf-8", headers=headers)

    return router


def create_asset_router(frontend_dir: Path) -> APIRouter:
    router = APIRouter()

    @router.get("/mp/{path:path}", operation_id="ignore_weixin_noise_mp__path__get")
    @router.post("/mp/{path:path}", operation_id="ignore_weixin_noise_mp__path__post")
    async def ignore_weixin_noise(path: str):
        """Playwright 渲染微信文章时的内部统计请求，无需写入错误日志。"""
        return Response(status_code=204)


    @router.get("/images/default_avator.png")
    async def ignore_weixin_default_avatar():
        return Response(status_code=204)


    @router.get("/api/home-backgrounds")
    def list_home_backgrounds():
        """List bundled home images so local additions and removals are reflected."""
        folder = frontend_dir / "home-backgrounds"
        if not folder.is_dir():
            return {"items": []}
        allowed = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
        items = [{"name": path.name, "version": str(path.stat().st_mtime_ns)}
                 for path in sorted(folder.iterdir(), key=lambda item: item.name.casefold())
                 if path.is_file() and not path.is_symlink() and path.suffix.lower() in allowed and not path.name.startswith(".")]
        return {"items": items}

    return router


def create_statistics_router(frontend_dir: Path) -> APIRouter:
    router = APIRouter()

    @router.get("/case-stats")
    async def case_stats_page():
        """案件管理可视化统计页面"""
        stats_file = frontend_dir / "case-stats.html"
        if not stats_file.exists():
            raise HTTPException(status_code=404, detail="案件管理可视化页面不存在")
        async with aiofiles.open(str(stats_file), mode="r", encoding="utf-8") as f:
            stats_html = await f.read()
        return Response(
            content=stats_html,
            media_type="text/html",
            headers={
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Pragma": "no-cache",
                "Expires": "0",
                "Vary": "Accept-Encoding",
            }
        )

    return router
