"""The launch gate count for a hidden area."""

import unittest
from datetime import date, datetime, timedelta

from scripts.area_weekend_report import weekend_counts


def _ev(day, town, end=None):
    ev = {'_sort_date': datetime(day.year, day.month, day.day, 12).timestamp(), 'town': town}
    if end:
        ev['end_iso'] = end.isoformat()
    return ev


class WeekendCounts(unittest.TestCase):
    def test_counts_fri_to_sun_by_town(self):
        fri = date(2027, 1, 22)
        events = [
            _ev(fri, 'Wayne'), _ev(fri + timedelta(days=1), 'Wayne'),
            _ev(fri + timedelta(days=2), 'Ardmore'),
            _ev(fri + timedelta(days=3), 'Ardmore'),          # Monday: out
            _ev(fri - timedelta(days=10), 'Bryn Mawr',       # a run still open
                end=fri + timedelta(days=5)),
        ]
        self.assertEqual(weekend_counts(events, fri),
                         {'Wayne': 2, 'Ardmore': 1, 'Bryn Mawr': 1})


if __name__ == '__main__':
    unittest.main()
