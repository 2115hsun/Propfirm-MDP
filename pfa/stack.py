"""Five accounts, one trade each per day.

    python -m pfa.stack

Each account takes the next trade in line. With the opening candle, all trades on a day go the same
direction, so they can overlap. Any other source waits for the last trade to close, so two accounts
are never long and short together, which Lucid bans as hedging.
"""

import json
import math
from collections import deque
from dataclasses import dataclass

import pandas as pd
import numpy as np

from .bracket import resolve
from .data import ROOT, load_bars, sessions
from .eval_replay import (TICK, block_bootstrap, floor_at, load_rules, monthly,
                          next_order, pass_rate)
from .funded import FundedPlan, contract_size, floor_of, load_funded_rules, trade_cost
from .entries import LAST_ENTRY, DayCoin, OpeningCandle, measure_edge, stop_widths

DAY_COST = 25            # about what one slot earns per day with no edge
EDGE_KEPT = 0.5          # share of the measured edge the funded plan relies on

@dataclass # initialize account state
class Account:
    start: pd.Timestamp = None  # first day it traded
    funded: bool = False        # False = evaluation account, True = funded account
    balance: float = 0.0        # current account balance
    peak: float = 0.0           # highest EOD balance 
    best_day: float = 0.0       # best single day PnL
    good_days: int = 0          # number of $100+ trading days since last payout (or none if no payout yet)
    paid: int = 0               # payouts taken
    cash: float = 0.0           # your share of them
    days: int = 0
    cycle_start: float = 0.0    # balance right after the last payout

# Round the stop down so we never risk more than intended, and the target up to ensure we reach it
def place(day, minute, direction, risk, target, dollars_per_point, fee, slip_ticks=1):
    """Send one bracket order. Returns the trade as a dict."""
    stop_pts = max(TICK, math.floor(risk / dollars_per_point / TICK) * TICK)
    target_pts = max(TICK, math.ceil((target + fee) / dollars_per_point / TICK) * TICK)
    fill = resolve(day, minute, direction, stop_pts, target_pts) # Find out which level the price touched first 
    pnl = fill.points * dollars_per_point - fee
    if fill.outcome == "stop": # Only stops slip, because TP are limit orders, so they fill at their intended price
        pnl -= slip_ticks * TICK * dollars_per_point
    return dict(day=day.day, minute=minute, direction=direction, stop_pts=stop_pts,
                target_pts=target_pts, outcome=fill.outcome, points=fill.points,
                pnl=pnl, closed=minute + fill.bars_held)


def trade_eval(acct, day, minute, direction, rules, width):
    """One day in an eval. Returns the trade and "pass", "fail" or None (still open)."""
    risk, target = next_order(acct.balance, acct.peak, acct.best_day, rules) # Smaller of $600 and the room left, so size drops by itself after a loss
    # Fewer micros when the market moves more, so the risk stays about $600
    dollars_per_point = float(contract_size(risk, width, most=rules.max_micros))
    fee = float(trade_cost(dollars_per_point)[0])
    trade = place(day, minute, direction, risk, target, dollars_per_point, fee)
    acct.balance += trade["pnl"]
    acct.best_day = max(acct.best_day, trade["pnl"])
    acct.days += 1
    if acct.balance <= floor_at(acct.peak, rules): # Check the floor before updating the peak
        return trade, "fail"
    acct.peak = max(acct.peak, acct.balance)
    if acct.balance >= rules.target and acct.best_day / rules.consistency <= acct.balance: # Pass = target reached and best day is at most half of the total profit
        return trade, "pass"
    return trade, None


def trade_funded(acct, day, minute, direction, plan, width, rng): # Ask the solved plan what to do from this balance, peak and good-day count
    """One day in a funded account, payout request first. Returns the trade and "closed" or None."""
    rules = plan.rules
    risk, target, ask = plan.order(acct.balance, acct.peak, acct.good_days, acct.paid)
    if ask and acct.balance > acct.cycle_start: # Lucid also needs a net gain since the last payout # Take the payout: keep 90%, lower the balance, restart the good days count. 
        acct.cash += rules.split * ask
        acct.balance -= ask
        acct.paid += 1
        acct.good_days = 0
        acct.cycle_start = acct.balance 
        acct.peak = max(acct.peak, rules.lock_peak)      # the first payout locks the floor
        if acct.paid == rules.payouts: # Last payout allowed, so the account is finished without further trading
            return None, "closed"
        if rng.random() >= plan.stay[acct.paid - 1]: # moved to live, so the account is finished
            return None, "closed"
        risk, target, _ = plan.order(acct.balance, acct.peak, acct.good_days, acct.paid)

    most = 10 if acct.balance < 1000 else 20     # Lucid's limit until you're up $1,000
    dollars_per_point = float(contract_size(risk, width, most))
    trade = place(day, minute, direction, risk, target, dollars_per_point,
                  float(trade_cost(dollars_per_point)[0]))
    acct.balance += trade["pnl"]
    acct.good_days += trade["pnl"] >= rules.good_day_min
    acct.days += 1
    if acct.balance <= floor_of(acct.peak, rules):
        return trade, "closed"
    acct.peak = max(acct.peak, acct.balance)
    return trade, None


