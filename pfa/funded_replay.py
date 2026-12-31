"""Funded accounts traded with one big trade at a time.

A funded account risks up to the daily loss limit to jump straight to the balance that allows the full
payout. If it loses, it risks the room that is left the next day. The full-risk trade can move its stop to
breakeven (see with_breakeven). A trade closed there is taken again the next day. Once there, it needs four more winning
days. Those are $100 coin flips, assumed to work every time and to leave the balance where it was: they
only take time. After the payout it starts again from the new balance, up to the last payout.

As in pfa.variance there are no fees or slippage. Trades still open at the close are closed there.
"""
import copy
from collections import deque
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .data import sessions
from .entries import stop_widths
from .eval_replay import floor_settings
from .firms import load_plans
from .variance import SLOTS, next_bracket, settle


@dataclass(frozen=True)
class Funded:
    max_loss: float
    lock_peak: float
    locked_floor: float
    daily_loss: float
    ask: float           # payout before the split
    goal: float          # balance that allows it
    split: float
    payouts: int
    sizes: tuple         # (balance from, most micros), lowest first

    def floor(self, peak):
        return peak - self.max_loss if peak < self.lock_peak else self.locked_floor

    def most(self, balance):
        return [micros for start, micros in self.sizes if balance >= start or start == 0][-1]

    def begins(self, paid):
        """(balance, peak) at the start of a payout cycle."""
        return (0.0, 0.0) if paid == 0 else (self.goal - self.ask, max(self.goal, self.lock_peak))

    def coin(self, paid):
        """Chance of the next payout on coin flips: room / (room + distance)."""
        balance, peak = self.begins(paid)
        room = balance - self.floor(peak)
        return room / (room + self.goal - balance)


def load_funded(plan_id="lucid-flex-25k", ask=None):
    f = load_plans([plan_id])[0]["funded"]
    lock, locked = floor_settings(f)
    ask = ask or f["payout_max"]
    return Funded(f["max_loss"], lock, locked, f["daily_loss_limit"], ask, ask / f["payout_share_of_profit"], f["split"],
                  f["payouts_taken"], tuple((s["profit_from"], s["micro"]) for s in f["scaling"]))


class Coin:
    """Stands in for a Market: every trade is its own coin flip, won with chance risk / (risk + target)."""

    def __init__(self, market, seed=0):
        self.signal, self.n = market.signal, len(market)
        self.rng = np.random.default_rng(seed)

    def __len__(self):
        return self.n

    def per_point(self, i, risk, most):
        return 1.0

    def fill(self, i, minute, side, risk, target, per_point):
        won = self.rng.random() < risk / (risk + target)
        return ("target", target, 0, False) if won else ("stop", -risk, 0, False)

    def trade(self, i, k, side, risk, target, most):
        return self.fill(i, 0, side, risk, target, 1.0)[:2]


def big_trade(rules, balance, peak, risk=None, step=None):
    """(risk, target): straight to the goal, with as much risk as the rules and the room allow.

    risk and step cap the two, to test climbing in smaller trades.
    """
    distance = rules.goal - balance
    return min(risk or rules.daily_loss, balance - rules.floor(peak)), min(step or distance, distance)


def take(rules, market, i, minute, balance, peak, risk=None, step=None):
    """One big trade on day i, in the direction of the opening candle.

    Returns (balance, peak, status, outcome). status is "goal", "dead" or None.
    """
    r, t = big_trade(rules, balance, peak, risk, step)
    outcome, pnl = market.fill(i, minute, int(market.signal[i]), r, t, market.per_point(i, r, rules.most(balance)))[:2]
    balance += pnl
    if balance <= rules.floor(peak) + 1e-9:
        return balance, peak, "dead", outcome
    return balance, max(peak, balance), "goal" if balance >= rules.goal - 1e-9 else None, outcome


def climbs(rules, market, minute, paid=0, risk=None, step=None, only=None):
    """A climb to the goal started on every day: (reached it, days it took). Wraps round at the end.

    only marks the days on which a big trade is allowed. On the others the account waits.
    """
    n = len(market)
    reached, took = np.zeros(n, bool), np.zeros(n, int)
    for start in range(n):
        (balance, peak), status, i = rules.begins(paid), None, start
        while status is None:
            if only is None or only[i % n]:
                balance, peak, status, _ = take(rules, market, i % n, minute, balance, peak, risk, step)
            i += 1
        reached[start], took[start] = status == "goal", i - start
    return reached, took


def group(table, count, gap):
    """Totals for `count` accounts opened `gap` days apart. table has a row per day and a column per entry time."""
    n, times = table.shape
    return sum(table[(np.arange(n) + gap * j) % n, j % times].astype(float) for j in range(count))


