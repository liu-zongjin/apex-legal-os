"""Anonymous direct shares. Exercise parsing without accessing a network or a user database."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from fastapi import HTTPException

from backend.workbuddy_share import shared_article


class WorkBuddyShareTests(unittest.TestCase):
    def share(self, url, title=None, content=None, intent="auto"):
        return shared_article(SimpleNamespace(url=url, title=title, content=content, intent=intent))

    def share_error(self, **kwargs):
        with self.assertRaises(HTTPException) as caught:
            self.share(**kwargs)
        self.assertEqual(caught.exception.status_code, 422)
        return caught.exception.detail

    def test_wechat_share_fetches_article_not_card_or_page_script(self):
        url = "https://mp.weixin.qq.com/s/example"
        title = "刑事涉案财物实务解读"
        text = "本文分析刑事诉讼中涉案财物的认定问题，通过梳理多个裁判案例，讨论如何区分不同来源财产，并分别阐释主要争议和辩护要点。" * 4
        html = (f'<h1 id="activity-name">{title}</h1><div id="js_content"><p>{text}</p>'
                '<script>不保存脚本</script></div><p>不保存推荐</p>')
        with patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("93.184.216.34", 443))]), \
                patch("httpx.AsyncHTTPTransport.handle_async_request", return_value=httpx.Response(200, html=html)) as send:
            result = self.share(url=url, title="卡片截断…")
            request = send.await_args.args[0]
            self.assertEqual(request.url.host, "93.184.216.34")
            self.assertEqual(request.headers["host"], "mp.weixin.qq.com")
            self.assertEqual(request.extensions["sni_hostname"], "mp.weixin.qq.com")
        self.assertEqual(result[0], title)
        self.assertEqual((result[2]["source_type"], result[2]["source_url"]), ("url", url))
        self.assertIn(text, result[1])
        self.assertNotIn("不保存", result[1])

    def test_public_decision_and_law_share_are_not_private_cases(self):
        for index, title in enumerate(["某人民法院民事判决书", "裁判案例评析", "关于劳动争议的司法解释", "中华人民共和国示例法", "合同纠纷裁判规则研究"]):
            url = f"https://example.org/{index}"
            text = f"第{index}篇。" + "第一条 本文为公开发布的测试示例，用于测试正文提取的完整性，不包含任何真实的人名和案件。第二条 其他部分的内容在本次示例中省略。"
            html = f"<html><head><title>{title}</title></head><body><h1>{title}</h1><article><p>{text}</p></article></body></html>"
            page = httpx.Response(200, html=html, request=httpx.Request("GET", url))
            with patch("backend.workbuddy_share._public_page", return_value=page):
                self.assertEqual(self.share(url=url)[0], title)

    def test_large_wechat_shell_is_discarded_and_other_hosts_keep_the_normal_limit(self):
        text = "本文讨论刑事诉讼中涉案财物的认定问题，通过裁判案例说明审查步骤。" * 8
        html = ('<script>' + 'x' * 4_100_000 + '</script><h1>刑事裁判案例分析</h1>'
                f'<div id="js_content"><p><strong><u>实务提示</u></strong></p><p>{text}</p>'
                '<img data-src="https://example.org/public.png"><img src="http://127.0.0.1/private"></div>')
        with patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("93.184.216.34", 443))]), \
                patch("httpx.AsyncHTTPTransport.handle_async_request", return_value=httpx.Response(200, html=html)):
            _, _, source = self.share(url="https://mp.weixin.qq.com/s/example")
            self.assertIn("<strong><u>实务提示</u></strong>", source["web_html"])
            self.assertIn("public.png", source["web_html"])
            self.assertNotIn("127.0.0.1", source["web_html"])
            self.assertLess(len(source["web_html"]), 1000)
            self.assertIn("未取得", self.share_error(url="https://example.org/article"))

    def test_ambiguous_share_waits_for_choice_and_unreadable_share_never_saves(self):
        url = "https://example.org/a"
        title = "刑事辩护实务【一月十六日】"
        text = "课程安排与报名方式如下，请参阅本期培训通知，了解本次活动现场报名流程。" * 3
        for heading, body in [(title, text), ("春日旅行", "参观自然风景和山间小溪，品尝当地美食。" * 5),
                              ("运动会裁判案例分析", "主裁判对场地规则作了说明，请各位参赛选手核对新的比赛规定。" * 3 + "法律声明"),
                              ("民事起诉状范本", "本材料为诉讼文书实务示例，请结合具体情况填写。" * 4)]:
            detail = self.share_error(title=heading, content=body, url=url)
            self.assertIn("AskUserQuestion", detail)
        for body in ("安全验证" + text, "摘要", title):
            self.share_error(url=url, title=title, content=body, intent="explicit")
        with patch("backend.workbuddy_share._public_page", side_effect=httpx.ReadTimeout("fixture")):
            self.assertIn("补发", self.share_error(url=url))
        self.assertEqual(self.share(url=url, title=title, content=text, intent="explicit")[1], text)

    def test_share_rechecks_redirect_and_never_contacts_local_addresses(self):
        redirect = httpx.Response(302, headers={"location": "https://other.example.org/a"})
        with patch("socket.getaddrinfo", side_effect=[[(2, 1, 6, "", (ip, 443))]
                    for ip in ("93.184.216.34", "192.168.1.2")]), \
                patch("httpx.AsyncHTTPTransport.handle_async_request", return_value=redirect) as send:
            for url in ("http://127.0.0.1", "https://user:pass@example.org", "file:///tmp/a",
                        "http://[::1]/", "https://example.org/?access_token=private", "https://example.org"):
                self.assertIn("内网", self.share_error(url=url))
            send.assert_awaited_once()
