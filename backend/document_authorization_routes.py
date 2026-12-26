"""Business approvals, authorization bundles and case-folder delivery."""

from __future__ import annotations

import datetime
from io import BytesIO

import aiofiles
from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse

from .document_authorization import (
    BusinessApprovalRequest, DocumentBundleRequest,
    generate_document_bundle as _generate_document_bundle,
    save_document_bundle_to_case as _save_document_bundle_to_case,
)
from .document_rendering import (
    PowerAttorneyRequest, RepIdentityCertRequest, SuohanRequest,
    generate_rep_identity_cert_docx as _generate_rep_identity_cert_docx,
)


def create_router(get_db, *, frontend_dir, render_approval, render_power_attorney, render_suohan) -> APIRouter:
    router = APIRouter()

    @router.get("/business-approval-generator")
    async def business_approval_generator():
        """业务审批表生成器页面"""
        file_path = frontend_dir / "business-approval-generator.html"
        if file_path.exists():
            async with aiofiles.open(str(file_path), mode='r', encoding='utf-8') as f:
                content = await f.read()
            headers = {
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Pragma": "no-cache",
                "Expires": "0"
            }
            return HTMLResponse(content=content, headers=headers)
        else:
            raise HTTPException(status_code=404, detail="业务审批表生成器页面不存在")


    @router.post("/api/business-approval/generate")
    async def generate_business_approval(request: BusinessApprovalRequest):
        """生成业务审批表 Word 文档"""
        try:
            content = render_approval(request)

            from fastapi.responses import StreamingResponse
            from urllib.parse import quote

            media_type = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
            filename = f'业务审批表-{request.clientName}.docx'
            filename_encoded = quote(filename)
            content_disposition = f"attachment; filename*=UTF-8''{filename_encoded}"

            return StreamingResponse(
                BytesIO(content),
                media_type=media_type,
                headers={"Content-Disposition": content_disposition}
            )
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"生成文档失败: {str(e)}")


    @router.post("/api/case-manager/cases/{case_id}/authorization-materials/business-approval")
    async def save_business_approval_to_case(case_id: int, request: BusinessApprovalRequest):
        from .case_automation import store_case_file
        content = render_approval(request)
        filename = f"业务审批表_{request.clientName}_{datetime.datetime.now().strftime('%Y%m%d')}.docx"
        return store_case_file(
            get_db, case_id, "authorization", filename, content,
            mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            source_type="business_approval_generator", metadata={"client": request.clientName},
        )


    @router.post("/api/case-manager/cases/{case_id}/authorization-materials/suohan")
    async def save_suohan_to_case(case_id: int, request: SuohanRequest):
        from .case_automation import store_case_file
        content = render_suohan(request)
        filename = f"所函_{request.court}_{datetime.datetime.now().strftime('%Y%m%d')}.docx"
        return store_case_file(
            get_db, case_id, "authorization", filename, content,
            mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            source_type="suohan_generator", metadata={"court": request.court},
        )


    @router.post("/api/case-manager/cases/{case_id}/authorization-materials/power-attorney")
    async def save_power_attorney_to_case(case_id: int, request: PowerAttorneyRequest):
        from .case_automation import store_case_file
        content = render_power_attorney(request)
        filename = f"授权委托书_{request.clientName}_{datetime.datetime.now().strftime('%Y%m%d')}.docx"
        return store_case_file(
            get_db, case_id, "authorization", filename, content,
            mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            source_type="power_attorney_generator", metadata={"client": request.clientName},
        )


    @router.post("/api/case-manager/cases/{case_id}/authorization-materials/rep-identity-cert")
    async def save_rep_identity_cert_to_case(case_id: int, request: RepIdentityCertRequest):
        from .case_automation import store_case_file
        content = _generate_rep_identity_cert_docx(request)
        filename = f"法定代表人身份证明书_{request.clientName}_{datetime.datetime.now().strftime('%Y%m%d')}.docx"
        return store_case_file(
            get_db, case_id, "authorization", filename, content,
            mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            source_type="rep_identity_cert_generator", metadata={"client": request.clientName},
        )


    # ============================================================================
    # 文书合集生成器 API（一次输入，同时生成授权委托书 + 法定代表人身份证明书）
    # ============================================================================

    @router.post("/api/document-bundle/generate")
    async def generate_document_bundle(request: DocumentBundleRequest):
        """一次输入同时生成《所函》《授权委托书》《法定代表人身份证明书》《业务审批表》，打包为 zip 下载。"""
        return _generate_document_bundle(request, get_db=get_db, frontend_dir=frontend_dir)


    @router.get("/document-bundle-generator")
    async def document_bundle_generator():
        """文书合集生成器页面"""
        file_path = frontend_dir / "document-bundle-generator.html"
        if file_path.exists():
            async with aiofiles.open(str(file_path), mode='r', encoding='utf-8') as f:
                content = await f.read()
            headers = {
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Pragma": "no-cache"
            }
            return HTMLResponse(content=content, headers=headers)
        else:
            raise HTTPException(status_code=404, detail="文书合集生成器页面不存在")


    @router.post("/api/case-manager/cases/{case_id}/authorization-materials/document-bundle")
    async def save_document_bundle_to_case(case_id: int, request: DocumentBundleRequest):
        """将文书合集（所函 + 授权委托书 + 法定代表人身份证明书 + 业务审批表）归档到案件文件夹。"""
        return _save_document_bundle_to_case(case_id, request, get_db=get_db, frontend_dir=frontend_dir)

    return router
