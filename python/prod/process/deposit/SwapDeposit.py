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
import math
from scipy import optimize
from ..Process import Process
from ..liquidity import AddLiquidity
from ..swap import Swap
from ...math.model import TokenDeltaModel
from ...math.model import EventSelectionModel
from ...utils.data import UniswapExchangeData
from ...utils.tools.v3 import UniV3Helper
from ...utils.tools.v3 import TickMath
from ...utils.tools.v3 import FullMath
from ...utils.tools import SaferMath

DEPOSIT_TOL = 1e-9

class SwapDeposit(Process):
    
    """ Process to swap approx. half of single token X for token Y (and vice verse) and deposit proceeds
        plus remaining other approximated half

        Parameters
        ----------
        ev : EventSelectionModel
            EventSelectionModel object to randomly generate buy vs sell events
        tDel : TokenDeltaModel
            TokenDeltaModel to randomly generate token amounts        
    """       

    def __init__(self, ev = None, tDel = None):
        self.ev = EventSelectionModel() if ev  == None else ev
        self.tDel = TokenDeltaModel(50) if tDel == None else tDel
            
    def apply(self, lp, token_in, user_nm, amount_in, lwr_tick = None, upr_tick = None):   
        
        """ apply

            Swap approx. half of single token X for token Y (and vice verse) and deposit proceeds
            plus remaining other approximated half
                
            Parameters
            -------
            lp : Exchange
                LP exchange
            token_in : ERC20
                specified ERC20 token               
            user_nm : str
                account name
            amount_in : float
                token amount to be swap 
            lwr_tick : int
                lower tick of the position in which to add liquidity   
            upr_tick : int
                upper tick of the position in which to add liquidity   
                
            Returns
            -------
            deposited : float
                amount of the input token used, for the swap and the deposit together                
        """          
        
        amount_in = self.tDel.delta() if amount_in == None else amount_in    
        trading_token = self.get_trading_token(lp, token_in)

        # Step 2: deposit   
        if(lp.version == UniswapExchangeData.VERSION_V2):  
        
            # Step 1: swap 
            p_in = self._calc_univ2_deposit_portion(lp, token_in, amount_in)
            amount_out = Swap().apply(lp, token_in, user_nm, p_in*amount_in)

            # Step 2: deposit   
            if(token_in.token_name == lp.token1):
                balance0 = amount_out 
                balance1 = lp.quote(balance0, lp.reserve0, lp.reserve1)
                deposited = balance1 + p_in*amount_in if lp.precision == UniswapExchangeData.TYPE_DEC else balance1 + SaferMath().mul(p_in, amount_in)
            elif(token_in.token_name == lp.token0):
                balance1 = amount_out
                balance0 = lp.quote(balance1, lp.reserve1, lp.reserve0)
                deposited = balance0 + p_in*amount_in if lp.precision == UniswapExchangeData.TYPE_DEC else balance0 + SaferMath().mul(p_in, amount_in)
            lp.add_liquidity(user_nm, balance0, balance1, balance0, balance1) 
            
        elif(lp.version == UniswapExchangeData.VERSION_V3):  

            # Step 1: swap 
            p_in = self._calc_univ3_deposit_portion(lp, token_in, amount_in, lwr_tick, upr_tick)
            amount_swap = p_in*amount_in
            amount_out = abs(Swap().apply(lp, token_in, user_nm, amount_swap)) if amount_swap > 0 else 0
            amount_rem = amount_in - amount_swap

            # Step 2: deposit, limited by whichever token runs out first
            unit0, unit1 = UniV3Helper().calc_unit_amounts(lp, lwr_tick, upr_tick)
            in_is_tkn0 = token_in.token_name == lp.token0
            unit_in, unit_out = (unit0, unit1) if in_is_tkn0 else (unit1, unit0)

            liq = amount_out/unit_out if unit_out > 0 else amount_rem/unit_in
            if(liq*unit_in > amount_rem*(1 + DEPOSIT_TOL)):
                liq = amount_rem/unit_in

            (balance0, balance1) = lp.mint(user_nm, lwr_tick, upr_tick, liq)  
            deposited = amount_swap + (balance0 if in_is_tkn0 else balance1)
                            
        return deposited  

    def get_trading_token(self, lp, token):
        
        """ get_trading_token

            Get opposing token from specified token
                
            Parameters
            -------
            lp : Exchange
                LP exchange
            token : ERC20
                specified ERC20 token      
                
            Returns
            -------
            trading_token : ERC20 
                opposing ERC20 token                   
        """         
        
        tokens = lp.factory.token_from_exchange[lp.name]
        trading_token = tokens[lp.token1] if token.token_name == lp.token0 else tokens[lp.token0]
        return trading_token       


    def _calc_univ3_deposit_portion(self, lp, tkn, amt_tkn_in, lwr_tick, upr_tick):

        """ _calc_univ3_deposit_portion

            Portion of the input token to swap so that what is left, and what the swap returns, 
            are in the ratio that the range takes. This can be anywhere from 0 to 1: about half 
            when the range is centred on the price, and nothing when the range only takes the 
            input token.
        """ 

        args = (amt_tkn_in, lp, tkn, lwr_tick, upr_tick)
        if(self._deposit_excess(0, *args) <= 0):
            return 0.0
        if(self._deposit_excess(1, *args) >= 0):
            return 1.0
        return optimize.brentq(self._deposit_excess, 0, 1, args=args, xtol=1e-15)
    
    def _deposit_excess(self, alpha, amt_tkn_in, lp, token_in, lwr_tick, upr_tick):

        # Positive when too little is swapped, and negative when too much is

        sqrtp_pa = TickMath.getSqrtRatioAtTick(lwr_tick)/2**96
        sqrtp_pb = TickMath.getSqrtRatioAtTick(upr_tick)/2**96    
        in_is_tkn0 = token_in.token_name == lp.token0

        amt_out, sqrtp_cur = 0, lp.slot0.sqrtPriceX96/2**96
        if(alpha > 0):
            amt_out, sqrtp_cur = UniV3Helper().quote(lp, token_in, amt_tkn_in*alpha, lwr_tick, upr_tick)
            sqrtp_cur = 1/sqrtp_cur if in_is_tkn0 else sqrtp_cur
            
        sqrtp_cur = min(max(sqrtp_cur, sqrtp_pa), sqrtp_pb)
        unit0 = 1/sqrtp_cur - 1/sqrtp_pb 
        unit1 = sqrtp_cur - sqrtp_pa
        unit_in, unit_out = (unit0, unit1) if in_is_tkn0 else (unit1, unit0)
        
        return amt_tkn_in*(1 - alpha)*unit_out - amt_out*unit_in

    
    def _calc_univ2_deposit_portion(self, lp, token_in, dx):
        
        dx = lp.convert_to_machine(dx)
        tkn_supply = self._get_tkn_supply(lp, token_in)

        tkn_supply_ = SaferMath().mul(1000, tkn_supply)
        dx2 = SaferMath().mul(dx, dx)
        a = SaferMath().mul_div_round(997, dx2, tkn_supply_)
        b = SaferMath().mul_div_round(dx, 1997, 1000)
        c = -dx
        
        radicand = SaferMath().mul(b, b) - SaferMath().mul(4, SaferMath().mul(a, c))
        alpha_numerator = -SaferMath().sub(b, math.isqrt(radicand))
        alpha_denominator = SaferMath().mul(2, a)
        alpha = alpha_numerator / alpha_denominator
        return alpha  

    def _get_tkn_supply(self, lp, token_in):
        tokens = lp.factory.token_from_exchange[lp.name]
        if(lp.version == UniswapExchangeData.VERSION_V2):
            if(token_in.token_name == lp.token0):
                tkn_supply = lp.reserve0
            else:    
                tkn_supply = lp.reserve1
        elif(lp.version == UniswapExchangeData.VERSION_V3):   
            if(token_in.token_name == lp.token0):
                tkn_supply = lp.get_reserve(tokens[lp.token0])
            else:    
                tkn_supply = lp.get_reserve(tokens[lp.token1])
        return tkn_supply        
        

