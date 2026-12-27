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


if __name__ == '__main__':
    unittest.main()
