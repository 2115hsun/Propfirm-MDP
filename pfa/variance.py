"""How much luck there is in the eval strategy, and the bankroll needed to survive it.

Everything here uses exact brackets: no fees, no slippage, and each trade wins or loses exactly the
dollars planned. A biggest day up to $25 over the consistency limit still passes. That makes the
numbers cleaner, and a little better, than pfa.stack, which charges fees and slippage.

The strategy only trades evals here. Funded accounts are coin flips, as in pfa.firms.
"""
import copy
import math
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.optimize import brentq, minimize_scalar
from scipy.stats import binom

from .bracket import Fill, first_hit, resolve
from .data import sessions
from .entries import OpeningCandle, stop_widths
from .eval_replay import EvalRules, floor_at
from .firms import funded_geometry, load_plans, variants
from .funded import MICRO, contract_size

BUFFER = 25          # dollars allowed over the consistency limit
SLOTS = 5            # accounts, and the most funded accounts at once


# ---------- Plans ----------
@dataclass(frozen=True)
class Plan:
    name: str
    rules: EvalRules
    first: tuple         # (risk, target) with full room
    after: tuple         # (risk, target) after a loss
    full_room: float     # room needed to use the first size
    price: float         # one eval
    covers: int          # evals per purchase
    payout: float        # one payout, after the split
    first_payout: float  # chance a new funded account reaches a payout
    next_payout: float   # chance of each later one
    max_payouts: int

    @property
    def funded_value(self):
        return self.payout * self.first_payout * sum(self.next_payout ** k for k in range(self.max_payouts))

    @property
    def fair_pass(self):
        """Pass rate with no edge."""
        return chain(self, self.first[0] / sum(self.first), self.after[0] / sum(self.after))["pass"]


def make_plan(plan_id, variant, name, payout_max=None):
    """A plan from configs/. After a loss it risks the room left to win back what it lost."""
    config = load_plans([plan_id])[0]
    _, rules, funded, price, on_pass = next(v for v in variants(config) if v[0] == variant)
    if price is None or on_pass:
        raise ValueError(f"{plan_id}, {variant}: needs a price and no activation fee")
    if payout_max:
        funded = funded | {"payout_max": payout_max}
    g = funded_geometry(funded)
    risk, target = rules.daily_loss_limit, rules.target * rules.consistency
    left = rules.max_loss - risk
    return Plan(name, rules, (risk, target), (left, risk), risk if risk > left else target, price,
                config["price"]["covers"], funded["payout_max"] * funded["split"], g["first"], g["again"],
                funded["payouts_taken"])


# ---------- Short sessions and quiet days ----------
def short_sessions(bars):
    """(early closes, stock holidays). On an early close futures stop at 13:15, on a stock holiday at 13:00.

    Any other session under 380 minutes is a normal day with minutes missing from the data, so it is left out.
    """
    short = sessions(bars, min_bars=210)
    return [d for d in short if len(d.open) == 225], [d for d in short if len(d.open) == 210]


def day_range(day):
    return day.high.max() - day.low.min()


def quiet_days(days, short=(), below=0.60, lookback=20):
    """Dates that follow a session with a range under `below` of the average.

    The session before can be a short one, but the average is over full days only.
    """
    every = sorted([*days, *short], key=lambda d: d.day)
    full = {d.day for d in days}
    found, past, last = set(), [], None
    for day in every:
        if len(past) >= lookback and last < below * np.mean(past[-lookback:]):
            found.add(day.day)
        last = day_range(day)
        if day.day in full:
            past.append(last)
    return found


# ---------- Replay ----------
def resolve_breakeven(day, i, direction, stop_pts, target_pts):
    """Like resolve, but once price has gone stop_pts in favor the stop moves to the entry.

    The stop moves at the end of the minute that gets there. A later minute that touches both the entry and
    the target counts as breakeven.
    """
    plain = resolve(day, i, direction, stop_pts, target_pts)
    high, low, entry = day.high[i:i + plain.bars_held], day.low[i:i + plain.bars_held], day.open[i]
    best, worst = (high - entry, entry - low) if direction == 1 else (entry - low, high - entry)
    moved = first_hit(best >= stop_pts) + 1
    back = moved + first_hit(worst[moved:] >= 0)
    return Fill("breakeven", 0.0, False, back + 1) if back < plain.bars_held else plain


