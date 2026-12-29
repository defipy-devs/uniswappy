"""V3 quotes give exactly what the swap then does, without changing the pool."""

import copy, math, sys, os, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)).split('/python/')[0])

from python.prod.erc import ERC20
from python.prod.cpt.factory import UniswapFactory
from python.prod.cpt.quote import LPQuote
from python.prod.utils.data import UniswapExchangeData
from python.prod.utils.tools.v3 import UniV3Helper
from python.prod.process.swap import Swap
from python.prod.process.deposit import SwapDeposit
from python.prod.process.join import Join

USER = 'user0'
OTHER = 'user1'
WIDE = (16020, 30000)           # about 5 to 20, around a price of 10
NARROW = (22800, 23220)         # about 9.8 to 10.2
ABOVE = (25020, 27000)          # about 12.2 to 14.9
Q96 = 2**96


def setup_pool(*extra, base = WIDE):
    eth, dai = ERC20("ETH", "0x09"), ERC20("DAI", "0x111")
    lp = UniswapFactory("ETH pool factory", "0x2").deploy(UniswapExchangeData(
        tkn0 = eth, tkn1 = dai, symbol = "LP", address = "0x011",
        version = 'V3', tick_spacing = 60, fee = 3000))
    Join().apply(lp, USER, 1000, 10000, *base)
    for rng in extra:
        lp.mint(OTHER, *rng, 50000)
    return lp, eth, dai


def state(lp):
    return copy.deepcopy((
        lp.slot0, lp.liquidity, lp.total_supply, lp.ticks, lp.positions, lp.reserve0, lp.reserve1, 
        lp.feeGrowthGlobal0X128, lp.feeGrowthGlobal1X128, lp.collected_fee0, lp.collected_fee1))


class TestQuoteMatchesSwap(unittest.TestCase):

    def check(self, k, amount, *extra, crosses = None, **kwargs):
        lp, *tkns = setup_pool(*extra, **kwargs)
        liquidity = lp.liquidity
        out, sqrtp_next = UniV3Helper().quote(lp, tkns[k], amount)
        self.assertEqual(out, Swap().apply(lp, tkns[k], USER, amount))
        sqrtp = lp.slot0.sqrtPriceX96
        self.assertEqual(sqrtp_next, Q96/sqrtp if k == 0 else sqrtp/Q96)
        if(crosses is not None):
            self.assertEqual(lp.liquidity != liquidity, crosses)

    def test_within_a_tick_range(self):
        # Small trades used to lose digits
        for amount in (1e-16, 1e-12, 1e-6, 0.001, 0.1, 10):
            for k in (0, 1):
                with self.subTest(amount = amount, k = k):
                    self.check(k, amount, NARROW, crosses = False)

    def test_leaving_a_range(self):
        self.check(0, 700, NARROW, crosses = True)
        self.check(1, 7000, NARROW, crosses = True)

    def test_entering_a_range(self):
        self.check(1, 6000, ABOVE, crosses = True)

    def test_across_a_gap_in_the_liquidity(self):
        lp, eth, dai = setup_pool(ABOVE, base = NARROW)
        amount = lp.get_reserve(dai) + 20000
        self.check(1, amount, ABOVE, base = NARROW, crosses = True)

    def test_more_than_the_pool_can_fill(self):
        for k in (0, 1):
            self.check(k, 1e6, NARROW)


