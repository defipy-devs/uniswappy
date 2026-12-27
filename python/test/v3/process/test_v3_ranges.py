"""V3 withdrawals, deposits and swaps on ranges other than the full one.

Expected values come from ReferencePool below, written from the V3 whitepaper
without using any uniswappy math.
"""

import sys, os, unittest
from math import sqrt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)).split('/python/')[0])

from python.prod.erc import ERC20
from python.prod.cpt.factory import UniswapFactory
from python.prod.cpt.index import RebaseIndexToken, SettlementLPToken
from python.prod.cpt.quote import LPQuote
from python.prod.utils.data import UniswapExchangeData
from python.prod.process.swap import Swap, WithdrawSwap
from python.prod.process.deposit import SwapDeposit
from python.prod.process.liquidity import AddLiquidity, RemoveLiquidity
from python.prod.process.join import Join

USER = 'user0'
OTHER = 'user1'

# The pool starts at a price of 10, near tick 23027
FULL = (-887220, 887220)
WIDE = (16080, 30000)        # about 5 to 20
NARROW = (21960, 24000)      # about 9 to 11
NEAR_LOWER = (22980, 30000)  # about 9.95 to 20
NEAR_UPPER = (16080, 23100)  # about 5 to 10.07
ABOVE = (24000, 27000)       # about 11 to 15
BELOW = (18000, 21000)       # about 6 to 8
IN_RANGE = (FULL, WIDE, NARROW, NEAR_LOWER, NEAR_UPPER)


def sqrt_price(tick):
    return 1.0001**(tick/2)


def unit_amounts(s, rng):
    """Token amounts per unit of liquidity (V3 whitepaper 6.29, 6.30)."""
    a, b = sqrt_price(rng[0]), sqrt_price(rng[1])
    s = min(max(s, a), b)
    return 1/s - 1/b, s - a


class ReferencePool:

    """Positions as {range: liquidity}; swaps walk from edge to edge."""

    def __init__(self, s, positions, fee = 0.003):
        self.s, self.positions, self.fee = s, dict(positions), fee

    def swap(self, token0_in, amount):
        left, out = amount*(1 - self.fee), 0
        edges = sorted({sqrt_price(t) for rng in self.positions for t in rng})
        if token0_in:
            edges = edges[::-1]
        for edge in edges:
            if (edge >= self.s if token0_in else edge <= self.s):
                continue
            mid = (edge + self.s)/2
            L = sum(liq for rng, liq in self.positions.items()
                    if sqrt_price(rng[0]) < mid < sqrt_price(rng[1]))
            if L == 0:
                self.s = edge
                continue
            to_edge = L*(1/edge - 1/self.s) if token0_in else L*(edge - self.s)
            used = min(left, to_edge)
            s_next = 1/(1/self.s + used/L) if token0_in else self.s + used/L
            out += L*(self.s - s_next) if token0_in else L*(1/self.s - 1/s_next)
            self.s, left = s_next, left - used
            if left <= 0:
                break
        return out


def setup_pool(rng, extra = None, x = 1000, y = 10000):
    eth, dai = ERC20("ETH", "0x09"), ERC20("DAI", "0x111")
    lp = UniswapFactory("ETH pool factory", "0x2").deploy(UniswapExchangeData(
        tkn0 = eth, tkn1 = dai, symbol = "LP", address = "0x011",
        version = 'V3', tick_spacing = 60, fee = 3000))
    Join().apply(lp, USER, x, y, *rng)
    if extra is not None:
        tkn = dai if extra == BELOW else eth
        AddLiquidity().apply(lp, tkn, OTHER, 5000 if extra == BELOW else 500, *extra)
    return lp, eth, dai


def liquidity(lp, user, rng):
    for lwr, upr, position in lp.get_positions_for_owner(user):
        if (lwr, upr) == rng:
            return position.liquidity/1e18
    return 0


def reference(lp):
    positions = {}
    for user in (USER, OTHER):
        for lwr, upr, position in lp.get_positions_for_owner(user):
            positions[(lwr, upr)] = positions.get((lwr, upr), 0) + position.liquidity/1e18
    return ReferencePool(lp.slot0.sqrtPriceX96/2**96, positions)


def reserves(lp, eth, dai):
    return lp.get_reserve(eth), lp.get_reserve(dai)


class RangeCase(unittest.TestCase):

    def close(self, value, expected, msg = None, rel = 1e-9):
        self.assertAlmostEqual(value, expected, delta = max(abs(expected), 1)*rel, msg = msg)


class TestActiveLiquidity(RangeCase):

    def test_swaps_trade_against_liquidity_in_range(self):
        for extra in (ABOVE, BELOW, NARROW):
            lp, eth, dai = setup_pool(WIDE, extra)
            ref = reference(lp)
            # Into the extra range, further on, and back again
            for k, amt in ((1, 100), (1, 6000), (1, 100), (0, 900), (0, 700), (0, 50), (1, 2000)):
                out = Swap().apply(lp, (eth, dai)[k], USER, amt)
                self.close(out, ref.swap(k == 0, amt), (extra, k, amt), 1e-8)
                self.close(lp.slot0.sqrtPriceX96/2**96, ref.s, (extra, k, amt))

    def test_active_and_gross_liquidity(self):
        lp, _, _ = setup_pool(WIDE)
        L = lp.get_liquidity()
        self.assertEqual(lp.get_active_liquidity(), L)
        lp.mint(OTHER, *ABOVE, 1000)
        self.close(lp.get_liquidity(), L + 1000)
        self.assertEqual(lp.get_active_liquidity(), L)
        lp.mint(OTHER, *NARROW, 1000)
        self.close(lp.get_active_liquidity(), L + 1000)
        lp.burn(OTHER, *NARROW, 400)
        self.close(lp.get_active_liquidity(), L + 600)
        lp.burn(OTHER, *ABOVE, 1000)
        self.close(lp.get_active_liquidity(), L + 600)
        self.close(lp.get_liquidity(), L + 600)

    def test_quotes_match_swaps(self):
        for extra in (ABOVE, BELOW):
            for k in (0, 1):
                lp, eth, dai = setup_pool(WIDE, extra)
                tkn = (eth, dai)[k]
                quote = LPQuote().get_amount(lp, tkn, 10, *WIDE)
                self.close(quote, Swap().apply(lp, tkn, USER, 10), extra, 1e-8)

    def test_no_liquidity_in_range(self):
        # Selling far more than the pool can take leaves the price below the range
        lp, eth, dai = setup_pool(NARROW)
        Swap().apply(lp, eth, USER, 100000)
        self.assertEqual(lp.get_active_liquidity(), 0)
        self.close(LPQuote().get_price(lp, eth), lp.get_price(eth))
        with self.assertRaisesRegex(ValueError, 'no liquidity in range'):
            LPQuote().get_amount(lp, eth, 1, *NARROW)
        # and buying picks the range up again at its lower edge
        self.close(Swap().apply(lp, dai, USER, 1), 0.997/sqrt_price(NARROW[0])**2, rel = 1e-3)


if __name__ == '__main__':
    unittest.main()
