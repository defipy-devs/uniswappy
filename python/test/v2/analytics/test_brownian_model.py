
import sys, os, unittest
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)).split('/python/')[0])

from python.prod.math.model import BrownianModel


class TestBrownianModel(unittest.TestCase):

    def test_random_walk_steps(self):
        w = BrownianModel(100).gen_random_walk(50)
        self.assertEqual(len(w), 50)
        self.assertEqual(w[0], 100)
        np.testing.assert_allclose(np.abs(np.diff(w)), 1/np.sqrt(50))

    def test_normal_walk(self):
        np.random.seed(1)
        w = BrownianModel(100).gen_normal(10000)
        self.assertEqual(len(w), 10000)
        self.assertEqual(w[0], 100)
        self.assertAlmostEqual(np.std(np.diff(w)) * 100, 1.0, delta = 0.05)


if __name__ == '__main__':
    unittest.main()
