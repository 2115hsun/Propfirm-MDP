# Trading prop firm accounts as a stochastic control problem

A prop firm sells evaluations: pay a small fee, reach a profit target without breaking the rules, and receive a funded account that pays out real money. This project asks two questions:

1. **How should each account be traded?** How much to risk, how far to aim, and when to withdraw, given the rules and the account's position today.
2. **Is the whole cycle worth the money?** Whether the payouts from funded accounts cover the evaluations bought to get them.

The entry rule is deliberately simple. Most of the work is in the accounts: the firm's rules are written as states and boundaries, and the best decision is solved for every state.

## The accounts

All figures use the Lucid Trading 25K Flex plan. Dollar amounts are measured from the starting balance.

| Rule | Evaluation | Funded account |
|---|---|---|
| Goal | Reach +\$1,250 | Collect payouts |
| Maximum loss | \$1,000 below the highest end-of-day balance | Same |
| Lock | The floor stops at +\$100 once the peak reaches +\$1,100 | Same |
| Consistency | Best day at most 50% of total profit (paid add-on) | None |
| Daily loss limit | \$600 in the model, still to be confirmed for this plan | Same |
| Payout | None | Half the profit, from \$500 to \$1,000, of which the trader keeps 90% |
| Needed for each payout | None | Five days of at least \$100, and a net gain since the last payout |
| Number of payouts | None | At most five, after which the firm may move the account to live trading |
| Price | \$59.20, including the add-on | None |

Five accounts are traded side by side. Each takes one trade per day, at a different time, and never in opposite directions, which the firm bans as hedging.

## How the project fits together

```mermaid
flowchart LR
    A[1-minute NQ prices] --> B[Entry rule]
    B --> C[Evaluation]
    C -->|pass| D[Funded account]
    C -->|fail| E[Buy another evaluation]
    D --> F[Payouts]
    F --> G[Profit per evaluation]
    E --> G
```

## Data

The data are 1-minute bars for NQ (Nasdaq-100 E-mini futures) from Databento, from June 28, 2021 to December 18, 2026. Each session uses the contract that traded the most volume in the session before it, so the choice never looks ahead. Prices before each roll are shifted by the gap between the two contracts, which removes the jumps. After dropping half days, 1,366 regular sessions remain.

Databento's license does not allow redistribution, so the price data are not in the repository.

## Entry rule

1. Measure the first 10-minute candle, 9:30 to 9:40 New York time.
2. If its body is more than 20% of its range, trade in its direction. Otherwise skip the day, about one day in five.
3. Enter the first account at 9:40, then one more every 15 minutes until 10:40, all in the same direction.
4. Set the stop at 15% of the average daily range over the previous 20 days. Each trade exits at its stop, at its target, or at 15:59.

**Position size.** The dollars at risk are fixed and the number of contracts changes with volatility:

$$\text{micros} = \left\lfloor \frac{\text{risk}}{0.15 \times \text{20-day range} \times \$2} \right\rfloor$$

On December 10, 2026 the 20-day range was 621 points, so \$600 of risk meant 3 micros and a 100-point stop.

Scaling the stop mattered most in fast markets. When the 20-day range was above 300 points, evaluations with the 15% stop passed about 46% of the time, against 39% with a fixed 30-point stop. The exact share matters much less: every width from 12.5% to 17.5% gave a similar pass rate.

### Does it beat a coin flip?

The edge is the extra chance of winning a trade compared with fair odds. Measured on 5,495 trades it is **+2.9 percentage points** (95% range +1.2 to +4.6). That is about three extra wins per 100 trades, small enough that a quarter with no edge is normal.

The fairest benchmark keeps everything the same and randomizes only the direction, one flip per day for all five accounts. That comparison is made on evaluations in the next section, because passing is what the trades are for.

## Stage 1: the evaluation

The evaluation follows a fixed policy rather than an optimized one. Each trade risks the smaller of \$600 and the room above the floor, and targets the smaller of \$625 and what is still needed to pass.

Because the policy is fixed, the evaluation is a **Markov chain**. Its pass rate can be calculated exactly from the rules, with no price data: `pfa/mdp.py` spreads the probability across every possible balance until each account has passed or failed. With no edge, the exact pass rate is 37.0%, in about three trades.

Replayed on real days, June 2021 to December 2026:

| Entry rule | Pass rate | Range |
|---|---|---|
| **Opening candle** | **41.4%** | 38.4% to 44.4% (95%, resampling months) |
| Random direction, same days and times | 37.1% | 34.2% to 40.0% (middle 95% of 1,000 runs) |
| Previous strategy (`dual_kernel_v2`) | 37.1% | 35.3% to 39.0% (95%, resampling months) |

None of the 1,000 random runs passed as often as the opening candle.

| Year started | 2021 (from July) | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|
| Pass rate | 33.3% | 43.2% | 41.6% | 38.5% | 44.3% | 42.7% |
| Evaluations | 135 | 331 | 327 | 327 | 318 | 302 |