# ---------- Funded trades next to the evals ----------
def night_market(bars, days, market, begin="20:00", end="09:29", seed=0):
    """The night before each trading day, as a Market whose direction is a coin flip.

    Contracts and stops follow the same rule as the evals. Trades still open at `end` are closed there.
    """
    widths = stop_widths(days)
    new = copy.copy(market)
    new.days = [night for night in sessions(bars, begin, end, min_bars=1) if night.day in widths]
    new.width = [widths[night.day] for night in new.days]
    new.dates = pd.DatetimeIndex([night.day for night in new.days])
    new.seen = {}
    return flipped(new, seed)


def with_breakeven(market, risk):
    """The same market, where trades that risk this many dollars go to breakeven once they are up as much."""
    new = copy.copy(market)
    new.breakeven, new.seen = risk, {}
    return new


def flipped(market, seed):
    """The same market with a random direction every day."""
    new = copy.copy(market)
    new.signal = np.random.default_rng(seed).choice([1, -1], len(market))
    return new


def together(plan, rules, market, funded_market, minutes, order, farm=8, cash=np.inf):
    """Five evals every day, and one big trade per entry in `minutes` for the funded accounts that waited longest.

    order lists (position in market, position in funded_market) for each trading day, -1 for no trade. A big
    trade at night comes before the day's evals. farm is the trading days between a big win and its payout.
    Returns a table with a row per day: money spent on evals, money paid out, evals passed and failed, big
    trades that reached the goal, and funded accounts lost.

    With a starting `cash`, a pack is only bought when there is money for it. Without it the empty slots wait
    for a payout while everything else carries on. ruined is 1 from the day there is nothing left to wait
    for: no eval, no funded account, no payout on the way, and not enough for a pack.
    """
    pack = plan.price * plan.covers
    evals, unused, rows = [(0.0, 0.0, 0.0)] * SLOTS, 0, np.zeros((len(order), 7))
    ready, paying = deque(), []                      # accounts are (balance, peak, payouts)
    for t, (i, j) in enumerate(order):
        spent = paid_out = passed = failed = jumps = lost = 0
        for due, paid in [p for p in paying if p[0] <= t]:
            paying.remove((due, paid))
            paid_out += rules.ask * rules.split
            if paid + 1 < rules.payouts:
                ready.append((*rules.begins(paid + 1), paid + 1))
        if j >= 0:
            today = [ready.popleft() for _ in range(min(len(minutes), len(ready)))]
            unfinished = []
            for (balance, peak, paid), minute in zip(today, minutes):
                balance, peak, status, _ = take(rules, funded_market, j, minute, balance, peak)
                if status == "goal":
                    paying.append((t + 1 + farm, paid))
                    jumps += 1
                elif status == "dead":
                    lost += 1
                else:
                    unfinished.append((balance, peak, paid))
            ready.extendleft(reversed(unfinished))
        if i >= 0:
            for k in range(SLOTS):
                if evals[k] == (0.0, 0.0, 0.0):      # a new eval, bought a pack at a time
                    if unused == 0:
                        if cash + paid_out - spent < pack:
                            continue
                        spent += pack
                        unused = plan.covers
                    unused -= 1
                balance, peak, best = evals[k]
                pnl = market.trade(i, k, int(market.signal[i]), *next_bracket(plan, balance, peak, best), plan.rules.max_micros)[1]
                balance, best = balance + pnl, max(best, pnl)
                status = settle(plan, balance, peak, best)
                evals[k] = (0.0, 0.0, 0.0) if status else (balance, max(peak, balance), best)
                failed += status == "fail"
                if status == "pass":
                    passed += 1
                    ready.append((0.0, 0.0, 0))
        cash += paid_out - spent
        rows[t, :6] = spent, paid_out, passed, failed, jumps, lost
        if cash < pack and not (unused or ready or paying or any(e != (0.0, 0.0, 0.0) for e in evals)):
            rows[t:, 6] = 1
            break
    return pd.DataFrame(rows, columns=["spent", "paid", "passed", "failed", "jumps", "lost", "ruined"])


def dry_spells(table):
    """Every stretch between payouts: first day, length in days, and what happened in it.

    A payout ends one stretch and starts the next. The last one may still be running.
    """
    number = (table["paid"] > 0).cumsum()
    spells = table.groupby(number)[["spent", "passed", "failed", "jumps", "lost"]].sum()
    spells.insert(0, "first", number.drop_duplicates().index)
    spells.insert(1, "days", number.value_counts().sort_index())
    return spells.reset_index(drop=True)


def block_order(n, length, rng, block=20):
    """Positions 0 to n - 1 in random blocks of about `block`, so good and bad stretches stay together."""
    order, at = np.empty(length, int), rng.integers(n)
    for t in range(length):
        order[t] = at
        at = rng.integers(n) if rng.random() < 1 / block else (at + 1) % n
    return order
