# Optimal control of a prop-firm trading account

Futures evaluation firms, often called "prop firms," give traders who pass a test a funded account, usually simulated, and share the profits. The account closes if its balance falls a fixed amount below its highest point. That floor rises with every new high, so two accounts with the same balance can need different trades. The trader can withdraw only after enough good days.

This project treats the account as a stochastic control problem: **given the rules, how much should each trade risk, how far should it aim, and when should the trader withdraw?**

- **State.** The balance alone is not Markov, because the floor depends on the highest balance so far. Adding that running peak to the state fixes this, the same step used to price lookback and barrier options. The account itself behaves like a knock-out contract: it ends when it touches the floor.
- **Solution.** A Markov decision process with 3,348 states for each of five withdrawal stages, solved by backward induction across the stages and value iteration inside each one.
- **Checks.** The simulator is compared with an exact probability calculation, and the solver's forecasts with a replay on five and a half years of one-minute futures prices.

The entry rule is deliberately simple and could be replaced by another. The subject is the nature of these accounts.

## The account

The rules are those of the Lucid Trading 25K Flex plan. A trader first passes an evaluation and then receives a funded account. Dollar amounts are measured from the starting balance.

| Rule | Evaluation | Funded account |
|---|---|---|
| Goal | Reach +\$1,250 | Withdraw profits (payouts) |
| Maximum loss | \$1,000 below the highest end-of-day balance | Same |
| Lock | The floor stops at +\$100 once the peak reaches +\$1,100 | Same |
| Consistency | Best day at most 50% of total profit | None |
| Daily loss limit | \$600, an optional setting that the model assumes is on | Same |
| Payout size | None | Half the profit, from \$500 to \$1,000, of which the trader keeps 90% |
| Needed for each payout | None | Five days of at least \$100, and a net gain since the last payout |
| Number of payouts | None | At most five, after which the firm may move the account to live trading |

Five accounts are traded side by side. Each takes one trade per day, at a different time, and never in opposite directions, which the firm bans as hedging.

## The funded account as a Markov decision process

I learned the theory by working through a small example by hand, from the Markov property to the Bellman equation and backward induction. Those notes are in [MDP Theory and Validation](Master%20Analysis/MDP%20Theory%20and%20Validation.ipynb).

<p align="center">
  <img src="figures/funded_mdp.svg" width="860" alt="The funded account as a Markov decision process: state, action, outcome, value and end result">
  <br>
  <sub><b>Figure 1.</b> The funded account model, with the Lucid 25K Flex rules and the model's current settings.</sub>
</p>

| Part | In this project |
|---|---|
| **State** | Balance, highest balance (the peak), good days since the last payout, and payouts taken |
| **Action** | Trade, choosing one of 135 pairs of risk and target, or withdraw |
| **Transition** | A win or a loss moves the balance, peak and good days. A withdrawal lowers the balance, restarts the good days and adds one to the payouts taken |
| **Reward** | 90% of each withdrawal, less a cost of \$25 for each trading day |
| **End** | The balance reaches the floor, or the firm moves the account to live trading |

These four numbers are enough because everything that happened before today matters only through them. The peak sets the floor, the good days decide when a payout is allowed, and the payouts taken set the chance that the account continues.

### Chance of winning a trade

A price with no direction reaches a target before a stop with a probability that depends only on the two distances. Risking \$600 to make \$2,000 wins 600 / 2,600 = 23% of the time. The entry rule adds an edge, and costs are taken off:

$$p = \frac{\text{risk}}{\text{risk} + \text{target}} + \text{edge} \times \min\left(1, \frac{\text{target}}{\text{risk}}\right) - \text{costs}$$

The edge shrinks for small targets because real trades with small targets showed almost none.

### Value of a state

The value $V_k(s)$ is what an account is worth after $k$ payouts, in state $s$, if every later decision is the best one:

$$V_k(s) = \max\left\lbrace \max_{\text{risk, target}} \big[\, p\,V_k(s_{\text{win}}) + (1-p)\,V_k(s_{\text{loss}}) - c \,\big],\ \ \max_{w} \big[\, 0.9\,w + q_{k+1}\,V_{k+1}(s_{\text{after}}) \,\big] \right\rbrace$$

The first part is the best trade and the second is the best withdrawal $w$. A closed account is worth zero, and $c$ is the cost of a day.

**The number of payouts is uncertain.** Five is the most the plan allows, but the firm can move an account to live trading sooner. The model uses a chance $q$ of keeping the account after each payout and counts a move to live as worth nothing:

| After payout | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|
| Chance of keeping the account, $q$ | 100% | 60% | 30% | 30% | 0% |

These chances are my estimates, not published figures.

### Solving it

