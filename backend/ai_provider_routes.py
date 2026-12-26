"""AI provider settings, models, connectivity checks and account balances."""

from __future__ import annotations

import datetime
import os
import re
import tempfile
from typing import Any, Callable, Dict, List, NamedTuple, Optional
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from . import ai_client as ai_client_module
from . import ai_config as ai_config_module
from . import ai_provider_setup


AI_PROVIDER_DEFINITIONS = {
    "deepseek": {
        "name": "DeepSeek",
        "caption": "深度求索",
        "key_name": "DEEPSEEK_API_KEY",
        "url_name": "DEEPSEEK_API_URL",
        "default_url": "https://api.deepseek.com/chat/completions",
        "test_model": "deepseek-flash",
        "color": "#4f6df5",
        "portal_url": "https://platform.deepseek.com/usage",
    },
    "qianwen": {
        "name": "千问 AI 平台",
        "caption": "通义千问",
        "key_name": "QIANWEN_API_KEY",
        "url_name": "QIANWEN_API_URL",
        "default_url": ai_config_module.QIANWEN_CHAT_URL,
        "test_model": "qwen3.8-flash",
        "color": "#6b59d3",
        "portal_url": "https://platform.qianwenai.com/home/api-keys",
    },
    "siliconflow": {
        "name": "SiliconFlow",
        "caption": "硅基流动",
        "key_name": "SILICONFLOW_API_KEY",
        "url_name": "SILICONFLOW_API_URL",
        "default_url": "https://api.siliconflow.cn/v1/chat/completions",
        "test_model": "deepseek-ai/DeepSeek-V3.2",
        "color": "#6b59d3",
        "portal_url": "https://cloud.siliconflow.cn/me/models",
    },
    "scnet": {
        "name": "SCNet",
        "caption": "算网融合",
        "key_name": "SCNET_API_KEY",
        "url_name": "SCNET_API_URL",
        "default_url": "https://api.scnet.cn/api/llm/v1/chat/completions",
        "test_model": "scnet:MiniMax-M2.5",
        "color": "#168a73",
    },
    "ark": {
        "name": "Volcengine Ark",
        "caption": "火山方舟",
        "key_name": "ARK_API_KEY",
        "url_name": "ARK_API_URL",
        "default_url": "https://ark.cn-beijing.volces.com/api/v3/chat/completions",
        "test_model": "ep-20260505155909-kzbtw",
        "color": "#3175d4",
    },
    "opencode": {
        "name": "OpenCode Go",
        "caption": "通用网关",
        "key_name": "OPENCODE_API_KEY",
        "url_name": "OPENCODE_API_URL",
        "default_url": "https://opencode.ai/zen/go/v1/chat/completions",
        "test_model": "opencode:deepseek-flash",
        "color": "#0e9f6e",
        "portal_url": "https://opencode.ai/console",
    },
}
_AI_PROVIDER_TEST_RESULTS: Dict[str, Dict[str, Any]] = {}
_AI_PROVIDER_BALANCES: Dict[str, Dict[str, Any]] = {}


class AIProviderUpdate(BaseModel):
    name: Optional[str] = None
    protocol: Optional[str] = None
    models: Optional[List[str]] = None
    vision_models: Optional[List[str]] = None
    reasoning_models: Optional[Dict[str, List[str]]] = None
    api_key: Optional[str] = None
    api_url: Optional[str] = None
    clear_key: bool = False