class Market:
    """The days with a signal, and the result of any bracket on them.

    Stops are `share` of the average daily range over `lookback` days, unless `micros` fixes the contracts.
    Entries are `spacing` minutes apart. With `step`, the first is at 9:40 and each later one is at the
    open of the minute after price has moved `step` points, up or down, from the last entry.
    `size_for` sizes every trade as if it risked that many dollars. With the first risk, a trade after a
    loss keeps its contracts and gets a tighter stop. Without it, the contracts shrink and the stop stays.
    On the dates in `double`, trades are sized for twice the risk: twice the contracts and half the stop,
    for the same dollars. `extra` adds short sessions to trade. They never count in the average range.
    Trades that risk exactly `breakeven` dollars move their stop to the entry once they are up that much.
    """
    breakeven = None

    def __init__(self, days, spacing=15, share=0.15, lookback=20, micros=None, step=None, size_for=None, double=(), extra=()):
        widths = stop_widths(days, share, lookback)
        candle = OpeningCandle()
        self.micros, self.size_for, self.double = micros, size_for, frozenset(double)
        self.tradable = days[max(20, lookback):]      # the same days for every lookback up to 20
        if extra:
            extra = [d for d in extra if d.day > self.tradable[0].day]
            for d in extra:
                widths[d.day] = share * np.mean([day_range(f) for f in days if f.day < d.day][-lookback:])
            self.tradable = sorted([*self.tradable, *extra], key=lambda d: d.day)
        signals = [(day, candle.direction(day)) for day in self.tradable]
        self.days = [day for day, side in signals if side]
        self.signal = np.array([side for _, side in signals if side])
        self.dates = pd.DatetimeIndex([day.day for day in self.days])
        self.width = [widths[day.day] for day in self.days]
        self.minutes = [candle.minutes + spacing * k for k in range(SLOTS)]
        # the minute of each entry, or -1 if price never got there
        self.entries = np.array([price_entries(day, candle.minutes, step) if step else self.minutes for day in self.days])
        self.seen = {}

    def shuffled(self, seed):
        """The same days in random order. Breaks up good and bad stretches but leaves each day as it was."""
        order = np.random.default_rng(seed).permutation(len(self))
        new = copy.copy(self)
        new.days, new.width = [self.days[i] for i in order], [self.width[i] for i in order]
        new.signal, new.entries, new.seen = self.signal[order], self.entries[order], {}
        return new                               # dates stay in calendar order

    def per_point(self, i, risk, most):
        """Dollars per point for a trade on day i. most is the plan's limit in micros."""
        if self.micros:
            return float(min(self.micros, most) * MICRO)
        times = 2 if self.days[i].day in self.double else 1
        return float(contract_size(times * (self.size_for or risk), self.width[i], most))

    def __len__(self):
        return len(self.days)

    def trade(self, i, k, side, risk, target, most):
        """(outcome, dollars) for entry k on day i. most is the plan's limit in micros."""
        if self.entries[i, k] < 0:
            return "none", 0.0
        return self.fill(i, int(self.entries[i, k]), side, risk, target, self.per_point(i, risk, most))[:2]

    def fill(self, i, minute, side, risk, target, per_point):
        """(outcome, dollars, minute it is closed by, one bar touched both) for any entry and size."""
        key = (i, minute, side, risk, target, per_point)
        if key not in self.seen:
            f = (resolve_breakeven if risk == self.breakeven else resolve)(self.days[i], minute, side, risk / per_point, target / per_point)
            dollars = {"target": target, "stop": -risk}.get(f.outcome, f.points * per_point)
            self.seen[key] = f.outcome, dollars, minute + f.bars_held, f.same_bar
        return self.seen[key]


def price_entries(day, minute, step):
    """Entry minutes when each entry waits for price to move `step` points from the one before."""
    found = [minute]
    while len(found) < SLOTS:
        m = found[-1]
        moved = np.maximum(day.high[m:-1] - day.open[m], day.open[m] - day.low[m:-1]) >= step
        if not moved.any():
            break
        found.append(m + int(np.argmax(moved)) + 1)
    return found + [-1] * (SLOTS - len(found))


def next_bracket(plan, balance, peak, best):
    room = balance - floor_at(peak, plan.rules)
    risk, target = plan.first if room >= plan.full_room - 1e-9 else (min(plan.after[0], room), plan.after[1])
    goal = max(plan.rules.target, (best - BUFFER) / plan.rules.consistency)
    return risk, min(target, goal - balance)


def settle(plan, balance, peak, best):
    """"pass", "fail" or None after a day's result. peak is from before the day."""
    if balance <= floor_at(peak, plan.rules) + 1e-9:
        return "fail"
    if balance >= plan.rules.target - 1e-9 and best <= plan.rules.consistency * balance + BUFFER:
        return "pass"
    return None


