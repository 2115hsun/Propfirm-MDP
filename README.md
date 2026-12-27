# Trading prop firm accounts as a stochastic control problem

> **Draft, December 27, 2026.** The project is being rebuilt around a simpler entry rule and a new funded account model. The evaluation results below are current. The funded results are provisional until the full replay is rerun (see [Status](#status)). The first version of this README is in [`Superseded/README_first_model.md`](Superseded/README_first_model.md).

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
| Needed for each payout | None | Five days of at least \$100 |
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

### Does it beat a coin flip?

The comparison uses the same days, times and sizes with a random direction. Each trade risks \$600 to make \$625, after fees and slippage. The coin wins slightly less than half the time because the target is farther than the stop, and a bar that touches both counts as a loss.

| Year | Opening candle | Coin flip | Difference |
|---|---|---|---|
| 2021 (from July) | 45.5% | 48.4% | −2.9 |
| 2022 | 52.9% | 49.0% | +3.9 |
| 2023 | 51.6% | 48.5% | +3.1 |
| 2024 | 50.8% | 48.9% | +1.9 |
| 2025 | 52.3% | 47.8% | +4.6 |
| 2026 | 51.9% | 48.9% | +3.0 |
| **All** | **51.4%** | **48.6%** | **+2.8** (95% range +1.1 to +4.5) |

The edge is small: about three extra wins per 100 trades. No single year proves it, and quarters with no edge are normal.

## Stage 1: the evaluation

The evaluation follows a fixed policy rather than an optimized one. Each trade risks the smaller of \$600 and the room above the floor, and targets the smaller of \$625 and what is still needed to pass.

Because the policy is fixed, the evaluation is a **Markov chain**. Its pass rate can be calculated exactly from the rules, with no price data: `pfa/mdp.py` spreads the probability across every possible balance until each account has passed or failed. With no edge, the exact pass rate is 37.0%, in about three trades.

Replayed on real days, June 2021 to December 2026:

| Entry rule | Pass rate | 95% range |
|---|---|---|
| **Opening candle** | **41.4%** | 38.4% to 44.4% |
| Random direction, same days and times | 37.2% | 36.6% to 37.8% |
| Previous strategy (`dual_kernel_v2`) | 37.1% | 35.3% to 39.0% |

- **The replay agrees with the exact calculation.** Random entries pass 37.2% of the time on real prices, against 37.0% in theory.
- **It is fast enough.** Over the past five years a passing evaluation took about 3.9 trading days on average, counting skipped days.
- **It held on other markets.** On 2005 to 2020 data for three US indexes, the rule passed 40.0% (Nasdaq-100), 41.3% (S&P 500) and 40.7% (Russell 2000), against 37.0% to 37.3% for a coin flip. The rule was designed on this period, so this is a consistency check and not a clean test.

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
| **State** | Balance, highest balance (the peak), and good days since the last payout: 3,348 states |
| **Action** | Trade, choosing one of 135 pairs of risk and target, or withdraw |
| **Transition** | A win or a loss moves the balance, peak and good days. A withdrawal lowers the balance and restarts the good days |
| **Reward** | 90% of each withdrawal, less \$25 for each trading day |
| **End** | The balance reaches the floor, or the firm moves the account to live trading |

These three numbers are enough because everything that happened before today matters only through them. The peak is needed because it sets the floor, and the good days are needed because they decide when a payout is allowed.

### Chance of winning a trade

With no skill, the chance of reaching a target before a stop depends only on their distances. Risking \$600 to make \$2,000 wins 600 / 2,600 = 23% of the time. The strategy adds its edge, and costs are taken off:

$$p = \frac{\text{risk}}{\text{risk} + \text{target}} + \text{edge} \times \min\left(1, \frac{\text{target}}{\text{risk}}\right) - \text{costs}$$

The edge shrinks for small targets because real trades with small targets showed almost none.

### Value of a state

The value $V(s)$ of a state is what the account is worth from there, in dollars, if every later decision is the best one:

$$V(s) = \max\left\lbrace \max_{\text{risk, target}} \big[\, p\,V(s_{\text{win}}) + (1-p)\,V(s_{\text{loss}}) - 25 \,\big],\ \ \max_{w} \big[\, 0.9\,w + q\,V(s_{\text{after}}) \,\big] \right\rbrace$$

The first part is the best trade and the second is the best withdrawal $w$. A closed account is worth zero.

**The number of payouts is uncertain.** Five is the most the plan allows, but the firm can move an account to live trading sooner. The model gives each account a chance $q = 0.7$ of continuing after a payout and counts the move to live as worth nothing. The 0.7 is an assumption. Values of 0.5 and 0.9 give nearly the same result.

### Solving it

Each state's value depends on the value of the states after it, so the values cannot be filled in directly. **Value iteration** starts every value at zero, applies the equation to every state, and repeats until nothing changes. On the first pass only the states that can withdraw are worth anything. Each later pass carries that value back by one more day.

### Example

A new account where every trade wins, using half the measured edge (provisional):

| Day | Balance | Good days | Value | Best choice |
|---|---|---|---|---|
| 1 | \$0 | 0 | \$322 | Risk \$600 to make \$2,000 |
| 2 | \$2,000 | 1 | \$1,081 | Risk \$400 to make \$100 |
| 3 to 5 | \$2,100 to \$2,300 | 2 to 4 | \$1,166 to \$1,329 | Risk \$400 to make \$100 |
| 6 | \$2,400 | 5 | \$1,406 | Withdraw \$1,000 |
| 7 | \$1,400 | 0 | \$723 | Start building again |

On day 1 the trade wins 24.2% of the time and leads to a state worth \$1,081. A loss leads to one worth \$113:

$$0.242 \times 1{,}081 + 0.758 \times 113 - 25 = 322$$

The plan has two phases:

- **One large trade first.** The most it can lose is \$600 whatever the target, and one big win fixes the floor at \$100. A series of small wins would drag the floor up behind the balance.
- **Small, likely trades after that.** The payout is capped, so once the balance is high enough the account needs good days, not more profit. Risking more than the target does not raise the expected cash. It gets there one to two days sooner.

## End result

The solver produces a plan for every state and the value of a new account. Together with the evaluation, that prices the full cycle:

$$\text{profit per evaluation} = \text{pass rate} \times \text{funded payouts} - \text{evaluation price}$$

Provisional average cash per funded account, from the solver at half the measured edge:

| If the firm allows | 2 payouts | 3 payouts | 5 payouts |
|---|---|---|---|
| Cash per funded account | \$456 | \$535 | \$592 |

These are averages. In the same solve, about one funded account in three is ever paid. The final numbers will come from replaying the five accounts on real days, with ranges and with no, half and full edge.

## Limitations

- **Selection.** The entry rule was designed on 2005 to 2020 data, but the NQ years were examined many times and the stop width was set after seeing some of those results. Live pass rates are expected to be lower than the replay, around 39% to 41%.
- **Accounts move together.** All five trade in the same direction each day, so they tend to win and lose together.
- **Fills.** A target counts as filled when the price touches it. Requiring one more tick lowers the five-year pass rate from 41.9% to 41.6%. When one bar touches both the stop and the target, the stop is counted.
- **Trades end at 15:59.** The solver treats every trade as a win or a loss. On real days about one in ten of the \$2,000 targets reaches neither level by the close.
- **Firm rules.** Payouts are assumed to be approved, and the rules can change. The daily loss limit still has to be confirmed.

## Status

| Part | State |
|---|---|
| Data, trade resolution, evaluation replay, exact pass rate | Done |
| Entry rule (`OpeningCandle` in `pfa/entries.py`) | Done |
| Sizing from the 20-day range | In progress |
| Funded model as described above | In progress. The code in `pfa/funded.py` still solves the earlier version, with five separate payout stages |
| Five-account replay with overlapping trades (`pfa/stack.py`) | To do. The opening candle results above came from a test version of this step |
| Robustness checks on the funded results, tests, saved runs and figures | To do |

## Running it

Python 3.10 or later.

```bash
pip install -r requirements.txt
python -m pfa.stack        # replays the coin flip and the previous strategy (needs the price data)
```

The replay needs `Rules/data/NQ_1m_backadj.parquet`, built from Databento files by `Rules/data/Parquet Converter.ipynb`. The exact pass rate needs no price data:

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
  stack.py               five accounts through evaluation and funded stages
configs/                 the firm's rules
figures/                 README figures
tests/                   tests (to be written)
Rules/                   earlier backtest, strategies and the data converter
Funded/                  first funded model (fixed risk, 884 trades)
docs/                    method notes for the first model
Superseded/              earlier versions, including the first README
```