- **Backward induction over the payouts.** The number of payouts taken only goes up. Nothing follows the fifth, so that stage is solved first. Its values feed the fourth, and so on back to a new account.
- **Value iteration within each stage.** The balance can move both ways and the number of days is open-ended, so a state's value depends on states that have not been solved yet. Every value starts at zero, the equation is applied to every state, and this repeats until nothing changes.

## What the solution looks like

A new account where every trade wins:

| Day | Balance | Good days | Payouts taken | Value | Best choice |
|---|---|---|---|---|---|
| 1 | \$0 | 0 | 0 | 359 | Risk \$600 to make \$2,000 |
| 2 | \$2,000 | 1 | 0 | 1,184 | Risk \$400 to make \$100 |
| 3 to 5 | \$2,100 to \$2,300 | 2 to 4 | 0 | 1,276 to 1,456 | Risk \$400 to make \$100 |
| 6 | \$2,400 | 5 | 0 | 1,543 | Withdraw \$1,000 |
| 7 | \$1,400 | 0 | 1 | 643 | Start building again |

On day 1 the trade wins 24.3% of the time and leads to a state worth 1,184. A loss leads to one worth 127:

$$0.243 \times 1{,}184 + 0.757 \times 127 - 25 \approx 359$$

On day 6 the trader keeps 900 of the withdrawal, and the account always continues after a first payout: $900 + 1.0 \times 643 = 1{,}543$.

The plan has two phases, and the trailing floor explains both:

- **One large trade while the floor still trails.** The most it can lose is \$600 whatever the target, and one big win fixes the floor at +\$100. A series of small wins would drag the floor up behind the balance.
- **Small, likely trades after the lock.** The payout is capped, so once the balance is high enough the account needs good days, not more profit. Risking \$400 to make \$100 wins about 80% of the time.

The second phase depends on the cost of a day. Without one, the solver trades as small as it can, and an account lasts about 154 days instead of 6.

## Data and entry rule

The data are 1-minute bars for NQ (Nasdaq-100 E-mini futures) from Databento, from June 28, 2021 to December 18, 2026. Each session uses the contract that traded the most volume in the session before it, so the choice never looks ahead. Prices before each roll are shifted by the gap between the two contracts, which removes the jumps. After dropping half days, 1,366 regular sessions remain. 

The entry rule is the following:

1. Measure the first 10-minute candle, 9:30 to 9:40 New York time.
2. If its body is more than 20% of its range, trade in its direction. Otherwise skip the day, about one day in five.
3. Enter the first account at 9:40, then one more every 15 minutes until 10:40, all in the same direction.
4. Set the stop at 15% of the average daily range over the previous 20 days. Each trade exits at its stop, at its target, or at 15:59.

**Position size.** The amount at risk is fixed and the number of contracts changes with volatility:

$$\text{micros} = \left\lfloor \frac{\text{risk}}{0.15 \times \text{20-day range} \times 2} \right\rfloor$$

One micro contract moves \$2 per point. On December 10, 2026 the 20-day range was 621 points, so \$600 of risk meant 3 micros. Rounding down to whole contracts put the stop at 100 points.

Scaling the stop mattered most in fast markets. When the 20-day range was above 300 points, evaluations with the 15% stop passed about 46% of the time, against 39% with a fixed 30-point stop. The exact share matters much less: every width from 12.5% to 17.5% gave a similar pass rate.

**Edge.** The edge is how much more often a trade wins than the fair odds above imply. Across 5,495 backtested trades it is **+2.9 percentage points** (95% CI: +1.2 to +4.6), or about three extra wins per 100 trades. The solver uses half of this (about +1.45 points), because live results are usually weaker than backtests.

> **Not yet validated:** This edge was measured in-sample. The strategy has not been tested on out-of-sample data, so the edge may shrink or disappear on unseen trades.

## Does the model hold up?

### The evaluation, solved exactly

The evaluation follows a fixed policy. Each trade risks the smaller of \$600 and the room above the floor, and targets the smaller of \$625 and what is still needed to pass. With the policy fixed, the evaluation is a **Markov chain**, and its pass rate can be calculated from the rules alone. `pfa/mdp.py` spreads the probability across every possible balance until each account has passed or failed.

This gives an exact number to compare the simulator with:

| | Exact calculation | Replay on real prices |
|---|---|---|
| Random direction, same days and times | 37.0% | 37.1% (average of 1,000 runs) |
| Opening candle | 41.8% | 41.4% (95% range 38.4% to 44.4%) |

None of the 1,000 random runs passed as often as the opening candle. Single years are noisier:

| Year started | 2021 (from July) | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|
| Pass rate | 33.3% | 43.2% | 41.6% | 38.5% | 44.3% | 42.7% |
| Evaluations | 135 | 331 | 327 | 327 | 318 | 302 |

