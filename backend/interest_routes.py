"""Recognize calculator inputs from text or a screenshot."""

from __future__ import annotations

import asyncio
from pathlib import Path
import tempfile
from typing import Callable, NamedTuple

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from . import ai_client as ai_client_module, ai_config as ai_config_module
from .interest_ai import MAX_DESCRIPTION_LENGTH, extraction_messages, parse_extraction_content


class InterestParameterRecognitionRequest(BaseModel):
    text: str


class InterestRoutes(NamedTuple):
    router: APIRouter
    recognize_interest_image: Callable
    recognize_interest_parameters: Callable


def create_router(*, ocr_key, call_ai) -> InterestRoutes:
    router = APIRouter()

    @router.post("/api/interest-calculator/recognize-image")
    async def recognize_interest_image(request: Request):
        """Read a screenshot using the effective interest-parameter model."""
        from io import BytesIO
        from PIL import Image, ImageOps, UnidentifiedImageError
        from starlette.concurrency import run_in_threadpool
        from .ai_capabilities import document_model, resolve_image_input
        from .file_vision import read_visual_pages
        from .ocr_service import OcrError, recognize

        limit = 10 * 1024 * 1024
        image = bytearray()
        async for chunk in request.stream():
            if len(image) + len(chunk) > limit:
                raise HTTPException(413, "截图不能超过 10 MB")
            image.extend(chunk)

        def normalize_screenshot():
            try:
                with Image.open(BytesIO(image), formats=["PNG", "JPEG", "WEBP"]) as source:
                    if source.width * source.height > 25_000_000:
                        raise HTTPException(413, "截图尺寸过大，请裁剪后重试")
                    output = BytesIO()
                    ImageOps.exif_transpose(source).convert("RGB").save(output, format="PNG")
            except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
                raise HTTPException(400, "请粘贴有效的 PNG、JPEG 或 WebP 截图") from None
            if output.tell() > limit:
                raise HTTPException(413, "截图转换后超过 10 MB，请裁剪后重试")
            return output.getvalue()

        def cloud_read(payload):
            try:
                return recognize(payload, api_key=ocr_key(),
                                 filename="interest-screenshot.png", retry_count=1).strip()
            except OcrError as exc:
                raise HTTPException(503, str(exc)) from None

        payload = await run_in_threadpool(normalize_screenshot)
        model = document_model(ai_config_module.effective_purpose_model('interest_parameters'))
        vision = await resolve_image_input(model)
        if vision:
            with tempfile.TemporaryDirectory(prefix='stella-interest-screenshot-') as folder:
                path = Path(folder) / 'interest-screenshot.png'
                await run_in_threadpool(path.write_bytes, payload)
                try:
                    readings = await read_visual_pages(
                        [{'path': path, 'name': path.name, 'visual_pages': [0]}], model, call_ai,
                    )
                except (HTTPException, RuntimeError, asyncio.TimeoutError, OSError, ValueError) as exc:
                    raise HTTPException(502, "所选模型未能识读截图，请核对图像质量或粘贴文字重试") from exc
            text = readings[0]['chunk_text'] if readings else ''
        else:
            text = await run_in_threadpool(cloud_read, payload)
        if not text.replace('［无法辨认］', '').strip():
            raise HTTPException(422, "截图中未识别到文字")
        if len(text) > MAX_DESCRIPTION_LENGTH:
            raise HTTPException(413, "截图文字过多，请裁剪出与计息有关的部分")
        return {"text": text, "vision_used": vision, "ocr_used": not vision}


    @router.post("/api/interest-calculator/recognize")
    async def recognize_interest_parameters(payload: InterestParameterRecognitionRequest):
        """Use the model selected in AI API settings to extract calculator parameters."""
        description = payload.text.strip()
        if not description:
            raise HTTPException(status_code=400, detail="请先输入需要识别的利息描述")
        if len(description) > MAX_DESCRIPTION_LENGTH:
            raise HTTPException(status_code=400, detail=f"识别文字不能超过 {MAX_DESCRIPTION_LENGTH} 个字符")

        from .ai_capabilities import document_model

        configured_model = ai_config_module.effective_purpose_model("interest_parameters")
        request_model = document_model(configured_model)
        try:
            result, actual_model = await ai_client_module.call_ai_with_fallback(
                request_model,
                extraction_messages(description),
                temperature=0.0,
                max_tokens=2400,
            )
            content = result.get("choices", [{}])[0].get("message", {}).get("content", "")
            recognized = parse_extraction_content(content)
        except ValueError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

        recognized.update({
            "model": configured_model if configured_model == "workbuddy" else actual_model,
            "modelLabel": ai_config_module.ask_model_label(
                configured_model if configured_model == "workbuddy" else actual_model
            ),
        })
        return recognized

    return InterestRoutes(
        router,
        recognize_interest_image,
        recognize_interest_parameters,
    )
