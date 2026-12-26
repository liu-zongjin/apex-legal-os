"""Article image proxy and supported external reading pages."""

from __future__ import annotations

import ipaddress
import socket
import threading
from urllib.parse import urljoin, urlparse

import httpx
import requests
from fastapi import APIRouter, HTTPException
from fastapi.responses import Response


_IMAGE_PROXY_SLOTS = threading.BoundedSemaphore(8)


def _proxy_image_sync(url: str):
    """
    图片代理接口，用于绕过微信/今日头条图片防盗链
    请求时需传递原始图片URL，后端通过requests获取并返回
    """
    max_bytes = 12 * 1024 * 1024

    def validate_public_image_url(candidate: str) -> str:
        parsed = urlparse(candidate)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise HTTPException(status_code=400, detail="仅支持有效的 HTTP/HTTPS 图片地址")
        if parsed.username or parsed.password:
            raise HTTPException(status_code=400, detail="图片地址不能包含登录凭据")
        hostname = parsed.hostname.rstrip(".").lower()
        if hostname == "localhost" or hostname.endswith(".localhost"):
            raise HTTPException(status_code=400, detail="不允许访问本机或内部网络地址")
        try:
            default_port = 443 if parsed.scheme == "https" else 80
            addresses = {item[4][0] for item in socket.getaddrinfo(hostname, parsed.port or default_port)}
        except socket.gaierror as exc:
            raise HTTPException(status_code=502, detail=f"图片域名解析失败：{exc}")
        for address in addresses:
            ip = ipaddress.ip_address(address.split("%", 1)[0])
            if not ip.is_global:
                raise HTTPException(status_code=400, detail="不允许访问本机或内部网络地址")
        return candidate

    session = None
    response = None
    try:
        current_url = validate_public_image_url(url.strip())
        session = requests.Session()
        session.trust_env = False
        response = None
        for _ in range(5):
            if 'toutiaoimg.com' in current_url or 'toutiao.com' in current_url or 'byteimg.com' in current_url:
                referer = "https://www.toutiao.com/"
            else:
                referer = current_url
            headers = {
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                "Accept": "image/webp,image/apng,image/*,*/*;q=0.8",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                "Referer": referer,
            }
            response = session.get(
                current_url, headers=headers, timeout=(5, 12), stream=True, allow_redirects=False
            )
            if response.is_redirect or response.is_permanent_redirect:
                location = response.headers.get("Location", "")
                response.close()
                if not location:
                    raise HTTPException(status_code=502, detail="图片服务器返回了无效重定向")
                current_url = validate_public_image_url(urljoin(current_url, location))
                continue
            break
        else:
            raise HTTPException(status_code=502, detail="图片重定向次数过多")

        if response is None:
            raise HTTPException(status_code=502, detail="图片服务器没有返回响应")
        response.raise_for_status()
        declared_size = int(response.headers.get("Content-Length") or 0)
        if declared_size > max_bytes:
            response.close()
            raise HTTPException(status_code=413, detail="图片超过 12MB 限制")
        content_type = (response.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if not content_type.startswith("image/"):
            response.close()
            raise HTTPException(status_code=415, detail="目标地址返回的不是图片")
        chunks = []
        total = 0
        for chunk in response.iter_content(chunk_size=64 * 1024):
            if not chunk:
                continue
            total += len(chunk)
            if total > max_bytes:
                response.close()
                raise HTTPException(status_code=413, detail="图片超过 12MB 限制")
            chunks.append(chunk)
        response.close()
        return Response(content=b"".join(chunks), media_type=content_type)
    except HTTPException:
        raise
    except requests.RequestException as exc:
        raise HTTPException(status_code=502, detail=f"获取图片失败：{exc}")
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=502, detail=f"图片响应无效：{exc}")
    finally:
        if response is not None:
            response.close()
        if session is not None:
            session.close()


router = APIRouter()


@router.get("/proxy/image")
def proxy_image(url: str):
    # Leave worker capacity available for local business requests.
    if not _IMAGE_PROXY_SLOTS.acquire(blocking=False):
        raise HTTPException(status_code=429, detail="图片正在加载，请稍后重试")
    try:
        return _proxy_image_sync(url)
    finally:
        _IMAGE_PROXY_SLOTS.release()


def create_page_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/proxy")
    async def proxy_url(url: str):
        """代理获取外部URL内容，移除 X-Frame-Options 响应头"""

        # 安全检查：仅允许产品明确支持的固定域名，避免成为任意 URL 代理。
        parsed = urlparse(url)
        allowed_hosts = {
            'mp.weixin.qq.com',
            'mp.weixin.qq.com.sg',
            'res.wx.qq.com',
        }

        if parsed.scheme not in ('http', 'https'):
            raise HTTPException(status_code=400, detail="仅支持 http/https 协议")

        if parsed.hostname not in allowed_hosts:
            raise HTTPException(status_code=400, detail="该网站暂不支持在法律操作系统内打开")

        try:
            headers = {
                'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
                'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
                'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
                'Referer': 'https://mp.weixin.qq.com/',
            }

            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.get(url, headers=headers, follow_redirects=True)
            final_host = urlparse(str(response.url)).hostname
            if final_host not in allowed_hosts:
                raise HTTPException(status_code=400, detail="目标网站跳转到了不受支持的域名")

            content = response.text

            return Response(
                content=content.encode('utf-8'),
                media_type='text/html; charset=utf-8',
                headers={
                    "X-Frame-Options": "ALLOWALL",
                    "Content-Security-Policy": "frame-ancestors *",
                    "Access-Control-Allow-Origin": "*",
                }
            )
        except httpx.TimeoutException:
            raise HTTPException(status_code=504, detail="请求超时")
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"代理失败: {str(e)}")

    return router