- **The replay agrees with the exact calculation.** Random entries pass 37.1% of the time on real prices, against 37.0% in theory. Adding the measured edge to the exact calculation gives 41.8%, close to the 41.4% in the replay.
- **It is fast.** An evaluation that passed took 3.2 trades on average, one per day.
- **It held on other markets.** On 2005 to 2020 data for three US indexes, the rule passed 40.0% (Nasdaq-100), 41.3% (S&P 500) and 40.7% (Russell 2000), against 37.0% to 37.3% for a coin flip. The rule was designed on this period, so this is a consistency check and not a clean test. The code for this check is not in the repository yet.

## Stage 2: the funded account

A funded account has no finish line. Every day there is a decision, and the best one depends on where the account stands. That makes it a **Markov decision process** (MDP).

<p align="center">
  <img src="figures/funded_mdp.svg" width="860" alt="The funded account as a Markov decision process: state, action, outcome, value and end result">
  <br>
  <sub><b>Figure 1.</b> The funded account model. The numbers are the Lucid 25K Flex rules and the model's current settings.</sub>
</p>

### What it models

| Part | In this project |
|---|---|
| **State** | Balance, highest balance (the peak), good days since the last payout, and payouts taken: 3,348 states for each of the five payouts |
| **Action** | Trade, choosing one of 135 pairs of risk and target, or withdraw |
| **Transition** | A win or a loss moves the balance, peak and good days. A withdrawal lowers the balance, restarts the good days and adds one to the payouts taken |
| **Reward** | 90% of each withdrawal, less \$25 for each trading day |
| **End** | The balance reaches the floor, or the firm moves the account to live trading |

These four numbers are enough because everything that happened before today matters only through them. The peak sets the floor, the good days decide when a payout is allowed, and the payouts taken set the chance of being moved to live trading.

### Chance of winning a trade

With no skill, the chance of reaching a target before a stop depends only on their distances. Risking \$600 to make \$2,000 wins 600 / 2,600 = 23% of the time. The strategy adds its edge, and costs are taken off:

$$p = \frac{\text{risk}}{\text{risk} + \text{target}} + \text{edge} \times \min\left(1, \frac{\text{target}}{\text{risk}}\right) - \text{costs}$$

The edge shrinks for small targets because real trades with small targets showed almost none.

### Value of a state

The value $V_k(s)$ is what an account is worth in dollars after $k$ payouts, in state $s$, if every later decision is the best one:

$$V_k(s) = \max\left\lbrace \max_{\text{risk, target}} \big[\, p\,V_k(s_{\text{win}}) + (1-p)\,V_k(s_{\text{loss}}) - 25 \,\big],\ \ \max_{w} \big[\, 0.9\,w + q_{k+1}\,V_{k+1}(s_{\text{after}}) \,\big] \right\rbrace$$

The first part is the best trade and the second is the best withdrawal $w$. A closed account is worth zero.

**The number of payouts is uncertain.** Five is the most the plan allows, but the firm can move an account to live trading sooner. The model uses a chance $q$ of keeping the account after each payout and counts a move to live as worth nothing:

| After payout | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|
| Chance of keeping the account, $q$ | 100% | 60% | 30% | 30% | 0% |

These chances are judgments, not published figures. They change the value of an account more than the way it is traded: if every account could reach all five payouts, the average cash would be \$597 instead of \$513.

### Solving it

The solution uses two methods.

- **Backward induction over the payouts.** Nothing follows the fifth payout, so that stage is solved first. Its values feed the fourth, and so on back to a new account.
- **Value iteration within each stage.** The number of days is open-ended, so a state's value depends on states that have not been solved yet. Every value starts at zero, the equation is applied to every state, and this repeats until nothing changes.

### Example

A new account where every trade wins, using half the measured edge:

| Day | Balance | Good days | Payouts taken | Value | Best choice |
|---|---|---|---|---|---|
| 1 | \$0 | 0 | 0 | \$359 | Risk \$600 to make \$2,000 |
| 2 | \$2,000 | 1 | 0 | \$1,184 | Risk \$400 to make \$100 |
| 3 to 5 | \$2,100 to \$2,300 | 2 to 4 | 0 | \$1,276 to \$1,456 | Risk \$400 to make \$100 |
| 6 | \$2,400 | 5 | 0 | \$1,543 | Withdraw \$1,000 |
| 7 | \$1,400 | 0 | 1 | \$643 | Start building again |

On day 1 the trade wins 24.3% of the time and leads to a state worth \$1,184. A loss leads to one worth \$127:

$$0.243 \times 1{,}184 + 0.757 \times 127 - 25 \approx 359$$

On day 6 the withdrawal pays \$900 and the account always continues after a first payout: $900 + 1.0 \times 643 = 1{,}543$.

The plan has two phases:

- **One large trade first.** The most it can lose is \$600 whatever the target, and one big win fixes the floor at \$100. A series of small wins would drag the floor up behind the balance.
- **Small, likely trades after that.** The payout is capped, so once the balance is high enough the account needs good days, not more profit. Risking \$400 to make \$100 wins about 80% of the time, so the five days go by faster. That is worth something only because each day has a cost: with no day cost, the solver trades as small as it can and an account lasts about 155 days instead of 6.

## End result

The solver produces a plan for every state and the value of a new account. Together with the evaluation, that prices the full cycle:

$$\text{profit per evaluation} = \text{pass rate} \times \text{funded payouts} - \text{evaluation price}$$

**What the solver expects** from one new funded account, for three assumptions about the edge:

| Edge assumed | None | Half of measured | All of measured |
|---|---|---|---|
| Average cash | \$467 | \$513 | \$567 |
| Chance of at least one payout | 31% | 33% | 35% |
| Average days | 5.9 | 6.2 | 6.6 |

The plan that is traded uses half of the measured edge, because live results are usually weaker than a backtest.

**What happened on real days.** All five accounts were replayed through evaluations and funded accounts, June 2021 to December 2026. The move to live trading is random, so the numbers are averages of 20 runs.

| | Opening candle | 95% range | Random direction |
|---|---|---|---|
| Evaluations bought | 929 | | 1,005 |
| Funded accounts | 389 | | 370 |
| Cash per funded account | \$553 | \$462 to \$643 | \$477 |
| Paid at least once | 33.9% | 28.8% to 39.0% | 30.9% |
| Profit per evaluation, after its price | \$173 | \$122 to \$229 | \$116 |

The replay came out above the solver's \$513, and \$513 is inside the range. Two in three funded accounts are never paid, so the average rests on the third that are.

Random entries also show a profit. Most of the result comes from the account rules: the loss on an account stops at its fee, while a payout can be many times larger. The entry rule adds about \$56 per evaluation.

<!-- OUT-OF-SAMPLE SECTION GOES HERE once pfa/oos_test.py is written and its numbers match. -->

### If the assumptions are worse

| Change | Pass rate | Cash per funded account | Profit per evaluation |
|---|---|---|---|
| As above | 41.4% | \$553 | \$173 |
| Targets fill only when price trades one tick beyond | 41.0% | \$549 | \$168 |
| Twice the slippage on stops | 41.2% | \$551 | \$169 |
| Stop at 12.5% of the range | 41.1% | \$541 | \$163 |
| Stop at 17.5% of the range | 41.6% | \$498 | \$155 |
| Every account moved to live after its second payout | 41.4% | \$461 | \$136 |
| Every account moved to live after its first payout | 41.4% | \$303 | \$69 |

The firm's decision about live trading matters far more than fills or costs.

## Limitations

- **Selection.** The entry rule was designed on 2005 to 2020 data, but the NQ years were examined many times and the stop width was set after seeing some of those results. Live pass rates are expected to be lower than the replay, around 39% to 41%.
- **The edge in the plan.** It was measured on the same days as the replay. Using half of it softens this but does not remove it.
- **Accounts move together.** All five trade in the same direction each day, so they tend to win and lose together.
- **Fills.** A target counts as filled when the price touches it. When one bar touches both the stop and the target, the stop is counted.
- **Trades end at 15:59.** The solver treats every trade as a win or a loss. On real days about one in nine of the \$2,000 targets reaches neither level by the close.
- **Firm rules.** Payouts are assumed to be approved, the chances of being moved to live trading are estimates, and the rules can change. Even random entries look profitable under these assumptions, so real accounts are probably worth less than the model says. The solver does not track the net gain since the last payout. In the replay that rule delayed about 4% of payout requests. The daily loss limit still has to be confirmed.

## Running it

Python 3.10 or later.

```bash
pip install -r requirements.txt
python -m pfa.stack        # the full cycle against coin flips, past 1 and 5 years
python -m pfa.stop_study   # pass rate by stop width
```

Both need `Rules/data/NQ_1m_backadj.parquet`, built from Databento files by `Rules/data/Parquet Converter.ipynb`. The charts are in `Master Analysis/Opening Candle.ipynb`. The exact pass rate needs no price data:

```python
from pfa.eval_replay import load_rules
from pfa.mdp import pass_probability

print(pass_probability(load_rules()))   # (pass rate, average days)
```

## Repository layout

```
pfa/                     The current model
  data.py                load the bars and split them into sessions
  entries.py             entry rules: opening candle, coin flip, previous strategy
  bracket.py             which level a trade hits first
  eval_replay.py         evaluation policy, replay and confidence ranges
  mdp.py                 exact evaluation pass rate
  funded.py              funded account MDP
  stack.py               five accounts through evaluation and funded stages, coin flip comparison
  stop_study.py          fixed stops against stops that follow the daily range
Master Analysis/         notebook with the results and charts
configs/                 the firm's rules
figures/                 README figures
tests/                   tests (to be written)
Rules/                   earlier backtest, strategies and the data converter
Funded/                  first funded model (fixed risk, 884 trades)
docs/                    method notes for the first model
Superseded/              earlier versions, including the first README
```
