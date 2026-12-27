
import sys, os, unittest
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)).split('/python/')[0])

from python.prod.math.risk import MaxDrop


class TestMaxDrop(unittest.TestCase):

    def test_apply_returns_peak_trough_and_drop(self):
        arr = np.array([100, 120, 90, 95, 60, 110])
        pnt1, pnt2, drop = MaxDrop().apply(arr)
        self.assertEqual(pnt1, (1, 120))
        self.assertEqual(pnt2, (4, 60))
        self.assertAlmostEqual(drop, 0.5)

    def test_apply_agrees_with_m_drawdown(self):
        arr = 100 + np.cumsum(np.random.default_rng(1).normal(size = 200))
        self.assertAlmostEqual(MaxDrop().apply(arr)[2], MaxDrop().m_drawdown(arr))


if __name__ == '__main__':
    unittest.main()
