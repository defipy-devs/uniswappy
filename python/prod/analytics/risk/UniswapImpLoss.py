# ─────────────────────────────────────────────────────────────────────────────
# Apache 2.0 License (DeFiPy)
# ─────────────────────────────────────────────────────────────────────────────
# Copyright 2023–2025 Ian Moore
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import math
from decimal import Decimal, getcontext
getcontext().prec = 50
from ...cpt.quote import LPQuote
from ...utils.tools.v3 import TickMath

class UniswapImpLoss:

    """ Impermanent loss of a Uniswap V2 or V3 position, measured from the
        pool price at construction.

        For V3 the loss is worked out from the token amounts of the
        position (whitepaper eqs. 6.29 and 6.30). With s, t the square roots
        of the entry and new price, a, b those of the range edges, and s
        clamped to [a, b], holding beats the position, per unit of liquidity
        and in token1, by

            (t - s)^2 / s                   a <= t <= b
            (s - a) * (1 - t^2 / (a*s))     t < a
            (b - s) * (t^2 / (s*b) - 1)     t > b

        and the held tokens are worth (1/s - 1/b) * t^2 + (s - a). This holds
        for any range, wherever the entry price sits in it, and for moves
        that leave the range.
    """

    def __init__(self, lp, lp_init_amt, lwr_tick = None, upr_tick = None):
        self.lp = lp
        self.lp_init = lp_init_amt
        self.lwr_tick = lwr_tick
        self.upr_tick = upr_tick
        self.sqrtp_init = lp.slot0.sqrtPriceX96 / 2**96 if lp.version == 'V3' else None
        self.x_tkn_init = self._calc_dx(lp_init_amt, upr_tick)
        self.y_tkn_init = self._calc_dy(lp_init_amt, lwr_tick)

    def current_position_value(self, tkn, lwr_tick = None, upr_tick = None):
        """Calculate the current value of the LP position in terms of input token.""" 
        return LPQuote(False).get_amount_from_lp(self.lp, tkn, self.lp_init, lwr_tick, upr_tick)

    def hold_value(self, tkn):
        """Calculate the value if initial tokens were held."""
        tokens = self.lp.factory.token_from_exchange[self.lp.name]
        if(tkn.token_name == self.lp.token0):
            current_price = Decimal(str(self.lp.get_price(tokens[self.lp.token1])))
            val = Decimal(str(self.y_tkn_init)) * current_price + Decimal(str(self.x_tkn_init))
        elif(tkn.token_name == self.lp.token1):   
            current_price = Decimal(str(self.lp.get_price(tokens[self.lp.token0])))
            val = Decimal(str(self.x_tkn_init)) * current_price + Decimal(str(self.y_tkn_init))
        return float(val)

    def get_init_amt(self, tkn):
        if(tkn.token_name == self.lp.token0):
            return self.x_tkn_init
        elif(tkn.token_name == self.lp.token1):  
            return self.y_tkn_init

    def apply(self, lwr_tick = None, upr_tick = None, fees = False):

        if(fees):
            """Calculate returns based current position."""
            tokens = self.lp.factory.token_from_exchange[self.lp.name]
            x_tkn = tokens[self.lp.token0]
            v_hold = self.hold_value(x_tkn)
            v_pos = self.current_position_value(x_tkn, lwr_tick, upr_tick)
            iloss = (v_pos - v_hold)/v_hold
        else:
            """Calculate IL based on price ratio."""
            tokens = self.lp.factory.token_from_exchange[self.lp.name]
            x_tkn = tokens[self.lp.token0]
            if(self.lp.version == 'V2'):
                initial_price = Decimal(str(self.y_tkn_init)) / Decimal(str(self.x_tkn_init))
                current_price = Decimal(str(self.lp.get_price(x_tkn)))
                alpha = float(current_price / initial_price)
                iloss = self.calc_iloss(alpha)
            elif(self.lp.version == 'V3'):
                # The V3 token ratio is not the price unless the range is
                # centred on it, so compare the pool prices directly.
                alpha = (self.lp.slot0.sqrtPriceX96 / 2**96 / self.sqrtp_init)**2
                iloss = self.calc_iloss_range(alpha, lwr_tick, upr_tick)

        return iloss

    def calc_iloss(self, alpha, r = None):

        """ calc_iloss

            Impermanent loss at price ratio alpha. Without r this is the V2
            (full range) loss.

            With r from calc_price_range it is the V3 loss, scaled by
            sqrt(r)/(sqrt(r) - 1). That scale is exact only when the range is
            centred on the entry price (P_a * P_b = P^2) and the new price is
            still inside it. Use calc_iloss_range for any other case.

            Parameters
            ----------
            alpha : float
                New price over entry price.
            r : float, optional
                Range factor from calc_price_range.

            Returns
            -------
            float
                Loss as a fraction of the hold value, <= 0.
        """

        d_alpha = Decimal(str(alpha))
        sqrt_alpha = d_alpha.sqrt()
        iloss = (2 * sqrt_alpha) / (1 + d_alpha) - 1
        if r is None:
            return float(iloss)
        else:
            d_r = Decimal(str(r))
            sqrt_r = d_r.sqrt()
            scale = sqrt_r / (sqrt_r - 1)
            return float(scale * iloss)

    def calc_iloss_range(self, alpha, lwr_tick = None, upr_tick = None, entry_price = None):

        """ calc_iloss_range

            Exact V3 impermanent loss at price ratio alpha, for any range and
            any move, including one that leaves the range.

            Parameters
            ----------
            alpha : float
                New price over entry price. Must be > 0.
            lwr_tick, upr_tick : int, optional
                Position range. Default to the ticks given at construction.
            entry_price : float, optional
                Price of token0 in token1 at entry. Defaults to the pool
                price at construction.

            Returns
            -------
            float
                Loss as a fraction of the hold value, <= 0.
        """

        if alpha <= 0:
            raise ValueError("UniswapImpLoss: alpha must be > 0; got {}".format(alpha))

        a, b = self._sqrt_range(lwr_tick, upr_tick)
        sqrtp_entry = self.sqrtp_init if entry_price is None else math.sqrt(entry_price)
        t = sqrtp_entry * math.sqrt(alpha)
        s = min(max(sqrtp_entry, a), b)

        if t < a:
            loss = (s - a) * (1 - t**2 / (a * s))
        elif t > b:
            loss = (b - s) * (t**2 / (s * b) - 1)
        else:
            loss = (t - s)**2 / s

        hold = (1/s - 1/b) * t**2 + (s - a)
        return -loss / hold

    def calc_entry_price(self, x_amt, y_amt, lwr_tick = None, upr_tick = None):

        """ calc_entry_price

            Price at which a V3 deposit of x_amt token0 and y_amt token1 fits
            the range. A deposit of token1 only gives the upper edge and one
            of token0 only the lower edge; the entry price may have been
            further out, but the loss is the same.

            Parameters
            ----------
            x_amt, y_amt : float
                Amounts deposited, human units. Not both zero.
            lwr_tick, upr_tick : int, optional
                Position range. Default to the ticks given at construction.

            Returns
            -------
            float
                Price of token0 in token1 at entry.
        """

        if x_amt < 0 or y_amt < 0 or x_amt + y_amt == 0:
            raise ValueError(
                "UniswapImpLoss: deposit amounts must be >= 0 and not both "
                "zero; got ({}, {})".format(x_amt, y_amt)
            )

        a, b = self._sqrt_range(lwr_tick, upr_tick)
        if x_amt == 0:
            return b**2

        # y/x = (s - a) / (1/s - 1/b)  =>  s^2 + m*s - y/x = 0
        ratio = y_amt / x_amt
        m = ratio / b - a
        root = math.sqrt(m**2 + 4 * ratio)
        s = 2 * ratio / (m + root) if m > 0 else (root - m) / 2
        return min(max(s, a), b)**2

    def calc_price_range(self, lwr_tick, upr_tick):

        """ calc_price_range

            Range factor r = sqrt(P_b / P_a) for calc_iloss. Each edge of a
            centred range is a factor r away from the price.
        """

        a, b = self._sqrt_range(lwr_tick, upr_tick)
        return b / a

    def _sqrt_range(self, lwr_tick = None, upr_tick = None):
        lwr_tick = self.lwr_tick if lwr_tick is None else lwr_tick
        upr_tick = self.upr_tick if upr_tick is None else upr_tick
        Q96 = 2**96
        return (TickMath.getSqrtRatioAtTick(lwr_tick) / Q96,
                TickMath.getSqrtRatioAtTick(upr_tick) / Q96)

    def _calc_dx(self, dL, upr_tick = None):
        if(self.lp.version == 'V2'):
            return self._calc_univ2_dx(dL)
        elif(self.lp.version == 'V3'): 
            return self._calc_univ3_dx(dL, upr_tick)

    def _calc_dy(self, dL, lwr_tick = None):
        if(self.lp.version == 'V2'):
            return self._calc_univ2_dy(dL)
        elif(self.lp.version == 'V3'): 
            return self._calc_univ3_dy(dL, lwr_tick)
        
    def _calc_univ2_dx(self, dL):
        tokens = self.lp.factory.token_from_exchange[self.lp.name]
        x_tkn = tokens[self.lp.token0]
        x = self.lp.get_reserve(x_tkn)
        L = self.lp.get_liquidity()
        return float(Decimal(str(x)) * Decimal(str(dL)) / Decimal(str(L)))

    def _calc_univ2_dy(self, dL):
        tokens = self.lp.factory.token_from_exchange[self.lp.name]
        y_tkn = tokens[self.lp.token1]
        y = self.lp.get_reserve(y_tkn)
        L = self.lp.get_liquidity()
        return float(Decimal(str(y)) * Decimal(str(dL)) / Decimal(str(L)))
    
    def _calc_univ3_dx(self, dL, upr_tick):
        Q96 = 2**96
        sqrtp_pb = TickMath.getSqrtRatioAtTick(upr_tick)/Q96
        sqrtp_pa = TickMath.getSqrtRatioAtTick(self.lwr_tick)/Q96
        sqrtp_cur = min(max(self.lp.slot0.sqrtPriceX96/Q96, sqrtp_pa), sqrtp_pb)
        dPx = (1/sqrtp_cur - 1/sqrtp_pb)     
        return dL*dPx

    def _calc_univ3_dy(self, dL, lwr_tick):
        Q96 = 2**96
        sqrtp_pa = TickMath.getSqrtRatioAtTick(lwr_tick)/Q96
        sqrtp_pb = TickMath.getSqrtRatioAtTick(self.upr_tick)/Q96
        sqrtp_cur = min(max(self.lp.slot0.sqrtPriceX96/Q96, sqrtp_pa), sqrtp_pb)
        dPy = (sqrtp_cur - sqrtp_pa) 
        return dL*dPy