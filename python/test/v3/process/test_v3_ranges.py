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


def payout(lp, rng, k, dL):
    """What burning dL and swapping for token k comes to in the reference pool."""
    ref = reference(lp)
    unit = unit_amounts(ref.s, rng)
    ref.positions[rng] -= dL
    return dL*unit[k] + ref.swap(k == 1, dL*unit[1 - k])


class RangeCase(unittest.TestCase):

    def close(self, value, expected, msg = None, rel = 1e-9):
        self.assertAlmostEqual(value, expected, delta = max(abs(expected), 1)*rel, msg = msg)


class TestRemoveLiquidity(RangeCase):

    def test_takes_out_the_requested_amount(self):
        for rng in IN_RANGE:
            for k, amt in ((0, 10), (1, 50)):
                lp, eth, dai = setup_pool(rng)
                s = lp.slot0.sqrtPriceX96/2**96
                before, L = reserves(lp, eth, dai), liquidity(lp, USER, rng)

                out = RemoveLiquidity().apply(lp, (eth, dai)[k], USER, amt, *rng)

                unit = unit_amounts(s, rng)
                dL = amt/unit[k]
                expected = (dL*unit[0], dL*unit[1])
                self.close(expected[k], amt)
                self.close(L - liquidity(lp, USER, rng), dL, rng)
                for i, tkn in enumerate(('ETH', 'DAI')):
                    self.close(out[tkn], expected[i], (rng, tkn))
                    self.close(before[i] - reserves(lp, eth, dai)[i], expected[i], (rng, tkn))

    def test_undoes_add_liquidity(self):
        for rng in IN_RANGE:
            lp, eth, _ = setup_pool(rng)
            added = AddLiquidity().apply(lp, eth, OTHER, 25, *rng)
            removed = RemoveLiquidity().apply(lp, eth, OTHER, 25, *rng)
            self.close(removed['ETH'], added['ETH'], rng)
            self.close(removed['DAI'], added['DAI'], rng)
            self.close(liquidity(lp, OTHER, rng), 0, rng)

    def test_position_the_price_is_outside(self):
        for rng, k, held in ((ABOVE, 0, 500), (BELOW, 1, 5000)):
            lp, eth, dai = setup_pool(WIDE, rng)
            tkn, other = ((eth, dai), (dai, eth))[k]
            active = lp.get_active_liquidity()

            out = RemoveLiquidity().apply(lp, tkn, OTHER, held/5, *rng)
            self.close(out[tkn.token_name], held/5, rng)
            self.assertEqual(out[other.token_name], 0)
            self.assertEqual(lp.get_active_liquidity(), active)

            with self.assertRaisesRegex(ValueError, 'holds no ' + other.token_name):
                RemoveLiquidity().apply(lp, other, OTHER, 1, *rng)

    def test_price_that_has_left_the_range(self):
        # Buying ETH pushes the price above the narrow range, leaving it all DAI
        lp, eth, dai = setup_pool(WIDE)
        AddLiquidity().apply(lp, eth, OTHER, 100, *NARROW)
        L = liquidity(lp, OTHER, NARROW)
        Swap().apply(lp, dai, USER, 8000)
        self.assertGreater(lp.slot0.tick, NARROW[1])
        value = L*(sqrt_price(NARROW[1]) - sqrt_price(NARROW[0]))

        with self.assertRaises(ValueError):
            RemoveLiquidity().apply(lp, eth, OTHER, 1, *NARROW)
        out = RemoveLiquidity().apply(lp, dai, OTHER, value, *NARROW)
        self.close(out['DAI'], value)
        self.assertEqual(out['ETH'], 0)

    def test_more_than_the_position_holds_changes_nothing(self):
        lp, eth, dai = setup_pool(NARROW)
        AddLiquidity().apply(lp, eth, OTHER, 25, *NARROW)
        before = (reserves(lp, eth, dai), lp.total_supply, lp.liquidity, dict(lp.liquidity_providers))
        with self.assertRaisesRegex(ValueError, 'needs liquidity'):
            RemoveLiquidity().apply(lp, eth, OTHER, 25.1, *NARROW)
        with self.assertRaisesRegex(ValueError, 'needs liquidity'):
            RemoveLiquidity().apply(lp, eth, 'nobody', 1, *NARROW)
        self.assertEqual(before, (reserves(lp, eth, dai), lp.total_supply, lp.liquidity,
                                  dict(lp.liquidity_providers)))


