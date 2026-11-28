import sqlite3
import unittest
from datetime import date, timedelta

from smile2.daily_candidates import cached_series, snapshot


class DailyCandidateTests(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(":memory:")
        self.addCleanup(self.connection.close)
        self.connection.execute(
            "CREATE TABLE daily_prices (code, date, open, high, low, close, volume)"
        )
        self.days = [(date(2026, 10, 1) + timedelta(days=i)).isoformat() for i in range(24)]
        self.connection.executemany(
            "INSERT INTO daily_prices VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(code, day, 100, 105, 97, 101, 100)
             for code in ("000100", "000200") for day in self.days[:-2]]
            + [("000100", self.days[-2], 102, 112, 101, 110, 250),
               ("000100", self.days[-1], 110, 117, 109, 116, 120),
               ("000200", self.days[-1], 100, 103, 98, 102, 100)],
        )

    def test_first_and_second_flower_use_requested_market_session(self):
        first_day, next_day = self.days[-2:]
        names = {"000100": "첫 후보", "000200": "거래 중단 후 재개"}
        first = snapshot(cached_series(self.connection, first_day), names, first_day, self.days[-3])
        second = snapshot(cached_series(self.connection, next_day), names, next_day, first_day)
        self.assertEqual(first["examined"], 1)
        self.assertEqual(second["examined"], 1)
        self.assertEqual(dict(first["groups"])["이일홍 후보"][0][2]["state"], "첫 꽃 후보")
        self.assertEqual(dict(second["groups"])["이일홍 후보"][0][2]["state"], "완성 후보")
        self.assertEqual(second["bars"]["000100"][-1]["day"], next_day)
        self.assertIsNone(second["bars"]["000100"][-1]["value"])
        self.assertNotIn("000200", second["bars"])

    def test_stale_cache_does_not_create_an_empty_today_snapshot(self):
        day = "2026-11-27"
        with self.assertRaisesRegex(ValueError, "No current"):
            snapshot(cached_series(self.connection, day), {}, day, "2026-11-26")


if __name__ == "__main__":
    unittest.main()
