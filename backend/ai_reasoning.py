"""Per-question reasoning controls, keyed by the actual provider and API model."""
import contextvars
import re
from urllib.parse import urlsplit

from fastapi import HTTPException

from . import ai_catalog, ai_config, ai_context, ai_custom

# fast means no thinking. minimal is still a reasoning mode on some APIs.
FULL = ('fast', 'low', 'high', 'max')
SWITCH = ('fast', 'high')
STANDARD = ('low', 'medium', 'high')
QWEN4 = ('fast', 'low', 'high', 'xhigh')
QWEN38 = ('fast', 'low', 'medium', 'xhigh')
DEEPSEEK_NAMES = re.compile(r'deepseek-(?:flash|v4(?:\.1)?-(?:flash|pro))(?:-\d{4})?')
BUDGETS = {'minimal': 12000, 'low': 16000, 'medium': 24000, 'high': 32000, 'xhigh': 40000, 'max': 48000}
TIMEOUTS = dict(zip(BUDGETS, (240, 300, 390, 480, 540, 600)))
# Public case research has a separate, bounded per-call and total budget.
RESEARCH_STAGE = contextvars.ContextVar('stella_public_case_reasoning', default=False)
RESEARCH_BUDGETS = {level: budget // 2 for level, budget in BUDGETS.items()}
RESEARCH_STAGE_TIMEOUTS = dict(zip(BUDGETS, (60, 90, 135, 180, 240, 300)))
RESEARCH_TOTAL_TIMEOUTS = dict(zip(BUDGETS, (600, 900, 1200, 1500, 1950, 2400)))
THINKING_BUDGETS = {'low': 4096, 'high': 16384, 'max': 32768}
_UNSUPPORTED = ('', ())


def _openai_levels(name, protocol):
    if name in {'o1', 'o3', 'o3-mini', 'o4-mini'}:
        return STANDARD
    if name in {'gpt-5', 'gpt-5-mini', 'gpt-5-nano'}:
        return ('minimal', *STANDARD)
    if name == 'gpt-5.1':
        return ('fast', *STANDARD)
    if name in {'gpt-5.2', 'gpt-5.4', 'gpt-5.4-mini', 'gpt-5.4-nano', 'gpt-5.5'}:
        return ('fast', *STANDARD, 'xhigh')
    if name in {'gpt-5.6', 'gpt-5.6-sol', 'gpt-5.6-luna', 'gpt-6-luna', 'gpt-6-sol'}:
        return ('fast', *STANDARD, 'xhigh', 'max')
    if name == 'gpt-6.3-astra':
        return (*STANDARD, 'xhigh', 'max')
    if protocol == 'responses' and name in {'gpt-5.2-pro', 'gpt-5.4-pro', 'gpt-5.5-pro'}:
        return ('medium', 'high', 'xhigh')
    return ()


def _qwen(name):
    if name in {'qwen3.7-max-2026-05-17', 'qwen3.7-max-preview', 'qwen3.8-2.4t-a95b'}:
        return 'budget-only', FULL[1:]
    if name in {'qwen4-max', 'qwen4-35b-a3b'}:
        return 'enable-effort', QWEN4
    if name in {'qwen3.8-max', 'qwen3.8-flash', 'qwen3.8-27b', 'qwen3.8-omni-flash', 'qwen3.6-flash'}:
        return 'enable-effort', QWEN38
    if re.fullmatch(r'qwen3\.(?:[567]-(?:plus|flash)|7-max|[56]-\d+b(?:-a\d+b)?)', name):
        return 'budget', FULL
    if re.fullmatch(r'qwen3-(?:0\.6|1\.7|4|8|14|32|30b-a3|235b-a22)b', name):
        return 'stream-budget', FULL
    return _UNSUPPORTED


def _efforts(values):
    return tuple('fast' if value == 'none' else value for value in values)


def _gateway(name):
    model = 'opencode:' + name
    info = ai_catalog.reasoning_options(model)
    protocol = ai_config.opencode_protocol(model)
    if info is not None:
        if protocol != info['protocol']:
            return _UNSUPPORTED
        levels = _efforts(info['levels'])
        if protocol == 'generate-content':
            return 'effort', tuple(value for value in levels if value in ('minimal', *STANDARD))
        if protocol == 'messages':
            if levels:
                if info['toggle'] and 'fast' not in levels:
                    levels = ('fast', *levels)
                return 'messages-effort', levels
            if info.get('budget', 0) >= THINKING_BUDGETS['max']:
                return 'messages-budget', FULL if info['toggle'] else FULL[1:]
            return ('switch', SWITCH) if info['toggle'] else _UNSUPPORTED
        if info['toggle'] and info['protocol'] == 'chat' and 'fast' not in levels:
            return ('thinking', ('fast', *levels)) if levels else ('switch', SWITCH)
        return 'effort', levels
    # Offline built-ins. Do not infer a gateway's controls from a vendor's
    # reasoning support alone. An explicit catalog declaration wins above.
    if protocol == 'generate-content':
        return 'effort', STANDARD
    if protocol == 'messages':
        if name == 'qwen3.7-plus':
            return 'messages-budget', FULL
        if name == 'minimax-m3':
            return 'switch', SWITCH
        if name == 'qwen4-max':
            return 'messages-effort', QWEN4
        return 'messages-effort', QWEN38
    if protocol == 'responses' and name != 'grok-4.7':
        return 'effort', _openai_levels(name, protocol)
    if name == 'deepseek-flash':
        return 'thinking', FULL
    if name == 'deepseek-v4.1-flash':
        return 'effort', ('low', 'high', 'max')
    if name == 'deepseek-v4-pro':
        return 'effort', ('high', 'max')
    if name == 'grok-4.7':
        return 'effort', (*STANDARD, 'xhigh')
    if name in {'kimi-k2.5', 'kimi-k2.6', 'glm-5', 'glm-5.1'}:
        return 'switch', SWITCH
    if name == 'glm-5.2':
        return 'effort', ('fast', 'high', 'max')
    if name in {'glm-5.3', 'glm-5.3-flash', 'glm-5.4', 'kimi-k3.1-pro'}:
        return 'effort', ('low', 'high', 'max')
    return _UNSUPPORTED


def _profile(model, custom_provider=None):
    """Return wire format and distinct selectable levels. Match before stripping namespaces."""
    model = ai_config.canonical_model_id(model)
    provider, _, raw = model.partition(':')
    name = raw.lower()
    if provider == 'opencode':
        return _gateway(raw)
    if provider.startswith('custom_'):
        item = custom_provider if custom_provider is not None else ai_custom.find(provider)
        if not item or raw not in item['models']:
            return _UNSUPPORTED
        declared = item.get('reasoning_models', {}).get(raw)
        if declared:
            return 'effort', _efforts(declared)
        host = urlsplit(item['api_url']).hostname
        if host == 'api.openai.com':
            return 'effort', _openai_levels(re.sub(r'-\d{4}-\d\d-\d\d$', '', name), item['protocol'])
        if item['protocol'] == 'responses':
            if host == 'api.deepseek.com' and DEEPSEEK_NAMES.fullmatch(name):
                return 'effort', FULL
            if host == 'maas.qianwenaiapi.com':
                if name in {'qwen4-max', 'qwen4-35b-a3b'}:
                    return 'effort', QWEN4
                if name == 'qwen3.8-2.4t-a95b':
                    return 'effort', QWEN38[1:]
                if name in {'qwen3.8-max', 'qwen3.8-max-0902', 'qwen3.8-flash', 'qwen3.8-27b', 'qwen3.8-omni-flash'}:
                    return 'effort', QWEN38
            return _UNSUPPORTED
        if host in {'api.moonshot.cn', 'api.moonshot.ai', 'api.kimi.ai'}:
            if name in {'kimi-k2.5', 'kimi-k2.6'}:
                return 'kimi', SWITCH
            if name in {'kimi-k3', 'kimi-k3.1-pro'}:
                return 'effort', ('low', 'high', 'max')
        if host == 'api.deepseek.com':
            model = name
        elif host in {'dashscope.aliyuncs.com', 'dashscope-intl.aliyuncs.com', 'maas.qianwenaiapi.com'}:
            provider = 'qianwen'
        elif host in {'api.siliconflow.cn', 'api.siliconflow.com'}:
            model = raw
        else:
            return _UNSUPPORTED
    if DEEPSEEK_NAMES.fullmatch(model):
        return 'thinking', FULL
    if provider == 'qianwen':
        if name != 'qwen3.7-max-2026-05-17':
            name = re.sub(r'-(?:\d{4}-\d\d-\d\d|\d{4})$', '', name)
        return _qwen(name)
    if provider == 'doubao' and re.fullmatch(r'doubao-seed-2[.-][01]-(?:pro|lite|mini|turbo)(?:-\d{6})?', name):
        return 'ark', ('fast', *STANDARD)
    if provider == 'scnet':
        if re.fullmatch(r'qwen3(?:\.[56])?-\d+(?:\.\d+)?b(?:-a\d+b)?', name):
            return 'enable', SWITCH
        if re.fullmatch(r'deepseek-v4(?:-pro|-flash)?(?:-\d{4})?', name):
            return 'enable-effort', ('fast', 'high', 'max')
    # SiliconFlow namespace, including the separately priced Pro/ variants.
    if ':' not in model and '/' in model:
        silicon = model.removeprefix('Pro/')
        if silicon in {'deepseek-ai/DeepSeek-V4', 'deepseek-ai/DeepSeek-V4-Flash', 'zai-org/GLM-5.2'}:
            return 'enable-effort', ('fast', 'high', 'max')
        if (silicon in {'deepseek-ai/DeepSeek-V3.2', 'deepseek-ai/DeepSeek-V3.1', 'deepseek-ai/DeepSeek-V3.1-Terminus'}
                or re.fullmatch(r'Qwen/Qwen3(?:\.[568])?-\d+(?:\.\d+)?B(?:-A\d+B)?', silicon)):
            return 'budget', FULL
    return _UNSUPPORTED


def levels(model, custom_provider=None):
    return _profile(model, custom_provider)[1]


def qianwen_default(model):
    # Reasoning-only snapshots do not accept enable_thinking=false.
    return {} if _profile(model)[0] == 'budget-only' else {'enable_thinking': False}


def supports(model, effort):
    return effort in levels(model)


def output_tokens(model, requested, effort, research_stage=False):
    if not effort or not supports(model, effort) or effort == 'fast':
        return requested
    budgets = RESEARCH_BUDGETS if research_stage else BUDGETS
    # Keep room for the question and evidence on routes with a conservative
    # context envelope. This also bounds the larger continuation/repair request.
    limit = ai_context.model_budget(model)
    return min(max(requested, budgets[effort]), max(limit // 3, limit - 16000))


def validate(model, value, *, requested_model=None):
    value = str(value or '').strip()
    if not value:
        return ''  # Existing callers retain their current behavior.
    if requested_model and ai_config.canonical_model_id(requested_model) != model:
        raise HTTPException(400, '所选模型已不可用，请重新选择模型和思考深度')
    if value != 'fast' and value not in BUDGETS:
        raise HTTPException(422, '无效的思考深度')
    if not supports(model, value):
        raise HTTPException(400, '当前模型不支持该思考档位，请重新选择')
    return value


def apply_effort(payload, model, effort):
    kind, available = _profile(model)
    if effort not in available:
        raise HTTPException(400, '当前模型不支持该思考档位，请重新选择')
    enabled = effort != 'fast'
    payload.pop('thinking', None)  # custom Kimi chat defaults to disabled
    if kind in {'thinking', 'switch', 'kimi'}:
        payload['thinking'] = {'type': 'enabled' if enabled else 'disabled'}
        if kind == 'kimi':
            payload['temperature'] = 1.0 if enabled else 0.6
        if kind == 'thinking' and enabled:
            payload['reasoning_effort'] = effort
    elif kind in {'messages-effort', 'messages-budget'}:
        payload['thinking'] = {'type': 'enabled' if enabled else 'disabled'}
        if enabled and kind == 'messages-budget':
            payload['thinking']['budget_tokens'] = THINKING_BUDGETS[effort]
        elif enabled:
            payload['output_config'] = {'effort': effort}
    elif kind in {'effort', 'ark'}:
        payload['reasoning_effort'] = effort if enabled else ('minimal' if kind == 'ark' else 'none')
    else:
        if kind != 'budget-only':
            payload['enable_thinking'] = enabled
        if not enabled:
            return
        if kind in {'budget', 'budget-only', 'stream-budget'}:
            payload['thinking_budget'] = THINKING_BUDGETS[effort]
            if kind == 'stream-budget':
                payload['stream'] = True
        elif kind == 'enable-effort':
            payload['reasoning_effort'] = effort
