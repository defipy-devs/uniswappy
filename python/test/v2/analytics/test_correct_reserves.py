import sys, os, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)).split('/python/')[0])

from python.prod.analytics.simulate import CorrectReserves
from python.test.v2.analytics.test_solve_deltas_robust import setup_pool

PRICES = (0.1, 5, 100, 2000, 60000)


class TestCorrectReserves(unittest.TestCase):

    def test_moves_the_price(self):
        for price in PRICES:
            for factor in (1.01, 0.99, 1.5, 0.5, 10, 0.1):
                for x0 in (None, price, 1/price):
                    with self.subTest(price = price, factor = factor, x0 = x0):
                        lp, tkn_x = setup_pool(price)
                        CorrectReserves(lp, x0 = x0).apply(price*factor)
                        self.assertAlmostEqual(lp.get_price(tkn_x)/(price*factor), 1, places = 9)

    def test_leaves_the_pool_alone_at_the_same_price(self):
        for price in PRICES:
            lp, tkn_x = setup_pool(price)
            before = (lp.reserve0, lp.reserve1, lp.total_supply)
            correct = CorrectReserves(lp, x0 = price)
            correct.apply(lp.get_price(tkn_x))
            self.assertEqual((lp.reserve0, lp.reserve1, lp.total_supply), before)
            self.assertEqual((correct.get_swap_dx(), correct.get_swap_dy()), (0, 0))


if __name__ == '__main__':
    unittest.main()
