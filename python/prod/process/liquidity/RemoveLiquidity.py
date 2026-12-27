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

from ..Process import Process
from ...math.model import TokenDeltaModel
from ...math.model import EventSelectionModel
from ...utils.data import UniswapExchangeData
from ...utils.tools.v3 import UniV3Helper

LIQ_TOL = 1e-9


class RemoveLiquidity(Process):
    
    """ Remove liquidity process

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

            Removes liquidity using only X or Y amounts
                
            Parameters
            -------
            lp : Exchange
                LP exchange
            token_in : ERC20
                specified ERC20 token               
            user_nm : str
                account name
            amount_in : float
                token amount to be add to liquidity 
            lwr_tick : int
                lower tick of the position in which to add liquidity   
            upr_tick : int
                upper tick of the position in which to add liquidity                
                
            Returns
            -------
            reserve amounts : dictionary
                dictionary of reserve amounts                
        """          
        
        amount_in = self.tDel.delta() if amount_in == None else amount_in
        tokens = lp.factory.token_from_exchange[lp.name]  

        if(lp.version == UniswapExchangeData.VERSION_V2):
            res0 = lp.get_reserve(tokens[lp.token0])
            res1 = lp.get_reserve(tokens[lp.token1])
            tot_liq = lp.get_liquidity()
            
            if(token_in.token_name == lp.token0):
                liq = amount_in*tot_liq/res0
                amount1 = liq*res1/tot_liq                                
                amount0, amount1 = lp.remove_liquidity(user_nm, liq, amount_in, amount1) 
            elif(token_in.token_name == lp.token1): 
                liq = amount_in*tot_liq/res1
                amount0 = liq*res0/tot_liq
                amount0, amount1 = lp.remove_liquidity(user_nm, liq, amount0, amount_in) 

        elif(lp.version == UniswapExchangeData.VERSION_V3):  

            unit0, unit1 = UniV3Helper().calc_unit_amounts(lp, lwr_tick, upr_tick)
            unit_amt = unit0 if token_in.token_name == lp.token0 else unit1

            if(unit_amt <= 0):
                raise ValueError(
                    'RemoveLiquidity: at the current price, a position between ticks {} and {} '
                    'holds no {}'.format(lwr_tick, upr_tick, token_in.token_name)
                )

            amount0, amount1 = self.burn_univ3(lp, user_nm, amount_in/unit_amt, lwr_tick, upr_tick)
        
            
        return {lp.token0:amount0, lp.token1:amount1}    

    def burn_univ3(self, lp, user_nm, liq, lwr_tick, upr_tick):

        """ burn_univ3

            Burn liquidity from a V3 position, after checking that the position holds it
                
            Parameters
            -------
            lp : Exchange
                LP exchange
            user_nm : str
                account name
            liq : float
                amount of liquidity to burn 
            lwr_tick : int
                lower tick of the position
            upr_tick : int
                upper tick of the position
                
            Returns
            -------
            (amount0, amount1) : float, float
                token amounts taken out                
        """          

        held = 0
        for (lwr, upr, position) in lp.get_positions_for_owner(user_nm):
            if(lwr == lwr_tick and upr == upr_tick):
                held = lp.convert_to_human(position.liquidity)

        if(liq > held*(1 + LIQ_TOL)):
            raise ValueError(
                'RemoveLiquidity: needs liquidity of {}, but {} holds {} between ticks {} '
                'and {}'.format(liq, user_nm, held, lwr_tick, upr_tick)
            )

        # Withdrawing everything can overshoot by a rounding error
        (_, _, _, _, amount0, amount1) = lp.burn(user_nm, lwr_tick, upr_tick, min(liq, held))
        return amount0, amount1
    
 
        
