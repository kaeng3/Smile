import sqlite3
import unittest
from datetime import date, timedelta

from smile2.daily_candidates import box_volume_priority, cached_series, snapshot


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

    def test_only_first_flower_is_published_for_requested_market_session(self):
        first_day, next_day = self.days[-2:]
        names = {"000100": "첫 후보", "000200": "거래 중단 후 재개"}
        first = snapshot(cached_series(self.connection, first_day), names, first_day, self.days[-3])
        second = snapshot(cached_series(self.connection, next_day), names, next_day, first_day)
        self.assertEqual(first["examined"], 1)
        self.assertEqual(second["examined"], 1)
        self.assertEqual(dict(first["groups"])["이일홍 후보"][0][2]["state"], "첫 꽃 후보")
        self.assertEqual(dict(second["groups"])["이일홍 후보"], [])
        self.assertNotIn("000100", second["bars"])
        self.assertEqual(first["bars"]["000100"][-1]["day"], first_day)
        self.assertIsNone(first["bars"]["000100"][-1]["value"])
        self.assertNotIn("000200", second["bars"])

    def test_box_volume_uses_prior_median_and_excludes_breakout(self):
        rows = [{"day": day, "open": 100, "close": 101, "volume": volume}
                for day, volume in zip(self.days[:10], [100, 100, 600, 100, 100, 100, 400, 80, 90, 5000])]
        box = {"start": self.days[5], "end": self.days[8], "lower": 99, "upper": 102}
        self.assertEqual(box_volume_priority(rows, box),
                         {"ratio": 4.0, "day": self.days[6], "baseline_sessions": 5})
        self.assertIsNone(box_volume_priority(rows[2:], box))

    def test_initial_ticker_order_does_not_override_box_volume_order(self):
        days = [(date(2026, 9, 1) + timedelta(days=i)).isoformat() for i in range(42)]

        def history(peak):
            return [{"day": day, "open": 100 if i < 41 else 102, "low": 98,
                     "high": 113, "close": 101 if i < 41 else 110,
                     "volume": 3000 if i == 41 else peak if i == 30 else 100}
                    for i, day in enumerate(days)]
        result = snapshot([("000100", history(200)), ("000200", history(500))],
                          {}, days[-1], days[-2])
        candidates = dict(result["groups"])["이일홍 후보"]
        self.assertEqual([(code, pattern["box_volume_priority"]["ratio"])
                          for code, _, pattern in candidates], [("000200", 5.0), ("000100", 2.0)])

    def test_stale_cache_does_not_create_an_empty_today_snapshot(self):
        day = "2026-11-27"
        with self.assertRaisesRegex(ValueError, "No current"):
            snapshot(cached_series(self.connection, day), {}, day, "2026-11-26")


if __name__ == "__main__":
    unittest.main()
