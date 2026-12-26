"""Date rules for ordinary domestic civil judgment appeals."""

from __future__ import annotations

from datetime import date, timedelta


# Each State Council notice supplies inclusive MM-DD holiday ranges and makeup workdays.
_HOLIDAY_SCHEDULES = {
    # https://app.www.gov.cn/govdata/gov/202310/25/508678/article.html
    2024: (
        (
            ("01-01", "01-01"), ("02-10", "02-17"), ("04-04", "04-06"),
            ("05-01", "05-05"), ("06-10", "06-10"), ("09-15", "09-17"),
            ("10-01", "10-07"),
        ),
        {"02-04", "02-18", "04-07", "04-28", "05-11", "09-14", "09-29", "10-12"},
    ),
    # https://www.forestry.gov.cn/c/www/szxx/594663.jhtml
    2025: (
        (
            ("01-01", "01-01"), ("01-28", "02-04"), ("04-04", "04-06"),
            ("05-01", "05-05"), ("05-31", "06-02"), ("10-01", "10-08"),
        ),
        {"01-26", "02-08", "04-27", "09-28", "10-11"},
    ),
    # https://www.beijing.gov.cn/cs/gncs/zcwj/202603/t20260327_4568275.html
    2026: (
        (
            ("01-01", "01-03"), ("02-15", "02-23"), ("04-04", "04-06"),
            ("05-01", "05-05"), ("06-19", "06-21"), ("09-25", "09-27"),
            ("10-01", "10-07"),
        ),
        {"01-04", "02-14", "02-28", "05-09", "09-20", "10-10"},
    ),
    # https://www.dxh.gov.cn/ZWGK/zc_zwgk/ZFWJ/TZGG/202611/t20261106_2875104.shtml
    2027: (
        (
            ("01-01", "01-03"), ("02-05", "02-13"), ("04-03", "04-05"),
            ("05-01", "05-05"), ("06-09", "06-09"), ("09-15", "09-15"),
            ("10-01", "10-07"),
        ),
        {"01-31", "02-14", "05-08", "09-26", "10-09"},
    ),
}


def civil_judgment_appeal_deadline(service_date: date, *, ruling: bool = False) -> date | None:
    """Apply the 15-day judgment or 10-day ruling period in Art. 171 and the last-day rule in Art. 85.

    Return None if the calendar cannot confirm a deadline. The service date
    itself is excluded, and holidays inside the period count as calendar days.
    """
    try:
        deadline = service_date + timedelta(days=10 if ruling else 15)
    except OverflowError:
        return None

    while deadline.year in _HOLIDAY_SCHEDULES:
        holidays, makeup_workdays = _HOLIDAY_SCHEDULES[deadline.year]
        month_day = deadline.strftime("%m-%d")
        if month_day in makeup_workdays:
            return deadline
        if deadline.weekday() < 5 and not any(start <= month_day <= end for start, end in holidays):
            return deadline
        deadline += timedelta(days=1)
    return None
