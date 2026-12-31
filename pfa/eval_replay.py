"""Replay the eval policy on real trading days."""
import json
from dataclasses import dataclass
import pandas as pd
import numpy as np
import math 

from pfa.bracket import resolve

from .data import ROOT

TICK = 0.25  # example tick value, adjust as needed

@dataclass
class EvalRules:
    """The eval's rules, in dollars measured from the starting balance."""
    target: float              # profit needed to pass
    max_loss: float            # how far the floor trails below the peak
    lock_peak: float           # peak at which the floor stops moving
    locked_floor: float        # where the floor stays after that
    daily_loss_limit: float
    consistency: float         # biggest day allowed, as a share of total profit (inf = no rule)
    max_micros: int = 20


def floor_settings(section):
    """(lock_peak, locked_floor) from an eval or funded section of a plan's JSON."""
    if section["trailing"] == "static":
        return 0.0, -section["max_loss"]     # locked from the first day, so it never moves
    if section["trailing"] == "end_of_day":
        return section["lock_when_peak_reaches"], section["locked_floor"]
    raise ValueError(f"unsupported drawdown type: {section['trailing']}")


def eval_rules(e):
    """EvalRules from the eval section of a plan's JSON. null means the plan has no such rule."""
    lock_peak, locked_floor = floor_settings(e)
    return EvalRules(
        target=e["profit_target"],
        max_loss=e["max_loss"],
        lock_peak=lock_peak,
        locked_floor=locked_floor,
        daily_loss_limit=math.inf if e["daily_loss_limit"] is None else e["daily_loss_limit"],
        consistency=math.inf if e["consistency"] is None else e["consistency"],
        max_micros=e["max_contracts"]["micro"],
    )


def load_rules(addon=True, path=ROOT / "configs" / "lucid_flex_25k.json"):
    """Read the plan's JSON. addon=True uses the paid 50% consistency option."""
    e = json.loads(path.read_text())["eval"]
    return eval_rules(e | {"consistency": e["consistency_with_addon"]} if addon else e)


def floor_at(peak, rules):
    if peak < rules.lock_peak:
        return peak - rules.max_loss
    return rules.locked_floor

def next_order(balance, peak, best_day, rules):
    """Determine the next order size based on current balance, peak, best day, and rules."""
    room = balance - floor_at(peak, rules)
    risk = min(rules.daily_loss_limit, room)

    daily_win = rules.target * rules.consistency # eval should always target max allowable daily win for max efficiency
    pass_line = max(rules.target, best_day / rules.consistency)
    target = min(daily_win, pass_line - balance)
    return risk, target
    


def run_attempt(days, start, direction, rules, dollars_per_point=20, fee=4, slip_ticks=1):
    """One eval beginning on days[start], entering at 09:30 every day. Returns (status, days traded)."""
    balance = peak = best_day = 0.0
    traded = 0
    for day in days[start:]:
        risk, target = next_order(balance, peak, best_day, rules)

        # dollars -> points, rounded to prices you can place: stop down, target up
        stop_pts = max(TICK, math.floor(risk / dollars_per_point / TICK) * TICK)
        target_pts = max(TICK, math.ceil((target + fee) / dollars_per_point / TICK) * TICK)
        fill = resolve(day, 0, direction, stop_pts, target_pts)

        pnl = fill.points * dollars_per_point - fee
        if fill.outcome == "stop":
            pnl -= slip_ticks * TICK * dollars_per_point
        traded += 1

        balance += pnl
        best_day = max(best_day, pnl)
        if balance <= floor_at(peak, rules):
            return "fail", traded
        peak = max(peak, balance)
        if balance >= rules.target and best_day / rules.consistency <= balance:
            return "pass", traded
    return "unfinished", traded


def replay(days, direction, rules, **settings):
    """Start one eval on every day. Returns a table with one row per attempt."""
    rows = []
    for i, day in enumerate(days):
        status, traded = run_attempt(days, i, direction, rules, **settings)
        rows.append({"start": day.day, "status": status, "days": traded})
    return pd.DataFrame(rows)


def pass_rate(attempts):
    """Passes as a share of finished attempts."""
    finished = attempts[attempts["status"] != "unfinished"]
    return (finished["status"] == "pass").mean()


def monthly(attempts):
    """Passes and finished attempts for each start month."""
    finished = attempts[attempts["status"] != "unfinished"]
    month = finished["start"].dt.to_period("M")
    passed = finished["status"] == "pass"
    return pd.DataFrame({"passes": passed.groupby(month).sum(), "n": passed.groupby(month).size()})


def block_bootstrap(months_a, months_b=None, n=2000, seed=0):
    """95% interval for a pass rate, or for the difference a - b, resampling whole months."""
    rng = np.random.default_rng(seed)
    a = months_a.to_numpy()
    b = None if months_b is None else months_b.loc[months_a.index].to_numpy()
    results = []
    for _ in range(n):
        pick = rng.integers(0, len(a), len(a))
        passes, total = a[pick].sum(axis=0)
        rate = passes / total
        if b is not None:
            passes, total = b[pick].sum(axis=0)
            rate -= passes / total
        results.append(rate)
    low, high = np.percentile(results, [2.5, 97.5])
    return low, high
