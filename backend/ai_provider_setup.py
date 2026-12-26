"""First connection to an official AI provider. Never store an unverified key."""
from __future__ import annotations

import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Optional

import httpx
from fastapi import HTTPException, Request

from . import ai_config


_RECOMMENDED = {"deepseek": "deepseek-flash", "qianwen": "qianwen:qwen3.8-flash"}
_CHANGED = "检测期间设置已变化，请刷新页面，核对当前服务和默认模型后重试。"


def supported(provider_id, definition):
    return (provider_id in _RECOMMENDED and
            getattr(ai_config, definition["url_name"], "") == definition["default_url"])


def connection_payload(provider_id: str, model: str) -> dict:
    """Shared with the existing connection test. Only the bare provider model goes on the wire."""
    if provider_id in {"qianwen", "scnet", "opencode"} and model.startswith(provider_id + ":"):
        model = model.split(":", 1)[1]
    body = {
        "model": model, "messages": [{"role": "user", "content": "回复 OK"}],
        "temperature": 0, "max_tokens": 2, "stream": False,
    }
    if provider_id == "qianwen":
        body.update(enable_thinking=False, max_tokens=16)
    elif provider_id == "deepseek":
        body["thinking"] = {"type": "disabled"}
    return body


async def _read_request(request: Request) -> dict:
    # FastAPI validation errors normally include the rejected input. Keep key
    # material out of all validation responses, including malformed JSON.
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(400, "请从 Stella 的 AI API 设置页操作。")
    try:
        raw = await request.body()
        data = json.loads(raw) if len(raw) <= 8192 else None
    except (ValueError, RecursionError):
        data = None
    required = {"model", "expected_default_provider", "expected_default_model"}
    if (not isinstance(data, dict) or set(data) - required - {"api_key", "make_default", "enable_model"}
            or any(not isinstance(data.get(name), str) for name in required)
            or not isinstance(data.get("api_key", ""), str)
            or not isinstance(data.get("make_default"), bool)
            or not isinstance(data.get("enable_model", False), bool)):
        raise HTTPException(400, "接入信息不完整，请刷新页面，重新选择服务和模型。")
    return data


def _read_file(path: Path) -> Optional[bytes]:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _snapshot(definition):
    config = ai_config.configuration_directory() / "local_ai_secrets.py"
    prefs = ai_config.AI_PREFS_PATH
    try:
        files = {config: _read_file(config), prefs: _read_file(prefs)}
        if files[prefs] is not None and not isinstance(json.loads(files[prefs]), dict):
            raise ValueError
    except (OSError, ValueError, RecursionError):
        raise HTTPException(409, "本机 AI 设置无法读取，请检查配置文件和目录权限后重试。") from None
    names = (definition["url_name"], definition["key_name"])
    return files, [(getattr(ai_config, name, ""), os.environ.get(name)) for name in names]


def _validate(provider_id, definition, data, prefs):
    if not supported(provider_id, definition):
        raise HTTPException(400, "快速接入只支持使用官方地址的 DeepSeek 和千问 AI 平台，请在服务设置中核对地址。")
    if (prefs["default_provider"] != data["expected_default_provider"] or
            ai_config.effective_default_model() != data["expected_default_model"]):
        raise HTTPException(409, "默认服务或模型已变更，请刷新页面，核对后重试。")
    model = data["model"]
    if model not in dict(ai_config.ask_models(provider_id)) or model not in ai_config.ALLOWED_MODELS:
        raise HTTPException(400, "该模型不属于当前服务或已不可用，请刷新模型列表后重新选择。")
    if model in prefs["hidden_models"] and not (
        data.get("enable_model") and model == _RECOMMENDED[provider_id]
    ):
        raise HTTPException(409, "该模型已隐藏，请先在模型管理中启用，或选择已启用的模型。")
    name = definition["key_name"]
    saved = getattr(ai_config, name, "")
    new_key = data.get("api_key", "").strip()
    if new_key and name in os.environ:
        raise HTTPException(409, "密钥由系统托管，请留空使用已有密钥。")
    if new_key and saved:
        raise HTTPException(409, "该服务已配置密钥，请留空使用原密钥。如需更换，请进入服务设置。")
    key = new_key or saved
    if not key:
        raise HTTPException(400, "请先在服务商控制台创建 API 密钥，再粘贴完整密钥。")
    if provider_id == "qianwen" and key.startswith("sk-sp-"):
        raise HTTPException(400, "请使用千问 AI 平台的按量付费密钥，Token Plan 密钥不适用于此接口。")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{9,511}", key):
        raise HTTPException(400, "密钥格式不正确，请复制完整的 API 密钥，不要粘贴网址、引号或 Bearer 前缀。")
    return key, bool(new_key)


