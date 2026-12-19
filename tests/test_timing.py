"""Timing checks with virtual input and time only."""
from unittest import TestCase
from unittest.mock import Mock, patch
import numpy as np
from tools.simulate_timing import shop_time
from bot import ocr, handlers, states


class TimingTest(TestCase):
    def test_refresh_wait(self):
        for tick in range(26):
            ready = tick / 10
            for paid in (False, True):
                elapsed = shop_time(ready, paid)
                self.assertGreaterEqual(elapsed, min(ready, 2))
                self.assertLessEqual(elapsed, 2)
                self.assertEqual(shop_time(ready, paid, changed=False), 2)
                if paid:
                    self.assertEqual(shop_time(ready, paid, paid_ok=False), 2)
        self.assertEqual(shop_time(0.5), 1)

    def test_both_borders_required(self):
        for scale in (1, 0.75, 0.5):
            s = Mock(scale=scale)
            frame = np.zeros((int(1080*scale), int(1920*scale), 3), np.uint8)
            for x in (770,1150):
                frame[int(235*scale):int(850*scale),int(x*scale):int((x+9)*scale)] = (5,155,240)
                self.assertEqual(handlers._gift_card_selected(s, frame, 960), x==1150)

    def test_cache_exact_nonempty_only(self):
        engine = ocr._Engine()
        engine._p = Mock()
        engine._p.poll.return_value = None
        image = np.zeros((16, 16, 3), np.uint8)
        reply = ["0\t0\t2\t2\t확인", "##END##"]
        with (patch.object(ocr, "imwrite_unicode", return_value=True),
              patch.object(engine, "_line", side_effect=reply+["##END##"]+reply)):
            result = engine.raw(image)
            self.assertTrue(result)
            result.clear()
            self.assertTrue(engine.raw(image.copy()))
            image[0,0,0] = 1
            self.assertFalse(engine.raw(image))
            self.assertTrue(engine.raw(image))
            self.assertEqual(engine._p.stdin.write.call_count, 3)

    def test_scan_dedup_and_fallback(self):
        s = Mock()
        s.has_template.return_value = True
        s.has_loc.side_effect = lambda name: name == "map/map_marker"
        s.quick_exists.side_effect = lambda name, frame, **kw: name == "map/map_marker" and not kw.get("fast")
        states.reset_scan_cache()
        self.addCleanup(states.reset_scan_cache)
        self.assertEqual(states.detect_state(s, object()), states.State.MAP)
        names = [c.args[0] for c in s.quick_exists.call_args_list]
        self.assertEqual(names.count("common/loading"), 1)
        self.assertEqual(names.count("battle/running_indicator"), 1)
        self.assertEqual(names.count("map/map_marker"), 2)
