"""Does sizing from the daily range work, and which stop width is reasonable?

    python -m pfa.stop_study

Master Analysis/Opening Candle.ipynb shows the same tables with charts.
"""
from unittest.mock import patch

import pandas as pd

from .data import load_bars, sessions
from .entries import OpeningCandle, stop_widths
from .eval_replay import block_bootstrap, load_rules, monthly, pass_rate
from .stack import run_stack

SHARES = [0.05, 0.075, 0.10, 0.125, 0.15, 0.175, 0.20, 0.25]
FIXED_STOP = 30                          # points. With $600 at risk that is 10 micros, or 1 mini
RANGE_GROUPS = {"under 200": (0, 200), "200 to 300": (200, 300), "300 to 400": (300, 400),
                "over 400": (400, 9999)}   # 20-day average range, in points


def replay_with(days, stops, rules):
    """Replay the evals with the stop distances you give it ({day: points}) instead of the usual ones."""
    with patch("pfa.stack.stop_widths", lambda days, share: stops):
        return run_stack(days, OpeningCandle(), rules)[1]


def scaled_vs_fixed(days, rules, fixed=FIXED_STOP):
    """Pass rate with a fixed stop and with 15% of the range, split by how much the market was moving."""
    widths = stop_widths(days)
    average_range = stop_widths(days, share=1.0)
    evals = {
        f"fixed {fixed} points": replay_with(days, {day: fixed for day in widths}, rules),
        "15% of range": replay_with(days, widths, rules),
    }

    table = pd.DataFrame()
    for name, e in evals.items():
        moving = e["start"].map(average_range)       # range on the day the eval started
        for group, (low, high) in RANGE_GROUPS.items():
            table.loc[group, name] = pass_rate(e[(moving > low) & (moving <= high)])
        table.loc["all", name] = pass_rate(e)
    table.index.name = "20-day average range"
    return table


def stop_table(days, rules, shares=SHARES):
    """Pass rate, its 95% range and days traded to pass, for each stop width."""
    rows = []
    for share in shares:
        evals = run_stack(days, OpeningCandle(), rules, share=share)[1]
        low, high = block_bootstrap(monthly(evals))
        passed = evals[evals["status"] == "pass"]
        rows.append({"stop, share of range": share, "pass rate": pass_rate(evals), "low": low, "high": high,
                     "days traded to pass": passed["days"].mean(), "evals": len(evals)})
    return pd.DataFrame(rows).set_index("stop, share of range")


def main():
    days = sessions(load_bars())
    rules = load_rules()
    print(scaled_vs_fixed(days, rules).round(3), "\n")
    print(stop_table(days, rules).round(3))


if __name__ == "__main__":
    main()