def run(plan, market, per_day=SLOTS, owned=SLOTS, own_times=False):
    """The strategy: accounts through every day, starting a new eval when one ends. Returns (trades, evals).

    owned is how many accounts there are. per_day < owned rotates them, in the same order as attempts().
    Whoever trades takes the day's first entries, or with own_times each account keeps its own entry time.
    """
    per_day = min(per_day, owned)

    def orders(i, accounts):
        turns = [((place + i * per_day) % owned, place) for place in range(per_day)]
        for entry, k in sorted((k if own_times else place, k) for k, place in turns):
            minute = int(market.entries[i, entry])
            if minute < 0:
                return
            risk, target = next_bracket(plan, *accounts[k])
            side, per_point = int(market.signal[i]), market.per_point(i, risk, plan.rules.max_micros)
            outcome, pnl, closed, _ = market.fill(i, minute, side, risk, target, per_point)
            yield k, side, risk, target, outcome, pnl, minute, closed
    return play(plan, market, orders)


def run_coin(plan, market, seed, minis=None):
    """Genuine coin flips: the same days and entry times, with a separate flip for every trade.

    Trades are sized in whole minis, about one per $600 risked, so they close quickly. A flip against
    a trade that is still open waits for it to close, so two accounts are never long and short together.
    A trade that can't get in before the close is skipped.
    """
    flips = np.random.default_rng(seed).choice([1, -1], (len(market), SLOTS))
    per_point = 20.0 * (minis or max(1, round(plan.first[0] / 600)))

    def orders(i, accounts):
        minute, closes = 0, {1: 0, -1: 0}                    # when the last long and the last short are closed
        for k, account in enumerate(accounts):
            side = int(flips[i, k])
            minute = max(minute, market.minutes[k], closes[-side])
            if minute >= len(market.days[i].open) - 1:
                return
            risk, target = next_bracket(plan, *account)
            outcome, pnl, closed, _ = market.fill(i, minute, side, risk, target, per_point)
            closes[side] = max(closes[side], closed)
            yield k, side, risk, target, outcome, pnl, minute, closed
    return play(plan, market, orders)


def play(plan, market, orders):
    """Trade every day. orders(day, accounts) yields the day's trades in the order they are entered."""
    trades, evals = [], []
    accounts, begin, count = [(0.0, 0.0, 0.0)] * SLOTS, [None] * SLOTS, [0] * SLOTS
    for i in range(len(market)):
        for k, side, risk, target, outcome, pnl, minute, closed in list(orders(i, accounts)):
            begin[k] = i if begin[k] is None else begin[k]
            count[k] += 1
            trades.append((i, k + 1, side, risk, target, outcome, pnl, minute, closed))
            balance, peak, best = accounts[k]
            balance, best = balance + pnl, max(best, pnl)
            status = settle(plan, balance, peak, best)
            accounts[k] = balance, max(peak, balance), best
            if status:
                evals.append((k + 1, begin[k], i, status, count[k]))
                accounts[k], begin[k], count[k] = (0.0, 0.0, 0.0), None, 0
    trades = pd.DataFrame(trades, columns=["i", "slot", "side", "risk", "target", "outcome", "pnl", "minute", "closed"])
    evals = pd.DataFrame(evals, columns=["slot", "begin", "i", "status", "days"])
    trades["day"], trades["win"] = market.dates[trades["i"]], trades["outcome"] == "target"
    evals["start"], evals["end"] = market.dates[evals["begin"]], market.dates[evals["i"]]
    evals["passed"] = evals["status"] == "pass"
    return trades, evals


def streaks(flags):
    """(first position, length) of every run of True."""
    edges = np.flatnonzero(np.diff(np.r_[0, np.asarray(flags, int), 0]))
    return edges[::2], edges[1::2] - edges[::2]


def longest_run(flags):
    return int(streaks(flags)[1].max(initial=0))


