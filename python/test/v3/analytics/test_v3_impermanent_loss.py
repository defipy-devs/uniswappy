
import sys, os, unittest
from math import sqrt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)).split('/python/')[0])

from python.prod.erc import ERC20
from python.prod.cpt.factory import UniswapFactory
from python.prod.utils.data import UniswapExchangeData
from python.prod.process.swap import Swap
from python.prod.process.join import Join
from python.prod.analytics.risk import UniswapImpLoss

USER = 'user0'

CENTRED = (45000, 47100)     # about 90 to 111, around a price of 100
OFF_CENTRE = (45900, 48000)  # about 98.5 to 121.5
FULL = (-887220, 887220)


def setup_v3_lp(lwr, upr, x = 1000, y = 100000, fee = 3000):
    eth = ERC20("ETH", "0x09")
    dai = ERC20("DAI", "0x111")
    factory = UniswapFactory("ETH pool factory", "0x2")
    lp = factory.deploy(UniswapExchangeData(
        tkn0 = eth, tkn1 = dai, symbol = "LP", address = "0x011",
        version = 'V3', tick_spacing = 60, fee = fee))
    Join().apply(lp, USER, x, y, lwr, upr)
    return lp, eth, dai


def amounts(price, lwr, upr):
    """Token amounts per unit of liquidity (V3 whitepaper 6.29, 6.30)."""
    a, b = 1.0001**(lwr/2), 1.0001**(upr/2)
    s = min(max(sqrt(price), a), b)
    return 1/s - 1/b, s - a


def reference_il(p0, p1, lwr, upr):
    """Position value against holding, from the token amounts."""
    x0, y0 = amounts(p0, lwr, upr)
    x1, y1 = amounts(p1, lwr, upr)
    hold = x0*p1 + y0
    return (x1*p1 + y1 - hold) / hold


class TestV3ImpermanentLoss(unittest.TestCase):

    def helper(self, lwr, upr):
        lp, _, _ = setup_v3_lp(lwr, upr)
        return UniswapImpLoss(lp, 1.0, lwr, upr)

    def test_range_loss_matches_token_amounts(self):
        # In range, and moves that leave the range on either side.
        for lwr, upr in (CENTRED, OFF_CENTRE, FULL):
            il = self.helper(lwr, upr)
            for alpha in (0.5, 0.8, 0.95, 0.99, 1.01, 1.05, 1.3, 2.0):
                self.assertAlmostEqual(
                    il.calc_iloss_range(alpha),
                    reference_il(100, 100*alpha, lwr, upr), places = 8,
                    msg = str((lwr, upr, alpha)))

    def test_known_value_90_to_110(self):
        # Range 90-110 and a 5% fall: about 0.65%, not 41.5%.
        il = self.helper(45000, 47040)
        self.assertAlmostEqual(il.calc_iloss_range(0.95), -0.0066, delta = 2e-4)

    def test_price_range_factor_centred(self):
        il = self.helper(*CENTRED)
        r = il.calc_price_range(*CENTRED)
        self.assertAlmostEqual(r, 1.0001**((CENTRED[1] - CENTRED[0])/2), places = 8)
        for alpha in (0.95, 1.05):
            exact = il.calc_iloss_range(alpha)
            self.assertAlmostEqual(il.calc_iloss(alpha, r) / exact, 1.0, delta = 0.01)

    def test_full_range_equals_v2(self):
        il = self.helper(*FULL)
        for alpha in (0.5, 0.9, 1.1, 3.0):
            self.assertAlmostEqual(il.calc_iloss_range(alpha), il.calc_iloss(alpha), places = 8)

    def test_apply_no_move_is_zero(self):
        for lwr, upr in (CENTRED, OFF_CENTRE, FULL):
            self.assertAlmostEqual(self.helper(lwr, upr).apply(lwr, upr), 0.0, places = 12)

    def test_apply_matches_pool_reserves_after_swap(self):
        # The pool itself is the reference: one position, negligible fee, so
        # its reserves are the position's token amounts.
        for lwr, upr in (CENTRED, OFF_CENTRE):
            lp, eth, dai = setup_v3_lp(lwr, upr, fee = 1)
            il = UniswapImpLoss(lp, 1.0, lwr, upr)
            x0, y0 = lp.get_reserve(eth), lp.get_reserve(dai)
            Swap().apply(lp, dai, USER, 0.3*y0)
            price = lp.get_price(eth)
            hold = x0*price + y0
            pool = lp.get_reserve(eth)*price + lp.get_reserve(dai)
            self.assertLess(il.apply(lwr, upr), -1e-5)
            self.assertAlmostEqual(il.apply(lwr, upr), (pool - hold)/hold, places = 5)

    def test_entry_price_from_deposit(self):
        for lwr, upr in (CENTRED, OFF_CENTRE, FULL):
            il = self.helper(lwr, upr)
            x, y = amounts(100, lwr, upr)
            self.assertAlmostEqual(il.calc_entry_price(7*x, 7*y), 100, places = 6)

    def test_entry_price_one_token_deposit(self):
        lwr, upr = CENTRED
        il = self.helper(lwr, upr)
        self.assertAlmostEqual(il.calc_entry_price(1, 0), 1.0001**lwr, places = 6)
        self.assertAlmostEqual(il.calc_entry_price(0, 1), 1.0001**upr, places = 6)
        with self.assertRaises(ValueError):
            il.calc_entry_price(0, 0)

    def test_position_out_of_range_holds_one_token(self):
        lp, eth, dai = setup_v3_lp(*FULL)
        above = UniswapImpLoss(lp, 1.0, 46500, 47100)
        self.assertGreater(above.x_tkn_init, 0)
        self.assertEqual(above.y_tkn_init, 0)
        below = UniswapImpLoss(lp, 1.0, 45000, 45600)
        self.assertEqual(below.x_tkn_init, 0)
        self.assertGreater(below.y_tkn_init, 0)
        for il, ticks in ((above, (46500, 47100)), (below, (45000, 45600))):
            for alpha in (0.7, 0.95, 1.05, 1.4):
                self.assertAlmostEqual(il.calc_iloss_range(alpha),
                                       reference_il(100, 100*alpha, *ticks), places = 8)

    def test_position_is_not_worth_more_than_the_pool_holds(self):
        lp, *tkns = setup_v3_lp(*CENTRED)
        for share in (0.4, 0.6, 0.9, 0.99):
            il = UniswapImpLoss(lp, share*lp.get_active_liquidity(), *CENTRED)
            for tkn in tkns:
                value, held = il.current_position_value(tkn, *CENTRED), lp.get_reserve(tkn)
                self.assertLessEqual(value, held*(1 + 1e-9), (share, tkn.token_name))
                if(share >= 0.6):
                    self.assertAlmostEqual(value/held, 1, places = 9)

    def test_non_positive_alpha_raises(self):
        with self.assertRaises(ValueError):
            self.helper(*CENTRED).calc_iloss_range(0)


if __name__ == '__main__':
    unittest.main()
