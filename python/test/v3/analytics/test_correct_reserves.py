import sys, os, unittest
from unittest.mock import patch
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)).split('/python/')[0])

from python.prod.erc import ERC20
from python.prod.cpt.factory import UniswapFactory
from python.prod.utils.data import UniswapExchangeData
from python.prod.process.join import Join
from python.prod.analytics.simulate import CorrectReserves

RANGES = ((-887220, 887220), (16080, 30000), (22980, 30000), (16080, 23100))


def setup_pool(rng):
    eth, dai = ERC20("ETH", "0x09"), ERC20("DAI", "0x111")
    lp = UniswapFactory("ETH pool factory", "0x2").deploy(UniswapExchangeData(
        tkn0 = eth, tkn1 = dai, symbol = "LP", address = "0x011",
        version = 'V3', tick_spacing = 60, fee = 3000))
    Join().apply(lp, 'user0', 1000, 10000, *rng)
    return lp, eth


class TestCorrectReserves(unittest.TestCase):

    def test_moves_the_price_on_any_range(self):
        for rng in RANGES:
            for price in (9.97, 10.05):
                lp, eth = setup_pool(rng)
                CorrectReserves(lp, x0 = 1).apply(price, *rng)
                self.assertAlmostEqual(lp.get_price(eth), price, delta = 0.01, msg = str(rng))

    def test_moves_the_price_from_low_and_high_prices(self):
        # V3 keeps swap fees apart from the liquidity, hence the wider tolerance
        rng = RANGES[0]
        for start in (0.1, 5, 100, 2000, 60000):
            for factor in (1, 1.01, 0.99, 1.5, 0.5):
                with self.subTest(start = start, factor = factor):
                    eth, dai = ERC20("ETH", "0x09"), ERC20("DAI", "0x111")
                    lp = UniswapFactory("ETH pool factory", "0x2").deploy(UniswapExchangeData(
                        tkn0 = eth, tkn1 = dai, symbol = "LP", address = "0x011",
                        version = 'V3', tick_spacing = 60, fee = 3000))
                    Join().apply(lp, 'user0', 1000, 1000*start, *rng)
                    target = lp.get_price(eth)*factor
                    CorrectReserves(lp, x0 = start).apply(target, *rng)
                    self.assertAlmostEqual(lp.get_price(eth)/target, 1, delta = 0.001)

    def test_price_beyond_the_liquidity(self):
        lp, eth = setup_pool(RANGES[3])
        with self.assertRaisesRegex(ValueError, "outside the pool's liquidity"):
            CorrectReserves(lp, x0 = 1).apply(12, *RANGES[3])
        self.assertAlmostEqual(lp.get_price(eth), 10)

    def test_gives_up_after_the_retry_limit(self):
        lp, _ = setup_pool(RANGES[0])
        correct = CorrectReserves(lp, x0 = 1)
        calls = []

        def fail(*args):
            calls.append(args)
            if len(calls) > 20:
                raise KeyboardInterrupt    # don't hang if the limit is lost again
            raise RuntimeError

        with patch.object(correct, '_update', fail):
            with self.assertRaisesRegex(AssertionError, 'RESERVE_CORRECTION_FAILURE'):
                correct.apply(10.5, *RANGES[0])
        self.assertEqual(len(calls), 5)


if __name__ == '__main__':
    unittest.main()