def summary(plan, trades, evals):
    """Every headline number for one run."""
    win, passed = trades["win"], evals["passed"]
    first = (trades["risk"] == plan.first[0]) & (trades["target"] == plan.first[1])
    after = (trades["risk"] == plan.after[0]) & (trades["target"] == plan.after[1])
    per_day = win.groupby(trades["i"]).sum()
    week = win.groupby(trades["day"].dt.to_period("W")).mean()
    month = win.groupby(trades["day"].dt.to_period("M")).mean()
    ends = passed.groupby(evals["i"]).agg(["sum", "size"])
    return pd.Series({
        "pass rate": passed.mean(), "win rate": win.mean(), "win rate, first size": win[first].mean(),
        "win rate, after a loss": win[after].mean(), "profit per trade": trades["pnl"].mean(),
        "timeouts at the close": (trades["outcome"] == "open").sum(),
        **{f"days with {j} wins": (per_day == j).mean() for j in range(SLOTS + 1)},
        "weeks under 25% wins": (week < .25).mean(), "weeks 25% to 50%": week.between(.25, .5).mean(),
        "weeks over 50% wins": (week > .5).mean(), "months over 50% wins": (month > .5).mean(),
        "evals finished": len(evals), "days to pass": evals["days"][passed].mean(),
        "days to fail": evals["days"][~passed].mean(),
        "longest run of failed evals": longest_run(~evals.sort_values(["i", "slot"])["passed"]),
        "losing streaks of 10+ trades": (streaks(trades["pnl"] < 0)[1] >= 10).sum(),
        "longest losing streak, trades": longest_run(trades["pnl"] < 0),
        "days with 3+ passes": (ends["sum"] >= 3).sum(), "days with 3+ fails": (ends["size"] - ends["sum"] >= 3).sum()})


# ---------- The math ----------
def chain(plan, p, d):
    """Exact eval results when the first size wins with chance p and the after-a-loss size with chance d.

    An eval only ever sits in four places: fresh, one win, fresh after a loss, one win after a loss.
    Q holds the chance of moving between them. N = (I - Q)^-1 counts the days spent in each.
    """
    Q = np.array([[0, p, 1 - p, 0], [0, 0, 0, 1 - p], [d, 0, 0, 0], [0, d, 0, 0]], float)
    N = np.linalg.inv(np.eye(4) - Q)
    steps = N.sum(axis=1)
    return {"pass": N[0, 1] * p, "days": steps[0], "sd": math.sqrt(((2 * N - np.eye(4)) @ steps)[0] - steps[0] ** 2)}


def overlap(table):
    """Average correlation between columns, from how much more the row totals vary than independent ones would."""
    n = table.shape[1]
    p = table.mean(axis=0)
    return (table.sum(axis=1).var() / (p * (1 - p)).sum() - 1) / (n - 1)


def attempts(plan, market, per_day=SLOTS, own_times=False):
    """An eval started on every day in every slot: (passed, days it took).

    per_day < 5 rotates the accounts, so only that many trade each day. own_times is as in run().
    The replay wraps round at the end.
    """
    n = len(market)
    passed, took = np.zeros((n, SLOTS), bool), np.zeros((n, SLOTS), int)
    for start in range(n):
        for slot in range(SLOTS):
            balance = peak = best = 0.0
            i, status = start, None
            while status is None:
                k = (slot - i * per_day) % SLOTS          # place in today's line
                if k < per_day:
                    j = i % n
                    risk, target = next_bracket(plan, balance, peak, best)
                    pnl = market.trade(j, slot if own_times else k, int(market.signal[j]), risk, target, plan.rules.max_micros)[1]
                    balance += pnl
                    best = max(best, pnl)
                    status = settle(plan, balance, peak, best)
                    peak = max(peak, balance)
                i += 1
            passed[start, slot], took[start, slot] = status == "pass", i - start
    return passed, took


def pack(passed, gap=0):
    """Chance of 0 to 5 passes from a pack of five evals, started together or `gap` days apart."""
    rows = np.arange(len(passed))
    total = sum(passed[(rows + gap * k) % len(passed), k].astype(int) for k in range(SLOTS))
    return np.bincount(total, minlength=SLOTS + 1) / len(passed)


def independent_pack(p):
    return binom.pmf(np.arange(SLOTS + 1), SLOTS, p)


# ---------- Bankroll ----------
def payout_odds(plan):
    """(dollars, chance) for everything one funded account can pay."""
    a, b, n = plan.first_payout, plan.next_payout, plan.max_payouts
    odds = [1 - a] + [a * b ** (k - 1) * (1 - b) for k in range(1, n)] + [a * b ** (n - 1)]
    return plan.payout * np.arange(n + 1), np.array(odds)


def pack_profit(plan, passes):
    """(dollars, chance) for the profit on a pack of five evals, given the chances of 0 to 5 passes."""
    _, odds = payout_odds(plan)
    total, one = np.zeros(SLOTS * plan.max_payouts + 1), np.array([1.0])
    for chance in passes:
        total[:len(one)] += chance * one
        one = np.convolve(one, odds)
    return plan.payout * np.arange(len(total)) - SLOTS * plan.price, total


