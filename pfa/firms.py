"""Compare every plan in configs/: coin flip and opening candle, side by side.

    python -m pfa.firms                       all plans
    python -m pfa.firms lucid-flex-50k        only the plans you name
    python -m pfa.firms --coin                skip the opening candle (no price data needed)

To change a price, edit the "price" block of the plan's JSON and run this again. A variant
pays the sum of the price keys in its "pay" list, so one edit updates every variant. "covers"
is how many evals those prices buy, and "stack_discount" is taken off on top (0 if the prices
already include it). "on_pass" lists fees due only when an eval passes. A price that is still null leaves the dollar columns blank.

The coin flip covers the whole cycle, funded payouts included. The opening candle covers the
eval only.
"""
import argparse
import json
import math

import pandas as pd

from .data import ROOT, load_bars, sessions
from .entries import OpeningCandle
from .eval_replay import block_bootstrap, eval_rules, floor_settings, monthly, pass_rate
from .mdp import eval_stats
from .stack import run_stack

CONFIGS = ROOT / "configs"


def load_plans(names=()):
    plans = [json.loads(path.read_text()) for path in sorted(CONFIGS.glob("*.json"))]
    unknown = set(names) - {plan["id"] for plan in plans}
    if unknown:
        raise SystemExit(f"no config for {', '.join(sorted(unknown))}")
    return [plan for plan in plans if not names or plan["id"] in names]


def variants(plan):
    """Each version you can buy: (name, eval rules, funded section, price of one eval or None, fee on passing)."""
    for name, v in plan["variants"].items():
        e = plan["eval"] | v.get("eval", {})
        # The biggest-day rule already forces some days. A longer minimum isn't modelled.
        forced = 1 if e["consistency"] is None else math.ceil(1 / e["consistency"])
        if e.get("min_days", 1) > forced:
            raise NotImplementedError(f"{plan['id']}: min_days {e['min_days']} is longer than the {forced} "
                                      "days the consistency rule already takes")
        price = plan["price"]
        parts = [price[key] for key in v["pay"]]
        cost = None if None in parts else sum(parts) * (1 - price["stack_discount"]) / price["covers"]
        activation = sum(price[key] for key in v.get("on_pass", []))
        yield name, eval_rules(e), plan["funded"] | v.get("funded", {}), cost, activation


def coin_eval(rules, size):
    """Exact eval results with no edge. Contracts and fees grow with the account."""
    scale = size / 25000
    return eval_stats(rules, dollars_per_point=20 * scale, fee=4 * scale)


def funded_geometry(funded):
    """What a funded account pays with no edge, from distances alone.

    A fair coin reaches a level before the floor with chance room / (room + distance). Every
    trade aims straight for the balance that allows the biggest payout, so a win ends the climb
    and the trailing floor never gets to move. A daily loss limit splits the risk over more
    days without changing the chance. Fees are left out, and winning days are assumed to come
    free. The account is given up after payouts_taken payouts.
    """
    payout = funded["payout_max"]
    needed = payout / funded["payout_share_of_profit"]     # balance that allows the biggest payout
    _, locked_floor = floor_settings(funded)
    floor = funded.get("floor_after_payout", locked_floor)
    room = needed - payout - floor                         # left above the floor after a payout

    first = funded["max_loss"] / (funded["max_loss"] + needed)
    again = room / (room + payout)
    payouts = first * sum(again ** k for k in range(funded["payouts_taken"]))
    return dict(first=first, again=again, payouts=payouts, value=payouts * payout * funded["split"])


def compare_plans(plans, days=None):
    """One row per variant. Leave days out to skip the opening candle."""
    rows = []
    for plan in plans:
        for name, rules, section, price, activation in variants(plan):
            funded = funded_geometry(section)
            coin = coin_eval(rules, plan["size"])
            row = {"plan": plan["id"] + ("*" if plan.get("draft") else ""), "variant": name, "price": price, "fee on pass": activation,
                   "coin win": coin["win_rate"], "coin pass": coin["pass_rate"], "coin days": coin["days"]}
            row |= {"first payout": funded["first"], "next payouts": funded["again"], "funded value": funded["value"]}
            if price is not None:
                p = coin["pass_rate"]
                row["coin $/pass"] = price / p + activation
                row["coin ROI"] = p * funded["value"] / (price + p * activation) - 1
            if days is not None:
                trades, evals, _ = run_stack(days, OpeningCandle(), rules)
                low, high = block_bootstrap(monthly(evals))
                rate = pass_rate(evals)
                row |= {"candle win": (trades["pnl"] > 0).mean(), "candle pass": rate, "low": low, "high": high,
                        "candle days": evals.loc[evals["status"] != "unfinished", "days"].mean()}
                if price is not None:
                    row["candle $/pass"] = price / rate + activation
            rows.append(row)
    return pd.DataFrame(rows).set_index(["plan", "variant"])


def show(table):
    """The table as text: percentages, dollars and days, with a dash where a number is missing."""
    percent = {"first payout", "next payouts", "coin win", "coin pass", "coin ROI", "candle win", "candle pass", "low", "high"}
    out = table.astype(object)
    for col in table:
        form = "{:.1%}" if col in percent else "{:.1f}" if col.endswith(" days") else "${:,.2f}"
        out[col] = [("-" if pd.isna(v) else form.format(v)) for v in table[col]]
    return out.T.to_string()


def main():
    parser = argparse.ArgumentParser(description="Compare prop firm plans.")
    parser.add_argument("plans", nargs="*", help="plan ids; leave out for all of them")
    parser.add_argument("--coin", action="store_true", help="skip the opening candle")
    args = parser.parse_args()

    plans = load_plans(args.plans)
    days = None if args.coin else sessions(load_bars())
    table = compare_plans(plans, days)
    for plan, rows in table.groupby(level="plan"):
        print(f"\n{show(rows.droplevel('plan'))}" .replace("\n", f"\n{plan}\n", 1))
    for plan in plans:
        print(f"\n{plan['id']}: prices checked {plan['price']['checked'] or 'never'}, rules {plan['checked'] or 'never'}"
              + (f"\n  * draft: {plan['draft']}" if plan.get("draft") else "")
              + (f"\n  assumed: {plan['assumed']}" if plan.get("assumed") else ""))


if __name__ == "__main__":
    main()
