"""Replay timing inputs without screen capture or game input."""
import os
os.environ["LIMBUS_OFFLINE"] = "1"
from collections import Counter
from datetime import datetime
from pathlib import Path
import json
import random
import statistics
from time import perf_counter
from unittest.mock import Mock, patch

import cv2
import numpy as np
import config
from bot import controls, shop, ocr
from bot.screen import bright
from bot.imgio import imread_unicode
from tools.read_diagnostics import load


def shop_time(ready, paid=True, changed=True, paid_ok=True):
    """Exercise the actual refresh loop with virtual time and a delayed display."""
    clock = [0.]
    def sleep(seconds):
        clock[0] += seconds
    before = np.zeros((108, 192, 3), np.uint8)
    after = np.full_like(before, 120)
    s = Mock(scale=0.1)
    s.grab.side_effect = lambda: after if changed and clock[0] >= ready else before
    with (patch.object(shop, "_at"), patch.object(shop.time, "monotonic", lambda: clock[0]),
          patch.object(shop.time, "sleep", sleep), patch("bot.states.is_state", return_value=True),
          patch.object(shop, "cost", side_effect=lambda _, f: 400 if f is after and paid_ok else 500)):
        shop._refresh_display(s, "kw_ok" if paid else "refresh", before, 500)
    return clock[0]


def click_budget(points, width, speed):
    total = 0
    for i, ((x, y), (u, v)) in enumerate(zip(points, points[1:])):
        random.seed(1219000 + i)
        total += sum(t for _, _, t in controls.path(x, y, u, v, width, speed))
    return total


def median_ms(fn, n=7):
    fn()
    samples = []
    for _ in range(n):
        start = perf_counter()
        fn()
        samples.append((perf_counter()-start)*1000)
    return round(statistics.median(samples), 3)


def benchmark():
    path = next(Path("debug/sessions").glob("20261219_*/screens/*ocr_THEME_GIFT_CHOICE.png"))
    frame = imread_unicode(path)
    tile = frame[255:800, 250:1700]
    assert np.array_equal(tile.max(axis=2), bright(tile))
    engine = ocr._Engine()
    try:
        sample = imread_unicode(next(Path("debug/sessions").glob("20261219_*/screens/*stuck_TEAM_SELECT.png")))
        title = cv2.resize(sample[160:215, 320:700], None, fx=1.5, fy=1.5)
        def cold():
            engine._cache.clear()
            return engine.raw(title)
        expected = cold()
        assert expected and engine.raw(title) == expected
        return dict(bright_old=median_ms(lambda: tile.max(axis=2)), bright_new=median_ms(lambda: bright(tile)),
                    ocr_miss=median_ms(cold, 5), ocr_hit=median_ms(lambda: engine.raw(title), 20))
    finally:
        engine.close()


def simulate():
    folder = next(Path("debug/sessions").glob("20261219_113254_*"))
    _, rows = load(folder)
    ends = [i for i, row in enumerate(rows) if row["kind"] == "completed"]
    assert len(ends) == 4
    runs = []
    controls.reset_rhythm()
    for a, b in zip(ends, ends[1:]):
        seconds = (datetime.fromisoformat(rows[b]["at"])-datetime.fromisoformat(rows[a]["at"])).total_seconds()
        states = Counter()
        points = []
        refresh = enter = 0
        for row in rows[a+1:b+1]:
            if row["kind"] == "state":
                states[row["previous"]] += row["previous_seconds"]
            if row["kind"] == "input" and row["action"] == "click":
                points.append((row["x"], row["y"]))
            if row.get("key") == "enter" and row["state"] == "BATTLE_PREP":
                enter += 1
            msg = row.get("message", "")
            refresh += int("무료 일반 새로고침" in msg or "키워드 새로고침(화상) 완료" in msg)
        movement = {}
        for width in (40, 100, 180):
            old = click_budget(points, width, 1)
            new = click_budget(points, width, config.CLICK_MOVE_SPEED)
            movement[width] = round(old-new, 3)
        # Average artificial pause and hesitation. No assumed speedup from combat, OCR or gift retries.
        pause = len(points) * (0.055 + 0.06 * 0.375 - statistics.mean(config.CLICK_PAUSE))
        savings = {}
        for name, width, ready, overlap in (("slow",180,2.1,0.5),("middle",100,1.15,0.25),("fast",40,0.65,0)):
            savings[name] = round((movement[width]+pause)*(1-overlap)
                                  + refresh*max(0, 2-shop_time(ready)-0.05), 2)
        runs.append(dict(seconds=round(seconds,2), clicks=len(points), enter=enter, refresh=refresh,
                         states={k: round(v, 2) for k, v in states.most_common()}, movement=movement, pause=round(pause,2), savings=savings))
    return runs


if __name__ == "__main__":
    results = dict(runs=simulate(), median_ms=benchmark())
    print(json.dumps(results, ensure_ascii=False, indent=2))
