"""Browser login, desktop biometric tickets and local access settings."""

from __future__ import annotations

import html
import json
import os
from pathlib import Path
import shlex
import tempfile
from typing import Dict, List

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from . import biometric_bridge
from .pwa import PWA_SHELL_VERSION
from .security import (
    SESSION_MAX_AGE_SECONDS, authenticate_access_credentials, check_basic_auth_header,
    check_session_cookie, complete_biometric_login_challenge, consume_biometric_login_ticket,
    create_biometric_login_challenge, create_session_token, get_access_user,
    get_basic_auth_credentials, get_session_cookie_name, is_biometric_login_enabled,
    is_local_access_trusted,
)


router = APIRouter()


def _private_environment_path() -> Path:
    configured = os.environ.get("LEGAL_KB_PRIVATE_ENV_PATH", "").strip()
    if configured:
        return Path(configured)
    return Path(__file__).resolve().parent.parent / ".env.private"


def _persist_private_environment(updates: Dict[str, str]) -> None:
    """Persist selected local-login settings without exposing credentials to the UI."""
    env_path = _private_environment_path()
    if not env_path.is_file():
        raise HTTPException(status_code=500, detail="未找到本机登录配置，无法保存更改")
    try:
        lines = env_path.read_text(encoding="utf-8").splitlines()
        remaining = dict(updates)
        rendered: List[str] = []
        for line in lines:
            key = line.split("=", 1)[0].strip() if "=" in line else ""
            if key in remaining:
                rendered.append(f"{key}={shlex.quote(remaining.pop(key))}")
            else:
                rendered.append(line)
        for key, value in remaining.items():
            rendered.append(f"{key}={shlex.quote(value)}")
        fd, name = tempfile.mkstemp(prefix=f".{env_path.name}.", suffix=".tmp", dir=env_path.parent)
        temporary = Path(name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write("\n".join(rendered) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, env_path)
        finally:
            temporary.unlink(missing_ok=True)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail="保存本机登录配置失败") from exc


def _login_page(message: str = "", next_path: str = "/") -> HTMLResponse:
    safe_message = html.escape(message)
    safe_next = html.escape(next_path or "/")
    body = f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>登录法律操作系统</title>
  <link rel="stylesheet" href="/static/apex-design-tokens.css?v=4069aedb52d7d507">
  <script src="/static/color-theme.js?v=10"></script>
  <style>
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      min-height: 100vh;
      display: grid;
      place-items: center;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: var(--apex-surface-muted);
      color: var(--apex-text);
    }}
    main {{
      width: min(92vw, 380px);
      padding: 28px;
      background: var(--apex-surface-solid);
      border: 1px solid var(--apex-border-subtle);
      border-radius: 8px;
      box-shadow: 0 18px 45px rgba(58, 43, 32, .12);
    }}
    h1 {{ margin: 0 0 8px; font-size: 24px; }}
    p {{ margin: 0 0 22px; color: var(--apex-text-secondary); line-height: 1.5; }}
    label {{ display: block; margin: 14px 0 6px; font-size: 14px; color: var(--apex-text); }}
    input {{
      width: 100%;
      height: 44px;
      border: 1px solid var(--apex-border-subtle);
      border-radius: 6px;
      padding: 0 12px;
      font-size: 16px;
      color: var(--apex-text);
      background: var(--apex-surface-solid);
      outline: none;
    }}
    input:focus {{ border-color: var(--kb-theme-ink); box-shadow: 0 0 0 3px var(--kb-theme-soft); }}
    button {{
      width: 100%;
      height: 44px;
      margin-top: 20px;
      border: 0;
      border-radius: 6px;
      background: var(--kb-theme-primary);
      color: #fff;
      font-size: 16px;
      font-weight: 700;
    }}
    .biometric-login {{
      display: none;
      margin-top: 10px;
      background: var(--kb-theme-soft);
      color: var(--kb-theme-ink);
      border: 1px solid var(--kb-theme-line);
    }}
    .biometric-login[aria-hidden="false"] {{ display: block; }}
    .biometric-error {{
      display: none;
      margin: 12px 0 0;
      color: #9a2020;
      font-size: 13px;
      line-height: 1.45;
    }}
    .biometric-error:not(:empty) {{ display: block; }}
    .error {{
      margin: 0 0 14px;
      padding: 10px 12px;
      border-radius: 6px;
      background: #fff0f0;
      color: #9a2020;
      font-size: 14px;
    }}
  </style>
  <script defer src="/static/mobile-layout.js?v=2026122701" data-page="access"></script>
