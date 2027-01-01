import sys, os, unittest
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)).split('/python/')[0])

from python.prod.erc import ERC20
from python.prod.analytics.simulate import SimpleLPSimulation

START_PRICES = (0.0001, 0.1, 5, 100, 2000, 60000)

# Up, down, flat, small and large steps, relative to the start price
PATH = (1, 1.01, 0.99, 0.99, 1.0001, 1.5, 1.2, 0.6, 0.61, 3, 2.9, 1)


def run_sim(path):
    sim = SimpleLPSimulation()
    sim.init_amts(1000, path[0])
    sim.create_lp(ERC20("TKNX", "0x09"), ERC20("TKNY", "0x111"))
    sim.run(path)
    return sim


class TestSimpleLPSimulation(unittest.TestCase):

    def check(self, path):
        sim = run_sim(path)
        np.testing.assert_allclose(sim.get_tkn_price_sim(), path[1:], rtol = 1e-6)
        np.testing.assert_allclose(
            np.divide(sim.get_y_amt_sim(), sim.get_x_amt_sim()), path[1:], rtol = 1e-6)

    def test_one_step_each_way(self):
        for start in START_PRICES:
            for factor in (1.01, 0.99):
                with self.subTest(start = start, factor = factor):
                    self.check([start, start*factor])

    def test_follows_a_fixed_path(self):
        for start in START_PRICES:
            with self.subTest(start = start):
                self.check([start*step for step in PATH])

    def test_follows_a_random_path(self):
        steps = np.random.default_rng(42).normal(0, 0.05, 200)
        for start in START_PRICES:
            with self.subTest(start = start):
                self.check(start*np.exp(np.cumsum(np.append(0, steps))))


if __name__ == '__main__':
    unittest.main()
