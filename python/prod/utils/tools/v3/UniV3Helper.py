# Copyright 2023–2025 Ian Moore
# Email: defipy.devs@gmail.com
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
# limitations under the License

import math
from decimal import Decimal
from . import SwapMath, TickMath

Q96 = 2**96
GWEI_PRECISION = 18

class UniV3Helper():

    
    """ Uniswap V3 helper functions             
    """       

    def __init__(self):
        pass

    def quote(self, lp, token_in, amt_tkn, lwr_tick = None, upr_tick = None):

        """ quote

            Quote a swap without changing the pool. Steps through the ticks in the same integer 
            math as UniswapV3Exchange.swap, so it returns what the swap would.
                
            Parameters
            -----------------
            lp : UniswapV3Exchange
                Uniswap V3 LP    
            token_in : ERC20
                Token being swapped in 
            amt_tkn : float
                Amount of token being swapped in, before the fee
            lwr_tick, upr_tick : int
                Not used; the pool's own ticks decide the quote. Kept for existing callers

            Returns
            -----------------
            (amt_out, sqrtp_next) : (float, float)
                Amount of the opposing token out, and the square root of the price after the 
                swap, in token_in per opposing token   
        """          

        if(token_in.token_name not in (lp.token0, lp.token1)):
            raise ValueError('UniswapV3: WRONG_INPUT_TOKEN')
        if(lp.liquidity == 0):
            raise ValueError('UniswapV3: no liquidity in range at the current price')

        return self._walk_ticks(lp, token_in, amt_tkn)

    def quote_after_burn(self, lp, token_in, amt_tkn, lwr_tick, upr_tick, liq, max_liq = None):

        """ quote_after_burn

            Amount out, as in quote, once liquidity is burned from a position. The pool isn't 
            changed.
                
            Parameters
            -----------------
            lp : UniswapV3Exchange
                Uniswap V3 LP    
            token_in : ERC20
                Token being swapped in 
            amt_tkn : float
                Amount of token being swapped in, before the fee
            lwr_tick, upr_tick : int
                Ticks of the position 
            liq : float
                Liquidity burned from it
            max_liq : int
                Liquidity the position holds, in machine units. As a float, all of it can 
                convert back to slightly more than this

            Returns
            -----------------
            amt_out : float
                Amount of the opposing token out  
        """          

        liq = lp.convert_to_machine(liq)
        liq = liq if max_liq is None else min(liq, max_liq)
        burned = {lwr_tick: liq, upr_tick: -liq}
        return self._walk_ticks(lp, token_in, amt_tkn, burned)[0]

    def passes_tick(self, lp, token_in, sqrtp_next, lwr_tick, upr_tick):

        """ passes_tick

            Whether a swap goes past the next tick of the pool, or past the end of the range
            it starts in. From there on it trades against different liquidity, or has none left.

            Parameters
            -----------------
            lp : UniswapV3Exchange
                Uniswap V3 LP
            token_in : ERC20
                Token being swapped in
            sqrtp_next : float
                Square root of the price after the swap if the liquidity didn't change, in
                token_in per opposing token
            lwr_tick, upr_tick : int
                Ticks of the range

            Returns
            -----------------
            passes : boolean
                True if the liquidity changes before the swap is done
        """

        zero_for_one = token_in.token_name == lp.token0
        tick_next, _ = lp.nextTick(lp.slot0.tick, zero_for_one)
        if(self.is_in_range(lp, lwr_tick, upr_tick)):
            tick_next = max(tick_next, lwr_tick) if zero_for_one else min(tick_next, upr_tick)
        sqrtp_tick = TickMath.getSqrtRatioAtTick(tick_next)/Q96
        return sqrtp_next > (1/sqrtp_tick if zero_for_one else sqrtp_tick)

    def _walk_ticks(self, lp, token_in, amt_tkn, burned = {}):

        # burned holds the liquidity to take off the net liquidity of each tick

        remaining = lp.convert_to_machine(amt_tkn)
        if(remaining < 0):
            raise ValueError('UniswapV3: quote amount must not be negative')

        zero_for_one = token_in.token_name == lp.token0
        limit = TickMath.MIN_SQRT_RATIO + 1 if zero_for_one else TickMath.MAX_SQRT_RATIO - 1
        sqrtp, tick = lp.slot0.sqrtPriceX96, lp.slot0.tick
        liquidity = lp.liquidity - sum(liq for t, liq in burned.items() if t <= tick)
        amt_out = 0

        while(remaining != 0 and sqrtp != limit):
            tick_next, initialized = lp.nextTick(tick, zero_for_one)
            for end in burned:
                # The burned range ends here, even if the pool has no such tick
                if(tick_next < end <= tick if zero_for_one else tick < end < tick_next):
                    tick_next, initialized = end, True
            sqrtp_tick = TickMath.getSqrtRatioAtTick(tick_next)
            target = max(sqrtp_tick, limit) if zero_for_one else min(sqrtp_tick, limit)

            sqrtp, step_in, step_out, step_fee = SwapMath.computeSwapStep(
                sqrtp, target, max(liquidity, 0), remaining, lp.fee)
            remaining -= step_in + step_fee
            amt_out += step_out

            if(sqrtp == sqrtp_tick):
                if(initialized):
                    net = lp.ticks[tick_next].liquidityNet if tick_next in lp.ticks else 0
                    net -= burned.get(tick_next, 0)
                    liquidity += -net if zero_for_one else net
                tick = tick_next - 1 if zero_for_one else tick_next

        sqrtp_next = Q96/sqrtp if zero_for_one else sqrtp/Q96
        return lp.convert_to_human(amt_out), sqrtp_next


    def fee_multiplier(self, lp):

        """ fee_multiplier

            Thousandths of the input amount left after the pool's fee (997 at 0.3%)             
        """          

        return (10**6 - lp.fee)/1000

    #def get_price_tick(self, human_price):  
    #    return math.floor(math.log((human_price)**2)/math.log(1.0001))   
    
    def get_price_tick(self, lp, pos = 0, human_price = None, tick_space = None):  

        """ get_tick_price
            Get tick price of select token in the exchange pair             
        """          
               
        sqrtPriceX96 = lp.slot0.sqrtPriceX96        
        human_price = (sqrtPriceX96/Q96)**2 if human_price == None else human_price
        tick_p = math.floor(math.log(human_price)/math.log(1.0001))

        tick_space = lp.tickSpacing if tick_space == None else tick_space
        if pos == -1:
            tick_p = tick_p - tick_space
        elif pos == 1:
            tick_p = tick_p + tick_space

        R = tick_p % lp.tickSpacing
        if R > int(lp.tickSpacing/2):
            tick_p += lp.tickSpacing-R
        else:
            tick_p -= R        
 
        return tick_p   
    
    def price_to_tick(self, p):
        return math.floor(math.log(p, 1.0001))    

    def tick_to_price(self, tick):
        return 1.0001**tick   

    def price_to_sqrtp(self, p):
        return int(math.sqrt(p) * Q96)    

    def sqrtp_to_price(self, sqrtp):
        #return sqrtp/(2**99)  
        return sqrtp/Q96  

    def dec2gwei(self, tkn_amt, precision=None):
        precision = GWEI_PRECISION if precision == None else precision
        return int(Decimal(str(tkn_amt))*Decimal(str(10**precision)))
    
    def gwei2dec(self, tkn_amt, precision=None):   
        precision = GWEI_PRECISION if precision == None else precision
        return float(Decimal(str(tkn_amt))/Decimal(str(10**precision)))      

    # see https://atiselsts.github.io/pdfs/uniswap-v3-liquidity-math.pdf
    def calc_Lx(self, p_sqrt_human, dx, lwr_tick, upr_tick):
        pa_sqrt_human = TickMath.getSqrtRatioAtTick(lwr_tick)/Q96
        pb_sqrt_human = TickMath.getSqrtRatioAtTick(upr_tick)/Q96
        assert p_sqrt_human <= pb_sqrt_human, "OOP"
        Lx = dx/(1/max(p_sqrt_human, pa_sqrt_human) - 1/pb_sqrt_human)
        return Lx
    
    def calc_Ly(self, p_sqrt_human, dy, lwr_tick, upr_tick, price_tick=None):
        pa_sqrt_human = TickMath.getSqrtRatioAtTick(lwr_tick)/Q96
        pb_sqrt_human = TickMath.getSqrtRatioAtTick(upr_tick)/Q96
        assert p_sqrt_human >= pa_sqrt_human, "OOP"
        Ly = dy/(min(p_sqrt_human, pb_sqrt_human) - pa_sqrt_human)
        return Ly

    def calc_unit_amounts(self, lp, lwr_tick, upr_tick):

        """ calc_unit_amounts

            Get token0 and token1 amounts held by one unit of liquidity between two ticks at 
            the current price (V3 whitepaper 6.29 and 6.30). Below the range a position is all 
            token0, and above it all token1.
        """ 

        sqrtp_pa = TickMath.getSqrtRatioAtTick(lwr_tick)/Q96
        sqrtp_pb = TickMath.getSqrtRatioAtTick(upr_tick)/Q96
        sqrtp_cur = min(max(lp.slot0.sqrtPriceX96/Q96, sqrtp_pa), sqrtp_pb)
        return 1/sqrtp_cur - 1/sqrtp_pb, sqrtp_cur - sqrtp_pa

    def is_in_range(self, lp, lwr_tick, upr_tick):
        return lwr_tick <= lp.slot0.tick < upr_tick