def _response_error(response) -> str:
    try:
        result = response.json()
    except (ValueError, RecursionError):
        result = None
    code = response.status_code
    if code == 200 and isinstance(result, dict) and not result.get("error"):
        choices = result.get("choices")
        if isinstance(choices, list) and choices and isinstance(choices[0], dict):
            message = choices[0].get("message")
            if (isinstance(message, dict) and message.get("role", "assistant") == "assistant"
                    and isinstance(message.get("content"), str) and message["content"].strip()):
                return ""
    # Recognize known failures without reflecting provider text or credentials.
    error = (result.get("error") or result) if isinstance(result, dict) else {}
    if isinstance(error, dict):
        hint = " ".join(str(error.get(field) or "") for field in ("code", "type", "message")).lower()
    else:
        hint = str(error).lower()
    if code == 402 or any(word in hint for word in (
        "insufficient_balance", "insufficient balance", "insufficientbalance", "insufficient_quota",
        "arrearage", "overdue", "余额不足", "欠费", "额度不足", "额度已用完",
    )):
        return "账户余额不足或可用额度已用完，请在服务商控制台核对余额和额度，再重新检测。"
    if code in (401, 403) or "invalid_api_key" in hint or "invalidapikey" in hint:
        return "密钥无效或没有使用该模型的权限，请核对服务商、API 密钥和模型权限。"
    if code == 429:
        return "请求过于频繁，请稍后重试，或在服务商控制台检查调用限额。"
    if code in (400, 404, 422):
        return "服务商未接受本次请求，请核对模型是否已开通，或换用推荐模型。"
    if 300 <= code < 400:
        return "官方接口返回了跳转，已停止检测。请检查网络设置后重试。"
    if code == 200:
        return "服务商未返回有效的模型回答，请稍后重试或换用其他模型。"
    return "服务商暂时无法完成检测，请稍后重试。"


async def _test(provider_id, definition, key, model):
    started = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=False) as client:
            response = await client.post(
                definition["default_url"], headers={"Authorization": "Bearer " + key},
                json=connection_payload(provider_id, model),
            )
        error = _response_error(response)
    except httpx.TimeoutException:
        error = "连接服务商超时，请检查网络后重新检测。"
    except Exception:
        error = "暂时无法连接服务商，请检查网络和代理设置后重试。"
    return {"ok": not error, "message": error or "连接正常", "latency_ms": int((time.monotonic() - started) * 1000)}


def _restore(path, original):
    if _read_file(path) == original:
        return
    if original is None:
        path.unlink()
        return
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".ai-restore-")
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(original)
            file.flush()
            os.fsync(file.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _save(files, updates, prefs, write_settings, reload_runtime):
    """Both existing writers replace files atomically. Roll back a partial pair on failure."""
    if not updates and prefs is None:
        return
    touched = []
    try:
        if updates:
            touched.append(ai_config.configuration_directory() / "local_ai_secrets.py")
            write_settings(updates)
        if prefs is not None:
            touched.append(ai_config.AI_PREFS_PATH)
            ai_config.save_ai_prefs(prefs)
        reload_runtime()
    except Exception:
        incomplete = False
        for path in touched:
            try:
                _restore(path, files[path])
            except OSError:
                incomplete = True
        try:
            reload_runtime()
        except Exception:
            incomplete = True
        if incomplete:
            raise HTTPException(500, "本机设置未能完整恢复，请检查配置目录权限并重新打开 AI API 页面核对。") from None
        raise HTTPException(500, "检测成功，但未能保存设置。原设置已保留，请检查本机配置目录权限后重试。") from None


async def configure(request, provider_id, definition, *, write_settings, reload_runtime, tests, balances):
    data = await _read_request(request)
    if provider_id not in _RECOMMENDED or not definition:
        raise HTTPException(400, "该服务暂不支持快速接入，请使用服务设置。")
    before = _snapshot(definition)
    prefs = ai_config.load_ai_prefs()
    key, new_key = _validate(provider_id, definition, data, prefs)
    result = await _test(provider_id, definition, key, data["model"])
    # No await between the final consistency check, both atomic writes and reload.
    if before != _snapshot(definition) or prefs != ai_config.load_ai_prefs():
        raise HTTPException(409, _CHANGED)
    _validate(provider_id, definition, data, prefs)
    if not result["ok"]:
        tests[provider_id] = result
        raise HTTPException(502, result["message"])
    changed = False
    if data["model"] in prefs["hidden_models"]:
        prefs["hidden_models"] = [item for item in prefs["hidden_models"] if item != data["model"]]
        changed = True
    if data["make_default"] and (prefs["default_provider"], prefs["default_model"]) != (provider_id, data["model"]):
        prefs.update(default_provider=provider_id, default_model=data["model"])
        changed = True
    updates = {definition["key_name"]: key} if new_key else {}
    _save(before[0], updates, prefs if changed else None, write_settings, reload_runtime)
    tests[provider_id] = result
    if new_key:
        balances.pop(provider_id, None)
    return dict(result, model=data["model"], default_provider=prefs["default_provider"],
                default_model=ai_config.effective_default_model())
