import unittest
from unittest.mock import Mock,patch
import numpy as np
from bot import frame_watch as fw

class ScreenWatchTest(unittest.TestCase):
    def test_streak(self):
        runner=Mock()
        runner._state.name="MAP"
        w=fw.FrameWatch(runner)
        a=np.zeros((180,320,3),np.uint8)
        b=a.copy()
        b[:5,:5]=255
        with patch.object(fw.diagnostics,"event"), patch.object(fw.diagnostics,"evidence") as save, patch.object(fw.codes,"report") as error:
            for f in (a,b,b,255-a,a[:90]):
                w.sample(f)
            self.assertEqual(error.call_count,2)
            self.assertEqual(save.call_count,2)
            self.assertEqual(w.streak,0)
            self.assertEqual({c.args[0] for c in error.call_args_list},{"WCH-301"})
            self.assertEqual(runner.watchdog.frozen,0)

    def test_measured_boundary(self):
        # 실제 지도 정체의 최댓값은 같은 화면, 정상 진행의 최솟값은 다른 화면으로 봐야 한다.
        a=np.zeros((1000,1000,3),np.uint8)
        stalled=a.copy(); stalled[:5]=54
        moving=a.copy(); moving[:79]=93
        self.assertTrue(fw.compare(a,stalled)[0])
        self.assertFalse(fw.compare(a,moving)[0])
