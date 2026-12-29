# ─────────────────────────────────────────────────────────────────────────────
# Apache 2.0 License (DeFiPy)
# ─────────────────────────────────────────────────────────────────────────────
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

from ...erc import ERC20
from ...utils.data import UniswapExchangeData
from ...utils.tools.v3 import TickMath
from ...utils.tools.v3 import UniV3Helper
from ...utils.tools.v3 import FullMath
from ...utils.tools import SaferMath

class RebaseIndexToken():
    
    """ 
        Determine rebase amount of index token given a certain amount of liquidity from LP (inverse of SettlementLPToken)  
    """      

    
    def __init__(self):
        pass
     
    def apply(self, lp, tkn, liq_amt, lwr_tick = None, upr_tick = None): 
       
        """ apply

            Apply rebase token calculation settlement; given liquidity amount, what is the reserve amount
                
            Parameters
            -----------------
            lp : UniswapExchange
                Uniswap LP    
            tkn: ERC20
                Token asset from CPT pair       
            liq_amt: float
                Liquidity amount to be priced in in terms of reserve token                 

            Returns
            -----------------
            rebase_amount: float
                Reserve token amount, given liquidity amount
                   
        """        
        if(lp.version == UniswapExchangeData.VERSION_V2):
            settlement = self.calc_univ2_tkn_settlement(lp, tkn, liq_amt)
        elif(lp.version == UniswapExchangeData.VERSION_V3):   
            settlement = self.calc_univ3_tkn_settlement(lp, tkn, liq_amt, lwr_tick, upr_tick)
        
        return settlement
    
    def calc_univ2_tkn_settlement(self, lp, token_in, dL):
            
        (x, y) = self.get_reserves(lp, token_in)
        L = lp.get_liquidity()

        x = lp.convert_to_machine(x)
        y = lp.convert_to_machine(y)
        L = lp.convert_to_machine(L)
        dL = lp.convert_to_machine(dL)

        a0 = SaferMath().mul_div_round(dL, x, L)
        a1 = SaferMath().mul_div_round(dL, y, L)
        gamma = 997

        dy1 = a1
        dy2 = SaferMath().div_round(gamma*a0*(y - a1), 1000*x - 1000*a0 + gamma*a0)
        itkn_amt = dy1 + dy2

        return itkn_amt if itkn_amt > 0 else 0  

    def calc_univ3_tkn_settlement(self, lp, token_in, dL, lwr_tick, upr_tick):

        in_is_tkn0 = token_in.token_name == lp.token0
        tokens = lp.factory.token_from_exchange[lp.name]
        opposing = tokens[lp.token1] if in_is_tkn0 else tokens[lp.token0]

        if(not UniV3Helper().is_in_range(lp, lwr_tick, upr_tick)):
            # The position is all in one token, and its liquidity isn't part of 
            # what the swap trades against
            unit0, unit1 = UniV3Helper().calc_unit_amounts(lp, lwr_tick, upr_tick)
            unit_in, unit_out = (unit0, unit1) if in_is_tkn0 else (unit1, unit0)
            if(unit_in > 0):
                return dL*unit_in
            return UniV3Helper().quote(lp, opposing, dL*unit_out, lwr_tick, upr_tick)[0]
                
        L = lp.get_active_liquidity()
        L_diff = (L - dL) 
        if(L_diff <= 0):
            raise ValueError(
                'RebaseIndexToken: withdrawing {} of the {} liquidity in range leaves '
                'nothing to swap against; use a smaller amount'.format(dL, L))
        fee = UniV3Helper().fee_multiplier(lp)
        if(token_in.token_name == lp.token0):
            sqrtp_pa = TickMath.getSqrtRatioAtTick(lwr_tick)/2**96
            sqrtp_pb = TickMath.getSqrtRatioAtTick(upr_tick)/2**96 
            sqrtp_cur = lp.slot0.sqrtPriceX96/2**96 
            dPy = (sqrtp_cur - sqrtp_pa)
            dPx = (1/sqrtp_cur - 1/sqrtp_pb)  
            dx = dL*dPx
            dy = dL*dPy    
            sqrtp_next = sqrtp_cur + (fee*dy)/(L_diff*1000) 
            itkn_amt = dx + L_diff * (1/sqrtp_cur - 1/sqrtp_next)
            withdrawn, swapped = dx, dy
        elif(token_in.token_name == lp.token1):
            sqrtp_cur = 2**96/lp.slot0.sqrtPriceX96
            sqrtp_pa = 2**96/TickMath.getSqrtRatioAtTick(lwr_tick)
            sqrtp_pb = 2**96/TickMath.getSqrtRatioAtTick(upr_tick)
            dPy = (1/sqrtp_cur - 1/sqrtp_pa)
            dPx = (sqrtp_cur - sqrtp_pb)
            dx = dL*dPx
            dy = dL*dPy
            sqrtp_next = sqrtp_cur + (fee*dx)/(L_diff*1000) 
            itkn_amt = dy + L_diff * (1/sqrtp_cur - 1/sqrtp_next)
            withdrawn, swapped = dy, dx

        if(UniV3Helper().passes_tick(lp, opposing, sqrtp_next, lwr_tick, upr_tick)):
            # The formula takes the liquidity to be the same all the way, so here the
            # swap is followed across ticks. It stops when there is none left
            itkn_amt = withdrawn + UniV3Helper().quote_after_burn(
                lp, opposing, swapped, lwr_tick, upr_tick, dL, lp.liquidity)

        return itkn_amt if itkn_amt > 0 else 0 
    

    def get_reserves(self, lp, token_in):
        tokens = lp.factory.token_from_exchange[lp.name]
        if(token_in.token_name == lp.token1):
            x = lp.get_reserve(tokens[lp.token0])
            y = lp.get_reserve(tokens[lp.token1])
        else: 
            x = lp.get_reserve(tokens[lp.token1])
            y = lp.get_reserve(tokens[lp.token0])
        return (x, y)   
        
            