"""Private WorkBuddy feasibility check. No Stella imports or production message transport."""
from __future__ import annotations

import getpass
import http.client
import json
import re
import sys
import warnings


class ProbeError(ValueError):
    """Only fixed, non-sensitive text may reach the console."""


def _data(status, envelope):
    if status != 200:
        raise ProbeError({
            401: "授权失效",
            403: "无访问权限",
            429: "请求受限",
        }.get(status, "状态请求失败"))
    if (not isinstance(envelope, dict) or type(envelope.get("code")) is not int
            or envelope["code"] != 0 or not isinstance(envelope.get("data"), dict)):
        raise ProbeError("接口响应无效")
    return envelope["data"]


def pc_online(token):
    """The only network operation. Never follow redirects or expose a configurable URL."""
    if not re.fullmatch(r"[A-Za-z0-9._~+/-]{1,8192}=*", token) or len(token) > 8192:
        raise ProbeError("临时访问令牌格式无效")
    client = http.client.HTTPSConnection("www.workbuddy.cn", timeout=8)
    try:
        client.request("GET", "/openapi/v2/localassistant",
                       headers={"Accept": "application/json", "Authorization": "Bearer " + token})
        response = client.getresponse()
        if response.status != 200:
            _data(response.status, None)
        raw = response.read(16385)
        if len(raw) > 16384:
            raise ProbeError("状态响应过大")
        try:
            envelope = json.loads(raw.decode("utf-8"))
        except (ValueError, RecursionError):
            raise ProbeError("状态响应无法解析") from None
        online = _data(response.status, envelope).get("online")
        if type(online) is not bool:
            raise ProbeError("缺少有效的在线状态")
        return online
    except (OSError, http.client.HTTPException):
        raise ProbeError("网络异常，在线状态未知") from None
    finally:
        client.close()


def simulate_delivery(ack, history, *, approved=False):
    """Evaluate synthetic response fixtures only. No transport, polling or approval tool."""
    if not approved:
        return "需用户发送"
    if ack is None:
        return "投递未知，停止重发"
    message_id = _data(200, ack).get("message_id")
    if not isinstance(message_id, str) or not message_id.strip():
        raise ProbeError("缺少消息回执")
    if history is None:
        return "已收消息，等待本机领取"
    # The API returns a stream *after* this cursor, not replies *to* this message.
    messages = _data(200, history).get("messages")
    if not isinstance(messages, list):
        raise ProbeError("消息列表无效")
    seen = {message_id}
    roles = set()
    for row in messages:
        if not isinstance(row, dict) or not isinstance(row.get("message_id"), str) or not row["message_id"]:
            raise ProbeError("消息标识无效")
        key = row["message_id"]
        if key in seen:
            continue
        seen.add(key)
        if row.get("msg_type") != "text":
            return "留在客户端处理，不自动审批"
        if row.get("role") not in ("assistant", "user"):
            raise ProbeError("消息角色无效")
        roles.add(row["role"])
    if "user" in roles:
        return "可能混入其他对话，禁止归案"
    if "assistant" in roles:
        return "缺少任务关联，禁止归案"
    return "等待本机回执"


def offline():
    # A deliberately non-routable identifier. Neither message body nor metadata is trusted.
    sample = {"msg_type": "text", "content": "离线验证 DEMO-A"}
    ack = {"code": 0, "data": {"message_id": "demo-1"}}
    other = {"message_id": "demo-2", "role": "user", "msg_type": "text", "content": ["DEMO-B"]}
    reply = {"message_id": "demo-3", "role": "assistant", "msg_type": "text",
             "content": [sample["content"]], "metadata": {"task_id": "DEMO-A"}}
    question = {"message_id": "demo-4", "role": "assistant", "msg_type": "permission"}
    print("离线模拟，未连接 WorkBuddy，未发送消息。")
    print("发送成功响应 →", simulate_delivery(ack, None, approved=True))
    for label, rows in (("单条回复", [reply]), ("交错对话", [other, reply]), ("审批请求", [question])):
        print(label, "→", simulate_delivery(ack, {"code": 0, "data": {"messages": rows}}, approved=True))
    print("发送超时 →", simulate_delivery(None, None, approved=True))


def main(args):
    if not args:
        offline()
        return 0
    if args != ["--check-pc"] or not sys.stdin.isatty():
        print("无参数离线演示。仅支持在交互终端使用 --check-pc 查询本人 PC 状态。", file=sys.stderr)
        return 2
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            token = getpass.getpass("将向 WorkBuddy 查询一次本人 PC 状态。输入临时访问令牌，留空取消：")
        if not token:
            return 2
        print("本人账号的 PC 助理在线" if pc_online(token) else "本人账号的 PC 助理离线")
        return 0
    except ProbeError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError, OSError, getpass.GetPassWarning):
        print("未完成查询。", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