</head>
<body>
  <main>
    <h1>法律操作系统</h1>
    <p>请输入访问账号和密码。</p>
    {f'<div class="error">{safe_message}</div>' if safe_message else ''}
    <form method="post" action="/login">
      <input type="hidden" name="next" value="{safe_next}">
      <label for="username">用户名</label>
      <input id="username" name="username" autocomplete="username" required>
      <label for="password">密码</label>
      <input id="password" name="password" type="password" autocomplete="current-password" required>
      <button type="submit">登录</button>
      <button class="biometric-login" id="biometric-login" type="button" aria-hidden="true">使用指纹登录（Touch ID）</button>
      <div class="biometric-error" id="biometric-error" role="alert"></div>
    </form>
    <script>
      (function () {{
        var button = document.getElementById('biometric-login');
        var error = document.getElementById('biometric-error');
        var next = document.querySelector('input[name="next"]').value || '/';
        var bridge = window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.biometric;
        if (!bridge) return;
        fetch('/api/login/biometric/status', {{ credentials: 'same-origin' }})
          .then(function (response) {{ return response.json(); }})
          .then(function (payload) {{
            if (payload && payload.enabled) button.setAttribute('aria-hidden', 'false');
          }})
          .catch(function () {{}});

        function requestNativeVerification() {{
          return new Promise(function (resolve, reject) {{
            var requestId = 'loginbio' + Date.now() + Math.floor(Math.random() * 1000000);
            var timer = setTimeout(function () {{
              if (window.__pcBiometricReply === onReply) window.__pcBiometricReply = null;
              reject(new Error('指纹验证超时，请改用密码登录'));
            }}, 90000);
            function onReply(replyId, payload) {{
              if (replyId !== requestId) return;
              clearTimeout(timer);
              if (window.__pcBiometricReply === onReply) window.__pcBiometricReply = null;
              if (!payload || !payload.ok) {{
                reject(new Error((payload && payload.error) || '指纹验证未通过，请改用密码登录'));
                return;
              }}
              resolve(payload.ticket);
            }}
            window.__pcBiometricReply = onReply;
            bridge.postMessage({{ action: 'login', requestId: requestId }});
          }});
        }}

        button.addEventListener('click', async function () {{
          button.disabled = true;
          error.textContent = '';
          try {{
            var ticket = await requestNativeVerification();
            if (!ticket) throw new Error('指纹验证凭证无效，请改用密码登录');
            var loginResponse = await fetch('/login/biometric', {{
              method: 'POST',
              credentials: 'same-origin',
              headers: {{ 'Content-Type': 'application/json' }},
              body: JSON.stringify({{ ticket: ticket, next: next }})
            }});
            var loginPayload = await loginResponse.json();
            if (!loginResponse.ok || !loginPayload.ok) throw new Error(loginPayload.detail || '指纹登录失败，请改用密码登录');
            window.location.assign(loginPayload.next || '/');
          }} catch (reason) {{
            error.textContent = reason && reason.message ? reason.message : '指纹登录失败，请改用密码登录';
            button.disabled = false;
          }}
        }});
      }})();
    </script>
    <script>
      if ('serviceWorker' in navigator && window.location.protocol === 'https:') {{
        navigator.serviceWorker.register('/case-manager-sw.js?v={PWA_SHELL_VERSION}', {{ updateViaCache: 'none' }})
          .then(function (registration) {{ return registration.update(); }})
          .catch(function () {{}});
      }}
    </script>
  </main>
