"""EXE에서 배운 테마팩 이미지가 다음 실행에도 남는지 확인."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

os.environ["LIMBUS_OFFLINE"] = "1"
import config
from bot import imgio, ocr, theme
from bot.screen import Screen

PACK = "theme/pack_line2"


def new_screen() -> Screen:
    """창과 화면 캡처 없이 템플릿만 읽은 Screen (프로그램을 새로 켠 상태)."""
    s = Screen.__new__(Screen)
    s.region = dict(left=0, top=0, width=1920, height=1080)
    s._templates, s._tcache, s._elements, s._locs, s._fkey = {}, {}, {}, {}, None
    s._load_templates()
    return s


class LearnedTemplates(unittest.TestCase):
    def setUp(self):
        for name in ("TEMPLATE_DIR", "LEARNED_DIR", "DEBUG_DIR"):   # set_base가 바꾼 값을 테스트 뒤에 되돌림
            self.enterContext(patch.object(config, name, getattr(config, name)))
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.exe, self.bundle = root / "exe", root / "_MEI1" / "templates"
        self.exe.mkdir()
        self.bundle.mkdir(parents=True)
        config.TEMPLATE_DIR = self.bundle
        self.frame = np.random.default_rng(1).integers(0, 255, (1080, 1920, 3), np.uint8)

    def learn(self, s):
        line = ocr.Line("2호선", 900, 660, 120, 30)
        with patch.object(ocr, "read", return_value=[line]) as read, \
                patch.dict(os.environ, {"LIMBUS_OFFLINE": "0"}):
            found = theme._find_pack(s, self.frame, [PACK])
        self.assertIsNotNone(found)
        return read

    def test_exe_only_learned_pack_survives_restart(self):
        config.set_base(self.exe, frozen=True)
        self.assertEqual(config.TEMPLATE_DIR, self.bundle)
        s = new_screen()
        self.assertFalse(s.has_template(PACK))
        self.learn(s).assert_called_once()
        self.assertTrue((self.exe / "learned_templates" / f"{PACK}.png").is_file())
        self.assertFalse(list(self.bundle.rglob("*.png")))

        # 다시 켜면 내장 템플릿은 새 임시 폴더에 풀림
        config.TEMPLATE_DIR = self.bundle.parent.parent / "_MEI2" / "templates"
        config.set_base(self.exe, frozen=True)
        again = new_screen()
        self.assertTrue(again.has_template(PACK))
        self.learn(again).assert_not_called()      # 이미지로 바로 찾음

    def test_bundled_template_wins_over_learned(self):
        config.set_base(self.exe, frozen=True)
        imgio.imwrite_unicode(config.LEARNED_DIR / f"{PACK}.png", np.zeros((9, 9, 3), np.uint8))
        imgio.imwrite_unicode(self.bundle / f"{PACK}.png", np.full((5, 5, 3), 200, np.uint8))
        self.assertEqual(new_screen()._templates[PACK].shape[:2], (5, 5))

    def test_paths_for_zip_and_source(self):
        config.set_base(self.exe, frozen=False)
        self.assertEqual(config.LEARNED_DIR, self.exe / "templates")
        (self.exe / "templates").mkdir()
        (self.exe / "templates" / "elements.json").write_text("{}", encoding="utf-8")
        config.set_base(self.exe, frozen=True)
        self.assertEqual(config.TEMPLATE_DIR, self.exe / "templates")
        self.assertEqual(config.LEARNED_DIR, self.exe / "learned_templates")

    def test_failed_save_is_reported(self):
        config.set_base(self.exe, frozen=True)
        (self.exe / "learned_templates").write_text("폴더 자리를 막은 파일", encoding="utf-8")
        with self.assertLogs("theme", "WARNING") as logs:
            self.learn(new_screen())
        self.assertIn("템플릿 저장 실패", logs.output[0])


if __name__ == "__main__":
    unittest.main()
