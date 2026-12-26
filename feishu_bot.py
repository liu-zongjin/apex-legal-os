#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
飞书机器人 - 法律操作系统访问
通过飞书机器人发送访问链接
"""

import os
import re

import requests


def send_feishu_card(webhook, message):
    """只向飞书或 Lark 的自定义机器人直接提交，日志不记录凭据和消息。"""
    if not re.fullmatch(r"https://open\.(?:feishu\.cn|larksuite\.com)/open-apis/bot/v2/hook/[\w-]+", webhook):
        print("飞书机器人地址格式不正确，跳过发送")
        return False
    try:
        response = requests.post(webhook, json=message, timeout=10, allow_redirects=False)
        if response.status_code != 200:
            print(f"飞书通知发送失败，HTTP {response.status_code}")
            return False
        result = response.json()
    except (requests.RequestException, ValueError):
        # 请求异常可能包含完整的机器人地址，响应正文也可能回显敏感信息。
        print("飞书通知发送异常，请检查网络和机器人配置")
        return False
    if not isinstance(result, dict) or result.get("code", result.get("StatusCode")) != 0:
        print("飞书未确认发送成功，请检查机器人设置")
        return False
    print("飞书通知已发送")
    return True


def send_access_link():
    """仅在本机配置了群机器人和访问地址后发送链接。"""
    webhook = os.environ.get("FEISHU_WEBHOOK_URL", "").strip()
    access_url = os.environ.get("KB_ACCESS_URL", "").strip()
    if not webhook or not access_url:
        print("未配置 FEISHU_WEBHOOK_URL 或 KB_ACCESS_URL，跳过发送")
        return False

    if not access_url.startswith("https://") or "/open-apis/bot/" in access_url:
        print("请使用知识库的 HTTPS 访问地址，跳过发送")
        return False

    message = {
        "msg_type": "interactive",
        "card": {
            "config": {
                "wide_screen_mode": True
            },
            "header": {
                "title": {
                    "tag": "plain_text",
                    "content": "📚 法律操作系统"
                },
                "template": "blue"
            },
            "elements": [
                {
                    "tag": "div",
                    "text": {
                        "tag": "lark_md",
                        "content": "点击下方按钮访问您的法律操作系统"
                    }
                },
                {
                    "tag": "action",
                    "actions": [
                        {
                            "tag": "button",
                            "text": {
                                "tag": "plain_text",
                                "content": "📖 打开知识库"
                            },
                            "type": "primary",
                            "url": access_url
                        },
                        {
                            "tag": "button",
                            "text": {
                                "tag": "plain_text",
                                "content": "🔄 刷新链接"
                            },
                            "type": "default",
                            "url": access_url
                        }
                    ]
                },
                {
                    "tag": "div",
                    "text": {
                        "tag": "lark_md",
                        "content": f"**访问地址：** {access_url}\n\n💡 提示：请确保本地服务已启动（运行 start.py）"
                    }
                }
            ]
        }
    }

    return send_feishu_card(webhook, message)


if __name__ == "__main__":
    send_access_link()