class TestSwapDeposit(RangeCase):

    def test_uses_the_whole_input_and_nothing_else(self):
        for rng in IN_RANGE:
            for k, amt in ((0, 10), (1, 100)):
                lp, eth, dai = setup_pool(rng)
                ref, L = reference(lp), liquidity(lp, USER, rng)
                before = reserves(lp, eth, dai)

                deposited = SwapDeposit().apply(lp, (eth, dai)[k], USER, amt, *rng)

                after = reserves(lp, eth, dai)
                self.close(deposited, amt, rng, 1e-8)
                self.close(after[k] - before[k], amt, rng, 1e-8)
                self.close(after[1 - k], before[1 - k], rng, 1e-8)

                # The liquidity added is worth the swap output plus what was left
                dL = liquidity(lp, USER, rng) - L
                s = lp.slot0.sqrtPriceX96/2**96
                unit = unit_amounts(s, rng)
                swapped = amt - dL*unit[k]
                self.close(ref.swap(k == 0, swapped), dL*unit[1 - k], rng, 1e-7)
                self.close(ref.s, s, rng)

    def test_range_the_price_is_outside(self):
        # The range takes only ETH above the price, and only DAI below it
        for rng, k in ((ABOVE, 0), (BELOW, 1)):
            lp, eth, dai = setup_pool(WIDE)
            tkns = (eth, dai)
            price = lp.slot0.sqrtPriceX96
            self.close(SwapDeposit().apply(lp, tkns[k], OTHER, 10, *rng), 10, rng)
            self.assertEqual(lp.slot0.sqrtPriceX96, price)

            ref, L = reference(lp), liquidity(lp, OTHER, rng)
            self.close(SwapDeposit().apply(lp, tkns[1 - k], OTHER, 10, *rng), 10, rng)
            dL = liquidity(lp, OTHER, rng) - L
            self.close(dL*unit_amounts(ref.s, rng)[k], ref.swap(k == 1, 10), rng)