class TestQuote(unittest.TestCase):

    def test_quote_leaves_the_pool_unchanged(self):
        for k, amount in ((0, 700), (1, 7000)):
            lp, *tkns = setup_pool(NARROW)
            before = state(lp)
            LPQuote().get_amount(lp, tkns[k], amount)
            self.assertEqual(state(lp), before)

    def test_ticks_are_optional(self):
        lp, eth, _ = setup_pool(NARROW)
        self.assertEqual(LPQuote().get_amount(lp, eth, 700), LPQuote().get_amount(lp, eth, 700, *WIDE))

    def test_bad_input(self):
        lp, eth, _ = setup_pool()
        self.assertEqual(UniV3Helper().quote(lp, eth, 0)[0], 0)
        with self.assertRaises(ValueError):
            UniV3Helper().quote(lp, eth, -1)
        with self.assertRaises(ValueError):
            UniV3Helper().quote(lp, ERC20("USDC", "0x12"), 1)

    def test_single_token_deposit_across_a_tick(self):
        # The portion to swap comes from the quote. If it is wrong, some of what the swap 
        # paid out doesn't fit in the deposit and leaves the pool
        for k, amount in ((0, 3000), (1, 30000)):
            lp, *tkns = setup_pool(NARROW)
            other, before = tkns[1 - k], lp.get_reserve(tkns[1 - k])
            out = SwapDeposit().apply(lp, tkns[k], USER, amount, *WIDE)
            self.assertAlmostEqual(out, amount, places = 7)
            self.assertAlmostEqual(lp.get_reserve(other), before, places = 7)


class TestAmountFromLP(unittest.TestCase):

    """ What a position pays out in one token: both tokens withdrawn, and one
        swapped for the other once. Expected values are worked out by hand from
        the V3 whitepaper (6.29, 6.30, and 6.13 to 6.16 for the swap) """

    def by_hand(self, L, dL, rng, fee):
        s, a, b = math.sqrt(10), 1.0001**(rng[0]/2), 1.0001**(rng[1]/2)
        x, y, rest = dL*(1/s - 1/b), dL*(s - a), L - dL
        sx = 1/(1/s + x*(1 - fee)/rest)         # price root after selling x
        sy = s + y*(1 - fee)/rest               # and after selling y
        return x + rest*(1/s - 1/sy), y + rest*(s - sx)

    def test_charges_the_swap_once(self):
        for f in (0.001, 0.1, 0.3):
            lp, eth, dai = setup_pool()
            L = lp.get_active_liquidity()
            in_eth, in_dai = self.by_hand(L, f*L, WIDE, 0.003)
            for include_fee in (False, True):
                with self.subTest(f = f, include_fee = include_fee):
                    opposing, same = LPQuote(True, include_fee), LPQuote(False, include_fee)
                    for quote, tkn, want in ((opposing, eth, in_dai), (same, dai, in_dai),
                                             (opposing, dai, in_eth), (same, eth, in_eth)):
                        self.assertAlmostEqual(quote.get_amount_from_lp(lp, tkn, f*L, *WIDE)/want, 1, places = 9)

    def test_matches_withdrawing_and_swapping(self):
        lp, eth, dai = setup_pool()
        dL = 0.2*lp.get_active_liquidity()
        quote = LPQuote().get_amount_from_lp(lp, eth, dL, *WIDE)
        *_, x, y = lp.burn(USER, *WIDE, dL)
        self.assertAlmostEqual(quote/(y + Swap().apply(lp, eth, USER, x)), 1, places = 9)

    def test_position_out_of_range(self):
        # All ETH, so quoting ETH involves no swap
        lp, eth, dai = setup_pool(ABOVE)
        held = 1000*(1.0001**(-ABOVE[0]/2) - 1.0001**(-ABOVE[1]/2))
        self.assertAlmostEqual(LPQuote().get_amount_from_lp(lp, dai, 1000, *ABOVE)/held, 1, places = 9)

    def test_nothing_left_to_swap_against(self):
        lp, eth, dai = setup_pool()
        L = lp.get_active_liquidity()
        for dL in (L, 2*L):
            for quote in (LPQuote(True), LPQuote(False)):
                for tkn in (eth, dai):
                    with self.assertRaisesRegex(ValueError, 'nothing to swap against'):
                        quote.get_amount_from_lp(lp, tkn, dL, *WIDE)


if __name__ == '__main__':
    unittest.main()
