import sys, os, math, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)).split('/python/')[0])

from python.prod.erc import ERC20
from python.prod.cpt.factory import UniswapFactory
from python.prod.utils.data import UniswapExchangeData
from python.prod.process.join import Join
from python.prod.analytics.simulate import SolveDeltasRobust

PRICES = (0.0001, 0.1, 5, 100, 2000, 60000)
MOVES = (1e-12, 1e-9, 1e-6, 1e-4, 0.01, 0.1, 1, 9, 999)
FULL_RANGE = (-887220, 887220)


def setup_pool(price, version = UniswapExchangeData.VERSION_V2, x_amt = 1000):
    tkn_x, tkn_y = ERC20("TKNX", "0x09"), ERC20("TKNY", "0x111")
    v3 = version == UniswapExchangeData.VERSION_V3
    args = dict(version = version, tick_spacing = 60, fee = 3000) if v3 else {}
    lp = UniswapFactory("pool factory", "0x2").deploy(UniswapExchangeData(
        tkn0 = tkn_x, tkn1 = tkn_y, symbol = "LP", address = "0x011", **args))
    Join().apply(lp, 'user0', x_amt, x_amt*price, *(FULL_RANGE if v3 else ()))
    return lp, tkn_x


class TestSolveDeltasRobust(unittest.TestCase):

    def check(self, version):
        for price in PRICES:
            lp, tkn_x = setup_pool(price, version)
            solver = SolveDeltasRobust(lp)
            for move in MOVES:
                for factor in (1 + move, 1/(1 + move)):
                    with self.subTest(price = price, factor = factor):
                        target = lp.get_price(tkn_x)*factor
                        dx, dy = solver.calc(target)

                        # price up: x leaves the pool and y comes in
                        sign = 1 if factor > 1 else -1
                        self.assertLess(sign*dx, 0)
                        self.assertGreater(sign*dy, 0)

                        new_price = (solver.y + dy)/(solver.x + dx)
                        self.assertTrue(math.isclose(new_price, target, rel_tol = 1e-9))
                        self.assertTrue(math.isclose(-dy/dx, target, rel_tol = 1e-9))

    def test_v2_moves(self):
        self.check(UniswapExchangeData.VERSION_V2)

    def test_v3_moves(self):
        self.check(UniswapExchangeData.VERSION_V3)

    def test_no_move(self):
        for price in PRICES:
            lp, tkn_x = setup_pool(price)
            self.assertEqual(SolveDeltasRobust(lp).calc(lp.get_price(tkn_x)), (0, 0))

    def test_rejects_an_impossible_price(self):
        lp, _ = setup_pool(100)
        for price in (0, -1, math.nan, math.inf):
            with self.assertRaises(ValueError):
                SolveDeltasRobust(lp).calc(price)

    def test_ignores_the_initial_guess(self):
        lp, _ = setup_pool(100)
        solver = SolveDeltasRobust(lp)
        self.assertEqual(solver.calc(101), solver.calc(101, 0, 1))


if __name__ == '__main__':
    unittest.main()