def run_stack(days, source, rules, plan=None, accounts=5, last_entry=LAST_ENTRY, share=0.15, seed=0):
    """Trade the stack through every day. Returns (trades, evals, funded) tables.

    A finished eval is replaced by a new one the next day. With a funded plan, an eval that
    passes becomes a funded account in the same slot. Without one, only evals are traded.
    """
    line = deque(Account() for _ in range(accounts)) # five accounts in the stack
    trades, evals, funded = [], [], []
    widths = stop_widths(days, share)            # each day's stop distance
    rng = np.random.default_rng(seed)            # for the chance of being moved to live

    for day in days:
        if day.day not in widths:                # the first 20 days have no range history
            continue
        width = widths[day.day]
        minute, traded = 0, 0

        for slot in range(accounts):
            entry = source.next_entry(day, minute)
            if entry is None or entry[0] > last_entry:
                break
            acct = line[slot]
            acct.start = acct.start or day.day 
            if acct.funded:
                trade, status = trade_funded(acct, day, *entry, plan, width, rng)
            else:
                trade, status = trade_eval(acct, day, *entry, rules, width)
            traded += 1

            if trade:
                trades.append(trade | {"funded": acct.funded})
                # Same-direction trades can overlap, so look for the next entry right away.
                # Otherwise wait for this trade to close, or two accounts could be long and short.
                minute = entry[0] + 1 if source.overlap else trade["closed"]
            if status: # Define account status and save the result, and reset the account if necessary
                row = {"start": acct.start, "status": status, "days": acct.days}
                if acct.funded:
                    funded.append(row | {"payouts": acct.paid, "cash": acct.cash})
                else:
                    evals.append(row)
                line[slot] = Account(funded=(status == "pass" and plan is not None)) # Reset the account for the next round, ONE AT A TIME
        line.rotate(-traded)

    return pd.DataFrame(trades), pd.DataFrame(evals), pd.DataFrame(funded)


def full_cycle(days, source, rules, plan, price, seed=0):
    """One run of the whole cycle: evals, funded accounts and payouts."""
    evals_only = run_stack(days, source, rules)[1]        # all five slots on evals, the bigger sample
    _, evals, funded = run_stack(days, source, rules, plan, seed=seed)
    return {"pass rate": pass_rate(evals_only),
            "cash per funded account": funded["cash"].mean(),
            "paid at least once": (funded["payouts"] > 0).mean(),
            "profit per eval": funded["cash"].sum() / len(evals) - price}


def compare(days, rules, plan, price, runs=100):
    """The opening candle against coin flips on the same days, times and sizes.

    Returns a summary table and the coin flip runs. The opening candle is also run many times,
    because being moved to live is random.
    """
    rule = pd.DataFrame([full_cycle(days, OpeningCandle(), rules, plan, price, i) for i in range(runs)])
    coin = pd.DataFrame([full_cycle(days, DayCoin(i), rules, plan, price, i) for i in range(runs)])
    table = pd.DataFrame({"opening candle": rule.mean(), "coin flip": coin.mean(),
                          "coins as good": (coin >= rule.mean()).mean()})
    return table, coin


def last_years(days, years):
    """The most recent years, plus the 20 days before them that the range needs."""
    start = days[-1].day - pd.DateOffset(years=years)
    first = next(i for i, day in enumerate(days) if day.day > start)
    return days[max(0, first - 20):]


def main():
    path = ROOT / "configs" / "lucid_flex_25k.json"
    price = json.loads(path.read_text())["price"]
    cost = price["with_code"] + price["consistency_50_addon"]
    rules = load_rules(path=path)

    days = sessions(load_bars())
    trades, evals, _ = run_stack(days, OpeningCandle(), rules)
    edge, error = measure_edge(trades)
    plan = FundedPlan(load_funded_rules(path), edge=EDGE_KEPT * edge, day_cost=DAY_COST)
    low, high = block_bootstrap(monthly(evals))
    print(f"{len(days):,} days, {days[0].day.date()} to {days[-1].day.date()}, eval price ${cost:.2f}")
    print(f"edge per trade  {edge:+.1%} (95% range {edge - 1.96 * error:+.1%} to {edge + 1.96 * error:+.1%})")
    print(f"pass rate       {pass_rate(evals):.1%} (95% range {low:.1%} to {high:.1%})")
    for years in (1, 5):
        table, _ = compare(last_years(days, years), rules, plan, cost)
        print(f"\npast {years} year(s)\n{table.round(3)}")


if __name__ == "__main__":
    main()