class TestWithdrawSwap(RangeCase):

    def test_withdraws_the_requested_amount(self):
        for rng in IN_RANGE:
            for k, amt in ((0, 10), (1, 50)):
                lp, eth, dai = setup_pool(rng)
                ref, L = reference(lp), liquidity(lp, USER, rng)
                before = reserves(lp, eth, dai)

                out = WithdrawSwap().apply(lp, (eth, dai)[k], USER, amt, *rng)

                after = reserves(lp, eth, dai)
                self.close(out, amt, rng, 1e-8)
                self.close(before[k] - after[k], amt, rng, 1e-8)
                self.close(after[1 - k], before[1 - k], rng, 1e-8)

                dL = L - liquidity(lp, USER, rng)
                unit = unit_amounts(ref.s, rng)
                ref.positions[rng] -= dL
                self.close(dL*unit[k] + ref.swap(k == 1, dL*unit[1 - k]), amt, rng, 1e-8)

    def test_withdraws_the_requested_amount_across_ticks(self):
        # The swap leaves a range that is in use, or enters one that isn't yet. The pool 
        # holds a second position there, so its liquidity changes on the way
        for extra in (NARROW, ABOVE, BELOW):
            for k, amt in ((0, 800), (1, 8000)):
                if (extra, k) in ((ABOVE, 1), (BELOW, 0)):
                    continue        # the swap moves the price away from this range
                lp, eth, dai = setup_pool(WIDE)
                lp.mint(OTHER, *extra, 5000)
                ref, L = reference(lp), liquidity(lp, USER, WIDE)
                active, before = lp.get_active_liquidity(), reserves(lp, eth, dai)

                out = WithdrawSwap().apply(lp, (eth, dai)[k], USER, amt, *WIDE)

                after = reserves(lp, eth, dai)
                self.close(out, amt, (extra, k), 1e-8)
                self.close(before[k] - after[k], amt, (extra, k), 1e-8)
                self.close(after[1 - k], before[1 - k], (extra, k), 1e-8)

                dL = L - liquidity(lp, USER, WIDE)
                self.assertGreater(abs(active - dL - lp.get_active_liquidity()), 1, (extra, k))
                unit = unit_amounts(ref.s, WIDE)
                ref.positions[WIDE] -= dL
                self.close(dL*unit[k] + ref.swap(k == 1, dL*unit[1 - k]), amt, (extra, k), 1e-8)

    def test_after_a_second_deposit(self):
        # As a float, all of the position's liquidity can convert back to more than it holds,
        # which took the pool's liquidity below zero for some of these amounts
        for rng in IN_RANGE:
            for k in (0, 1):
                for added in range(1, 13):
                    lp, eth, dai = setup_pool(rng)
                    AddLiquidity().apply(lp, eth, USER, added, *rng)
                    ref, L = reference(lp), liquidity(lp, USER, rng)
                    out = WithdrawSwap().apply(lp, (eth, dai)[k], USER, 1, *rng)
                    self.close(out, 1, (rng, k, added), 1e-8)

                    dL = L - liquidity(lp, USER, rng)
                    unit = unit_amounts(ref.s, rng)
                    ref.positions[rng] -= dL
                    self.close(dL*unit[k] + ref.swap(k == 1, dL*unit[1 - k]), 1, (rng, k, added), 1e-7)

    def test_position_the_price_is_outside(self):
        for rng, k in ((ABOVE, 0), (BELOW, 1)):
            for want in (0, 1):
                lp, eth, dai = setup_pool(WIDE, rng)
                ref, L = reference(lp), liquidity(lp, OTHER, rng)
                out = WithdrawSwap().apply(lp, (eth, dai)[want], OTHER, 10, *rng)
                self.close(out, 10, (rng, want), 1e-8)
                dL = L - liquidity(lp, OTHER, rng)
                held = dL*unit_amounts(ref.s, rng)[k]
                self.close(held if want == k else ref.swap(k == 0, held), 10, (rng, want), 1e-8)

    def test_returns_what_came_out_when_liquidity_runs_out(self):
        # The range holds about 80 DAI, so 100 can't be had at any price
        lp, eth, dai = setup_pool(NEAR_LOWER)
        before = lp.get_reserve(dai)
        out = WithdrawSwap().apply(lp, dai, USER, 100, *NEAR_LOWER)
        self.assertLess(out, 100)
        self.close(out, before - lp.get_reserve(dai))

    def test_burns_no_more_than_needed_when_liquidity_runs_out(self):
        for rng in (WIDE, NARROW, NEAR_LOWER, NEAR_UPPER):
            for k in (0, 1):
                for times in (1.001, 1.5, 5, 100):
                    lp, eth, dai = setup_pool(rng)
                    held, L = reserves(lp, eth, dai)[k], liquidity(lp, USER, rng)
                    out = WithdrawSwap().apply(lp, (eth, dai)[k], USER, times*held, *rng)
                    self.close(out, held, (rng, k, times), 1e-8)

                    # Burning a little less gets less
                    dL = L - liquidity(lp, USER, rng)
                    lp, _, _ = setup_pool(rng)
                    self.close(payout(lp, rng, k, dL), held, (rng, k, times), 1e-8)
                    self.assertLess(payout(lp, rng, k, 0.999*dL), held*(1 - 1e-6), (rng, k, times))

    def test_position_that_is_too_small(self):
        # The pool has the tokens, but the position isn't worth that much
        for rng in (WIDE, NARROW):
            for k, amt in ((0, 100), (1, 1000)):
                lp, eth, dai = setup_pool(WIDE)
                lp.mint(OTHER, *rng, 200)
                before = (reserves(lp, eth, dai), lp.liquidity, liquidity(lp, OTHER, rng))
                with self.assertRaisesRegex(ValueError, 'liquidity'):
                    WithdrawSwap().apply(lp, (eth, dai)[k], OTHER, amt, *rng)
                self.assertEqual(before, (reserves(lp, eth, dai), lp.liquidity, liquidity(lp, OTHER, rng)))

    def test_nothing_left_to_swap_for(self):
        # A large sale took all the DAI, and left the only position in ETH
        lp, eth, dai = setup_pool(NARROW)
        Swap().apply(lp, eth, USER, 100000)
        L = liquidity(lp, USER, NARROW)
        with self.assertRaises(ValueError):
            WithdrawSwap().apply(lp, dai, USER, 10, *NARROW)
        self.assertEqual(liquidity(lp, USER, NARROW), L)


