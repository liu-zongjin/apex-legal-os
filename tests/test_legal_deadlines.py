import unittest
from datetime import date

from backend.legal_deadlines import civil_judgment_appeal_deadline


class CivilJudgmentAppealDeadlineTests(unittest.TestCase):
    def test_only_the_last_day_needs_to_be_a_workday(self):
        self.assertEqual(
            civil_judgment_appeal_deadline(date(2026, 2, 9)), date(2026, 2, 24)
        )

    def test_last_day_rolls_past_holidays_and_regular_weekends(self):
        for service_date, expected in (
            (date(2025, 1, 13), date(2025, 2, 5)),
            (date(2026, 2, 2), date(2026, 2, 24)),
            (date(2026, 3, 6), date(2026, 3, 23)),
            (date(2026, 12, 17), date(2027, 1, 4)),
        ):
            with self.subTest(service_date=service_date):
                self.assertEqual(civil_judgment_appeal_deadline(service_date), expected)

    def test_makeup_days_count_as_workdays(self):
        for service_date, expected in (
            (date(2024, 2, 2), date(2024, 2, 18)),
            (date(2026, 1, 30), date(2026, 2, 14)),
            (date(2027, 1, 21), date(2027, 2, 14)),
        ):
            with self.subTest(service_date=service_date):
                self.assertEqual(civil_judgment_appeal_deadline(service_date), expected)

    def test_requires_a_known_holiday_schedule(self):
        self.assertIsNone(civil_judgment_appeal_deadline(date(2027, 12, 17)))