### The solver against closed-form answers

With fair odds and no costs, parts of the problem have exact solutions:

| Test | Exact | Solver |
|---|---|---|
| Gambler's ruin: gain \$1,000 before losing \$1,000 | 1/2 | 50.000% |
| Trailing floor: reach the lock in \$50 steps | (20/21)^22 = 34.185% | 34.185% |

In the second test every new high starts a race between one step up and twenty steps down. The step up wins with probability 20/21, and reaching the lock takes 22 of them.

The first check also runs in `tests/test_core.py`. Both are derived and run in `Master Analysis/MDP Theory and Validation.ipynb`.

### The funded account, replayed

The solver's forecast for a new account, next to a replay of its plan on real days, June 2021 to December 2026:

| | Solver forecast | Replay | Replay with random direction |
|---|---|---|---|
| Reach a first payout | 32.7% | 33.9% (95% range 28.8% to 39.0%) | 30.9% |
| Payouts per account | 0.58 | 0.63 | 0.54 |
| Days an account lasts | 6.2 | 6.6 | 6.2 |

A move to live trading is random, so the replay is an average over repeated runs, with about 370 to 390 funded accounts in each.

The random column is close to the others. Most of the result comes from the rules and how the account is managed, and a smaller part from the entry rule.

### Losses inside a trade

The first version of the model scored each trade by its closing result. A trade could touch the loss limit, recover, and still count as a win. Counting those trades as breaches lowered the chance of a first payout from 37% to 34% in that version. To reproduce it, run `run_prelock.py` in `Funded/` with the environment variable `USE_MAE` set to 0 and then 1. In the current model a trade never risks more than the room above the floor, and a bar that touches both the stop and the target counts as a stop.

### Changing the assumptions

| Change | Evaluation pass rate | Reach a first payout | Payouts per account |
|---|---|---|---|
| As above | 41.4% | 33.9% | 0.63 |
| Stop at 12.5% of the range | 41.1% | 33.8% | 0.61 |
| Stop at 17.5% of the range | 41.6% | 29.8% | 0.57 |
| Every account moved to live after its second payout | 41.4% | 33.2% | 0.53 |
| Every account moved to live after its first payout | 41.4% | 36.0% | 0.36 |

The plan is solved again for the last two rows. The chance of continuing after a payout matters more than the stop width.

## Limitations

- **Selection.** The entry rule was designed on 2005 to 2020 data, but the NQ years were examined many times and the stop width was set after seeing some of those results. Live pass rates are expected to be lower than the replay, around 39% to 41%.
- **The edge in the plan.** It was measured on the same days as the replay. Using half of it softens this but does not remove it.
- **Accounts move together.** All five trade in the same direction each day, so they tend to win and lose together.
- **Fills.** A target counts as filled when the price touches it.
- **Trades end at 15:59.** The solver treats every trade as a win or a loss. On real days about one in nine of the \$2,000 targets reaches neither level by the close.
- **Firm rules.** Payouts are assumed to be approved, the chances of continuing are estimates, and the rules can change. The solver does not track the net gain since the last payout. In the replay that rule delayed about 4% of payout requests.

## Running it

Python 3.10 or later.

```bash
pip install -r requirements.txt
python -m pytest tests     # no price data needed
python -m pfa.stack        # evaluation and funded stages against random entries
python -m pfa.stop_study   # pass rate by stop width
```

The last two need `Rules/data/NQ_1m_backadj.parquet`, built from Databento files by `Rules/data/Parquet Converter.ipynb`. The charts are in `Master Analysis/Opening Candle.ipynb`. The exact pass rate needs no price data:

```python
from pfa.eval_replay import load_rules
from pfa.mdp import pass_probability

print(pass_probability(load_rules()))   # (pass rate, average days)
```

## Repository layout

```
pfa/                     The current model
  funded.py              funded account MDP and its solver
  mdp.py                 exact evaluation pass rate
  eval_replay.py         evaluation policy, replay and confidence ranges
  stack.py               five accounts through both stages, random-entry comparison
  entries.py             entry rules: opening candle, random direction, previous strategy
  bracket.py             which level a trade hits first
  stop_study.py          fixed stops against stops that follow the daily range
  data.py                load the bars and split them into sessions
tests/                   checks against closed-form answers
Master Analysis/         results and charts, and my MDP notes with the solver checks
configs/                 the firm's rules
figures/                 README figures
Rules/                   earlier backtest, strategies and the data converter
Funded/                  first funded model (fixed risk, 884 trades)
docs/                    method notes for the first model
Superseded/              earlier versions, including the first README
```