def ruin_rate(dollars, odds):
    """r in: risk of ruin = exp(-r x bankroll). Solves E[exp(-r x profit)] = 1. Zero if there is no edge."""
    if dollars @ odds <= 0:
        return 0.0
    f = lambda r: odds @ np.exp(-r * dollars) - 1
    high = 1e-6
    while f(high) < 0:
        high *= 2
    return brentq(f, high / 2 if high > 1e-6 else 1e-12, high)


def best_fraction(dollars, odds, price):
    """Kelly: the share of the bankroll to spend per pack that grows it fastest."""
    returns = dollars / price
    return minimize_scalar(lambda f: -(odds @ np.log1p(f * returns)), bounds=(0, 0.999), method="bounded").x


def simulate(plan, table, bankrolls, horizon=500, runs=2000, together=True, block=20, seed=0, owned=SLOTS):
    """Trade the bankroll day by day. Returns cash, shaped (bankroll, run, day), and ruined (bankroll, run).

    table is from attempts(). Days are replayed in blocks of about `block`, so accounts that won and lost
    together in the past still do. together=False gives every eval its own random start day instead.

    Five evals run at once (or `owned`, if fewer) and are bought a pack at a time. A pass waits for one of five funded slots,
    and no eval starts while passes would overfill them. A payout takes as many days as five winning days do on
    coin flips (10 on average), and a funded account that fails lasts half as long. Those are assumptions.
    Ruined means nothing is open and there isn't enough for another purchase.
    """
    rng = np.random.default_rng(seed)
    passed, took = table
    n, size = len(bankrolls) * runs, len(passed)
    slots = np.arange(SLOTS)
    cost = plan.price * plan.covers
    cash = np.repeat(np.array(bankrolls, float), runs)
    unused, waiting = np.zeros(n, int), np.zeros(n, int)
    left, good = np.zeros((n, SLOTS), int), np.zeros((n, SLOTS), bool)             # evals
    f_left, f_good, paid = np.zeros((n, SLOTS), int), np.zeros((n, SLOTS), bool), np.zeros((n, SLOTS), int)
    ruined = np.zeros(n, bool)
    day = rng.integers(size, size=n)
    path = np.empty((n, horizon + 1), np.float32)
    path[:, 0] = cash

    def new_cycle(where, chance):
        m = where.sum()
        win = rng.random(m) < chance
        days = SLOTS + rng.negative_binomial(SLOTS, 0.5, m)
        f_good[where], f_left[where] = win, np.where(win, days, np.maximum(1, days // 2))

    for t in range(1, horizon + 1):
        # buy and start evals
        empty = (left == 0) & (slots < owned)
        busy = (f_left > 0).sum(1) + waiting
        space = np.maximum(0, SLOTS - busy)
        need = np.where(space > 0, empty.sum(1), 0)
        packs = np.minimum(np.ceil(np.maximum(0, need - unused) / plan.covers), cash // cost).astype(int)
        cash -= packs * cost
        unused += packs * plan.covers
        begin = empty & (np.cumsum(empty, 1) <= np.minimum(unused, need)[:, None])
        unused -= begin.sum(1)
        row = np.broadcast_to(day[:, None], left.shape) if together else rng.integers(size, size=left.shape)
        left = np.where(begin, took[row, slots], left)
        good = np.where(begin, passed[row, slots], good)

        # move passes into free funded slots
        free = f_left == 0
        enter = free & (np.cumsum(free, 1) <= waiting[:, None])
        waiting -= enter.sum(1)
        paid[enter] = 0
        new_cycle(enter, plan.first_payout)

        # one day passes
        done = left == 1
        left -= left > 0
        waiting += (done & good).sum(1)
        f_done = (f_left == 1) & ~enter
        f_left -= (f_left > 0) & ~enter
        pay = f_done & f_good
        cash += pay.sum(1) * plan.payout
        paid += pay
        new_cycle(pay & (paid < plan.max_payouts), plan.next_payout)

        ruined |= (cash < cost) & (unused == 0) & (waiting == 0) & (left == 0).all(1) & (f_left == 0).all(1)
        path[:, t] = cash
        day = np.where(rng.random(n) < 1 / block, rng.integers(size, size=n), (day + 1) % size)
    shape = (len(bankrolls), runs)
    return path.reshape(*shape, -1), ruined.reshape(shape)
