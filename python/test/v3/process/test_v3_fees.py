"""V3 fee totals, fee tiers and fee collection."""

import sys, os, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)).split('/python/')[0])

from python.prod.erc import ERC20
from python.prod.cpt.factory import UniswapFactory
from python.prod.cpt.index import RebaseIndexToken, SettlementLPToken
from python.prod.cpt.quote import LPQuote
from python.prod.utils.data import UniswapExchangeData
from python.prod.process.swap import Swap, WithdrawSwap
from python.prod.process.deposit import SwapDeposit
from python.prod.process.liquidity import RemoveLiquidity
from python.prod.process.join import Join

USER = 'user0'
OTHER = 'user1'
WIDE = (16000, 30000)        # about 5 to 20, around a price of 10
ABOVE = (24000, 27000)       # about 11 to 15
SPACING = {500: 10, 3000: 60, 10000: 200}


def setup_pool(fee = 3000, rng = (16200, 30000)):
    eth, dai = ERC20("ETH", "0x09"), ERC20("DAI", "0x111")
    lp = UniswapFactory("ETH pool factory", "0x2").deploy(UniswapExchangeData(
        tkn0 = eth, tkn1 = dai, symbol = "LP", address = "0x011",
        version = 'V3', tick_spacing = SPACING[fee], fee = fee))
    Join().apply(lp, USER, 1000, 10000, *rng)
    return lp, eth, dai


class TestFeeTotals(unittest.TestCase):

    def test_total_is_the_fee_on_every_swap(self):
        for fee in SPACING:
            lp, eth, dai = setup_pool(fee)
            lp.mint(OTHER, *ABOVE, 5000)       # not in range until the price passes 11
            Swap().apply(lp, eth, USER, 100)
            Swap().apply(lp, dai, USER, 4000)
            Swap().apply(lp, eth, USER, 50)
            self.assertAlmostEqual(lp.collected_fee0, 150*fee/1e6, places = 9)
            self.assertAlmostEqual(lp.collected_fee1, 4000*fee/1e6, places = 9)

    def test_withdrawing_liquidity_keeps_the_total(self):
        rng = (16200, 30000)
        lp, eth, _ = setup_pool()
        Swap().apply(lp, eth, USER, 100)
        RemoveLiquidity().apply(lp, eth, USER, 500, *rng)
        Swap().apply(lp, eth, USER, 1)
        self.assertAlmostEqual(lp.collected_fee0, 101*0.003, places = 9)


class TestFeeTiers(unittest.TestCase):

    def test_quote_matches_swap(self):
        for fee in SPACING:
            for k in (0, 1):
                lp, eth, dai = setup_pool(fee)
                quote = LPQuote().get_amount(lp, (eth, dai)[k], 10, *WIDE)
                self.assertAlmostEqual(quote, Swap().apply(lp, (eth, dai)[k], USER, 10), places = 9)

    def test_single_token_amounts(self):
        rng = (16200, 30000)
        for fee in SPACING:
            for k in (0, 1):
                for process in (SwapDeposit, WithdrawSwap):
                    lp, eth, dai = setup_pool(fee)
                    before = lp.get_reserve(eth), lp.get_reserve(dai)
                    out = process().apply(lp, (eth, dai)[k], USER, 10, *rng)
                    after = lp.get_reserve(eth), lp.get_reserve(dai)
                    self.assertAlmostEqual(out, 10, places = 7, msg = (fee, k))
                    self.assertAlmostEqual(abs(after[k] - before[k]), 10, places = 7)
                    self.assertAlmostEqual(after[1 - k], before[1 - k], places = 7)

    def test_liquidity_and_token_quotes_are_inverse(self):
        for fee in SPACING:
            for rng in ((16200, 30000), ABOVE):
                for k in (0, 1):
                    lp, eth, dai = setup_pool(fee)
                    tkn = (eth, dai)[k]
                    dL = SettlementLPToken().apply(lp, tkn, 10, *rng)
                    self.assertAlmostEqual(RebaseIndexToken().apply(lp, tkn, dL, *rng), 10, places = 8)


class TestCollect(unittest.TestCase):

    RNG = (16200, 30000)

    def test_fees_leave_the_pool(self):
        lp, eth, dai = setup_pool()
        Swap().apply(lp, eth, USER, 100)
        before = lp.get_reserve(eth), lp.get_reserve(dai)
        lp.burn(USER, *self.RNG, 0)             # credits the fees to the position
        (_, _, _, amt0, amt1) = lp.collect(USER, *self.RNG, 1e6, 1e6)
        self.assertAlmostEqual(amt0, 0.3, places = 9)
        self.assertEqual(amt1, 0)
        self.assertAlmostEqual(before[0] - lp.get_reserve(eth), 0.3, places = 9)
        self.assertEqual(lp.get_reserve(dai), before[1])
        self.assertEqual(lp.collect(USER, *self.RNG, 1e6, 1e6)[3:], (0, 0))

    def test_burned_liquidity_leaves_only_once(self):
        lp, eth, dai = setup_pool()
        Swap().apply(lp, eth, USER, 100)
        before = lp.get_reserve(eth), lp.get_reserve(dai)
        (_, _, _, _, out0, out1) = lp.burn(USER, *self.RNG, 1000)
        got = [0, 0]
        for _ in range(20):                      # in parts, then the rest
            part = lp.collect(USER, *self.RNG, 1, 50)[3:]
            got = [got[0] + part[0], got[1] + part[1]]
        rest = lp.collect(USER, *self.RNG, 1e6, 1e6)[3:]
        got = [got[0] + rest[0], got[1] + rest[1]]
        self.assertAlmostEqual(got[0], out0 + 0.3, places = 9)
        self.assertAlmostEqual(got[1], out1, places = 9)
        self.assertAlmostEqual(before[0] - lp.get_reserve(eth), got[0], places = 9)
        self.assertAlmostEqual(before[1] - lp.get_reserve(dai), got[1], places = 9)


if __name__ == '__main__':
    unittest.main()
