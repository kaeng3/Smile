"""Publish dated beta candidates from already-collected daily candles."""
import argparse
from datetime import date, timedelta
from itertools import groupby
import json
from pathlib import Path
import re
import sqlite3

from .calendar import session_window
from .patterns import Rules, bars, scan


# Beta settings for chart review. Turnover is not a selection threshold.
RULES = Rules(body_pct=5, volume_ratio_min=1.2, reduced_volume_max=0.5,
              upper_wick_body_min=1, box_days=20, box_width_max_pct=24,
              box_touch_tolerance_pct=3, box_min_touches=2,
              near_breakout_pct=2, ma5_distance_pct=4)
GROUPS = {
    "이일홍": "이일홍 후보",
    "양봉-윗꼬리양봉-거감음봉": "윗꼬리 양봉 후 거감음봉",
    "양봉-거감음봉": "장대양봉 후 거감음봉",
    "박스 돌파 후 조정·회복": "조정 후 회복",
}


def snapshot(series, names, day, previous):
    groups = {label: [] for label in GROUPS.values()}
    charts = {}
    examined = 0
    for code, records in series:
        if not re.fullmatch(r"[0-9A-Z]{6}", code):
            continue
        history = bars([row for row in records if row["day"] <= day], require_value=False)
        if len(history) < RULES.box_days + 2 or [row["day"] for row in history[-2:]] != [previous, day]:
            continue
        examined += 1
        for pattern in scan(history, RULES, require_value=False):
            label = GROUPS[pattern["strategy"]]
            groups[label].append([code, names.get(code) or code, pattern])
            charts[code] = history[-40:]
    if not examined:
        raise ValueError(f"No current, sufficiently long OHLCV series for {day}")
    return {"day": day, "examined": examined, "groups": list(groups.items()), "bars": charts}


def cached_series(connection, day):
    start = (date.fromisoformat(day) - timedelta(days=120)).isoformat()
    rows = connection.execute("""
        SELECT code, date, open, high, low, close, volume
        FROM daily_prices
        WHERE date BETWEEN ? AND ? AND volume > 0 AND low > 0
          AND low <= MIN(open, close) AND MAX(open, close) <= high AND code IN
          (SELECT code FROM daily_prices WHERE date = ? AND volume > 0)
        ORDER BY code, date
    """, (start, day, day))
    fields = ("day", "open", "high", "low", "close", "volume")
    for code, group in groupby(rows, key=lambda row: row[0]):
        yield code, [dict(zip(fields, row[1:])) for row in group]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--as-of", required=True, type=lambda value: date.fromisoformat(value).isoformat())
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--prices", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    prices = json.loads(args.prices.read_text(encoding="utf-8"))
    names = {code: item.get("name") for code, item in prices.items()}
    if args.output.is_file():
        previous = json.loads(args.output.read_text(encoding="utf-8"))
        if previous["day"] > args.as_of:
            print("Preserved newer candidate snapshot", previous["day"])
            return
    with sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True) as connection:
        previous_day = session_window(date.fromisoformat(args.as_of))["previous"]
        result = snapshot(cached_series(connection, args.as_of), names, args.as_of, previous_day)
    temporary = args.output.with_suffix(".tmp")
    temporary.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    temporary.replace(args.output)
    print("Candidate snapshot", result["day"], "examined", result["examined"], "unique matches", len(result["bars"]))


if __name__ == "__main__":
    main()
