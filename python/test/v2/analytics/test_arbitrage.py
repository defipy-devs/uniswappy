"""Arbitrage brings the pool to the benchmark price, in a limited number of swaps."""

import sys, os, unittest
from unittest.mock import patch
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)).split('/python/')[0])

from python.prod.erc import ERC20
from python.prod.cpt.factory import UniswapFactory
from python.prod.utils.data import UniswapExchangeData
from python.prod.process.join import Join
from python.prod.process.swap import Swap
from python.prod.analytics.simulate import Arbitrage, MarkovState

USER = 'user0'


def setup_arbitrage(version = 'V2'):
    """A pool at a price of 100, and enough held outside of it to move the price up."""
    eth, dai = ERC20("ETH", "0x09"), ERC20("DAI", "0x111")
    lp = UniswapFactory("ETH pool factory", "0x2").deploy(UniswapExchangeData(
        tkn0 = eth, tkn1 = dai, symbol = "LP", address = "0x011",
        version = version, tick_spacing = 60, fee = 3000))
    Join().apply(lp, USER, 1000, 100000, *(() if version == 'V2' else (-887220, 887220)))
    state = MarkovState(stochastic = False)
    for _ in range(5):
        state.next_state(1e6)
    return lp, eth, Arbitrage(lp, state)


class TestArbitrage(unittest.TestCase):

    def check(self, lp, eth, arb, benchmark, amt_in, places):
        above = lp.get_price(eth) > benchmark
        with patch.object(Swap, 'apply', autospec = True, side_effect = Swap.apply) as swap:
            arb.apply(benchmark, USER, amt_in)
        self.assertNotEqual(lp.get_price(eth) > benchmark, above)
        self.assertAlmostEqual(lp.get_price(eth), benchmark, places)
        return swap.call_count

    def test_reaches_the_price(self):
        for version in ('V2', 'V3'):
            for benchmark in (99, 101):
                with self.subTest(version = version, benchmark = benchmark):
                    # About 5 ETH moves the price by 1%
                    steps = self.check(*setup_arbitrage(version), benchmark, 0.5, 1)
                    self.assertAlmostEqual(steps*0.05, 5, delta = 0.2)

    def test_tiny_amount(self):
        # In swaps of 1e-6 ETH this used to take five million of them
        for version in ('V2', 'V3'):
            for benchmark in (99, 101):
                with self.subTest(version = version, benchmark = benchmark):
                    lp, eth, arb = setup_arbitrage(version)
                    arb.MAX_STEPS, arb.GROW_STEPS = 1000, 100
                    self.assertLess(self.check(lp, eth, arb, benchmark, 1e-5, 1), 3000)

    def test_swaps_keep_their_size_at_first(self):
        _, _, arb = setup_arbitrage()
        for steps, amount in ((0, 0.5), (arb.MAX_STEPS - 1, 0.5), (arb.MAX_STEPS, 1),
                              (arb.MAX_STEPS + arb.GROW_STEPS, 2)):
            self.assertEqual(arb.gen_step(5, steps), amount)

    def test_swaps_stay_small_next_to_the_total(self):
        _, _, arb = setup_arbitrage()
        total = arb.MAX_STEPS*arb.gen_step(1, 0)
        for steps in range(arb.MAX_STEPS, arb.MAX_STEPS + 40*arb.GROW_STEPS):
            amount = arb.gen_step(1, steps)
            self.assertLess(amount, 0.002*total)
            total += amount


if __name__ == '__main__':
    unittest.main()
