"""Isolated session, rotation and postmortem checks."""
import json
import logging
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import numpy as np

import config
from bot import diagnostics


class DiagnosticsTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(config, "DEBUG_DIR", self.root))
        self.enterContext(patch.object(config, "DEBUG", True))
        self.addCleanup(diagnostics.finish)

    def test_error_bundle_and_following_normal_session(self):
        diagnostics.start("double_hole")
        diagnostics.event("state", state="SHOP", detector="template", floor=4, runs_done=16)
        diagnostics.event("input", action="click", x=1330, y=817)
        logging.getLogger("shop").warning("가격 인식 실패")
        frame = np.zeros((64, 96, 3), np.uint8)
        for i in range(30):
            diagnostics.evidence(f"case{i}", frame, report=lambda p: p.write_text("분석", encoding="utf-8"))
        try:
            raise RuntimeError("가상 상점 오류")
        except RuntimeError as exc:
            diagnostics.failure(exc, SimpleNamespace(_last_frame=frame))
        self.assertEqual(diagnostics.finish(), "최근오류.zip")
        error = self.root / "최근오류.zip"
        saved = error.read_bytes()
        with ZipFile(error) as z:
            self.assertIsNone(z.testzip())
            summary = json.loads(z.read("summary.json"))
            self.assertEqual(summary["runs_done"], 16)
            self.assertEqual(summary["floor"], 4)
            self.assertEqual(summary["state"], "SHOP")
            self.assertEqual(summary["status"], "error")
            self.assertEqual(summary["counts"]["WARNING"], 1)
            self.assertIn("가상 상점 오류", summary["error"]["traceback"])
            self.assertEqual(sum(n.endswith(".png") for n in z.namelist()), 4)
            self.assertTrue(any(n.endswith("_error.png") for n in z.namelist()))
            self.assertEqual(len(list(self.root.rglob("*.png"))), 24)
            self.assertEqual(len(list(self.root.rglob("*.txt"))), 23)
        diagnostics.start("normal")
        diagnostics.event("stop", stop_reason="max_runs")
        diagnostics.finish()
        self.assertEqual(error.read_bytes(), saved)
        with ZipFile(self.root / "최근진단.zip") as z:
            last = json.loads(z.read("summary.json"))
            self.assertEqual(last["status"], "stopped")
            self.assertEqual(last["stop_reason"], "max_runs")
            self.assertNotEqual(last["session"], summary["session"])
            self.assertNotIn("screens", " ".join(z.namelist()))


    def test_issue_photos_and_exit_flush(self):
        import time
        from bot.frame_watch import FrameWatch
        from unittest.mock import Mock
        runner = Mock()
        frame = np.full((32, 48, 3), 30, np.uint8)
        self.enterContext(patch("bot.frame_watch.mss.mss"))
        self.enterContext(patch.object(FrameWatch, "capture", return_value=frame))
        diagnostics.start("normal")
        diagnostics.watch_game(runner)
        session = diagnostics._current
        deadline = time.monotonic() + 3
        while not session.watch.recent and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertTrue(session.watch.recent)
        logging.getLogger("map").warning("test warning")
        logging.getLogger("shop").error("test error")
        diagnostics.failure(RuntimeError("test fatal"))
        diagnostics.finish()
        with ZipFile(self.root / "최근오류.zip") as bundle:
            events = [name for name in bundle.namelist() if name.endswith("event.json")]
            self.assertEqual(len(events), 3)
            for name in events:
                row = json.loads(bundle.read(name))
                self.assertLess(row["frames"]["before"], 0)
                self.assertGreaterEqual(row["frames"]["after"], 2)
                for key in ("before", "at", "after"):
                    self.assertTrue(bundle.read(row["incident"] + "/" + key + ".jpg"))

    def test_photo_notice_keeps_frames(self):
        from unittest.mock import Mock
        from bot import codes
        root = logging.getLogger()
        self.addCleanup(root.setLevel, root.level)
        root.setLevel(logging.INFO)
        diagnostics.start("normal")
        session = diagnostics._current
        session.watch = Mock()
        codes.report("UPG-101", "코스트 501", photo=True)
        codes.report("MAP-101")
        self.assertEqual([c.args[1]["code"] for c in session.watch.request.call_args_list], ["UPG-101"])
        self.assertEqual(session.counts["WARNING"], 0)

    def test_incident_expiry_and_missing(self):
        from bot.frame_watch import FrameWatch
        from unittest.mock import Mock
        session = Mock(folder=self.root)
        w = FrameWatch(Mock(), session)
        for i in range(61):
            w.request(3*i, {"incident": f"incidents/{i:08d}"})
            w.process(3*i, None)
            w.process(3*i + 2, None)
        self.assertEqual(len(list(self.root.rglob("event.json"))), 60)
        self.assertFalse((self.root / "incidents/00000000").exists())
        event = json.loads((self.root / "incidents/00000060/event.json").read_text("utf8"))
        self.assertIsNone(event["frames"]["before"])

    def test_trace_rotation_and_heartbeat(self):
        diagnostics.start("hard")
        session = diagnostics._current
        session.file.maxBytes = 50000
        for i in range(10000):
            diagnostics.event("input", action="click", x=i, y=100)
        diagnostics.event("heartbeat")
        active = json.loads((self.root / "latest.json").read_text(encoding="utf-8"))
        self.assertEqual(active["status"], "running")
        self.assertEqual(active["last_activity"]["x"], 9999)
        self.assertEqual(active["counts"]["input"], 10000)
        diagnostics.finish()
        self.assertEqual(len(list(session.folder.glob("trace.jsonl*"))), 3)
        with ZipFile(self.root / "최근진단.zip") as z:
            rows = [json.loads(line) for line in z.read("recent.jsonl").splitlines()]
            self.assertEqual(len(rows), 300)
            self.assertEqual(rows[-1]["kind"], "finish")
            self.assertEqual(rows[-2]["kind"], "heartbeat")
            self.assertEqual(rows[-3]["x"], 9999)
            self.assertTrue(all(a["seq"] + 1 == b["seq"] for a,b in zip(rows, rows[1:])))
        self.assertNotIn(session, logging.getLogger().handlers)

    def test_debug_disabled(self):
        with patch.object(config, "DEBUG", False):
            diagnostics.start("hole")
            diagnostics.failure(ValueError("test"), SimpleNamespace(_last_frame=np.zeros((2,2,3), np.uint8)))
            diagnostics.finish()
        self.assertFalse(list(self.root.rglob("*.png")))

    def test_unwritable_root_does_not_stop_runner(self):
        path = self.root / "blocked"
        path.write_text("test")
        with patch.object(config, "DEBUG_DIR", path):
            diagnostics.start("normal")
            diagnostics.event("state", state="SHOP")
            self.assertFalse(diagnostics.active())
            self.assertIsNone(diagnostics.finish())