class TestLargeWithdrawals(RangeCase):

    """Quotes for a large part of the liquidity, where the swap goes past ticks."""

    SHARES = (0.01, 0.3, 0.5, 0.52, 0.6, 0.75, 0.9, 0.99, 0.999999)

    def cases(self):
        for rng in IN_RANGE:
            for extra in (None, WIDE, NARROW, ABOVE, BELOW):
                lp, eth, dai = setup_pool(rng)
                if extra is not None:
                    lp.mint(OTHER, *extra, 5000)
                for k, tkn in enumerate((eth, dai)):
                    yield lp, rng, k, tkn, (rng, extra, k)

    def test_quote_is_what_the_pool_pays(self):
        for lp, rng, k, tkn, case in self.cases():
            for share in self.SHARES:
                dL = share*liquidity(lp, USER, rng)
                quote = LPQuote(False).get_amount_from_lp(lp, tkn, dL, *rng)
                self.close(quote, payout(lp, rng, k, dL), (case, share), 1e-8)
                self.assertLessEqual(quote, lp.get_reserve(tkn)*(1 + 1e-9), (case, share))

    def test_quote_is_what_withdrawing_and_swapping_pays(self):
        for share in (0.3, 0.6, 0.9):
            for lp, rng, k, tkn, case in self.cases():
                if k == 1:
                    continue        # the first withdrawal changed this pool
                dL = share*liquidity(lp, USER, rng)
                quote = LPQuote(False).get_amount_from_lp(lp, tkn, dL, *rng)
                dai = lp.factory.token_from_exchange[lp.name][lp.token1]
                *_, x, y = lp.burn(USER, *rng, dL)
                self.close(quote, x + Swap().apply(lp, dai, USER, y), (case, share), 1e-8)

    def test_liquidity_and_token_quotes_are_inverse(self):
        for lp, rng, k, tkn, case in self.cases():
            for share in self.SHARES:
                dL = share*liquidity(lp, USER, rng)
                amount = LPQuote(False).get_amount_from_lp(lp, tkn, dL, *rng)
                found = LPQuote(False).get_lp_from_amount(lp, tkn, amount, *rng)
                self.close(payout(lp, rng, k, found), amount, (case, share), 1e-8)
                self.assertLessEqual(found, dL*(1 + 1e-6), (case, share))

    def test_more_than_the_pool_holds(self):
        # No liquidity pays this much, or it would take more than there is in the range
        for lp, rng, k, tkn, case in self.cases():
            held = liquidity(lp, USER, rng) + liquidity(lp, OTHER, rng)
            for times in (1.001, 1.5, 10):
                try:
                    found = LPQuote(False).get_lp_from_amount(lp, tkn, times*lp.get_reserve(tkn), *rng)
                    self.assertGreater(found, held, (case, times))
                except ValueError as error:
                    self.assertIn('not enough liquidity', str(error), (case, times))

    def test_position_the_price_is_outside(self):
        # The position is all in one token, and is swapped past the end of the other one
        for rng, k in ((ABOVE, 1), (BELOW, 0)):
            lp, *tkns = setup_pool(NARROW, rng)
            lp.mint(USER, *WIDE, 1000)
            tkn, held = tkns[k], liquidity(lp, OTHER, rng)
            for share in self.SHARES:
                quote = LPQuote(False).get_amount_from_lp(lp, tkn, share*held, *rng)
                self.close(quote, payout(lp, rng, k, share*held), (rng, share), 1e-8)
                found = LPQuote(False).get_lp_from_amount(lp, tkn, quote, *rng)
                self.close(payout(lp, rng, k, found), quote, (rng, share), 1e-8)
            with self.assertRaisesRegex(ValueError, 'not enough liquidity'):
                LPQuote(False).get_lp_from_amount(lp, tkn, 1.001*lp.get_reserve(tkn), *rng)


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

    def test_liquidity_and_token_quotes_are_inverse(self):
        for extra in (ABOVE, BELOW):
            for rng in (WIDE, extra):
                for k in (0, 1):
                    lp, eth, dai = setup_pool(WIDE, extra)
                    tkn = (eth, dai)[k]
                    dL = SettlementLPToken().apply(lp, tkn, 10, *rng)
                    self.close(RebaseIndexToken().apply(lp, tkn, dL, *rng), 10, (extra, rng, k), 1e-8)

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
