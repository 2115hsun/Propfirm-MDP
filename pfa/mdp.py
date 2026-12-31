"""Exact pass rate of the eval policy when price has no direction.

eval_replay.py trades the policy on real days. This does the same calculation with
no price data: every trade is a coin whose odds come only from its stop and target.
"""
import math
from collections import defaultdict

from .eval_replay import TICK, floor_at, next_order


def win_chance(stop_pts, target_pts, edge=0.0):
    """Chance of reaching the target before the stop. edge=0.01 wins 1 point more often."""
    return stop_pts / (stop_pts + target_pts) + edge


def trade_outcomes(balance, peak, best_day, rules, dollars_per_point, fee, slip_ticks, edge):
    """The day's trade from one state, as [(chance, pnl)] for the win and the loss."""
    risk, target = next_order(balance, peak, best_day, rules)

    # same rounding and costs as run_attempt
    stop_pts = max(TICK, math.floor(risk / dollars_per_point / TICK) * TICK)
    target_pts = max(TICK, math.ceil((target + fee) / dollars_per_point / TICK) * TICK)
    win = target_pts * dollars_per_point - fee
    loss = -stop_pts * dollars_per_point - fee - slip_ticks * TICK * dollars_per_point

    p = win_chance(stop_pts, target_pts, edge)
    return [(p, win), (1 - p, loss)]


def eval_stats(rules, dollars_per_point=20, fee=4, slip_ticks=1, edge=0.0, tol=1e-12):
    """Chance that a new eval passes, average days traded, and the share of trades that win.

    A state is (balance, peak, best_day). All the probability starts in one state. Each day
    it splits into wins and losses, and leaves when an account passes or fails.
    """
    alive = {(0.0, 0.0, 0.0): 1.0}
    passed = days = wins = 0.0

    while sum(alive.values()) > tol:
        days += sum(alive.values())          # every open account trades one more day
        tomorrow = defaultdict(float)

        for (balance, peak, best_day), chance in alive.items():
            for p, pnl in trade_outcomes(balance, peak, best_day, rules,
                                         dollars_per_point, fee, slip_ticks, edge):
                wins += chance * p * (pnl > 0)
                new_balance = round(balance + pnl, 2)
                new_best = max(best_day, pnl)
                if new_balance <= floor_at(peak, rules):
                    continue                                        # failed
                if new_balance >= rules.target and new_best / rules.consistency <= new_balance:
                    passed += chance * p
                    continue
                tomorrow[(new_balance, max(peak, new_balance), new_best)] += chance * p

        alive = tomorrow

    return dict(pass_rate=passed, days=days, win_rate=wins / days)


def pass_probability(rules, **settings):
    """Chance that a new eval passes, and the average number of days it trades."""
    stats = eval_stats(rules, **settings)
    return stats["pass_rate"], stats["days"]
