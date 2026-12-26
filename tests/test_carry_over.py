"""r12: 다른 작업(PR 2, 4)에서 찾은 문제가 다시 생기지 않는지 확인."""
import os
os.environ["LIMBUS_OFFLINE"] = "1"
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

import numpy as np

import config
from bot import controls, diagnostics, fusion_ui, handlers, imgio, ocr, profiles, runner, situation, theme, watchdog
from bot.screen import Screen
from bot.states import State
from tools import read_diagnostics

PACK = "theme/pack_line2"


def fresh_screen() -> Screen:
    """창과 캡처 없이 템플릿만 읽은 Screen (프로그램을 새로 켠 상태)."""
    s = Screen.__new__(Screen)
    s.region = dict(left=0, top=0, width=1920, height=1080)
    s._templates, s._tcache, s._elements, s._locs, s._fkey = {}, {}, {}, {}, None
    s._load_templates()
    return s


class LearnedImages(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.bundle, self.learned = root / "_MEI" / "templates", root / "exe" / "learned_templates"
        self.bundle.mkdir(parents=True)
        self.enterContext(patch.object(config, "TEMPLATE_DIR", self.bundle))
        self.enterContext(patch.object(config, "LEARNED_DIR", self.learned))
        self.frame = np.random.default_rng(1).integers(0, 255, (1080, 1920, 3), np.uint8)

    def find(self, s):
        with patch.object(ocr, "read", return_value=[ocr.Line("2호선", 900, 660, 120, 30)]) as read, \
                patch.dict(os.environ, LIMBUS_OFFLINE="0"):
            self.assertIsNotNone(theme._find_pack(s, self.frame, [PACK]))
        return read.call_count

    def test_survives_restart_outside_the_bundle(self):
        self.assertEqual(self.find(fresh_screen()), 1)
        self.assertTrue((self.learned / f"{PACK}.png").is_file())
        self.assertFalse(list(self.bundle.rglob("*.png")))
        self.assertEqual(self.find(fresh_screen()), 0)      # 다시 켜면 글자 인식 없이 이미지로 찾음

    def test_bundle_wins_and_source_run_keeps_old_place(self):
        imgio.imwrite_unicode(self.learned / f"{PACK}.png", np.zeros((9, 9, 3), np.uint8))
        imgio.imwrite_unicode(self.bundle / f"{PACK}.png", np.full((5, 5, 3), 200, np.uint8))
        self.assertEqual(fresh_screen()._templates[PACK].shape[:2], (5, 5))
        with patch.object(config, "LEARNED_DIR", None):
            fresh_screen().learn("theme/other", self.frame[:9, :9])
        self.assertTrue((self.bundle / "theme/other.png").is_file())

    def test_blocked_folder_is_reported_once(self):
        s = fresh_screen()
        with patch("bot.screen.imwrite_unicode", return_value=False), self.assertLogs("theme", "WARNING") as logs:
            self.assertEqual(self.find(s), 1)
            self.assertEqual(self.find(s), 0)       # 이번 실행에서는 기억한 이미지로 찾음
        self.assertEqual([r.code for r in logs.records if r.levelname == "WARNING"], ["THM-205"])

    def test_floor_is_learned_only_from_text(self):
        s = fresh_screen()
        with patch.object(theme, "run", theme.RunState()), patch.object(theme, "ocr_floor", return_value=None) as read:
            theme.run.floor = 3
            self.assertEqual(theme.detect_floor(s, self.frame), 3)
            self.assertFalse(s.has_template("theme/floor_3"))       # 기록만으로는 배우지 않음
            read.return_value = 3
            theme.detect_floor(s, self.frame)
            self.assertTrue(s.has_template("theme/floor_3"))


class WeeklyBonus(unittest.TestCase):
    """수령은 되돌릴 수 없다. 창이 밝아지는 중의 화면으로 '꺼짐'이라고 판단하면 안 된다."""
    def setUp(self):
        handlers.reset_session()
        self.addCleanup(handlers.reset_session)
        self.addCleanup(profiles.use, "normal")
        self.now, self.on, self.claimed = 0.0, True, None
        self.enterContext(patch.object(handlers.time, "sleep", self.sleep))
        self.enterContext(patch.object(controls, "click_at", self.click))
        self.enterContext(patch.object(ocr, "read", self.read))
        self.s = Mock(scale=1.0, region={})
        self.s.has_template.return_value = False
        self.s.grab.side_effect = self.grab

    def sleep(self, sec):
        self.now += sec

    def grab(self):
        self.now += 0.02
        level = min(1.0, max(0.0, (self.now - self.start) / self.fade))
        f = np.full((1080, 1920, 3), 15, np.uint8)
        x1, y1, x2, y2 = handlers.WEEKLY_BONUS_SLOTS[0]
        f[y1:y2, x1:x2] = int(15 + ((239 if self.on else 52) - 15) * level)
        return f

    def click(self, region, x, y, *a, delay=0, **k):
        if (x, y) == handlers.END_REWARD_CLAIM[:2]:
            self.claimed = self.on
        else:
            self.on = not self.on
        self.now += delay

    def read(self, frame, box=None, **k):
        return [] if box and box[1] < 700 else [ocr.Line("수령포기", 600, 810, 100, 30)]

    def test_every_fade_speed_and_start(self):
        for mode, want in (("normal", False), ("hard", True)):
            for first in (True, False):
                for fade in (0.01, 0.3, 0.8, 1.5, 3.0):
                    for start in (0.0, 0.1, 0.4, 1.0):
                        with self.subTest(mode=mode, first=first, fade=fade, start=start):
                            profiles.use(mode)
                            handlers.reset_session()
                            self.now, self.start, self.fade = start, 0.0, fade
                            self.on, self.claimed = first, None
                            for _ in range(20):
                                handlers.on_run_complete(self.s)
                                if self.claimed is not None:
                                    break
                            self.assertIs(self.claimed, want)


class Recovery(unittest.TestCase):
    def test_game_window_is_focused_before_escape(self):
        r = runner.Runner.__new__(runner.Runner)
        r.screen, r._state, r.watchdog = Mock(), State.EVENT, Mock(button_allowed=False, esc_allowed=True)
        r.pack_log = Mock()
        r.watchdog.plan.return_value = "ESC"
        alarm = watchdog.Alarm("WCH-201", "이벤트", 150.0, 2)
        with patch.object(controls, "press") as press, patch.object(runner.navigator, "close_dialog", return_value=False), \
                patch.object(runner.time, "sleep"):
            r.screen.attach_mock(press, "press")
            self.assertTrue(r._recover(alarm))
        names = [c[0] for c in r.screen.mock_calls]
        self.assertLess(names.index("focus"), names.index("press"))


class WholeRunBundle(unittest.TestCase):
    def test_zip_keeps_every_event(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(config, "DEBUG_DIR", root))
        diagnostics.start("normal")
        for i in range(1000):
            diagnostics.event("input", n=i)
        diagnostics.finish()
        _, rows = read_diagnostics.load(root / "최근진단.zip")
        self.assertEqual([r["n"] for r in rows if r["kind"] == "input"], list(range(1000)))


class ShortNames(unittest.TestCase):
    def test_saved_result_windows(self):
        """실제 합성 결과 창. r11까지는 모두 빈칸이거나 깨진 글자였다."""
        saved = {"011520": "진혼", "165939": "진혼", "012326": "편광", "050614": "편광",
                 "011756": "불꽃의 편린", "155555": "울화통"}
        files = {Path(f"debug/fusion/{k}_result.png"): v for k, v in saved.items()}
        if not all(p.is_file() for p in files):
            self.skipTest("저장된 합성 결과 화면 없음")
        for path, name in files.items():
            with self.subTest(path=path.name):
                self.assertEqual(fusion_ui.read_result_name(Mock(scale=1.0), imgio.imread_unicode(path)), name)


if __name__ == "__main__":
    unittest.main()
