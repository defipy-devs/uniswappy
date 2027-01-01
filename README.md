# UniswapPy: Uniswap V2 / V3 Analytics with Python
This package contains python re-factors of both original Uniswap [V2](https://github.com/Uniswap/v2-core/blob/master/contracts/UniswapV2Pair.sol) and [V3](https://github.com/Uniswap/v3-core/blob/main/contracts/UniswapV3Pool.sol)
pairing codes, and can be utilized for the purpose of analysing and modelling its behavior for DeFi. 

## 📝 Disclaimer

**UniswapPy** is an **unofficial**, independent Python library for analytics, simulation, and modeling of the Uniswap protocol. It is not affiliated with, endorsed by, or associated with Uniswap Labs.

## 📝 Docs
Visit [**DeFiPy docs**](https://defipy.org) for full documentation 

## 🔍 Install 
```
> git clone https://github.com/defipy-devs/uniswappy
> cd uniswappy
> pip install .
```
or
```
> pip install UniswapPy
```

## Uniswap V2

* See [test notebook](https://github.com/defipy-devs/uniswappy/blob/main/notebooks/tutorials/uniswap_v2.ipynb) 
for basic usage and [tutorial](https://medium.com/coinmonks/uniswap-v2-math-tutorial-using-uniswappy-abb23cdef005) on Uniswap V2 math

```
from uniswappy import *

user_nm = 'user'
eth_amount = 1000
tkn_amount = 100000

tkn = ERC20("TKN", "0x111")
eth = ERC20("ETH", "0x09")
exchg_data = UniswapExchangeData(tkn0 = eth, tkn1 = tkn, symbol="LP", address="0x011")

factory = UniswapFactory("ETH pool factory", "0x2")
lp = factory.deploy(exchg_data)

Join().apply(lp, user_nm, eth_amount, tkn_amount)
lp.summary()
```

#### OUTPUT:
Exchange ETH-TKN (LP) <br/>
Reserves: ETH = 1000.0, TKN = 100000.0 <br/>
Liquidity: 10000.0 <br/><br/> 

```
out = Swap().apply(lp, tkn, user_nm, 1000)
lp.summary()
```

#### OUTPUT:
Exchange ETH-TKN (LP) <br/>
Reserves: ETH = 990.1284196560293, TKN = 101000.0 <br/>
Liquidity: 10000.0 <br/><br/> 


## Uniswap V3

* See [test notebook](https://github.com/defipy-devs/uniswappy/blob/main/notebooks/tutorials/uniswap_v3.ipynb) 
for basic usage and [tutorial](https://medium.com/coinmonks/uniswap-v3-math-tutorial-using-uniswappy-c39795d1328a) on Uniswap V3 math

```
from uniswappy import *

user_nm = 'user'
eth_amount = 1000
tkn_amount = 100000

fee = 3000          # 0.3% fee tier
tick_spacing = 60
lwr_tick = UniV3Utils.getMinTick(tick_spacing)
upr_tick = UniV3Utils.getMaxTick(tick_spacing)

eth = ERC20("ETH", "0x09")
tkn = ERC20("TKN", "0x111")

exchg_data = UniswapExchangeData(tkn0 = eth, tkn1 = tkn, symbol="LP", 
                                   address="0x011", version = 'V3', 
                                   tick_spacing = tick_spacing, 
                                   fee = fee)

factory = UniswapFactory("ETH pool factory", "0x2")
lp = factory.deploy(exchg_data)

out_v3 = Join().apply(lp, user_nm, eth_amount, tkn_amount, lwr_tick, upr_tick)
lp.summary()
```

#### OUTPUT:
Exchange ETH-TKN (LP) <br/>
Real Reserves: ETH = 1000.0, TKN = 100000.0 <br/>
Gross Liquidity: 10000.0 <br/><br/> 

```
out = Swap().apply(lp, tkn, user_nm, 1000)
lp.summary()
```

#### OUTPUT:
Exchange ETH-TKN (LP) <br/>
Real Reserves: ETH = 990.1284196560293, TKN = 101000.0 <br/>
Gross Liquidity: 10000.0 <br/><br/> 


## Special Features

UniswapPy is the Uniswap engine behind [DeFiPy](https://www.defipy.org/). Each feature below links to its page in the docs.

* **One interface for V2 and V3**: `Join`, `Swap`, `AddLiquidity` and `RemoveLiquidity` take the same
calls on both versions; V3 only adds the tick range of the position. See the tutorials for
[V2](https://www.defipy.org/tutorials/uniswapv2/uniswap-v2/) and [V3](https://www.defipy.org/tutorials/uniswapv3/uniswap-v3/)
* **Concentrated liquidity**: V3 pools have a fee tier and hold positions over any tick range, and swaps
cross ticks as they do on-chain. See the [Uniswap V3 API](https://www.defipy.org/api/protocol/uniswap-v3/)
* **Single-token deposits and withdrawals**: `SwapDeposit` enters a pool with just one of its tokens, and
`WithdrawSwap` leaves it with just one; both work out the swap for you. See
[SwapDeposit](https://www.defipy.org/api/primitive/core/swap-deposit/) and [WithdrawSwap](https://www.defipy.org/api/primitive/core/withdraw-swap/)
* **LP token pricing**: `LPQuote` tells you what an amount of LP tokens is worth in a single token, and
how many LP tokens a given amount is worth. See [LPQuote](https://www.defipy.org/api/primitive/core/lp-quote/) and
the [Indexing Problem](https://www.defipy.org/tutorials/uniswapv2/indexing-problem/) behind it
* **Impermanent loss**: `UniswapImpLoss` measures a position against simply holding its tokens, including V3
positions over a tick range. See the tutorials for [V2](https://www.defipy.org/tutorials/uniswapv2/imp-loss-v2/) and
[V3](https://www.defipy.org/tutorials/uniswapv3/imp-loss-v3/)
* **Simulation**: Generate price paths with `BrownianModel` and random trades with `TokenDeltaModel`, and keep
the pool at the market price with `CorrectReserves`. See the [V2 simulation](https://www.defipy.org/tutorials/uniswapv2/uniswap-simulation/)
and the [V3 order book](https://www.defipy.org/tutorials/uniswapv3/order-book/)
* **Rebalancing solvers**: `SolveDeltasRobust` gives the change in reserves that brings a pool to a target price, and
is what `CorrectReserves` and `SimpleLPSimulation` run on. `SolveDeltas` is the original solver, which can get the
direction of the trade wrong at some prices; it takes the same arguments and is kept for reference. See
[Pool Balancing Math](https://www.defipy.org/math/pool-balancing-math/) for how both work
* **Liquidity trees**: Index the LP tokens of one pool and pair them in a second pool, so that one deposit can earn
fees in both. Ian Moore introduced them at ETHDenver 2024 ([watch the talk](https://www.youtube.com/watch?v=irUM-aB9UFk)), and they
take on the same question that a 2026 [Dune study](https://dune.com/research?piece=capital-efficiency-in-concentrated-liquidity)
raises: how to put idle liquidity to work. See [Liquidity Trees](https://www.defipy.org/liquidity-trees/)
* **Integer precision**: Pools can run on 18-decimal integer amounts instead of floats, for checking results against
Solidity. See the tests for [V2](https://www.defipy.org/tutorials/uniswapv2/machine-precision/) and
[V3](https://www.defipy.org/tutorials/uniswapv3/machine-precision/)

The math is derived step by step on the [Uniswap V2](https://www.defipy.org/math/univ2-math/) and
[Uniswap V3](https://www.defipy.org/math/univ3-math/) pages.

If you find this package helpful, please leave a ⭐!

## Testing

Run the full test suite from the repo root:

```
> python -m pytest python/test/ -v
```

Tests cover V2 and V3 functionality including:

- **Process**: join, swap, deposit, withdraw, add/remove liquidity
- **CPT index**: rebase index token, settlement LP token, round-trip identity
- **Quotes**: LP token pricing and reserve queries
- **Analytics**: impermanent loss calculations
- **V3**: mint, swap, LP quote, settlement, and rebase with tick ranges; quotes and withdrawals that cross ticks

### Requirements

```
> pip install pytest
```

## License
Licensed under the Apache License, Version 2.0.  
See [LICENSE](./LICENSE) and [NOTICE](./NOTICE) for details.  
Portions of this project may include code from third-party projects under compatible open-source licenses.
 

