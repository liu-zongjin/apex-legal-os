import base64
import unittest
from urllib.parse import quote

from backend.authoritative_legal_search import (
    AuthoritativeSearchError,
    authority_name,
    is_authoritative_url,
    parse_search_results,
)


class AuthoritativeLegalSearchTests(unittest.TestCase):
    def test_authority_allow_list(self):
        self.assertTrue(is_authoritative_url("https://www.gov.cn/zhengce/content/1.htm"))
        self.assertTrue(is_authoritative_url("https://www.court.gov.cn/fabu/1.html"))
        self.assertTrue(is_authoritative_url("https://www.shiac.org/Rules/1"))
        self.assertTrue(is_authoritative_url("https://www.gziac.cn/zcgz/7716"))
        self.assertFalse(is_authoritative_url("https://court.gov.cn.example.com/not-official"))
        self.assertFalse(is_authoritative_url("javascript:alert(1)"))
        self.assertFalse(is_authoritative_url("javascript://www.gov.cn/invalid"))
        self.assertFalse(is_authoritative_url("https://example.com@www.gov.cn/file"))
        self.assertFalse(is_authoritative_url("https://[broken"))

    def test_authority_name_prefers_known_institution(self):
        self.assertEqual(authority_name("https://gongbao.court.gov.cn/Details/1"), "最高人民法院公报")
        self.assertEqual(authority_name("https://www.samr.gov.cn/zw/zfxxgk/1.html"), "samr.gov.cn")

    def test_parse_results_filters_and_deduplicates(self):
        page = """
        <ol>
          <li class="b_algo"><h2><a href="https://www.shiac.org/Rules/2024">上海仲裁委员会仲裁规则</a></h2><div class="b_caption"><p>官方发布的现行仲裁规则。</p></div></li>
          <li class="b_algo"><h2><a href="https://www.shiac.org/Rules/2024#top">重复结果</a></h2></li>
          <li class="b_algo"><h2><a href="https://example.com/copy">转载页面</a></h2></li>
          <li class="b_algo"><h2><a href="https://www.court.gov.cn/fabu/1.html">司法文件</a></h2></li>
        </ol>
        """
        rows = parse_search_results(page, 10)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["source"], "上海国际经济贸易仲裁委员会（上海国际仲裁中心）")
        self.assertEqual(rows[0]["snippet"], "官方发布的现行仲裁规则。")
        self.assertEqual(rows[1]["source"], "最高人民法院")

    def test_dynamic_page_only_reuses_download_with_matching_title_and_version(self):
        page = """
        <ol>
          <li class="b_algo"><h2><a href="https://www.shiac.org/pc/SHIAC?moduleCode=arbitrate_rules">上海国际仲裁中心仲裁规则（2024年版）</a></h2></li>
          <li class="b_algo"><h2><a href="https://www.shiac.org/old.pdf">上海国际仲裁中心仲裁规则（2020年版）</a></h2></li>
          <li class="b_algo"><h2><a href="https://www.shiac.org/api/fileOperation/download/rules">上海国际仲裁中心仲裁规则（2024年版）</a></h2></li>
          <li class="b_algo"><h2><a href="https://www.shiac.org/fees">仲裁费用表</a></h2></li>
        </ol>
        """
        rows = parse_search_results(page, 10)
        self.assertEqual(rows[0]["import_url"], rows[2]["url"])
        for row in rows[1:]:
            self.assertEqual(row["import_url"], row["url"])
        self.assertEqual(parse_search_results(page, 1), rows[:1])

    def test_relevance_and_title_cleaning_precede_limit(self):
        page = """
        <ol>
          <li class="b_algo"><h2><a href="https://www.gziac.cn/zcgz">广州仲裁委员会 - gzac.org</a></h2></li>
          <li class="b_algo"><h2><a href="https://www.gziac.cn/a">关于修订《广州仲裁委员会仲裁规则》的说明</a></h2></li>
          <li class="b_algo"><h2><a href="https://www.gziac.cn/rules.doc">广州仲裁委员会仲裁规则</a></h2></li>
          <li class="b_algo"><h2><a href="https://sfj.gz.gov.cn/1"><strong>广州</strong>仲裁委员会仲裁规则（2026年版） 广州市司法局网站</a></h2></li>
        </ol>
        """
        rows = parse_search_results(page, 1, query="《广州仲裁委员会仲裁规则》")
        self.assertEqual([row["title"] for row in rows], ["广州仲裁委员会仲裁规则（2026年版）"])
        self.assertEqual(rows[0]["import_url"], "https://sfj.gz.gov.cn/1")
        self.assertEqual(parse_search_results(page, query="其他法规"), [])

    def test_bing_links_decode_once_and_recheck_final_domain(self):
        url = "https://www.gov.cn/a?file=x%26y"
        def encoded(target):
            return base64.urlsafe_b64encode(target.encode()).decode().rstrip("=")

        links = ["https://www.bing.com/ck/a?u=a1!!!",
                 "/ck/a?u=a1" + encoded("https://www.gov.cn.example.com/not-official"),
                 "https://www.bing.com/ck/a?u=a1" + encoded(url),
                 "https://cn.bing.com/ck/a?url=" + quote(url, safe="")]
        page = "".join(f'<li class="b_algo"><h2><a href="{href}">宪法</a></h2></li>' for href in links)
        self.assertEqual([r["url"] for r in parse_search_results(page, query="宪法")], [url])

    def test_unreadable_search_is_distinct_from_no_results(self):
        self.assertEqual(parse_search_results('<li class="b_no">无结果</li>'), [])
        with self.assertRaises(AuthoritativeSearchError):
            parse_search_results("<html><title>验证</title></html>")


if __name__ == "__main__":
    unittest.main()