</body>
</html>"""
    return HTMLResponse(body, status_code=200)


def _set_access_session_cookie(response: Response, username: str) -> None:
    response.set_cookie(
        get_session_cookie_name(),
        create_session_token(username),
        max_age=SESSION_MAX_AGE_SECONDS,
        expires=SESSION_MAX_AGE_SECONDS,
        httponly=True,
        samesite="lax",
    )


@router.get("/login")
def login_form(next: str = "/"):
    return _login_page(next_path=next)


@router.post("/login")
async def login_submit(request: Request):
    form = await request.form()
    username = str(form.get("username", ""))
    password = str(form.get("password", ""))
    next_path = str(form.get("next", "/") or "/")
    if not next_path.startswith("/") or next_path.startswith("//"):
        next_path = "/"
    if not authenticate_access_credentials(username, password):
        return _login_page("用户名或密码不正确", next_path=next_path)
    response = RedirectResponse(next_path, status_code=303)
    _set_access_session_cookie(response, username)
    return response


@router.get("/api/login/biometric/challenge")
def biometric_login_challenge(request: Request):
    """Create a one-time challenge for a Touch ID login from the macOS shell."""
    biometric_bridge.require_direct_local_request(request)
    if not biometric_bridge.is_available():
        raise HTTPException(status_code=503, detail="本机 Touch ID 桥接不可用，请使用密码登录")
    return {"challenge": create_biometric_login_challenge()}


@router.get("/api/login/biometric/status")
def biometric_login_status(request: Request):
    enabled = biometric_bridge.is_direct_local_request(request) and is_biometric_login_enabled()
    return {"enabled": enabled and biometric_bridge.is_available()}


@router.post("/api/login/biometric/verify")
async def verify_biometric_login(request: Request):
    """The native shell exchanges a successful system Touch ID check for a ticket."""
    biometric_bridge.require_direct_local_request(request)
    body = await request.json()
    ticket = complete_biometric_login_challenge(
        str(body.get("challenge", "")), str(body.get("proof", ""))
    )
    if not ticket:
        raise HTTPException(status_code=401, detail="指纹验证凭证无效或已过期")
    return {"ok": True, "ticket": ticket}


@router.post("/login/biometric")
async def biometric_login_submit(request: Request):
    """Turn a one-use native Touch ID ticket into the regular browser session cookie."""
    biometric_bridge.require_direct_local_request(request)
    body = await request.json()
    if not is_biometric_login_enabled():
        raise HTTPException(status_code=403, detail="指纹登录已关闭")
    if not consume_biometric_login_ticket(str(body.get("ticket", ""))):
        raise HTTPException(status_code=401, detail="指纹登录凭证无效或已过期")
    next_path = str(body.get("next", "/") or "/")
    if not next_path.startswith("/") or next_path.startswith("//"):
        next_path = "/"
    response = Response(content=json.dumps({"ok": True, "next": next_path}), media_type="application/json")
    _set_access_session_cookie(response, get_access_user())
    return response


@router.get("/api/access-user/settings")
def access_user_settings():
    """Return only non-sensitive state for the signed-in access user."""
    return {
        "username": get_access_user(),
        "biometric_login_enabled": is_biometric_login_enabled(),
        "login_settings_available": bool(get_basic_auth_credentials()) and _private_environment_path().is_file(),
    }


@router.post("/api/access-user/password")
async def update_access_user_password(request: Request):
    body = await request.json()
    current_password = str(body.get("current_password", ""))
    new_password = str(body.get("new_password", ""))
    if not authenticate_access_credentials(get_access_user(), current_password):
        raise HTTPException(status_code=400, detail="当前密码不正确")
    if not 8 <= len(new_password) <= 128 or any(char in new_password for char in "\x00\r\n"):
        raise HTTPException(status_code=400, detail="新密码须为 8–128 位，不能含换行或空字符")
    _persist_private_environment({"LEGAL_KB_ACCESS_PASSWORD": new_password})
    os.environ["LEGAL_KB_ACCESS_PASSWORD"] = new_password
    response = Response(content=json.dumps({"ok": True, "message": "登录密码已重置"}), media_type="application/json")
    _set_access_session_cookie(response, get_access_user())
    return response


@router.post("/api/access-user/biometric")
async def update_access_user_biometric(request: Request):
    body = await request.json()
    enabled = bool(body.get("enabled"))
    if not authenticate_access_credentials(get_access_user(), str(body.get("current_password", ""))):
        raise HTTPException(status_code=400, detail="当前密码不正确")
    if enabled:
        biometric_bridge.require_direct_local_request(request)
        if not consume_biometric_login_ticket(str(body.get("ticket", ""))):
            raise HTTPException(status_code=401, detail="请先完成本机 Touch ID 验证")
    value = "1" if enabled else "0"
    _persist_private_environment({"LEGAL_KB_BIOMETRIC_LOGIN_ENABLED": value})
    os.environ["LEGAL_KB_BIOMETRIC_LOGIN_ENABLED"] = value
    return {"ok": True, "biometric_login_enabled": enabled}


@router.get("/logout")
def logout():
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(get_session_cookie_name())
    return response


@router.get("/access-link")
def access_link():
    body = """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>私人访问入口</title>
  <link rel="stylesheet" href="/static/apex-design-tokens.css?v=4069aedb52d7d507">
  <script src="/static/color-theme.js?v=10"></script>
  <style>
    body { margin:0; min-height:100vh; display:grid; place-items:center; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; background:var(--apex-surface-muted); color:var(--apex-text); }
    main { width:min(92vw,560px); padding:28px; background:var(--apex-surface-solid); border:1px solid var(--apex-border-subtle); border-radius:8px; box-shadow:0 18px 45px rgba(58,43,32,.12); }
    h1 { margin:0 0 10px; font-size:24px; }
    p { color:var(--apex-text-secondary); line-height:1.6; }
    a.button { display:block; text-align:center; text-decoration:none; padding:12px 14px; border-radius:6px; background:var(--kb-theme-primary); color:#fff; font-weight:700; }
  </style>
  <script defer src="/static/mobile-layout.js?v=2026122701" data-page="access"></script>
</head>
<body>
  <main>
    <h1>私人访问入口</h1>
    <p>打开并收藏登录页。登录失效后，请按页面提示重新验证。</p>
    <a class="button" href="/login">打开登录页</a>
  </main>
</body>
</html>"""
    return HTMLResponse(body)


# Session probes follow the brand assets in the application route order.
def create_session_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/pwa/session-status")
    async def pwa_session_status(request: Request, response: Response):
        """Return only the authentication state needed to choose a PWA startup path."""
        client_host = request.client.host if request.client else ""
        authenticated = (
            request.scope.get("stella.phone")
            or is_local_access_trusted(client_host)
            or check_basic_auth_header(request.headers.get("authorization"))
            or check_session_cookie(request.cookies.get(get_session_cookie_name()))
        )
        response.headers["Cache-Control"] = "no-store, max-age=0"
        response.headers["Vary"] = "Cookie, Authorization"
        return {
            "server_reachable": True,
            "authenticated": bool(authenticated),
            "shell_version": PWA_SHELL_VERSION,
        }

    return router
