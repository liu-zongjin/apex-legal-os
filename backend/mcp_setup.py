"""Validate an official MCP credential and verify a single initialize response."""
from __future__ import annotations

import asyncio
import json
import re
import time

import httpx
from fastapi import HTTPException, Request


class MCPConfigError(RuntimeError):
    pass


GROUPS = {
    "YUANDIAN_MCP_AUTHORIZATION": "yuandian",
    "PKULAW_MCP_AUTHORIZATION": "pkulaw",
    "QCC_MCP_AUTHORIZATION": "qcc",
    "FINCHINA_API_KEY": "finchina",
}


async def read_key(request: Request, group: str) -> str:
    # Request validation errors can reflect the complete input, including the key.
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(400, "请从 Stella 的 MCP 设置页操作。")
    try:
        raw = await request.body()
        data = json.loads(raw) if len(raw) <= 8192 else None
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict) or set(data) - {"api_key"} or not isinstance(data.get("api_key", ""), str):
        raise HTTPException(400, "接入信息无效，请只填写所选平台的授权密钥。")
    value = data.get("api_key", "")
    if "\n" in value or "\r" in value:
        raise HTTPException(400, "请只粘贴一行密钥，不要粘贴整段配置。")
    value = value.strip()
    if not value:
        return ""
    header = "x-api-key" if group == "finchina" else "Authorization"
    label = re.fullmatch(r"([^:]+):\s*(.*)", value)
    if label:
        if label[1].strip().lower() != header.lower():
            raise HTTPException(400, f"请粘贴该平台的 {header} 一行或完整密钥，不要粘贴网址。")
        value = label[2].strip()
    if group != "finchina":
        value = re.sub(r"^Bearer\s+", "", value, flags=re.I)
    if (not re.fullmatch(r"[A-Za-z0-9._~+/-]{1,4096}={0,2}", value) or "..." in value
            or value.lower() in {"bearer", "authorization", "x-api-key"}):
        raise HTTPException(400, f"密钥格式不正确，请复制完整的 {header} 值，不要使用遮挡版本。")
    return value if group == "finchina" else "Bearer " + value


def _initialized(raw: str, request_id: int) -> bool:
    try:
        rpc = json.loads(raw)
    except (ValueError, RecursionError):
        return False
    if not isinstance(rpc, dict) or rpc.get("jsonrpc") != "2.0":
        return False
    if "error" in rpc:
        raise MCPConfigError("服务商拒绝了握手，请核对密钥和该项服务的开通权限。")
    if type(rpc.get("id")) is not int or rpc["id"] != request_id:
        return False
    result = rpc.get("result")
    if not isinstance(result, dict) or "error" in result or result.get("isError"):
        return False
    version = result.get("protocolVersion")
    return isinstance(version, str) and bool(version.strip())


async def _read_initialize(response: httpx.Response, request_id: int) -> None:
    code = response.status_code
    if code in {401, 403}:
        raise MCPConfigError("授权未通过，请核对密钥和该项服务的开通权限。")
    if code == 402:
        raise MCPConfigError("账户余额或额度不足，请在平台控制台核对后重试。")
    if code == 429:
        raise MCPConfigError("请求过于频繁，请稍后重试。")
    if 300 <= code < 400:
        raise MCPConfigError("服务地址返回了跳转，已停止检测。请核对地址和网络设置。")
    if not 200 <= code < 300:
        raise MCPConfigError(f"服务暂不可用（HTTP {code}），请稍后重试。")

    # Some providers keep the SSE connection alive after the matching event.
    # Stop on that event without waiting for EOF or requesting any tools.
    stream = "text/event-stream" in response.headers.get("content-type", "").lower()
    lines = []
    size = 0
    async for line in response.aiter_lines():
        size += len(line) + 1
        if size > 256 * 1024:
            raise MCPConfigError("握手响应过大，请核对服务地址。")
        line = line.lstrip("\ufeff")
        if line.startswith(("data:", "event:", ":", "id:", "retry:")):
            stream = True
        if not stream:
            lines.append(line)
        elif line.startswith("data:"):
            lines.append(line[5:].lstrip())
        elif not line and lines:
            if _initialized("\n".join(lines), request_id):
                return
            lines.clear()
    if not _initialized("\n".join(lines), request_id):
        raise MCPConfigError("服务没有返回有效的 MCP 初始化结果，请核对接口地址和授权。")


async def handshake(url: str, headers, payload, timeout: float) -> int:
    async def once():
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
            async with client.stream("POST", url, json=payload, headers=headers) as response:
                await _read_initialize(response, payload["id"])

    started = time.monotonic()
    try:
        await asyncio.wait_for(once(), timeout)
    except (httpx.TimeoutException, asyncio.TimeoutError):
        raise MCPConfigError("连接超时，请检查网络后重试。") from None
    except MCPConfigError:
        raise
    except Exception:
        raise MCPConfigError("无法连接服务，请检查网络或服务地址。") from None
    return int((time.monotonic() - started) * 1000)
