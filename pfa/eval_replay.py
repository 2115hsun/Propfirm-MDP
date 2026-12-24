"""Eval replay.

TODO: replay the eval policy on real sessions, one attempt starting on every session.
"""


class EvalRules:
    # TODO: target, max loss, lock level, locked floor, daily loss limit, consistency
    # TODO: from_json(rules, addon) -> read rules/lucid_flex_25k.json
    pass


class Policy:
    # TODO: risk per trade, daily win target (net of fees), dollars per point, tick, same-bar reading
    pass


class Costs:
    # TODO: fee per contract, slippage ticks on stops, tick value
    # TODO: of(outcome) -> dollar cost of one trade
    pass


def run_attempt(sessions, k, signals, rules, policy, costs, max_days, attempt_id):
    # TODO: start an eval on session k and trade at most once a day:
    #       risk   = min(risk per trade, room above the floor)
    #       target = min(daily win, distance to the pass line), grossed up for fees
    #       pass line = max(profit target, best day / consistency)
    # TODO: update balance, end-of-day peak, floor (trail until the lock, then fixed), best day
    # TODO: stop at pass, fail, timeout (max_days) or end of data (censored)
    raise NotImplementedError


def replay(sessions, signals, rules, policy, costs, max_days=60):
    # TODO: run_attempt from every session; return attempts and trades as DataFrames
    raise NotImplementedError


def pass_rate(attempts):
    # TODO: passes / resolved attempts (pass, fail, timeout)
    raise NotImplementedError


def monthly(attempts):
    # TODO: passes and resolved attempts per start month, for the bootstrap
    raise NotImplementedError


def block_bootstrap(months_a, months_b=None, n=2000, seed=0):
    # TODO: 95% interval for a pass rate (or the difference a - b), resampling whole months
    raise NotImplementedError