def _mask_api_key(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "••••••••"
    return f"{value[:3]}••••••••{value[-4:]}"


def _current_ai_value(name: str, default: str = "") -> str:
    return str(getattr(ai_config_module, name, default) or default)


def _local_ai_value(name: str, default: str = "") -> str:
    local_secrets = getattr(ai_config_module, "_local_ai_secrets", None)
    return str(getattr(local_secrets, name, default) or default) if local_secrets is not None else default


def _provider_payload(provider_id: str) -> Dict[str, Any]:
    if provider_id.startswith('custom_'):
        from .ai_custom import find
        item=find(provider_id)
        if not item:raise HTTPException(404,'未找到该自定义 API')
        hidden=set(ai_config_module.load_ai_prefs()['hidden_models'])
        return {"id":item['id'],"name":item['name'],"caption":"自定义 API","configured":bool(item['api_key']),
            "key_masked":_mask_api_key(item['api_key']),"api_url":item['api_url'],"protocol":item['protocol'],"vision_models":item.get('vision_models',[]),
            "reasoning_models":item.get('reasoning_models', {}),
            "models":[{"model":item['id']+':'+m,"label":m,"hidden":item['id']+':'+m in hidden} for m in item['models']],
            "color":"#64748b","managed_key":False,"managed_url":False,"custom":True,"setup_supported":False,
            "test":_AI_PROVIDER_TEST_RESULTS.get(provider_id),"balance":None,
            "portal_url":"https://platform.openai.com/settings/organization/billing/overview"
            if urlparse(item['api_url']).hostname == 'api.openai.com' else ""}
    definition = AI_PROVIDER_DEFINITIONS[provider_id]
    key = _current_ai_value(definition["key_name"])
    url = _current_ai_value(definition["url_name"], definition["default_url"])
    test_result = _AI_PROVIDER_TEST_RESULTS.get(provider_id)
    hidden_models = set(ai_config_module.load_ai_prefs()["hidden_models"])
    models = [
        {
            "model": model,
            "label": label,
            "hidden": model in hidden_models,
        }
        for model, label in ai_config_module.ask_models(provider_id)
    ]
    return {
        "id": provider_id,
        "name": definition["name"],
        "caption": definition["caption"],
        "configured": bool(key and url),
        "key_masked": _mask_api_key(key),
        "api_url": url,
        "models": models,
        "model_sync": ai_config_module.ai_catalog.status(provider_id),
        "setup_supported": ai_provider_setup.supported(provider_id, definition),
        "color": definition["color"],
        "managed_key": definition["key_name"] in os.environ,
        "managed_url": definition["url_name"] in os.environ,
        "test": test_result,
        "balance": _AI_PROVIDER_BALANCES.get(provider_id),
        "portal_url": definition.get("portal_url", ""),
    }


def _write_local_ai_settings(values: Dict[str, str]) -> None:
    secrets_path = ai_config_module.configuration_directory() / "local_ai_secrets.py"
    preserved = {
        name: value
        for name, value in vars(getattr(ai_config_module, "_local_ai_secrets", object())).items()
        if name.isupper() and isinstance(value, str)
    } if getattr(ai_config_module, "_local_ai_secrets", None) is not None else {}
    preserved.update(values)
    lines = [
        '"""Private AI credentials managed by the Legal Knowledge Base UI."""',
        "",
    ]
    for name in sorted(preserved):
        lines.append(f"{name} = {preserved[name]!r}")
    lines.append("")
    secrets_path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix=".local_ai_secrets.", suffix=".tmp", dir=str(secrets_path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            file.write("\n".join(lines))
            file.flush()
            os.fsync(file.fileno())
        os.chmod(temporary_name, 0o600)
        os.replace(temporary_name, secrets_path)
    finally:
        if os.path.exists(temporary_name):
            os.unlink(temporary_name)


async def _fetch_deepseek_balance(key: str) -> Dict[str, Any]:
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                "https://api.deepseek.com/user/balance",
                headers={"Authorization": f"Bearer {key}", "Accept": "application/json"},
            )
    except Exception:
        return {"ok": False, "message": "无法连接余额接口"}
    if response.status_code == 401:
        return {"ok": False, "message": "密钥无效或已失效"}
    if response.status_code != 200:
        return {"ok": False, "message": f"余额接口返回 {response.status_code}"}
    try:
        payload = response.json()
    except Exception:
        return {"ok": False, "message": "余额接口返回格式无法识别"}
    infos = payload.get("balance_infos") or []
    info = next((item for item in infos if item.get("currency") == "CNY"), None) or (infos[0] if infos else None)
    if not info:
        return {
            "ok": True,
            "available": bool(payload.get("is_available", True)),
            "balance": 0,
            "currency": "CNY",
            "message": "账户暂无余额信息",
        }
    return {
        "ok": True,
        "available": bool(payload.get("is_available", True)),
        "balance": float(info.get("total_balance") or 0),
        "currency": info.get("currency") or "CNY",
        "granted": info.get("granted_balance"),
        "topped_up": info.get("topped_up_balance"),
    }


async def _fetch_siliconflow_balance(key: str) -> Dict[str, Any]:
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                "https://api.siliconflow.cn/v1/user/info",
                headers={"Authorization": f"Bearer {key}", "Accept": "application/json"},
            )
    except Exception:
        return {"ok": False, "message": "无法连接余额接口"}
    if response.status_code == 401:
        return {"ok": False, "message": "密钥无效或已失效"}
    if response.status_code != 200:
        return {"ok": False, "message": f"余额接口返回 {response.status_code}"}
    try:
        payload = response.json()
    except Exception:
        return {"ok": False, "message": "余额接口返回格式无法识别"}
    data = payload.get("data") or {} if isinstance(payload, dict) else {}
    code = payload.get("code") if isinstance(payload, dict) else None
    if code not in (None, 20000):
        return {"ok": False, "message": str(payload.get("message") or "余额接口返回异常")}
    try:
        total = float(data.get("totalBalance") or 0)
        charge = float(data.get("chargeBalance") or 0)
        granted = float(data.get("balance") or 0)
    except (TypeError, ValueError):
        return {"ok": False, "message": "余额接口返回格式无法识别"}
    return {
        "ok": True,
        "available": total > 0,
        "balance": total,
        "currency": "CNY",
        "charge": charge,
        "granted": granted,
    }


