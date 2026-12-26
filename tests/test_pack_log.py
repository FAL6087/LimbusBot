"""테마팩별 시간 파일."""
import os
os.environ["LIMBUS_OFFLINE"] = "1"
import csv
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import config
from bot import codes, ocr, pack_log, profiles, runner, theme
from bot.pack_log import Choice, PackLog
from bot.states import State


class PackTimes(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())) / "debug"
        self.enterContext(patch.object(config, "DEBUG_DIR", self.root))
        profiles.use("normal")

    def rows(self, name=pack_log.TIMES):
        with (self.root / name).open(encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))

    def times(self):
        return [tuple(r[k] for k in ("층", "팩", "층 시간(초)", "전투 시간(초)", "전투 횟수", "마지막 전투(초)", "결과", "복구 횟수"))
                for r in self.rows()]

    def test_floor_and_battle_times(self):
        book = PackLog()
        book.begin(Choice("초라한 질투", "초라한 질孼", "normal", -67.8, ("초라한 질孼", "현호")), 4, 2, 1000)
        for stage, now in (("지도", 1010), ("전투", 1020), ("보상", 1080), ("지도", 1090),
                           ("전투", 1100), ("이벤트", 1130), ("전투", 1150), ("보상", 1200)):   # 전투 도중 이벤트 창
            book.stage(stage, now)
        book.begin(Choice("", "7凸위罸", "normal", 0, ()), 5, 2, 1210)
        book.stage("전투", 1220)
        book.recovery()
        book.shift(100)                                             # 일시정지
        book.result_seen(1400)
        book.stage("정산", 1401)
        book.close(pack_log.DONE, 1450)
        self.assertEqual(self.times(), [("4", "초라한 질투", "210", "160", "2", "100", "완료", "0"),
                                        ("5", "", "90", "80", "1", "80", "완료", "1")])
        self.assertEqual(self.rows()[0]["화면에 나온 팩"], "초라한 질孼 / 현호")
        self.assertEqual([r["팩"] for r in self.rows(pack_log.SUMMARY)], ["초라한 질투"])     # 복구가 있던 층은 뺀다

    def test_summary(self):
        book = PackLog()
        for i, (name, seconds, result) in enumerate((("느린 팩", 600, "완료"), ("빠른 팩", 300, "완료"), ("빠른 팩", 400, "완료"),
                                                     ("빠른 팩", 5, "중단"))):
            book.begin(Choice(name, name, "normal"), 4, 1, 1000 * i)
            book.close(result, 1000 * i + seconds)
        self.assertEqual([(r["팩"], r["횟수"], r["층 시간 중앙값(초)"], r["같은 층 중앙값과 차이(초)"])
                          for r in self.rows(pack_log.SUMMARY)], [("빠른 팩", "2", "350", "-50"), ("느린 팩", "1", "600", "200")])

    def test_open_file_is_written_later(self):
        book = PackLog()
        with patch.object(pack_log, "append", side_effect=PermissionError("엑셀")), patch.object(codes, "report") as report:
            book.begin(Choice("가", "가", "normal"), 1, 1, 0)
            book.close("완료", 10)
            report.assert_called_once()
        book.begin(Choice("나", "나", "normal"), 2, 1, 10)
        book.close("완료", 30)
        self.assertEqual([r["팩"] for r in self.rows()], ["가", "나"])

    def test_broken_file_does_not_stop_the_macro(self):
        self.root.mkdir()
        (self.root / pack_log.TIMES).write_text("다른,머리글\n1,2\n", encoding="utf-8-sig")
        book = PackLog()
        with patch.object(codes, "report") as report:
            book.begin(Choice("가", "가", "normal"), 1, 1, 0)
            book.close("완료", 10)
        self.assertEqual(report.call_args.args[0], "SYS-204")

    def test_runner_writes_each_floor(self):
        r = runner.Runner.__new__(runner.Runner)
        r.reset_state()
        r.screen = Mock()
        clock = self.enterContext(patch.object(runner.time, "time"))
        self.enterContext(patch.object(theme, "run", theme.RunState()))
        self.enterContext(patch.object(runner.controls, "refresh_rhythm"))
        self.enterContext(patch.object(config, "MAX_RUNS", 0))

        def pick(floor, now):
            clock.return_value = now
            theme.run.floor, theme.run.choice = floor + 1, Choice(f"{floor}층 팩", "", "normal")
            r._track_floor()
        clock.return_value = 0
        r._transition(State.STAR_BLESSING, State.POPUP_STAR_CONFIRM)
        theme.run.floor = 1
        r._track_floor()
        for floor in range(1, 6):
            pick(floor, floor * 100)
        for state, now in ((State.RUN_COMPLETE, 650), (State.LOBBY, 700)):
            clock.return_value = now
            r._transition(State.BATTLE_RUNNING, state)
        self.assertEqual([(v["층"], v["층 시간(초)"], v["결과"]) for v in self.rows()],
                         [("1", "100", "완료"), ("2", "100", "완료"), ("3", "100", "완료"), ("4", "100", "완료"), ("5", "150", "완료")])
        theme.run.floor, theme.run.choice = 4, None                  # 판 중간에 켠 층은 남기지 않는다
        r._track_floor()
        self.assertIsNone(r.pack_log.now)
        pick(4, 900)
        clock.return_value = 950
        r.running, r._loop = True, Mock()
        with patch.object(runner.memory, "restore"), patch.object(runner.controls, "idle"), \
                patch.object(runner.diagnostics, "watch_game"):
            r.loop()
        self.assertEqual((self.rows()[-1]["층 시간(초)"], self.rows()[-1]["결과"]), ("50", "중단"))

    def test_choice_comes_from_the_pack_screen(self):
        s = Mock(scale=1.0, region=dict(left=0, top=0, width=1920, height=1080))
        lines = [ocr.Line("박스4 어즈害의 시련", 220, 665, 160, 30), ocr.Line("역어치운 탐식", 490, 665, 160, 30)]
        with patch.object(theme, "run", theme.RunState()), patch.object(theme, "_fresh_frame"), \
                patch.object(theme, "detect_floor", return_value=4), patch.object(theme.controls, "drag"), \
                patch.object(theme, "current_difficulty", return_value="normal"), \
                patch.object(theme, "_theme_gone", return_value=True), patch.object(theme.diagnostics, "evidence"), \
                patch.object(ocr, "read", return_value=lines):
            theme.on_theme_pack(s)
            self.assertEqual((theme.run.choice.name, theme.run.choice.read), ("먹어치운 탐식", "역어치운 탐식"))
            self.assertEqual(theme.run.choice.options, ("박스4 어즈害의 시련", "역어치운 탐식"))


if __name__ == "__main__":
    unittest.main()
