"""테마팩별로 걸린 시간을 일반 로그와 따로 쌓는다.

debug/테마팩별시간.csv   고른 층마다 한 줄. 지우지 않는 한 계속 늘어난다.
debug/테마팩별요약.csv   위 파일로 매번 다시 만드는 매크로·층·팩별 횟수와 중앙값.

층 시간은 팩을 고른 순간부터 다음 팩을 고르거나 결과 화면이 뜰 때까지이고, 일시정지한 시간은 뺀다.
전투 도중 이벤트 창이 떠도 지도로 돌아가기 전까지는 한 전투로 센다.
"""
from __future__ import annotations

import csv
import logging
import os
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from statistics import median

import config
from bot import codes, diagnostics, profiles
from bot.watchdog import BATTLE, MAP

log = logging.getLogger("packs")

TIMES, SUMMARY = "테마팩별시간.csv", "테마팩별요약.csv"
FIELDS = ("시작", "버전", "매크로", "판", "층", "난이도", "팩", "읽은 글자", "층 시간(초)", "전투 시간(초)",
          "전투 횟수", "마지막 전투(초)", "결과", "복구 횟수", "예상 점수", "화면에 나온 팩")
DONE = "완료"


@dataclass(frozen=True)
class Choice:
    """테마팩 화면에서 고른 팩."""
    name: str                       # 표에 있는 이름. 모르면 빈 칸
    read: str
    difficulty: str
    score: float | None = None
    options: tuple[str, ...] = ()


@dataclass
class _Floor:
    choice: Choice
    floor: int
    run: int
    began: float
    at: datetime
    battles: list[float] = field(default_factory=list)
    battle_since: float | None = None
    battle_left: float | None = None    # 지도로 돌아가기 전에 다시 전투면 같은 전투로 잇는다
    recoveries: int = 0
    ended: float | None = None


class PackLog:
    def __init__(self) -> None:
        self.now: _Floor | None = None
        self.waiting: list[dict] = []   # 파일이 열려 있어 아직 못 쓴 줄

    def begin(self, choice: Choice | None, floor: int, run: int, now: float) -> None:
        """새 층을 시작한다. 진행 중이던 층은 완료로 닫는다."""
        self.close(DONE, now)
        if choice is not None:          # 판 중간에 켠 층은 시작 시각과 팩을 몰라 남기지 않는다
            self.now = _Floor(choice, floor, run, now, datetime.fromtimestamp(now))

    def stage(self, stage: str, now: float) -> None:
        f = self.now
        if f is None or f.ended is not None:
            return
        if stage == BATTLE:
            if f.battle_since is None:
                f.battle_since = now
            f.battle_left = None
        elif f.battle_since is not None:
            f.battle_left = f.battle_left or now
            if stage == MAP:
                self._end_battle(f, now)

    @staticmethod
    def _end_battle(f: _Floor, now: float) -> None:
        if f.battle_since is not None:
            f.battles.append((f.battle_left or now) - f.battle_since)
        f.battle_since = f.battle_left = None

    def shift(self, seconds: float) -> None:
        """일시정지한 시간만큼 기준을 뒤로 민다."""
        f = self.now
        if f is None:
            return
        f.began += seconds
        for name in ("battle_since", "battle_left", "ended"):
            if getattr(f, name) is not None:
                setattr(f, name, getattr(f, name) + seconds)

    def recovery(self) -> None:
        if self.now is not None:
            self.now.recoveries += 1

    def result_seen(self, now: float) -> None:
        """결과 화면이 뜬 시각. 정산은 층 시간에 넣지 않는다."""
        if self.now is not None and self.now.ended is None:
            self.now.ended = now

    def still_playing(self) -> None:
        if self.now is not None:
            self.now.ended = None

    def close(self, result: str, now: float) -> None:
        f, self.now = self.now, None
        if f is None:
            return
        end = f.ended or now
        self._end_battle(f, end)
        c = f.choice
        self.waiting.append(dict(zip(FIELDS, (
            f"{f.at:%Y-%m-%d %H:%M:%S}", diagnostics.BUILD, profiles.current().name, f.run, f.floor, c.difficulty,
            c.name, c.read, round(end - f.began), round(sum(f.battles)), len(f.battles),
            round(f.battles[-1]) if f.battles else "", result, f.recoveries,
            "" if c.score is None else round(c.score), " / ".join(c.options)))))
        log.info("테마팩 시간: %d층 '%s' %.0f초 (전투 %d번 %.0f초, %s)", f.floor, c.name or c.read, end - f.began,
                 len(f.battles), sum(f.battles), result)
        self._save()

    def _save(self) -> None:
        root = Path(config.DEBUG_DIR)
        try:
            root.mkdir(parents=True, exist_ok=True)
            append(root / TIMES, self.waiting)
            self.waiting = []
            summarize(root)
        except (OSError, ValueError, KeyError, TypeError, csv.Error) as exc:
            # 엑셀로 열어 두면 쓸 수 없고, 손으로 고친 파일은 못 읽을 수 있다. 매크로는 계속하고 다음 층에서 다시 쓴다.
            codes.report("SYS-204", "%s", exc)


def append(path: Path, rows: list[dict]) -> None:
    new = not path.exists() or not path.stat().st_size
    with path.open("a", encoding="utf-8-sig" if new else "utf-8", newline="") as f:     # 엑셀이 한글을 읽도록 BOM
        writer = csv.DictWriter(f, FIELDS)
        if new:
            writer.writeheader()
        writer.writerows(rows)


def summarize(root: Path) -> None:
    """끝까지 진행했고 복구가 없던 층만으로 요약을 다시 만든다."""
    floors, groups = defaultdict(list), defaultdict(list)
    with (root / TIMES).open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            if row["결과"] != DONE or row["복구 횟수"] not in ("", "0"):
                continue
            key = row["매크로"], row["난이도"], int(row["층"])
            floors[key].append(float(row["층 시간(초)"]))
            groups[(*key, row["팩"] or f"(모름) {row['읽은 글자']}")].append(row)
    out = [("매크로", "난이도", "층", "팩", "횟수", "층 시간 중앙값(초)", "최소", "최대", "같은 층 중앙값과 차이(초)",
            "전투 시간 중앙값(초)", "마지막 전투 중앙값(초)")]
    table = []
    for (*key, name), rows in groups.items():
        times = [float(r["층 시간(초)"]) for r in rows]
        last = [float(r["마지막 전투(초)"]) for r in rows if r["마지막 전투(초)"]]
        table.append((*key, name, len(rows), round(median(times)), round(min(times)), round(max(times)),
                      round(median(times) - median(floors[tuple(key)])),
                      round(median(float(r["전투 시간(초)"]) for r in rows)), round(median(last)) if last else ""))
    out += sorted(table, key=lambda r: (*r[:3], r[8], r[3]))
    tmp = root / f"테마팩별요약.{os.getpid()}.tmp"
    try:
        with tmp.open("w", encoding="utf-8-sig", newline="") as f:
            csv.writer(f).writerows(out)
        tmp.replace(root / SUMMARY)
    finally:
        tmp.unlink(missing_ok=True)
