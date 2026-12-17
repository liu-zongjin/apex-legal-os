"""Local price rules and separation of estimates from reported charges."""
from datetime import datetime
import unittest
from unittest.mock import patch

from backend import ai_config, ai_pricing


def call(model='deepseek-flash', when='2026-12-17T08:59', **values):
    return dict({'model': model, 'started_at': datetime.fromisoformat(when + ':00+08:00').timestamp(),
                 'prompt_tokens': 1000000, 'cached_prompt_tokens': 250000,
                 'completion_tokens': 100000, 'status': 'reported'}, **values)


class PricingTests(unittest.TestCase):
    def setUp(self):
        cache = patch.object(ai_config, 'catalog_cache', {})
        self.catalog = cache.start()
        self.addCleanup(cache.stop)

    def test_separate_peak_rates_at_request_start_and_cache_discount(self):
        for when, factor in [('2026-12-17T08:59', 1), ('2026-12-17T09:00', 2),
                             ('2026-12-17T12:00', 1), ('2026-12-17T14:00', 2),
                             ('2026-12-17T18:00', 1), ('2026-12-19T10:00', 1),
                             ('2026-10-01T10:00', 1)]:
            with self.subTest(when=when):
                cost = ai_pricing.estimate([call('deepseek-v4-flash', when)])
                self.assertAlmostEqual(cost['amounts']['CNY'], factor * 1.155)
        prices = ai_pricing.estimate([call(), call(when='2026-12-17T14:00'),
                                      call('opencode:deepseek-flash', '2026-10-01T10:00')])
        self.assertAlmostEqual(prices['amounts']['CNY'], 3.465)
        self.assertAlmostEqual(prices['amounts']['USD'], .3465)
        self.assertEqual(prices['list_pricing'], 1)

    def test_threshold_applies_to_each_request_and_catalog_wins(self):
        costs = ai_pricing.estimate([call('qianwen:qwen3.7-plus', prompt_tokens=n, cached_prompt_tokens=0)
                                     for n in (256000, 256001)])
        self.assertAlmostEqual(costs['amounts']['CNY'], .512 + .8 + 1.536006 + 2.4)
        self.catalog['versions'] = {'prices': {'deepseek-flash': {'input': 5, 'cache': 1, 'output': 10}}}
        self.assertEqual(ai_pricing.estimate([call()])['amounts'], {'CNY': 5})
        self.assertAlmostEqual(ai_pricing.estimate([call('doubao:doubao-seed-2-1-pro-260915')])['amounts']['CNY'], 7.8)

    def test_reported_cost_is_authoritative_and_subscription_preserves_list_price(self):
        costs = ai_pricing.estimate([call('opencode:fixture', provider_cost_usd=.01),
                                    call('opencode:fixture', provider_cost_usd=0, billing_source='go-plus',
                                         list_cost_usd=.45)])
        self.assertEqual(costs['amounts'], {'USD': .01})
        self.assertEqual((costs['reported_costs'], costs['subscription'], costs['list_usd']), (2, 1, .45))
        self.assertEqual(costs['list_pricing'], 0)
        byok = ai_pricing.estimate([call('opencode:fixture', provider_cost_usd=.05,
                                          provider_estimated=True, billing_source='byok')])
        self.assertEqual(byok['amounts'], {'USD': .05})
        self.assertEqual(byok['reported_costs'], 0)

    def test_partial_cost_unknown_endpoint_and_unreported_cache(self):
        with patch.object(ai_config, 'DEEPSEEK_API_URL', 'https://api.deepseek.com.invalid/v1/chat/completions'):
            self.assertEqual(ai_pricing.estimate([call()])['amounts'], {})
        partial = call(status='running', images=True)
        del partial['cached_prompt_tokens']
        costs = ai_pricing.estimate([partial, call('custom_fixture:deepseek-flash'), call(status='failed')])
        self.assertEqual(costs['amounts'], {'CNY': 1.4})
        self.assertEqual((costs['unpriced'], costs['failed'], costs['cache_unknown']), (1, 1, 1))
        self.assertEqual((costs['running'], costs['images'], costs['estimated']), (1, 1, 1))