async def _fetch_ai_provider_balance(provider_id: str) -> Dict[str, Any]:
    if provider_id.startswith('custom_'):
        from .ai_custom import find
        if find(provider_id):
            return {"ok": False, "unsupported": True, "message": "请在服务商后台查看余额和用量"}
    definition = AI_PROVIDER_DEFINITIONS.get(provider_id)
    if not definition:
        raise HTTPException(status_code=404, detail="未找到该 AI 服务")
    key = _current_ai_value(definition["key_name"])
    if not key:
        raise HTTPException(status_code=400, detail="请先配置 API 密钥")
    if provider_id == "deepseek":
        return await _fetch_deepseek_balance(key)
    if provider_id == "siliconflow":
        return await _fetch_siliconflow_balance(key)
    return {"ok": False, "unsupported": True, "message": "该平台未提供公开的余额查询接口"}


class AIProviderPreferences(BaseModel):
    default_provider: Optional[str] = None
    default_model: Optional[str] = None


class AIModelVisibility(BaseModel):
    model: str
    hidden: bool


class AIPurposeModelsUpdate(BaseModel):
    purpose_models: Dict[str, str] = {}


class AIModelBulkVisibility(BaseModel):
    hidden: bool


class OpenAIModelQuery(BaseModel):
    provider_id: Optional[str] = None
    api_key: Optional[str] = None


class AIProviderRoutes(NamedTuple):
    """Keep the programmatic entry points bound to the same handlers as HTTP."""

    router: APIRouter
    list_ai_providers: Callable
    sync_ai_provider_models: Callable
    update_ai_provider_preferences: Callable
    list_ai_purpose_models: Callable
    update_ai_purpose_models: Callable
    update_ai_provider_model_visibility: Callable
    list_ai_ask_models: Callable
    update_ai_provider_all_models_visibility: Callable
    openai_models: Callable
    add_custom_ai_provider: Callable
    delete_custom_ai_provider: Callable
    update_ai_provider: Callable
    setup_ai_provider: Callable
    test_ai_provider: Callable


