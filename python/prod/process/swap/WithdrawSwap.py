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

from scipy import optimize
from ..Process import Process
from .Swap import Swap
from ..liquidity import RemoveLiquidity
from ...math.model import TokenDeltaModel
from ...math.model import EventSelectionModel
from ...utils.data import UniswapExchangeData
from ...cpt.index import SettlementLPToken
from ...utils.tools.v3 import FullMath
from ...utils.tools.v3 import UniV3Helper
import math

class WithdrawSwap(Process):
    
    """ Process to withdraw liquidity from LP and swap opposing token which is added to specifed token to receive         
        a single amount of specified token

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
            
    def apply(self, lp, token_out, user_nm, amount_out, lwr_tick = None, upr_tick = None):    
        
        """ apply

            Withdraw liquidity from LP and swap opposing token which is added to specifed token to receive                 
            a single amount of specified token
                
            Parameters
            -------
            lp : Exchange
                LP exchange
            token_out : ERC20
                specified ERC20 token               
            user_nm : str
                account name
            amount_out : float
                token amount to be swap 
            lwr_tick : int
                lower tick of the position in which to add liquidity   
            upr_tick : int
                upper tick of the position in which to add liquidity                 
                
            Returns
            -------
            amount_out : float
                amount of withdrawn token, which on V3 falls short of the requested amount 
                when the swap runs out of liquidity                
        """          
        
        amount_out = self.tDel.delta() if amount_out == None else amount_out
      
        if(lp.version == UniswapExchangeData.VERSION_V2):            
            # Step 1: withdrawal
            p_out = self._calc_univ2_withdraw_portion(lp, token_out, amount_out, lwr_tick, upr_tick)
            removeLiq = RemoveLiquidity()   
            res = removeLiq.apply(lp, token_out, user_nm, p_out*amount_out)
    
            # Step 2: swap
            trading_token = self.get_trading_token(lp, token_out)
            out = Swap().apply(lp, trading_token, user_nm, res[trading_token.token_name])  
            withdrawn = out + p_out*amount_out 

        elif(lp.version == UniswapExchangeData.VERSION_V3):

            # Step 1: withdrawal
            liq = self._calc_univ3_withdraw_liquidity(lp, token_out, user_nm, amount_out, lwr_tick, upr_tick)
            amount0, amount1 = RemoveLiquidity().burn_univ3(lp, user_nm, liq, lwr_tick, upr_tick)
            res = {lp.token0:amount0, lp.token1:amount1}
        
            # Step 2: swap (an out-of-range position may hold none of the opposing token)
            trading_token = self.get_trading_token(lp, token_out)
            amount_swap = res[trading_token.token_name]
            out = Swap().apply(lp, trading_token, user_nm, amount_swap) if amount_swap > 0 else 0
            withdrawn = abs(out) + res[token_out.token_name]

        return withdrawn 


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

    def _calc_univ3_withdraw_liquidity(self, lp, token_out, user_nm, amount_out, lwr_tick, upr_tick):

        """ _calc_univ3_withdraw_liquidity

            Liquidity to burn so that the token it holds, plus what the swap returns for the 
            opposing token, come to the requested amount. The swap is followed across ticks, 
            and trades against what is left after the burn.
        """ 

        max_liq = sum(position.liquidity 
                      for (lwr, upr, position) in lp.get_positions_for_owner(user_nm)
                      if lwr == lwr_tick and upr == upr_tick)
        held = lp.convert_to_human(max_liq)

        if(held > 0):
            args = (lp, token_out, amount_out, lwr_tick, upr_tick, max_liq)
            top = held
            if(self._withdraw_excess(top, *args) < 0):
                # Burning more can pay out less, as it leaves less to swap against. There is one 
                # peak, since the payout is concave in the liquidity burned
                top = optimize.minimize_scalar(
                    lambda liq: -self._withdraw_excess(liq, *args), bounds=(0, held), method='bounded').x
            if(self._withdraw_excess(top, *args) >= 0):
                return optimize.brentq(self._withdraw_excess, 0, top, args=args, xtol=held*1e-15)

            most = self._withdraw_excess(top, *args) + amount_out
            if(most > 0 and self._runs_out(top, *args)):
                # The pool has no more than this, and this is the least liquidity that gets it
                args = (lp, token_out, most*(1 - 1e-12), lwr_tick, upr_tick, max_liq)
                return optimize.brentq(self._withdraw_excess, 0, top, args=args, xtol=held*1e-15)

        # More than the position can pay out
        return SettlementLPToken().apply(lp, token_out, amount_out, lwr_tick, upr_tick)

    def _runs_out(self, liq, lp, token_out, amount_out, lwr_tick, upr_tick, max_liq):

        # Whether the swap takes all there is, so that selling twice as much gets nothing more

        unit0, unit1 = UniV3Helper().calc_unit_amounts(lp, lwr_tick, upr_tick)
        amount_swap = liq*(unit1 if token_out.token_name == lp.token0 else unit0)
        if(amount_swap == 0):
            return False
        trading_token = self.get_trading_token(lp, token_out)
        once, twice = (UniV3Helper().quote_after_burn(
            lp, trading_token, n*amount_swap, lwr_tick, upr_tick, liq, max_liq) for n in (1, 2))
        return once == twice

    def _withdraw_excess(self, liq, lp, token_out, amount_out, lwr_tick, upr_tick, max_liq):

        # Positive when burning liq pays out too much, and negative when it pays too little

        unit0, unit1 = UniV3Helper().calc_unit_amounts(lp, lwr_tick, upr_tick)
        out_is_tkn0 = token_out.token_name == lp.token0
        unit_out, unit_swap = (unit0, unit1) if out_is_tkn0 else (unit1, unit0)

        swapped = 0
        if(liq*unit_swap > 0):
            trading_token = self.get_trading_token(lp, token_out)
            swapped = UniV3Helper().quote_after_burn(
                lp, trading_token, liq*unit_swap, lwr_tick, upr_tick, liq, max_liq)

        return liq*unit_out + swapped - amount_out

    def _calc_univ2_withdraw_portion(self, lp, token_in, amt, lwr_tick, upr_tick):

        (x, y) = self._get_reserves(lp, token_in)

        L = lp.total_supply
        gamma = 997
        dL = SettlementLPToken().apply(lp, token_in, amt, lwr_tick, upr_tick)
        amt = lp.convert_to_machine(amt)
        dx = FullMath.divRoundingUp(dL*x,L)
        dy = FullMath.divRoundingUp(dL*y,L)
        aswap = (gamma*dx)*(y-dy)/(1000*x-1000*dx+gamma*dx)        

        return dy/amt 

    def _get_reserves(self, lp, token_in):
        if(lp.version == UniswapExchangeData.VERSION_V2):
            if(token_in.token_name == lp.token1):
                x = lp.reserve0
                y = lp.reserve1
            else: 
                x = lp.reserve1
                y = lp.reserve0

        return (x, y)        
    
        