def create_router(
    require_remote_management_enabled,
    *,
    reload_runtime,
    write_settings,
    current_value,
    opencode_request_headers,
) -> AIProviderRoutes:
    router = APIRouter()

    @router.get("/api/ai-providers")
    async def list_ai_providers():
        from .ai_custom import providers as custom_providers
        providers = [_provider_payload(provider_id) for provider_id in [*AI_PROVIDER_DEFINITIONS,*(item['id'] for item in custom_providers())]]
        prefs = ai_config_module.load_ai_prefs()
        default_model = ai_config_module.effective_default_model()
        return {
            "providers": providers,
            "configured_count": sum(1 for item in providers if item["configured"]),
            "total_count": len(providers),
            "default_provider": prefs["default_provider"],
            "default_model": default_model,
            "default_label": ai_config_module.ask_model_label(default_model),
            "security_note": "API 密钥仅保存在本机私有配置中，页面不会返回完整密钥。",
        }

    @router.post("/api/ai-providers/sync-models")
    async def sync_ai_provider_models(request: Request, force: bool = False, ask: bool = False):
        require_remote_management_enabled(request)
        from .ai_custom import ensure_same_origin
        ensure_same_origin(request)
        await ai_config_module.ai_catalog.sync(AI_PROVIDER_DEFINITIONS, force=force)
        if ask:
            return await list_ai_ask_models()
        return await list_ai_providers()

    @router.put("/api/ai-providers/preferences")
    async def update_ai_provider_preferences(payload: AIProviderPreferences, request: Request):
        require_remote_management_enabled(request)
        prefs = ai_config_module.load_ai_prefs()
        if payload.default_provider is not None:
            provider_id = payload.default_provider.strip()
            if provider_id not in AI_PROVIDER_DEFINITIONS and not ai_config_module.ask_models(provider_id):
                raise HTTPException(status_code=400, detail="未找到该 AI 服务")
            prefs["default_provider"] = provider_id
        if payload.default_model is not None:
            model = payload.default_model.strip()
            if model not in ai_config_module.ALLOWED_MODELS:
                raise HTTPException(status_code=400, detail="不支持的 AI 模型")
            prefs["default_model"] = model
        ai_config_module.save_ai_prefs(prefs)
        reload_runtime()
        return {
            "success": True,
            "default_provider": prefs["default_provider"],
            "default_model": ai_config_module.effective_default_model(),
        }

    @router.get("/api/ai-providers/purposes")
    async def list_ai_purpose_models():
        """各业务功能（文章摘要、法答网核心结论、研究项目备忘录、法律晨报、
        降级备用模型）当前生效的默认模型。"""
        prefs = ai_config_module.load_ai_prefs()
        purpose_models = prefs.get("purpose_models") or {}
        purposes = []
        for purpose in ai_config_module.AI_PURPOSE_LABELS:
            selected = purpose_models.get(purpose, "")
            effective = ai_config_module.effective_purpose_model(purpose)
            purposes.append({
                "key": purpose,
                "label": ai_config_module.AI_PURPOSE_LABELS[purpose],
                "default_model": ai_config_module.effective_default_model(),
                "model": effective,
                "overridden": bool(selected),
                "model_label": ai_config_module.ask_model_label(effective),
            })
        return {
            "purposes": purposes,
            "default_provider": prefs["default_provider"],
            "default_model": ai_config_module.effective_default_model(),
        }

    @router.put("/api/ai-providers/purposes")
    async def update_ai_purpose_models(payload: AIPurposeModelsUpdate, request: Request):
        """保存各业务功能的默认模型（网关由模型名前缀决定）。

        purpose_models 中 value 为空字符串表示“跟随 AI 增强默认模型”，
        即清除该功能的单独设置并跟随全局默认模型。
        """
        require_remote_management_enabled(request)
        unknown = [key for key in payload.purpose_models if key not in ai_config_module.AI_PURPOSE_LABELS]
        if unknown:
            raise HTTPException(status_code=400, detail=f"未知功能：{','.join(unknown)}")
        invalid = [model for model in payload.purpose_models.values() if model and model not in ai_config_module.ALLOWED_MODELS]
        if invalid:
            raise HTTPException(status_code=400, detail=f"不支持的 AI 模型：{','.join(invalid)}")
        prefs = ai_config_module.load_ai_prefs()
        purpose_models = dict(prefs.get("purpose_models") or {})
        for key, value in payload.purpose_models.items():
            if value:
                purpose_models[key] = value
            else:
                purpose_models.pop(key, None)
        prefs["purpose_models"] = purpose_models
        ai_config_module.save_ai_prefs(prefs)
        return {
            "success": True,
            "purposes": [
                {
                    "key": purpose,
                    "label": ai_config_module.AI_PURPOSE_LABELS[purpose],
                    "model": ai_config_module.effective_purpose_model(purpose),
                    "default_model": ai_config_module.effective_default_model(),
                    "overridden": bool(purpose_models.get(purpose)),
                }
                for purpose in ai_config_module.AI_PURPOSE_LABELS
            ],
        }

    @router.put("/api/ai-providers/{provider_id}/models")
    async def update_ai_provider_model_visibility(provider_id: str, payload: AIModelVisibility, request: Request):
        require_remote_management_enabled(request)
        if provider_id not in AI_PROVIDER_DEFINITIONS and not ai_config_module.ask_models(provider_id):
            raise HTTPException(status_code=404, detail="未找到该 AI 服务")
        catalog_models = [model for model, _ in ai_config_module.ask_models(provider_id)]
        if payload.model not in catalog_models:
            raise HTTPException(status_code=404, detail="该服务下不存在此模型")
        prefs = ai_config_module.load_ai_prefs()
        hidden = set(prefs["hidden_models"])
        if payload.hidden:
            hidden.add(payload.model)
        else:
            hidden.discard(payload.model)
        prefs["hidden_models"] = sorted(hidden)
        ai_config_module.save_ai_prefs(prefs)
        return {"success": True, "provider": provider_id, "model": payload.model, "hidden": payload.hidden}

    @router.get("/api/ai-ask-models")
    async def list_ai_ask_models():
        prefs = ai_config_module.load_ai_prefs()
        hidden = set(prefs["hidden_models"])
        groups = []
        for provider in ai_config_module.ASK_MODEL_CATALOG:
            if provider["id"] == "qianwen" and not ai_config_module.QIANWEN_API_KEY:
                continue
            custom_provider = None
            if provider['id'].startswith('custom_'):
                from .ai_custom import find
                custom_provider = find(provider['id']) or {}
            visible = [
                ai_config_module.ask_model_option(provider["id"], model, label, custom_provider)
                for model, label in provider["models"]
                if model not in hidden
            ]
            if visible:
                groups.append({"provider": provider["id"], "label": provider["group"], "models": visible})
        default_model = ai_config_module.effective_default_model()
        return {
            "groups": groups,
            "default_model": default_model,
            "default_provider": prefs["default_provider"],
            "default_label": ai_config_module.ask_model_label(default_model),
        }

    @router.put("/api/ai-providers/{provider_id}/models/bulk")
    async def update_ai_provider_all_models_visibility(provider_id: str, payload: AIModelBulkVisibility, request: Request):
        """一键隐藏/显示某个 API 服务下的全部大模型（AI 增强中不再/重新显示）。"""
        require_remote_management_enabled(request)
        if provider_id not in AI_PROVIDER_DEFINITIONS and not ai_config_module.ask_models(provider_id):
            raise HTTPException(status_code=404, detail="未找到该 AI 服务")
        catalog_models = [model for model, _ in ai_config_module.ask_models(provider_id)]
        if not catalog_models:
            raise HTTPException(status_code=404, detail="该服务下没有可管理的大模型")
        prefs = ai_config_module.load_ai_prefs()
        hidden = set(prefs["hidden_models"])
        if payload.hidden:
            hidden.update(catalog_models)
        else:
            hidden.difference_update(catalog_models)
        prefs["hidden_models"] = sorted(hidden)
        ai_config_module.save_ai_prefs(prefs)
        return {"success": True, "provider": provider_id, "hidden": payload.hidden, "models": catalog_models}

    @router.post('/api/ai-providers/openai/models')
    async def openai_models(payload: OpenAIModelQuery, request: Request):
        require_remote_management_enabled(request)
        from .ai_custom import ensure_same_origin, find, test_http_error
        ensure_same_origin(request)
        key = (payload.api_key or '').strip()
        if not key and payload.provider_id:
            item = find(payload.provider_id)
            if not item or urlparse(item['api_url']).hostname != 'api.openai.com':
                raise HTTPException(400, '请选择 OpenAI 官方服务')
            key = item['api_key']
        if not key or not key.isascii() or not key.isprintable():
            raise HTTPException(400, '请先填写有效的 OpenAI API 密钥')
        try:
            async with httpx.AsyncClient(timeout=20, follow_redirects=False) as client:
                response = await client.get('https://api.openai.com/v1/models',
                                            headers={'Authorization': 'Bearer ' + key})
            if response.status_code != 200:
                raise HTTPException(502, test_http_error(response))
            rows = response.json()['data']
            if not isinstance(rows, list):
                raise ValueError
        except (httpx.HTTPError, ValueError, TypeError, KeyError):
            raise HTTPException(502, '无法读取 OpenAI 模型列表，请重试或手动填写')
        # List Models reports visibility, not endpoint support. Offer general text families.
        models = {row['id'] for row in rows if isinstance(row, dict)
                  and isinstance(row.get('id'), str)
                  and re.fullmatch(r'(?:gpt-[0-9]+(?:[.][0-9]+)?o?|o[0-9]+)(?:-(?:mini|nano|pro|astra|sol|terra|luna))?(?:-[0-9]{4}-[0-9]{2}-[0-9]{2})?', row['id'])}
        aliases = sorted((m for m in models if not re.search(r'-[0-9]{4}-', m)), reverse=True)
        return {'models': aliases + sorted(models.difference(aliases), reverse=True)}

    @router.post('/api/ai-providers/custom')
    async def add_custom_ai_provider(payload: AIProviderUpdate, request: Request):
        require_remote_management_enabled(request)
        from .ai_custom import ensure_same_origin
        ensure_same_origin(request)
        from .ai_custom import save
        try:item=save(payload.model_dump(exclude_none=True))
        except ValueError as exc:raise HTTPException(400,str(exc))
        ai_config_module.refresh_custom_models()
        return {'success':True,'provider':_provider_payload(item['id'])}

    @router.delete('/api/ai-providers/custom/{provider_id}')
    async def delete_custom_ai_provider(provider_id: str, request: Request):
        require_remote_management_enabled(request)
        from .ai_custom import ensure_same_origin
        ensure_same_origin(request)
        from .ai_custom import find,remove
        if not find(provider_id):raise HTTPException(404,'未找到该自定义 API')
        remove(provider_id);ai_config_module.refresh_custom_models()
        prefs=ai_config_module.load_ai_prefs()
        prefs['hidden_models']=[m for m in prefs['hidden_models'] if m in ai_config_module.ALLOWED_MODELS]
        prefs['purpose_models']={k:v for k,v in prefs['purpose_models'].items() if v in ai_config_module.ALLOWED_MODELS}
        if prefs['default_model'] not in ai_config_module.ALLOWED_MODELS:
            prefs['default_model']='opencode:deepseek-flash';prefs['default_provider']='opencode'
        ai_config_module.save_ai_prefs(prefs)
        reload_runtime()
        _AI_PROVIDER_TEST_RESULTS.pop(provider_id,None)
        return {'success':True}

    @router.put("/api/ai-providers/{provider_id}")
    async def update_ai_provider(provider_id: str, payload: AIProviderUpdate, request: Request):
        require_remote_management_enabled(request)
        if provider_id.startswith('custom_'):
            from .ai_custom import ensure_same_origin
            ensure_same_origin(request)
            from .ai_custom import save
            try:save(payload.model_dump(exclude_none=True),provider_id)
            except ValueError as exc:raise HTTPException(400,str(exc))
            ai_config_module.refresh_custom_models()
            prefs=ai_config_module.load_ai_prefs()
            prefs['purpose_models']={key:model for key,model in prefs['purpose_models'].items() if model in ai_config_module.ALLOWED_MODELS}
            prefs['hidden_models']=[model for model in prefs['hidden_models'] if model in ai_config_module.ALLOWED_MODELS]
            if prefs['default_model'] not in ai_config_module.ALLOWED_MODELS:
                prefs['default_model']='opencode:deepseek-flash';prefs['default_provider']='opencode'
            ai_config_module.save_ai_prefs(prefs)
            reload_runtime()
            _AI_PROVIDER_TEST_RESULTS.pop(provider_id,None)
            return {'success':True,'provider':_provider_payload(provider_id)}
        definition = AI_PROVIDER_DEFINITIONS.get(provider_id)
        if not definition:
            raise HTTPException(status_code=404, detail="未找到该 AI 服务")
        values: Dict[str, str] = {}
        for provider in AI_PROVIDER_DEFINITIONS.values():
            key_name = provider["key_name"]
            url_name = provider["url_name"]
            values[key_name] = _local_ai_value(key_name) if key_name in os.environ else current_value(key_name)
            values[url_name] = _local_ai_value(url_name, provider["default_url"]) if url_name in os.environ else current_value(url_name, provider["default_url"])
        if payload.api_url is not None:
            api_url = payload.api_url.strip()
            parsed = urlparse(api_url)
            if parsed.scheme != "https" or not parsed.netloc:
                raise HTTPException(status_code=400, detail="API 地址必须是有效的 HTTPS 地址")
            if definition["url_name"] in os.environ:
                raise HTTPException(status_code=409, detail="API 地址由系统环境变量托管，无法在页面中修改")
            values[definition["url_name"]] = api_url
        if payload.clear_key:
            if definition["key_name"] in os.environ:
                raise HTTPException(status_code=409, detail="API 密钥由系统环境变量托管，无法在页面中清除")
            values[definition["key_name"]] = ""
        elif payload.api_key is not None and payload.api_key.strip():
            if definition["key_name"] in os.environ:
                raise HTTPException(status_code=409, detail="API 密钥由系统环境变量托管，无法在页面中修改")
            values[definition["key_name"]] = payload.api_key.strip()
        if provider_id == "qianwen" and values["QIANWEN_API_KEY"].startswith("sk-sp-"):
            raise HTTPException(400, "请使用千问 AI 平台的按量付费密钥，Token Plan 密钥不适用于此接口")
        write_settings(values)
        reload_runtime()
        _AI_PROVIDER_TEST_RESULTS.pop(provider_id, None)
        _AI_PROVIDER_BALANCES.pop(provider_id, None)
        return {"success": True, "provider": _provider_payload(provider_id)}

    @router.post("/api/ai-providers/{provider_id}/setup")
    async def setup_ai_provider(provider_id: str, request: Request):
        require_remote_management_enabled(request)
        from .ai_custom import ensure_same_origin
        ensure_same_origin(request)
        return await ai_provider_setup.configure(
            request, provider_id, AI_PROVIDER_DEFINITIONS.get(provider_id),
            write_settings=write_settings, reload_runtime=reload_runtime,
            tests=_AI_PROVIDER_TEST_RESULTS, balances=_AI_PROVIDER_BALANCES,
        )

    @router.post("/api/ai-providers/{provider_id}/test")
    async def test_ai_provider(provider_id: str, request: Request):
        require_remote_management_enabled(request)
        if provider_id.startswith('custom_'):
            from .ai_custom import ensure_same_origin
            ensure_same_origin(request)
            from .ai_custom import find,resolve,chat_options,test_http_error
            item=find(provider_id)
            if not item:raise HTTPException(404,'未找到该自定义 API')
            if not item['api_key']:raise HTTPException(400,'请先配置 API 密钥')
            model=provider_id+':'+item['models'][0]
            import time
            url,key,real=resolve(model);started=time.monotonic()
            try:
                async with httpx.AsyncClient(timeout=30.0,follow_redirects=False) as client:
                    headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'}
                    messages=[{'role':'user','content':'回复 OK'}]
                    if ai_config_module.uses_responses(model):
                        response=await ai_client_module.call_responses(client,url,real,messages,256,headers)
                    else:response=await client.post(url,headers=headers,json={'model':real,'messages':messages,'stream':False,**chat_options(model,256,0)})
                if response.status_code != 200:
                    detail = test_http_error(response)
                else:
                    choices = response.json().get('choices')
                    if isinstance(choices, list) and choices and isinstance(choices[0], dict) and (choices[0].get('message') or {}).get('content'):
                        result={'ok':True,'message':'连接正常','latency_ms':int((time.monotonic()-started)*1000)}
                        _AI_PROVIDER_TEST_RESULTS[provider_id]=result
                        return result
                    detail = '模型未返回回答，请检查模型和输出限制'
            except httpx.TimeoutException:
                detail = '连接超时，请检查网络或稍后重试'
            except (httpx.RemoteProtocolError, ValueError, AttributeError, TypeError):
                detail = '响应格式异常，请核对 API 协议'
            except httpx.HTTPError:
                detail = '连接失败，请检查网络、代理和接口地址'
            _AI_PROVIDER_TEST_RESULTS[provider_id]={'ok':False,'message':detail}
            raise HTTPException(502,detail)
        definition = AI_PROVIDER_DEFINITIONS.get(provider_id)
        if not definition:
            raise HTTPException(status_code=404, detail="未找到该 AI 服务")
        key = current_value(definition["key_name"])
        url = current_value(definition["url_name"], definition["default_url"])
        if not key:
            raise HTTPException(status_code=400, detail="请先配置 API 密钥")
        started = datetime.datetime.now(datetime.timezone.utc)
        try:
            headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
            if provider_id == "opencode":
                headers = opencode_request_headers(key)
            payload = ai_provider_setup.connection_payload(provider_id, definition["test_model"])
            async with httpx.AsyncClient(timeout=20.0, follow_redirects=False) as client:
                response = await client.post(url, headers=headers, json=payload)
            elapsed_ms = int((datetime.datetime.now(datetime.timezone.utc) - started).total_seconds() * 1000)
            if response.status_code != 200:
                detail = f"服务返回 {response.status_code}"
                if provider_id == "scnet" and response.status_code == 402:
                    detail += "：SCNet 账户余额不足或模型额度不可用，请在超算互联网控制台检查余额与额度"
                _AI_PROVIDER_TEST_RESULTS[provider_id] = {"ok": False, "message": detail, "latency_ms": elapsed_ms}
                raise HTTPException(status_code=502, detail=detail)
            result = {"ok": True, "message": "连接正常", "latency_ms": elapsed_ms}
            _AI_PROVIDER_TEST_RESULTS[provider_id] = result
            return result
        except HTTPException as exc:
            _AI_PROVIDER_TEST_RESULTS[provider_id] = {"ok": False, "message": str(exc.detail)[:180]}
            raise
        except Exception:
            result = {"ok": False, "message": "无法连接服务", "latency_ms": None}
            _AI_PROVIDER_TEST_RESULTS[provider_id] = result
            raise HTTPException(status_code=502, detail="无法连接服务，请核对网络和服务地址。") from None

    return AIProviderRoutes(
        router, list_ai_providers, sync_ai_provider_models, update_ai_provider_preferences,
        list_ai_purpose_models, update_ai_purpose_models, update_ai_provider_model_visibility,
        list_ai_ask_models, update_ai_provider_all_models_visibility, openai_models,
        add_custom_ai_provider, delete_custom_ai_provider, update_ai_provider,
        setup_ai_provider, test_ai_provider,
    )


def create_balance_router(require_remote_management_enabled, *, fetch_balance):
    """The balance endpoint follows the OCR routes in the application."""
    router = APIRouter()

    @router.get("/api/ai-providers/{provider_id}/balance")
    async def get_ai_provider_balance(provider_id: str, request: Request):
        require_remote_management_enabled(request)
        result = await fetch_balance(provider_id)
        if result.get("ok"):
            _AI_PROVIDER_BALANCES[provider_id] = result
        else:
            _AI_PROVIDER_BALANCES.pop(provider_id, None)
        return result

    return router, get_ai_provider_balance
